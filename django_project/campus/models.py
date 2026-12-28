"""Native ORM schema for future student-profile migration, separate from admin users."""
import re
import uuid
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from .fields import EncryptedTextField
from .services import get_service
from .validators import validate_interests, validate_photo_ids


class UserInformationQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('请通过用户信息实例保存，以执行校验、加密和学号去重。')

    def bulk_create(self, *args, **kwargs):
        raise ValidationError('用户信息不支持绕过实例校验的批量创建。')

    def bulk_update(self, *args, **kwargs):
        raise ValidationError('用户信息不支持绕过实例校验的批量更新。')


class UserInformation(models.Model):
    objects = UserInformationQuerySet.as_manager()
    id = models.UUIDField('用户编号', primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField('邮箱（私密）', max_length=254, unique=True)
    campus = models.CharField('校园编号', max_length=32, default='unm')
    nickname = models.CharField('昵称', max_length=30, blank=True, default='')
    age = models.PositiveSmallIntegerField('年龄', null=True, blank=True,
                                         validators=[MinValueValidator(1), MaxValueValidator(120)])
    country = models.CharField('国家或地区', max_length=50, blank=True, default='')
    zodiac = models.CharField('星座', max_length=10, blank=True, default='')
    mbti = models.CharField('MBTI', max_length=4, blank=True, default='')
    major = models.CharField('专业', max_length=80, blank=True, default='')
    year = models.CharField('年级', max_length=20, blank=True, default='')
    bio = models.TextField('个人介绍', max_length=500, blank=True, default='')
    interests = models.JSONField('兴趣爱好', default=list, blank=True, validators=[validate_interests])
    country_visible = models.BooleanField('公开国家或地区', default=False)
    zodiac_visible = models.BooleanField('公开星座', default=False)
    student_id = EncryptedTextField('学生 ID（加密）', max_length=40, blank=True, default='')
    student_id_hash = models.CharField('学号去重摘要', max_length=64, unique=True,
                                      null=True, blank=True, editable=False)
    whatsapp = EncryptedTextField('微信号（加密）', max_length=30, blank=True, default='',
                                  validators=[RegexValidator(r'^[A-Za-z0-9_.+-]{1,30}$', '微信号格式无效。')])
    instagram = EncryptedTextField('抖音号（加密）', max_length=30, blank=True, default='',
                                   validators=[RegexValidator(r'^[A-Za-z0-9._-]{1,30}$', '抖音号格式无效。')])
    avatar_media_id = models.UUIDField('头像引用', null=True, blank=True)
    photo_media_ids = models.JSONField('生活照片引用', default=list, blank=True, validators=[validate_photo_ids])
    version = models.PositiveIntegerField('资料版本', default=0)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        db_table = '用户信息'
        verbose_name = '用户信息'
        verbose_name_plural = '用户信息'
        ordering = ['-created_at']
        constraints = [models.CheckConstraint(
            condition=models.Q(age__isnull=True) | models.Q(age__gte=1, age__lte=120),
            name='campus_userinfo_age_range')]

    def clean(self):
        super().clean()
        # Drafts may be incomplete; publishing and media authorization remain
        # in the existing domain service, not in this new table.
        validate_interests(self.interests)
        validate_photo_ids(self.photo_media_ids)

    def save(self, *args, **kwargs):
        # Partial updates and bulk operations need a dedicated migration plan;
        # disallow partial save to keep the keyed digest aligned with the ID.
        if kwargs.get('update_fields') is not None:
            raise ValidationError('用户信息需完整保存，以保持学号摘要与加密字段一致。')
        self.email = self.email.strip().lower()
        for name in ('nickname', 'country', 'zodiac', 'mbti', 'major', 'year', 'bio', 'student_id', 'whatsapp', 'instagram'):
            value = getattr(self, name)
            if isinstance(value, str):
                setattr(self, name, value.strip())
        if isinstance(self.mbti, str):
            self.mbti = self.mbti.upper()
        if isinstance(self.instagram, str):
            self.instagram = self.instagram.removeprefix('@')
        # Validate the raw list before normalization so invalid types/lengths
        # cannot be hidden by deduplication.
        validate_interests(self.interests)
        if self.age is not None and type(self.age) is not int:
            raise ValidationError({'age': '年龄必须为整数。'})
        seen, normalized = set(), []
        for item in self.interests:
            item = ' '.join(item.split())
            if item.casefold() not in seen:
                normalized.append(item)
                seen.add(item.casefold())
        self.interests = normalized
        self.student_id_hash = get_service().keyed(self.campus + ':' + self.student_id.casefold()) if self.student_id else None
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'用户信息 {self.pk}'


class Like(models.Model):
    """One student liking another. Private until both directions exist (a mutual match).

    Account ids are stored as plain text because accounts still live in the legacy
    student tables; rows are removed in code on block and on account deletion.
    """
    from_user = models.CharField('发出者', max_length=64)
    to_user = models.CharField('接收者', max_length=64)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_like'
        verbose_name = '喜欢'
        verbose_name_plural = '喜欢'
        constraints = [
            models.UniqueConstraint(fields=['from_user', 'to_user'], name='campus_like_once'),
            models.CheckConstraint(condition=~models.Q(from_user=models.F('to_user')), name='campus_like_not_self'),
        ]
        indexes = [models.Index(fields=['to_user'], name='campus_like_to_user')]


class Message(models.Model):
    """One chat message between two matched students. `body` holds ciphertext, never plain text."""
    user_a = models.CharField('成员（较小编号）', max_length=64)
    user_b = models.CharField('成员（较大编号）', max_length=64)
    sender = models.CharField('发送者', max_length=64)
    body = models.TextField('消息密文')
    # Set when the message is an invitation to an event; the event may later be cancelled or deleted.
    event_id = models.BigIntegerField('邀请的活动', null=True, blank=True)
    created_at = models.DateTimeField('发送时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_message'
        verbose_name = '聊天消息'
        verbose_name_plural = '聊天消息'
        indexes = [models.Index(fields=['user_a', 'user_b', 'id'], name='campus_message_thread')]


class ChatRead(models.Model):
    """The newest message a student has seen in one conversation."""
    user = models.CharField('读者', max_length=64)
    peer = models.CharField('对方', max_length=64)
    last_read = models.BigIntegerField('已读到的消息编号', default=0)

    class Meta:
        db_table = 'campus_chat_read'
        constraints = [models.UniqueConstraint(fields=['user', 'peer'], name='campus_chat_read_once')]


class ContactShare(models.Model):
    """A student's own choice to show one contact channel to one match."""
    from_user = models.CharField('共享者', max_length=64)
    to_user = models.CharField('可见者', max_length=64)
    channel = models.CharField('渠道', max_length=16)
    created_at = models.DateTimeField('共享时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_contact_share'
        constraints = [models.UniqueConstraint(fields=['from_user', 'to_user', 'channel'], name='campus_contact_share_once')]


class Post(models.Model):
    """A public post on the campus Square. `removed` hides it without losing the audit trail."""
    author = models.CharField('作者', max_length=64, db_index=True)
    body = models.TextField('正文', max_length=500, blank=True)
    tags = models.JSONField('兴趣标签', default=list, blank=True)
    removed = models.BooleanField('已删除', default=False)
    created_at = models.DateTimeField('发布时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_post'
        verbose_name = '广场帖子'
        verbose_name_plural = '广场帖子'


class PostLike(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='likes')
    user = models.CharField('点赞者', max_length=64, db_index=True)

    class Meta:
        db_table = 'campus_post_like'
        constraints = [models.UniqueConstraint(fields=['post', 'user'], name='campus_post_like_once')]


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    author = models.CharField('作者', max_length=64, db_index=True)
    body = models.TextField('正文', max_length=300)
    removed = models.BooleanField('已删除', default=False)
    created_at = models.DateTimeField('发布时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_comment'
        verbose_name = '广场评论'
        verbose_name_plural = '广场评论'


class PostReport(models.Model):
    """Links a report in the legacy reports table to the post it is about."""
    report_id = models.CharField('举报编号', max_length=64, unique=True)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='reports')

    class Meta:
        db_table = 'campus_post_report'


class RoomMessage(models.Model):
    """One line in the live campus room. Old lines are trimmed by the clean-up job."""
    author = models.CharField('作者', max_length=64, db_index=True)
    body = models.TextField('正文', max_length=300, blank=True)
    created_at = models.DateTimeField('发送时间', auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'campus_room_message'
        verbose_name = '广场聊天室消息'
        verbose_name_plural = '广场聊天室消息'


class RoomMessageReport(models.Model):
    """Links a report in the legacy reports table to the live-room message it is about."""
    report_id = models.CharField('举报编号', max_length=64, unique=True)
    message = models.ForeignKey(RoomMessage, on_delete=models.CASCADE, related_name='reports')

    class Meta:
        db_table = 'campus_room_message_report'


class SquarePicture(models.Model):
    """A picture on a Square post (up to 4) or a live-room message (1). The files (full view and
    thumbnail) live in the swappable picture stores, not in the database; see campus/pictures.py.
    An upload starts unattached with an expiry and is attached when the post or message is sent."""
    id = models.CharField('编号', max_length=36, primary_key=True)
    owner = models.CharField('上传者', max_length=64, db_index=True)
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name='pictures')
    room_message = models.ForeignKey(RoomMessage, null=True, blank=True, on_delete=models.CASCADE, related_name='pictures')
    position = models.PositiveSmallIntegerField('顺序', default=0)
    width = models.PositiveSmallIntegerField('宽')
    height = models.PositiveSmallIntegerField('高')
    created_at = models.DateTimeField('上传时间', auto_now_add=True)
    expires_at = models.DateTimeField('未使用到期', null=True, blank=True, db_index=True)

    class Meta:
        db_table = 'campus_square_picture'
        verbose_name = '广场图片'
        verbose_name_plural = '广场图片'


class SquareVideo(models.Model):
    """A video on a Square post (one per post). Owner-confirmed 2026-12-09; see campus/videos.py.
    It is uploaded in pieces (status "uploading"), checked and queued ("processing"), re-encoded by
    the background video worker ("ready") or refused ("failed"). The files (MP4 and poster frame)
    live in the swappable stores, not in the database. Until it is posted it has an expiry."""
    STATUSES = [('uploading', '上传中'), ('processing', '处理中'), ('ready', '可发布'), ('failed', '处理失败')]
    id = models.CharField('编号', max_length=36, primary_key=True)
    owner = models.CharField('上传者', max_length=64, db_index=True)
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name='videos')
    status = models.CharField('状态', max_length=12, choices=STATUSES, default='uploading', db_index=True)
    size = models.PositiveIntegerField('上传大小（字节）')
    received = models.PositiveIntegerField('已收到（字节）', default=0)
    width = models.PositiveSmallIntegerField('宽', default=0)
    height = models.PositiveSmallIntegerField('高', default=0)
    duration_ms = models.PositiveIntegerField('时长（毫秒）', default=0)
    attempts = models.PositiveSmallIntegerField('处理次数', default=0)
    failure = models.CharField('失败原因', max_length=120, blank=True, default='')
    locked_until = models.DateTimeField('转码租约到期', null=True, blank=True, db_index=True)
    created_at = models.DateTimeField('上传时间', auto_now_add=True)
    expires_at = models.DateTimeField('未使用到期', null=True, blank=True, db_index=True)

    class Meta:
        db_table = 'campus_square_video'
        verbose_name = '广场视频'
        verbose_name_plural = '广场视频'


class Event(models.Model):
    """An open meetup hosted by a student. `cancelled` hides it without losing the audit trail."""
    host = models.CharField('发起人', max_length=64, db_index=True)
    title = models.CharField('标题', max_length=60)
    kind = models.CharField('类型', max_length=16)
    description = models.TextField('说明', max_length=500, blank=True, default='')
    place = models.CharField('地点', max_length=100)
    starts_at = models.DateTimeField('开始时间', db_index=True)
    capacity = models.PositiveSmallIntegerField('人数上限（含发起人）')
    tags = models.JSONField('兴趣标签', default=list, blank=True)
    cancelled = models.BooleanField('已取消', default=False)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_event'
        verbose_name = '活动'
        verbose_name_plural = '活动'


class EventMember(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='members')
    user = models.CharField('成员', max_length=64, db_index=True)
    joined_at = models.DateTimeField('加入时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_event_member'
        constraints = [models.UniqueConstraint(fields=['event', 'user'], name='campus_event_member_once')]


class EventMessage(models.Model):
    """One line in an event's group chat, visible to its members only."""
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='messages')
    author = models.CharField('作者', max_length=64, db_index=True)
    body = models.TextField('正文', max_length=300)
    created_at = models.DateTimeField('发送时间', auto_now_add=True)

    class Meta:
        db_table = 'campus_event_message'


class Presence(models.Model):
    """A student's opt-in, temporary, coarse position for Nearby. Never exact coordinates:
    only a ~200 m cell, computed after a random per-session shift (see nearby.py)."""
    user = models.CharField('用户', max_length=64, unique=True)
    cell_lat = models.IntegerField('纬度网格')
    cell_lng = models.IntegerField('经度网格')
    shift_lat = models.SmallIntegerField('本次随机偏移（纬度，米）', default=0)
    shift_lng = models.SmallIntegerField('本次随机偏移（经度，米）', default=0)
    expires_at = models.DateTimeField('到期时间', db_index=True)

    class Meta:
        db_table = 'campus_presence'
        indexes = [models.Index(fields=['cell_lat', 'cell_lng', 'expires_at'], name='presence_cell_fresh')]
        verbose_name = '附近位置'
        verbose_name_plural = '附近位置'


class StudentPenalty(models.Model):
    """Temporary penalty-box (小黑屋) restriction on a student account."""
    user = models.CharField('用户', max_length=64, primary_key=True)
    until = models.DateTimeField('解除时间', db_index=True)
    reason = models.CharField('原因', max_length=200, blank=True, default='')
    actor = models.CharField('操作人', max_length=64)
    created_at = models.DateTimeField('创建时间', auto_now=True)

    class Meta:
        db_table = 'campus_student_penalty'
        ordering = ['-until']
        verbose_name = '小黑屋记录'
        verbose_name_plural = '小黑屋记录'
