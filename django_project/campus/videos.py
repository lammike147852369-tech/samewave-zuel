"""Videos on Square posts (one per post). Owner-confirmed 2026-12-09.

Rules, each covered by tests (test_square_videos.py):
- At most 60 seconds and 50 MB per video, one video per post, and a post carries either pictures
  or one video, not both. Visible at once, like pictures; students can report it and moderators
  can delete it.
- The server has 1 GiB of memory, two web workers and a 30-second request limit, so:
  * the browser uploads the file in pieces of at most 4 MiB (start -> chunk ... -> complete), and an
    interrupted upload continues from the last piece the server confirmed;
  * every request only checks and stores; re-encoding happens in the background video worker
    (manage.py campus_video_worker, one video at a time, with its own memory limit). In development
    the worker runs in a thread instead (CAMPUS_VIDEO_WORKER=inline is the default there).
- The real format is read with ffprobe: MP4, MOV, 3GP, WebM or Matroska containers with an H.264,
  HEVC, VP8, VP9, AV1 or MPEG-4 video stream, at most 4096 px on the long side.
- Every video is re-encoded with ffmpeg to H.264/AAC MP4, at most 1280 px on the long side and
  30 frames per second, with the phone's rotation applied. All metadata (place/GPS, device, dates),
  chapters, subtitles and data tracks are dropped. A poster frame is made and re-encoded as JPEG.
- Files go through the swappable PhotoStore interface (django-campus/square-videos and
  square-video-posters); pieces of uploads in progress live in django-campus/square-video-incoming.
- Videos are served only to verified students who may see the post (the same hiding rules as the
  text); an unposted upload is visible to its owner only. Playback uses byte ranges, at most 1 MiB
  per response, so a slow phone never holds a web worker for long.
- Videos are deleted with their post, with deleted accounts, by a moderator, and when an upload is
  never posted (2 hours). Orphaned files and abandoned pieces are swept hourly.
- Per person: at most 5 videos an hour, 15 a day, and 2 unposted uploads at a time.
"""
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from django.db import connection, transaction
from django.db.models import F, Q
from PIL import Image
from .services import Error, uid

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
CHUNK_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 60
MAX_INPUT_SIDE, MAX_INPUT_PIXELS = 4096, 4096 * 2304
OUTPUT_SIDE, OUTPUT_FPS, POSTER_SIDE = 1280, 30, 720
CONTAINERS = {'mov', 'mp4', 'm4a', '3gp', '3g2', 'mj2', 'matroska', 'webm'}
VIDEO_CODECS = {'h264', 'hevc', 'vp8', 'vp9', 'av1', 'mpeg4'}
PER_HOUR, PER_DAY, MAX_UNPOSTED = 5, 15, 2
UNUSED_LIFETIME = timedelta(hours=2)
PROBE_TIMEOUT, ENCODE_TIMEOUT, MAX_ATTEMPTS = 20, 900, 2
LEASE_LIFETIME = timedelta(seconds=ENCODE_TIMEOUT + 120)
PLAY_SLICE = 1024 * 1024  # bytes per playback response

NOT_VISIBLE = '视频不存在或不可见。'
UNREADABLE = '无法读取这个视频，请选择 MP4、MOV 或 WebM 视频。'


# ---- Tools and folders ------------------------------------------------------------------------

def tools():
    """(ffmpeg, ffprobe) paths, or None if either is missing on this server."""
    ffmpeg = os.environ.get('FFMPEG_BINARY') or shutil.which('ffmpeg')
    ffprobe = os.environ.get('FFPROBE_BINARY') or shutil.which('ffprobe')
    return (ffmpeg, ffprobe) if ffmpeg and ffprobe else None


def _require_tools():
    found = tools()
    if not found:
        raise Error(503, '视频功能暂不可用，请稍后再试。')
    return found


def stores(app):
    """(video store, poster store). Swappable: set app.video_stores to two PhotoStore objects."""
    if getattr(app, 'video_stores', None) is None:
        from server.photo_store import LocalPhotoStore  # services.py already put the project folder on sys.path
        app.video_stores = (LocalPhotoStore(app.runtime / 'square-videos', suffix='.mp4'),
                            LocalPhotoStore(app.runtime / 'square-video-posters'))
    return app.video_stores


