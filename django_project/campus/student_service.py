"""Student APIs persist native profiles and compatibility state atomically."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from . import chat, events, matching, nearby, penalty, pictures, square, videos
from .services import Campus, Error

PROFILE_FIELDS = ('nickname', 'age', 'country', 'zodiac', 'mbti', 'major', 'year', 'bio',
                  'interests', 'country_visible', 'zodiac_visible')
PRIVATE_FIELDS = ('student_id', 'whatsapp', 'instagram')


class DjangoCampus(Campus):
    def me(self, db, user_id):
        from .models import UserInformation
        result = super().me(db, user_id)
        info = UserInformation.objects.filter(pk=user_id).first()
        result['user_information_exists'] = info is not None
        if info is not None and info.version == result['version']:
            result['profile'] = {name: getattr(info, name) for name in PROFILE_FIELDS}
            result['private'] = {name: getattr(info, name) for name in PRIVATE_FIELDS if getattr(info, name)}
        result['penalty'] = penalty.active_for(self, user_id)
        return result

    def persist_information(self, db, user_id):
        from .models import UserInformation
        snapshot = super().me(db, user_id)
        info = UserInformation.objects.filter(pk=user_id).first() or UserInformation(id=user_id)
        info.email = snapshot['user']['email']
        info.campus = snapshot['user']['campus']
        for name in PROFILE_FIELDS:
            setattr(info, name, snapshot['profile'].get(name, [] if name == 'interests' else
                    False if name.endswith('_visible') else None if name == 'age' else ''))
        for name in PRIVATE_FIELDS:
            setattr(info, name, snapshot['private'].get(name, ''))
        photos = [m for m in snapshot['media'] if m['status'] != 'pending']
        avatars = [m for m in photos if m['kind'] == 'avatar']
        preferred = next((m for m in avatars if m['status'] == 'approved'), avatars[-1] if avatars else None)
        info.avatar_media_id = preferred['id'] if preferred else None
        info.photo_media_ids = [m['id'] for m in photos if m['kind'] == 'photo']
        info.version = snapshot['version']
        try:
            info.save()
        except (ValidationError, IntegrityError):
            raise Error(409, '资料与已有记录冲突或不符合字段要求，请检查后重试。') from None

    def save_profile(self, db, user_id, payload):
        super().save_profile(db, user_id, payload)
        self.persist_information(db, user_id)
        return self.me(db, user_id)

    def dispatch(self, method, path, payload=None, token='', csrf='', ip='local'):
        from .models import UserInformation
        # Login rate limits and failed verification attempts must commit just as
        # in the original service. They never write user information.
        if path in ('/auth/email-code', '/auth/verify', '/auth/register', '/auth/login', '/config', '/me/deletion-status'):
            return super().dispatch(method, path, payload, token, csrf, ip)
        with self.db.transaction() as db:
            if path == '/me/user-information':
                session = self.session(db, token, csrf, method != 'GET')
                user_id = session['user_id']
                exists = UserInformation.objects.filter(pk=user_id).exists()
                if method == 'GET':
                    if not exists:
                        raise Error(404, '尚未创建个人资料，请先填写并保存。')
                    return self.me(db, user_id)
                if method not in ('POST', 'PATCH'):
                    raise Error(405, '个人资料接口仅支持读取、新增和修改。')
                if method == 'POST' and exists:
                    raise Error(409, '个人资料已存在，请使用修改接口。')
                if method == 'PATCH' and not exists:
                    raise Error(404, '尚未创建个人资料，请先新增。')
                if method == 'POST':
                    if not isinstance(payload, dict):
                        raise Error(400, '资料格式无效。')
                    profile, private = payload.get('profile', {}), payload.get('private', {})
                    if not isinstance(profile, dict) or not isinstance(private, dict):
                        raise Error(400, '资料格式无效。')
                    # Only a nickname and an age are required (2026-12-10); student ID, WhatsApp and
                    # Instagram are optional and stay private.
                    if not profile.get('nickname') or type(profile.get('age')) is not int:
                        raise Error(400, '请填写昵称和年龄。')
                return super().dispatch('PATCH', '/me/profile', payload, token, csrf, ip)
            if path in ('/matches', '/matches/suggestions', '/likes') or path.startswith('/likes/'):
                session = self.session(db, token, csrf, method != 'GET')
                penalty.check_allowed(self, session['user_id'], method, path)
                result = matching.dispatch(self, db, session['user_id'], method, path, payload)
                if method == 'DELETE':  # a withdrawn like ends the match, so contact sharing ends too
                    chat.unshare_pair(session['user_id'], path.rsplit('/', 1)[1])
                return result
            if path == '/nearby' or path.startswith('/nearby/'):
                session = self.session(db, token, csrf, method != 'GET')
                penalty.check_allowed(self, session['user_id'], method, path)
                return nearby.dispatch(self, db, session['user_id'], method, path, payload)
            if path == '/events' or path.startswith('/events/'):
                session = self.session(db, token, csrf, method != 'GET')
                penalty.check_allowed(self, session['user_id'], method, path)
                return events.dispatch(self, db, session['user_id'], method, path, payload)
            if path.startswith('/square/'):
                session = self.session(db, token, csrf, method != 'GET')
                penalty.check_allowed(self, session['user_id'], method, path)
                return square.dispatch(self, db, session['user_id'], method, path, payload)
            if path == '/chats' or path.startswith('/chats/'):
                session = self.session(db, token, csrf, method != 'GET')
                penalty.check_allowed(self, session['user_id'], method, path)
                return chat.dispatch(self, db, session['user_id'], method, path, payload)
            actor = None
            if method != 'GET':
                actor = self.session(db, token, csrf, True)['user_id']
                penalty.check_allowed(self, actor, method, path)
            result = super().dispatch(method, path, payload, token, csrf, ip)
            if method == 'GET' and (path == '/profiles' or path.startswith('/profiles/')):
                # Each profile says whether the viewer follows it (2026-12-11), so a follow
                # button can be shown wherever a profile appears.
                viewer = self.session(db, token, csrf, False)['user_id']
                people = result.get('items', []) if path == '/profiles' else [result]
                state = matching.follow_state(viewer, [person.get('id') for person in people])
                for person in people:
                    person.update(state.get(person.get('id'), {'following': False, 'mutual': False}))
            if actor and method == 'POST' and path == '/blocks':
                matching.forget_pair(actor, payload['target_id'])
                chat.unshare_pair(actor, payload['target_id'])
            if actor and method == 'DELETE' and path == '/me':
                UserInformation.objects.filter(pk=actor).delete()
                matching.forget([actor])
                chat.forget([actor])
                square.forget([actor], self)
                events.forget([actor])
                nearby.forget([actor])
                penalty.forget([actor])
            elif (actor and path != '/me/profile'
                  and (path in ('/me/verification', '/me/profile/publish', '/me/profile/pause') or path.startswith('/media/'))
                  and UserInformation.objects.filter(pk=actor).exists()):
                self.persist_information(db, actor)
                if path in ('/me/profile', '/me/profile/publish', '/me/profile/pause'):
                    result = self.me(db, actor)
            return result

    def moderate(self, action, target, reviewer, days=180):
        from .models import UserInformation
        with self.db.transaction() as db:
            owner = target
            if action in ('approve-photo', 'reject-photo'):
                media = db.execute('SELECT owner_id FROM media WHERE id=?', (target,)).fetchone()
                owner = media['owner_id'] if media else None
            super().moderate(action, target, reviewer, days)
            if owner and UserInformation.objects.filter(pk=owner).exists():
                self.persist_information(db, owner)

    def cleanup(self):
        from .models import UserInformation
        with self.db.transaction() as db:
            ids = [r['user_id'] for r in db.execute('SELECT user_id FROM deletion_jobs').fetchall()]
            UserInformation.objects.filter(pk__in=ids).delete()
            matching.forget(ids)
            chat.forget(ids)
            square.forget(ids, self)
            square.trim_room(30, self.clock(), self)
            pictures.cleanup(self)
            videos.cleanup(self)
            events.forget(ids)
            events.trim(90, self.clock())
            nearby.forget(ids)
            nearby.expire(self.clock())
            penalty.forget(ids)
            penalty.expire(self.clock())
            super().cleanup()
