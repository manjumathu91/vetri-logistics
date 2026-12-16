from django.urls import path

from .views import (
    AllTripUpdatesView,
    TripUpdateAttachmentDownloadView,
    TripUpdateDetailView,
    TripUpdateListCreateView,
)

urlpatterns = [
    path("trip-updates/", AllTripUpdatesView.as_view(), name="trip-update-all"),
    path("trips/<int:trip_id>/updates/", TripUpdateListCreateView.as_view(), name="trip-update-list"),
    path("trips/<int:trip_id>/updates/<int:pk>/", TripUpdateDetailView.as_view(), name="trip-update-detail"),
    path(
        "trips/<int:trip_id>/updates/<int:pk>/attachments/<int:attachment_id>/download/",
        TripUpdateAttachmentDownloadView.as_view(), name="trip-update-attachment-download",
    ),
]
