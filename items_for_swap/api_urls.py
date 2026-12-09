from django.urls import path

from . import api_views

app_name = 'items_for_swap_api'

urlpatterns = [
    path('', api_views.ListingListAPIView.as_view(), name='listing-list'),
    path('candidates/', api_views.CandidateListAPIView.as_view(), name='candidates'),
    path('mine/', api_views.MyListingListAPIView.as_view(), name='my-listings'),
    path('<int:pk>/', api_views.ListingDetailAPIView.as_view(), name='listing-detail'),
]
