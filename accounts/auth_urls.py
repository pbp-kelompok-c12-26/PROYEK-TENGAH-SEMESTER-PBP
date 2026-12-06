from django.urls import path

from . import account_api, auth_views

app_name = 'auth'

urlpatterns = [
    path('login/', auth_views.login, name='login'),
    path('register/', auth_views.register, name='register'),
    path('logout/', auth_views.logout, name='logout'),
    path('profile/', auth_views.profile, name='profile'),
    path('profile/edit/', account_api.edit_profile, name='edit_profile'),
    path('profile/listings/', account_api.my_listings, name='my_listings'),
    path('password/', account_api.change_password, name='change_password'),
    path('delete/', account_api.delete_account, name='delete_account'),
    path('u/<str:username>/', account_api.public_profile, name='public_profile'),
]
