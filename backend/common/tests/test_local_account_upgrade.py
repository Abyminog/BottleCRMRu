"""Replay the signer-email changes on populated tables in the PostgreSQL test DB."""

import pytest
from django.db import connection, transaction
from django.db.migrations.loader import MigrationLoader

from accounts.models import Account
from common.models import LocalAccount
from invoices.models import Estimate


def test_microsoft_upgrade_joins_both_account_branches(settings):
    # The SQLite fixture disables migration discovery during database setup.
    # Read the on-disk graph for this test without applying migrations.
    settings.MIGRATION_MODULES = {}
    loader = MigrationLoader(None)
    merge = ("common", "0089_merge_local_account_microsoft")
    assert not loader.detect_conflicts()
    assert {
        ("common", "0088_merge_local_account_signer_email"),
        ("common", "0088_microsoft_identity"),
    } <= set(loader.graph.forwards_plan(merge))
    assert not loader.graph.nodes[merge].operations


@pytest.mark.postgres_only
def test_signer_upgrade_preserves_local_account_and_estimate(org_a, admin_user):
    loader = MigrationLoader(connection)
    graph = loader.graph
    merge = ("common", "0088_merge_local_account_signer_email")
    signer = ("common", "0087_org_confirm_signer_email")
    signing_code = ("invoices", "0021_estimate_signing_code")
    assert not loader.detect_conflicts()
    assert {signer, ("common", "0087_local_account")} <= set(graph.forwards_plan(merge))

    account = LocalAccount.objects.create(
        user=admin_user, login="Operator", must_change_password=False, session_version=7
    )
    estimate = Estimate.objects.create(
        title="Existing quote",
        account=Account.objects.create(name="Example", org=org_a),
        client_name="Buyer",
        client_email="buyer@example.com",
        currency="USD",
        status="Sent",
        org=org_a,
        created_by=admin_user,
    )
    # Keep the local account branch applied. Replay only the three added
    # columns in a savepoint, leaving the migration recorder untouched.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for node in (signer, signing_code):
            before = loader.project_state([node], at_end=False)
            migration = graph.nodes[node]
            with connection.schema_editor() as editor:
                migration.unapply(before.clone(), editor)
            with connection.schema_editor() as editor:
                migration.apply(before, editor)

        account.refresh_from_db()
        assert account.login == "Operator" and account.user_id == admin_user.pk
        assert account.session_version == 7 and not account.must_change_password
        org_a.refresh_from_db()
        assert org_a.confirm_signer_email is True
        estimate.refresh_from_db()
        assert estimate.title == "Existing quote"
        assert estimate.accepted_email_confirmed is False
        assert estimate.signing_secret == {}
        transaction.set_rollback(True)
