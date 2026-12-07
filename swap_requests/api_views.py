from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from django.db.models import Count, Q

from digital_wardrobe.models import ClothingItem
from items_for_swap.models import ItemForSwap

from .forms import offerable_items
from .models import SwapRequest
from .serializers import (SwapItemSerializer, SwapRequestCreateSerializer, SwapRequestSerializer,
                          SwapRequestUpdateSerializer)
from .views import _cycle_scope, _delete_swap_for_party, _filter_cycle_scope


def _detail_context(request):
    """Konteks serializer untuk halaman detail (statistik pihak, kontak, link listing)."""
    return {'request': request, 'detail': True}


def _unread_count(user):
    """Jumlah notifikasi belum dibaca per request (sama dengan views._index_context)."""
    return Count('notifications', filter=Q(notifications__recipient=user,
                                             notifications__read_at__isnull=True))


class SwapRequestAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(self, pk):
        try:
            return (SwapRequest.objects.select_related('requester', 'owner', 'requested_item', 'offered_item')
                    .visible_to(self.request.user).get(pk=pk))
        except SwapRequest.DoesNotExist:
            raise NotFound('Swap request tidak ditemukan.')


class SwapRequestListAPIView(SwapRequestAPIView):
    def get(self, request):
        SwapRequest.objects.sync_availability()
        swaps = (SwapRequest.objects.select_related('requester', 'owner', 'requested_item', 'offered_item')
                 .visible_to(request.user).annotate(unread_notification_count=_unread_count(request.user)))
        return Response(SwapRequestSerializer(swaps, many=True, context={'request': request}).data)

    def post(self, request):
        serializer = SwapRequestCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        swap = serializer.save()
        return Response(SwapRequestSerializer(swap, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)


class SwapRequestDetailAPIView(SwapRequestAPIView):
    def get(self, request, pk):
        SwapRequest.objects.sync_availability()
        swap = self.get_object(pk)
        swap.mark_seen_by(request.user)
        return Response(SwapRequestSerializer(swap, context=_detail_context(request)).data)

    def put(self, request, pk):
        return self._update(request, pk, False)

    def patch(self, request, pk):
        return self._update(request, pk, True)

    def _update(self, request, pk, partial):
        swap = self.get_object(pk)
        if not swap.can_edit(request.user):
            raise PermissionDenied('Hanya pengirim yang dapat mengubah request Pending.')
        serializer = SwapRequestUpdateSerializer(swap, data=request.data, partial=partial,
                                                 context={'request': request})
        serializer.is_valid(raise_exception=True)
        return Response(SwapRequestSerializer(serializer.save(), context=_detail_context(request)).data)

    def delete(self, request, pk):
        swap = self.get_object(pk)
        if not swap.can_delete:
            return Response({'detail': 'Request yang menunggu pertukaran tidak bisa dihapus.'}, status=409)
        _delete_swap_for_party(swap, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SwapRequestRespondAPIView(SwapRequestAPIView):
    def post(self, request, pk):
        swap = self.get_object(pk)
        if not swap.can_respond(request.user):
            raise PermissionDenied('Hanya pemilik pakaian yang dapat merespons request Pending.')
        action = request.data.get('action')
        if action == 'accept':
            try:
                swap.accept()
            except DjangoValidationError as error:
                return Response({'detail': ' '.join(error.messages)}, status=409)
        elif action == 'reject':
            swap.reject(actor=request.user)
        else:
            raise ValidationError({'action': 'Pilih accept atau reject.'})
        return Response(SwapRequestSerializer(swap, context=_detail_context(request)).data)


class SwapRequestConfirmAPIView(SwapRequestAPIView):
    def post(self, request, pk):
        swap = self.get_object(pk)
        choice = request.data.get('choice')
        if swap.status != SwapRequest.AWAITING:
            return Response({'detail': 'Konfirmasi hanya tersedia untuk swap yang menunggu pertukaran.'}, status=409)
        if choice not in dict(SwapRequest.CONFIRM_CHOICES):
            raise ValidationError({'choice': 'Pilih done atau cancel.'})
        swap.confirm(request.user, choice)
        return Response(SwapRequestSerializer(swap, context=_detail_context(request)).data)


class SwapRequestBulkDeleteAPIView(SwapRequestAPIView):
    def post(self, request):
        values = request.data.getlist('swap_ids') if hasattr(request.data, 'getlist') else request.data.get('swap_ids', [])
        if not isinstance(values, list):
            values = [values]
        ids = {int(value) for value in values if str(value).isdigit()}
        processed = 0
        # Sama dengan views.bulk_delete: select_for_update() wajib dijalankan DI DALAM
        # transaksi. Kalau di luar, PostgreSQL (PWS) error "select_for_update cannot be
        # used outside of a transaction" (SQLite lokal mengabaikannya, jadi tidak terlihat).
        with transaction.atomic():
            swaps = list(SwapRequest.objects.visible_to(request.user).filter(pk__in=ids)
                         .exclude(status=SwapRequest.AWAITING)
                         # Hindari mengunci sisi nullable dari LEFT JOIN di PostgreSQL.
                         .select_related(None).select_for_update())
            for swap in swaps:
                if _delete_swap_for_party(swap, request.user):
                    processed += 1
        return Response({'ok': True, 'processed': processed})


class SwapRequestFormContextAPIView(SwapRequestAPIView):
    """Data form Ajukan/Edit swap (sama dengan views.create dan views.update saat GET).

    ?item=<id pakaian yang diminta> untuk ajukan baru, ?swap=<id request> untuk edit.
    """

    def get(self, request):
        swap_id = str(request.query_params.get('swap', ''))
        if swap_id.isdigit():
            swap = self.get_object(int(swap_id))
            if not swap.can_edit(request.user):
                return Response({'detail': 'Request ini sudah tidak bisa diedit.'}, status=409)
            items = offerable_items(request.user)
            if swap.offered_item_id:
                items = items | ClothingItem.objects.filter(pk=swap.offered_item_id)
            return Response({
                'existing_request_id': None,
                'swap_id': swap.pk,
                'offered_item_id': swap.offered_item_id,
                'message': swap.message,
                'requested_item': SwapItemSerializer(swap.requested_item, context={'request': request}).data
                if swap.requested_item else None,
                'offerable_items': SwapItemSerializer(items.distinct().order_by('name'), many=True,
                                                      context={'request': request}).data,
                'has_offerable': True,
            })

        item_id = str(request.query_params.get('item', ''))
        if item_id.isdigit():
            existing = SwapRequest.objects.filter(
                requester=request.user, requested_item_id=item_id,
                status__in=(SwapRequest.PENDING, SwapRequest.AWAITING), requester_hidden=False,
            ).order_by('-created_at').first()
            if existing:
                return Response({
                    'existing_request_id': existing.pk,
                    'detail': 'Kamu sudah memiliki request aktif untuk pakaian ini. Lanjutkan dari detail request tersebut.',
                })
            listing = (ItemForSwap.objects.available()
                       .filter(clothing_item_id=item_id, clothing_item__deleted_at__isnull=True,
                               clothing_item__is_listed_for_swap=True)
                       .select_related('clothing_item__user').first())
            requested_item = listing.clothing_item if listing else None
        else:
            requested_item = None
        if requested_item is None:
            raise NotFound('Pakaian yang ingin kamu tukar tidak ditemukan atau sudah tidak tersedia.')
        if requested_item.user_id == request.user.pk:
            return Response({'detail': 'Itu pakaianmu sendiri.'}, status=400)
        items = offerable_items(request.user)
        return Response({
            'existing_request_id': None,
            'swap_id': None,
            'offered_item_id': None,
            'message': '',
            'requested_item': SwapItemSerializer(requested_item, context={'request': request}).data,
            'offerable_items': SwapItemSerializer(items, many=True, context={'request': request}).data,
            'has_offerable': items.exists(),
        })


class SwapRequestItemRequestsAPIView(SwapRequestAPIView):
    """Semua request untuk satu pakaian milikku (sama dengan views.item_requests)."""

    def get(self, request, item_id):
        SwapRequest.objects.sync_availability()
        cycle_scope = _cycle_scope(request.query_params)
        request_qs = _filter_cycle_scope(
            SwapRequest.objects.filter(owner=request.user, owner_hidden=False, requested_item_id=item_id),
            cycle_scope,
        )
        request_qs.mark_seen_by(request.user)
        swaps = list(_filter_cycle_scope(
            SwapRequest.objects.select_related('requester', 'owner', 'requested_item', 'offered_item')
            .filter(owner=request.user, owner_hidden=False, requested_item_id=item_id)
            .annotate(unread_notification_count=_unread_count(request.user)),
            cycle_scope,
        ).order_by('-created_at', '-pk'))
        item = swaps[0].requested_item if swaps else ClothingItem.objects.filter(pk=item_id).first()
        if item is None or (not swaps and item.user_id != request.user.pk):
            raise NotFound('Pakaian tidak ditemukan.')
        return Response({
            'item': SwapItemSerializer(item, context={'request': request}).data,
            'item_name': swaps[0].requested_item_name if swaps else item.name,
            'cycle': cycle_scope if cycle_scope is not None else '',
            'requests': SwapRequestSerializer(swaps, many=True, context={'request': request}).data,
        })


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_form_context(request):
    return SwapRequestFormContextAPIView.as_view()(request._request)


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_item_requests(request, item_id):
    return SwapRequestItemRequestsAPIView.as_view()(request._request, item_id=item_id)


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_list(request):
    return SwapRequestListAPIView.as_view()(request._request)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_detail(request, pk):
    return SwapRequestDetailAPIView.as_view()(request._request, pk=pk)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_respond(request, pk):
    return SwapRequestRespondAPIView.as_view()(request._request, pk=pk)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_confirm(request, pk):
    return SwapRequestConfirmAPIView.as_view()(request._request, pk=pk)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def swap_request_bulk_delete(request):
    return SwapRequestBulkDeleteAPIView.as_view()(request._request)
