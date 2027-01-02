from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import override_settings

from common.local_accounts import provision
from common.models import LocalAccount, Org, Profile, User


def bootstrap(login="Operator", *, recover=False):
    with (
        patch("builtins.input", return_value=login),
        patch(
            "common.management.commands.local_admin.getpass",
            return_value="Temporary-94-hill",
        ),
    ):
        call_command("local_admin", "Test office", recover=recover)


@pytest.fixture
def closed():
    with override_settings(CLOSED_ACCESS=True):
        yield


@pytest.mark.usefixtures("closed")
class TestLocalAccounts:
    def test_initialization_and_recovery(self):
        call_command("create_default_admin")
        assert not User.objects.filter(is_superuser=True).exists()
        bootstrap()
        profile = Profile.objects.get(org__name="Test office")
        assert profile.role == "ADMIN" and not profile.user.is_staff
        assert profile.user.localaccount.must_change_password
        profile.user.set_password("Changed-30-test")
        profile.user.save()
        bootstrap()
        profile.user.refresh_from_db()
        assert profile.user.check_password("Changed-30-test")
        with pytest.raises(CommandError):
            bootstrap("other")
        bootstrap(recover=True)
        profile.user.refresh_from_db()
        assert profile.user.check_password("Temporary-94-hill")
        assert profile.user.localaccount.session_version == 2
        assert Org.objects.filter(name="Test office").count() == 1
        assert Profile.objects.filter(org=profile.org).count() == 1

    def test_existing_users_not_enrolled(self, admin_user):
        assert not LocalAccount.objects.filter(user=admin_user).exists()

    def test_unique_across_orgs_and_no_orphan(self, org_a, org_b):
        profile = provision(
            org_a, login="First", password="Example-93-alpha", role="USER"
        )
        before = User.objects.count()
        with pytest.raises(IntegrityError):
            provision(org_b, login="first", password="Example-94-alpha", role="ADMIN")
        assert User.objects.count() == before
        assert not Profile.objects.filter(org=org_b, user=profile.user).exists()
        assert profile.user.name == "First"
        assert profile.user.email.endswith("@local.invalid")

    def test_shared_login_cannot_be_recovered(self, org_b):
        bootstrap()
        account = LocalAccount.objects.get(login="Operator")
        Profile.objects.create(user=account.user, org=org_b)
        with pytest.raises(CommandError):
            bootstrap(recover=True)

    def test_manual_creation(self, admin_profile, user_profile, org_a, org_b):
        from common.testing import _make_authenticated_client

        for profile in (admin_profile, user_profile):
            LocalAccount.objects.create(
                user=profile.user, login=profile.role, must_change_password=False
            )
        admin_client = _make_authenticated_client(
            admin_profile.user, org_a, admin_profile
        )
        user_client = _make_authenticated_client(user_profile.user, org_a, user_profile)
        data = {
            "login": "Example",
            "password": "Temp-849-example-Z",
            "role": "MANAGER",
            "org": str(org_b.pk),
        }
        assert user_client.post("/api/users/", data, format="json").status_code == 403
        assert admin_client.post("/api/users/", data, format="json").status_code == 201
        profile = Profile.objects.get(user__localaccount__login="Example")
        assert profile.role == "MANAGER" and profile.org == org_a
        assert not profile.user.is_superuser
        assert profile.user.check_password(data["password"])
        for bad in (
            {"login": "example"},
            {"login": ""},
            {"role": "root"},
            {"password": "123"},
        ):
            assert (
                admin_client.post("/api/users/", data | bad, format="json").status_code
                == 400
            )


def test_open_mode_cannot_bootstrap():
    with pytest.raises(CommandError):
        bootstrap()
