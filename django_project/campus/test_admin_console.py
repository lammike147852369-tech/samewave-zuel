"""Owner admin console, penalty-box (小黑屋) enforcement, account actions, and privacy invariants."""
import json
import os
from datetime import datetime, timezone
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client, TestCase
from . import penalty
from .models import Event, Presence, SquareVideo, StudentPenalty, UserInformation
from .services import Error
from .test_api import StudentApiFixture
from .test_matching import POLICY, Student


class AdminConsoleFixture(StudentApiFixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, POLICY)
        env.start()
        self.addCleanup(env.stop)
        stub = patch('campus.moderation.get_service', return_value=self.app)
        stub.start()
        self.addCleanup(stub.stop)
        users = get_user_model().objects
        self.owner = users.create_superuser(username='owner-console', email='owner@example.test', password='Test-only-8v$93k')
        self.staff = users.create_user(username='staff-console', password='Test-only-8v$93k', is_staff=True)
        self.admin = Client(enforce_csrf_checks=True)
        self.admin.force_login(self.owner)

    def _csrf(self, client=None):
        client = client or self.admin
        if 'csrftoken' not in client.cookies:
            client.get('/admin/')
        return client.cookies['csrftoken'].value

    def decide(self, action, target, extra=None, next_url='', client=None):
        client = client or self.admin
        data = {'action': action, 'target': target, 'csrfmiddlewaretoken': self._csrf(client)}
        if next_url:
            data['next'] = next_url
        if extra:
            data.update(extra)
        return client.post('/admin/moderation/decide/', data)

    def register_student(self, student_id, password, nickname, interests=('桌游',), whatsapp='+60120001111', instagram='ig_reg_demo'):
        client = Client(enforce_csrf_checks=True)
        django_csrf = client.get('/api/v1/config').json()['django_csrf']

        def call(path, method='GET', data=None, csrf=''):
            if method == 'GET':
                return client.get('/api/v1' + path)
            return client.generic(method, '/api/v1' + path, json.dumps(data or {}), content_type='application/json',
                                  HTTP_X_CSRFTOKEN=django_csrf, HTTP_X_CAMPUS_CSRF=csrf, HTTP_ORIGIN='http://testserver')

        res = call('/auth/register', 'POST', {'student_id': student_id, 'password': password})
        self.assertEqual(res.status_code, 200, res.content)
        csrf = res.json()['csrf']
        me = call('/me', csrf=csrf).json()
        saved = call('/me/profile', 'PATCH', {
            'version': me['version'],
            'profile': {'nickname': nickname, 'age': 21, 'interests': list(interests)},
            'private': {'student_id': student_id, 'whatsapp': whatsapp, 'instagram': instagram},
        }, csrf=csrf)
        self.assertEqual(saved.status_code, 200, saved.content)
        pub = call('/me/profile/publish', 'POST', csrf=csrf)
        self.assertEqual(pub.status_code, 200, pub.content)
        return {'id': me['user']['id'], 'client': client, 'django_csrf': django_csrf, 'csrf': csrf, 'call': lambda p, m='GET', d=None: call(p, m, d, csrf=csrf)}


class AdminAccessAndRedirectTest(AdminConsoleFixture, TestCase):
    PAGES = ('/admin/dashboard/', '/admin/students/', '/admin/content/', '/admin/audit/')

    def test_access_control_and_security_headers_on_all_new_admin_pages(self):
        student = Student(self, 'alice', ['咖啡'])
        staff_client = Client(enforce_csrf_checks=True)
        staff_client.force_login(self.staff)
        for path in self.PAGES:
            with self.subTest(path=path):
                self.assertEqual(Client().get(path).status_code, 302)
                self.assertEqual(student.client.get(path).status_code, 302)
                self.assertEqual(staff_client.get(path).status_code, 403)
                page = self.admin.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page['X-Frame-Options'], 'SAMEORIGIN')
                self.assertIn('no-store', page['Cache-Control'])
        # Missing CSRF token on decide endpoint is rejected.
        self.assertEqual(self.admin.post('/admin/moderation/decide/', {'action': 'ban-user', 'target': student.id}).status_code, 403)

    def test_redirect_back_allows_same_origin_admin_and_blocks_open_redirects(self):
        student = Student(self, 'bob', ['音乐'])
        ok = self.decide('jail-user', student.id, extra={'hours': '72', 'reason': '测试限制'}, next_url='/admin/students/?status=jailed')
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(ok['Location'], '/admin/students/?status=jailed')
        for bad_next in ('//evil.example', 'https://evil.example/admin/', '/api/v1/me'):
            with self.subTest(next_url=bad_next):
                res = self.decide('unjail-user', student.id, next_url=bad_next)
                self.assertEqual(res.status_code, 302)
                self.assertEqual(res['Location'], '/admin/moderation/')
                # Put back into jail so subsequent subtests hit a valid state transition.
                if bad_next != '/api/v1/me':
                    self.decide('jail-user', student.id, extra={'hours': '24'})


