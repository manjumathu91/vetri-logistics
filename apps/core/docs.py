from django.conf import settings
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.permissions import BasePermission


class DocsEnabled(BasePermission):
    """The OpenAPI schema and Swagger UI are served only when API_DOCS_ENABLED is true."""

    message = "API documentation is disabled on this server."

    def has_permission(self, request, view):
        return bool(settings.API_DOCS_ENABLED)


class SchemaView(SpectacularAPIView):
    permission_classes = [DocsEnabled]
    authentication_classes: list = []


class SwaggerView(SpectacularSwaggerView):
    permission_classes = [DocsEnabled]
    authentication_classes: list = []
