"""User information uses disposable SQLite and private keys, never real student data."""
import tempfile
import uuid
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, IntegrityError, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from .models import UserInformation
from .services import Campus


class UserInformationTest(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Campus(self.temp.name, development=True, mail_mode='disabled')
        for module in ('campus.models', 'campus.fields'):
            stub = patch(module + '.get_service', return_value=self.app)
            stub.start()
            self.addCleanup(stub.stop)

    def create(self, **kwargs):
        values = dict(email='student@example.test', nickname='测试同学', age=21,
                      country='测试地区', zodiac='双子座', major='计算机科学', year='大二',
                      bio='喜欢桌游与观鸟。', interests=['观鸟', 'Bird Watching', 'bird   watching', '黑胶唱片'],
                      student_id=' STUDENT-001 ', whatsapp=' wx_test.01+ok ', instagram='@test_student',
                      avatar_media_id=uuid.uuid4(), photo_media_ids=[str(uuid.uuid4())])
        values.update(kwargs)
        return UserInformation.objects.create(**values)

    def test_schema_name_fields_and_plaintext_roundtrip(self):
        item = self.create()
        item.refresh_from_db()
        self.assertEqual(UserInformation._meta.db_table, '用户信息')
        self.assertEqual(item.nickname, '测试同学')
        self.assertEqual(item.interests, ['观鸟', 'Bird Watching', '黑胶唱片'])
        self.assertEqual(item.student_id, 'STUDENT-001')
        self.assertEqual(item.whatsapp, 'wx_test.01+ok')
        self.assertEqual(item.instagram, 'test_student')
        self.assertFalse(item.country_visible)
        self.assertFalse(item.zodiac_visible)
        self.assertIsNotNone(item.created_at)
        # No relation to an administrator login is silently introduced.
        self.assertFalse(any(field.is_relation for field in UserInformation._meta.fields))
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_sql_stores_ciphertext_and_keyed_hash_without_private_values(self):
        item = self.create()
        with connection.cursor() as cursor:
            cursor.execute('SELECT student_id, whatsapp, instagram, student_id_hash FROM "用户信息" WHERE email=%s', [item.email])
            row = cursor.fetchone()
        for raw, plain in zip(row[:3], ('STUDENT-001', 'wx_test.01+ok', 'test_student')):
            self.assertTrue(raw.startswith('fernet:v1:'))
            self.assertNotIn(plain, raw)
        self.assertEqual(row[3], self.app.keyed('unm:student-001'))
        self.assertNotIn(item.email, str(item))
        previous = row[0]
        item.save()
        with connection.cursor() as cursor:
            cursor.execute('SELECT student_id FROM "用户信息" WHERE email=%s', [item.email])
            self.assertNotEqual(cursor.fetchone()[0], previous)
        item.refresh_from_db()
        self.assertEqual(item.student_id, 'STUDENT-001')

    def test_student_id_and_email_uniqueness_and_blank_drafts(self):
        self.create()
        with self.assertRaises(ValidationError):
            self.create(email='second@example.test', student_id='student-001')
        with self.assertRaises(ValidationError):
            self.create(email='STUDENT@EXAMPLE.TEST', student_id='different')
        for email in ('draft1@example.test', 'draft2@example.test'):
            item = UserInformation.objects.create(email=email)
            self.assertIsNone(item.student_id_hash)
            self.assertEqual(item.student_id, '')
            self.assertIsNone(item.age)
        other_campus = self.create(email='other-campus@example.test', campus='other')
        self.assertNotEqual(other_campus.student_id_hash, UserInformation.objects.get(email='student@example.test').student_id_hash)

    def test_frontend_limits_and_invalid_types(self):
        for values in ({'age':0}, {'age':121}, {'age':True}, {'nickname':'x'*31},
                       {'interests':['x']*21}, {'interests':'桌游'}, {'interests':[1]},
                       {'interests':['x'*31]}, {'whatsapp':'bad space'}, {'whatsapp':'微信号'}, {'whatsapp':'x'*31}, {'instagram':'bad/name'},
                       {'photo_media_ids':[str(uuid.uuid4())]*7}, {'photo_media_ids':['invalid']},
                       {'photo_media_ids':None}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.create(**values)
        photo = str(uuid.uuid4())
        with self.assertRaises(ValidationError):
            self.create(photo_media_ids=[photo, photo.upper()])

    def test_mbti_is_normalized_and_validated(self):
        item = self.create(mbti=' intp ')
        item.refresh_from_db()
        self.assertEqual(item.mbti, 'INTP')
        with self.assertRaises(ValidationError):  # the model column holds at most four characters
            self.create(email='mbti2@example.test', student_id='mbti-2', mbti='INTPX')

    def test_clearing_id_and_blocking_writes_that_skip_hash_validation(self):
        item = self.create()
        item.student_id = ''
        item.save()
        item.refresh_from_db()
        self.assertIsNone(item.student_id_hash)
        with self.assertRaises(ValidationError):
            item.save(update_fields=['student_id'])
        with self.assertRaises(ValidationError):
            UserInformation.objects.filter(pk=item.pk).update(student_id='other')
        with self.assertRaises(ValidationError):
            UserInformation.objects.bulk_create([UserInformation(email='bulk@example.test')])
        with self.assertRaises(ValidationError):
            UserInformation.objects.bulk_update([item], ['student_id'])

    def test_corrupted_ciphertext_and_wrong_key_do_not_return_plaintext(self):
        item = self.create()
        correct_cipher = self.app.cipher
        self.app.cipher = Fernet(Fernet.generate_key())
        with self.assertRaises(ImproperlyConfigured):
            item.refresh_from_db()
        self.app.cipher = correct_cipher
        with connection.cursor() as cursor:
            cursor.execute('UPDATE "用户信息" SET student_id=%s WHERE email=%s', ['unexpected plaintext', item.email])
        with self.assertRaises(ImproperlyConfigured):
            item.refresh_from_db()

    def test_database_also_enforces_age_range(self):
        item = self.create()
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('UPDATE "用户信息" SET age=0 WHERE email=%s', [item.email])


class UserInformationMigrationTest(TransactionTestCase):
    def test_initial_migration_and_reverse_preserve_auth_tables(self):
        user = get_user_model().objects.create_user(username='migration-test')
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([('campus', None)])
            self.assertNotIn('用户信息', connection.introspection.table_names())
            executor = MigrationExecutor(connection)
            executor.migrate([('campus', '0001_user_information')])
            self.assertIn('用户信息', connection.introspection.table_names())
            with connection.cursor() as cursor:
                columns = {c.name for c in connection.introspection.get_table_description(cursor, '用户信息')}
            for name in ('nickname','age','country','zodiac','major','year','bio','interests',
                         'student_id','whatsapp','instagram','avatar_media_id','photo_media_ids'):
                self.assertIn(name, columns)
            self.assertTrue(get_user_model().objects.filter(pk=user.pk).exists())
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(list(executor.loader.graph.leaf_nodes('campus')))
