"""Campus P0 application. HTTP, mail and storage are adapters; authorization lives here."""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata
import uuid
import warnings
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet
from PIL import Image, ImageOps, UnidentifiedImageError

try:
    from . import mail
    from .photo_store import LocalPhotoStore
except ImportError:  # run as a script from the server folder
    import mail
    from photo_store import LocalPhotoStore

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2 * 1024 * 1024
# Pillow's decompression-bomb limit, read from the file header before any pixels are decoded.
# Square pictures accept phone photos up to 50 MP (decoded at reduced size, see campus/pictures.py);
# profile photos keep their own explicit 16 MP check in process_image.
Image.MAX_IMAGE_PIXELS = 50_000_000


class Error(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def uid():
    return str(uuid.uuid4())


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password):
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('ascii'), 200_000).hex()
    return f'pbkdf2_sha256$200000${salt}${derived}'


def verify_password(password, encoded):
    try:
        algo, rounds, salt, expected = encoded.split('$', 3)
        if algo != 'pbkdf2_sha256':
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('ascii'), int(rounds)).hex()
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class Database:
    def __init__(self, url):
        self.url = url
        self.pg = url.startswith(('postgres://', 'postgresql://'))
        if not self.pg:
            Path(url).parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            for statement in (ROOT / 'server/migrations/001_initial.sql').read_text().split(';'):
                if statement.strip():
                    db.execute(statement)

    @contextmanager
    def transaction(self):
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            conn = psycopg.connect(self.url, row_factory=dict_row)
        else:
            conn = sqlite3.connect(self.url, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('BEGIN IMMEDIATE')
        callbacks = []
        class Connection:
            def execute(inner, sql, params=()):
                return conn.execute(sql.replace('?', '%s') if self.pg else sql, params)

            def on_commit(inner, fn):
                callbacks.append(fn)
        committed = False
        try:
            yield Connection()
            conn.commit()
            committed = True
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
        if committed:
            for fn in callbacks:
                fn()

    def lock(self, db, user_id):
        suffix = ' FOR UPDATE' if self.pg else ''
        return db.execute('SELECT * FROM users WHERE id=?' + suffix, (user_id,)).fetchone()


class Campus:
    def __init__(self, runtime, database=None, key=None, hash_key=None, mailer=None, clock=None, development=None, mail_mode=None, db_adapter=None, photo_store=None):
        self.runtime = Path(runtime)
        self.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.media_dir = self.runtime / 'media'
        self.media_dir.mkdir(exist_ok=True, mode=0o700)
        # Swappable (for example for Azure Blob later); the default keeps photos in media_dir.
        self.photos = photo_store or LocalPhotoStore(self.media_dir)
        self.dev = (os.environ.get('APP_ENV', 'development') == 'development') if development is None else development
        self.mail_mode = os.environ.get('MAIL_MODE', 'disabled') if mail_mode is None else mail_mode
        self.key = key or os.environ.get('PROFILE_ENCRYPTION_KEY')
        self.hash_key = hash_key or os.environ.get('STUDENT_HASH_KEY')
        if not self.key or not self.hash_key:
            if not self.dev:
                raise RuntimeError('Production requires independent encryption and HMAC keys')
            # Local development keys are kept outside source control and separated from DB.
            for name, value in [('profile.key', Fernet.generate_key().decode()), ('hash.key', secrets.token_hex(32))]:
                path = self.runtime / name
                if not path.exists():
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, 'w') as f:
                        f.write(value)
            self.key = self.key or (self.runtime / 'profile.key').read_text().strip()
            self.hash_key = self.hash_key or (self.runtime / 'hash.key').read_text().strip()
        self.cipher = Fernet(self.key.encode())
        self.db = db_adapter if db_adapter is not None else Database(database or os.environ.get('DATABASE_URL', str(self.runtime / 'campus.sqlite3')))
        if not self.dev and not self.db.pg:
            raise RuntimeError('Production requires PostgreSQL')
        self.clock = clock or (lambda: int(time.time()))
        self.mailer = mailer or self.send_mail
        self.campus = 'unm'

    def seal(self, value):
        return self.cipher.encrypt(packed(value).encode()).decode()

    def unseal(self, value):
        return json.loads(self.cipher.decrypt(value.encode()))

    def keyed(self, value):
        return hmac.new(self.hash_key.encode(), value.encode(), hashlib.sha256).hexdigest()

    def send_mail(self, email, code):
        mode = self.mail_mode
        if mode == 'development' and self.dev:
            inbox = self.runtime / 'dev-mailbox.json'
            records = json.loads(inbox.read_text()) if inbox.exists() else {}
            records[email] = {'code': code, 'expires': self.clock() + 600}
            fd = os.open(inbox, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(packed(records))
            return
        if mode not in ('smtp', 'azure'):
            raise Error(503, '邮件服务尚未配置，暂不能发送验证码。')
        try:
            mail.send_code(mode, os.environ, email, code)
        except mail.MailError as exc:
            # The reason never contains the address, the code or a key.
            mail.log.error('Login code not sent: %s', exc)
            raise

    def email(self, value):
        if not isinstance(value, str):
            raise Error(400, '请填写有效邮箱。')
        # Chinese and Japanese keyboards often type full-width ＠ ． letters or the ideographic 。;
        # convert them before any check (the browser does the same, frontend/lib/email.ts).
        value = re.sub(r'\s+', '', unicodedata.normalize('NFKC', value).replace('。', '.')).lower()
        if len(value) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise Error(400, '请填写有效邮箱。')
        # The domain rule only limits who may sign up. Controlling a mailbox never
        # approves campus status; that still needs the separate verification review.
        domains = self.allowed_email_domains()
        if domains and value.rsplit('@', 1)[1] not in domains:
            raise Error(403, '仅接受学校邮箱登录：' + '、'.join('@' + d for d in domains) + '。')
        return value

    def allowed_email_domains(self):
        """Exact email domains allowed to sign up; empty means no domain rule is configured."""
        return [d for d in (x.strip().lower().lstrip('@') for x in os.environ.get('ALLOWED_EMAIL_DOMAINS', '').split(',')) if d]

    def rate(self, db, bucket, limit, seconds):
        key, now = self.keyed(bucket), self.clock()
        db.execute('INSERT INTO rate_limits(bucket,count,expires) VALUES(?,0,?) ON CONFLICT(bucket) DO NOTHING', (key, now + seconds))
        result = db.execute('UPDATE rate_limits SET count=CASE WHEN expires<=? THEN 1 ELSE count+1 END, expires=CASE WHEN expires<=? THEN ? ELSE expires END WHERE bucket=? AND (expires<=? OR count<?)', (now, now, now + seconds, key, now, limit))
        if result.rowcount != 1:
            raise Error(429, '请求太频繁，请稍后再试。')

    def issue_code(self, payload, ip):
        email = self.email(payload.get('email'))
        code = f'{secrets.randbelow(1_000_000):06d}'
        with self.db.transaction() as db:
            self.rate(db, 'mail-ip:' + ip, 20, 3600)
            self.rate(db, 'mail:' + email, 3, 600)
            db.execute('INSERT INTO email_codes(email,code_hash,expires,attempts,consumed) VALUES(?,?,?,0,0) ON CONFLICT(email) DO UPDATE SET code_hash=excluded.code_hash,expires=excluded.expires,attempts=0,consumed=0', (email, self.keyed(email + ':' + code), self.clock() + 600))
        try:
            self.mailer(email, code)
        except Exception as exc:
            with self.db.transaction() as db:
                db.execute('DELETE FROM email_codes WHERE email=? AND code_hash=?', (email, self.keyed(email + ':' + code)))
            if isinstance(exc, Error):
                raise
            raise Error(503, '邮件暂时无法送达，请稍后重试。') from None
        return {'message': '验证码已发送，请查看邮箱。', 'development_mailbox': self.dev and self.mail_mode == 'development'}

    def login(self, payload, ip):
        email = self.email(payload.get('email'))
        code = payload.get('code')
        if not isinstance(code, str) or not re.fullmatch(r'\d{6}', code):
            raise Error(400, '请填写六位验证码。')
        # Rate consumption must commit even when verification fails.
        with self.db.transaction() as db:
            self.rate(db, 'login:' + ip, 30, 600)
        now, failure = self.clock(), False
        with self.db.transaction() as db:
            row = db.execute('SELECT * FROM email_codes WHERE email=?', (email,)).fetchone()
            valid = row and row['expires'] > now and not row['consumed'] and row['attempts'] < 5
            if not valid or not hmac.compare_digest(row['code_hash'], self.keyed(email + ':' + code)):
                db.execute('UPDATE email_codes SET attempts=attempts+1 WHERE email=?', (email,))
                failure = True
            else:
                # Conditional UPDATE makes the one-time property hold under PostgreSQL concurrency.
                used = db.execute('UPDATE email_codes SET consumed=1 WHERE email=? AND consumed=0 AND attempts<5 AND expires>? AND code_hash=?', (email, now, self.keyed(email + ':' + code)))
                if used.rowcount != 1:
                    failure = True
                else:
                    user_id = uid()
                    db.execute('INSERT INTO users(id,email,campus,status,created_at) VALUES(?,?,?,\'active\',?) ON CONFLICT(email) DO NOTHING', (user_id, email, self.campus, now))
                    user = db.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
                    if user['status'] != 'active':
                        failure = True
                    else:
                        user_id = user['id']
                        db.execute('INSERT INTO profiles(user_id,data) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING', (user_id, '{}'))
                        db.execute('INSERT INTO private_profiles(user_id,encrypted) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING', (user_id, self.seal({})))
                        # Sign in first, then wait for the owner's approval, then fill in the profile
                        # (owner-confirmed 2026-12-10): signing in puts a new account, or one that never
                        # asked before, straight into the review queue. Approved, pending and rejected
                        # accounts keep their status.
                        db.execute('INSERT INTO verifications(user_id,status,updated_at) VALUES(?,\'pending\',?) ON CONFLICT(user_id) DO NOTHING', (user_id, now))
                        db.execute("UPDATE verifications SET status='pending',updated_at=? WHERE user_id=? AND status='unsubmitted'", (now, user_id))
                        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
                        db.execute('INSERT INTO sessions(token_hash,user_id,csrf,created_at,expires,verified_at) VALUES(?,?,?,?,?,?)', (digest(token), user_id, csrf, now, now + 604800, now))
        if failure:
            raise Error(400, '验证码无效或已过期，请重新获取。')
        return token, csrf

    def normalize_student_id(self, value):
        if not isinstance(value, str):
            raise Error(400, '请填写有效的学生 ID。')
        cleaned = unicodedata.normalize('NFKC', value).strip()
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', cleaned):
            raise Error(400, '学生 ID 应为 1 至 40 位字母、数字、下划线或短横线。')
        return cleaned, cleaned.casefold()

    def validate_password(self, value):
        if not isinstance(value, str) or not 6 <= len(value) <= 128:
            raise Error(400, '密码长度应为 6 至 128 位。')
        return value

    def register_student(self, payload, ip):
        display_id, canonical_id = self.normalize_student_id(payload.get('student_id'))
        password = self.validate_password(payload.get('password'))
        now = self.clock()
        student_hash = self.keyed(self.campus + ':' + canonical_id)
        internal_email = f'{canonical_id}@student.local'
        with self.db.transaction() as db:
            self.rate(db, 'register-ip:' + ip, 20, 3600)
            self.rate(db, 'register:' + canonical_id, 5, 600)
            if (db.execute('SELECT 1 FROM student_credentials WHERE student_id=?', (canonical_id,)).fetchone()
                    or db.execute('SELECT 1 FROM users WHERE email=?', (internal_email,)).fetchone()
                    or db.execute('SELECT 1 FROM private_profiles WHERE student_hash=?', (student_hash,)).fetchone()):
                raise Error(409, '该学生 ID 已注册，请直接登录。')
            user_id = uid()
            db.execute("INSERT INTO users(id,email,campus,status,created_at) VALUES(?,?,?,'active',?)",
                       (user_id, internal_email, self.campus, now))
            db.execute('INSERT INTO student_credentials(user_id,student_id,password_hash,updated_at) VALUES(?,?,?,?)',
                       (user_id, canonical_id, hash_password(password), now))
            db.execute('INSERT INTO profiles(user_id,data) VALUES(?,?)', (user_id, '{}'))
            db.execute('INSERT INTO private_profiles(user_id,student_hash,encrypted) VALUES(?,?,?)',
                       (user_id, student_hash, self.seal({'student_id': display_id})))
            # Student ID registration skips manual approval so students can immediately use the app.
            db.execute("INSERT INTO verifications(user_id,status,expires,updated_at) VALUES(?,'approved',?,?)",
                       (user_id, now + 3650 * 86400, now))
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            db.execute('INSERT INTO sessions(token_hash,user_id,csrf,created_at,expires,verified_at) VALUES(?,?,?,?,?,?)',
                       (digest(token), user_id, csrf, now, now + 604800, now))
            self.audit(db, user_id, 'student.registered', user_id)
        return token, csrf

    def login_student(self, payload, ip):
        _, canonical_id = self.normalize_student_id(payload.get('student_id'))
        password = payload.get('password')
        if not isinstance(password, str) or not password:
            raise Error(400, '请填写密码。')
        with self.db.transaction() as db:
            self.rate(db, 'login:' + ip, 30, 600)
            self.rate(db, 'login-id:' + canonical_id, 10, 600)
        now = self.clock()
        with self.db.transaction() as db:
            row = db.execute(
                'SELECT c.user_id, c.password_hash, u.status FROM student_credentials c '
                'JOIN users u ON u.id=c.user_id WHERE c.student_id=?',
                (canonical_id,),
            ).fetchone()
            if not row or row['status'] != 'active' or not verify_password(password, row['password_hash']):
                raise Error(401, '学生 ID 或密码不正确。')
            user_id = row['user_id']
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            db.execute('INSERT INTO sessions(token_hash,user_id,csrf,created_at,expires,verified_at) VALUES(?,?,?,?,?,?)',
                       (digest(token), user_id, csrf, now, now + 604800, now))
        return token, csrf

    def session(self, db, token, csrf=None, write=False):
        row = db.execute('SELECT s.*,u.status,u.campus FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?', (digest(token or ''), self.clock())).fetchone()
        if not row or row['status'] != 'active':
            raise Error(401, '请先登录。')
        if write and not hmac.compare_digest(row['csrf'], csrf or ''):
            raise Error(403, '请求校验失败，请刷新后重试。')
        return row

    def eligible(self, db, user_id):
        row = db.execute('SELECT u.status,v.status AS verified,v.expires FROM users u JOIN verifications v ON v.user_id=u.id WHERE u.id=?', (user_id,)).fetchone()
        return bool(row and row['status'] == 'active' and row['verified'] == 'approved' and row['expires'] and row['expires'] > self.clock())

    def blocked(self, db, a, b):
        return db.execute('SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)', (a, b, b, a)).fetchone() is not None

    def visible(self, db, actor, target):
        same_campus = db.execute('SELECT 1 FROM users a JOIN users b ON a.campus=b.campus WHERE a.id=? AND b.id=?', (actor, target)).fetchone()
        if not same_campus:
            return False
        if not self.eligible(db, actor) or not self.eligible(db, target) or self.blocked(db, actor, target):
            return False
        row = db.execute('SELECT visibility FROM profiles WHERE user_id=?', (target,)).fetchone()
        return bool(row and row['visibility'] == 'published')

    def audit(self, db, actor, action, target):
        db.execute('INSERT INTO audit_logs(id,actor,action,target,created_at) VALUES(?,?,?,?,?)', (uid(), actor, action, target, self.clock()))

    def me(self, db, user_id):
        user = db.execute(
            'SELECT u.id, u.email, u.campus, c.student_id FROM users u '
            'LEFT JOIN student_credentials c ON c.user_id=u.id WHERE u.id=?',
            (user_id,),
        ).fetchone()
        p = db.execute('SELECT * FROM profiles WHERE user_id=?', (user_id,)).fetchone()
        private = db.execute('SELECT encrypted FROM private_profiles WHERE user_id=?', (user_id,)).fetchone()
        v = db.execute('SELECT status,expires FROM verifications WHERE user_id=?', (user_id,)).fetchone()
        media = db.execute("SELECT id,kind,status FROM media WHERE owner_id=? AND status<>'deleted' AND (status<>'pending' OR expires>?) ORDER BY created_at,id", (user_id, self.clock())).fetchall()
        return {'user': dict(user), 'profile': json.loads(p['data']), 'private': self.unseal(private['encrypted']), 'visibility': p['visibility'], 'version': p['version'], 'verification': dict(v), 'media': [dict(m) for m in media]}

    def validate_profile(self, old, update):
        fields = {'nickname': 30, 'country': 50, 'zodiac': 10, 'mbti': 4, 'bio': 500, 'major': 80, 'year': 20}
        allowed = set(fields) | {'age', 'interests', 'country_visible', 'zodiac_visible'}
        if set(update) - allowed:
            raise Error(400, '包含不支持的资料字段。')
        result = dict(old)
        for key, value in update.items():
            if key in fields:
                if not isinstance(value, str) or len(value.strip()) > fields[key]:
                    raise Error(400, f'{key} 字段长度或格式无效。')
                cleaned = value.strip()
                if key == 'mbti':
                    cleaned = cleaned.upper()
                    if cleaned and not re.fullmatch(r'[IE][NS][FT][JP]', cleaned):
                        raise Error(400, 'MBTI 格式无效，请选择 16 型人格之一。')
                result[key] = cleaned
            elif key == 'age':
                if type(value) is not int or not 1 <= value <= 120:
                    raise Error(400, '请填写有效整数年龄。')
                result[key] = value
            elif key.endswith('_visible'):
                if type(value) is not bool:
                    raise Error(400, '公开范围格式无效。')
                result[key] = value
            elif key == 'interests':
                if not isinstance(value, list) or len(value) > 20:
                    raise Error(400, '最多填写 20 个兴趣。')
                seen, tags = set(), []
                for tag in value:
                    if not isinstance(tag, str) or not 1 <= len(tag.strip()) <= 30:
                        raise Error(400, '每个兴趣应为 1 至 30 字。')
                    normalized = ' '.join(tag.split())
                    if normalized.casefold() not in seen:
                        seen.add(normalized.casefold())
                        tags.append(normalized)
                result[key] = tags
        return result

    def save_profile(self, db, user_id, payload):
        if set(payload) - {'version', 'profile', 'private'}:
            raise Error(400, '包含不支持的字段。')
        current = self.me(db, user_id)
        if type(payload.get('version')) is not int or payload['version'] != current['version']:
            raise Error(409, '资料已在其他页面修改，请重新加载后编辑。')
        update = payload.get('profile', {})
        private_update = payload.get('private', {})
        if not isinstance(update, dict) or not isinstance(private_update, dict):
            raise Error(400, '资料格式无效。')
        public = self.validate_profile(current['profile'], update)
        private = dict(current['private'])
        if set(private_update) - {'student_id', 'whatsapp', 'instagram'}:
            raise Error(400, '私密资料字段无效。')
        for key, value in private_update.items():
            if not isinstance(value, str):
                raise Error(400, '联系方式格式无效。')
            value = value.strip()
            if not value:  # optional since 2026-12-10: an empty field removes the saved value
                private.pop(key, None)
                continue
            if key == 'student_id' and not 1 <= len(value) <= 40:
                raise Error(400, '学生 ID 应为 1 至 40 字。')
            if key == 'whatsapp':
                if not re.fullmatch(r'[A-Za-z0-9_.+-]{1,30}', value):
                    raise Error(400, '微信号应为 1 至 30 位字母、数字、下划线、短横线或小数点。')
            if key == 'instagram':
                value = value.removeprefix('@')
                if not re.fullmatch(r'[A-Za-z0-9._-]{1,30}', value):
                    raise Error(400, '抖音号应为 1 至 30 位字母、数字、下划线、短横线或小数点。')
            private[key] = value
        student_hash = self.keyed(self.campus + ':' + private['student_id'].strip().casefold()) if private.get('student_id') else None
        if student_hash and db.execute('SELECT 1 FROM private_profiles WHERE student_hash=? AND user_id<>?', (student_hash, user_id)).fetchone():
            raise Error(409, '学生 ID 无法使用，请联系核验人员。')
        # The owner approves the school email before the profile exists (2026-12-10), so a changed
        # student ID no longer resets the approval.
        # Editing published content returns it to draft for explicit re-publication.
        result = db.execute("UPDATE profiles SET data=?,version=version+1,visibility=CASE WHEN visibility='published' THEN 'draft' ELSE visibility END WHERE user_id=? AND version=?", (packed(public), user_id, payload['version']))
        if result.rowcount != 1:
            raise Error(409, '资料版本冲突，请重新加载。')
        db.execute('UPDATE private_profiles SET student_hash=?,encrypted=? WHERE user_id=?', (student_hash, self.seal(private), user_id))
        self.audit(db, user_id, 'profile.updated', user_id)
        return self.me(db, user_id)

    def public_profile(self, db, target):
        row = db.execute('SELECT data FROM profiles WHERE user_id=?', (target,)).fetchone()
        p = json.loads(row['data'])
        # Construct the response rather than removing known private fields.
        result = {'id': target, 'nickname': p.get('nickname', ''), 'age': p.get('age'), 'mbti': p.get('mbti', ''), 'bio': p.get('bio', ''), 'major': p.get('major', ''), 'year': p.get('year', ''), 'interests': p.get('interests', [])}
        for name in ('country', 'zodiac'):
            if p.get(name + '_visible', False):
                result[name] = p.get(name, '')
        result['photos'] = [r['id'] for r in db.execute("SELECT id FROM media WHERE owner_id=? AND status='approved' ORDER BY kind,created_at,id", (target,)).fetchall()]
        return result

    def publish(self, db, user_id):
        current = self.me(db, user_id)
        p = current['profile']
        minimum = os.environ.get('MINIMUM_AGE')
        if not minimum:
            raise Error(503, '年龄准入规则尚待产品负责人确认，发布暂未启用。')
        if not p.get('nickname') or not p.get('age') or p['age'] < int(minimum):
            raise Error(400, '请填写昵称及符合准入规则的年龄。')
        if not self.eligible(db, user_id):
            raise Error(403, '在校资格尚未通过或已到期。')
        if any(m['status'] in ('pending', 'processing', 'rejected') for m in current['media']):
            raise Error(409, '请等待照片审核，或移除未通过的照片。')
        db.execute("UPDATE profiles SET visibility='published',version=version+1 WHERE user_id=?", (user_id,))
        self.audit(db, user_id, 'profile.published', user_id)
        return self.me(db, user_id)

    def process_image(self, raw):
        if not raw or len(raw) > MAX_BYTES:
            raise Error(400, '照片需小于等于 2 MB。')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as probe:
                    if probe.format not in {'JPEG', 'PNG', 'WEBP'} or probe.width * probe.height > 16_000_000:
                        raise Error(400, '图片格式或像素不符合要求。')
                    probe.verify()
                with Image.open(io.BytesIO(raw)) as source:
                    image = ImageOps.exif_transpose(source)
                    image.thumbnail((1920, 1920))
                    # Fresh pixel buffer deliberately excludes EXIF, ICC, XMP and text metadata.
                    clean = Image.new('RGB', image.size, 'white')
                    if image.mode in ('RGBA', 'LA') or 'transparency' in image.info:
                        rgba = image.convert('RGBA')
                        clean.paste(rgba, mask=rgba.getchannel('A'))
                    else:
                        clean.paste(image.convert('RGB'))
                    out = io.BytesIO()
                    clean.save(out, 'JPEG', quality=86)
                    return out.getvalue()
        except Error:
            raise
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise Error(400, '无法读取此照片，请选择有效的 JPG、PNG 或 WebP。') from None

    def dispatch(self, method, path, payload=None, token='', csrf='', ip='local'):
        payload = payload or {}
        if method == 'POST' and path == '/auth/email-code':
            return self.issue_code(payload, ip)
        if method == 'POST' and path == '/auth/verify':
            value, csrf_value = self.login(payload, ip)
            return {'_session': value, 'csrf': csrf_value}
        if method == 'POST' and path == '/auth/register':
            value, csrf_value = self.register_student(payload, ip)
            return {'_session': value, 'csrf': csrf_value}
        if method == 'POST' and path == '/auth/login':
            value, csrf_value = self.login_student(payload, ip)
            return {'_session': value, 'csrf': csrf_value}
        if method == 'GET' and path == '/config':
            return {'development': self.dev, 'mail_mode': self.mail_mode, 'minimum_age': os.environ.get('MINIMUM_AGE'), 'verification_policy_configured': bool(os.environ.get('VERIFICATION_POLICY')), 'allowed_email_domains': self.allowed_email_domains(), 'scope': 'P0', 'email_is_campus_verification': False}
        if method == 'GET' and path == '/me/deletion-status':
            receipt = payload.get('receipt', '')
            with self.db.transaction() as db:
                job = db.execute('SELECT status,requested_at,completed_at FROM deletion_jobs WHERE receipt_hash=?', (digest(receipt),)).fetchone()
                if not job:
                    raise Error(404, '找不到注销任务。')
                return dict(job)
        with self.db.transaction() as db:
            s = self.session(db, token, csrf, method not in ('GET', 'HEAD'))
            me = s['user_id']
            # Serialize writes for the same account, including upload reservations and deletion.
            if method != 'GET':
                user = self.db.lock(db, me)
                if not user or user['status'] != 'active':
                    raise Error(401, '请重新登录。')
            if method == 'GET' and path == '/me':
                return {**self.me(db, me), 'csrf': s['csrf']}
            if method == 'POST' and path == '/auth/logout':
                db.execute('DELETE FROM sessions WHERE token_hash=?', (digest(token),))
                return {'signed_out': True, '_clear_session': True}
            if method == 'PATCH' and path == '/me/profile':
                return self.save_profile(db, me, payload)
            if method == 'POST' and path == '/me/verification':
                if payload:
                    raise Error(400, '核验状态由审核人员设置，请勿提交状态字段。')
                if self.eligible(db, me):
                    raise Error(409, '你已通过核验，无需再次申请。')
                db.execute("UPDATE verifications SET status='pending',expires=NULL,updated_at=? WHERE user_id=?", (self.clock(), me))
                db.execute("UPDATE profiles SET visibility='draft',version=version+1 WHERE user_id=?", (me,))
                return {'status': 'pending', 'message': '已进入核验队列，提交不代表通过。'}
            if method == 'POST' and path == '/me/profile/publish':
                return self.publish(db, me)
            if method == 'POST' and path == '/me/profile/pause':
                db.execute("UPDATE profiles SET visibility='paused',version=version+1 WHERE user_id=?", (me,))
                return self.me(db, me)
            if method == 'POST' and path == '/media/upload-intents':
                kind = payload.get('kind')
                if kind not in ('avatar', 'photo'):
                    raise Error(400, '请选择头像或生活照。')
                db.execute("UPDATE media SET status='deleted' WHERE owner_id=? AND status='pending' AND expires<=?", (me, self.clock()))
                count = db.execute("SELECT count(*) AS n FROM media WHERE owner_id=? AND kind=? AND status<>'deleted'", (me, kind)).fetchone()['n']
                if count >= (2 if kind == 'avatar' else 6):
                    raise Error(409, '照片名额已用完，请先移除照片。')
                media_id = uid()
                db.execute("INSERT INTO media(id,owner_id,kind,status,expires,created_at) VALUES(?,?,?,'pending',?,?)", (media_id, me, kind, self.clock() + 900, self.clock()))
                return {'id': media_id, 'expires_in': 900}
            media_match = re.fullmatch(r'/media/([a-f0-9-]{36})(/complete)?', path)
            if media_match:
                media_id, complete = media_match.groups()
                row = db.execute('SELECT * FROM media WHERE id=?', (media_id,)).fetchone()
                if not row or row['status'] == 'deleted':
                    raise Error(404, '找不到照片。')
                if method == 'GET' and not complete:
                    if row['owner_id'] != me and (row['status'] != 'approved' or not self.visible(db, me, row['owner_id'])):
                        raise Error(404, '找不到照片。')
                    image = self.photos.get(media_id)
                    if image is None:
                        raise Error(404, '照片还未处理完成。')
                    return {'_image': image, '_cache': 'private, max-age=3600'}
                if row['owner_id'] != me:
                    raise Error(404, '找不到照片。')
                if method == 'POST' and complete:
                    if row['status'] != 'pending' or row['expires'] <= self.clock():
                        raise Error(409, '上传名额已过期或已使用。')
                    raw = payload.get('_raw', b'')
                    cleaned = self.process_image(raw)
                    old_ids = []
                    if row['kind'] == 'avatar':
                        for previous in db.execute("SELECT id FROM media WHERE owner_id=? AND kind='avatar' AND status='approved' AND id<>?", (me, media_id)).fetchall():
                            db.execute("UPDATE media SET status='deleted' WHERE id=?", (previous['id'],))
                            old_ids.append(previous['id'])
                    db.execute("UPDATE media SET status='approved' WHERE id=?", (media_id,))

                    def write_files(cleaned=cleaned, media_id=media_id, old_ids=old_ids):
                        # Files are private; every read goes through authorization above.
                        self.photos.put(media_id, cleaned)
                        for old_id in old_ids:
                            self.photos.delete(old_id)
                    db.on_commit(write_files)
                    return {'id': media_id, 'status': 'approved', 'message': '照片已上传并生效。'}
                if method == 'DELETE' and not complete:
                    db.execute("UPDATE media SET status='deleted' WHERE id=?", (media_id,))
                    db.on_commit(lambda media_id=media_id: self.photos.delete(media_id))
                    return {'deleted': True}
            if method == 'GET' and path.startswith('/profiles/'):
                target = path.split('/')[-1]
                if not self.visible(db, me, target):
                    raise Error(404, '资料不存在或不可见。')
                return self.public_profile(db, target)
            if method == 'GET' and path == '/profiles':
                if not self.eligible(db, me):
                    raise Error(403, '请先完成在校核验。')
                cursor = payload.get('cursor', '')
                rows = db.execute("SELECT p.user_id FROM profiles p JOIN users u ON u.id=p.user_id JOIN verifications v ON v.user_id=u.id WHERE u.campus=? AND u.status='active' AND v.status='approved' AND v.expires>? AND p.visibility='published' AND p.user_id<>? AND p.user_id>? AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.blocker=? AND b.blocked=p.user_id) OR (b.blocker=p.user_id AND b.blocked=?)) ORDER BY p.user_id LIMIT 21", (self.campus, self.clock(), me, cursor, me, me)).fetchall()
                items = [self.public_profile(db, r['user_id']) for r in rows[:20]]
                return {'items': items, 'next_cursor': rows[19]['user_id'] if len(rows) > 20 else None}
            if method == 'POST' and path in ('/blocks', '/reports'):
                target = payload.get('target_id')
                if target == me or not isinstance(target, str) or not self.visible(db, me, target):
                    raise Error(404, '资料不存在或不可见。')
                if path == '/blocks':
                    db.execute('INSERT INTO blocks(blocker,blocked) VALUES(?,?) ON CONFLICT(blocker,blocked) DO NOTHING', (me, target))
                    self.audit(db, me, 'user.blocked', target)
                    return {'blocked': True}
                category, details = payload.get('category'), payload.get('details', '')
                if category not in ('harassment', 'fake_identity', 'inappropriate_content', 'other') or not isinstance(details, str) or len(details) > 1000:
                    raise Error(400, '请选择举报类型，说明限 1000 字。')
                self.rate(db, 'report:' + me, 10, 3600)
                report_id = uid()
                db.execute('INSERT INTO reports(id,reporter,target,category,details,created_at) VALUES(?,?,?,?,?,?)', (report_id, me, target, category, self.seal(details), self.clock()))
                return {'id': report_id, 'status': 'pending'}
            if method == 'DELETE' and path == '/me':
                if self.clock() - s['verified_at'] > 600:
                    raise Error(403, '注销前请重新登录，10 分钟内完成操作。')
                receipt = secrets.token_urlsafe(32)
                db.execute("UPDATE users SET status='deleting' WHERE id=?", (me,))
                db.execute("UPDATE profiles SET visibility='paused',version=version+1 WHERE user_id=?", (me,))
                db.execute('DELETE FROM sessions WHERE user_id=?', (me,))
                db.execute("INSERT INTO deletion_jobs(id,user_id,receipt_hash,status,requested_at) VALUES(?,?,?,'pending',?)", (uid(), me, digest(receipt), self.clock()))
                self.audit(db, me, 'deletion.requested', me)
                return {'receipt': receipt, 'status': 'pending', '_clear_session': True}
            raise Error(404, '接口不存在。')

    def moderate(self, action, target, reviewer, days=180):
        if not reviewer.strip():
            raise Error(400, '必须记录审核人员。')
        with self.db.transaction() as db:
            if action in ('approve-user', 'reject-user', 'ban-user'):
                user = self.db.lock(db, target)
                if not user or user['status'] != 'active':
                    raise Error(404, '账号不存在或已停用。')
                if action == 'approve-user':
                    if not os.environ.get('VERIFICATION_POLICY'):
                        raise Error(503, '尚未配置核验规则，不能批准真实学生资格。')
                    v = db.execute('SELECT status FROM verifications WHERE user_id=?', (target,)).fetchone()
                    if not v or v['status'] != 'pending':
                        raise Error(409, '仅能审核已提交的核验申请。')
                    db.execute("UPDATE verifications SET status='approved',expires=?,updated_at=? WHERE user_id=?", (self.clock() + days * 86400, self.clock(), target))
                elif action == 'reject-user':
                    db.execute("UPDATE verifications SET status='rejected',expires=NULL,updated_at=? WHERE user_id=?", (self.clock(), target))
                    db.execute("UPDATE profiles SET visibility='paused',version=version+1 WHERE user_id=?", (target,))
                else:
                    db.execute("UPDATE users SET status='banned' WHERE id=?", (target,))
                    db.execute("UPDATE profiles SET visibility='paused',version=version+1 WHERE user_id=?", (target,))
                    db.execute('DELETE FROM sessions WHERE user_id=?', (target,))
            elif action in ('approve-photo', 'reject-photo'):
                photo = db.execute('SELECT * FROM media WHERE id=?', (target,)).fetchone()
                if not photo:
                    raise Error(404, '照片不存在。')
                self.db.lock(db, photo['owner_id'])
                photo = db.execute('SELECT * FROM media WHERE id=?', (target,)).fetchone()
                if photo['status'] != 'processing':
                    raise Error(409, '仅能审核已处理的照片。')
                if action == 'approve-photo' and photo['kind'] == 'avatar':
                    for previous in db.execute("SELECT id FROM media WHERE owner_id=? AND kind='avatar' AND status='approved'", (photo['owner_id'],)).fetchall():
                        db.execute("UPDATE media SET status='deleted' WHERE id=?", (previous['id'],))
                        db.on_commit(lambda old_id=previous['id']: self.photos.delete(old_id))
                db.execute('UPDATE media SET status=? WHERE id=?', ('approved' if action == 'approve-photo' else 'rejected', target))
            elif action == 'resolve-report':
                if db.execute("UPDATE reports SET status='resolved' WHERE id=?", (target,)).rowcount != 1:
                    raise Error(404, '举报不存在。')
            else:
                raise Error(400, '未知管理操作。')
            self.audit(db, reviewer, action, target)

    def cleanup(self):
        with self.db.transaction() as db:
            for job in db.execute("SELECT * FROM deletion_jobs WHERE status='pending' OR EXISTS(SELECT 1 FROM users WHERE users.id=deletion_jobs.user_id)").fetchall():
                user = self.db.lock(db, job['user_id'])
                if user:
                    for m in db.execute('SELECT id FROM media WHERE owner_id=?', (job['user_id'],)).fetchall():
                        db.on_commit(lambda media_id=m['id']: self.photos.delete(media_id))
                    user_row = db.execute('SELECT email FROM users WHERE id=?', (job['user_id'],)).fetchone()
                    db.execute('DELETE FROM email_codes WHERE email=?', (user_row['email'],))
                    db.execute('DELETE FROM users WHERE id=?', (job['user_id'],))
                db.execute("UPDATE deletion_jobs SET status='complete',completed_at=? WHERE id=?", (self.clock(), job['id']))
            db.execute('DELETE FROM sessions WHERE expires<=?', (self.clock(),))
            db.execute('DELETE FROM email_codes WHERE expires<=?', (self.clock(),))
            db.execute('DELETE FROM rate_limits WHERE expires<=?', (self.clock(),))
            db.execute("UPDATE media SET status='deleted' WHERE status='pending' AND expires<=?", (self.clock(),))
            # Reconcile orphaned/deleted files, including interrupted uploads.
            live = {r['id'] for r in db.execute("SELECT id FROM media WHERE status<>'deleted'").fetchall()}
            for media_id in self.photos.ids():
                if media_id not in live:
                    db.on_commit(lambda media_id=media_id: self.photos.delete(media_id))
