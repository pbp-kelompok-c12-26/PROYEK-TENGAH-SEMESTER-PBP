from django.core.paginator import Paginator
from django.db.models import BooleanField, Count, Exists, OuterRef, Q, Value
from django.http import QueryDict
from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.forms import ProfileSetupForm, SizePreferenceForm
from accounts.models import UserProfile
from items_for_swap.models import ItemForSwap

from .models import LikedSwapItem


# ---------- Jelajahi & Pakaian Disukai untuk aplikasi mobile ----------
# Memakai fungsi yang sama dengan views.index / views.liked_items di website,
# jadi filter, urutan, dan isi halamannya sama persis.

def _page_payload(request, page, results):
    return {
        'count': page.paginator.count,
        'page': page.number,
        'num_pages': page.paginator.num_pages,
        'has_next': page.has_next(),
        'results': results,
    }


class CatalogAPIView(APIView):
    """GET katalog Jelajahi: ?q, location, category, gender, size, color, condition,
    shoe_min, shoe_max, sort, page (sama dengan home:index)."""
    permission_classes = [AllowAny]

    def get(self, request):
        from items_for_swap.serializers import ItemForSwapSerializer
        from .views import PAGE_SIZE, apply_filters, get_catalog_queryset, read_filters

        filters = read_filters(request)
        catalog = get_catalog_queryset(request).annotate(like_count=Count('likes', distinct=True))
        if request.user.is_authenticated:
            catalog = catalog.annotate(is_liked=Exists(
                LikedSwapItem.objects.filter(user=request.user, listing_id=OuterRef('pk'))
            ))
        else:
            catalog = catalog.annotate(is_liked=Value(False, output_field=BooleanField()))
        catalog = apply_filters(catalog, filters, prefix='clothing_item__')
        page = Paginator(catalog, PAGE_SIZE).get_page(request.GET.get('page'))
        data = _page_payload(
            request, page,
            ItemForSwapSerializer(page.object_list, many=True, context={'request': request}).data,
        )
        data.update({
            # Sapaan "Hai, {nama}!" (user.profile.name|default:user.username)
            'user_name': UserProfile.for_user(request.user).name if request.user.is_authenticated else '',
            'shoe_error': filters['shoe_error'],
            'location_display': filters['location_display'],
        })
        return Response(data)


class LikedItemsAPIView(APIView):
    """GET Pakaian Disukai: ?q, page (sama dengan home:liked_items)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from items_for_swap.serializers import ItemForSwapSerializer
        from .views import PAGE_SIZE

        query = request.GET.get('q', '').strip()
        likes = (LikedSwapItem.objects.filter(
            user=request.user,
            listing__status__in=(ItemForSwap.AVAILABLE, ItemForSwap.SWAPPED),
            listing__clothing_item__deleted_at__isnull=True,
        ).select_related('listing__clothing_item', 'listing__user'))
        if query:
            likes = likes.filter(
                Q(listing__clothing_item__name__icontains=query)
                | Q(listing__clothing_item__description__icontains=query)
                | Q(listing__user__username__icontains=query)
                | Q(listing__meeting_location__icontains=query)
            )
        page = Paginator(likes, PAGE_SIZE).get_page(request.GET.get('page'))
        listings = []
        for liked in page.object_list:
            liked.listing.is_liked = True
            listings.append(liked.listing)
        return Response(_page_payload(
            request, page,
            ItemForSwapSerializer(listings, many=True, context={'request': request}).data,
        ))


def _wanted_like(value):
    """Baca field opsional `liked` (true/false). None = tidak dikirim (toggle)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ('true', 'false'):
        return value.lower() == 'true'
    return None


