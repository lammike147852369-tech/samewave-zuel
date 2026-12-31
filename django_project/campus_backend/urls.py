from django.contrib import admin
from django.urls import include, path
from campus import moderation

urlpatterns = [
    # Owner operations console; declared before admin/ so the admin catch-all does not shadow it.
    path('admin/console/', moderation.console, name='campus-admin-console'),
    path('admin/dashboard/', moderation.dashboard, name='campus-admin-dashboard'),
    path('admin/students/', moderation.students, name='campus-admin-students'),
    path('admin/content/', moderation.content, name='campus-admin-content'),
    path('admin/audit/', moderation.audit_log, name='campus-admin-audit'),
    # Owner review queue; declared before admin/ so the admin catch-all does not shadow it.
    path('admin/moderation/', moderation.queue, name='campus-moderation'),
    path('admin/moderation/decide/', moderation.decide, name='campus-moderation-decide'),
    path('admin/moderation/photo/<str:media_id>/', moderation.photo, name='campus-moderation-photo'),
    path('admin/moderation/picture/<str:picture_id>/', moderation.picture, name='campus-moderation-picture'),
    path('admin/moderation/video/<str:video_id>/', moderation.video, name='campus-moderation-video'),
    path('admin/', admin.site.urls),
    path('', include('campus.urls')),
]
