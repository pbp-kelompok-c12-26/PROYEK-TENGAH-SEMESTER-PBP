"""Halaman 404 SwapDrobe (templates/404.html) untuk item yang sudah dihapus / tidak ada."""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings


# Template 404 khusus hanya dipakai Django saat DEBUG = False (seperti di PWS).
@override_settings(DEBUG=False)
class NotFoundPageTests(TestCase):
    def test_item_swap_yang_tidak_ada_memakai_halaman_404_swapdrobe(self):
        response = self.client.get('/items-for-swap/999999/')

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
        self.assertContains(response, 'Item ini sudah tidak tersedia', status_code=404)
        self.assertContains(response, 'Jelajahi pakaian lain', status_code=404)

    def test_pakaian_yang_tidak_ada_saat_login_juga_memakai_halaman_404(self):
        user = User.objects.create_user('pemilik', password='pass12345')
        self.client.force_login(user)

        response = self.client.get('/digital-wardrobe/items/999999/')

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