def _incoming(app):
    folder = Path(app.runtime) / 'square-video-incoming'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _part(app, video_id):
    from server.photo_store import PHOTO_ID
    if not PHOTO_ID.match(video_id or ''):
        raise Error(404, NOT_VISIBLE)
    return _incoming(app) / (video_id + '.part')


def _now(app):
    return datetime.fromtimestamp(app.clock(), timezone.utc)


# ---- Checking and re-encoding -----------------------------------------------------------------

class Unprocessable(Exception):
    """ffmpeg could not finish. `retry` is True when it ran out of time or memory (not a bad file)."""

    def __init__(self, message, retry=False):
        super().__init__(message)
        self.message, self.retry = message, retry


def probe(path):
    """Read the real format with ffprobe. Returns {'width', 'height', 'duration'} or raises Error(400)."""
    _, ffprobe = _require_tools()
    try:
        done = subprocess.run([ffprobe, '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams',
                               '-protocol_whitelist', 'file', str(path)],
                              capture_output=True, timeout=PROBE_TIMEOUT, check=False)
        info = json.loads(done.stdout or b'{}') if done.returncode == 0 else {}
    except (subprocess.TimeoutExpired, OSError, ValueError):
        info = {}
    containers = set((info.get('format') or {}).get('format_name', '').split(','))
    video = next((s for s in info.get('streams') or [] if s.get('codec_type') == 'video'
                  and not (s.get('disposition') or {}).get('attached_pic')), None)
    if not containers & CONTAINERS or video is None or video.get('codec_name') not in VIDEO_CODECS:
        raise Error(400, UNREADABLE)
    try:
        width, height = int(video.get('width') or 0), int(video.get('height') or 0)
        duration = float((info.get('format') or {}).get('duration') or video.get('duration') or 0)
    except (TypeError, ValueError):
        raise Error(400, UNREADABLE) from None
    if width <= 0 or height <= 0 or duration <= 0:
        raise Error(400, UNREADABLE)
    if max(width, height) > MAX_INPUT_SIDE or width * height > MAX_INPUT_PIXELS:
        raise Error(400, '视频分辨率太高，请选择 4K 以下的视频。')
    if duration > MAX_SECONDS + 0.5:
        raise Error(400, f'视频不能超过 {MAX_SECONDS} 秒。')
    return {'width': width, 'height': height, 'duration': duration}


def _run(command, timeout):
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise Unprocessable('视频处理超时，请换一个较短或较小的视频。', retry=True) from None
    if done.returncode < 0:  # killed, usually by the worker's memory limit
        raise Unprocessable('视频太大或太复杂，无法处理，请换一个视频。', retry=True)
    if done.returncode != 0:
        raise Unprocessable(UNREADABLE)
    return done.stdout


def transcode(source, target):
    """Re-encode to H.264/AAC MP4 without any metadata, then make a clean JPEG poster.
    Returns (poster_jpeg, {'width', 'height', 'duration'} of the result)."""
    ffmpeg, _ = _require_tools()
    fit = (f"scale=w='min({OUTPUT_SIDE},iw)':h='min({OUTPUT_SIDE},ih)'"
           ":force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p")
    _run([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-threads', '1',
          '-protocol_whitelist', 'file', '-i', str(source),
          '-map', '0:v:0', '-map', '0:a:0?', '-t', str(MAX_SECONDS + 1),
          '-map_metadata', '-1', '-map_metadata:s:v', '-1', '-map_metadata:s:a', '-1', '-map_chapters', '-1',
          '-sn', '-dn', '-vf', fit, '-fpsmax', str(OUTPUT_FPS),
          '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '28', '-maxrate', '2M', '-bufsize', '4M',
          '-profile:v', 'high', '-threads', '1', '-c:a', 'aac', '-b:a', '96k', '-ac', '2',
          '-movflags', '+faststart', '-fflags', '+bitexact', '-flags:v', '+bitexact', '-flags:a', '+bitexact',
          '-f', 'mp4', str(target)], ENCODE_TIMEOUT)
    try:
        result = probe(target)
    except Error:
        raise Unprocessable(UNREADABLE) from None
    moment = min(1.0, result['duration'] / 2)
    frame = _run([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-ss', f'{moment:.2f}',
                  '-protocol_whitelist', 'file,pipe', '-i', str(target),
                  '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', 'pipe:1'], PROBE_TIMEOUT)
    try:
        with Image.open(io.BytesIO(frame)) as image:
            image.thumbnail((POSTER_SIDE, POSTER_SIDE))
            clean = Image.new('RGB', image.size)  # fresh buffer: no metadata at all
            clean.paste(image.convert('RGB'))
    except (OSError, ValueError, SyntaxError):
        raise Unprocessable(UNREADABLE) from None
    poster = io.BytesIO()
    clean.save(poster, 'JPEG', quality=80, optimize=True)
    return poster.getvalue(), result


