"""Opt-in local sign-in and the HTTP boundary for a closed installation."""

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from common.local_accounts import set_local_password
from common.models import LocalAccount, Profile
from common.permissions import HasOrgContext, may_configure
from common.throttles import _ClientIPThrottle
from common.token_access import refuse_token
from common.views.auth_views import (
    MagicLinkVerifyCodeResponseSerializer,
    signed_in_response,
)

SIGN_IN = "/api/auth/local/"
MODE = "/api/auth/mode/"
PUBLIC = {SIGN_IN, MODE, "/api/auth/refresh-token/", "/api/auth/logout/"}


def valid_session(user, token):
    account = getattr(user, "localaccount", None)
    return bool(
        user.is_active
        and account
        and not account.must_change_password
        and token.get("local_version") == account.session_version
        and token.get("org_id")
    )


def closed_boundary(get_response):
    def middleware(request):
        path = request.path_info
        if not settings.CLOSED_ACCESS or not path.startswith("/api/"):
            return get_response(request)
        if path.startswith(
            (
                "/api/auth/google/",
                "/api/auth/microsoft/",
                "/api/auth/providers/",
                "/api/auth/magic-link/",
                "/api/portal/",
            )
        ) or (
            path in {"/api/auth/account-restore/", "/api/auth/account-deletion/"}
            or (path == "/api/org/" and request.method == "POST")
        ):
            return JsonResponse({"detail": "Disabled."}, status=403)
        if path in PUBLIC or request.method == "OPTIONS":
            return get_response(request)
        # Also cover endpoints such as /auth/me/ exempt from the org middleware.
        # Only a current local JWT can reach the application, never a legacy
        # Google token, a PAT or an organization key.
        parts = request.headers.get("Authorization", "").split()
        if (
            len(parts) == 2
            and parts[0] == "Bearer"
            and not request.headers.get("Token")
        ):
            try:
                token = AccessToken(parts[1])
                profile = Profile.objects.select_related("user__localaccount").get(
                    org_id=token.get("org_id"),
                    user_id=token["user_id"],
                    is_active=True,
                    org__is_active=True,
                )
            except (TokenError, Profile.DoesNotExist, KeyError, ValidationError):
                pass
            else:
                if valid_session(profile.user, token):
                    return get_response(request)
        return JsonResponse({"detail": "Sign in again."}, status=401)

    return middleware


class LoginThrottle(_ClientIPThrottle):
    scope = "local_sign_in"
    rate = "15/min"


class AccessMode(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        responses=inline_serializer(
            "AccessMode", {"closed_access": serializers.BooleanField()}
        )
    )
    def get(self, request):
        return Response({"closed_access": settings.CLOSED_ACCESS})


@method_decorator(sensitive_post_parameters(), name="dispatch")
class LocalLogin(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (LoginThrottle,)

    @extend_schema(
        request=inline_serializer(
            "LocalCredentials",
            {
                "login": serializers.CharField(),
                "password": serializers.CharField(write_only=True),
                "new_password": serializers.CharField(write_only=True, required=False),
            },
        ),
        responses={
            200: MagicLinkVerifyCodeResponseSerializer,
            202: inline_serializer(
                "LocalPasswordRequired", {"change_required": serializers.BooleanField()}
            ),
        },
    )
    @transaction.atomic
    @sensitive_variables("password", "new_password")
    def post(self, request):
        if not settings.CLOSED_ACCESS:
            return Response(status=404)
        invalid = Response({"detail": "Invalid login or password."}, status=401)
        if not isinstance(request.data, dict):
            return invalid
        login = request.data.get("login")
        password = request.data.get("password")
        if (
            not isinstance(login, str)
            or not isinstance(password, str)
            or len(login) > 64
            or len(password) > 256
        ):
            return invalid
        account = (
            LocalAccount.objects.select_for_update()
            .select_related("user")
            .filter(login__iexact=login.strip())
            .first()
        )
        if not account:
            make_password(password)
            return invalid
        user = account.user
        if not user.check_password(password) or not user.is_active:
            return invalid
        profiles = Profile.all_objects.filter(user=user)
        if (
            profiles.count() != 1
            or not profiles.filter(
                is_active=True, org__is_active=True, is_app=False
            ).exists()
        ):
            return invalid
        new_password = request.data.get("new_password")
        if account.must_change_password and new_password is None:
            return Response({"change_required": True}, status=202)
        if new_password is not None:
            try:
                set_local_password(account, new_password, temporary=False)
            except ValidationError:
                return Response(
                    {"detail": "Choose a different, stronger password."}, status=400
                )
        return signed_in_response(user, request)


@method_decorator(sensitive_post_parameters(), name="dispatch")
class ResetLocalPassword(APIView):
    permission_classes = (IsAuthenticated, HasOrgContext)

    @extend_schema(
        request=inline_serializer(
            "TemporaryPassword", {"password": serializers.CharField(write_only=True)}
        ),
        responses=inline_serializer(
            "PasswordResetResult", {"error": serializers.BooleanField()}
        ),
    )
    @transaction.atomic
    def post(self, request, pk):
        if not settings.CLOSED_ACCESS or not may_configure(request.profile):
            return Response(status=403)
        refuse_token("API tokens cannot reset member passwords.")
        account = (
            LocalAccount.objects.select_for_update()
            .select_related("user")
            .filter(user_id=pk, user__is_staff=False, user__is_superuser=False)
            .first()
        )
        profiles = Profile.all_objects.filter(user_id=pk)
        if (
            not account
            or profiles.count() != 1
            or not profiles.filter(org=request.org, is_app=False).exists()
        ):
            return Response(status=404)
        if not isinstance(request.data, dict):
            return Response(status=400)
        try:
            set_local_password(account, request.data.get("password"), temporary=True)
        except ValidationError:
            return Response(
                {"detail": "Choose a different, stronger password."}, status=400
            )
        return Response({"error": False})
