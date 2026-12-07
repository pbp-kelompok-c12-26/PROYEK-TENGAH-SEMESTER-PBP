"""Test field & endpoint API Swap Request yang dipakai aplikasi mobile (Flutter)."""
from rest_framework.test import APIClient
from django.db import connection
from django.test import TestCase, TransactionTestCase

from .models import SwapRequest
from .tests import SwapDataMixin


class SwapRequestMobileAPITests(SwapDataMixin, TestCase):
    def api(self, user):
        client = APIClient()
        client.force_login(user)
        return client

    def test_list_includes_profiles_unread_count_and_cycle(self):
        listing = self.make_listing()
        offered = self.make_item('Offered garment', user=self.requester)
        swap = self.make_swap(requested_item=listing.clothing_item, offered_item=offered,
                              requested_listing_cycle_key=listing.cycle_key)
        response = self.api(self.owner).get('/api/swap-requests/')
        self.assertEqual(response.status_code, 200)
        data = next(row for row in response.data if row['id'] == swap.pk)
        self.assertEqual(data['unread_count'], 1)
        self.assertEqual(data['requester_profile']['username'], 'requester')
        self.assertEqual(data['requested_listing_cycle_key'], listing.cycle_key)
        self.assertEqual(data['status_label'], 'Pending')
        self.assertTrue(data['can_respond'])
        self.assertNotIn('phone_number', data['requester_profile'])
        self.assertNotIn('wardrobe_count', data['requester_profile'])

    def test_detail_includes_stats_listing_and_contact_only_when_awaiting(self):
        listing = self.make_listing()
        offered = self.make_item('Offered garment', user=self.requester)
        swap = self.make_swap(requested_item=listing.clothing_item, offered_item=offered,
                              requested_listing_cycle_key=listing.cycle_key)
        client = self.api(self.requester)
        pending = client.get(f'/api/swap-requests/{swap.pk}/').data
        self.assertEqual(pending['requested_listing_id'], listing.pk)
        self.assertIn('wardrobe_count', pending['owner_profile'])
        self.assertNotIn('phone_number', pending['owner_profile'])

        swap.status = SwapRequest.AWAITING
        swap.save()
        awaiting = client.get(f'/api/swap-requests/{swap.pk}/').data
        self.assertIn('phone_number', awaiting['owner_profile'])
        self.assertIn('email', awaiting['requester_profile'])

    def test_form_context_for_new_request(self):
        listing = self.make_listing()
        self.make_item('Offered garment', user=self.requester)
        response = self.api(self.requester).get(
            f'/api/swap-requests/form-context/?item={listing.clothing_item_id}')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['requested_item']['owner'], 'owner')
        self.assertEqual([i['name'] for i in response.data['offerable_items']], ['Offered garment'])
        self.assertTrue(response.data['has_offerable'])

    def test_form_context_redirects_to_existing_and_blocks_own_item(self):
        listing = self.make_listing()
        offered = self.make_item('Offered garment', user=self.requester)
        own = self.api(self.owner).get(
            f'/api/swap-requests/form-context/?item={listing.clothing_item_id}')
        self.assertEqual(own.status_code, 400)
        swap = self.make_swap(requested_item=listing.clothing_item, offered_item=offered)
        existing = self.api(self.requester).get(
            f'/api/swap-requests/form-context/?item={listing.clothing_item_id}')
        self.assertEqual(existing.data['existing_request_id'], swap.pk)
        missing = self.api(self.requester).get('/api/swap-requests/form-context/?item=999999')
        self.assertEqual(missing.status_code, 404)

    def test_form_context_for_edit_keeps_current_offer(self):
        listing = self.make_listing()
        offered = self.make_item('Offered garment', user=self.requester)
        swap = self.make_swap(requested_item=listing.clothing_item, offered_item=offered)
        response = self.api(self.requester).get(f'/api/swap-requests/form-context/?swap={swap.pk}')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['offered_item_id'], offered.pk)
        self.assertIn(offered.pk, [i['id'] for i in response.data['offerable_items']])
        blocked = self.api(self.owner).get(f'/api/swap-requests/form-context/?swap={swap.pk}')
        self.assertEqual(blocked.status_code, 409)

    def test_item_requests_marks_notifications_as_seen(self):
        listing = self.make_listing()
        offered = self.make_item('Offered garment', user=self.requester)
        swap = self.make_swap(requested_item=listing.clothing_item, offered_item=offered,
                              requested_listing_cycle_key=listing.cycle_key)
        client = self.api(self.owner)
        response = client.get(
            f'/api/swap-requests/item/{listing.clothing_item_id}/', {'cycle': listing.cycle_key})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([row['id'] for row in response.data['requests']], [swap.pk])
        listed = client.get('/api/swap-requests/').data
        self.assertEqual(next(row for row in listed if row['id'] == swap.pk)['unread_count'], 0)
        self.assertEqual(self.api(self.outsider).get(
            f'/api/swap-requests/item/{listing.clothing_item_id}/').status_code, 404)


class SwapRequestBulkDeleteAPITests(SwapDataMixin, TransactionTestCase):
    """POST /api/swap-requests/bulk-delete/ (tombol "Hapus pilihan" di aplikasi).

    Memakai TransactionTestCase: TestCase biasa membungkus setiap test dalam transaksi,
    jadi kesalahan "select_for_update di luar transaksi" tidak akan pernah terlihat.
    """

    def setUp(self):
        self.setUpTestData()  # TransactionTestCase tidak menjalankan setUpTestData sendiri
        self.client = APIClient()
        self.client.force_login(self.requester)

    def bulk_delete(self, ids):
        return self.client.post('/api/swap-requests/bulk-delete/', {'swap_ids': ids}, format='json')

    def test_deletes_selected_requests_and_skips_awaiting(self):
        pending = self.make_swap()
        rejected = self.make_swap(status=SwapRequest.REJECTED)
        awaiting = self.make_swap(status=SwapRequest.AWAITING)

        response = self.bulk_delete([pending.pk, rejected.pk, awaiting.pk])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {'ok': True, 'processed': 2})
        self.assertFalse(SwapRequest.objects.filter(pk=pending.pk).exists())
        rejected.refresh_from_db()
        self.assertTrue(rejected.requester_hidden)
        awaiting.refresh_from_db()
        self.assertFalse(awaiting.requester_hidden)

    def test_selects_requests_inside_a_transaction(self):
        """Di PostgreSQL (PWS), SELECT ... FOR UPDATE di luar transaksi = error 500."""
        swap = self.make_swap()
        table = SwapRequest._meta.db_table
        selects_outside_transaction = []

        def watch(execute, sql, params, many, context):
            if sql.lstrip().upper().startswith('SELECT') and f'FROM "{table}"' in sql                     and not connection.in_atomic_block:
                selects_outside_transaction.append(sql)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(watch):
            response = self.bulk_delete([swap.pk])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(selects_outside_transaction, [])
