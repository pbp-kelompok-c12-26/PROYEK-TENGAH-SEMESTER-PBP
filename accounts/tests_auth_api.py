"""Test endpoint autentikasi token untuk aplikasi mobile (accounts/auth_views.py)."""
import json

from django.contrib.auth.models import User
from django.test import Client, TestCase
from rest_framework.authtoken.models import Token

from home.tests import WilayahAPIMixin

from .models import UserProfile


class MobileAuthAPITests(WilayahAPIMixin, TestCase):
    def setUp(self):
        super().setUp()
        # Seperti aplikasi mobile: tidak ada cookie sesi maupun token CSRF
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user(username='alice', password='Password123!')
        profile = UserProfile.for_user(self.user)
        profile.display_name = 'Alice'
        profile.phone_number = '081234567890'
        profile.save()

    def register(self, **overrides):
        data = {
            'username': 'bobby',
            'password1': 'Swapdrobe#2026',
            'password2': 'Swapdrobe#2026',
            'phone_number': '+62 812-9999-0000',
            'domicile_code': '3276',
            **overrides,
        }
        return self.client.post('/auth/register/', json.dumps(data), content_type='application/json')

    def login(self):
        """Login seperti aplikasi, lalu kembalikan header Authorization untuk request berikutnya."""
        response = self.client.post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        return {'HTTP_AUTHORIZATION': f"Token {response.json()['token']}"}

    # ---------- login ----------
    def test_login_returns_token_without_session(self):
        response = self.client.post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['status'])
        self.assertEqual(body['token'], Token.objects.get(user=self.user).key)
        self.assertEqual(body['username'], 'alice')
        self.assertEqual(body['display_name'], 'Alice')
        self.assertIn('onboarding_completed', body)
        self.assertNotIn('sessionid', response.cookies)   # stateless: tidak membuat sesi

    def test_login_accepts_json_body(self):
        response = self.client.post(
            '/auth/login/', json.dumps({'username': 'alice', 'password': 'Password123!'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['token'])

    def test_login_reuses_same_token(self):
        first = self.client.post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        second = self.client.post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        self.assertEqual(first.json()['token'], second.json()['token'])

    def test_token_endpoint_from_tutorial(self):
        response = self.client.post('/auth/token/', {'username': 'alice', 'password': 'Password123!'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'token': Token.objects.get(user=self.user).key})

    def test_token_opens_other_api_including_writes_without_csrf(self):
        auth = self.login()
        self.assertEqual(self.client.get('/api/digital-wardrobe/items/', **auth).status_code, 200)
        # Token tidak butuh CSRF, jadi POST dari aplikasi tidak ditolak 403.
        response = self.client.post('/api/digital-wardrobe/outfits/', {'name': 'x'},
                                    content_type='application/json', **auth)
        self.assertEqual(response.status_code, 400)   # sampai ke validasi serializer

    def test_invalid_token_is_rejected(self):
        response = self.client.get('/api/digital-wardrobe/items/', HTTP_AUTHORIZATION='Token salah')
        self.assertEqual(response.status_code, 401)

    def test_login_wrong_password(self):
        response = self.client.post('/auth/login/', {'username': 'alice', 'password': 'salah'})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()['status'])
        self.assertEqual(response.json()['message'], 'Username atau password salah.')
        self.assertNotIn('sessionid', response.cookies)

    def test_login_inactive_user_rejected(self):
        self.user.is_active = False
        self.user.save()
        response = self.client.post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()['status'])

    def test_login_requires_post(self):
        self.assertEqual(self.client.get('/auth/login/').status_code, 405)

    # ---------- register ----------
    def test_register_success_creates_user_and_profile(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.json()['status'])
        user = User.objects.get(username='bobby')
        profile = UserProfile.objects.get(user=user)
        self.assertEqual(profile.phone_number, '081299990000')
        self.assertEqual(profile.domicile_code, '3276')
        self.assertEqual(profile.domicile, 'Kota Depok, Jawa Barat')
        self.assertNotIn('token', response.json())   # harus login dulu, sama seperti web
        # Akun baru langsung bisa login
        login = self.client.post('/auth/login/', {'username': 'bobby', 'password': 'Swapdrobe#2026'})
        self.assertEqual(login.status_code, 200)

    def test_register_returns_field_errors(self):
        response = self.register(password2='beda', phone_number='081234567890', domicile_code='Depok')
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertFalse(body['status'])
        self.assertIn('password2', body['errors'])
        self.assertIn('phone_number', body['errors'])   # sudah dipakai alice
        self.assertIn('domicile_code', body['errors'])
        self.assertTrue(body['message'])
        self.assertFalse(User.objects.filter(username='bobby').exists())

    def test_register_duplicate_username(self):
        response = self.register(username='alice', phone_number='081211112222')
        self.assertEqual(response.status_code, 400)
        self.assertIn('username', response.json()['errors'])

    def test_register_rejects_invalid_json(self):
        response = self.client.post('/auth/register/', 'bukan json', content_type='application/json')
        self.assertEqual(response.status_code, 400)
        response = self.client.post('/auth/register/', '[1, 2]', content_type='application/json')
        self.assertEqual(response.status_code, 400)

    # ---------- logout ----------
    def test_logout_revokes_token(self):
        auth = self.login()
        response = self.client.post('/auth/logout/', **auth)
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        self.assertEqual(self.client.get('/api/digital-wardrobe/items/', **auth).status_code, 401)

    def test_logout_requires_post(self):
        auth = self.login()
        self.assertEqual(self.client.get('/auth/logout/', **auth).status_code, 405)

    def test_logout_without_token(self):
        self.assertEqual(self.client.post('/auth/logout/').status_code, 401)

    # ---------- keamanan ----------
    def test_web_session_writes_still_require_csrf(self):
        """Halaman web tetap memakai session, jadi request tulis tanpa CSRF ditolak."""
        self.client.login(username='alice', password='Password123!')
        response = self.client.post('/api/digital-wardrobe/outfits/', {'name': 'x'}, content_type='application/json')
        self.assertEqual(response.status_code, 403)

    def test_cors_allows_localhost_flutter_web_only(self):
        ok = self.client.options('/auth/login/', HTTP_ORIGIN='http://localhost:5173',
                                 HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST')
        self.assertEqual(ok['Access-Control-Allow-Origin'], 'http://localhost:5173')
        self.assertEqual(ok['Access-Control-Allow-Credentials'], 'true')
        other = self.client.options('/auth/login/', HTTP_ORIGIN='https://evil.example',
                                    HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST')
        self.assertNotIn('Access-Control-Allow-Origin', other)

    # ---------- profil ----------
    def test_profile_requires_login(self):
        response = self.client.get('/auth/profile/')
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()['ok'])

    def test_profile_returns_identity_preferences_and_stats(self):
        profile = UserProfile.for_user(self.user)
        profile.domicile = 'Kota Depok, Jawa Barat'
        profile.bio = 'Suka thrifting.'
        profile.preferred_styles = ['casual']
        profile.preferred_clothing_sizes = ['M']
        profile.preferred_shoe_sizes = [40]
        profile.save()
        auth = self.login()

        response = self.client.get('/auth/profile/', **auth)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['status'])
        self.assertEqual(body['username'], 'alice')
        self.assertEqual(body['display_name'], 'Alice')
        self.assertEqual(body['domicile'], 'Kota Depok, Jawa Barat')
        self.assertEqual(body['bio'], 'Suka thrifting.')
        self.assertIsNone(body['profile_picture'])
        self.assertEqual(body['preferred_clothing_sizes'], ['M'])
        self.assertEqual(body['preferred_shoe_sizes'], ['40'])
        self.assertEqual(len(body['preferred_styles']), 1)
        self.assertNotIn('phone_number', body)
        self.assertEqual(body['stats'], {
            'wardrobe_count': 0,
            'swap_count': 0,
            'completed_swap_count': 0,
            'likes_received_count': 0,
        })