# ---- Views ------------------------------------------------------------------------------------

def view(video, me=None):
    shown = {'id': video.id, 'status': video.status, 'width': video.width, 'height': video.height,
             'duration': round(video.duration_ms / 1000, 1)}
    if video.status == 'uploading':
        shown.update(received=video.received, size=video.size)
    if video.status == 'failed' and me == video.owner:
        shown['error'] = video.failure
    return shown


def views_for(posts):
    """{post id: video view} for a page of posts, in one query. Only ready videos are attached."""
    from .models import SquareVideo
    return {v.post_id: view(v) for v in SquareVideo.objects.filter(post__in=posts, status='ready')}


# ---- Upload: start, pieces, complete, status, cancel ------------------------------------------

def _own_unposted(me, video_id, app, lock=True):
    from .models import SquareVideo
    query = SquareVideo.objects.filter(pk=str(video_id)[:36], owner=me, post__isnull=True, expires_at__gt=_now(app))
    video = (query.select_for_update() if lock else query).first()
    if video is None:
        raise Error(404, '视频不存在或已过期，请重新选择。')
    return video


def start(app, db, me, payload):
    from .models import SquareVideo
    from .square import _require_published
    _require_published(db, me)
    _require_tools()
    size = payload.get('size')
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise Error(400, '请选择一个视频。')
    if size > MAX_UPLOAD_BYTES:
        raise Error(413, '视频不能超过 50 MB。')
    unposted = SquareVideo.objects.filter(owner=me, post__isnull=True, expires_at__gt=_now(app)).exclude(status='failed')
    if unposted.count() >= MAX_UNPOSTED:
        raise Error(409, '你还有未发布的视频，请先发布或取消。')
    app.rate(db, 'video-hour:' + me, PER_HOUR, 3600)
    app.rate(db, 'video-day:' + me, PER_DAY, 86400)
    video = SquareVideo.objects.create(id=uid(), owner=me, size=size, expires_at=_now(app) + UNUSED_LIFETIME)
    _part(app, video.id).touch(mode=0o600)
    return {'video': view(video, me), 'chunk_bytes': CHUNK_BYTES}


def chunk(app, db, me, video_id, payload):
    """Append one piece at `offset`. A retried piece is safe: anything past `received` is cut first."""
    raw = payload.get('_raw', b'')
    try:
        offset = int(payload.get('offset'))
    except (TypeError, ValueError):
        raise Error(400, '参数无效。') from None
    video = _own_unposted(me, video_id, app)
    if video.status != 'uploading':
        raise Error(409, '这个视频已经上传完成。')
    if offset != video.received:
        raise Error(409, '上传位置不一致，请继续上传。')
    if not raw or len(raw) > CHUNK_BYTES or video.received + len(raw) > video.size:
        raise Error(400, '上传内容无效。')
    part = _part(app, video.id)
    if not part.is_file():
        raise Error(404, '视频不存在或已过期，请重新选择。')
    with part.open('r+b') as stream:
        stream.truncate(video.received)
        stream.seek(video.received)
        stream.write(raw)
    video.received += len(raw)
    video.save(update_fields=['received'])
    return {'video': view(video, me)}


def complete(app, db, me, video_id, payload):
    """All pieces are in: check the real format and length, then queue it for the video worker."""
    video = _own_unposted(me, video_id, app)
    if video.status != 'uploading' or video.received != video.size:
        raise Error(409, '视频还没有上传完。')
    part = _part(app, video.id)
    try:
        info = probe(part)
    except Error as refused:  # saved as "failed" (an error response would roll the change back)
        video.status, video.failure = 'failed', refused.message[:120]
        video.save(update_fields=['status', 'failure'])
        transaction.on_commit(lambda: part.unlink(missing_ok=True))
        return {'video': view(video, me)}
    video.status, video.width, video.height = 'processing', info['width'], info['height']
    video.duration_ms = int(info['duration'] * 1000)
    video.save(update_fields=['status', 'width', 'height', 'duration_ms'])
    transaction.on_commit(lambda: kick(app))
    return {'video': view(video, me)}


