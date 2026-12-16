import mimetypes
import os

from django.db.models import Q
from django.http import FileResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.core.constants import Role
from apps.core.mixins import READ_ANY_ROLE, ActionPermissionMixin
from apps.core.permissions import IsStaffRole

from . import services
from .filters import DocumentFilter
from .models import Document
from .serializers import (
    DocumentCreateSerializer,
    DocumentSerializer,
    DocumentUpdateSerializer,
    VerifySerializer,
)


class DocumentViewSet(ActionPermissionMixin, viewsets.ModelViewSet):
    """Driver/vehicle documents.

    Admin/Manager upload, edit and delete; Admin/Manager/Supervisor verify;
    a Driver can only see and download their own documents and documents of trips assigned to them.
    """

    queryset = Document.objects.select_related("driver__user", "vehicle", "trip").all()
    filterset_class = DocumentFilter
    search_fields = ["document_number", "driver__employee_code", "driver__user__username",
                     "vehicle__registration_number", "trip__trip_no"]
    ordering_fields = ["created_at", "expiry_date", "document_type"]
    action_permissions = {
        "list": READ_ANY_ROLE,
        "retrieve": READ_ANY_ROLE,
        "download": READ_ANY_ROLE,
        "verify": [IsStaffRole],
        "expiring": [IsStaffRole],
    }

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_authenticated and user.role == Role.DRIVER:
            qs = qs.filter(Q(driver__user=user) | Q(trip__driver__user=user))
        return qs

    def get_serializer_class(self):
        if self.action == "create":
            return DocumentCreateSerializer
        if self.action in ("update", "partial_update"):
            return DocumentUpdateSerializer
        if self.action == "verify":
            return VerifySerializer
        return DocumentSerializer

    @extend_schema(request=DocumentCreateSerializer, responses={201: DocumentSerializer})
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        document = serializer.save()
        return Response(
            DocumentSerializer(document, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(request=DocumentUpdateSerializer, responses=DocumentSerializer)
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=kwargs.pop("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        document = serializer.save()
        return Response(DocumentSerializer(document, context=self.get_serializer_context()).data)

    @extend_schema(responses={204: None})
    def destroy(self, request, *args, **kwargs):
        services.delete_document(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=VerifySerializer, responses=DocumentSerializer)
    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        document = self.get_object()
        serializer = VerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.verify_document(
            document, verified_by=request.user, remarks=serializer.validated_data["remarks"]
        )
        return Response(DocumentSerializer(document, context=self.get_serializer_context()).data)

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        document = self.get_object()
        if not document.file:
            raise NotFound("This document has no file.")
        name = document.original_filename or os.path.basename(document.file.name)
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return FileResponse(document.file.open("rb"), content_type=content_type, filename=name)

    @extend_schema(
        parameters=[OpenApiParameter("days", int, description="Window in days (default 30, max 365).")],
        responses=DocumentSerializer(many=True),
    )
    @action(detail=False, methods=["get"])
    def expiring(self, request):
        """Documents already expired or expiring within `days` days, soonest first."""
        try:
            days = int(request.query_params.get("days", 30))
        except ValueError:
            days = 30
        days = max(0, min(days, 365))
        queryset = services.expiring_queryset(self.get_queryset(), days)
        page = self.paginate_queryset(queryset)
        serializer = DocumentSerializer(page, many=True, context=self.get_serializer_context())
        return self.get_paginated_response(serializer.data)
