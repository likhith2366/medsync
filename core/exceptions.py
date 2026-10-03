from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.views import exception_handler
from rest_framework.response import Response


def handle(exc, context):
    if isinstance(exc, DjangoValidationError):
        return Response({"detail": "Invalid identifier or field value"}, status=400)
    return exception_handler(exc, context)