def status(app, db, me, video_id):
    return {'video': view(_own_unposted(me, video_id, app, lock=False), me)}


def cancel(app, db, me, video_id):
    video = _own_unposted(me, video_id, app)
    delete(app, type(video).objects.filter(pk=video.id))
    return {'deleted': True}


# ---- Posting ----------------------------------------------------------------------------------

def take(app, me, value):
    """Validate a video id sent with a new post: the sender's own, ready, unposted, unexpired upload."""
    from .models import SquareVideo
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != 36:
        raise Error(400, '视频参数无效。')
    video = SquareVideo.objects.select_for_update().filter(
        pk=value, owner=me, post__isnull=True, status='ready', expires_at__gt=_now(app)).first()
    if video is None:
        raise Error(409, '视频还在处理或已过期，请稍后再试。')
    return video


def attach(video, post):
    video.post, video.expires_at = post, None
    video.save(update_fields=['post', 'expires_at'])


# ---- Background worker ------------------------------------------------------------------------

def _fail(app, video_id, message, attempts=None, claimed_until=None):
    from .models import SquareVideo
    filters = {'pk': video_id, 'status': 'processing'}
    if attempts is not None:
        filters['attempts'] = attempts
    if claimed_until is not None:
        filters['locked_until'] = claimed_until
    with transaction.atomic():
        updated = SquareVideo.objects.filter(**filters).update(
            status='failed', failure=message[:120], locked_until=None)
    if updated > 0:
        _part(app, video_id).unlink(missing_ok=True)


def process_next(app):
    """Re-encode the oldest queued video. Returns False when the queue is empty."""
    from .models import SquareVideo
    now = _now(app)
    lease_until = now + LEASE_LIFETIME
    claimable = Q(locked_until__isnull=True) | Q(locked_until__lte=now)
    with transaction.atomic():
        while True:
            query = SquareVideo.objects.filter(status='processing').filter(claimable).order_by('created_at')
            if connection.vendor == 'postgresql':
                query = query.select_for_update(skip_locked=True)
            candidate = query.first()
            if candidate is None:
                return False
            claimed = SquareVideo.objects.filter(pk=candidate.id, status='processing').filter(claimable).update(
                attempts=F('attempts') + 1, locked_until=lease_until)
            if claimed == 0:
                continue
            candidate.refresh_from_db(fields=['attempts', 'locked_until'])
            video_id, attempts, claimed_until = candidate.id, candidate.attempts, candidate.locked_until
            break
    source = _part(app, video_id)
    if attempts > MAX_ATTEMPTS or not source.is_file():
        _fail(app, video_id, '视频处理失败，请换一个视频再试。', attempts=attempts, claimed_until=claimed_until)
        return True
    work = Path(tempfile.mkdtemp(prefix='work-', dir=_incoming(app)))
    try:
        target = work / 'video.mp4'
        try:
            poster, result = transcode(source, target)
        except Unprocessable as problem:
            if not problem.retry or attempts >= MAX_ATTEMPTS:
                _fail(app, video_id, problem.message, attempts=attempts, claimed_until=claimed_until)
            else:
                SquareVideo.objects.filter(
                    pk=video_id, status='processing', attempts=attempts, locked_until=claimed_until
                ).update(locked_until=None)
            return True  # a retry stays queued
        video_store, poster_store = stores(app)
        with transaction.atomic():
            video = SquareVideo.objects.select_for_update().filter(
                pk=video_id, status='processing', attempts=attempts, locked_until=claimed_until).first()
            if video is None:  # cancelled, expired, or reclaimed by another worker
                return True
            video_store.put_file(video.id, target)
            poster_store.put(video.id, poster)
            video.status, video.width, video.height = 'ready', result['width'], result['height']
            video.duration_ms = int(result['duration'] * 1000)
            video.locked_until = None
            if video.post_id is None:
                video.expires_at = max(video.expires_at or _now(app), _now(app) + timedelta(hours=1))
            video.save(update_fields=['status', 'width', 'height', 'duration_ms', 'expires_at', 'locked_until'])
        source.unlink(missing_ok=True)
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)


