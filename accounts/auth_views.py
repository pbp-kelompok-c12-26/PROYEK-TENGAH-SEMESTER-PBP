"""
Endpoint autentikasi JSON untuk aplikasi mobile (Flutter + pbp_django_auth).

Mengikuti pola Tutorial 8 PBP:
- login    : POST form-urlencoded (CookieRequest.login)  -> /auth/login/
- register : POST JSON (CookieRequest.postJson)          -> /auth/register/
- logout   : GET/POST (CookieRequest.logout)              -> /auth/logout/
- profile  : GET (CookieRequest.get)                      -> /auth/profile/

Validasi memakai form yang sama dengan halaman web (AuthenticationForm & RegisterForm),
jadi aturan nomor HP, domisili (API Wilayah), dan password tetap sama di web dan mobile.

View ini memakai @csrf_exempt seperti tutorial karena pbp_django_auth tidak mengirim
token CSRF. Hanya login/register/logout yang dikecualikan; endpoint lain tetap dicek CSRF.
"""
import json

from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.forms import AuthenticationForm
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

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


@csrf_exempt
def login(request):
    if request.method != 'POST':
        return JsonResponse({'status': False, 'message': 'Gunakan method POST.'}, status=405)

    form = AuthenticationForm(request, data=request.POST)
    if not form.is_valid():
        errors, message = _form_errors(form)
        return JsonResponse({
            'status': False,
            'message': 'Username atau password salah.' if '__all__' in errors else message,
            'errors': errors,
        }, status=401)

    user = form.get_user()
    auth_login(request, user)
    return JsonResponse({
        'status': True,
        'message': 'Login berhasil.',
        **_user_data(user),
    }, status=200)


@csrf_exempt
def register(request):
    if request.method != 'POST':
        return JsonResponse({'status': False, 'message': 'Gunakan method POST.'}, status=405)

    try:
        data = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'status': False, 'message': 'Format data harus JSON.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'status': False, 'message': 'Format data harus JSON.'}, status=400)

    form = RegisterForm(data={
        'username': data.get('username', ''),
        'password1': data.get('password1', ''),
        'password2': data.get('password2', ''),
        'phone_number': data.get('phone_number', ''),
        'domicile_code': data.get('domicile_code', ''),
    })
    if not form.is_valid():
        errors, message = _form_errors(form)
        return JsonResponse({'status': False, 'message': message, 'errors': errors}, status=400)

    user = form.save()
    return JsonResponse({
        'status': True,
        'message': 'Akun berhasil dibuat. Silakan masuk.',
        'username': user.username,
    }, status=201)


@csrf_exempt
def logout(request):
    if not request.user.is_authenticated:
        return JsonResponse({'status': False, 'message': 'Kamu belum login.'}, status=401)

    username = request.user.username
    auth_logout(request)
    return JsonResponse({
        'status': True,
        'message': 'Logout berhasil.',
        'username': username,
    }, status=200)


def profile(request):
    """Data halaman Profil Saya untuk mobile (hanya baca, jadi tidak perlu csrf_exempt)."""
    if not request.user.is_authenticated:
        return JsonResponse({'status': False, 'message': 'Kamu belum login.'}, status=401)

    user = request.user
    data = UserProfile.for_user(user)
    picture = request.build_absolute_uri(data.profile_picture.url) if data.profile_picture else None
    return JsonResponse({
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
    }, status=200)
