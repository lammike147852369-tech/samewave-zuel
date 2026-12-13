"""Nearby: opt-in, coarse, fuzzed, campus-only, mutual (owner's Step 4b rules, 2026-11-21)."""
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from . import nearby
from .models import Presence
from .test_api import StudentApiFixture
from .test_matching import POLICY, Student

CENTRE = (3.0, 101.0)
MINUTE = 60
NO_SHIFT = patch('campus.nearby.secrets.randbelow', return_value=0)  # fixed cells where a test needs exact bands


@override_settings(CAMPUS_CENTER=CENTRE, CAMPUS_RADIUS_KM=3)
class NearbyTest(StudentApiFixture, TestCase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, POLICY)
        env.start()
        self.addCleanup(env.stop)

    def on(self, student, north_metres=0, east_metres=0, **extra):
        return student.call('/nearby/presence', 'POST', {'lat': CENTRE[0] + north_metres / 111_000, 'lng': CENTRE[1] + east_metres / 111_000, **extra})

    def names(self, student):
        return [(p['nickname'], p['distance']) for p in student.call('/nearby').json()['items']]

    def wait(self, seconds):
        self.clock[0] += seconds

    def test_off_by_default_opt_in_and_opt_out_deletes_the_position(self):
        a, b, c = Student(self, 'a', ['观鸟']), Student(self, 'b', ['观鸟']), Student(self, 'c', ['咖啡'])
        first = a.call('/nearby').json()
        self.assertEqual((first['status'], first['items']), ({'enabled': False, 'expires_at': None}, []))
        self.assertEqual(Presence.objects.count(), 0)  # nothing is stored until someone opts in
        turned_on = self.on(b)
        self.assertEqual(turned_on.status_code, 200, turned_on.content)
        self.assertEqual(turned_on.json()['status'], {'enabled': True, 'expires_at': self.clock[0] + 30 * MINUTE})
        self.assertEqual(a.call('/nearby').json()['items'], [])  # a is not sharing, so a sees nobody
        self.on(a)
        self.assertEqual((self.names(a), self.names(b)), ([('b', 'within_500m')], [('a', 'within_500m')]))
        self.assertEqual(self.names(c), [])
        person = a.call('/nearby').json()['items'][0]
        self.assertEqual((person['shared_interests'], person['liked']), (['观鸟'], False))
        for secret in ('lat', 'lng', 'cell', 'shift', 'metres', 'email', 'whatsapp', 'student_id'):
            self.assertNotIn(secret, str(person))
        # Opting out deletes the stored row at once, not just a flag.
        self.assertEqual(a.call('/nearby/presence', 'DELETE').json()['status']['enabled'], False)
        self.assertFalse(Presence.objects.filter(user=a.id).exists())
        self.assertEqual((self.names(a), self.names(b)), ([], []))

    def test_only_shifted_200_metre_cells_are_stored(self):
        a = Student(self, 'a', ['观鸟'])
        with patch('campus.nearby.secrets.randbelow', side_effect=[150, 40]):
            self.on(a, 10, 10)
        stored = Presence.objects.get(user=a.id)
        self.assertEqual(sorted(f.name for f in Presence._meta.fields),
                         ['cell_lat', 'cell_lng', 'expires_at', 'id', 'shift_lat', 'shift_lng', 'user'])  # no coordinate columns
        self.assertEqual((stored.shift_lat, stored.shift_lng), (150, 40))
        lat, lng = CENTRE[0] + 10 / 111_000, CENTRE[1] + 10 / 111_000
        self.assertEqual(stored.cell_lat, int((lat + 150 / 111_000) // 0.0018))
        self.assertEqual(stored.cell_lng, int((lng + 40 / 111_000) // 0.0018))
        self.assertAlmostEqual(nearby.CELL_DEGREES * 111_000, 200, delta=1)

    def test_fuzzing_the_shift_is_random_per_session_and_fixed_within_it(self):
        a, b = Student(self, 'a', ['观鸟']), Student(self, 'b', ['观鸟'])
        with patch('campus.nearby.secrets.randbelow', side_effect=[0, 0]):
            self.on(a)
        first = Presence.objects.get(user=a.id)
        # Same session: the shift is not drawn again, so repeated updates cannot average it away.
        with patch('campus.nearby.secrets.randbelow', side_effect=AssertionError('shift redrawn')):
            self.wait(5 * MINUTE)
            self.on(a)
        again = Presence.objects.get(user=a.id)
        self.assertEqual((again.shift_lat, again.shift_lng, again.cell_lat), (0, 0, first.cell_lat))
        # A new session (after switching off) draws a new shift, which can move the same spot to another cell.
        a.call('/nearby/presence', 'DELETE')
        self.wait(5 * MINUTE)
        with patch('campus.nearby.secrets.randbelow', side_effect=[199, 199]):
            self.on(a)
        moved = Presence.objects.get(user=a.id)
        self.assertEqual((moved.shift_lat, moved.shift_lng), (199, 199))
        self.assertNotEqual((moved.cell_lat, moved.cell_lng), (first.cell_lat, first.cell_lng))
        # Real shifts are drawn from the whole 0-199 m range.
        draws = {nearby.secrets.randbelow(nearby.CELL_METRES) for _ in range(400)}
        self.assertTrue(min(draws) >= 0 and max(draws) <= 199 and len(draws) > 100)
        # Asking again and again gives exactly the same answer: there is no per-query noise to average.
        self.on(b)
        answers = {tuple(self.names(b)) for _ in range(20)}
        self.assertEqual(len(answers), 1)

    def test_bands_are_500m_1km_2km_and_nobody_beyond_2km(self):
        me, close, mid, edge, far = (Student(self, name, ['观鸟']) for name in ('me', 'close', 'mid', 'edge', 'far'))
        with NO_SHIFT:
            self.on(me); self.on(close, 300); self.on(mid, 800); self.on(edge, 1600); self.on(far, 2600)
        self.assertEqual(self.names(me), [('close', 'within_500m'), ('mid', 'within_1km'), ('edge', 'within_2km')])
        self.assertEqual([nearby.band(n) for n in (0, 6, 7, 25, 26, 100, 101)],
                         ['within_500m', 'within_500m', 'within_1km', 'within_1km', 'within_2km', 'within_2km', None])

    def test_positions_older_than_30_minutes_are_stale(self):
        a, b = Student(self, 'a', ['观鸟']), Student(self, 'b', ['观鸟'])
        self.on(a); self.on(b)
        self.wait(29 * MINUTE)
        self.assertEqual(self.names(a), [('b', 'within_500m')])
        self.on(a)  # a's page updates; b's does not (b left the Nearby tab)
        self.wait(2 * MINUTE)
        self.assertEqual(self.names(a), [])  # b's position is now 31 minutes old
        self.assertEqual(b.call('/nearby').json()['status'], {'enabled': False, 'expires_at': None})
        self.app.cleanup()  # the hourly cleanup deletes stale rows
        self.assertEqual(list(Presence.objects.values_list('user', flat=True)), [a.id])

    def test_at_most_one_position_update_every_5_minutes(self):
        a = Student(self, 'a', ['观鸟'])
        self.assertEqual(self.on(a).status_code, 200)
        self.wait(4 * MINUTE)
        self.assertEqual(self.on(a).status_code, 429)
        self.wait(1 * MINUTE + 1)
        self.assertEqual(self.on(a).status_code, 200)
        self.assertEqual(a.call('/nearby').status_code, 200)  # reading the list is not limited

    def test_only_on_campus_with_a_usable_fix_and_valid_input(self):
        a = Student(self, 'a', ['观鸟'])
        self.assertEqual(self.on(a).status_code, 200)
        away = self.on(a, 0, 8000).json()  # 8 km away: refused before the rate limit, and removes the old position
        self.assertEqual((away['outside_campus'], away['status']['enabled'], away['items']), (True, False, []))
        self.assertEqual(Presence.objects.count(), 0)
        self.assertEqual(self.on(a, accuracy=5000).status_code, 409)  # too vague to place on campus
        self.wait(5 * MINUTE)
        self.assertEqual(self.on(a, accuracy=30).status_code, 200)
        for bad in ({'lat': 'x', 'lng': 101}, {'lat': 3}, {'lat': True, 'lng': 101}, {'lat': 91, 'lng': 101}, {'lat': 3, 'lng': 181}, {'lat': float('nan'), 'lng': 101}, {'lat': 3, 'lng': 101, 'accuracy': -1}):
            self.assertEqual(a.call('/nearby/presence', 'POST', bad).status_code, 400, bad)
        for method, path in (('POST', '/nearby'), ('GET', '/nearby/presence'), ('GET', '/nearby/other')):
            self.assertEqual(a.call(path, method).status_code, 404, path)

    def test_needs_login_verification_and_a_published_profile(self):
        a = Student(self, 'a', ['观鸟'])
        draft = Student(self, 'draft', ['观鸟'], publish=False)
        self.assertEqual(Client().get('/api/v1/nearby').status_code, 401)
        self.assertEqual(draft.call('/nearby').status_code, 403)
        self.assertEqual(a.call('/nearby/presence', 'POST', {'lat': CENTRE[0], 'lng': CENTRE[1]}, csrf='wrong').status_code, 403)
        a.call('/me/profile/pause', 'POST')
        self.assertEqual(self.on(a).status_code, 409)

    def test_blocked_paused_and_deleted_people_are_not_shown(self):
        a, b, c = Student(self, 'a', ['观鸟']), Student(self, 'b', ['观鸟']), Student(self, 'c', ['观鸟'])
        for who in (a, b, c):
            self.on(who)
        self.assertEqual(sorted(n for n, _ in self.names(a)), ['b', 'c'])
        a.call('/blocks', 'POST', {'target_id': b.id})
        self.assertEqual(([n for n, _ in self.names(a)], [n for n, _ in self.names(b)]), (['c'], ['c']))
        c.call('/me/profile/pause', 'POST')
        self.assertEqual(self.names(a), [])
        c.call('/me/profile/publish', 'POST')
        a.call('/likes', 'POST', {'target_id': c.id})
        self.assertTrue(a.call('/nearby').json()['items'][0]['liked'])
        self.assertEqual(c.call('/me', 'DELETE').status_code, 200)
        self.assertFalse(Presence.objects.filter(user=c.id).exists())
        self.assertEqual(self.names(a), [])


@override_settings(CAMPUS_CENTER=CENTRE, CAMPUS_RADIUS_KM=3)
class NearbyAtScaleTest(StudentApiFixture, TestCase):
    """600 fake students sharing at once: one indexed query, at most 50 people, nobody beyond 2 km."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, POLICY)
        env.start()
        self.addCleanup(env.stop)

    def test_600_fake_students(self):
        me = Student(self, 'me', ['观鸟'])
        with NO_SHIFT:
            me.call('/nearby/presence', 'POST', {'lat': CENTRE[0], 'lng': CENTRE[1]})
        mine = Presence.objects.get(user=me.id)
        fresh = datetime.fromtimestamp(self.clock[0], timezone.utc) + timedelta(minutes=20)
        stale = datetime.fromtimestamp(self.clock[0], timezone.utc) - timedelta(minutes=1)
        fakes, kinds = [], {}
        for i in range(600):
            ring = i % 4  # 0: within 500 m, 1: about 1.5 km, 2: about 3 km (too far), 3: close but stale
            north = {0: 1, 1: 7, 2: 15, 3: 1}[ring] + (i // 4) % 2
            east = (i // 8) % 2
            user = f'fake-{i:03d}'
            kinds[user] = ring
            fakes.append(Presence(user=user, cell_lat=mine.cell_lat + north, cell_lng=mine.cell_lng + east,
                                  expires_at=stale if ring == 3 else fresh))
        Presence.objects.bulk_create(fakes)
        everyone = set(kinds) | {me.id}

        def profile(db, user_id):
            return {'id': user_id, 'nickname': user_id, 'interests': ['观鸟']}

        with patch('campus.square._visible_authors', return_value=everyone), \
                patch.object(self.app, 'public_profile', side_effect=profile), \
                CaptureQueriesContext(connection) as queries:
            started = time.perf_counter()
            items = me.call('/nearby').json()['items']
            elapsed = time.perf_counter() - started
        self.assertEqual(len(items), 50)
        self.assertTrue(all(kinds[p['id']] == 0 for p in items))  # the nearest fresh people, nobody stale or far
        self.assertEqual({p['distance'] for p in items}, {'within_500m'})
        lookups = [q['sql'] for q in queries.captured_queries if 'campus_presence' in q['sql'] and 'LIMIT 50' in q['sql']]
        self.assertEqual(len(lookups), 1)  # one query for all the neighbours
        self.assertIn('BETWEEN', lookups[0])  # bounded by the 2 km box, so the cell index can be used
        self.assertLess(elapsed, 2.0)
        if connection.vendor == 'sqlite':
            with connection.cursor() as cursor:
                # The same filter as the lookup: SQLite must answer it from the cell index.
                cursor.execute('EXPLAIN QUERY PLAN SELECT user FROM campus_presence WHERE cell_lat BETWEEN %s AND %s '
                               'AND cell_lng BETWEEN %s AND %s AND expires_at > %s',
                               [mine.cell_lat - 10, mine.cell_lat + 10, mine.cell_lng - 10, mine.cell_lng + 10, fresh])
                plan = ' '.join(str(row) for row in cursor.fetchall())
            self.assertIn('presence_cell_fresh', plan)

    def test_the_index_exists(self):
        self.assertIn(('cell_lat', 'cell_lng', 'expires_at'), [tuple(i.fields) for i in Presence._meta.indexes])


class CampusAreaConfigTest(TestCase):
    def test_campus_area_comes_from_the_environment_and_bad_values_stop_startup(self):
        root = Path(__file__).resolve().parents[1]
        code = 'from django.conf import settings; print(settings.CAMPUS_CENTER, settings.CAMPUS_RADIUS_KM)'
        def run(**extra):
            env = {k: v for k, v in os.environ.items() if not k.startswith('CAMPUS_')}
            env.update(DJANGO_SETTINGS_MODULE='campus_backend.settings', **extra)
            return subprocess.run([sys.executable, '-c', code], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(run().stdout.strip(), '(30.4737, 114.3834) 3.0')  # default campus point, 3 km
        self.assertEqual(run(CAMPUS_CENTER='1.5, 103.5', CAMPUS_RADIUS_KM='1.5').stdout.strip(), '(1.5, 103.5) 1.5')
        for bad in ({'CAMPUS_CENTER': 'somewhere'}, {'CAMPUS_CENTER': '95,101'}, {'CAMPUS_CENTER': '3'}, {'CAMPUS_RADIUS_KM': '0'}, {'CAMPUS_RADIUS_KM': '500'}):
            result = run(**bad)
            self.assertNotEqual(result.returncode, 0, bad)
            self.assertIn('CAMPUS_CENTER must be', result.stderr)