_inline = threading.Lock()


def kick(app):
    """In development (CAMPUS_VIDEO_WORKER=inline, the default there), process the queue in a thread.
    In production the separate samewave-video service does this."""
    mode = os.environ.get('CAMPUS_VIDEO_WORKER') or ('inline' if getattr(app, 'dev', False) else 'service')
    if mode != 'inline':
        return

    def work():
        if not _inline.acquire(blocking=False):
            return
        try:
            while process_next(app):
                pass
        except Exception as exc:  # keep the development server running
            logger.error('Video processing failed: %s', type(exc).__name__)
        finally:
            _inline.release()
            connection.close()
    threading.Thread(target=work, daemon=True, name='campus-video').start()


# ---- Serving ----------------------------------------------------------------------------------

def serve(app, db, me, video_id, payload):
    """The poster or the MP4, only if this verified student may see the post it belongs to."""
    from .models import SquareVideo
    kind = payload.get('kind', 'video')
    if kind not in ('video', 'poster') or len(video_id) != 36:
        raise Error(404, NOT_VISIBLE)
    video = SquareVideo.objects.select_related('post').filter(pk=video_id, status='ready').first()
    if video is None:
        raise Error(404, NOT_VISIBLE)
    if video.post_id:
        author, gone = video.post.author, video.post.removed
    else:
        author, gone = video.owner, video.owner != me  # an unposted upload: its owner only
    if gone or not (author == me or app.visible(db, me, author)):
        raise Error(404, NOT_VISIBLE)
    video_store, poster_store = stores(app)
    if kind == 'poster':
        data = poster_store.get(video.id)
        if data is None:
            raise Error(404, NOT_VISIBLE)
        return {'_image': data, '_cache': 'private, max-age=3600'}
    opened = video_store.open(video.id)
    if opened is None:
        raise Error(404, NOT_VISIBLE)
    size, stream = opened
    return {'_stream': stream, '_size': size, '_type': 'video/mp4', '_range': payload.get('_range', ''),
            '_cache': 'private, max-age=3600'}


def byte_range(header, size):
    """(start, end, partial) for a Range header, capped at PLAY_SLICE bytes; None if unsatisfiable."""
    if not header:
        return 0, size - 1, False
    unit, _, spec = header.partition('=')
    if unit.strip() != 'bytes' or ',' in spec:
        return None
    first, _, last = spec.strip().partition('-')
    try:
        if first == '':
            length = int(last)
            if length <= 0:
                return None
            start, end = max(size - length, 0), size - 1
        else:
            start = int(first)
            end = int(last) if last else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1, start + PLAY_SLICE - 1), True


# ---- Deleting and housekeeping ----------------------------------------------------------------

def _remove_files(app, video_ids):
    """Delete the MP4, poster and any upload pieces once the database change is committed."""
    video_ids = list(video_ids)
    if not video_ids:
        return

    def remove():
        for store in stores(app):
            for video_id in video_ids:
                store.delete(video_id)
        for video_id in video_ids:
            _part(app, video_id).unlink(missing_ok=True)
    transaction.on_commit(remove)


def delete(app, queryset):
    """Delete these SquareVideo rows and their files."""
    ids = list(queryset.values_list('id', flat=True))
    queryset.delete()
    _remove_files(app, ids)
    return ids


def cleanup(app):
    """Hourly: delete unposted uploads after 2 hours, then files and pieces without a video row."""
    from .models import SquareVideo
    from server.photo_store import PHOTO_ID
    delete(app, SquareVideo.objects.filter(post__isnull=True, expires_at__lte=_now(app)))
    on_disk = [(store, list(store.ids())) for store in stores(app)]
    pieces = list(_incoming(app).glob('*.part'))
    known = set(SquareVideo.objects.values_list('id', flat=True))
    for store, video_ids in on_disk:
        for video_id in video_ids:
            if video_id not in known:
                store.delete(video_id)
    for piece in pieces:
        if not PHOTO_ID.match(piece.stem) or piece.stem not in known:
            piece.unlink(missing_ok=True)
    cutoff = app.clock() - 86400  # work folders left by a stopped worker
    for work in _incoming(app).glob('work-*'):
        if work.is_dir() and work.stat().st_mtime < cutoff:
            shutil.rmtree(work, ignore_errors=True)
