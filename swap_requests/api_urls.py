from django.urls import path

from . import api_views

app_name = 'swap_requests_api'

urlpatterns = [
    path('', api_views.SwapRequestListAPIView.as_view(), name='request-list'),
    path('<int:pk>/', api_views.SwapRequestDetailAPIView.as_view(), name='request-detail'),
    path('<int:pk>/respond/', api_views.SwapRequestRespondAPIView.as_view(), name='request-respond'),
    path('<int:pk>/confirm/', api_views.SwapRequestConfirmAPIView.as_view(), name='request-confirm'),
    path('bulk-delete/', api_views.SwapRequestBulkDeleteAPIView.as_view(), name='request-bulk-delete'),
    path('form-context/', api_views.SwapRequestFormContextAPIView.as_view(), name='request-form-context'),
    path('item/<int:item_id>/', api_views.SwapRequestItemRequestsAPIView.as_view(), name='request-item-requests'),
]
