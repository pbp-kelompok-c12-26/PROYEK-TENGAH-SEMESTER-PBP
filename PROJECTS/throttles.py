"""
Rate limit API (DRF throttling). Angka batas ada di REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']
dan bisa diubah lewat env API_RATE_ANON / API_RATE_USER / API_RATE_USER_WRITE.
"""
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


class BurstAnonThrottle(AnonRateThrottle):
    """Tamu (belum login): dibatasi per IP."""
    scope = 'anon'


class BurstUserThrottle(UserRateThrottle):
    """Semua request user yang login."""
    scope = 'user'


class WriteUserThrottle(UserRateThrottle):
    """Request yang mengubah data (POST/PUT/PATCH/DELETE) dibatasi lebih ketat,
    sama seperti @rate_limit('wardrobe-write') di halaman web (30/menit)."""
    scope = 'user_write'

    def allow_request(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return super().allow_request(request, view)
