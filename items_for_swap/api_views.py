from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import BooleanField, Count, Exists, OuterRef, Value
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from home.models import LikedSwapItem

from .forms import swap_candidates
from .models import ItemForSwap, get_photo_url
from .serializers import ItemForSwapSerializer


def is_publicly_available(listing):
    item = listing.clothing_item
    return listing.is_available and item.deleted_at is None and item.is_listed_for_swap


class ListingListAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        listings = ItemForSwap.objects.available().select_related('clothing_item', 'user').filter(
            clothing_item__deleted_at__isnull=True, clothing_item__is_listed_for_swap=True,
        )
        if request.user.is_authenticated:
            listings = listings.exclude(user=request.user)
        return Response(ItemForSwapSerializer(listings, many=True, context={'request': request}).data)

    def post(self, request):
        if not request.user.is_authenticated:
            raise PermissionDenied('Login diperlukan untuk menawarkan pakaian.')
        serializer = ItemForSwapSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        try:
            listing = serializer.save()
        except DjangoValidationError as error:
            return Response({'detail': ' '.join(error.messages)}, status=409)
        return Response(ItemForSwapSerializer(listing, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)


class MyListingListAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        listings = ItemForSwap.objects.mine(request.user)
        return Response(ItemForSwapSerializer(listings, many=True, context={'request': request}).data)


class CandidateListAPIView(APIView):
    """Pilihan "Tambahkan pakaian" pada form tambah (sama dengan ItemForSwapForm)."""
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        items = swap_candidates(request.user)
        return Response([
            {
                'id': item.pk,
                'name': item.name,
                'size_label': item.size_label,
                'label': f'{item.name} · {item.size_label}',
                'photo_url': get_photo_url(item),
            }
            for item in items
        ])


class ListingDetailAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get_object(self, pk, for_write=False):
        try:
            listing = ItemForSwap.objects.select_related('clothing_item', 'user').get(pk=pk)
        except ItemForSwap.DoesNotExist:
            raise NotFound('Item swap tidak ditemukan.')
        if for_write:
            if not self.request.user.is_authenticated:
                raise PermissionDenied('Login diperlukan.')
            if listing.user_id != self.request.user.id:
                raise PermissionDenied('Kamu tidak punya akses ke item swap ini.')
        return listing

    def get(self, request, pk):
        """Sama dengan views.detail: pemilik, listing yang masih bisa dijelajahi,
        pihak request terkait, atau user yang sudah menyukai listing boleh melihat."""
        listing = self.get_object(pk)
        user = request.user
        is_authenticated = user.is_authenticated
        is_owner = is_authenticated and listing.user_id == user.id
        is_liked = is_authenticated and LikedSwapItem.objects.filter(user=user, listing=listing).exists()
        existing_request = None
        has_related_request = False
        if is_authenticated and not is_owner:
            from swap_requests.models import SwapRequest
            if is_publicly_available(listing):
                existing_request = SwapRequest.objects.filter(
                    requester=user,
                    requested_item_id=listing.clothing_item_id,
                    status__in=(SwapRequest.PENDING, SwapRequest.AWAITING),
                    requester_hidden=False,
                ).order_by('-created_at').first()
            has_related_request = SwapRequest.objects.visible_to(user).filter(
                requested_item_id=listing.clothing_item_id,
            ).exists()
        if not is_owner and not is_publicly_available(listing) and not has_related_request and not is_liked:
            raise NotFound('Item swap tidak ditemukan.')

        others = (ItemForSwap.objects.available().filter(user=listing.user)
                  .exclude(pk=listing.pk).select_related('clothing_item', 'user')
                  .annotate(like_count=Count('likes')))
        if is_authenticated:
            others = others.annotate(is_liked=Exists(LikedSwapItem.objects.filter(
                user=user, listing_id=OuterRef('pk'),
            )))
        else:
            others = others.annotate(is_liked=Value(False, output_field=BooleanField()))
        context = {'request': request}
        data = ItemForSwapSerializer(listing, context=context).data
        data.update({
            'is_owner': is_owner,
            'existing_request_id': existing_request.pk if existing_request else None,
            'can_request': bool(not is_owner and listing.is_available and not existing_request),
            'others': ItemForSwapSerializer(others[:3], many=True, context=context).data,
        })
        return Response(data)

    def put(self, request, pk):
        return self._update(request, pk, False)

    def patch(self, request, pk):
        return self._update(request, pk, True)

    def _update(self, request, pk, partial):
        listing = self.get_object(pk, for_write=True)
        if 'clothing_item_id' in request.data:
            return Response({'clothing_item_id': ['Pakaian pada listing tidak dapat diganti.']}, status=400)
        serializer = ItemForSwapSerializer(listing, data=request.data, partial=partial,
                                           context={'request': request})
        serializer.is_valid(raise_exception=True)
        try:
            listing = serializer.save()
        except DjangoValidationError as error:
            return Response({'detail': ' '.join(error.messages)}, status=409)
        return Response(ItemForSwapSerializer(listing, context={'request': request}).data)

    def delete(self, request, pk):
        listing = self.get_object(pk, for_write=True)
        try:
            listing.return_to_wardrobe()
        except DjangoValidationError as error:
            return Response({'detail': ' '.join(error.messages)}, status=409)
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([AllowAny])
def listing_list(request):
    return ListingListAPIView.as_view()(request._request)


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def my_listing_list(request):
    return MyListingListAPIView.as_view()(request._request)


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def candidate_list(request):
    return CandidateListAPIView.as_view()(request._request)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([AllowAny])
def listing_detail(request, pk):
    return ListingDetailAPIView.as_view()(request._request, pk=pk)
