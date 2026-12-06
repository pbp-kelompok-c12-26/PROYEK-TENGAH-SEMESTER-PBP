"""
Endpoint JSON halaman akun untuk aplikasi mobile (selain login/register/logout).

Logika & validasi sama persis dengan halaman web di accounts/views.py:
- GET  /auth/profile/edit/       : data form Edit Profil + pilihan chip
- POST /auth/profile/edit/       : simpan (multipart, UserProfileForm)
- POST /auth/password/           : ganti password (StyledPasswordChangeForm)
- POST /auth/delete/             : hapus akun (request aktif ditolak dulu)
- GET  /auth/u/<username>/       : profil publik + pakaian yang ditawarkan

Endpoint tulis tetap dicek CSRF (WardrobeApi mengirim X-CSRFToken).
"""
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import BooleanField, Count, Exists, OuterRef, Q, Value
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from home.models import LikedSwapItem
from items_for_swap.models import ItemForSwap
from PROJECTS.api_errors import error_payload
from items_for_swap.serializers import ItemForSwapSerializer
from swap_requests.models import SwapRequest

from .forms import StyledPasswordChangeForm, UserProfileForm
from .models import CLOTHING_SIZE_CHOICES, SHOE_SIZE_CHOICES, STYLE_CHOICES, UserProfile


def _login_required(request):
    if request.user.is_authenticated:
        return None
    return JsonResponse(error_payload(401, {'detail': 'Kamu belum login.'}), status=401)


def _invalid(form):
    """400 dengan format error standar API (PROJECTS/api_errors.py)."""
    errors = {field: [str(message) for message in messages] for field, messages in form.errors.items()}
    return JsonResponse(error_payload(400, errors), status=400)


def _picture_url(request, profile):
    return request.build_absolute_uri(profile.profile_picture.url) if profile.profile_picture else None


def _public_data(request, user, profile):
    return {
        'username': user.username,
        'display_name': profile.name,
        'domicile': profile.domicile,
        'domicile_city': profile.domicile_city,
        'bio': profile.bio,
        'profile_picture': _picture_url(request, profile),
        'date_joined': user.date_joined.isoformat(),
        'preferred_styles': profile.style_labels,
        'preferred_clothing_sizes': list(profile.preferred_clothing_sizes),
        'preferred_shoe_sizes': [str(size) for size in profile.preferred_shoe_sizes],
    }


def _available_listings(request, user):
    """Pakaian yang sedang ditawarkan (sama dengan views.profile / public_profile)."""
    listings = (
        ItemForSwap.objects.available()
        .filter(
            user=user,
            clothing_item__deleted_at__isnull=True,
            clothing_item__is_listed_for_swap=True,
        )
        .select_related('clothing_item', 'user')
        .annotate(like_count=Count('likes', distinct=True))
    )
    if request.user.is_authenticated:
        listings = listings.annotate(is_liked=Exists(
            LikedSwapItem.objects.filter(user=request.user, listing_id=OuterRef('pk'))
        ))
    else:
        listings = listings.annotate(is_liked=Value(False, output_field=BooleanField()))
    return list(listings)


def _choices(choices):
    return [{'value': str(value), 'label': str(label)} for value, label in choices]


def _edit_payload(request, profile):
    return {
        'username': request.user.username,
        'display_name': profile.display_name,
        'name': profile.name,
        'phone_number': profile.phone_number,
        'domicile': profile.domicile,
        'domicile_code': profile.domicile_code,
        'bio': profile.bio,
        'profile_picture': _picture_url(request, profile),
        'preferred_styles': list(profile.preferred_styles),
        'preferred_clothing_sizes': list(profile.preferred_clothing_sizes),
        'preferred_shoe_sizes': [str(size) for size in profile.preferred_shoe_sizes],
        'choices': {
            'styles': _choices(STYLE_CHOICES),
            'clothing_sizes': _choices(CLOTHING_SIZE_CHOICES),
            'shoe_sizes': _choices(SHOE_SIZE_CHOICES),
        },
        'bio_max': UserProfileForm.BIO_MAX,
    }


@require_http_methods(['GET', 'POST'])
def edit_profile(request):
    denied = _login_required(request)
    if denied:
        return denied
    profile = UserProfile.for_user(request.user)
    if request.method == 'GET':
        return JsonResponse(_edit_payload(request, profile))

    data = request.POST.copy()
    # Mobile mengirim pilihan chip sebagai "casual,korean" (multipart Flutter
    # tidak bisa mengulang key yang sama); web tetap memakai key berulang.
    for field in ('preferred_styles', 'preferred_clothing_sizes', 'preferred_shoe_sizes'):
        data.setlist(field, [
            value.strip() for raw in data.getlist(field) for value in raw.split(',') if value.strip()
        ])
    form = UserProfileForm(data, request.FILES or None, instance=profile)
    if not form.is_valid():
        return _invalid(form)
    form.save()
    return JsonResponse({
        'message': 'Profil berhasil diperbarui.',
        **_edit_payload(request, profile),
    })


@require_POST
def change_password(request):
    denied = _login_required(request)
    if denied:
        return denied
    form = StyledPasswordChangeForm(request.user, request.POST)
    if not form.is_valid():
        return _invalid(form)
    user = form.save()
    update_session_auth_hash(request, user)
    return JsonResponse({'message': 'Password berhasil diganti.'})


@require_POST
def delete_account(request):
    denied = _login_required(request)
    if denied:
        return denied
    user = request.user
    with transaction.atomic():
        active_requests = SwapRequest.objects.filter(
            Q(requester=user) | Q(owner=user),
            status__in=(SwapRequest.PENDING, SwapRequest.AWAITING),
        )
        for swap in active_requests:
            swap.reject(actor=user)
        logout(request)
        user.delete()
    return JsonResponse({'message': 'Akunmu telah berhasil dihapus.'})


@require_GET
def public_profile(request, username):
    target_user = User.objects.filter(username=username, is_active=True).first()
    if target_user is None:
        return JsonResponse(error_payload(404, {'detail': 'Pengguna tidak ditemukan.'}), status=404)
    target_profile = UserProfile.for_user(target_user)
    listings = _available_listings(request, target_user)
    # Catatan privasi: phone_number tidak pernah dikirim di profil publik.
    return JsonResponse({
        **_public_data(request, target_user, target_profile),
        'is_own_profile': request.user.is_authenticated and request.user.pk == target_user.pk,
        'stats': {
            'swap_count': len(listings),
            'completed_swap_count': SwapRequest.objects.filter(
                Q(requester=target_user) | Q(owner=target_user),
                status=SwapRequest.COMPLETED,
            ).count(),
            'likes_received_count': LikedSwapItem.objects.filter(listing__user=target_user).count(),
        },
        'swap_listings': ItemForSwapSerializer(
            listings, many=True, context={'request': request},
        ).data,
    })


@require_GET
def my_listings(request):
    """Kartu "pakaian yang kamu tawarkan" di Profil Saya."""
    denied = _login_required(request)
    if denied:
        return denied
    listings = _available_listings(request, request.user)
    return JsonResponse({
        'swap_listings': ItemForSwapSerializer(
            listings, many=True, context={'request': request},
        ).data,
    })
