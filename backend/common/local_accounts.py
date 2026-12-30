"""Provision explicitly enrolled users without making contact email a credential."""

import uuid

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework import serializers
from rest_framework.response import Response

from common.models import LocalAccount, Profile, User
from common.utils import ROLES


class EmployeeInput(serializers.Serializer):
    login = serializers.RegexField(r"\A[A-Za-z0-9][A-Za-z0-9_.-]*\Z", max_length=64)
    password = serializers.CharField(
        write_only=True, trim_whitespace=False, max_length=256
    )
    role = serializers.ChoiceField(choices=ROLES, default="USER")


@sensitive_variables("password")
def set_local_password(account, password, *, temporary):
    user = account.user
    if not isinstance(password, str) or not password.strip() or len(password) > 256:
        raise DjangoError("Invalid password.")
    if user.has_usable_password() and user.check_password(password):
        raise DjangoError("Choose a different password.")
    validate_password(password, user)
    user.set_password(password)
    user.save(update_fields=["password"])
    account.must_change_password = temporary
    account.session_version = F("session_version") + 1
    account.save(update_fields=["must_change_password", "session_version"])
    account.refresh_from_db(fields=["session_version"])


@transaction.atomic
@sensitive_variables("password")
def provision(org, *, login, password, role):
    # The upstream User.email is mandatory and unique. Never reuse a person
    # found by contact details or put the login in the placeholder address.
    user = User(email=f"{uuid.uuid4().hex}@local.invalid", name=login)
    validate_password(password, user)
    user.set_password(password)
    user.save()
    LocalAccount.objects.create(user=user, login=login)
    return Profile.objects.create(
        user=user, org=org, role=role, date_of_joining=timezone.localdate()
    )


@sensitive_variables("data", "form")
def provision_employee(org, data):
    form = EmployeeInput(data=data)
    form.is_valid(raise_exception=True)
    try:
        provision(org, **form.validated_data)
    except IntegrityError:
        raise serializers.ValidationError({"login": "Login unavailable."}) from None
    except DjangoError as exc:
        raise serializers.ValidationError({"password": exc.messages}) from None
    return Response({"error": False, "message": "User created."}, status=201)
