"""
Penanganan error global untuk API JSON SwapDrobe.

Semua respons error API memakai satu format yang sama:

    {
        "ok": false,
        "code": 400,                     # status HTTP
        "error": "validation_error",     # jenis error (stabil, untuk logika klien)
        "detail": "Periksa kembali isian yang ditandai.",  # pesan untuk pengguna
        "errors": {"shoe_size": ["Wajib diisi untuk sepatu."]}  # hanya error per field
    }

Dipasang di dua tempat:
- ``exception_handler``  : EXCEPTION_HANDLER DRF. Menangani exception DRF
  (validasi, 401/403/404, throttle) dan exception tak terduga (jadi 500 JSON,
  bukan halaman HTML).
- ``ApiErrorMiddleware`` : menyeragamkan respons error yang dikembalikan
  langsung oleh view (mis. ``Response({...}, status=409)``) di bawah /api/.
"""
import json
import logging

from django.http import JsonResponse
from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)

VALIDATION_MESSAGE = 'Periksa kembali isian yang ditandai.'

ERROR_TYPES = {
    400: 'validation_error',
    401: 'not_authenticated',
    403: 'permission_denied',
    404: 'not_found',
    405: 'method_not_allowed',
    409: 'conflict',
    413: 'payload_too_large',
    415: 'unsupported_media_type',
    429: 'throttled',
    503: 'service_unavailable',
}

DEFAULT_MESSAGES = {
    400: 'Permintaan tidak valid.',
    401: 'Kamu belum login.',
    403: 'Kamu tidak memiliki akses untuk aksi ini.',
    404: 'Data tidak ditemukan.',
    405: 'Metode request tidak didukung.',
    409: 'Data sedang dipakai di modul lain.',
    429: 'Terlalu banyak permintaan. Coba lagi sebentar lagi.',
    500: 'Server sedang bermasalah. Coba lagi nanti.',
}

# Kunci format lama yang bukan error per field.
_META_KEYS = {'ok', 'code', 'error', 'detail', 'message', 'status', 'errors'}


def _as_list(value):
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    if isinstance(value, dict):
        return [json.dumps(value, ensure_ascii=False)]
    return [str(value)]


def error_payload(status_code, data=None):
    """Ubah isi error apa pun (dict/list/str) menjadi format standar."""
    detail = None
    errors = {}

    if isinstance(data, dict):
        if data.get('ok') is False and isinstance(data.get('errors'), dict) and 'code' in data:
            return data  # sudah berformat standar
        # "detail"/"message" berupa teks = pesan umum. Kalau berupa list, itu error
        # field bernama sama (mis. field "message" pada Swap Request).
        for key in ('detail', 'message'):
            value = data.get(key)
            if isinstance(value, str) and detail is None:
                detail = value
        nested = data.get('errors')
        if isinstance(nested, dict):
            errors.update({str(k): _as_list(v) for k, v in nested.items()})
        for key, value in data.items():
            if key in ('detail', 'message') and isinstance(value, str):
                continue
            if key not in _META_KEYS or key in ('detail', 'message'):
                errors[str(key)] = _as_list(value)
    elif isinstance(data, (list, tuple)):
        if data:
            errors['non_field_errors'] = _as_list(data)
    elif data:
        detail = str(data)

    if detail is None:
        non_field = errors.get('non_field_errors')
        if non_field:
            detail = non_field[0]
        elif errors:
            detail = VALIDATION_MESSAGE
        else:
            detail = DEFAULT_MESSAGES.get(status_code, DEFAULT_MESSAGES[500] if status_code >= 500 else 'Gagal memproses permintaan.')

    return {
        'ok': False,
        'code': status_code,
        'error': ERROR_TYPES.get(status_code, 'server_error' if status_code >= 500 else 'error'),
        'detail': detail,
        'errors': errors,
    }


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        # Exception tak terduga: catat, lalu balas JSON 500 (bukan halaman HTML).
        view = context.get('view')
        logger.exception('Unhandled API error in %s', type(view).__name__ if view else 'unknown view')
        return JsonResponse(error_payload(500), status=500)

    if isinstance(exc, exceptions.Throttled) and exc.wait is not None:
        wait = int(exc.wait) + 1
        response.data = {'detail': f'Terlalu banyak permintaan. Coba lagi dalam {wait} detik.'}
    response.data = error_payload(response.status_code, response.data)
    return response


class ApiErrorMiddleware:
    """Seragamkan respons error JSON di bawah /api/ (termasuk yang dikembalikan langsung oleh view)."""

    prefixes = ('/api/',)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code < 400 or not request.path.startswith(self.prefixes):
            return response
        if 'application/json' not in response.get('Content-Type', '') or getattr(response, 'streaming', False):
            return response
        try:
            data = json.loads(response.content or b'null')
        except ValueError:
            return response
        payload = error_payload(response.status_code, data)
        if payload is data:
            return response
        response.content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        if response.has_header('Content-Length'):
            response['Content-Length'] = str(len(response.content))
        return response
