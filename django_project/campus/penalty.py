"""Temporary penalty-box (小黑屋) restrictions and admin account/event actions.

All timestamps are computed from ``app.clock()`` so tests that advance the clock
behave deterministically. Plaintext passwords are never logged in audit records.
"""
from datetime import datetime, timedelta, timezone
from .services import Error

ALLOWED_HOURS = (24, 72, 168, 720)


def _now(app):
    return datetime.fromtimestamp(app.clock(), timezone.utc)


def _require_reviewer(reviewer):
    cleaned = reviewer.strip() if isinstance(reviewer, str) else ''
    if not cleaned:
        raise Error(400, '必须记录操作人。')
    return cleaned


def active_for(app, user_id):
    """Return active penalty info dict for a student, or None if not restricted."""
    from .models import StudentPenalty
    row = StudentPenalty.objects.filter(pk=user_id, until__gt=_now(app)).first()
    if row is None:
        return None
    return {'active': True, 'until': int(row.until.timestamp()), 'reason': row.reason}


def active_map(app, user_ids=None):
    """Return {user_id: StudentPenalty} for active penalties (optionally filtered)."""
    from .models import StudentPenalty
    qs = StudentPenalty.objects.filter(until__gt=_now(app))
    if user_ids is not None:
        qs = qs.filter(user__in=user_ids)
    return {row.user: row for row in qs}


def is_restricted_write(method, path):
    """True only for writes blocked while a student is in the penalty box."""
    if method != 'POST':
        return False
    if path in ('/me/profile/publish', '/likes', '/nearby/presence'):
        return True
    if path == '/events' or path.startswith('/events/'):
        return True
    if path.startswith('/chats/'):
        return True
    if path.startswith('/square/') and not path.endswith('/report'):
        return True
    return False


def check_allowed(app, user_id, method, path):
    """Raise Error(403) if the student is restricted and attempting a blocked write."""
    if not is_restricted_write(method, path):
        return
    info = active_for(app, user_id)
    if info is None:
        return
    until_str = datetime.fromtimestamp(info['until'], timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    extra = f"（原因：{info['reason']}）" if info['reason'] else ''
    raise Error(403, f'你的账号处于小黑屋限制中，至 {until_str} 自动解除{extra}，期间资料暂停展示且无法发言或互动。')


def jail(app, db, target, reviewer, hours=72, reason=''):
    """Place an active student into the penalty box, pausing their profile and clearing Nearby."""
    from .models import Presence, StudentPenalty, UserInformation
    actor = _require_reviewer(reviewer)
    if isinstance(hours, bool):
        raise Error(400, '请选择有效的小黑屋时长。')
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        raise Error(400, '请选择有效的小黑屋时长。') from None
    if hours not in ALLOWED_HOURS:
        raise Error(400, '请选择有效的小黑屋时长。')
    cleaned_reason = reason.strip()[:200] if isinstance(reason, str) else ''
    user = app.db.lock(db, target)
    if not user or user['status'] != 'active':
        raise Error(404, '账号不存在或已停用。')
    db.execute("UPDATE profiles SET visibility='paused',version=version+1 WHERE user_id=?", (target,))
    Presence.objects.filter(user=target).delete()
    StudentPenalty.objects.update_or_create(
        user=target,
        defaults={
            'until': _now(app) + timedelta(hours=hours),
            'reason': cleaned_reason,
            'actor': actor,
        },
    )
    if hasattr(app, 'persist_information') and UserInformation.objects.filter(pk=target).exists():
        app.persist_information(db, target)
    app.audit(db, actor, f'jail-user:{hours}h', target)


def unjail(app, db, target, reviewer):
    """Remove a student's penalty-box restriction."""
    from .models import StudentPenalty
    actor = _require_reviewer(reviewer)
    deleted, _ = StudentPenalty.objects.filter(pk=target).delete()
    if deleted == 0:
        raise Error(404, '该学生当前不在小黑屋中。')
    app.audit(db, actor, 'unjail-user', target)


def unban(app, db, target, reviewer):
    """Restore a banned student account to active status."""
    actor = _require_reviewer(reviewer)
    user = app.db.lock(db, target)
    if not user or user['status'] != 'banned':
        raise Error(404, '该账号未处于封禁状态。')
    db.execute("UPDATE users SET status='active' WHERE id=?", (target,))
    app.audit(db, actor, 'unban-user', target)


def reset_password(app, db, target, new_password, reviewer):
    """Reset a student-ID account's password and revoke all its active sessions."""
    from server.core import hash_password
    actor = _require_reviewer(reviewer)
    cleaned = app.validate_password(new_password)
    user = app.db.lock(db, target)
    if not user or user['status'] == 'deleting':
        raise Error(404, '账号不存在或已注销。')
    cred = db.execute('SELECT student_id FROM student_credentials WHERE user_id=?', (target,)).fetchone()
    if not cred:
        raise Error(409, '该账号使用邮箱验证码登录，未设置学号密码。')
    db.execute('UPDATE student_credentials SET password_hash=?,updated_at=? WHERE user_id=?',
               (hash_password(cleaned), app.clock(), target))
    db.execute('DELETE FROM sessions WHERE user_id=?', (target,))
    app.audit(db, actor, 'reset-student-password', target)


def cancel_event(app, db, event_id, reviewer):
    """Cancel an active event from the admin console."""
    from .models import Event
    actor = _require_reviewer(reviewer)
    if isinstance(event_id, bool):
        raise Error(400, '无效的活动编号。')
    try:
        eid = int(event_id)
    except (TypeError, ValueError):
        raise Error(400, '无效的活动编号。') from None
    if Event.objects.filter(pk=eid, cancelled=False).update(cancelled=True) != 1:
        raise Error(404, '活动不存在或已取消。')
    app.audit(db, actor, 'cancel-event', str(eid))


def forget(user_ids):
    """Delete penalty records for deleted accounts."""
    from .models import StudentPenalty
    StudentPenalty.objects.filter(user__in=user_ids).delete()


def expire(clock_seconds):
    """Remove penalty records whose expiry time has passed."""
    from .models import StudentPenalty
    StudentPenalty.objects.filter(until__lte=datetime.fromtimestamp(clock_seconds, timezone.utc)).delete()
