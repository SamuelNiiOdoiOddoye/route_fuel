"""Extract fuel-tagged nodes and ways from the nationwide OSM PBF file.

OSM ways are represented by the mean of their valid vertices. This provides
a practical route-planning point, but it is not a true polygon centroid.
"""

import csv
from collections import Counter
from pathlib import Path

import osmium


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PBF_FILE = PROJECT_ROOT / "data" / "osm" / "us-latest.osm.pbf"
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_fuel_features.csv"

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
    """Collect OSM fuel features with usable geographic coordinates."""

    def __init__(self):
        super().__init__()
        self.features = []
        self.counts = Counter()

    @staticmethod
    def is_fuel_station(tags) -> bool:
        """Return whether an OSM object is tagged as a fuel station."""
        return tags.get("amenity") == "fuel" or tags.get("shop") == "fuel"

    @staticmethod
    def build_record(osm_type, osm_id, tags, latitude, longitude, method):
        """Normalize node and way attributes into the output CSV schema."""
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
        """Extract a fuel station mapped as an individual OSM point."""
        if not self.is_fuel_station(node.tags):
            return

        if not node.location.valid():
            self.counts["nodes_without_coordinates"] += 1
            return

        self.features.append(
            self.build_record(
                "node",
                node.id,
                node.tags,
                node.location.lat,
                node.location.lon,
                "exact_osm_node",
            )
        )
        self.counts["nodes"] += 1

    def way(self, way):
        """Extract a fuel station mapped as an OSM line or area."""
        if not self.is_fuel_station(way.tags):
            return

        coordinates = [
            (node.location.lat, node.location.lon)
            for node in way.nodes
            if node.location.valid()
        ]
        if not coordinates:
            self.counts["ways_without_coordinates"] += 1
            return

        latitude = sum(point[0] for point in coordinates) / len(coordinates)
        longitude = sum(point[1] for point in coordinates) / len(coordinates)

        self.features.append(
            self.build_record(
                "way",
                way.id,
                way.tags,
                latitude,
                longitude,
                "mean_of_way_vertices_approximate",
            )
        )
        self.counts["ways"] += 1


def main() -> None:
    """Parse the PBF extract and write normalized fuel features to CSV."""
    if not PBF_FILE.exists():
        raise FileNotFoundError(f"OSM extract not found: {PBF_FILE}")

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = FuelStationHandler()

    print(f"Reading OSM data: {PBF_FILE}")
    print("This may take several minutes for the nationwide extract.")

    # The sparse node-location index supplies way coordinates without
    # retaining the entire location index in ordinary Python memory.
    handler.apply_file(
        str(PBF_FILE),
        locations=True,
        idx="sparse_file_array",
    )

    with OUTPUT_FILE.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(handler.features)

    print("OSM fuel extraction complete.")
    print(f"Output: {OUTPUT_FILE}")
    print(f"Total features: {len(handler.features)}")
    print(f"Nodes: {handler.counts['nodes']}")
    print(f"Ways: {handler.counts['ways']}")
    print(f"Nodes without coordinates: {handler.counts['nodes_without_coordinates']}")
    print(f"Ways without coordinates: {handler.counts['ways_without_coordinates']}")


if __name__ == "__main__":
    main()
