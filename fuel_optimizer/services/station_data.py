"""Load and persist the assessment-priced station snapshot."""

import logging
import math
from typing import Any

from django.db.models import Case, Count, IntegerField, Value, When

from fuel_optimizer.models import (
    FuelStationLocationCandidate,
    StationDatasetCache,
)


logger = logging.getLogger(__name__)

OSM_PROVIDER = "openstreetmap"
ELIGIBLE_CANDIDATE_STATUSES = (
    FuelStationLocationCandidate.CandidateStatus.REVIEW,
    FuelStationLocationCandidate.CandidateStatus.ACCEPTED,
)


def _get_duplicated_feature_ids() -> set[str]:
    """Identify OSM features incorrectly linked to multiple stations."""
    duplicate_features = (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status__in=ELIGIBLE_CANDIDATE_STATUSES,
            location_provider__iexact=OSM_PROVIDER,
        )
        .values("external_place_id")
        .annotate(
            linked_station_count=Count("fuel_station_id", distinct=True)
        )
        .filter(linked_station_count__gt=1)
        .values_list("external_place_id", flat=True)
    )
    return set(duplicate_features)


def _get_ranked_candidates():
    """Return accepted candidates first, then review candidates by confidence."""
    return (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status__in=ELIGIBLE_CANDIDATE_STATUSES,
            location_provider__iexact=OSM_PROVIDER,
        )
        .select_related("fuel_station")
        .annotate(
            status_priority=Case(
                When(
                    candidate_status=(
                        FuelStationLocationCandidate.CandidateStatus.ACCEPTED
                    ),
                    then=Value(0),
                ),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by(
            "fuel_station_id",
            "status_priority",
            "-confidence",
            "id",
        )
    )


def _has_valid_coordinates(latitude: float, longitude: float) -> bool:
    """Reject missing, non-finite, or out-of-range coordinates."""
    return (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def _serialize_station_candidate(candidate) -> dict[str, Any]:
    """Combine the CSV price with the selected OSM location."""
    station = candidate.fuel_station
    is_verified = (
        candidate.candidate_status
        == FuelStationLocationCandidate.CandidateStatus.ACCEPTED
    )
    return {
        "station_id": station.station_id,
        "name": station.name,
        "address": station.address,
        "city": station.city,
        "state": station.state,
        "retail_price": str(station.retail_price),
        "latitude": candidate.latitude,
        "longitude": candidate.longitude,
        "location_provider": candidate.location_provider,
        "external_place_id": candidate.external_place_id,
        "location_confidence": candidate.confidence,
        "candidate_id": candidate.pk,
        "candidate_status": candidate.candidate_status,
        "location_verified": is_verified,
    }


def _build_usable_station_snapshot() -> list[dict[str, Any]]:
    """Build the snapshot once from the assessment CSV and OSM candidates."""
    duplicated_feature_ids = _get_duplicated_feature_ids()
    included_station_ids: set[int] = set()
    usable_stations = []

    for candidate in _get_ranked_candidates():
        station_id = candidate.fuel_station_id

        if candidate.external_place_id in duplicated_feature_ids:
            continue
        if station_id in included_station_ids:
            continue
        if not _has_valid_coordinates(candidate.latitude, candidate.longitude):
            continue

        usable_stations.append(_serialize_station_candidate(candidate))
        included_station_ids.add(station_id)

    return usable_stations


def get_usable_fuel_stations() -> list[dict[str, Any]]:
    """Return the persisted snapshot; rebuild only after source data changes."""
    cached = (
        StationDatasetCache.objects
        .filter(pk="osm")
        .values_list("stations", flat=True)
        .first()
    )
    if cached is not None:
        logger.info("station_dataset_cache=hit stations=%d", len(cached))
        return cached

    logger.info("station_dataset_cache=miss; rebuilding snapshot")
    stations = _build_usable_station_snapshot()
    StationDatasetCache.objects.update_or_create(
        cache_key="osm",
        defaults={"stations": stations},
    )
    return stations