class PenaltyBoxLifecycleTest(AdminConsoleFixture, TestCase):
    def test_jail_validation_rejects_invalid_hours_blank_reviewer_and_inactive_targets(self):
        alice = Student(self, 'alice', ['桌游'])
        with self.app.db.transaction() as db:
            for bad_hours in (0, 48, True, 'bad'):
                with self.subTest(hours=bad_hours), self.assertRaises(Error) as ctx:
                    penalty.jail(self.app, db, alice.id, 'admin:owner-console', hours=bad_hours)
                self.assertEqual(ctx.exception.status, 400)
            with self.assertRaises(Error) as ctx:
                penalty.jail(self.app, db, alice.id, '   ', hours=72)
            self.assertEqual(ctx.exception.status, 400)
            with self.assertRaises(Error) as ctx:
                penalty.jail(self.app, db, 'non-existent-user', 'admin:owner-console', hours=72)
            self.assertEqual(ctx.exception.status, 404)
        self.app.moderate('ban-user', alice.id, 'admin:owner-console')
        with self.app.db.transaction() as db:
            with self.assertRaises(Error) as ctx:
                penalty.jail(self.app, db, alice.id, 'admin:owner-console', hours=72)
            self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(StudentPenalty.objects.count(), 0)

        # Also verify invalid hours sent over the web form show an error message and do not jail.
        bob = Student(self, 'bob', ['摄影'])
        resp = self.decide('jail-user', bob.id, extra={'hours': '48', 'reason': 'bad'})
        self.assertEqual(resp.status_code, 302)
        msgs = [m.message for m in get_messages(resp.wsgi_request)]
        self.assertTrue(any('时长' in m for m in msgs), msgs)
        self.assertIsNone(penalty.active_for(self.app, bob.id))

    def test_jail_pauses_profile_clears_presence_syncs_info_blocks_writes_and_expires(self):
        alice = Student(self, 'alice', ['桌游', '咖啡'])
        bob = Student(self, 'bob', ['桌游', '咖啡'])
        self.assertTrue(UserInformation.objects.filter(pk=alice.id).exists())

        # Mutual match so chat message endpoint passes matching guard if not jailed.
        self.assertEqual(alice.call('/likes', 'POST', {'target_id': bob.id}).status_code, 200)
        self.assertEqual(bob.call('/likes', 'POST', {'target_id': alice.id}).json()['matched'], True)
        # Share nearby presence before jailing (Nanhu Campus default center 30.4737, 114.3834).
        near = alice.call('/nearby/presence', 'POST', {'lat': 30.4737, 'lng': 114.3834, 'accuracy': 10})
        self.assertEqual(near.status_code, 200, near.content)
        self.assertTrue(Presence.objects.filter(user=alice.id).exists())

        long_reason = '违规刷屏' * 60  # > 200 chars
        self.assertEqual(self.decide('jail-user', alice.id, extra={'hours': '24', 'reason': long_reason}).status_code, 302)
        me = alice.call('/me').json()
        self.assertEqual(me['visibility'], 'paused')
        self.assertFalse(Presence.objects.filter(user=alice.id).exists())
        self.assertEqual(UserInformation.objects.get(pk=alice.id).version, me['version'])
        self.assertTrue(me['penalty']['active'])
        self.assertEqual(len(me['penalty']['reason']), 200)
        first_until = me['penalty']['until']

        # Re-jailing for 72h extends until.
        self.assertEqual(self.decide('jail-user', alice.id, extra={'hours': '72', 'reason': '二次加重'}).status_code, 302)
        me2 = alice.call('/me').json()
        self.assertEqual(me2['penalty']['until'], first_until + 48 * 3600)
        self.assertEqual(me2['penalty']['reason'], '二次加重')

        # Restricted POST writes must return 403 with 小黑屋 explanation.
        blocked_requests = [
            ('/me/profile/publish', {}),
            ('/square/posts', {'body': '不能发帖'}),
            ('/square/room', {'body': '不能聊天室发言'}),
            ('/events', {'title': '测试活动', 'place': '南湖', 'kind': 'meetup', 'capacity': 4, 'starts_at': self.clock[0] + 7200}),
            ('/likes', {'target_id': bob.id}),
            (f'/chats/{bob.id}/messages', {'body': '不能发私信'}),
            ('/nearby/presence', {'lat': 30.4737, 'lng': 114.3834, 'accuracy': 10}),
        ]
        for path, payload in blocked_requests:
            with self.subTest(path=path):
                res = alice.call(path, 'POST', payload)
                self.assertEqual(res.status_code, 403, f'{path}: {res.content}')
                self.assertIn('小黑屋', res.json()['error'])

        # Allowed reads and safety/account actions remain available.
        self.assertEqual(alice.call('/me').status_code, 200)
        self.assertEqual(alice.call('/me/profile', 'PATCH', {'version': me2['version'], 'profile': {'nickname': 'alice-edit'}}).status_code, 200)
        self.assertEqual(alice.call('/reports', 'POST', {'target_id': bob.id, 'category': 'harassment', 'details': '举报测试'}).status_code, 200)
        self.assertEqual(alice.call('/blocks', 'POST', {'target_id': bob.id}).status_code, 200)

        # Advancing clock past expiry lifts restriction automatically; cleanup sweeps the row.
        self.clock[0] += 72 * 3600 + 1
        me_after = alice.call('/me').json()
        self.assertIsNone(me_after['penalty'])
        self.assertEqual(alice.call('/me/profile/publish', 'POST').status_code, 200)
        self.assertTrue(StudentPenalty.objects.filter(pk=alice.id).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.app.cleanup()
        self.assertFalse(StudentPenalty.objects.filter(pk=alice.id).exists())

    def test_unjail_lifts_early_and_non_jailed_returns_404(self):
        alice = Student(self, 'alice', ['阅读'])
        with self.app.db.transaction() as db:
            with self.assertRaises(Error) as ctx:
                penalty.unjail(self.app, db, alice.id, 'admin:owner-console')
            self.assertEqual(ctx.exception.status, 404)
        self.decide('jail-user', alice.id, extra={'hours': '24', 'reason': '误操作'})
        self.assertTrue(alice.call('/me').json()['penalty']['active'])
        self.decide('unjail-user', alice.id)
        self.assertIsNone(alice.call('/me').json()['penalty'])
        self.assertEqual(alice.call('/me/profile/publish', 'POST').status_code, 200)


class AdminAccountActionsTest(AdminConsoleFixture, TestCase):
    def test_ban_and_unban_restore_account_and_unban_active_returns_404(self):
        alice = Student(self, 'alice', ['音乐'])
        with self.app.db.transaction() as db:
            with self.assertRaises(Error) as ctx:
                penalty.unban(self.app, db, alice.id, 'admin:owner-console')
            self.assertEqual(ctx.exception.status, 404)
        self.decide('ban-user', alice.id)
        self.assertEqual(alice.call('/me').status_code, 401)
        self.decide('unban-user', alice.id)
        with self.app.db.transaction() as db:
            row = db.execute('SELECT status FROM users WHERE id=?', (alice.id,)).fetchone()
            self.assertEqual(row['status'], 'active')
        # User can sign back in after unban.
        self.assertEqual(alice.call('/auth/email-code', 'POST', {'email': 'alice@example.test'}).status_code, 200)
        verify = alice.call('/auth/verify', 'POST', {'email': 'alice@example.test', 'code': self.mail['alice@example.test']})
        self.assertEqual(verify.status_code, 200)
        alice.csrf = verify.json()['csrf']
        self.assertEqual(alice.call('/me').status_code, 200)

    def test_reset_student_password_revokes_sessions_rejects_email_only_and_never_logs_plaintext(self):
        email_only = Student(self, 'emailonly', ['电影'])
        with self.app.db.transaction() as db:
            with self.assertRaises(Error) as ctx:
                penalty.reset_password(self.app, db, email_only.id, 'NewPass-99!', 'admin:owner-console')
            self.assertEqual(ctx.exception.status, 409)

        reg = self.register_student('TEST-REG-01', 'OldPass-11!', '学号同学')
        new_pw = 'ResetPass-2026!'
        self.decide('reset-student-password', reg['id'], extra={'new_password': new_pw})
        self.assertEqual(reg['call']('/me').status_code, 401)  # existing session revoked
        self.assertEqual(reg['call']('/auth/login', 'POST', {'student_id': 'TEST-REG-01', 'password': 'OldPass-11!'}).status_code, 401)
        login = reg['call']('/auth/login', 'POST', {'student_id': 'TEST-REG-01', 'password': new_pw})
        self.assertEqual(login.status_code, 200, login.content)
        with self.app.db.transaction() as db:
            logs = db.execute('SELECT actor, action, target FROM audit_logs').fetchall()
        for row in logs:
            self.assertNotIn(new_pw, ' '.join(str(row[k]) for k in ('actor', 'action', 'target')))

        # Students page hides reset form for email-only account and shows it for password account.
        students_html = self.admin.get('/admin/students/').content.decode()
        self.assertIn('学号同学', students_html)
        self.assertEqual(students_html.count('name="action" value="reset-student-password"'), 1)


class AdminContentAuditAndPrivacyTest(AdminConsoleFixture, TestCase):
    def test_students_filter_content_tabs_cancel_event_and_audit_scope(self):
        alice = Student(self, 'alice', ['摄影'])
        bob = Student(self, 'bob', ['观鸟'])
        self.assertEqual(alice.call('/square/posts', 'POST', {'body': '南湖日落帖子关键字'}).status_code, 200)
        self.assertEqual(bob.call('/square/room', 'POST', {'body': '聊天室测试发言关键字'}).status_code, 200)
        ev_res = alice.call('/events', 'POST', {
            'title': '桌游之夜活动标题', 'place': '文泰楼', 'kind': 'boardgame',
            'capacity': 6, 'starts_at': self.clock[0] + 7200,
        })
        self.assertEqual(ev_res.status_code, 200, ev_res.content)
        event_id = ev_res.json()['event']['id']
        SquareVideo.objects.create(
            id='00000000-0000-4000-8000-000000000077', owner=alice.id, size=1024,
            received=1024, status='failed', failure='TEST_TRANSCODE_TIMEOUT',
        )

        # Student filters.
        self.decide('jail-user', bob.id, extra={'hours': '24', 'reason': '测试筛查'})
        jailed_html = self.admin.get('/admin/students/?status=jailed').content.decode()
        self.assertIn('bob', jailed_html)
        self.assertNotIn('alice', jailed_html)
        pub_html = self.admin.get('/admin/students/?status=published&q=alice').content.decode()
        self.assertIn('alice', pub_html)
        self.assertNotIn('bob', pub_html)

        # All 4 content tabs + keyword search.
        self.assertIn('南湖日落帖子关键字', self.admin.get('/admin/content/?tab=posts&q=南湖日落').content.decode())
        self.assertNotIn('南湖日落帖子关键字', self.admin.get('/admin/content/?tab=posts&q=无匹配词').content.decode())
        self.assertIn('聊天室测试发言关键字', self.admin.get('/admin/content/?tab=room&q=聊天室测试').content.decode())
        self.assertIn('桌游之夜活动标题', self.admin.get('/admin/content/?tab=events&q=文泰楼').content.decode())
        self.assertIn('TEST_TRANSCODE_TIMEOUT', self.admin.get('/admin/content/?tab=videos&q=TIMEOUT').content.decode())

        # Cancel event hides it from students and rejects invalid / already-cancelled IDs.
        self.assertEqual(len(bob.call('/events').json()['items']), 1)
        self.decide('cancel-event', str(event_id))
        self.assertEqual(bob.call('/events').json()['items'], [])
        self.assertTrue(Event.objects.get(pk=event_id).cancelled)
        with self.app.db.transaction() as db:
            with self.assertRaises(Error) as ctx:
                penalty.cancel_event(self.app, db, str(event_id), 'admin:owner-console')
            self.assertEqual(ctx.exception.status, 404)
            for bad_id in ('not-a-number', True):
                with self.assertRaises(Error) as ctx:
                    penalty.cancel_event(self.app, db, bad_id, 'admin:owner-console')
                self.assertEqual(ctx.exception.status, 400)

        # Audit scopes & exact action filter (check the table body, not the <select> options).
        def table_html(html):
            return html.split('<div class="adm-table-wrap">', 1)[1].split('</table>', 1)[0]

        admin_table = table_html(self.admin.get('/admin/audit/?scope=admin').content.decode())
        self.assertIn('cancel-event', admin_table)
        self.assertNotIn('event.created', admin_table)
        all_table = table_html(self.admin.get('/admin/audit/?scope=all').content.decode())
        self.assertIn('event.created', all_table)
        filtered_table = table_html(self.admin.get('/admin/audit/?scope=admin&action=cancel-event').content.decode())
        self.assertIn('cancel-event', filtered_table)
        self.assertNotIn('jail-user:24h', filtered_table)

    def test_strict_privacy_invariant_across_all_admin_pages_and_audit_logs(self):
        secret_wx = '+60198887777'
        secret_ig = 'ig_secret_tok'
        secret_chat = 'SECRET_PRIVATE_CHAT_BODY_9911'
        secret_pw = 'SUPER_SECRET_NEW_PW_7788'

        alice = self.register_student('TEST-PRIV-01', 'InitPass-123!', '隐私甲', whatsapp=secret_wx, instagram=secret_ig)
        bob = self.register_student('TEST-PRIV-02', 'InitPass-456!', '隐私乙')
        # Match and exchange a private encrypted chat message.
        self.assertEqual(alice['call']('/likes', 'POST', {'target_id': bob['id']}).status_code, 200)
        self.assertEqual(bob['call']('/likes', 'POST', {'target_id': alice['id']}).json()['matched'], True)
        self.assertEqual(alice['call'](f'/chats/{bob["id"]}/messages', 'POST', {'body': secret_chat}).status_code, 200)
        # Create content, report, jail, and reset password so every admin surface is populated.
        self.assertEqual(alice['call']('/square/posts', 'POST', {'body': '公开动态'}).status_code, 200)
        self.assertEqual(alice['call']('/square/room', 'POST', {'body': '公开聊天室消息'}).status_code, 200)
        self.assertEqual(alice['call']('/events', 'POST', {
            'title': '公开活动', 'place': '操场', 'kind': 'sport', 'capacity': 5, 'starts_at': self.clock[0] + 7200,
        }).status_code, 200)
        self.assertEqual(bob['call']('/reports', 'POST', {'target_id': alice['id'], 'category': 'other', 'details': '举报核查'}).status_code, 200)
        self.decide('reset-student-password', alice['id'], extra={'new_password': secret_pw})
        self.decide('jail-user', alice['id'], extra={'hours': '72', 'reason': '隐私回归测试'})

        secrets = (secret_wx, secret_ig, secret_chat, secret_pw)
        admin_urls = (
            '/admin/dashboard/',
            '/admin/students/',
            '/admin/content/?tab=posts',
            '/admin/content/?tab=room',
            '/admin/content/?tab=events',
            '/admin/content/?tab=videos',
            '/admin/moderation/',
            '/admin/audit/?scope=admin',
            '/admin/audit/?scope=all',
            '/admin/console/',
            '/admin/console/?panel=all',
            '/admin/console/?ctab=room',
            '/admin/console/?ctab=events',
            '/admin/console/?ctab=videos',
            '/admin/console/?ascope=all',
        )
        for url in admin_urls:
            resp = self.admin.get(url)
            self.assertEqual(resp.status_code, 200, url)
            body = resp.content.decode()
            for secret in secrets:
                with self.subTest(url=url, secret=secret):
                    self.assertNotIn(secret, body)

        with self.app.db.transaction() as db:
            audit_dump = ' '.join(
                f"{r['actor']} {r['action']} {r['target']}"
                for r in db.execute('SELECT actor, action, target FROM audit_logs').fetchall()
            )
        for secret in secrets:
            self.assertNotIn(secret, audit_dump)


class UnifiedConsoleTest(AdminConsoleFixture, TestCase):
    PANELS = ('dashboard', 'students', 'content', 'moderation', 'audit')

    def _panel_tag(self, html, name):
        marker = f'<section class="adm-panel" data-panel="{name}"'
        start = html.index(marker)
        end = html.index('>', start)
        return html[start:end + 1]

    def _panel_body(self, html, name):
        marker = f'<section class="adm-panel" data-panel="{name}"'
        start = html.index(marker)
        end = html.index('</section>', start)
        return html[start:end]

    def test_console_access_control_headers_and_audit_log(self):
        student = Student(self, 'alice', ['咖啡'])
        staff_client = Client(enforce_csrf_checks=True)
        staff_client.force_login(self.staff)
        self.assertEqual(Client().get('/admin/console/').status_code, 302)
        self.assertEqual(student.client.get('/admin/console/').status_code, 302)
        self.assertEqual(staff_client.get('/admin/console/').status_code, 403)
        resp = self.admin.get('/admin/console/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['X-Frame-Options'], 'SAMEORIGIN')
        self.assertIn('no-store', resp['Cache-Control'])
        with self.app.db.transaction() as db:
            row = db.execute("SELECT actor, action, target FROM audit_logs WHERE action='console.viewed' ORDER BY id DESC").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual((row['actor'], row['target']), ('admin:owner-console', 'console'))

    def test_console_renders_all_five_panels_and_respects_panel_selection(self):
        resp = self.admin.get('/admin/console/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        for heading in ('运营总览', '学生与小黑屋', '内容与活动巡检', '审核队列', '操作审计'):
            self.assertIn(heading, html)
        for name in self.PANELS:
            self.assertNotIn('hidden', self._panel_tag(html, name), name)

        selected = self.admin.get('/admin/console/?panel=students')
        self.assertEqual(selected.status_code, 200)
        sel_html = selected.content.decode()
        self.assertNotIn('hidden', self._panel_tag(sel_html, 'students'))
        for other in ('dashboard', 'content', 'moderation', 'audit'):
            self.assertIn('hidden', self._panel_tag(sel_html, other), other)

        fallback = self.admin.get('/admin/console/?panel=bogus')
        self.assertEqual(fallback.status_code, 200)
        fb_html = fallback.content.decode()
        self.assertIn('data-active-panel="all"', fb_html)
        for name in self.PANELS:
            self.assertNotIn('hidden', self._panel_tag(fb_html, name), name)

    def test_console_cross_panel_filters_and_post_redirect_back(self):
        alice = Student(self, 'alice', ['桌游'])
        bob = Student(self, 'bob', ['摄影'])
        self.assertEqual(alice.call('/events', 'POST', {
            'title': 'board-game-night', 'place': '文泰楼', 'kind': 'boardgame',
            'capacity': 6, 'starts_at': self.clock[0] + 7200,
        }).status_code, 200)
        self.assertEqual(bob.call('/events', 'POST', {
            'title': 'sunset-walk', 'place': '南湖', 'kind': 'meetup',
            'capacity': 4, 'starts_at': self.clock[0] + 7200,
        }).status_code, 200)

        # Jail alice for 72h and verify POST redirect back to /admin/console/?panel=students.
        res = self.decide('jail-user', alice.id, extra={'hours': '72', 'reason': '综合看板测试'}, next_url='/admin/console/?panel=students')
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res['Location'], '/admin/console/?panel=students')
        self.assertTrue(penalty.active_for(self.app, alice.id)['active'])

        url = '/admin/console/?panel=content&sq=alice&sstatus=jailed&ctab=events&cq=board&ascope=all&aaction=jail-user:72h'
        page = self.admin.get(url)
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()

        # Only content panel is visible.
        self.assertNotIn('hidden', self._panel_tag(html, 'content'))
        for other in ('dashboard', 'students', 'moderation', 'audit'):
            self.assertIn('hidden', self._panel_tag(html, other), other)

        # Students filter (sq=alice, sstatus=jailed).
        students_body = self._panel_body(html, 'students')
        self.assertIn(alice.id, students_body)
        self.assertNotIn(bob.id, students_body)

        # Content filter (ctab=events, cq=board).
        content_body = self._panel_body(html, 'content')
        self.assertIn('board-game-night', content_body)
        self.assertNotIn('sunset-walk', content_body)

        # Audit filter (ascope=all, aaction=jail-user:72h) — check table body only.
        audit_table = self._panel_body(html, 'audit').split('<div class="adm-table-wrap">', 1)[1].split('</table>', 1)[0]
        self.assertIn('jail-user:72h', audit_table)
        self.assertNotIn('event.created', audit_table)

