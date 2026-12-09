"""
Anotasi OpenAPI (drf-spectacular) untuk endpoint /api/ dan /auth/.

View API tiap modul berupa class APIView yang menyusun respons sendiri (bukan
GenericAPIView), sehingga drf-spectacular tidak bisa menebak serializer-nya.
Anotasi dikumpulkan di sini supaya kode modul tidak perlu diubah; modul ini
diimpor oleh PROJECTS/urls.py sebelum skema dibuat.
"""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view, inline_serializer,
)
from rest_framework import serializers

from accounts import account_api as account
from accounts import auth_views as auth
from digital_wardrobe import api_views as wardrobe
from digital_wardrobe.serializers import ClothingItemSerializer, OutfitSerializer
from home import api_views as home
from items_for_swap import api_views as listings
from items_for_swap.serializers import ItemForSwapSerializer
from outfit_calendar import api_views as calendar
from outfit_calendar.serializers import OutfitScheduleSerializer
from swap_requests import api_views as swaps
from swap_requests.serializers import (
    SwapRequestCreateSerializer, SwapRequestSerializer, SwapRequestUpdateSerializer,
)

# ---------------------------------------------------------------- error umum

ErrorSerializer = inline_serializer('ApiError', {
    'ok': serializers.BooleanField(default=False),
    'code': serializers.IntegerField(help_text='Status HTTP'),
    'error': serializers.CharField(help_text='validation_error, not_authenticated, permission_denied, '
                                             'not_found, conflict, throttled, server_error, ...'),
    'detail': serializers.CharField(help_text='Pesan untuk ditampilkan ke pengguna'),
    'errors': serializers.DictField(child=serializers.ListField(child=serializers.CharField()),
                                    help_text='Error per field (kosong jika bukan error validasi)'),
})


def errors(*codes):
    text = {
        400: 'Data tidak valid', 401: 'Belum login', 403: 'Tidak punya akses / token CSRF salah',
        404: 'Tidak ditemukan', 409: 'Konflik dengan data lain', 429: 'Terlalu banyak permintaan',
    }
    return {code: OpenApiResponse(ErrorSerializer, description=text[code]) for code in codes}


AUTH = errors(401, 403, 429)
NO_CONTENT = {204: OpenApiResponse(description='Berhasil dihapus')}
OK_OBJECT = OpenApiResponse(OpenApiTypes.OBJECT)


def annotate(view, **methods):
    """Pasang extend_schema per method HTTP pada class APIView (in place)."""
    extend_schema_view(**methods)(view)


# ---------------------------------------------------------------- Digital Wardrobe

TAG_WARDROBE = ['Digital Wardrobe']
annotate(
    wardrobe.ClothingItemListAPIView,
    get=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_list', summary='Daftar pakaian di lemari',
                      responses={200: ClothingItemSerializer(many=True), **AUTH}),
    post=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_create', summary='Tambah pakaian (multipart)',
                       request={'multipart/form-data': ClothingItemSerializer},
                       responses={201: ClothingItemSerializer, **errors(400), **AUTH}),
)
annotate(
    wardrobe.ClothingItemDetailAPIView,
    get=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_retrieve', summary='Detail pakaian',
                      responses={200: ClothingItemSerializer, **errors(404), **AUTH}),
    put=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_update', summary='Ubah pakaian',
                      request={'multipart/form-data': ClothingItemSerializer},
                      responses={200: ClothingItemSerializer, **errors(400, 404, 409), **AUTH}),
    patch=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_partial_update',
                        summary='Ubah sebagian pakaian', request={'multipart/form-data': ClothingItemSerializer},
                        responses={200: ClothingItemSerializer, **errors(400, 404, 409), **AUTH}),
    delete=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_items_destroy', summary='Hapus pakaian',
                         description='Diarsipkan kalau pernah dipakai (outfit/kalender/listing), '
                                     'selain itu dihapus permanen.',
                         responses={200: inline_serializer('ItemDeleted', {
                             'ok': serializers.BooleanField(),
                             'result': serializers.ChoiceField(choices=['archived', 'deleted']),
                             'message': serializers.CharField(),
                             'total_items': serializers.IntegerField(),
                         }), **errors(404, 409), **AUTH}),
)
annotate(
    wardrobe.ClothingItemBulkDeleteAPIView,
    post=extend_schema(
        tags=TAG_WARDROBE, operation_id='wardrobe_items_bulk_delete', summary='Hapus banyak pakaian (maks. 50)',
        request=inline_serializer('BulkDeleteItemsRequest', {'items': serializers.ListField(child=serializers.IntegerField())}),
        responses={200: OK_OBJECT, **errors(400), **AUTH},
    ),
)
annotate(
    wardrobe.OutfitListAPIView,
    get=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_list', summary='Daftar outfit',
                      responses={200: OutfitSerializer(many=True), **AUTH}),
    post=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_create', summary='Buat outfit (1–5 pakaian)',
                       request=OutfitSerializer, responses={201: OutfitSerializer, **errors(400), **AUTH}),
)
annotate(
    wardrobe.OutfitDetailAPIView,
    get=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_retrieve', summary='Detail outfit',
                      responses={200: OutfitSerializer, **errors(404), **AUTH}),
    put=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_update', summary='Ubah outfit',
                      request=OutfitSerializer, responses={200: OutfitSerializer, **errors(400, 404), **AUTH}),
    patch=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_partial_update',
                        summary='Ubah sebagian outfit', request=OutfitSerializer,
                        responses={200: OutfitSerializer, **errors(400, 404), **AUTH}),
    delete=extend_schema(tags=TAG_WARDROBE, operation_id='wardrobe_outfits_destroy', summary='Hapus outfit',
                         description='Jadwal mendatang di Kalender Outfit ikut dihapus; riwayat tetap ada.',
                         responses={200: inline_serializer('OutfitDeleted', {
                             'ok': serializers.BooleanField(),
                             'message': serializers.CharField(),
                             'total_outfits': serializers.IntegerField(),
                         }), **errors(404), **AUTH}),
)

