"""Interactive provisioning. No password in arguments, environment or logs."""

from getpass import getpass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.views.decorators.debug import sensitive_variables

from common.local_accounts import EmployeeInput, provision, set_local_password
from common.models import LocalAccount, Org, Profile


class Command(BaseCommand):
    help = "Initialize a closed organization or reset its existing local admin."

    def add_arguments(self, parser):
        parser.add_argument("organization")
        parser.add_argument("--timezone", default="UTC")
        parser.add_argument("--recover", action="store_true")

    @sensitive_variables("password", "form")
    def handle(self, organization, **options):
        if not settings.CLOSED_ACCESS:
            raise CommandError("Closed access is disabled.")
        name = organization.strip()
        if not name or len(name) > 100:
            raise CommandError("Invalid organization name.")
        login = input("Administrator login: ").strip()
        try:
            with transaction.atomic():
                # This command bootstraps a fresh installation. It never adopts
                # an unrelated existing organization or promotes a member.
                account = (
                    LocalAccount.objects.select_for_update()
                    .filter(login__iexact=login)
                    .first()
                )
                if account:
                    profiles = Profile.all_objects.filter(user=account.user)
                    if (
                        profiles.count() != 1
                        or not profiles.filter(
                            org__name=name,
                            org__is_active=True,
                            role="ADMIN",
                            is_active=True,
                            user__is_active=True,
                            is_app=False,
                        ).exists()
                    ):
                        raise CommandError("No matching active local administrator.")
                    if not options["recover"]:
                        self.stdout.write("Already initialized. No changes.")
                        return
                elif (
                    options["recover"] or Org.objects.filter(name__iexact=name).exists()
                ):
                    raise CommandError(
                        "Cannot initialize or recover this administrator."
                    )
                password = getpass("Temporary password: ")
                if password != getpass("Repeat temporary password: "):
                    raise CommandError("Passwords differ.")
                form = EmployeeInput(
                    data={"login": login, "password": password, "role": "ADMIN"}
                )
                if not form.is_valid():
                    raise CommandError("Invalid login or password.")
                if account:
                    set_local_password(account, password, temporary=True)
                else:
                    org = Org(name=name, timezone=options["timezone"])
                    org.full_clean()
                    org.save()
                    provision(org, **form.validated_data)
        except (IntegrityError, ValidationError) as exc:
            raise CommandError(
                "Check organization, timezone, login and password policy."
            ) from exc
        self.stdout.write("Administrator ready. Change password at next sign-in.")
