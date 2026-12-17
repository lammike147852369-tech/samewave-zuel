"""Native profile API exercises real SQL/ORM transactions and existing security."""
import io
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import connection
from django.test import TestCase
from PIL import Image
from .models import UserInformation
from .services import Campus
from .test_api import StudentApiFixture


class NativeUserInformationApiTest(StudentApiFixture, TestCase):
    def payload(self, **changes):
        data = {'version':self.request('/me').json()['version'],
                'profile':{'nickname':'原生表同学','age':21,'interests':['桌游','观鸟'],
                           'country':'测试地区','country_visible':False},
                'private':{'student_id':'NATIVE-001','whatsapp':'+60123456789','instagram':'native_test'}}
        data.update(changes)
        return data

    def create_info(self):
        response = self.request('/me/user-information','POST',self.payload())
        self.assertEqual(response.status_code,201,response.content)
        return response

    def test_create_read_update_encrypt_and_duplicate_conflict(self):
        self.login()
        self.assertFalse(self.request('/me').json()['user_information_exists'])
        self.assertEqual(self.request('/me/user-information').status_code,404)
        response = self.create_info()
        self.assertEqual(response['Location'],'/api/v1/me/user-information')
        data = response.json()
        self.assertTrue(data['user_information_exists'])
        self.assertEqual(data['version'],1)
        item = UserInformation.objects.get(pk=data['user']['id'])
        self.assertEqual(item.nickname,'原生表同学')
        with connection.cursor() as cursor:
            cursor.execute('SELECT student_id,whatsapp,instagram FROM "用户信息" WHERE email=%s',['student@example.test'])
            self.assertTrue(all(value.startswith('fernet:v1:') for value in cursor.fetchone()))
        self.assertEqual(self.request('/me/user-information').json()['profile']['nickname'],'原生表同学')
        self.assertEqual(self.request('/me/user-information','POST',self.payload()).status_code,409)
        changed = self.request('/me/user-information','PATCH',{'version':1,'profile':{'nickname':'修改后同学'}})
        self.assertEqual(changed.status_code,200)
        item.refresh_from_db()
        self.assertEqual(item.nickname,'修改后同学')
        self.assertEqual(item.version,2)
        self.assertEqual(self.request('/me/user-information','PATCH',{'version':1,'profile':{'nickname':'过期覆盖'}}).status_code,409)
        self.assertEqual(self.request('/me').json()['profile']['nickname'],'修改后同学')
        self.assertIn('no-store',changed['Cache-Control'])

    def test_authentication_csrf_origin_and_method_restrictions(self):
        self.assertEqual(self.request('/me/user-information').status_code,401)
        self.assertEqual(self.request('/me/user-information','POST',{}).status_code,401)
        self.login()
        self.assertEqual(self.request('/me/user-information','POST',self.payload(),csrf='wrong').status_code,403)
        self.assertEqual(self.client.post('/api/v1/me/user-information',json.dumps(self.payload()),content_type='application/json').status_code,403)
        response=self.client.post('/api/v1/me/user-information',json.dumps(self.payload()),content_type='application/json',HTTP_ORIGIN='https://evil.example',HTTP_X_CSRFTOKEN=self.django_csrf,HTTP_X_CAMPUS_CSRF=self.csrf)
        self.assertEqual(response.status_code,403)
        self.assertEqual(self.request('/me/user-information','DELETE').status_code,405)
        self.assertEqual(UserInformation.objects.count(),0)

    def test_owner_identity_is_derived_from_session_and_other_users_cannot_select_it(self):
        self.login(); first = self.create_info().json()['user']['id']
        self.request('/auth/logout','POST')
        self.login('second@example.test')
        self.assertEqual(self.request('/me/user-information').status_code,404)
        self.assertEqual(self.request('/me/user-information','PATCH',{'version':1,'user_id':first,'profile':{'nickname':'越权'}}).status_code,404)
        invalid = self.payload(id=first,email='student@example.test')
        self.assertEqual(self.request('/me/user-information','POST',invalid).status_code,400)
        self.assertEqual(UserInformation.objects.get(pk=first).nickname,'原生表同学')
        self.assertEqual(UserInformation.objects.count(),1)
        data=self.payload();data['private']['student_id']='NATIVE-002'
        self.assertEqual(self.request('/me/user-information','POST',data).status_code,201)
        self.assertEqual(UserInformation.objects.count(),2)

    def test_validation_and_failed_orm_write_roll_back_legacy_profile_and_verification(self):
        self.login()
        for changes in ({'profile':{'nickname':'缺少年龄'}},
                        {'private':{'student_id':'x','whatsapp':'bad space','instagram':'ok'}},
                        {'profile':{'nickname':'x','age':True}},
                        {'profile':{'nickname':'x','age':21,'interests':['x']*21}}):
            with self.subTest(changes=changes):
                self.assertEqual(self.request('/me/user-information','POST',self.payload(**changes)).status_code,400)
        with patch.object(UserInformation,'save',side_effect=ValidationError('injected failure')):
            self.assertEqual(self.request('/me/user-information','POST',self.payload()).status_code,409)
        me = self.request('/me').json()
        self.assertEqual(me['version'],0)
        self.assertEqual(me['profile'],{})
        self.assertEqual(me['private'],{})
        self.assertEqual(me['verification']['status'],'pending')  # signing in queued it; the failed saves changed nothing
        self.assertEqual(UserInformation.objects.count(),0)
        self.create_info()
        with patch.object(UserInformation,'save',side_effect=ValidationError('injected failure')):
            response=self.request('/me/user-information','PATCH',{'version':1,'profile':{'nickname':'不应提交'},'private':{'student_id':'NEW-ID'}})
            self.assertEqual(response.status_code,409)
        self.assertEqual(self.request('/me').json()['profile']['nickname'],'原生表同学')
        self.assertEqual(self.request('/me').json()['version'],1)
        self.assertEqual(self.request('/me').json()['private']['student_id'],'NATIVE-001')

    def upload(self,media_id):
        image=io.BytesIO();Image.new('RGB',(8,8),'green').save(image,format='PNG')
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post('/api/v1/media/'+media_id+'/complete',image.getvalue(),content_type='image/png',HTTP_X_CSRFTOKEN=self.django_csrf,HTTP_X_CAMPUS_CSRF=self.csrf,**self.origin)

    def test_photo_reference_and_account_deletion_stay_consistent(self):
        self.login();self.create_info()
        photo=self.request('/media/upload-intents','POST',{'kind':'photo'}).json()['id']
        response=self.upload(photo)
        self.assertEqual(response.status_code,200)
        self.assertIsNotNone(self.app.photos.get(photo))
        self.assertEqual(UserInformation.objects.get().photo_media_ids,[photo])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.request('/media/'+photo,'DELETE').status_code,200)
        self.assertIsNone(self.app.photos.get(photo))
        self.assertEqual(UserInformation.objects.get().photo_media_ids,[])
        self.assertEqual(self.request('/me','DELETE').status_code,200)
        self.assertEqual(UserInformation.objects.count(),0)
        with self.captureOnCommitCallbacks(execute=True):
            self.app.cleanup()
        self.assertEqual(self.request('/me/user-information').status_code,401)

    def test_failed_user_information_write_rolls_back_media_and_leaves_files_untouched(self):
        self.login();self.create_info()
        avatar1=self.request('/media/upload-intents','POST',{'kind':'avatar'}).json()['id']
        self.assertEqual(self.upload(avatar1).status_code,200)
        self.assertIsNotNone(self.app.photos.get(avatar1))
        self.assertEqual(UserInformation.objects.get().avatar_media_id.hex,avatar1.replace('-',''))
        avatar2=self.request('/media/upload-intents','POST',{'kind':'avatar'}).json()['id']
        with patch.object(UserInformation,'save',side_effect=ValidationError('injected failure')):
            self.assertEqual(self.upload(avatar2).status_code,409)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.request('/media/'+avatar1,'DELETE').status_code,409)
        self.assertIsNotNone(self.app.photos.get(avatar1))
        self.assertIsNone(self.app.photos.get(avatar2))
        self.assertEqual(UserInformation.objects.get().avatar_media_id.hex,avatar1.replace('-',''))

    def test_changed_student_id_keeps_verification_and_preserves_version(self):
        # Since 2026-12-10 the owner approves the school email before the profile, so a
        # changed student ID leaves the verification status as it was.
        self.login();self.create_info()
        data=self.request('/me').json()
        self.assertEqual(data['verification']['status'],'pending')
        response=self.request('/me/user-information','PATCH',{'version':data['version'],'private':{'student_id':'NATIVE-NEW'}})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['verification']['status'],'pending')
        self.assertEqual(UserInformation.objects.get().version,response.json()['version'])

    def test_first_save_needs_only_a_nickname_and_an_age(self):
        self.login()
        response=self.request('/me/user-information','POST',self.payload(private={}))
        self.assertEqual(response.status_code,201,response.content)
        info=UserInformation.objects.get()
        self.assertEqual((info.nickname,info.age,info.student_id,info.whatsapp,info.instagram),('原生表同学',21,'','',''))
        self.assertEqual(response.json()['private'],{})


