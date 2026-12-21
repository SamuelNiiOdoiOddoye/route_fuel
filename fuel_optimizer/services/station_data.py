
"""
Provides safe access to fuel stations with accepted OpenStreetMap locations.

Fuel prices always come from FuelStation.retail_price, which is imported
from the assessment's original Excel/CSV dataset.

Only explicitly accepted OSM candidates are eligible for use.
Unreviewed candidates are never automatically promoted.
"""

import math
from typing import Any

from django.db.models import Count

from fuel_optimizer.models import (
    FuelStationLocationCandidate,
)


OSM_PROVIDER = "openstreetmap"


def get_usable_fuel_stations() -> list[dict[str, Any]]:
    """
    Return fuel-price records with usable, accepted OSM coordinates.

    Safety rules:
    1. Only accepted OpenStreetMap candidates are considered.
    2. An OSM feature linked to multiple fuel-price records is excluded.
    3. If one price record has multiple accepted candidates, use its
       highest-confidence candidate.
    4. The price is always read from the original FuelStation record.

    Returns:
        A list of dictionaries containing station details, the original
        dataset price, and the accepted OSM location.
    """

    # Find OSM features that have been accepted against more than one
    # fuel-price record. Such features are ambiguous and must be excluded.
    duplicated_features = (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status=(
                FuelStationLocationCandidate.CandidateStatus.ACCEPTED
            ),
            location_provider__iexact=OSM_PROVIDER,
        )
        .values("external_place_id")
        .annotate(
            linked_station_count=Count(
                "fuel_station_id",
                distinct=True,
            )
        )
        .filter(linked_station_count__gt=1)
        .values_list("external_place_id", flat=True)
    )

    duplicated_feature_ids = set(duplicated_features)

    # Retrieve only explicitly accepted OSM candidates.
    # Highest-confidence candidates are considered first for each station.
    candidates = (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status=(
                FuelStationLocationCandidate.CandidateStatus.ACCEPTED
            ),
            location_provider__iexact=OSM_PROVIDER,
        )
        .select_related("fuel_station")
        .order_by(
            "fuel_station_id",
            "-confidence",
            "id",
        )
    )

    usable_stations: list[dict[str, Any]] = []
    included_station_ids: set[int] = set()

    for candidate in candidates:
        station = candidate.fuel_station

        # Do not use an OSM feature that has competing accepted
        # associations with other fuel-price records.
        if candidate.external_place_id in duplicated_feature_ids:
            continue

        # One output location per original fuel-price record.
        if station.pk in included_station_ids:
            continue

        # Reject invalid coordinates instead of passing them downstream.
        if not (
            math.isfinite(candidate.latitude)
            and math.isfinite(candidate.longitude)
            and -90 <= candidate.latitude <= 90
            and -180 <= candidate.longitude <= 180
        ):
            continue

        usable_stations.append(
            {
                "station_id": station.station_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,

                # This is the original Excel-imported fuel price.
                "retail_price": station.retail_price,

                # These coordinates come from the accepted OSM candidate.
                "latitude": candidate.latitude,
                "longitude": candidate.longitude,

                # Retain matching information for traceability.
                "location_provider": candidate.location_provider,
                "external_place_id": candidate.external_place_id,
                "location_confidence": candidate.confidence,
                "candidate_id": candidate.pk,
            }
        )

        included_station_ids.add(station.pk)

    return usable_stations
