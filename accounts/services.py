"""Hapus akun (dipakai halaman web dan API mobile)."""
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from rest_framework.authtoken.models import Token

from digital_wardrobe.models import ClothingItem, Outfit
from home.models import LikedSwapItem
from items_for_swap.models import ItemForSwap
from outfit_calendar.models import OutfitSchedule
from swap_requests.models import SwapRequest, SwapRequestNotification

from .models import UserProfile

DELETED_DISPLAY_NAME = 'Akun dihapus'


def delete_user_account(user):
    """Hapus akun beserta datanya.

    Request Pending/Awaiting selalu ditolak dulu agar pakaian pihak lain tidak
    terkunci. Kalau akun punya riwayat swap, baris akunnya dianonimkan (bukan
    dihapus) supaya riwayat swap pihak lain tetap utuh; semua data pribadi dan
    isi akunnya tetap dihapus, dan akun tidak bisa dipakai login lagi.
    """
    with transaction.atomic():
        active_requests = SwapRequest.objects.filter(
            Q(requester=user) | Q(owner=user),
            status__in=(SwapRequest.PENDING, SwapRequest.AWAITING),
        )
        for swap in active_requests:
            swap.reject(actor=user)

        has_swap_history = SwapRequest.objects.filter(Q(requester=user) | Q(owner=user)).exists()
        if not has_swap_history:
            user.delete()
            return
        _anonymize(user)


def _anonymize(user):
    """Hapus isi akun seperti user.delete(), tetapi simpan baris User untuk riwayat swap."""
    # Data yang ikut terhapus saat user.delete() (relasi CASCADE), kecuali SwapRequest.
    Token.objects.filter(user=user).delete()
    LikedSwapItem.objects.filter(user=user).delete()
    OutfitSchedule.objects.filter(user=user).delete()
    Outfit.objects.filter(user=user).delete()
    ItemForSwap.objects.filter(user=user).delete()
    ClothingItem.objects.filter(user=user).delete()
    SwapRequestNotification.objects.filter(recipient=user).delete()

    # Profil dikosongkan; nama "Akun dihapus" yang tampil di riwayat swap pihak lain.
    UserProfile.objects.filter(user=user).update(
        display_name=DELETED_DISPLAY_NAME, phone_number=None, domicile='',
        domicile_code='', domicile_city='', domicile_province='',
        profile_picture=None, bio='', preferred_styles=[],
        preferred_clothing_sizes=[], preferred_shoe_sizes=[],
    )
    UserProfile.objects.get_or_create(user=user, defaults={'display_name': DELETED_DISPLAY_NAME})

    # Username dibebaskan agar bisa dipakai pendaftar baru; akun tidak bisa login lagi.
    # Password diganti juga mengakhiri sesi login akun ini di perangkat lain.
    user.username = _free_username(user)
    user.first_name = user.last_name = user.email = ''
    user.is_active = False
    user.is_staff = user.is_superuser = False
    user.set_unusable_password()
    user.save()


def _free_username(user):
    base = f'akun-dihapus-{user.pk}'
    username, suffix = base, 1
    while User.objects.filter(username=username).exclude(pk=user.pk).exists():
        suffix += 1
        username = f'{base}-{suffix}'
    return username
