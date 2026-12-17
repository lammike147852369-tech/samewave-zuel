"""Integration tests use disposable storage, Django CSRF, and the real domain service."""
import io
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from django.test import TestCase, Client, override_settings
from django.core.management import call_command
from .services import get_service
from .student_service import DjangoCampus
from .storage import DjangoDomainDatabase


class StudentApiFixture:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.mail = {}
        self.clock = [1800000000]
        self.app = DjangoCampus(self.temp.name, db_adapter=DjangoDomainDatabase(), mailer=lambda email, code: self.mail.update({email: code}),
                          clock=lambda:self.clock[0], development=True, mail_mode='development')
        self.stub = patch('campus.api.get_service', return_value=self.app)
        self.stub.start()
        self.addCleanup(self.stub.stop)
        for module in ('campus.models', 'campus.fields'):
            stub = patch(module + '.get_service', return_value=self.app)
            stub.start()
            self.addCleanup(stub.stop)
        self.client = Client(enforce_csrf_checks=True)
        self.origin = {'HTTP_ORIGIN':'http://testserver'}
        self.django_csrf = self.client.get('/api/v1/config').json()['django_csrf']
        self.csrf = ''

    def request(self, path, method='GET', data=None, client=None, csrf=None):
        client = client or self.client
        if method=='GET':
            return client.get('/api/v1'+path)
        return client.generic(method, '/api/v1'+path, json.dumps(data or {}), content_type='application/json',
                              HTTP_X_CSRFTOKEN=self.django_csrf, HTTP_X_CAMPUS_CSRF=self.csrf if csrf is None else csrf, **self.origin)

    def login(self, email='student@example.test'):
        self.assertEqual(self.request('/auth/email-code','POST',{'email':email}).status_code,200)
        response=self.request('/auth/verify','POST',{'email':email,'code':self.mail[email]})
        self.assertEqual(response.status_code,200)
        self.csrf=response.json()['csrf']
        return response

    def save(self):
        me=self.request('/me').json()
        return self.request('/me/profile','PATCH',{'version':me['version'],
             'profile':{'nickname':'同频同学','age':21,'country':'中国','country_visible':False,'interests':['观鸟','观鸟','黑胶唱片']},
             'private':{'student_id':'TEST-001','whatsapp':'+60123456789','instagram':'campus_test'}})

