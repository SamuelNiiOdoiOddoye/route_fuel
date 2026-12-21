
import csv
from pathlib import Path
from collections import Counter

import osmium


# Resolve paths from the Django project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Input: downloaded Oklahoma OpenStreetMap extract.
PBF_FILE = PROJECT_ROOT / "data" / "osm" / "us-latest.osm.pbf"

# Output: extracted fuel station features.
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_fuel_features.csv"


# These are the fields we want to retain from OpenStreetMap.
CSV_FIELDS = [
    "osm_type",
    "osm_id",
    "name",
    "brand",
    "operator",
    "amenity",
    "shop",
    "address",
    "city",
    "state",
    "postcode",
    "latitude",
    "longitude",
    "coordinate_method",
    "all_tags",
]


class FuelStationHandler(osmium.SimpleHandler):
    """Extract mapped fuel stations from OSM nodes and ways."""

    def __init__(self):
        super().__init__()
        self.features = []
        self.counts = Counter()

    def is_fuel_station(self, tags):
        """Identify OSM objects tagged as fuel stations."""
        return (
            tags.get("amenity") == "fuel"
            or tags.get("shop") == "fuel"
        )

    def build_record(self, osm_type, osm_id, tags, latitude, longitude, method):
        """Convert an OSM object into a consistent CSV record."""
        return {
            "osm_type": osm_type,
            "osm_id": osm_id,
            "name": tags.get("name", ""),
            "brand": tags.get("brand", ""),
            "operator": tags.get("operator", ""),
            "amenity": tags.get("amenity", ""),
            "shop": tags.get("shop", ""),
            "address": tags.get("addr:street", ""),
            "city": tags.get("addr:city", ""),
            "state": tags.get("addr:state", ""),
            "postcode": tags.get("addr:postcode", ""),
            "latitude": latitude,
            "longitude": longitude,
            "coordinate_method": method,
            "all_tags": dict(tags),
        }

    def node(self, node):
        """Extract fuel stations mapped as individual OSM points."""
        if not self.is_fuel_station(node.tags):
            return

        # Ignore nodes without valid geographic coordinates.
        if not node.location.valid():
            self.counts["nodes_without_coordinates"] += 1
            return

        self.features.append(
            self.build_record(
                osm_type="node",
                osm_id=node.id,
                tags=node.tags,
                latitude=node.location.lat,
                longitude=node.location.lon,
                method="exact_osm_node",
            )
        )

        self.counts["nodes"] += 1

    def way(self, way):
        """Extract fuel stations mapped as OSM areas or lines."""
        if not self.is_fuel_station(way.tags):
            return

        # Collect valid coordinates from the way's constituent nodes.
        coordinates = []

        for node in way.nodes:
            if node.location.valid():
                coordinates.append(
                    (node.location.lat, node.location.lon)
                )

        if not coordinates:
            self.counts["ways_without_coordinates"] += 1
            return

        # Use the mean of the vertices as a representative location.
        # This is approximate, not a true polygon centroid.
        latitude = sum(point[0] for point in coordinates) / len(coordinates)
        longitude = sum(point[1] for point in coordinates) / len(coordinates)

        self.features.append(
            self.build_record(
                osm_type="way",
                osm_id=way.id,
                tags=way.tags,
                latitude=latitude,
                longitude=longitude,
                method="mean_of_way_vertices_approximate",
            )
        )

        self.counts["ways"] += 1


def main():
    """Read the PBF extract and save all discovered fuel features."""

    if not PBF_FILE.exists():
        raise FileNotFoundError(f"OSM extract not found: {PBF_FILE}")

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    handler = FuelStationHandler()

    print(f"Reading OSM data: {PBF_FILE}")
    print("This may take a few minutes...")

    # Enable node-location lookup so way geometries have coordinates.
    # The sparse file array index avoids keeping the entire location
    # index in ordinary Python memory.
    handler.apply_file(
        str(PBF_FILE),
        locations=True,
        idx="sparse_file_array",
    )

    # Write extracted features to CSV for later comparison with Django.
    with OUTPUT_FILE.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
        writer.writeheader()

        for feature in handler.features:
            writer.writerow(feature)

    print("\nExtraction complete.")
    print(f"Output file: {OUTPUT_FILE}")
    print(f"Total extracted features: {len(handler.features)}")
    print(f"Node features: {handler.counts['nodes']}")
    print(f"Way features: {handler.counts['ways']}")
    print(
        "Nodes without coordinates:",
        handler.counts["nodes_without_coordinates"],
    )
    print(
        "Ways without coordinates:",
        handler.counts["ways_without_coordinates"],
    )


if __name__ == "__main__":
    main()

