"""Import state-filtered OSM candidates without changing CSV station prices.

Run from any working directory with the project's virtual environment:
    python fuel_optimizer/services/import_osm_candidates.py

All imported candidates remain in review status. The script explicitly clears
materialized station and route caches after its bulk insert because Django
does not send model save signals for bulk_create().
"""

import csv
import math
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CSV_FILE = (
    PROJECT_ROOT
    / "data"
    / "osm"
    / "us_station_candidates_state_filtered.csv"
)
PROVIDER = "openstreetmap"


def main() -> None:
    """Match CSV rows to assessment stations and bulk-import new candidates."""
    sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "route_fuel.settings")

    import django

    django.setup()

    from django.db import transaction

    from fuel_optimizer.models import FuelStation, FuelStationLocationCandidate
    from fuel_optimizer.services.cache_invalidation import (
        invalidate_station_caches,
    )

    if not CSV_FILE.exists():
        raise FileNotFoundError(f"Filtered candidate CSV not found: {CSV_FILE}")

    station_lookup = {
        (
            str(station.station_id),
            station.address.strip(),
            station.city.strip(),
            station.state.strip().upper(),
        ): station
        for station in FuelStation.objects.all()
    }
    existing_candidates = set(
        FuelStationLocationCandidate.objects.filter(
            location_provider=PROVIDER,
        ).values_list("fuel_station_id", "external_place_id")
    )

    pending = []
    unmatched = 0
    duplicates = 0
    invalid_coordinates = 0

    with CSV_FILE.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required_fields = {
            "station_id",
            "station_address",
            "station_city",
            "station_state",
            "osm_type",
            "osm_id",
            "osm_name",
            "osm_brand",
            "osm_operator",
            "osm_address",
            "latitude",
            "longitude",
            "rank",
            "total_score",
            "distance_from_town_km",
        }
        missing_fields = required_fields - set(reader.fieldnames or [])
        if missing_fields:
            raise ValueError(
                "Candidate CSV is missing required columns: "
                + ", ".join(sorted(missing_fields))
            )

        for row in reader:
            station_key = (
                row["station_id"].strip(),
                row["station_address"].strip(),
                row["station_city"].strip(),
                row["station_state"].strip().upper(),
            )
            station = station_lookup.get(station_key)
            if station is None:
                unmatched += 1
                continue

            osm_id = f'{row["osm_type"].strip()}/{row["osm_id"].strip()}'
            candidate_key = (station.pk, osm_id)
            if candidate_key in existing_candidates:
                duplicates += 1
                continue

            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
                confidence = float(row["total_score"])
            except (TypeError, ValueError):
                invalid_coordinates += 1
                continue

            if not (
                math.isfinite(latitude)
                and math.isfinite(longitude)
                and -90 <= latitude <= 90
                and -180 <= longitude <= 180
                and math.isfinite(confidence)
                and 0 <= confidence <= 1
            ):
                invalid_coordinates += 1
                continue

            candidate_name = (
                row["osm_name"].strip()
                or row["osm_brand"].strip()
                or row["osm_operator"].strip()
            )
            notes = (
                "State-boundary check passed. "
                f"Original matcher rank: {row['rank']}. "
                f"Original heuristic score: {confidence:.4f}. "
                f"Distance from town reference: "
                f"{row['distance_from_town_km']} km. "
                "Candidate remains unverified; score is not a probability."
            )

            pending.append(
                FuelStationLocationCandidate(
                    fuel_station=station,
                    location_provider=PROVIDER,
                    external_place_id=osm_id,
                    candidate_name=candidate_name,
                    candidate_address=row["osm_address"].strip(),
                    latitude=latitude,
                    longitude=longitude,
                    confidence=confidence,
                    candidate_status=(
                        FuelStationLocationCandidate.CandidateStatus.REVIEW
                    ),
                    notes=notes,
                )
            )
            existing_candidates.add(candidate_key)

    with transaction.atomic():
        created = FuelStationLocationCandidate.objects.bulk_create(
            pending,
            batch_size=1000,
        )

    # Bulk creation bypasses post_save signals, so invalidate explicitly.
    if created:
        invalidate_station_caches()

    print("OSM candidate import complete.")
    print(f"Imported: {len(created)}")
    print(f"Unmatched assessment stations: {unmatched}")
    print(f"Existing candidates skipped: {duplicates}")
    print(f"Invalid coordinates/scores skipped: {invalid_coordinates}")
    print("All imported candidates remain under review.")
    print("Assessment fuel prices and FuelStation coordinates were unchanged.")


if __name__ == "__main__":
    main()
