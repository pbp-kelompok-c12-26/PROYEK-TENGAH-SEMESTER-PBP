from django.contrib.auth.models import User
from django.test import Client, TestCase


class FlutterWebCsrfMiddlewareTests(TestCase):
    """POST dari Flutter Web (localhost) tanpa token CSRF, seperti di browser."""

    def setUp(self):
        self.user = User.objects.create_user('fanny', password='rahasia-123')
        # enforce_csrf_checks=True: cek CSRF aktif seperti di browser sungguhan.
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def skip_onboarding(self, origin):
        return self.client.post('/api/home/onboarding/skip/', HTTP_ORIGIN=origin)

    def test_flutter_web_localhost_is_allowed(self):
        self.assertEqual(self.skip_onboarding('http://localhost:54471').status_code, 200)
        self.assertEqual(self.skip_onboarding('http://127.0.0.1:5000').status_code, 200)

    def test_other_sites_are_still_checked(self):
        response = self.skip_onboarding('https://situs-lain.com')
        self.assertEqual(response.status_code, 403)
        self.assertIn('CSRF', response.json()['detail'])

    def test_localhost_lookalike_is_still_checked(self):
        self.assertEqual(self.skip_onboarding('http://localhost.situs-lain.com').status_code, 403)
        self.assertEqual(self.skip_onboarding('https://localhost:5000').status_code, 403)

    def test_request_without_origin_still_needs_token(self):
        self.assertEqual(self.client.post('/api/home/onboarding/skip/').status_code, 403)
