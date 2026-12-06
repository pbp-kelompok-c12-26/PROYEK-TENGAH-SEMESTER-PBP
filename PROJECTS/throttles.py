"""
Rate limit API (DRF throttling). Angka batas ada di REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']
dan bisa diubah lewat env API_RATE_ANON / API_RATE_USER / API_RATE_USER_WRITE.

View API modul memakai function wrapper @api_view yang memanggil class APIView
lagi (pola Tutorial 07), jadi satu request melewati throttle dua kali. Setiap
throttle menandai HttpRequest yang sudah dihitung supaya kuota tidak terpotong ganda.
"""
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


class _CountOnce:
    def allow_request(self, request, view):
        raw = getattr(request, '_request', request)
        marker = f'_swapdrobe_throttled_{self.scope}'
        if getattr(raw, marker, False):
            return True
        setattr(raw, marker, True)
        return super().allow_request(request, view)


class BurstAnonThrottle(_CountOnce, AnonRateThrottle):
    """Tamu (belum login): dibatasi per IP."""
    scope = 'anon'


class BurstUserThrottle(_CountOnce, UserRateThrottle):
    """Semua request user yang login."""
    scope = 'user'


class WriteUserThrottle(_CountOnce, UserRateThrottle):
    """Request yang mengubah data (POST/PUT/PATCH/DELETE) dibatasi lebih ketat,
    sama seperti @rate_limit('wardrobe-write') di halaman web (30/menit)."""
    scope = 'user_write'

    def allow_request(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return super().allow_request(request, view)
