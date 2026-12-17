"""Owner review queue: access control, decisions, audit and privacy."""
import io
import os
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from .test_api import StudentApiFixture

POLICY = {'MINIMUM_AGE': '18', 'VERIFICATION_POLICY': 'TEST_ONLY_MANUAL_REVIEW'}


class ModerationTest(StudentApiFixture, TestCase):
    def setUp(self):
        super().setUp()
        stub = patch('campus.moderation.get_service', return_value=self.app)
        stub.start()
        self.addCleanup(stub.stop)
        # Start from "no product rules configured", whatever the developer's shell has set.
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in POLICY:
            os.environ.pop(name, None)
        users = get_user_model().objects
        self.owner = users.create_superuser(username='owner-test', email='owner@example.test', password='Test-only-8v$93k')
        self.staff = users.create_user(username='staff-test', password='Test-only-8v$93k', is_staff=True)
        self.admin = Client(enforce_csrf_checks=True)
        self.admin.force_login(self.owner)

    def decide(self, action, target, client=None):
        client = client or self.admin
        token = client.get('/admin/moderation/').cookies.get('csrftoken')
        token = token.value if token else client.cookies['csrftoken'].value
        return client.post('/admin/moderation/decide/', {'action': action, 'target': target, 'csrfmiddlewaretoken': token})

    def student(self, email='student@example.test'):
        self.login(email)
        self.assertEqual(self.save().status_code, 200)
        return self.request('/me').json()['user']['id']

    def actions(self, name):
        with self.app.db.transaction() as db:
            return [r['target'] for r in db.execute('SELECT target FROM audit_logs WHERE actor=? AND action=?', ('admin:owner-test', name)).fetchall()]

    def test_only_the_owner_can_open_or_act(self):
        self.assertEqual(Client().get('/admin/moderation/').status_code, 302)
        self.assertEqual(self.client.get('/admin/moderation/').status_code, 302)  # student session is not an admin login
        staff = Client(enforce_csrf_checks=True)
        staff.force_login(self.staff)
        self.assertEqual(staff.get('/admin/moderation/').status_code, 403)
        self.assertEqual(staff.post('/admin/moderation/decide/', {'action': 'ban-user', 'target': 'x'}).status_code, 403)
        self.assertEqual(staff.get('/admin/moderation/photo/' + '0' * 32 + '/').status_code, 403)
        self.assertEqual(self.admin.post('/admin/moderation/decide/', {'action': 'ban-user', 'target': 'x'}).status_code, 403)  # no CSRF token
        page = self.admin.get('/admin/moderation/')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page['X-Frame-Options'], 'SAMEORIGIN')
        self.assertIn('no-store', page['Cache-Control'])
        self.assertEqual(self.actions('queues.viewed'), ['queues'])

    def test_verification_is_reviewed_on_the_web_and_respects_policy(self):
        user = self.student()
        self.assertEqual(self.request('/me/verification', 'POST').status_code, 200)
        page = self.admin.get('/admin/moderation/').content.decode()
        for expected in ('student@example.test', 'TEST-001', '同频同学', '尚未配置 VERIFICATION_POLICY'):
            self.assertIn(expected, page)
        self.assertNotIn('+60123456789', page)  # contacts are not needed for review
        self.assertNotIn('campus_test', page)
        self.assertEqual(self.decide('approve-user', user).status_code, 302)  # refused: no policy configured
        self.assertEqual(self.request('/me').json()['verification']['status'], 'pending')
        with patch.dict(os.environ, POLICY):
            self.decide('approve-user', user)
            self.assertEqual(self.request('/me').json()['verification']['status'], 'approved')
            self.assertEqual(self.request('/me/profile/publish', 'POST').status_code, 200)
        self.assertEqual(self.actions('approve-user'), [user])
        self.assertNotIn('TEST-001', self.admin.get('/admin/moderation/').content.decode())

    def test_a_new_account_waits_in_the_queue_with_only_its_email(self):
        # Sign in first, approval second, profile last (owner-confirmed 2026-12-10).
        self.login('newcomer@example.test')
        user = self.request('/me').json()['user']['id']
        page = self.admin.get('/admin/moderation/').content.decode()
        self.assertIn('newcomer@example.test', page)
        self.assertIn(user, page)
        with patch.dict(os.environ, POLICY):
            self.assertEqual(self.decide('approve-user', user).status_code, 302)
            self.assertEqual(self.request('/me').json()['verification']['status'], 'approved')
        self.assertNotIn('newcomer@example.test', self.admin.get('/admin/moderation/').content.decode())

    def test_photo_is_shown_only_to_the_owner_and_can_be_approved_or_rejected(self):
        self.student()
        ids = []
        for _ in range(2):
            photo = self.request('/media/upload-intents', 'POST', {'kind': 'photo'}).json()['id']
            image = io.BytesIO(); Image.new('RGB', (10, 10), 'green').save(image, format='PNG')
            with self.captureOnCommitCallbacks(execute=True):
                done = self.client.post('/api/v1/media/' + photo + '/complete', data=image.getvalue(), content_type='image/png',
                                        HTTP_X_CSRFTOKEN=self.django_csrf, HTTP_X_CAMPUS_CSRF=self.csrf, **self.origin)
            self.assertEqual(done.status_code, 200)
            ids.append(photo)
        # Uploads are approved on arrival; put both back in the queue to exercise the review.
        with self.app.db.transaction() as db:
            for media_id in ids:
                db.execute("UPDATE media SET status='processing' WHERE id=?", (media_id,))
        queue = self.admin.get('/admin/moderation/').content.decode()
        for media_id in ids:
            self.assertIn('/admin/moderation/photo/' + media_id + '/', queue)
        shown = self.admin.get('/admin/moderation/photo/' + ids[0] + '/')
        self.assertEqual((shown.status_code, shown['Content-Type']), (200, 'image/jpeg'))
        self.assertIn('no-store', shown['Cache-Control'])
        self.assertEqual(Client().get('/admin/moderation/photo/' + ids[0] + '/').status_code, 302)
        for bad in ('..%2F..%2Fprofile.key', 'profile.key', '0' * 32):
            self.assertEqual(self.admin.get('/admin/moderation/photo/' + bad + '/').status_code, 404)
        self.decide('approve-photo', ids[0]); self.decide('reject-photo', ids[1])
        status = {m['id']: m['status'] for m in self.request('/me').json()['media']}
        self.assertEqual(status, {ids[0]: 'approved', ids[1]: 'rejected'})
        self.assertEqual(self.actions('photo.reviewed'), [ids[0]])
        queue = self.admin.get('/admin/moderation/').content.decode()
        for media_id in ids:
            self.assertNotIn(media_id, queue)

    def test_report_is_decrypted_for_review_resolved_and_can_lead_to_a_ban(self):
        with patch.dict(os.environ, POLICY):
            target = self.student('target@example.test')
            self.request('/me/verification', 'POST'); self.decide('approve-user', target); self.request('/me/profile/publish', 'POST')
            target_client, target_csrf = self.client, self.csrf
            self.client = Client(enforce_csrf_checks=True)
            self.django_csrf = self.client.get('/api/v1/config').json()['django_csrf']
            self.login('reporter@example.test')
            me = self.request('/me').json()
            self.request('/me/profile', 'PATCH', {'version': me['version'], 'profile': {'nickname': '举报同学', 'age': 22},
                         'private': {'student_id': 'TEST-002', 'whatsapp': '+60123456780', 'instagram': 'reporter_test'}})
            self.request('/me/verification', 'POST'); self.decide('approve-user', me['user']['id'])
            self.assertEqual(self.request('/reports', 'POST', {'target_id': target, 'category': 'harassment', 'details': '测试举报内容 <b>x</b>'}).status_code, 200)
        page = self.admin.get('/admin/moderation/').content.decode()
        self.assertIn('测试举报内容 &lt;b&gt;x&lt;/b&gt;', page)  # shown decrypted and HTML-escaped
        self.assertIn('同频同学', page); self.assertIn('举报同学', page)
        with self.app.db.transaction() as db:
            report = db.execute('SELECT id,details FROM reports').fetchone()
        self.assertNotIn('测试举报内容', report['details'])  # still encrypted at rest
        self.decide('ban-user', target)
        self.assertEqual(target_client.get('/api/v1/me').status_code, 401)  # banned: sessions revoked
        self.decide('resolve-report', report['id'])
        self.assertNotIn('测试举报内容', self.admin.get('/admin/moderation/').content.decode())
        self.assertEqual(self.actions('resolve-report'), [report['id']])
        for action, bad_target in (('delete-everything', target), ('resolve-report', ''), ('resolve-report', 'x' * 65), ('resolve-report', 'missing')):
            self.assertEqual(self.decide(action, bad_target).status_code, 302)