class StudentApiTest(StudentApiFixture, TestCase):
    def test_django_csrf_and_origin_protect_login_before_session(self):
        self.assertEqual(self.client.post('/api/v1/auth/email-code',data='{}',content_type='application/json').status_code,403)
        response=self.client.post('/api/v1/auth/email-code',data='{}',content_type='application/json',HTTP_X_CSRFTOKEN=self.django_csrf,HTTP_ORIGIN='https://evil.example')
        self.assertEqual(response.status_code,403)
        self.assertEqual(self.request('/me').status_code,401)
        self.assertEqual(self.request('/auth/email-code','POST',{'email':'invalid'}).status_code,400)
        config=self.request('/config')
        self.assertNotIn('code',config.json())
        self.assertIn('no-store',config['Cache-Control'])

    def test_login_save_reload_conflict_logout_and_replay(self):
        response=self.login()
        self.assertTrue(response.cookies['campus_session']['httponly'])
        self.assertEqual(response.cookies['campus_session']['samesite'],'Strict')
        self.assertNotIn('_session',response.json())
        saved=self.save()
        self.assertEqual(saved.status_code,200)
        self.assertEqual(saved.json()['profile']['interests'],['观鸟','黑胶唱片'])
        self.assertEqual(self.request('/me').json()['private']['student_id'],'TEST-001')
        self.assertEqual(self.request('/me/profile','PATCH',{'version':0,'profile':{}}).status_code,409)
        self.assertEqual(self.request('/me/profile','PATCH',{},csrf='wrong').status_code,403)
        self.assertEqual(self.request('/auth/logout','POST').status_code,200)
        self.assertEqual(self.request('/me').status_code,401)
        self.assertEqual(self.request('/auth/verify','POST',{'email':'student@example.test','code':self.mail['student@example.test']}).status_code,400)
        self.login()
        self.assertEqual(self.request('/me').json()['profile']['nickname'],'同频同学')

    def test_verification_policy_publication_and_private_field_boundaries(self):
        self.login(); self.save()
        self.assertEqual(self.request('/profiles').status_code,403)
        self.assertEqual(self.request('/me/verification','POST',{'status':'approved'}).status_code,400)
        self.assertEqual(self.request('/me/verification','POST').status_code,200)
        with patch.dict(os.environ,{'MINIMUM_AGE':''}):
            self.assertEqual(self.request('/me/profile/publish','POST').status_code,503)
        with patch.dict(os.environ,{'MINIMUM_AGE':'18','VERIFICATION_POLICY':'test only'}):
            me=self.request('/me').json(); self.app.moderate('approve-user',me['user']['id'],'test-operator')
            self.assertEqual(self.request('/me/profile/publish','POST').status_code,200)
            self.assertEqual(self.request('/profiles').json()['items'],[])
            with self.app.db.transaction() as db:
                public=self.app.public_profile(db,me['user']['id'])
            for field in ('email','student_id','whatsapp','instagram','country'):
                self.assertNotIn(field,public)

    def test_photo_processing_idor_and_removal(self):
        self.login()
        image=io.BytesIO(); Image.new('RGB',(10,10),'green').save(image,format='PNG')
        photo=self.request('/media/upload-intents','POST',{'kind':'photo'}).json()['id']
        with self.captureOnCommitCallbacks(execute=True):
            response=self.client.post('/api/v1/media/'+photo+'/complete',data=image.getvalue(),content_type='image/png',HTTP_X_CSRFTOKEN=self.django_csrf,HTTP_X_CAMPUS_CSRF=self.csrf,**self.origin)
        self.assertEqual(response.status_code,200)
        response=self.request('/media/'+photo)
        self.assertEqual(response['Content-Type'],'image/jpeg')
        self.assertEqual(response['Cache-Control'],'private, max-age=3600')
        other=Client(enforce_csrf_checks=True)
        self.assertEqual(self.request('/media/'+photo,client=other).status_code,401)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.request('/media/'+photo,'DELETE').status_code,200)
        self.assertEqual(self.request('/media/'+photo).status_code,404)

    def test_student_id_register_login_and_mbti_roundtrip(self):
        creds={'student_id':'Reg-Test_01','password':'Test-only-8v$93k'}
        response=self.request('/auth/register','POST',creds)
        self.assertEqual(response.status_code,200,response.content)
        self.csrf=response.json()['csrf']
        me=self.request('/me').json()
        saved=self.request('/me/profile','PATCH',{'version':me['version'],'profile':{'nickname':'注册同学','age':20,'mbti':' intp '}})
        self.assertEqual(saved.status_code,200,saved.content)
        self.assertEqual(self.request('/me').json()['profile']['mbti'],'INTP')
        bad=self.request('/me/profile','PATCH',{'version':self.request('/me').json()['version'],'profile':{'mbti':'XXXX'}})
        self.assertEqual(bad.status_code,400)
        self.assertEqual(self.request('/auth/register','POST',dict(creds,student_id='reg-test_01')).status_code,409)
        self.assertEqual(self.request('/auth/logout','POST').status_code,200)
        self.assertEqual(self.request('/me').status_code,401)
        self.assertEqual(self.request('/auth/login','POST',dict(creds,password='wrong-password')).status_code,401)
        response=self.request('/auth/login','POST',dict(creds,student_id='REG-TEST_01'))
        self.assertEqual(response.status_code,200,response.content)
        self.csrf=response.json()['csrf']
        self.assertEqual(self.request('/me').json()['profile']['mbti'],'INTP')

    def test_invalid_request_media_limits_and_no_runtime_file_serving(self):
        self.login()
        response=self.client.generic('PATCH','/api/v1/me/profile','[]',content_type='application/json',HTTP_X_CSRFTOKEN=self.django_csrf,**self.origin)
        self.assertEqual(response.status_code,400)
        response=self.client.post('/api/v1/me/profile',data='x'*65537,content_type='application/json',HTTP_X_CSRFTOKEN=self.django_csrf,**self.origin)
        self.assertEqual(response.status_code,413)
        for path in ('/.runtime/django.sqlite3','/_next/../../.runtime/django-secret.key','/api/v1/mailbox'):
            self.assertEqual(self.client.get(path).status_code,404)

    def test_account_deletion_hides_revokes_and_tracks_cleanup(self):
        self.login(); self.save()
        response=self.request('/me','DELETE')
        self.assertEqual(response.status_code,200)
        receipt=response.json()['receipt']
        self.assertEqual(self.request('/me').status_code,401)
        self.app.cleanup()
        self.assertEqual(self.request('/me/deletion-status?receipt='+receipt).json()['status'],'complete')

    def test_the_hourly_cleanup_command_finishes_account_deletions(self):
        # deploy/self-host/samewave-cleanup.service runs exactly this command every hour.
        self.login(); self.save()
        receipt=self.request('/me','DELETE').json()['receipt']
        self.assertEqual(self.request('/me/deletion-status?receipt='+receipt).json()['status'],'pending')
        with patch('campus.management.commands.campus_operator.get_service',return_value=self.app):
            out=io.StringIO();call_command('campus_operator','cleanup',stdout=out)
        self.assertEqual(out.getvalue().strip(),'清理完成')  # nothing personal reaches the journal
        self.assertEqual(self.request('/me/deletion-status?receipt='+receipt).json()['status'],'complete')
        from .models import UserInformation
        self.assertEqual(UserInformation.objects.count(),0)

    def test_operator_mailbox_is_not_a_public_endpoint(self):
        with patch('campus.management.commands.campus_operator.get_service',return_value=self.app):
            out=io.StringIO();call_command('campus_operator','mailbox',stdout=out)
            self.assertEqual(out.getvalue().strip(),'{}')
            with patch.object(self.app,'dev',False):
                from django.core.management.base import CommandError
                with self.assertRaises(CommandError):call_command('campus_operator','mailbox',stdout=out)


class ServiceConfigurationTest(TestCase):
    def tearDown(self):
        get_service.cache_clear()

    @override_settings(CAMPUS_DATABASE_URL='postgresql://unused/old')
    def test_separate_business_database_is_not_silently_accepted(self):
        from django.core.exceptions import ImproperlyConfigured
        get_service.cache_clear()
        with self.assertRaises(ImproperlyConfigured):get_service()


class FrontendDeliveryTest(TestCase):
    def test_default_page_is_react_not_the_legacy_demo(self):
        response=self.client.get('/')
        self.assertEqual(response.status_code,200)
        content=b''.join(response.streaming_content).decode()
        self.assertIn('_next/static/',content)
        self.assertIn('同频 Campus',content)
        self.assertNotIn('src="app.js"',content)
        self.assertEqual(response['X-Frame-Options'],'DENY')
        self.assertIn("connect-src 'self'",response['Content-Security-Policy'])

    def test_static_client_assets_are_served_without_exposing_sources(self):
        from django.conf import settings
        root=settings.PROJECT_DIR/'frontend/out'
        asset=next(root.glob('_next/static/**/*.js'))
        response=self.client.get('/'+asset.relative_to(root).as_posix())
        self.assertEqual(response.status_code,200)
        response.close()
        self.assertEqual(self.client.get('/frontend/app/page.tsx').status_code,404)
