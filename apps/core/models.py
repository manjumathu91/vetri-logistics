from django.db import models


class TimeStampedModel(models.Model):
    """Abstract base: created/updated timestamps for all business models."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
