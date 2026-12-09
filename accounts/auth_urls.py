from django.urls import path
from rest_framework.authtoken import views as authtoken_views

from . import account_api, auth_views

app_name = 'auth'

urlpatterns = [
    # Autentikasi token (Tutorial 10)
    path('login/', auth_views.LoginAPIView.as_view(), name='login'),
    path('token/', authtoken_views.obtain_auth_token, name='token'),
    path('register/', auth_views.RegisterAPIView.as_view(), name='register'),
    path('logout/', auth_views.LogoutAPIView.as_view(), name='logout'),
    # Akun
    path('profile/', auth_views.ProfileAPIView.as_view(), name='profile'),
    path('profile/edit/', account_api.EditProfileAPIView.as_view(), name='edit_profile'),
    path('profile/listings/', account_api.MyListingsAPIView.as_view(), name='my_listings'),
    path('password/', account_api.ChangePasswordAPIView.as_view(), name='change_password'),
    path('delete/', account_api.DeleteAccountAPIView.as_view(), name='delete_account'),
    path('u/<str:username>/', account_api.PublicProfileAPIView.as_view(), name='public_profile'),
]
