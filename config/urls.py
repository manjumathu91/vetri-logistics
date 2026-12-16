from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.core.docs import SchemaView, SwaggerView

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.drivers.urls")),
    path("api/v1/", include("apps.vehicles.urls")),
    path("api/v1/", include("apps.mechanics.urls")),
    path("api/v1/", include("apps.documents.urls")),
    path("api/v1/", include("apps.notifications.urls")),
    path("api/v1/", include("apps.trips.urls")),
    path("api/v1/", include("apps.tripupdates.urls")),
    path("api/v1/", include("apps.mechanical.urls")),
    path("api/v1/", include("apps.sos.urls")),
    path("api/v1/", include("apps.inspections.urls")),
    path("api/v1/", include("apps.reports.urls")),
    path("api/v1/schema/", SchemaView.as_view(), name="schema"),
    path("api/v1/docs/", SwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("", include("apps.web.urls")),  # web dashboards: / is the login page
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
