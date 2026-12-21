"""Extract named settlements from the nationwide OSM PBF file."""

import csv
from pathlib import Path

import osmium


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PBF_FILE = PROJECT_ROOT / "data" / "osm" / "us-latest.osm.pbf"
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_places.csv"
PLACE_TYPES = {"city", "town", "village", "hamlet"}


class SettlementHandler(osmium.SimpleHandler):
    """Collect named settlement nodes with valid coordinates."""

    def __init__(self):
        super().__init__()
        self.places = []

    def node(self, node):
        """Add a node when it represents a named settlement."""
        tags = node.tags
        place_type = tags.get("place", "")
        if place_type not in PLACE_TYPES or not node.location.valid():
            return

        name = tags.get("name") or tags.get("name:en", "")
        if not name:
            return

        self.places.append(
            {
                "osm_id": node.id,
                "name": name,
                "place_type": place_type,
                "latitude": node.location.lat,
                "longitude": node.location.lon,
                "state": tags.get("addr:state") or tags.get("is_in:state", ""),
            }
        )


def main() -> None:
    """Extract, deduplicate, and save settlement nodes."""
    if not PBF_FILE.exists():
        raise FileNotFoundError(f"OSM extract not found: {PBF_FILE}")

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = SettlementHandler()

    print(f"Reading OSM data: {PBF_FILE}")
    print("Extracting nationwide settlements...")
    handler.apply_file(str(PBF_FILE))

    # OSM node IDs are unique, so use them to remove duplicate rows.
    unique_places = {place["osm_id"]: place for place in handler.places}
    places = list(unique_places.values())

    fields = [
        "osm_id",
        "name",
        "place_type",
        "latitude",
        "longitude",
        "state",
    ]
    with OUTPUT_FILE.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(places)

    print("Settlement extraction complete.")
    print(f"Settlements found: {len(places)}")
    print(f"Output: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
