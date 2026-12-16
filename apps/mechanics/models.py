from django.conf import settings
from django.db import models

from apps.accounts.models import phone_validator
from apps.core.models import TimeStampedModel


class Mechanic(TimeStampedModel):
    """Directory record of a mechanic / garage. Mechanics do not log in."""

    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=16, validators=[phone_validator])
    alternate_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    shop_name = models.CharField(max_length=120, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    specialization = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.shop_name})" if self.shop_name else self.name
