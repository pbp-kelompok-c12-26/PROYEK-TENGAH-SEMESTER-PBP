"""Test endpoint akun mobile (accounts/account_api.py)."""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.authtoken.models import Token

from home.tests import WilayahAPIMixin

from .models import UserProfile


class AccountAPITests(WilayahAPIMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(username='alice', password='Password123!')
        profile = UserProfile.for_user(self.user)
        profile.display_name = 'Alice'
        profile.phone_number = '081234567890'
        profile.save()

    def login(self):
        """Seperti aplikasi mobile: semua request berikutnya membawa header token."""
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.defaults['HTTP_AUTHORIZATION'] = f'Token {token.key}'

    def test_endpoints_require_login(self):
        self.assertEqual(self.client.get('/auth/profile/edit/').status_code, 401)
        self.assertEqual(self.client.post('/auth/password/').status_code, 401)
        self.assertEqual(self.client.post('/auth/delete/').status_code, 401)

    def test_edit_profile_get_returns_form_values_and_choices(self):
        self.login()
        body = self.client.get('/auth/profile/edit/').json()
        self.assertEqual(body['display_name'], 'Alice')
        self.assertEqual(body['phone_number'], '081234567890')
        self.assertTrue(body['choices']['styles'])
        self.assertEqual(body['choices']['shoe_sizes'][0], {'value': '35', 'label': '35'})
        self.assertEqual(body['bio_max'], 300)

    def test_edit_profile_saves_like_web_form(self):
        self.login()
        response = self.client.post('/auth/profile/edit/', {
            'display_name': 'Ally',
            'phone_number': '081234567891',
            'domicile_code': '3276',
            'bio': '  Suka thrifting.  ',
            'preferred_styles': ['casual'],
            'preferred_clothing_sizes': 'M,L',
            'preferred_shoe_sizes': ['40'],
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['message'], 'Profil berhasil diperbarui.')
        profile = UserProfile.for_user(self.user)
        self.assertEqual(profile.display_name, 'Ally')
        self.assertEqual(profile.bio, 'Suka thrifting.')
        self.assertEqual(profile.preferred_shoe_sizes, [40])
        self.assertEqual(profile.preferred_clothing_sizes, ['M', 'L'])
        self.assertEqual(profile.domicile_code, '3276')

    def test_edit_profile_returns_field_errors(self):
        self.login()
        response = self.client.post('/auth/profile/edit/', {'display_name': 'Ally'})
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body['error'], 'validation_error')
        self.assertEqual(body['errors']['phone_number'], ['Wajib diisi.'])
        self.assertIn('domicile_code', body['errors'])

    def test_change_password(self):
        self.login()
        bad = self.client.post('/auth/password/', {
            'old_password': 'salah', 'new_password1': 'Swapdrobe#2026', 'new_password2': 'Swapdrobe#2026',
        })
        self.assertEqual(bad.status_code, 400)
        self.assertIn('old_password', bad.json()['errors'])

        ok = self.client.post('/auth/password/', {
            'old_password': 'Password123!', 'new_password1': 'Swapdrobe#2026', 'new_password2': 'Swapdrobe#2026',
        })
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()['message'], 'Password berhasil diganti.')
        # Token tetap berlaku setelah ganti password
        self.assertEqual(self.client.get('/auth/profile/edit/').status_code, 200)

    def test_delete_account_logs_out(self):
        self.login()
        response = self.client.post('/auth/delete/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='alice').exists())
        self.assertEqual(self.client.get('/auth/profile/edit/').status_code, 401)

    def test_delete_account_with_swap_history_keeps_history_for_other_party(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from digital_wardrobe.models import ClothingItem, Outfit
        from items_for_swap.models import ItemForSwap
        from swap_requests.models import SwapRequest, SwapRequestNotification

        gif = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04'
               b'\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')

        def item(owner, name):
            return ClothingItem.objects.create(
                user=owner, name=name, category='top', size='M', gender='unisex',
                condition='good', color='black',
                image=SimpleUploadedFile(f'{name}.gif', gif, content_type='image/gif'))

        bob = User.objects.create_user(username='bob', password='Password123!')
        mine, theirs = item(self.user, 'Jaket Alice'), item(bob, 'Kaos Bob')
        ItemForSwap.list_item(mine, self.user, meeting_location='Depok')
        done = SwapRequest.objects.create(
            requester=bob, owner=self.user, requested_item=mine, offered_item=theirs,
            requested_item_name=mine.name, offered_item_name=theirs.name)
        done.accept()
        done.confirm(bob, SwapRequest.DONE)
        done.confirm(self.user, SwapRequest.DONE)
        kept = item(self.user, 'Celana Alice')
        outfit = Outfit.objects.create(user=self.user, name='Kuliah')
        outfit.items.set([kept])
        pending = SwapRequest.objects.create(
            requester=self.user, owner=bob, requested_item=theirs, offered_item=kept,
            requested_item_name=theirs.name, offered_item_name=kept.name)

        self.login()
        response = self.client.post('/auth/delete/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['message'], 'Akunmu telah berhasil dihapus.')

        # Riwayat Bima tetap ada; request aktif ditolak dan Bima mendapat notifikasinya.
        done.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(done.status, SwapRequest.COMPLETED)
        self.assertEqual(pending.status, SwapRequest.REJECTED)
        self.assertTrue(SwapRequestNotification.objects.filter(
            swap_request=pending, recipient=bob, status=SwapRequest.REJECTED).exists())
        self.assertTrue(ClothingItem.objects.filter(pk=mine.pk, user=bob).exists())
        bob_client = self.client_class()
        bob_client.defaults['HTTP_AUTHORIZATION'] = f'Token {Token.objects.create(user=bob).key}'
        rows = bob_client.get('/api/swap-requests/').json()
        self.assertEqual({row['id'] for row in rows}, {done.pk, pending.pk})
        detail = bob_client.get(f'/api/swap-requests/{done.pk}/').json()
        self.assertEqual(detail['owner_profile']['name'], 'Akun dihapus')
        self.assertEqual(bob_client.get('/auth/u/bob/').json()['stats']['completed_swap_count'], 1)

        # Akun yang dihapus: data pribadi & isinya hilang, tidak bisa login, username bebas.
        deleted = User.objects.get(pk=self.user.pk)
        self.assertFalse(deleted.is_active)
        self.assertFalse(deleted.has_usable_password())
        self.assertNotEqual(deleted.username, 'alice')
        profile = UserProfile.objects.get(user=deleted)
        self.assertIsNone(profile.phone_number)
        self.assertEqual(profile.bio, '')
        self.assertFalse(ClothingItem.objects.filter(user=deleted).exists())
        self.assertFalse(Outfit.objects.filter(user=deleted).exists())
        self.assertFalse(Token.objects.filter(user=deleted).exists())
        self.assertEqual(self.client.get('/auth/profile/edit/').status_code, 401)
        self.assertEqual(self.client_class().get(f'/auth/u/{deleted.username}/').status_code, 404)
        login = self.client_class().post('/auth/login/', {'username': 'alice', 'password': 'Password123!'})
        self.assertEqual(login.status_code, 401)
        self.assertTrue(User.objects.create_user(username='alice', password='Password123!').is_active)

    def test_public_profile_hides_phone_number(self):
        response = self.client.get('/auth/u/alice/')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['display_name'], 'Alice')
        self.assertNotIn('phone_number', body)
        self.assertFalse(body['is_own_profile'])
        self.assertEqual(body['stats']['swap_count'], 0)
        self.assertEqual(body['swap_listings'], [])

        self.login()
        self.assertTrue(self.client.get('/auth/u/alice/').json()['is_own_profile'])
        self.assertEqual(self.client.get('/auth/u/nobody/').status_code, 404)

    def test_public_profile_lists_available_listings_with_like_state(self):
        from digital_wardrobe.models import ClothingItem
        from home.models import LikedSwapItem
        from items_for_swap.models import ItemForSwap

        item = ClothingItem.objects.create(
            user=self.user, name='Kemeja', category='top', size='M', gender='unisex',
            condition='good', color='neutral',
        )
        listing = ItemForSwap.objects.create(clothing_item=item, user=self.user, meeting_location='Depok')
        viewer = User.objects.create_user(username='bob', password='Password123!')
        LikedSwapItem.objects.create(user=viewer, listing=listing)
        self.client.login(username='bob', password='Password123!')

        body = self.client.get('/auth/u/alice/').json()
        self.assertEqual(body['stats']['swap_count'], 1)
        self.assertEqual(body['stats']['likes_received_count'], 1)
        card = body['swap_listings'][0]
        self.assertEqual(card['id'], listing.pk)
        self.assertTrue(card['is_liked'])
        self.assertEqual(card['like_count'], 1)
        self.assertEqual(card['owner_name'], 'Alice')
