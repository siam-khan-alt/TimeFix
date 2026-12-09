from __future__ import annotations

import getpass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import BusinessSettings, Employee, User, normalize_phone
from apps.core.roles import seed_groups
from apps.core.services.auth import ensure_role_group


class Command(BaseCommand):
    help = "Create the initial owner account, employee record and reference data."

    def add_arguments(self, parser):
        parser.add_argument("--phone", required=True, help="Owner login phone number")
        parser.add_argument("--name", required=True, help="Owner full name")
        parser.add_argument("--password", help="Owner password (prompted when omitted)")
        parser.add_argument("--designation", default="Owner")
        parser.add_argument("--business-name", default="TimeFix")

    def handle(self, *args, **options):
        phone = normalize_phone(options["phone"])
        name = options["name"].strip()
        if not name:
            raise CommandError("The owner name is required.")
        if User.objects.filter(phone=phone).exists():
            raise CommandError(f"A user with phone {phone} already exists.")

        password = options.get("password")
        if not password:
            password = getpass.getpass("Owner password: ")
            confirm = getpass.getpass("Confirm password: ")
            if password != confirm:
                raise CommandError("Passwords do not match.")
        if len(password) < 10:
            raise CommandError("The password must be at least 10 characters long.")

        with transaction.atomic():
            settings_obj = BusinessSettings.get_solo()
            if settings_obj.business_name == "TimeFix":
                settings_obj.business_name = options["business_name"]
            settings_obj.owner_name = name
            settings_obj.phone = phone
            settings_obj.save()

            owner = User.objects.create_superuser(
                phone=phone,
                full_name=name,
                password=password,
                role=User.Role.OWNER,
            )
            ensure_role_group(owner)
            employee = Employee.objects.create(
                full_name=name,
                phone=phone,
                designation=options["designation"],
                user=owner,
            )
            seed_groups()

        self.stdout.write(
            self.style.SUCCESS(
                f"Owner created: {owner.phone} ({employee.code}). Reference data is ready."
            )
        )