@skipUnless(connection.vendor == 'sqlite', 'import_student_data only migrates the local SQLite database')
class ImportStudentDataTest(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        codes={}
        self.source=Campus(self.temp.name,development=True,mailer=lambda email,code:codes.update({email:code}))
        self.source.dispatch('POST','/auth/email-code',{'email':'import@example.test'})
        login=self.source.dispatch('POST','/auth/verify',{'email':'import@example.test','code':codes['import@example.test']})
        self.token=login['_session']
        self.path=Path(self.temp.name)/'campus.sqlite3'

    def test_import_is_idempotent_read_only_and_retains_sessions(self):
        before=self.path.read_bytes()
        out=io.StringIO();call_command('import_student_data',source=self.path,stdout=out)
        call_command('import_student_data',source=self.path,stdout=out)
        self.assertEqual(self.path.read_bytes(),before)
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM users');self.assertEqual(cursor.fetchone()[0],1)
            cursor.execute('SELECT COUNT(*) FROM sessions');self.assertEqual(cursor.fetchone()[0],1)
        self.assertEqual(UserInformation.objects.count(),0)

    def test_conflicting_target_data_refuses_overwrite_and_rolls_back(self):
        call_command('import_student_data',source=self.path,stdout=io.StringIO())
        with connection.cursor() as cursor:
            cursor.execute("UPDATE profiles SET version=7")
        with self.assertRaises(CommandError):
            call_command('import_student_data',source=self.path,stdout=io.StringIO())
        with connection.cursor() as cursor:
            cursor.execute('SELECT version FROM profiles');self.assertEqual(cursor.fetchone()[0],7)
