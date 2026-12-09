"""Test edge case CRUD lintas modul (Kalender, Outfit, Swap Request, Like)."""
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from digital_wardrobe.models import ClothingItem, Outfit
from home.models import LikedSwapItem
from items_for_swap.models import ItemForSwap
from outfit_calendar.models import OutfitSchedule
from swap_requests.models import SwapRequest


def make_item(user, name):
    return ClothingItem.objects.create(
        user=user, name=name, category='top', size='M', gender='unisex',
        condition='good', color='neutral',
    )


def token_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.get_or_create(user=user)[0].key}')
    return client


def worn_names(schedule_id):
    return [entry.name for entry in OutfitSchedule.objects.get(pk=schedule_id).worn_items.all()]


class ScheduleEditTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', password='pass12345')
        self.api = token_client(self.user)
        self.shirt = make_item(self.user, 'Kemeja')
        self.pants = make_item(self.user, 'Celana')
        self.outfit = Outfit.objects.create(user=self.user, name='Kampus')
        self.outfit.items.add(self.shirt)

    def schedule(self, days_from_today):
        response = self.api.post('/api/outfit-calendar/schedules/', {
            'date': (date.today() + timedelta(days=days_from_today)).isoformat(),
            'outfit_id': self.outfit.pk,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()['id']

    # ---------- jadwal lampau yang outfit-nya sudah dihapus ----------
    def test_api_edit_past_schedule_after_outfit_deleted(self):
        pk = self.schedule(-3)
        self.api.delete(f'/api/digital-wardrobe/outfits/{self.outfit.pk}/')

        response = self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'note': 'Kondangan'}, format='json')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(response.json()['outfit_id'])
        self.assertEqual(response.json()['note'], 'Kondangan')
        self.assertEqual(worn_names(pk), ['Kemeja'])

    def test_api_can_still_pick_new_outfit_for_deleted_outfit_schedule(self):
        pk = self.schedule(-3)
        self.api.delete(f'/api/digital-wardrobe/outfits/{self.outfit.pk}/')
        other = Outfit.objects.create(user=self.user, name='Kerja')
        other.items.add(self.pants)

        response = self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'outfit_id': other.pk}, format='json')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(worn_names(pk), ['Celana'])

    def test_api_schedule_with_outfit_still_requires_valid_outfit(self):
        pk = self.schedule(-3)
        stranger = User.objects.create_user('bob', password='pass12345')
        foreign = Outfit.objects.create(user=stranger, name='Punya Bob')
        response = self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'outfit_id': foreign.pk}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('outfit_id', response.json()['errors'])

    def test_web_edit_past_schedule_after_outfit_deleted(self):
        pk = self.schedule(-3)
        self.api.delete(f'/api/digital-wardrobe/outfits/{self.outfit.pk}/')
        self.client.force_login(self.user)
        day = OutfitSchedule.objects.get(pk=pk).date

        response = self.client.post(reverse('outfit_calendar:schedule_update', args=[pk]), {
            'date': day.isoformat(), 'outfit': '', 'note': 'Dari web',
        })

        self.assertEqual(response.status_code, 302)
        schedule = OutfitSchedule.objects.get(pk=pk)
        self.assertEqual(schedule.note, 'Dari web')
        self.assertIsNone(schedule.outfit_id)
        self.assertEqual(worn_names(pk), ['Kemeja'])

    # ---------- riwayat pakaian tidak berubah saat jadwal diedit ----------
    def test_api_edit_past_schedule_keeps_worn_items(self):
        pk = self.schedule(-5)
        self.api.patch(f'/api/digital-wardrobe/outfits/{self.outfit.pk}/', {'item_ids': [self.pants.pk]}, format='json')

        response = self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'note': 'Ubah catatan'}, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual([entry['name'] for entry in response.json()['worn_items']], ['Kemeja'])

    def test_web_edit_past_schedule_keeps_worn_items(self):
        pk = self.schedule(-5)
        self.outfit.items.set([self.pants])
        self.client.force_login(self.user)
        day = OutfitSchedule.objects.get(pk=pk).date

        self.client.post(reverse('outfit_calendar:schedule_update', args=[pk]), {
            'date': day.isoformat(), 'outfit': self.outfit.pk, 'note': 'Ubah catatan',
        })

        self.assertEqual(worn_names(pk), ['Kemeja'])

    def test_edit_future_schedule_follows_current_outfit(self):
        """Jadwal mendatang belum menjadi riwayat, jadi tetap mengikuti isi outfit saat diedit."""
        pk = self.schedule(4)
        self.outfit.items.set([self.pants])
        self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'note': 'Ubah'}, format='json')
        self.assertEqual(worn_names(pk), ['Celana'])

    def test_moving_past_schedule_keeps_last_worn_date_correct(self):
        pk = self.schedule(-5)
        new_day = date.today() - timedelta(days=2)
        self.api.patch(f'/api/outfit-calendar/schedules/{pk}/', {'date': new_day.isoformat()}, format='json')
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.last_worn_date, new_day)


class OutfitItemRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', password='pass12345')
        self.api = token_client(self.user)

    def test_new_outfit_rejects_item_deleted_from_wardrobe(self):
        item = make_item(self.user, 'Jaket lama')
        item.deleted_at = date.today()
        item.save()
        response = self.api.post('/api/digital-wardrobe/outfits/', {'name': 'Baru', 'item_ids': [item.pk]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['errors']['item_ids'],
                         ['Pakaian yang sudah dihapus dari lemari tidak bisa ditambahkan ke outfit.'])

    def test_existing_deleted_item_can_stay_when_outfit_edited(self):
        item, other = make_item(self.user, 'Jaket lama'), make_item(self.user, 'Kaos')
        outfit = Outfit.objects.create(user=self.user, name='Lama')
        outfit.items.add(item)
        item.deleted_at = date.today()
        item.save()
        response = self.api.patch(f'/api/digital-wardrobe/outfits/{outfit.pk}/',
                                  {'item_ids': [item.pk, other.pk]}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

    def test_new_outfit_may_use_item_offered_for_swap(self):
        item = make_item(self.user, 'Dress')
        ClothingItem.objects.filter(pk=item.pk).update(is_listed_for_swap=True)
        response = self.api.post('/api/digital-wardrobe/outfits/', {'name': 'Pesta', 'item_ids': [item.pk]}, format='json')
        self.assertEqual(response.status_code, 201, response.content)


class SwapRequestEdgeCaseTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', password='pass12345')
        self.requester = User.objects.create_user('requester', password='pass12345')
        self.wanted = make_item(self.owner, 'Dress')
        ItemForSwap.objects.create(clothing_item=self.wanted, user=self.owner, meeting_location='Depok')
        ClothingItem.objects.filter(pk=self.wanted.pk).update(is_listed_for_swap=True)
        self.offer1 = make_item(self.requester, 'Kaos 1')
        self.offer2 = make_item(self.requester, 'Kaos 2')
        self.api = token_client(self.requester)

    def request_swap(self, offered):
        return self.api.post('/api/swap-requests/', {
            'requested_item_id': self.wanted.pk, 'offered_item_id': offered.pk,
        }, format='json')

    def test_second_active_request_for_same_item_is_rejected(self):
        self.assertEqual(self.request_swap(self.offer1).status_code, 201)
        response = self.request_swap(self.offer2)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()['detail'],
            'Kamu sudah memiliki request aktif untuk pakaian ini. Lanjutkan dari detail request tersebut.',
        )
        self.assertEqual(SwapRequest.objects.count(), 1)

    def test_can_request_again_after_previous_request_rejected(self):
        first = SwapRequest.objects.get(pk=self.request_swap(self.offer1).json()['id'])
        first.reject(actor=self.owner)
        self.assertEqual(self.request_swap(self.offer2).status_code, 201)

    def test_simultaneous_done_confirmations_complete_the_swap(self):
        swap = SwapRequest.objects.get(pk=self.request_swap(self.offer1).json()['id'])
        swap.accept()
        # Dua perangkat memegang data lama yang sama, lalu menekan "Selesai" hampir bersamaan.
        from_owner = SwapRequest.objects.get(pk=swap.pk)
        from_requester = SwapRequest.objects.get(pk=swap.pk)
        from_owner.confirm(self.owner, SwapRequest.DONE)
        from_requester.confirm(self.requester, SwapRequest.DONE)

        swap.refresh_from_db()
        self.assertEqual(swap.status, SwapRequest.COMPLETED)
        self.wanted.refresh_from_db()
        self.assertEqual(self.wanted.user, self.requester)

    def test_confirm_after_swap_cancelled_elsewhere_changes_nothing(self):
        swap = SwapRequest.objects.get(pk=self.request_swap(self.offer1).json()['id'])
        swap.accept()
        stale = SwapRequest.objects.get(pk=swap.pk)
        SwapRequest.objects.get(pk=swap.pk).confirm(self.owner, SwapRequest.CANCEL)
        stale.confirm(self.requester, SwapRequest.DONE)
        swap.refresh_from_db()
        self.assertEqual(swap.status, SwapRequest.REJECTED)
        self.assertEqual(swap.requester_confirmation, '')


class LikeStateTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user('owner', password='pass12345')
        self.fan = User.objects.create_user('fan', password='pass12345')
        item = make_item(owner, 'Topi')
        self.listing = ItemForSwap.objects.create(clothing_item=item, user=owner, meeting_location='Depok')
        ClothingItem.objects.filter(pk=item.pk).update(is_listed_for_swap=True)
        self.api = token_client(self.fan)
        self.url = f'/api/home/items-for-swap/{self.listing.pk}/like/'

    def test_like_twice_stays_liked(self):
        """Klik ganda, atau like dari HP setelah sudah disukai di web."""
        self.api.post(self.url, {'liked': True}, format='json')
        response = self.api.post(self.url, {'liked': True}, format='json')
        self.assertEqual(response.json(), {'liked': True, 'like_count': 1})

    def test_unlike_twice_stays_unliked(self):
        LikedSwapItem.objects.create(user=self.fan, listing=self.listing)
        self.api.post(self.url, {'liked': False}, format='json')
        response = self.api.post(self.url, {'liked': False}, format='json')
        self.assertEqual(response.json(), {'liked': False, 'like_count': 0})

    def test_form_value_from_website(self):
        response = self.api.post(self.url, {'liked': 'true'})
        self.assertTrue(response.json()['liked'])

    def test_without_liked_field_still_toggles(self):
        self.assertTrue(self.api.post(self.url).json()['liked'])
        self.assertFalse(self.api.post(self.url).json()['liked'])
