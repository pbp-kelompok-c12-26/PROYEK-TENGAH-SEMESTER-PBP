"""Test API onboarding untuk aplikasi mobile (home/api_views.py)."""
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from accounts.models import UserProfile
from accounts.tests import make_image_bytes


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class OnboardingAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='fanny', password='Password123!')
        self.client.force_login(self.user)

    def profile(self):
        return UserProfile.for_user(self.user)

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get('/api/home/onboarding/').status_code, 401)
        self.assertEqual(self.client.post('/api/home/onboarding/skip/').status_code, 401)

    def test_get_returns_profile_and_marks_onboarding_shown(self):
        self.assertFalse(self.profile().onboarding_completed)
        response = self.client.get('/api/home/onboarding/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['username'], 'fanny')
        self.assertEqual(data['display_name'], 'fanny')
        self.assertIsNone(data['profile_picture'])
        self.assertEqual(data['preferred_styles'], [])
        # Sama dengan login pertama di website: langsung dianggap sudah ditampilkan
        self.assertTrue(self.profile().onboarding_completed)

    def test_profile_step_saves_fields_and_picture(self):
        picture = SimpleUploadedFile('avatar.png', make_image_bytes('PNG'), content_type='image/png')
        response = self.client.post('/api/home/onboarding/profile/', {
            'display_name': 'Fanny',
            'bio': 'Suka gaya kasual.',
            'preferred_styles': 'casual,y2k',
            'profile_picture': picture,
        })
        self.assertEqual(response.status_code, 200)
        profile = self.profile()
        self.assertEqual(profile.display_name, 'Fanny')
        self.assertEqual(profile.bio, 'Suka gaya kasual.')
        self.assertEqual(profile.preferred_styles, ['casual', 'y2k'])
        self.assertTrue(profile.profile_picture)
        self.assertTrue(response.json()['profile_picture'].startswith('http'))

    def test_profile_step_uses_web_form_validation(self):
        response = self.client.post('/api/home/onboarding/profile/', {'display_name': ''})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['errors']['display_name'], ['This field is required.'])

        response = self.client.post('/api/home/onboarding/profile/', {'display_name': 'x' * 16})
        self.assertEqual(response.status_code, 400)
        self.assertIn('display_name', response.json()['errors'])

        bad = SimpleUploadedFile('avatar.gif', b'GIF89a', content_type='image/gif')
        response = self.client.post('/api/home/onboarding/profile/', {
            'display_name': 'Fanny', 'profile_picture': bad,
        })
        self.assertEqual(response.json()['errors']['profile_picture'], ['Foto harus berformat JPG atau PNG.'])

    def test_sizes_step_saves_and_completes_onboarding(self):
        response = self.client.post('/api/home/onboarding/sizes/', {
            'preferred_clothing_sizes': ['S', 'M'],
            'preferred_shoe_sizes': ['38', '39'],
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['message'], 'Profilmu sudah siap, fanny! Selamat menjelajah.')
        profile = self.profile()
        self.assertEqual(profile.preferred_clothing_sizes, ['S', 'M'])
        self.assertEqual(profile.preferred_shoe_sizes, [38, 39])
        self.assertTrue(profile.onboarding_completed)

    def test_sizes_step_rejects_unknown_size(self):
        response = self.client.post('/api/home/onboarding/sizes/', {
            'preferred_clothing_sizes': ['XXXL'],
        }, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('preferred_clothing_sizes', response.json()['errors'])

    def test_skip_marks_onboarding_completed(self):
        response = self.client.post('/api/home/onboarding/skip/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.profile().onboarding_completed)