# ---------------------------------------------------------------- Items for Swap

TAG_SWAP_ITEMS = ['Items for Swap']
annotate(
    listings.ListingListAPIView,
    get=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_list', summary='Listing tersedia milik pengguna lain',
                      responses={200: ItemForSwapSerializer(many=True)}),
    post=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_create', summary='Tawarkan pakaian dari lemari',
                       request=ItemForSwapSerializer,
                       responses={201: ItemForSwapSerializer, **errors(400, 409), **AUTH}),
)
annotate(
    listings.MyListingListAPIView,
    get=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_mine', summary='Item Swap Saya',
                      responses={200: ItemForSwapSerializer(many=True), **AUTH}),
)
annotate(
    listings.CandidateListAPIView,
    get=extend_schema(
        tags=TAG_SWAP_ITEMS, operation_id='listings_candidates', summary='Pakaian lemari yang bisa ditawarkan',
        responses={200: inline_serializer('SwapCandidate', {
            'id': serializers.IntegerField(), 'name': serializers.CharField(),
            'size_label': serializers.CharField(), 'label': serializers.CharField(),
            'photo_url': serializers.CharField(),
        }, many=True), **AUTH},
    ),
)
annotate(
    listings.ListingDetailAPIView,
    get=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_retrieve',
                      summary='Detail listing (+ is_owner, can_request, existing_request_id, others)',
                      responses={200: ItemForSwapSerializer, **errors(404)}),
    put=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_update', summary='Ubah lokasi/deskripsi listing',
                      request=ItemForSwapSerializer,
                      responses={200: ItemForSwapSerializer, **errors(400, 404, 409), **AUTH}),
    patch=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_partial_update', summary='Ubah sebagian listing',
                        request=ItemForSwapSerializer,
                        responses={200: ItemForSwapSerializer, **errors(400, 404, 409), **AUTH}),
    delete=extend_schema(tags=TAG_SWAP_ITEMS, operation_id='listings_destroy', summary='Kembalikan pakaian ke lemari',
                         responses={**NO_CONTENT, **errors(404, 409), **AUTH}),
)

# ---------------------------------------------------------------- Outfit Calendar

TAG_CALENDAR = ['Outfit Calendar']
annotate(
    calendar.OutfitScheduleListAPIView,
    get=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_list', summary='Jadwal outfit',
                      responses={200: OutfitScheduleSerializer(many=True), **AUTH}),
    post=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_create', summary='Jadwalkan outfit',
                       request=OutfitScheduleSerializer,
                       responses={201: OutfitScheduleSerializer, **errors(400), **AUTH}),
)
annotate(
    calendar.OutfitScheduleDetailAPIView,
    get=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_retrieve', summary='Detail jadwal',
                      responses={200: OutfitScheduleSerializer, **errors(404), **AUTH}),
    put=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_update', summary='Ubah jadwal',
                      request=OutfitScheduleSerializer,
                      responses={200: OutfitScheduleSerializer, **errors(400, 404), **AUTH}),
    patch=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_partial_update', summary='Ubah sebagian jadwal',
                        request=OutfitScheduleSerializer,
                        responses={200: OutfitScheduleSerializer, **errors(400, 404), **AUTH}),
    delete=extend_schema(tags=TAG_CALENDAR, operation_id='schedules_destroy', summary='Hapus jadwal',
                         responses={**NO_CONTENT, **errors(404), **AUTH}),
)

# ---------------------------------------------------------------- Swap Requests

