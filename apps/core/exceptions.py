"""Uniform error format: {"error": {"code": str, "message": str, "details": dict}}"""
from rest_framework.exceptions import ValidationError
from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # unhandled -> Django returns a 500

    if isinstance(exc, ValidationError):
        data = response.data
        details = data if isinstance(data, dict) else {"non_field_errors": data}
        code, message = "validation_error", "Invalid input."
    else:
        data = response.data
        detail = data.get("detail") if isinstance(data, dict) else None
        exc_detail = getattr(exc, "detail", None)
        code = getattr(exc_detail, "code", None) or getattr(exc, "default_code", "error")
        message = str(detail) if detail else "Request failed."
        details = {}

    response.data = {"error": {"code": code, "message": message, "details": details}}
    return response
