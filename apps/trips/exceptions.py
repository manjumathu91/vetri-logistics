from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidTransition(APIException):
    """The trip is not in a status that allows this action (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "This action is not allowed in the trip's current status."
    default_code = "invalid_transition"
