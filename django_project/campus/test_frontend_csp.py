from pathlib import Path
from tempfile import TemporaryDirectory

from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, override_settings

from .frontend import frontend


class FrontendCspTests(SimpleTestCase):
    """Tests for static frontend serving and Content-Security-Policy headers."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project_dir = Path(self._tmp.name)
        self.out_dir = self.project_dir / 'frontend' / 'out'
        self.out_dir.mkdir(parents=True)
        (self.out_dir / 'index.html').write_text('<!doctype html><html><body>ok</body></html>', encoding='utf-8')
        chunks_dir = self.out_dir / '_next' / 'static' / 'chunks'
        chunks_dir.mkdir(parents=True)
        (chunks_dir / 'app.js').write_text('console.log("ok");', encoding='utf-8')
        # File outside frontend/out to verify path traversal protection.
        (self.project_dir / 'frontend' / 'secret.txt').write_text('SECRET_OUTSIDE_OUT', encoding='utf-8')
        (self.project_dir / 'manage.py').write_text('# secret manage.py', encoding='utf-8')

    def _assert_csp_header(self, response):
        csp = response.get('Content-Security-Policy', '')
        self.assertTrue(csp)
        directives = [part.strip() for part in csp.split(';') if part.strip()]
        self.assertIn("media-src 'self' blob:", directives)
        self.assertIn("img-src 'self' blob: data:", directives)
        self.assertIn("default-src 'self'", directives)
        self.assertIn("script-src 'self' 'unsafe-inline'", directives)
        self.assertIn("style-src 'self' 'unsafe-inline'", directives)
        self.assertIn("connect-src 'self'", directives)
        self.assertIn("frame-ancestors 'none'", directives)
        self.assertIn("base-uri 'self'", directives)
        self.assertIn("form-action 'self'", directives)
        self.assertNotIn('*', csp)

    def test_get_and_head_index_return_200_with_csp_and_no_store(self):
        with override_settings(PROJECT_DIR=self.project_dir):
            get_resp = self.client.get('/')
            try:
                self.assertEqual(get_resp.status_code, 200)
                self._assert_csp_header(get_resp)
                self.assertIn('no-store', get_resp.get('Cache-Control', ''))
            finally:
                get_resp.close()

            head_resp = self.client.head('/')
            try:
                self.assertEqual(head_resp.status_code, 200)
                self._assert_csp_header(head_resp)
                self.assertIn('no-store', head_resp.get('Cache-Control', ''))
            finally:
                head_resp.close()

    def test_static_asset_returns_200_content_type_and_csp(self):
        with override_settings(PROJECT_DIR=self.project_dir):
            resp = self.client.get('/_next/static/chunks/app.js')
            try:
                self.assertEqual(resp.status_code, 200)
                self.assertIn('javascript', resp.get('Content-Type', ''))
                self._assert_csp_header(resp)
                self.assertIn('no-store', resp.get('Cache-Control', ''))
            finally:
                resp.close()

    def test_disallowed_http_methods_return_405(self):
        with override_settings(PROJECT_DIR=self.project_dir):
            for method in ('post', 'put', 'delete'):
                with self.subTest(method=method):
                    resp = getattr(self.client, method)('/')
                    self.assertEqual(resp.status_code, 405)

    def test_path_traversal_returns_404_without_leaking_files(self):
        factory = RequestFactory()
        with override_settings(PROJECT_DIR=self.project_dir):
            # Direct view call with relative parent traversal.
            with self.assertRaises(Http404):
                frontend(factory.get('/'), '../secret.txt')

            # URL route traversal attempts.
            for path in ('/_next/../../manage.py', '/_next/../secret.txt'):
                with self.subTest(path=path):
                    resp = self.client.get(path)
                    self.assertEqual(resp.status_code, 404)
                    self.assertNotIn(b'SECRET_OUTSIDE_OUT', resp.content)
                    self.assertNotIn(b'secret manage.py', resp.content)

    def test_missing_index_returns_503_and_missing_asset_returns_404(self):
        (self.out_dir / 'index.html').unlink()
        with override_settings(PROJECT_DIR=self.project_dir):
            index_resp = self.client.get('/')
            self.assertEqual(index_resp.status_code, 503)
            self.assertEqual(index_resp.get('Content-Type'), 'text/plain; charset=utf-8')

            asset_resp = self.client.get('/_next/static/chunks/missing.js')
            self.assertEqual(asset_resp.status_code, 404)
