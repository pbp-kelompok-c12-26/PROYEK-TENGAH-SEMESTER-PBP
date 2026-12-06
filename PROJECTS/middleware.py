"""
Middleware khusus aplikasi Flutter Web (flutter run -d chrome) di laptop.

Masalah: Flutter Web berjalan di http://localhost:<port acak>, sedangkan servernya
di alamat lain (PWS / localhost:8000). Untuk setiap POST/PUT/DELETE:
1. Browser mengirim header `Origin: http://localhost:<port>`, dan Django menolaknya
   karena origin itu tidak ada di CSRF_TRUSTED_ORIGINS
   ("CSRF Failed: Origin checking failed").
2. Browser juga tidak mengizinkan Flutter membaca cookie `csrftoken` milik server,
   jadi token CSRF memang tidak bisa dikirim.

Solusi: request dari origin yang sudah dipercaya CORS (CORS_ALLOWED_ORIGIN_REGEXES,
yaitu localhost/127.0.0.1 saja) tidak dicek CSRF. Origin situs lain tetap dicek
seperti biasa, dan header Origin tidak bisa dipalsukan oleh halaman web.
APK Android tidak terpengaruh: aplikasi Android tidak mengirim header Origin.
"""
import re

from django.conf import settings


class FlutterWebCsrfMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.META.get('HTTP_ORIGIN', '')
        if any(re.match(pattern, origin) for pattern in settings.CORS_ALLOWED_ORIGIN_REGEXES):
            # Penanda bawaan Django (juga dipakai DRF) untuk melewati cek CSRF.
            request._dont_enforce_csrf_checks = True
        return self.get_response(request)
