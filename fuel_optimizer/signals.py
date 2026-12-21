"""Invalidate derived station caches when source records change."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from fuel_optimizer.models import (
    FuelStation,
    FuelStationLocationCandidate,
    RouteStationPositionCache,
    StationDatasetCache,
)


def invalidate_station_caches() -> None:
    """Remove materialized station data and route projections."""
    StationDatasetCache.objects.all().delete()
    RouteStationPositionCache.objects.all().delete()


@receiver(post_save, sender=FuelStation)
@receiver(post_delete, sender=FuelStation)
@receiver(post_save, sender=FuelStationLocationCandidate)
@receiver(post_delete, sender=FuelStationLocationCandidate)
def invalidate_after_station_change(**kwargs) -> None:
    invalidate_station_caches()
