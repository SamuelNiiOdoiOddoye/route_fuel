"""Explicit invalidation for station-derived database caches.

Ordinary model writes invalidate caches through signals. Bulk writes bypass
save signals, and large deletes can emit thousands of delete signals. Import
workflows suspend per-row invalidation and clear the caches once after commit.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from fuel_optimizer.models import (
    RouteStationPositionCache,
    StationDatasetCache,
)


_invalidation_suspended = ContextVar(
    "station_cache_invalidation_suspended",
    default=False,
)


def invalidate_station_caches() -> None:
    """Delete both the station snapshot and all route projections."""
    if _invalidation_suspended.get():
        return

    StationDatasetCache.objects.all().delete()
    RouteStationPositionCache.objects.all().delete()


@contextmanager
def suspend_station_cache_invalidation() -> Iterator[None]:
    """Temporarily suppress signal-driven invalidation during bulk imports."""
    token = _invalidation_suspended.set(True)
    try:
        yield
    finally:
        _invalidation_suspended.reset(token)
