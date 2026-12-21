"""Explicit invalidation for station-derived database caches.

Model signals cover ordinary save/delete operations. Bulk writes bypass those
signals, so import workflows must call this function after committing changes.
"""

from fuel_optimizer.models import (
    RouteStationPositionCache,
    StationDatasetCache,
)


def invalidate_station_caches() -> None:
    """Delete both the station snapshot and all route projections."""
    StationDatasetCache.objects.all().delete()
    RouteStationPositionCache.objects.all().delete()
