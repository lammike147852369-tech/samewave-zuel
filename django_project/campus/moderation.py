"""Owner-only web operations console and review queue.

Only active Django superusers may open these views. Every view and decision is written
to the audit log under the admin's username. Student private contacts (WeChat / Douyin)
and private message contents are NEVER read, decrypted, or shown anywhere here.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from functools import wraps
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST
from . import penalty, pictures, square, videos
from .services import Error, get_service

ACTIONS = (
    'approve-user', 'reject-user', 'ban-user', 'unban-user',
    'jail-user', 'unjail-user', 'reset-student-password', 'cancel-event',
    'approve-photo', 'reject-photo', 'resolve-report',
    'remove-post', 'remove-room-message', 'delete-picture', 'delete-video',
)
MEDIA_ID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}')
STUDENT_FILTERS = ('all', 'active', 'jailed', 'banned', 'published')
CONTENT_TABS = ('posts', 'room', 'events', 'videos')
AUDIT_SCOPES = ('admin', 'all')
CONSOLE_PANELS = ('all', 'dashboard', 'students', 'content', 'moderation', 'audit')


def owner_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not (request.user.is_active and request.user.is_superuser):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    # SimpleUI opens admin pages in same-origin tabs.
    return never_cache(staff_member_required(xframe_options_sameorigin(wrapped)))


def reviewer_name(request):
    return 'admin:' + request.user.get_username()


def _redirect_back(request):
    nxt = request.POST.get('next', '')
    if (nxt.startswith('/admin/')
            and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure())):
        return redirect(nxt)
    return redirect('campus-moderation')


def _fmt_dt(value):
    if not value:
        return ''
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value, dt_timezone.utc)
    return timezone.localtime(value).strftime('%Y-%m-%d %H:%M')


def _penalty_view(row):
    if not row:
        return None
    return {'until': int(row.until.timestamp()), 'until_str': _fmt_dt(row.until),
            'reason': row.reason, 'actor': row.actor}


def _profile_dict(raw):
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _private_student_id(app, db, user_id):
    """Extract ONLY student_id from private_profiles when no login credential exists."""
    row = db.execute('SELECT encrypted FROM private_profiles WHERE user_id=?', (user_id,)).fetchone()
    if not row or not row['encrypted']:
        return ''
    try:
        data = json.loads(app.unseal(row['encrypted']))
        return str(data.get('student_id', '') or '') if isinstance(data, dict) else ''
    except Exception:
        return ''


def _person(app, db, user_id):
    """Nickname and age for a queue row; tolerant of deleted accounts."""
    if not user_id:
        return {'id': '', 'nickname': '（账号已删除）', 'age': None}
    row = db.execute('SELECT p.data FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=?', (user_id,)).fetchone()
    if not row:
        return {'id': user_id, 'nickname': '（账号已删除）', 'age': None}
    profile = _profile_dict(row['data'])
    return {'id': user_id, 'nickname': profile.get('nickname') or '（未填写昵称）', 'age': profile.get('age')}


def _person_brief(app, db, user_id, cache, penalties):
    if user_id not in cache:
        info = _person(app, db, user_id)
        info['penalty'] = _penalty_view(penalties.get(user_id))
        cache[user_id] = info
    return cache[user_id]


def _dashboard_context(app, db):
    from .models import Event, Like, Message, Post, SquarePicture, SquareVideo
    now_ts = int(app.clock())
    now_dt = datetime.fromtimestamp(now_ts, dt_timezone.utc)
    week_ago_ts = now_ts - 7 * 86400
    week_ago_dt = now_dt - timedelta(days=7)

    user_stats = db.execute(
        "SELECT COUNT(*) AS total,"
        " SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) AS active,"
        " SUM(CASE WHEN status='banned' THEN 1 ELSE 0 END) AS banned,"
        " SUM(CASE WHEN created_at>=? THEN 1 ELSE 0 END) AS recent"
        " FROM users",
        (week_ago_ts,),
    ).fetchone()
    profile_counts = {'published': 0, 'paused': 0, 'draft': 0}
    for row in db.execute('SELECT visibility,COUNT(*) AS cnt FROM profiles GROUP BY visibility').fetchall():
        if row['visibility'] in profile_counts:
            profile_counts[row['visibility']] = int(row['cnt'] or 0)
    pending_verifications = int(db.execute(
        "SELECT COUNT(*) AS cnt FROM verifications v JOIN users u ON u.id=v.user_id"
        " WHERE v.status='pending' AND u.status='active'"
    ).fetchone()['cnt'] or 0)
    pending_reports = int(db.execute("SELECT COUNT(*) AS cnt FROM reports WHERE status='pending'").fetchone()['cnt'] or 0)
    pending_photos = int(db.execute("SELECT COUNT(*) AS cnt FROM media WHERE status='processing'").fetchone()['cnt'] or 0)

    penalties = penalty.active_map(app)
    jailed_list = []
    for uid_key, prow in sorted(penalties.items(), key=lambda item: item[1].until, reverse=True):
        urow = db.execute(
            "SELECT p.data,c.student_id AS cred_student_id FROM users u"
            " LEFT JOIN profiles p ON p.user_id=u.id"
            " LEFT JOIN student_credentials c ON c.user_id=u.id WHERE u.id=?",
            (uid_key,),
        ).fetchone()
        profile = _profile_dict(urow['data']) if urow else {}
        sid = (urow['cred_student_id'] if urow and urow['cred_student_id'] else '') or _private_student_id(app, db, uid_key)
        jailed_list.append({
            'user_id': uid_key,
            'nickname': profile.get('nickname') or '（未填写昵称）',
            'student_id': sid,
            'until_str': _fmt_dt(prow.until),
            'reason': prow.reason,
            'actor': prow.actor,
        })

    video_counts = {'ready': 0, 'processing': 0, 'uploading': 0, 'failed': 0}
    for row in SquareVideo.objects.values('status').annotate(cnt=Count('id')):
        if row['status'] in video_counts:
            video_counts[row['status']] = row['cnt']

    sent_likes = set(Like.objects.values_list('from_user', 'to_user'))
    mutual_pairs = sum(1 for a, b in sent_likes if a < b and (b, a) in sent_likes)

    stats = {
        'users_total': int(user_stats['total'] or 0),
        'users_active': int(user_stats['active'] or 0),
        'users_banned': int(user_stats['banned'] or 0),
        'users_recent': int(user_stats['recent'] or 0),
        'jailed_count': len(jailed_list),
        'profiles': profile_counts,
        'pending_verifications': pending_verifications,
        'pending_reports': pending_reports,
        'pending_photos': pending_photos,
        'posts_active': Post.objects.filter(removed=False).count(),
        'posts_recent': Post.objects.filter(removed=False, created_at__gte=week_ago_dt).count(),
        'pictures_total': SquarePicture.objects.count(),
        'videos': video_counts,
        'events_active': Event.objects.filter(cancelled=False, starts_at__gt=now_dt - timedelta(hours=3)).count(),
        'events_total': Event.objects.filter(cancelled=False).count(),
        'mutual_pairs': mutual_pairs,
        'messages_total': Message.objects.count(),
    }
    return {'stats': stats, 'jailed_list': jailed_list}


def _students_context(app, db, query, status_filter, page_num):
    if status_filter not in STUDENT_FILTERS:
        status_filter = 'all'
    needle = query.casefold()
    penalties = penalty.active_map(app)
    raw_rows = db.execute(
        "SELECT u.id,u.email,u.status AS user_status,u.created_at,"
        " p.data AS profile_data,p.visibility,"
        " v.status AS verification_status,"
        " c.student_id AS cred_student_id"
        " FROM users u"
        " LEFT JOIN profiles p ON p.user_id=u.id"
        " LEFT JOIN verifications v ON v.user_id=u.id"
        " LEFT JOIN student_credentials c ON c.user_id=u.id"
        " ORDER BY u.created_at DESC,u.id"
    ).fetchall()

    filtered = []
    for row in raw_rows:
        uid_key = row['id']
        user_status = row['user_status'] or 'active'
        visibility = row['visibility'] or 'draft'
        pen_view = _penalty_view(penalties.get(uid_key))

        if status_filter == 'active' and user_status != 'active':
            continue
        if status_filter == 'banned' and user_status != 'banned':
            continue
        if status_filter == 'jailed' and not pen_view:
            continue
        if status_filter == 'published' and visibility != 'published':
            continue

        profile = _profile_dict(row['profile_data'])
        nickname = str(profile.get('nickname') or '')
        cred_sid = row['cred_student_id'] or ''
        student_id = cred_sid or _private_student_id(app, db, uid_key)
        email = row['email'] or ''

        if needle and not any(needle in field.casefold() for field in (nickname, student_id, uid_key, email)):
            continue

        interests = profile.get('interests')
        filtered.append({
            'id': uid_key,
            'nickname': nickname or '（未填写昵称）',
            'age': profile.get('age'),
            'major': str(profile.get('major') or ''),
            'year': str(profile.get('year') or ''),
            'mbti': str(profile.get('mbti') or ''),
            'interests': interests if isinstance(interests, list) else [],
            'student_id': student_id,
            'email': email,
            'has_password': bool(cred_sid),
            'user_status': user_status,
            'visibility': visibility,
            'verification_status': row['verification_status'] or 'unsubmitted',
            'created_at_str': _fmt_dt(row['created_at']),
            'penalty': pen_view,
        })

    page_obj = Paginator(filtered, 30).get_page(page_num)
    return {
        'page_obj': page_obj,
        'total_count': len(filtered),
        'q': query,
        'status_filter': status_filter,
        'allowed_hours': penalty.ALLOWED_HOURS,
    }


def _content_context(app, db, tab, query):
    from .models import Event, Post, RoomMessage, SquarePicture, SquareVideo
    if tab not in CONTENT_TABS:
        tab = 'posts'
    items = []
    penalties = penalty.active_map(app)
    cache = {}
    if tab == 'posts':
        qs = Post.objects.annotate(
            likes_count=Count('likes', distinct=True),
            comments_count=Count('comments', distinct=True),
        ).order_by('-id')
        if query:
            qs = qs.filter(body__icontains=query)
        for post in qs[:40]:
            pics = list(SquarePicture.objects.filter(post=post).order_by('position').values_list('id', flat=True))
            vid = SquareVideo.objects.filter(post=post, status='ready').values_list('id', flat=True).first()
            items.append({
                'id': post.id,
                'author': _person_brief(app, db, post.author, cache, penalties),
                'body': post.body,
                'tags': post.tags if isinstance(post.tags, list) else [],
                'removed': post.removed,
                'likes_count': post.likes_count,
                'comments_count': post.comments_count,
                'pictures': pics,
                'video': vid,
                'created_at_str': _fmt_dt(post.created_at),
            })
    elif tab == 'room':
        qs = RoomMessage.objects.order_by('-id')
        if query:
            qs = qs.filter(body__icontains=query)
        for msg in qs[:50]:
            pics = list(SquarePicture.objects.filter(room_message=msg).order_by('position').values_list('id', flat=True))
            items.append({
                'id': msg.id,
                'author': _person_brief(app, db, msg.author, cache, penalties),
                'body': msg.body,
                'pictures': pics,
                'created_at_str': _fmt_dt(msg.created_at),
            })
    elif tab == 'events':
        qs = Event.objects.annotate(members_count=Count('members')).order_by('-starts_at', '-id')
        if query:
            qs = qs.filter(Q(title__icontains=query) | Q(place__icontains=query) | Q(description__icontains=query))
        for ev in qs[:50]:
            items.append({
                'id': ev.id,
                'title': ev.title,
                'kind': ev.kind,
                'place': ev.place,
                'description': ev.description,
                'capacity': ev.capacity,
                'members_count': ev.members_count,
                'cancelled': ev.cancelled,
                'starts_at_str': _fmt_dt(ev.starts_at),
                'host': _person_brief(app, db, ev.host, cache, penalties),
            })
    else:  # videos
        qs = SquareVideo.objects.order_by('-created_at')
        if query:
            qs = qs.filter(Q(failure__icontains=query) | Q(id__icontains=query) | Q(status__icontains=query))
        for vid in qs[:50]:
            items.append({
                'id': vid.id,
                'owner': _person_brief(app, db, vid.owner, cache, penalties),
                'post_id': vid.post_id,
                'status': vid.status,
                'size_mb': round((vid.size or 0) / 1048576, 2),
                'duration_s': round((vid.duration_ms or 0) / 1000, 1),
                'width': vid.width,
                'height': vid.height,
                'attempts': vid.attempts,
                'failure': vid.failure,
                'created_at_str': _fmt_dt(vid.created_at),
            })
    return {'tab': tab, 'q': query, 'items': items}


def _queue_context(app, db):
    from .models import PostReport, RoomMessageReport, SquarePicture, SquareVideo
    verifications = []
    for row in db.execute("SELECT v.user_id,v.updated_at,u.email FROM verifications v JOIN users u ON u.id=v.user_id WHERE v.status='pending' AND u.status='active' ORDER BY v.updated_at,v.user_id").fetchall():
        me = app.me(db, row['user_id'])
        verifications.append({'user_id': row['user_id'], 'email': row['email'], 'nickname': me['profile'].get('nickname', ''),
                              'age': me['profile'].get('age'), 'student_id': me['private'].get('student_id', '')})
    photos = [{**row, 'owner': _person(app, db, row['owner_id'])} for row in
              db.execute("SELECT id,owner_id,kind FROM media WHERE status='processing' ORDER BY created_at,id").fetchall()]
    reports = []
    for row in db.execute("SELECT id,reporter,target,category,details,created_at FROM reports WHERE status='pending' ORDER BY created_at,id").fetchall():
        try:
            details = app.unseal(row['details'])
        except Exception:
            details = '（无法解密举报内容，请检查密钥）'
        link = PostReport.objects.filter(report_id=row['id']).select_related('post').first()
        room_link = RoomMessageReport.objects.filter(report_id=row['id']).select_related('message').first()
        post = link.post if link else None
        message = room_link.message if room_link else None
        shown = (SquarePicture.objects.filter(post=post) if post else
                 SquarePicture.objects.filter(room_message=message) if message else SquarePicture.objects.none())
        reports.append({'id': row['id'], 'category': row['category'], 'details': details,
                        'post': post, 'message': message, 'pictures': list(shown.order_by('position').values_list('id', flat=True)),
                        'video': SquareVideo.objects.filter(post=post, status='ready').values_list('id', flat=True).first() if post else None,
                        'target': _person(app, db, row['target']), 'reporter': _person(app, db, row['reporter'])})
    return {
        'verifications': verifications,
        'photos': photos,
        'reports': reports,
        'policy_configured': bool(os.environ.get('VERIFICATION_POLICY')),
    }


def _audit_context(app, db, scope, action_filter):
    if scope not in AUDIT_SCOPES:
        scope = 'admin'
    clauses = []
    params = []
    if scope == 'admin':
        clauses.append("actor LIKE 'admin:%'")
    if action_filter:
        clauses.append('action = ?')
        params.append(action_filter)
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''

    rows = db.execute(
        'SELECT id,actor,action,target,created_at FROM audit_logs' + where + ' ORDER BY created_at DESC,id DESC LIMIT 100',
        tuple(params),
    ).fetchall()
    action_options = [r['action'] for r in db.execute('SELECT DISTINCT action FROM audit_logs ORDER BY action').fetchall()]
    cache = {}
    logs = []
    for row in rows:
        target = row['target'] or ''
        target_label = ''
        if target:
            if target not in cache:
                urow = db.execute('SELECT p.data FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=?', (target,)).fetchone()
                cache[target] = (_profile_dict(urow['data']).get('nickname') or '') if urow else ''
            target_label = cache[target]
        logs.append({
            'id': row['id'],
            'actor': row['actor'],
            'action': row['action'],
            'target': target,
            'target_label': target_label,
            'created_at_str': _fmt_dt(row['created_at']),
        })
    return {
        'scope': scope,
        'action_filter': action_filter,
        'action_options': action_options,
        'logs': logs,
    }


@owner_only
@require_GET
def console(request):
    app = get_service()
    panel = request.GET.get('panel', 'all')
    if panel not in CONSOLE_PANELS:
        panel = 'all'
    sq = request.GET.get('sq', '').strip()[:80]
    sstatus = request.GET.get('sstatus', 'all')
    spage = request.GET.get('spage', 1)
    ctab = request.GET.get('ctab', 'posts')
    if ctab not in CONTENT_TABS:
        ctab = 'posts'
    cq = request.GET.get('cq', '').strip()[:80]
    ascope = request.GET.get('ascope', 'admin')
    aaction = request.GET.get('aaction', '').strip()[:64]

    with app.db.transaction() as db:
        d_ctx = _dashboard_context(app, db)
        s_ctx = _students_context(app, db, sq, sstatus, spage)
        posts_ctx = _content_context(app, db, 'posts', cq if ctab == 'posts' else '')
        room_ctx = _content_context(app, db, 'room', cq if ctab == 'room' else '')
        events_ctx = _content_context(app, db, 'events', cq if ctab == 'events' else '')
        videos_ctx = _content_context(app, db, 'videos', cq if ctab == 'videos' else '')
        q_ctx = _queue_context(app, db)
        a_ctx = _audit_context(app, db, ascope, aaction)
        app.audit(db, reviewer_name(request), 'console.viewed', 'console')

    pending_total = len(q_ctx['verifications']) + len(q_ctx['photos']) + len(q_ctx['reports'])
    return render(request, 'campus/admin_console.html', {
        'title': '综合运营后台 Console',
        'active_nav': 'console',
        'panel': panel,
        'stats': d_ctx['stats'],
        'jailed_list': d_ctx['jailed_list'],
        'students': s_ctx['page_obj'].object_list,
        'page_obj': s_ctx['page_obj'],
        'stotal': s_ctx['total_count'],
        'sq': s_ctx['q'],
        'sstatus': s_ctx['status_filter'],
        'allowed_hours': s_ctx['allowed_hours'],
        'ctab': ctab,
        'cq': cq,
        'posts': posts_ctx['items'],
        'room_messages': room_ctx['items'],
        'events': events_ctx['items'],
        'videos': videos_ctx['items'],
        'verifications': q_ctx['verifications'],
        'photos': q_ctx['photos'],
        'reports': q_ctx['reports'],
        'policy_configured': q_ctx['policy_configured'],
        'pending_total': pending_total,
        'ascope': a_ctx['scope'],
        'aaction': a_ctx['action_filter'],
        'action_options': a_ctx['action_options'],
        'logs': a_ctx['logs'],
    })


@owner_only
@require_GET
def dashboard(request):
    app = get_service()
    with app.db.transaction() as db:
        ctx = _dashboard_context(app, db)
        app.audit(db, reviewer_name(request), 'dashboard.viewed', 'dashboard')
    return render(request, 'campus/admin_dashboard.html', {
        'title': '运营总览 Dashboard',
        'active_nav': 'dashboard',
        **ctx,
    })


@owner_only
@require_GET
def students(request):
    app = get_service()
    query = request.GET.get('q', '').strip()[:80]
    status_filter = request.GET.get('status', 'all')
    with app.db.transaction() as db:
        ctx = _students_context(app, db, query, status_filter, request.GET.get('page', 1))
        app.audit(db, reviewer_name(request), 'students.viewed', 'students')
    return render(request, 'campus/admin_students.html', {
        'title': '学生与小黑屋 Students',
        'active_nav': 'students',
        **ctx,
    })


@owner_only
@require_GET
def content(request):
    app = get_service()
    tab = request.GET.get('tab', 'posts')
    query = request.GET.get('q', '').strip()[:80]
    with app.db.transaction() as db:
        ctx = _content_context(app, db, tab, query)
        app.audit(db, reviewer_name(request), 'content.viewed', ctx['tab'])
    return render(request, 'campus/admin_content.html', {
        'title': '内容与活动巡检 Content',
        'active_nav': 'content',
        **ctx,
    })


@owner_only
@require_GET
def audit_log(request):
    app = get_service()
    scope = request.GET.get('scope', 'admin')
    action_filter = request.GET.get('action', '').strip()[:64]
    with app.db.transaction() as db:
        ctx = _audit_context(app, db, scope, action_filter)
    return render(request, 'campus/admin_audit.html', {
        'title': '操作审计 Audit',
        'active_nav': 'audit',
        **ctx,
    })


@owner_only
@require_GET
def queue(request):
    app = get_service()
    with app.db.transaction() as db:
        ctx = _queue_context(app, db)
        app.audit(db, reviewer_name(request), 'queues.viewed', 'queues')
    return render(request, 'campus/moderation.html', {
        'title': '审核队列 Review queue',
        'active_nav': 'moderation',
        **ctx,
    })


@owner_only
@require_POST
def decide(request):
    action, target = request.POST.get('action', ''), request.POST.get('target', '')
    if action not in ACTIONS or not target or len(target) > 64:
        messages.error(request, '无效的审核操作。')
        return _redirect_back(request)
    try:
        app = get_service()
        reviewer = reviewer_name(request)
        if action in ('remove-post', 'remove-room-message', 'delete-picture', 'delete-video'):
            handler = {'remove-post': square.remove_post, 'remove-room-message': square.remove_room_message,
                       'delete-picture': square.delete_picture, 'delete-video': square.delete_video}[action]
            with app.db.transaction() as db:
                handler(app, db, target, reviewer)
        elif action == 'jail-user':
            with app.db.transaction() as db:
                penalty.jail(app, db, target, reviewer,
                             hours=request.POST.get('hours', '72'),
                             reason=request.POST.get('reason', ''))
        elif action == 'unjail-user':
            with app.db.transaction() as db:
                penalty.unjail(app, db, target, reviewer)
        elif action == 'unban-user':
            with app.db.transaction() as db:
                penalty.unban(app, db, target, reviewer)
        elif action == 'reset-student-password':
            with app.db.transaction() as db:
                penalty.reset_password(app, db, target, request.POST.get('new_password', ''), reviewer)
        elif action == 'cancel-event':
            with app.db.transaction() as db:
                penalty.cancel_event(app, db, target, reviewer)
        else:
            app.moderate(action, target, reviewer)
        messages.success(request, '操作完成，已写入审计记录。')
    except Error as exc:
        messages.error(request, exc.message)
    return _redirect_back(request)


@owner_only
@require_GET
def photo(request, media_id):
    """Shows one photo awaiting review. Files are never served from a public path."""
    if not MEDIA_ID.fullmatch(media_id):
        raise Http404
    app = get_service()
    with app.db.transaction() as db:
        row = db.execute("SELECT id FROM media WHERE id=? AND status IN ('processing','approved','rejected')", (media_id,)).fetchone()
        if not row:
            raise Http404
        data = app.photos.get(media_id)
        if data is None:
            raise Http404
        app.audit(db, reviewer_name(request), 'photo.reviewed', media_id)
    response = HttpResponse(data, content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@owner_only
@require_GET
def picture(request, picture_id):
    """Shows a Square picture that is part of a report. Never served from a public path."""
    from .models import SquarePicture
    if not MEDIA_ID.fullmatch(picture_id) or request.GET.get('size', 'thumb') not in ('thumb', 'full'):
        raise Http404
    app = get_service()
    with app.db.transaction() as db:
        if not SquarePicture.objects.filter(pk=picture_id).exists():
            raise Http404
        data = pictures.stores(app)[0 if request.GET.get('size') == 'full' else 1].get(picture_id)
        if data is None:
            raise Http404
        app.audit(db, reviewer_name(request), 'picture.reviewed', picture_id)
    response = HttpResponse(data, content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@owner_only
@require_GET
def video(request, video_id):
    """Shows a Square video (or its poster with ?kind=poster) that is part of a report. Never public."""
    from .models import SquareVideo
    kind = request.GET.get('kind', 'video')
    if not MEDIA_ID.fullmatch(video_id) or kind not in ('video', 'poster'):
        raise Http404
    app = get_service()
    video_store, poster_store = videos.stores(app)
    with app.db.transaction() as db:
        if not SquareVideo.objects.filter(pk=video_id, status='ready').exists():
            raise Http404
        if kind == 'poster':
            data = poster_store.get(video_id)
            if data is None:
                raise Http404
            response = HttpResponse(data, content_type='image/jpeg')
        else:
            opened = video_store.open(video_id)
            if opened is None:
                raise Http404
            from .api import _video_response
            response = _video_response({'_size': opened[0], '_stream': opened[1], '_type': 'video/mp4',
                                        '_range': request.headers.get('Range', ''), '_cache': 'private, no-store'})
        first_byte = request.headers.get('Range', '').partition('=')[2].split('-')[0]
        if kind == 'video' and first_byte in ('', '0'):
            app.audit(db, reviewer_name(request), 'video.reviewed', video_id)  # once per viewing (first range only)
    response['X-Content-Type-Options'] = 'nosniff'
    return response
