from django.urls import path

from . import auth_views

app_name = 'auth'

urlpatterns = [
    path('login/', auth_views.login, name='login'),
    path('register/', auth_views.register, name='register'),
    path('logout/', auth_views.logout, name='logout'),
    path('profile/', auth_views.profile, name='profile'),
]
