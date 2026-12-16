from django.core.management.base import BaseCommand

from apps.notifications.alerts import send_expiry_alerts


class Command(BaseCommand):
    help = "Notify Admin/Manager (and the driver) about expired or soon-to-expire licences, documents and vehicle compliance dates."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="Alert window in days (default 30).")

    def handle(self, *args, **options):
        counts = send_expiry_alerts(days=options["days"])
        self.stdout.write(self.style.SUCCESS(
            "Expiry alerts created - documents: {documents}, licences: {licences}, vehicles: {vehicles}".format(**counts)
        ))
