"""Demo/development data: the users from `seed_dev_data` plus driver profiles, vehicles and mechanics.

Usage:  python manage.py seed_demo_data [--reset-passwords] [--force]
Safe to run repeatedly. Refuses to run when DEBUG is False unless --force is given.
Documents (licence, RC ...) are files, so upload them through the API/Swagger UI.
"""
from datetime import date, timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import User
from apps.drivers.models import DriverProfile
from apps.mechanics.models import Mechanic
from apps.vehicles.models import Vehicle

DRIVERS = [
    ("driver1", "EMP-D001", "TN0120240001", "HMV", "Chennai"),
    ("driver2", "EMP-D002", "TN0220240002", "HGMV", "Coimbatore"),
]
VEHICLES = [
    ("TN01AB1001", "TRUCK", "Tata", "LPT 1613", "16.00"),
    ("TN01AB1002", "TRUCK", "Ashok Leyland", "2820", "12.00"),
    ("TN01AB1003", "MINI_TRUCK", "Mahindra", "Jayo", "3.50"),
]
MECHANICS = [
    ("Murugan", "+919800000001", "Murugan Motors", "Chennai", "Engine and transmission"),
    ("Selvam", "+919800000002", "Selvam Tyres", "Salem", "Tyres and brakes"),
]


class Command(BaseCommand):
    help = "Create demo users, driver profiles, vehicles and mechanics (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--reset-passwords", action="store_true")
        parser.add_argument("--force", action="store_true", help="Allow running when DEBUG is False.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("Refusing to seed demo data while DEBUG is False. Use --force to override.")
        call_command("seed_dev_data", reset_passwords=options["reset_passwords"], force=options["force"],
                     stdout=self.stdout)

        today = timezone.localdate()
        for username, code, licence, kind, city in DRIVERS:
            user = User.objects.get(username=username)
            _, created = DriverProfile.objects.get_or_create(
                user=user,
                defaults={"employee_code": code, "license_number": licence, "license_type": kind,
                          "license_expiry": today + timedelta(days=730), "city": city,
                          "date_of_birth": date(1990, 1, 15), "joining_date": today - timedelta(days=365),
                          "emergency_contact_name": "Family contact", "emergency_contact_relationship": "Spouse", "emergency_contact_phone": "+919800000100"},
            )
            self.stdout.write(f"{'created' if created else 'exists '}  driver profile {code}")
        for registration, kind, make, model, capacity in VEHICLES:
            _, created = Vehicle.objects.get_or_create(
                registration_number=registration,
                defaults={"vehicle_type": kind, "make": make, "model": model, "capacity_tons": capacity,
                          "year_of_manufacture": 2022, "insurance_expiry": today + timedelta(days=300),
                          "fitness_expiry": today + timedelta(days=400), "permit_expiry": today + timedelta(days=500),
                          "pollution_expiry": today + timedelta(days=150)},
            )
            self.stdout.write(f"{'created' if created else 'exists '}  vehicle {registration}")
        for name, phone, shop, city, speciality in MECHANICS:
            _, created = Mechanic.objects.get_or_create(
                name=name, phone=phone,
                defaults={"shop_name": shop, "city": city, "specialization": speciality},
            )
            self.stdout.write(f"{'created' if created else 'exists '}  mechanic {name}")
        self.stdout.write(self.style.SUCCESS(
            "Demo data ready: 2 driver profiles, 3 vehicles, 2 mechanics (plus the seed users)."
        ))
