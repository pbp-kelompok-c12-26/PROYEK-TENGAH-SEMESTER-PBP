from django.urls import path

from . import api_views

app_name = 'home_api'

urlpatterns = [
    path('catalog/', api_views.CatalogAPIView.as_view(), name='catalog'),
    path('liked/', api_views.LikedItemsAPIView.as_view(), name='liked'),
    path('items-for-swap/<int:listing_id>/like/', api_views.LikeToggleAPIView.as_view(), name='like-toggle'),
    path('onboarding/', api_views.OnboardingAPIView.as_view(), name='onboarding'),
    path('onboarding/profile/', api_views.OnboardingProfileAPIView.as_view(), name='onboarding-profile'),
    path('onboarding/sizes/', api_views.OnboardingSizesAPIView.as_view(), name='onboarding-sizes'),
    path('onboarding/skip/', api_views.OnboardingSkipAPIView.as_view(), name='onboarding-skip'),
]
