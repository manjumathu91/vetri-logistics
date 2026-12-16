from django.core.management.base import BaseCommand

from apps.notifications.service import retry_failed


class Command(BaseCommand):
    help = "Retry FAILED notification deliveries that have attempts left (NOTIFICATION_MAX_ATTEMPTS)."

    def handle(self, *args, **options):
        retried, sent = retry_failed()
        self.stdout.write(self.style.SUCCESS(f"Retried {retried} delivery(ies); {sent} now sent."))
