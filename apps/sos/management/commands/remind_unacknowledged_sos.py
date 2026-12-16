from django.core.management.base import BaseCommand

from apps.sos.services import send_reminders


class Command(BaseCommand):
    help = (
        "Remind Admin, Managers and Supervisors about SOS alerts nobody has acknowledged. "
        "Run every minute or two from a scheduler. Internal notifications only."
    )

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=10,
                            help="Minimum minutes between reminders for one alert (default 10).")

    def handle(self, *args, **options):
        sent = send_reminders(minutes=options["minutes"])
        self.stdout.write(self.style.SUCCESS(f"Sent {sent} SOS reminder(s)."))
