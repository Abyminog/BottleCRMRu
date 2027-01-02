import secrets
from unittest.mock import patch

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from common.closed_access import SIGN_IN
from common.local_accounts import provision
from common.models import LocalAccount, Profile, User


@pytest.fixture(autouse=True)
def closed(settings):
    settings.CLOSED_ACCESS = True
    cache.clear()
    yield
    cache.clear()


def sign_in(client, login, password, **extra):
    return client.post(
        SIGN_IN, dict(login=login, password=password, **extra), format="json"
    )


def signed_in(role, org):
    temp, password = secrets.token_urlsafe(), secrets.token_urlsafe()
    profile = provision(org, login=role, role=role, password=temp)
    client = APIClient()
    challenge = sign_in(client, role.lower(), temp)
    assert challenge.json() == {"change_required": True}
    assert sign_in(client, role, temp, new_password=temp).status_code == 400
    result = sign_in(client, role, temp, new_password=password)
    assert result.status_code == 200
    data = result.json()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + data["access_token"])
    assert client.get("/api/auth/me/").status_code == 200
    return client, profile, password, data["refresh_token"]


def test_restricted_routes_and_mode():
    client = APIClient()
    assert client.get("/api/auth/mode/").json() == {"closed_access": True}
    assert client.options("/api/auth/refresh-token/").status_code == 200
    assert client.get("/api/auth/providers/").status_code == 403
    before = User.objects.count()
    for path in (
        "google/",
        "microsoft/",
        "microsoft/callback/",
        "google/callback/",
        "magic-link/request/",
        "magic-link/verify/",
        "magic-link/verify-code/",
        "account-restore/",
    ):
        assert client.post("/api/auth/" + path, {}, format="json").status_code == 403
    assert client.post("/api/org/", {}, format="json").status_code == 403
    assert User.objects.count() == before


def test_microsoft_disabled_even_with_a_local_session(org_a, settings):
    settings.MICROSOFT_CLIENT_ID = "configured"
    settings.MICROSOFT_CLIENT_SECRET = "configured"
    local, profile, _, _ = signed_in("USER", org_a)
    for client in (APIClient(), local):
        assert client.get("/api/auth/providers/").status_code == 403
        response = client.post(
            "/api/auth/microsoft/callback/", {"code": "unused"}, format="json"
        )
        assert response.status_code == 403
        assert response.json() == {"detail": "Disabled."}
    profile.user.refresh_from_db()
    assert profile.user.microsoft_tid is None and profile.user.microsoft_oid is None
    assert local.get("/api/auth/me/").status_code == 200


def test_uniform_failure_and_rate_limit(org_a):
    password = secrets.token_urlsafe()
    provision(org_a, login="Staff", password=password, role="USER")
    client = APIClient()
    a = sign_in(client, "Staff", "incorrect")
    b = sign_in(client, "Missing", "incorrect")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    for _ in range(13):
        sign_in(client, "Missing", "incorrect")
    assert sign_in(client, "Staff", password).status_code == 429


def test_reset_and_tenant_boundary(org_a, org_b):
    admin, _, _, _ = signed_in("ADMIN", org_a)
    member, profile, password, refresh = signed_in("USER", org_a)
    url = f"/api/user/{profile.user_id}/password/"
    new = secrets.token_urlsafe()
    assert member.post(url, {"password": new}, format="json").status_code == 403
    assert admin.post(url, {"password": new}, format="json").status_code == 200
    assert member.get("/api/auth/me/").status_code == 401
    assert (
        APIClient()
        .post("/api/auth/refresh-token/", {"refresh": refresh}, format="json")
        .status_code
        == 401
    )
    assert sign_in(APIClient(), "USER", password).status_code == 401
    assert sign_in(APIClient(), "USER", new).json() == {"change_required": True}
    Profile.objects.create(user=profile.user, org=org_b)
    assert admin.post(url, {"password": password}, format="json").status_code == 404
    assert LocalAccount.objects.get(login="USER").user.check_password(new)


def test_disable_revokes_access_and_refresh_even_after_activation(org_a):
    admin, _, _, _ = signed_in("ADMIN", org_a)
    client, profile, password, refresh = signed_in("USER", org_a)
    url = f"/api/user/{profile.user_id}/status/"
    for state in ("Inactive", "Active"):
        assert admin.post(url, {"status": state}, format="json").status_code == 200
        assert client.get("/api/auth/me/").status_code == 401
        if state == "Inactive":
            assert sign_in(APIClient(), "USER", password).status_code == 401
    assert (
        APIClient()
        .post("/api/auth/refresh-token/", {"refresh": refresh}, format="json")
        .status_code
        == 401
    )
    assert sign_in(APIClient(), "USER", password).status_code == 200


def test_signed_in_user_cannot_request_estimate_email(org_a, mailoutbox):
    client, _, _, _ = signed_in("USER", org_a)
    with patch("invoices.public_views.new_code") as issue:
        response = client.post("/api/public/estimate/example/code/", {}, format="json")
    assert response.status_code == 403
    issue.assert_not_called()
    assert not mailoutbox


def test_mail_tasks_never_publish_or_run(mailoutbox):
    from cases.tasks import send_email_to_assigned_user as case_mail
    from common.tasks import (
        send_added_to_org_email,
        send_magic_link_email,
        start_portal_login,
    )
    from invoices.tasks import (
        send_estimate_approval_email,
        send_signed_copies,
        send_signing_code,
    )
    from tasks.celery_tasks import send_email_to_assigned_user as task_mail

    with patch("celery.Task.apply_async") as publish:
        for task in (
            case_mail,
            task_mail,
            send_added_to_org_email,
            send_magic_link_email,
            start_portal_login,
            send_estimate_approval_email,
            send_signing_code,
            send_signed_copies,
        ):
            with patch.object(task, "run") as run:
                task.delay()
                task()
                run.assert_not_called()
        publish.assert_not_called()
    assert not mailoutbox


@pytest.mark.parametrize("credential", ["personal", "organization"])
def test_api_token_cannot_manage_local_credentials(admin_profile, org_a, credential):
    from common.models import PersonalAccessToken

    client = APIClient()
    if credential == "personal":
        raw, _ = PersonalAccessToken.generate(
            profile=admin_profile, name="test", scopes=[]
        )
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    else:
        client.credentials(HTTP_TOKEN=org_a.api_key)
    employee = provision(
        org_a, login="Staff", password=secrets.token_urlsafe(), role="USER"
    )
    body = {"login": "Another", "password": secrets.token_urlsafe(), "role": "USER"}
    assert client.post("/api/users/", body, format="json").status_code == 401
    url = f"/api/user/{employee.user_id}/password/"
    assert client.post(url, body, format="json").status_code == 401
    assert not LocalAccount.objects.filter(login="Another").exists()
    employee.user.refresh_from_db()
    assert not employee.user.check_password(body["password"])