class LikeToggleAPIView(APIView):
    """Suka / batal suka listing.

    Klien sebaiknya mengirim `{"liked": true|false}` (status yang diinginkan), supaya
    tampilan yang belum diperbarui (mis. sudah disukai dari perangkat lain) atau klik
    ganda tidak membalik status. Tanpa field itu, status dibalik (toggle) seperti dulu.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, listing_id):
        listing = get_object_or_404(ItemForSwap.objects.select_related('clothing_item'), pk=listing_id)
        liked = LikedSwapItem.objects.filter(user=request.user, listing=listing).first()
        wanted = _wanted_like(request.data.get('liked'))
        if wanted is None:
            wanted = liked is None
        if not wanted:
            if liked:
                liked.delete()
            is_liked = False
        elif liked:
            is_liked = True
        elif (listing.user_id != request.user.pk and listing.is_available
              and listing.clothing_item.deleted_at is None
              and listing.clothing_item.is_listed_for_swap):
            LikedSwapItem.objects.get_or_create(user=request.user, listing=listing)
            is_liked = True
        else:
            is_liked = False
        return Response({
            'liked': is_liked,
            'like_count': LikedSwapItem.objects.filter(listing=listing).count(),
        })


# ---------- Onboarding untuk aplikasi mobile ----------
# Sama dengan views.onboarding di website: memakai ProfileSetupForm (langkah "Set Up Profil")
# dan SizePreferenceForm (langkah "Preferensi Ukuran"), jadi validasi & pesan error-nya sama.

def _onboarding_data(request, profile):
    picture = profile.profile_picture
    return {
        'username': profile.user.username,
        'display_name': profile.display_name,
        'bio': profile.bio,
        'profile_picture': request.build_absolute_uri(picture.url) if picture else None,
        'preferred_styles': profile.preferred_styles,
        'preferred_clothing_sizes': profile.preferred_clothing_sizes,
        'preferred_shoe_sizes': profile.preferred_shoe_sizes,
    }


def _form_errors(form):
    return {field: [str(message) for message in messages] for field, messages in form.errors.items()}


def _choice_list(value):
    """Pilihan chip dikirim sebagai list (JSON) atau teks dipisah koma (multipart)."""
    if isinstance(value, list):
        return [str(item) for item in value]
    return [item for item in str(value or '').split(',') if item]


class OnboardingAPIView(APIView):
    """GET data profil untuk mengisi onboarding.

    Di website, login pertama langsung menandai onboarding sudah ditampilkan
    (accounts.views.login_user), supaya tidak muncul lagi walau ditutup di tengah jalan.
    Aplikasi mobile membuka endpoint ini tepat setelah login pertama, jadi ditandai di sini.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = UserProfile.for_user(request.user)
        if not profile.onboarding_completed:
            profile.onboarding_completed = True
            profile.save(update_fields=['onboarding_completed'])
        return Response(_onboarding_data(request, profile))


class OnboardingProfileAPIView(APIView):
    """POST langkah Set Up Profil (multipart: display_name, bio, preferred_styles, profile_picture)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile = UserProfile.for_user(request.user)
        data = QueryDict(mutable=True)
        data['display_name'] = request.data.get('display_name', '')
        data['bio'] = request.data.get('bio', '')
        data.setlist('preferred_styles', _choice_list(request.data.get('preferred_styles')))
        form = ProfileSetupForm(data, request.FILES, instance=profile)
        if not form.is_valid():
            return Response(_form_errors(form), status=400)
        profile = form.save()
        return Response(_onboarding_data(request, profile))


class OnboardingSizesAPIView(APIView):
    """POST langkah Preferensi Ukuran (JSON). Setelah ini onboarding selesai."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile = UserProfile.for_user(request.user)
        data = QueryDict(mutable=True)
        data.setlist('preferred_clothing_sizes', _choice_list(request.data.get('preferred_clothing_sizes')))
        data.setlist('preferred_shoe_sizes', _choice_list(request.data.get('preferred_shoe_sizes')))
        form = SizePreferenceForm(data, instance=profile)
        if not form.is_valid():
            return Response(_form_errors(form), status=400)
        profile = form.save(commit=False)
        profile.onboarding_completed = True
        profile.save()
        return Response({
            **_onboarding_data(request, profile),
            'message': f'Profilmu sudah siap, {profile.name}! Selamat menjelajah.',
        })


class OnboardingSkipAPIView(APIView):
    """POST tombol "Lewati". Tetap dianggap selesai supaya tidak muncul lagi."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile = UserProfile.for_user(request.user)
        profile.onboarding_completed = True
        profile.save(update_fields=['onboarding_completed'])
        return Response({'ok': True})
