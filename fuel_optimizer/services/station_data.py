
"""
Provides fuel station price records with OpenStreetMap locations.

Fuel prices always come from FuelStation.retail_price, imported from
the original assessment dataset.

Review candidates can be used for the MVP, but their unverified
status is explicitly preserved.
"""

import math
from typing import Any

from django.db.models import (
    Case,
    Count,
    IntegerField,
    Value,
    When,
)

from fuel_optimizer.models import FuelStationLocationCandidate


OSM_PROVIDER = "openstreetmap"


def get_usable_fuel_stations() -> list[dict[str, Any]]:
    """
    Return assessment fuel stations with usable OSM coordinates.

    Rules:
    1. Include accepted and review OSM candidates.
    2. Exclude rejected candidates.
    3. Exclude OSM features linked to multiple assessment stations.
    4. Prefer accepted candidates over review candidates.
    5. Within each status, prefer the highest-confidence candidate.
    6. Use the original assessment dataset fuel price.
    7. Preserve location verification status.
    """

    eligible_statuses = [
        FuelStationLocationCandidate.CandidateStatus.REVIEW,
        FuelStationLocationCandidate.CandidateStatus.ACCEPTED,
    ]

    # Exclude OSM features associated with multiple assessment records.
    duplicated_features = (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status__in=eligible_statuses,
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

    # Accepted candidates have priority over review candidates.
    # Confidence is used to rank candidates within each status.
    candidates = (
        FuelStationLocationCandidate.objects
        .filter(
            candidate_status__in=eligible_statuses,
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

    usable_stations: list[dict[str, Any]] = []
    included_station_ids: set[int] = set()

    for candidate in candidates:
        station = candidate.fuel_station

        if candidate.external_place_id in duplicated_feature_ids:
            continue

        # One location per original assessment station.
        if station.pk in included_station_ids:
            continue

        # Reject invalid coordinates.
        if not (
            math.isfinite(candidate.latitude)
            and math.isfinite(candidate.longitude)
            and -90 <= candidate.latitude <= 90
            and -180 <= candidate.longitude <= 180
        ):
            continue

        location_verified = (
            candidate.candidate_status
            == FuelStationLocationCandidate.CandidateStatus.ACCEPTED
        )

        usable_stations.append(
            {
                "station_id": station.station_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,

                # Original assessment dataset price.
                "retail_price": station.retail_price,

                # OSM candidate coordinates.
                "latitude": candidate.latitude,
                "longitude": candidate.longitude,

                # Location provenance and review information.
                "location_provider": candidate.location_provider,
                "external_place_id": candidate.external_place_id,
                "location_confidence": candidate.confidence,
                "candidate_id": candidate.pk,
                "candidate_status": candidate.candidate_status,
                "location_verified": location_verified,
            }
        )

        included_station_ids.add(station.pk)

    return usable_stations
