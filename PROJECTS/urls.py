from django.contrib import admin
from django.conf import settings
from django.urls import path, include, re_path
from django.views.static import serve
from PROJECTS import api_schema  # noqa: F401  (anotasi OpenAPI untuk /api/)
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('home.urls')),
    path('accounts/', include('accounts.urls')),
    # Autentikasi JSON untuk aplikasi mobile Flutter (pbp_django_auth)
    path('auth/', include('accounts.auth_urls')),
    path('digital-wardrobe/', include('digital_wardrobe.urls')),
    path('items-for-swap/', include('items_for_swap.urls')),
    path('swap-requests/', include('swap_requests.urls')),
    path('outfit-calendar/', include('outfit_calendar.urls')),
    path('api/digital-wardrobe/', include('digital_wardrobe.api_urls')),
    path('api/items-for-swap/', include('items_for_swap.api_urls')),
    path('api/swap-requests/', include('swap_requests.api_urls')),
    path('api/outfit-calendar/', include('outfit_calendar.api_urls')),
    path('api/home/', include('home.api_urls')),

    # Dokumentasi API otomatis (OpenAPI 3)
    path('api/schema/', SpectacularAPIView.as_view(), name='api-schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='api-schema'), name='api-docs'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='api-schema'), name='api-redoc'),

    # Menyajikan foto upload (media); dipakai juga saat DEBUG = False
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
