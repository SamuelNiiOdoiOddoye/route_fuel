
import csv
from pathlib import Path

import osmium


# Resolve paths from the Django project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Nationwide United States OpenStreetMap extract.
PBF_FILE = PROJECT_ROOT / "data" / "osm" / "us-latest.osm.pbf"

# Nationwide settlement output.
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_places.csv"

# Settlement types useful for locating fuel stations.
PLACE_TYPES = {"city", "town", "village", "hamlet"}


class SettlementHandler(osmium.SimpleHandler):
    """Extract named settlements from the nationwide OSM dataset."""

    def __init__(self):
        super().__init__()
        self.places = []

    def node(self, node):
        tags = node.tags

        place_type = tags.get("place", "")
        if place_type not in PLACE_TYPES:
            return

        name = tags.get("name") or tags.get("name:en", "")

        if not name or not node.location.valid():
            return

        self.places.append({
            "osm_id": node.id,
            "name": name,
            "place_type": place_type,
            "latitude": node.location.lat,
            "longitude": node.location.lon,
            "state": (
                tags.get("addr:state")
                or tags.get("is_in:state")
                or ""
            ),
        })


def main():
    """Extract nationwide settlements and save them to CSV."""

    if not PBF_FILE.exists():
        raise FileNotFoundError(f"OSM extract not found: {PBF_FILE}")

    handler = SettlementHandler()

    print(f"Reading OSM data: {PBF_FILE}")
    print("Extracting nationwide settlements...")

    # Only nodes are needed, so no way-location index is necessary.
    handler.apply_file(str(PBF_FILE))

    # Deduplicate by OSM node ID.
    unique_places = {
        place["osm_id"]: place
        for place in handler.places
    }

    places = list(unique_places.values())

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    fields = [
        "osm_id",
        "name",
        "place_type",
        "latitude",
        "longitude",
        "state",
    ]

    with OUTPUT_FILE.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(places)

    print("\nSettlement extraction complete.")
    print(f"Settlements found: {len(places)}")
    print(f"Output: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
