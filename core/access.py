import secrets
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, AuthenticationFailed
from rest_framework.authentication import TokenAuthentication
from django.conf import settings
from django.utils import timezone
from .models import Membership


def organizations(user):
    return Membership.objects.filter(user=user).values_list(
        "organization_id", flat=True
    )


def case_scope(user, prefix=""):
    return Q(**{prefix + "owner": user}) | Q(
        **{prefix + "organization_id__in": organizations(user)}
    )


def require_write(user, case):
    if case.organization_id:
        membership = Membership.objects.filter(
            user=user, organization_id=case.organization_id
        ).first()
        if not membership or membership.role not in ("admin", "reviewer"):
            raise PermissionDenied("Reviewer role required")
    elif case.owner_id != user.id:
        raise PermissionDenied()


def is_admin(user):
    return user.is_staff or Membership.objects.filter(user=user, role="admin").exists()


class ExpiringTokenAuthentication(TokenAuthentication):
    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        # Only the explicitly provisioned, password-disabled integration account
        # uses a rotatable service credential rather than a browser session.
        if (
            settings.INTEGRATION_TOKEN
            and secrets.compare_digest(key, settings.INTEGRATION_TOKEN)
            and user.username == "slideflow-service"
            and not user.has_usable_password()
        ):
            return user, token
        if (
            timezone.now() - token.created
        ).total_seconds() > settings.TOKEN_TTL_SECONDS:
            raise AuthenticationFailed("Session expired. Sign in again.")
        return user, token
