"""
Endpoint autentikasi untuk aplikasi mobile (Flutter), memakai DRF + token (Tutorial 10).

- POST /auth/login/    : username + password -> {status, message, token, username, ...}
- POST /auth/token/    : view bawaan DRF obtain_auth_token -> {token} (sama dengan tutorial)
- POST /auth/register/ : buat akun baru (JSON)
- POST /auth/logout/   : hapus token milik pemanggil -> 204 No Content
- GET  /auth/profile/  : data halaman Profil Saya

Aplikasi mengirim token di header `Authorization: Token <key>` pada setiap request.
Halaman web tetap memakai session (lihat DEFAULT_AUTHENTICATION_CLASSES di settings).

Validasi memakai form yang sama dengan halaman web (AuthenticationForm & RegisterForm),
jadi aturan nomor HP, domisili (API Wilayah), dan password tetap sama di web dan mobile.
"""
from django.contrib.auth.forms import AuthenticationForm
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .forms import RegisterForm
from .models import UserProfile
from .views import profile_stats


def _user_data(user):
    profile = UserProfile.for_user(user)
    return {
        'username': user.username,
        'display_name': profile.name,
        'onboarding_completed': profile.onboarding_completed,
    }


def _form_errors(form):
    """{field: [pesan, ...]} dan satu pesan ringkas untuk ditampilkan sebagai SnackBar."""
    errors = {field: [str(message) for message in messages] for field, messages in form.errors.items()}
    first = next((messages[0] for messages in errors.values() if messages), 'Data tidak valid.')
    return errors, first


def _failed(message, errors=None, code=status.HTTP_400_BAD_REQUEST):
    body = {'status': False, 'message': message}
    if errors is not None:
        body['errors'] = errors
    return Response(body, status=code)


class LoginAPIView(APIView):
    """Tukar username + password dengan token (dibuat sekali, dipakai ulang di login berikutnya)."""
    authentication_classes = []   # endpoint publik: tidak perlu token/session lama
    permission_classes = [AllowAny]

    def post(self, request):
        form = AuthenticationForm(request._request, data={
            'username': request.data.get('username', ''),
            'password': request.data.get('password', ''),
        })
        if not form.is_valid():
            errors, message = _form_errors(form)
            if '__all__' in errors:
                message = 'Username atau password salah.'
            return _failed(message, errors, status.HTTP_401_UNAUTHORIZED)

        user = form.get_user()
        token, _created = Token.objects.get_or_create(user=user)
        return Response({
            'status': True,
            'message': 'Login berhasil.',
            'token': token.key,
            **_user_data(user),
        })


class RegisterAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data
        if not isinstance(data, dict):
            return _failed('Format data harus JSON.')

        form = RegisterForm(data={
            'username': data.get('username', ''),
            'password1': data.get('password1', ''),
            'password2': data.get('password2', ''),
            'phone_number': data.get('phone_number', ''),
            'domicile_code': data.get('domicile_code', ''),
        })
        if not form.is_valid():
            errors, message = _form_errors(form)
            return _failed(message, errors)

        user = form.save()
        return Response({
            'status': True,
            'message': 'Akun berhasil dibuat. Silakan masuk.',
            'username': user.username,
        }, status=status.HTTP_201_CREATED)


class LogoutAPIView(APIView):
    """Cabut token yang sedang dipakai. Login berikutnya akan membuat token baru."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if isinstance(request.auth, Token):
            request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileAPIView(APIView):
    """Data halaman Profil Saya untuk mobile."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        data = UserProfile.for_user(user)
        picture = request.build_absolute_uri(data.profile_picture.url) if data.profile_picture else None
        return Response({
            'status': True,
            **_user_data(user),
            'domicile': data.domicile,
            'bio': data.bio,
            'profile_picture': picture,
            'date_joined': user.date_joined.isoformat(),
            'preferred_styles': data.style_labels,
            'preferred_clothing_sizes': list(data.preferred_clothing_sizes),
            'preferred_shoe_sizes': [str(size) for size in data.preferred_shoe_sizes],
            'stats': profile_stats(user),
        })
