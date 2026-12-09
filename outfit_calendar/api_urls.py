from django.urls import path

from . import api_views

app_name = 'outfit_calendar_api'

urlpatterns = [
    path('schedules/', api_views.OutfitScheduleListAPIView.as_view(), name='schedule-list'),
    path('schedules/<int:pk>/', api_views.OutfitScheduleDetailAPIView.as_view(), name='schedule-detail'),
]
