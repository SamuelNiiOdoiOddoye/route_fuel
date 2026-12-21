import csv
from pathlib import Path

from django.db import transaction

from fuel_optimizer.models import FuelStation, FuelStationLocationCandidate

CSV_FILE = Path("data/osm/us_station_candidates_state_filtered.csv")
PROVIDER = "openstreetmap"

print("Loading fuel stations...")

stations = {
    (
        str(s.station_id),
        s.address.strip(),
        s.city.strip(),
        s.state.strip().upper(),
    ): s
    for s in FuelStation.objects.all()
}

print("Fuel stations loaded:", len(stations))

print("Loading existing OSM candidates...")

existing = set(
    FuelStationLocationCandidate.objects
    .filter(location_provider=PROVIDER)
    .values_list("fuel_station_id", "external_place_id")
)

print("Existing OSM candidates:", len(existing))

pending = []
unmatched = 0
duplicates = 0

with CSV_FILE.open(encoding="utf-8-sig", newline="") as file:
    for row in csv.DictReader(file):
        # Match using the complete station identity.
        station_key = (
            row["station_id"].strip(),
            row["station_address"].strip(),
            row["station_city"].strip(),
            row["station_state"].strip().upper(),
        )

        station = stations.get(station_key)

        if station is None:
            unmatched += 1
            continue

        osm_id = f'{row["osm_type"].strip()}/{row["osm_id"].strip()}'
        candidate_key = (station.pk, osm_id)

        if candidate_key in existing:
            duplicates += 1
            continue

        existing.add(candidate_key)

        name = (
            row["osm_name"].strip()
            or row["osm_brand"].strip()
            or row["osm_operator"].strip()
        )

        notes = (
            f'Census state-boundary check passed. '
            f'Original matcher rank: {row["rank"]}. '
            f'Original heuristic score: {row["total_score"]}. '
            f'Distance from town reference: '
            f'{row["distance_from_town_km"]} km. '
            f'Candidate is unverified; score is not a probability.'
        )

        pending.append(
            FuelStationLocationCandidate(
                fuel_station=station,
                location_provider=PROVIDER,
                external_place_id=osm_id,
                candidate_name=name,
                candidate_address=row["osm_address"].strip(),
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                confidence=float(row["total_score"]),
                candidate_status="review",
                notes=notes,
            )
        )

print("Candidates ready:", len(pending))
print("Unmatched station records:", unmatched)
print("Already existing candidates skipped:", duplicates)

with transaction.atomic():
    created = FuelStationLocationCandidate.objects.bulk_create(
        pending,
        batch_size=1000,
    )

print("\nIMPORT COMPLETE")
print("Candidates imported:", len(created))
print("All imported candidates remain under review.")
print("FuelStation coordinates were not modified.")