TAG_REQUESTS = ['Swap Requests']
annotate(
    swaps.SwapRequestListAPIView,
    get=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_list', summary='Request masuk & keluar',
                      responses={200: SwapRequestSerializer(many=True), **AUTH}),
    post=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_create', summary='Ajukan swap',
                       request=SwapRequestCreateSerializer,
                       responses={201: SwapRequestSerializer, **errors(400, 409), **AUTH}),
)
annotate(
    swaps.SwapRequestDetailAPIView,
    get=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_retrieve', summary='Detail request',
                      responses={200: SwapRequestSerializer, **errors(404), **AUTH}),
    put=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_update', summary='Ubah request (pengaju)',
                      request=SwapRequestUpdateSerializer,
                      responses={200: SwapRequestSerializer, **errors(400, 404, 409), **AUTH}),
    patch=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_partial_update',
                        summary='Ubah sebagian request', request=SwapRequestUpdateSerializer,
                        responses={200: SwapRequestSerializer, **errors(400, 404, 409), **AUTH}),
    delete=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_destroy', summary='Hapus request',
                         responses={**NO_CONTENT, **errors(404, 409), **AUTH}),
)
annotate(
    swaps.SwapRequestRespondAPIView,
    post=extend_schema(
        tags=TAG_REQUESTS, operation_id='swap_requests_respond', summary='Terima / tolak request (pemilik)',
        request=inline_serializer('SwapRespondRequest', {
            'action': serializers.ChoiceField(choices=['accept', 'reject']),
        }),
        responses={200: SwapRequestSerializer, **errors(400, 404, 409), **AUTH},
    ),
)
annotate(
    swaps.SwapRequestConfirmAPIView,
    post=extend_schema(
        tags=TAG_REQUESTS, operation_id='swap_requests_confirm', summary='Konfirmasi hasil pertukaran',
        request=inline_serializer('SwapConfirmRequest', {'choice': serializers.CharField()}),
        responses={200: SwapRequestSerializer, **errors(400, 404, 409), **AUTH},
    ),
)
annotate(
    swaps.SwapRequestBulkDeleteAPIView,
    post=extend_schema(
        tags=TAG_REQUESTS, operation_id='swap_requests_bulk_delete', summary='Hapus banyak request',
        request=inline_serializer('BulkDeleteSwapRequest', {
            'swap_ids': serializers.ListField(child=serializers.IntegerField()),
        }),
        responses={200: OK_OBJECT, **errors(400), **AUTH},
    ),
)
annotate(
    swaps.SwapRequestFormContextAPIView,
    get=extend_schema(
        tags=TAG_REQUESTS, operation_id='swap_requests_form_context', summary='Data form ajukan/ubah swap',
        parameters=[
            OpenApiParameter('item', int, description='ID pakaian yang diminta (form baru)'),
            OpenApiParameter('swap', int, description='ID request yang diedit'),
        ],
        responses={200: OK_OBJECT, **errors(400, 404, 409), **AUTH},
    ),
)
annotate(
    swaps.SwapRequestItemRequestsAPIView,
    get=extend_schema(tags=TAG_REQUESTS, operation_id='swap_requests_for_item',
                      summary='Request untuk satu pakaian milikku', responses={200: OK_OBJECT, **errors(404), **AUTH}),
)

# ---------------------------------------------------------------- Jelajahi, Disukai, Onboarding

TAG_HOME = ['Jelajahi & Disukai']
PAGE = OpenApiParameter('page', int, description='Halaman (12 item per halaman)')
CATALOG_PAGE = inline_serializer('CatalogPage', {
    'count': serializers.IntegerField(), 'page': serializers.IntegerField(),
    'num_pages': serializers.IntegerField(), 'has_next': serializers.BooleanField(),
    'results': ItemForSwapSerializer(many=True),
})
extend_schema_view(get=extend_schema(
    tags=TAG_HOME, operation_id='catalog', summary='Katalog Jelajahi (filter, urutan, paginasi)',
    parameters=[
        OpenApiParameter('q', str, description='Kata kunci nama/deskripsi/pemilik'),
        OpenApiParameter('location', str, description='Kode kab/kota'),
        OpenApiParameter('category', str), OpenApiParameter('gender', str), OpenApiParameter('size', str),
        OpenApiParameter('color', str), OpenApiParameter('condition', str),
        OpenApiParameter('shoe_min', int), OpenApiParameter('shoe_max', int),
        OpenApiParameter('sort', str, enum=['rekomendasi', 'terbaru', 'terlama', 'kondisi']),
        PAGE,
    ],
    responses={200: CATALOG_PAGE},
))(home.CatalogAPIView)
extend_schema_view(get=extend_schema(
    tags=TAG_HOME, operation_id='liked_items', summary='Pakaian yang kamu sukai',
    parameters=[OpenApiParameter('q', str), PAGE], responses={200: CATALOG_PAGE, **AUTH},
))(home.LikedItemsAPIView)
annotate(
    home.LikeToggleAPIView,
    post=extend_schema(
        tags=TAG_HOME, operation_id='like_toggle', summary='Suka / batal suka listing',
        request=inline_serializer('LikeState', {
            'liked': serializers.BooleanField(required=False, help_text='Status yang diinginkan; kosong = toggle'),
        }),
        responses={200: inline_serializer('LikeToggle', {
            'liked': serializers.BooleanField(), 'like_count': serializers.IntegerField(),
        }), **errors(404), **AUTH},
    ),
)

