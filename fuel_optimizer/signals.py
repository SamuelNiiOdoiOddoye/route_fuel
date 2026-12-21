"""Invalidate station-derived caches after ordinary model writes."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from fuel_optimizer.models import FuelStation, FuelStationLocationCandidate
from fuel_optimizer.services.cache_invalidation import invalidate_station_caches


@receiver(post_save, sender=FuelStation)
@receiver(post_delete, sender=FuelStation)
@receiver(post_save, sender=FuelStationLocationCandidate)
@receiver(post_delete, sender=FuelStationLocationCandidate)
def invalidate_after_station_change(**kwargs) -> None:
    """Keep materialized station data consistent with model changes."""
    invalidate_station_caches()
