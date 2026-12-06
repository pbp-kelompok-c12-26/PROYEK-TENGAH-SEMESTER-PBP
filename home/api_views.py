from django.http import QueryDict
from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.forms import ProfileSetupForm, SizePreferenceForm
from accounts.models import UserProfile
from items_for_swap.models import ItemForSwap

from .models import LikedSwapItem


class LikeToggleAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, listing_id):
        listing = get_object_or_404(ItemForSwap.objects.select_related('clothing_item'), pk=listing_id)
        liked = LikedSwapItem.objects.filter(user=request.user, listing=listing).first()
        if liked:
            liked.delete()
            is_liked = False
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


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def like_toggle(request, listing_id):
    return LikeToggleAPIView.as_view()(request._request, listing_id=listing_id)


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
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = UserProfile.for_user(request.user)
        if not profile.onboarding_completed:
            profile.onboarding_completed = True
            profile.save(update_fields=['onboarding_completed'])
        return Response(_onboarding_data(request, profile))


class OnboardingProfileAPIView(APIView):
    """POST langkah Set Up Profil (multipart: display_name, bio, preferred_styles, profile_picture)."""
    authentication_classes = [SessionAuthentication]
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
    authentication_classes = [SessionAuthentication]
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
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile = UserProfile.for_user(request.user)
        profile.onboarding_completed = True
        profile.save(update_fields=['onboarding_completed'])
        return Response({'ok': True})
