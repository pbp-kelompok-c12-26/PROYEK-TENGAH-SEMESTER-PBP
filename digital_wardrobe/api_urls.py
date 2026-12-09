from django.urls import path

from . import api_views

app_name = 'digital_wardrobe_api'

urlpatterns = [
    path('items/', api_views.ClothingItemListAPIView.as_view(), name='item-list'),
    path('items/bulk-delete/', api_views.ClothingItemBulkDeleteAPIView.as_view(), name='item-bulk-delete'),
    path('items/<int:pk>/', api_views.ClothingItemDetailAPIView.as_view(), name='item-detail'),
    path('outfits/', api_views.OutfitListAPIView.as_view(), name='outfit-list'),
    path('outfits/<int:pk>/', api_views.OutfitDetailAPIView.as_view(), name='outfit-detail'),
]
