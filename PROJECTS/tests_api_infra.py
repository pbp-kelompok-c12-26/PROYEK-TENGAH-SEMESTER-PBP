"""Test infrastruktur API: format error global, rate limit, dan dokumentasi OpenAPI."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APIClient, APITestCase

from digital_wardrobe.models import ClothingItem
from PROJECTS.api_errors import error_payload
from PROJECTS.throttles import BurstAnonThrottle, BurstUserThrottle, WriteUserThrottle


class ErrorPayloadTests(APITestCase):
    def test_field_errors(self):
        payload = error_payload(400, {'size': ['Wajib diisi.']})
        self.assertEqual(payload, {
            'ok': False, 'code': 400, 'error': 'validation_error',
            'detail': 'Periksa kembali isian yang ditandai.', 'errors': {'size': ['Wajib diisi.']},
        })

    def test_non_field_error_becomes_detail(self):
        payload = error_payload(400, ['Pilih minimal 1 pakaian.'])
        self.assertEqual(payload['detail'], 'Pilih minimal 1 pakaian.')
        self.assertEqual(payload['errors'], {'non_field_errors': ['Pilih minimal 1 pakaian.']})

    def test_legacy_message_and_message_field(self):
        legacy = error_payload(400, {'ok': False, 'message': 'Maksimal 50 pakaian sekali hapus.'})
        self.assertEqual(legacy['detail'], 'Maksimal 50 pakaian sekali hapus.')
        self.assertEqual(legacy['errors'], {})
        # Field serializer bernama "message" (Swap Request) tetap jadi error field.
        field = error_payload(400, {'message': ['Pesan terlalu panjang.']})
        self.assertEqual(field['errors'], {'message': ['Pesan terlalu panjang.']})

    def test_default_message_per_status(self):
        self.assertEqual(error_payload(404)['error'], 'not_found')
        self.assertEqual(error_payload(500)['detail'], 'Server sedang bermasalah. Coba lagi nanti.')


class GlobalErrorHandlingTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', password='Password123!')
        self.client = APIClient()

    def test_unauthenticated_request_uses_standard_format(self):
        body = self.client.get('/api/digital-wardrobe/items/').json()
        self.assertEqual(body['ok'], False)
        self.assertIn(body['code'], (401, 403))
        self.assertIn(body['error'], ('not_authenticated', 'permission_denied'))
        self.assertTrue(body['detail'])

    def test_validation_error(self):
        self.client.force_authenticate(self.user)
        response = self.client.post('/api/digital-wardrobe/items/', {}, format='multipart')
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body['error'], 'validation_error')
        self.assertIn('name', body['errors'])

    def test_not_found(self):
        self.client.force_authenticate(self.user)
        response = self.client.get('/api/digital-wardrobe/items/999999/')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['detail'], 'Pakaian tidak ditemukan.')

    def test_direct_error_response_is_normalized_by_middleware(self):
        self.client.force_authenticate(self.user)
        response = self.client.post('/api/digital-wardrobe/items/bulk-delete/', {'items': []}, format='json')
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body['error'], 'validation_error')
        self.assertEqual(body['detail'], 'Pilih minimal 1 pakaian yang ingin dihapus.')

    def test_unexpected_exception_returns_json_500(self):
        self.client.force_authenticate(self.user)
        self.client.raise_request_exception = False
        with patch.object(ClothingItem.objects, 'in_wardrobe', side_effect=RuntimeError('boom')), \
                self.assertLogs('PROJECTS.api_errors', level='ERROR'):
            response = self.client.get('/api/digital-wardrobe/items/')
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['error'], 'server_error')

    def test_success_responses_are_untouched(self):
        self.client.force_authenticate(self.user)
        response = self.client.get('/api/digital-wardrobe/items/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])


class ThrottleTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('alice', password='Password123!')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def tearDown(self):
        cache.clear()

    def rates(self, **rates):
        merged = {'anon': '1000/min', 'user': '1000/min', 'user_write': '1000/min', **rates}
        return patch.multiple(
            'rest_framework.throttling.SimpleRateThrottle', THROTTLE_RATES=merged,
        )

    def test_read_limit_returns_429_with_retry_after(self):
        with self.rates(user='2/min'):
            for _ in range(2):
                self.assertEqual(self.client.get('/api/digital-wardrobe/items/').status_code, 200)
            response = self.client.get('/api/digital-wardrobe/items/')
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response)
        body = response.json()
        self.assertEqual(body['error'], 'throttled')
        self.assertIn('Coba lagi dalam', body['detail'])

    def test_wrapper_and_class_view_count_once(self):
        # Wrapper @api_view memanggil class APIView lagi; kuota tidak boleh terpotong dua kali.
        with self.rates(user='3/min'):
            codes = [self.client.get('/api/digital-wardrobe/items/').status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_write_limit_only_counts_unsafe_methods(self):
        with self.rates(user_write='1/min'):
            self.client.post('/api/digital-wardrobe/items/bulk-delete/', {'items': [1]}, format='json')
            blocked = self.client.post('/api/digital-wardrobe/items/bulk-delete/', {'items': [1]}, format='json')
            read = self.client.get('/api/digital-wardrobe/items/')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(read.status_code, 200)

    def test_anon_limit(self):
        anon = APIClient()
        with self.rates(anon='1/min'):
            self.assertEqual(anon.get('/api/home/catalog/').status_code, 200)
            self.assertEqual(anon.get('/api/home/catalog/').status_code, 429)

    def test_throttle_classes_are_configured(self):
        from rest_framework.settings import api_settings
        self.assertEqual(
            api_settings.DEFAULT_THROTTLE_CLASSES,
            [BurstAnonThrottle, BurstUserThrottle, WriteUserThrottle],
        )


class ApiDocumentationTests(APITestCase):
    def test_schema_lists_all_modules(self):
        response = self.client.get('/api/schema/', HTTP_ACCEPT='application/vnd.oai.openapi+json')
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        paths = schema['paths']
        for path in (
            '/api/digital-wardrobe/items/', '/api/items-for-swap/', '/api/outfit-calendar/schedules/',
            '/api/swap-requests/', '/api/home/catalog/', '/api/home/onboarding/',
        ):
            self.assertIn(path, paths)
        self.assertIn('ApiError', schema['components']['schemas'])

    def test_swagger_and_redoc_pages(self):
        self.assertContains(self.client.get('/api/docs/'), 'swagger-ui')
        self.assertContains(self.client.get('/api/redoc/'), 'redoc')


class SafeFileCacheTests(APITestCase):
    """File cache yang terkunci request lain (Windows) tidak boleh membuat API 500."""

    def setUp(self):
        import tempfile
        from PROJECTS.cache import SafeFileBasedCache
        self.dir = tempfile.mkdtemp()
        self.cache = SafeFileBasedCache(self.dir, {})

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_locked_file_is_treated_as_cache_miss(self):
        self.cache.set('kuota', [1, 2, 3])
        locked = PermissionError(32, 'The process cannot access the file')
        with patch('os.remove', side_effect=locked), \
                patch.object(self.cache, '_is_expired', side_effect=locked):
            self.assertEqual(self.cache.get('kuota', 'default'), 'default')
        with patch('django.core.cache.backends.filebased.file_move_safe', side_effect=locked):
            self.cache.set('kuota', [4])  # tidak melempar error
        self.assertTrue(self.cache.add('baru', 1))
        self.assertEqual(self.cache.get('kuota'), [1, 2, 3])