TAG_ONBOARDING = ['Onboarding']
extend_schema_view(get=extend_schema(tags=TAG_ONBOARDING, operation_id='onboarding', summary='Data onboarding',
              responses={200: OK_OBJECT, **AUTH}))(home.OnboardingAPIView)
extend_schema_view(post=extend_schema(tags=TAG_ONBOARDING, operation_id='onboarding_profile', summary='Langkah profil (multipart)',
              request={'multipart/form-data': OpenApiTypes.OBJECT},
              responses={200: OK_OBJECT, **errors(400), **AUTH}))(home.OnboardingProfileAPIView)
extend_schema_view(post=extend_schema(tags=TAG_ONBOARDING, operation_id='onboarding_sizes', summary='Langkah ukuran',
              request=OpenApiTypes.OBJECT, responses={200: OK_OBJECT, **errors(400), **AUTH}))(home.OnboardingSizesAPIView)
extend_schema_view(post=extend_schema(tags=TAG_ONBOARDING, operation_id='onboarding_skip', summary='Lewati onboarding',
              request=None, responses={200: OK_OBJECT, **AUTH}))(home.OnboardingSkipAPIView)


# ---------------------------------------------------------------- Autentikasi & Akun
# Respons /auth/ memakai format {status, message, ...} seperti sebelumnya.

TAG_AUTH = ['Autentikasi']
CREDENTIALS = inline_serializer('Credentials', {
    'username': serializers.CharField(), 'password': serializers.CharField(),
})
annotate(auth.LoginAPIView, post=extend_schema(
    tags=TAG_AUTH, operation_id='auth_login', summary='Login, mendapat token', auth=[], request=CREDENTIALS,
    responses={200: OK_OBJECT, 401: OpenApiResponse(OpenApiTypes.OBJECT, description='Username/password salah')},
))
annotate(auth.RegisterAPIView, post=extend_schema(
    tags=TAG_AUTH, operation_id='auth_register', summary='Daftar akun baru', auth=[], request=OpenApiTypes.OBJECT,
    responses={201: OK_OBJECT, 400: OpenApiResponse(OpenApiTypes.OBJECT, description='Data tidak valid')},
))
annotate(auth.LogoutAPIView, post=extend_schema(
    tags=TAG_AUTH, operation_id='auth_logout', summary='Logout (hapus token)', request=None,
    responses={204: OpenApiResponse(description='Token dicabut'), **AUTH},
))
annotate(auth.ProfileAPIView, get=extend_schema(
    tags=TAG_AUTH, operation_id='auth_profile', summary='Profil pengguna yang login', responses={200: OK_OBJECT, **AUTH},
))

TAG_ACCOUNT = ['Akun']
annotate(
    account.EditProfileAPIView,
    get=extend_schema(tags=TAG_ACCOUNT, operation_id='account_profile_form', summary='Data form edit profil',
                      responses={200: OK_OBJECT, **AUTH}),
    post=extend_schema(tags=TAG_ACCOUNT, operation_id='account_profile_update', summary='Simpan profil (multipart)',
                       request={'multipart/form-data': OpenApiTypes.OBJECT},
                       responses={200: OK_OBJECT, **errors(400), **AUTH}),
)
annotate(account.MyListingsAPIView, get=extend_schema(
    tags=TAG_ACCOUNT, operation_id='account_my_listings', summary='Listing swap milik sendiri',
    responses={200: OK_OBJECT, **AUTH},
))
annotate(account.ChangePasswordAPIView, post=extend_schema(
    tags=TAG_ACCOUNT, operation_id='account_change_password', summary='Ganti password', request=OpenApiTypes.OBJECT,
    responses={200: OK_OBJECT, **errors(400), **AUTH},
))
annotate(account.DeleteAccountAPIView, post=extend_schema(
    tags=TAG_ACCOUNT, operation_id='account_delete', summary='Hapus akun', request=None,
    responses={200: OK_OBJECT, **errors(400), **AUTH},
))
annotate(account.PublicProfileAPIView, get=extend_schema(
    tags=TAG_ACCOUNT, operation_id='account_public_profile', summary='Profil publik pengguna', auth=[],
    responses={200: OK_OBJECT, **errors(404)},
))
