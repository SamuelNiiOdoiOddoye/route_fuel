
import csv
import html
import json
import math
import os
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

# Resolve paths from the Django project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Nationwide OpenStreetMap datasets.
OSM_FILE = PROJECT_ROOT / "data" / "osm" / "us_fuel_features.csv"
PLACES_FILE = PROJECT_ROOT / "data" / "osm" / "us_places.csv"

# Nationwide matching outputs.
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_station_candidates.csv"
MAP_FILE = PROJECT_ROOT / "data" / "osm" / "us_review_map.html"

TOP_CANDIDATES = 5
SEARCH_RADIUS_KM = 30
GRID_SIZE = 0.25

CSV_FIELDS = [
    "station_id",
    "station_name",
    "station_address",
    "station_city",
    "station_state",
    "osm_type",
    "osm_id",
    "osm_name",
    "osm_brand",
    "osm_operator",
    "osm_address",
    "osm_city",
    "latitude",
    "longitude",
    "distance_from_town_km",
    "name_score",
    "address_score",
    "geographic_score",
    "total_score",
    "rank",
    "review_status",
]

# Convert full state names to abbreviations when OSM supplies full names.
STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ",
    "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL",
    "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA",
    "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND",
    "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}


def normalize(value):
    """Normalize text for comparison."""
    value = (value or "").lower().replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def normalize_state(value):
    """Normalize a state name or abbreviation."""
    value = normalize(value)
    return STATE_NAMES.get(value, value.upper() if len(value) == 2 else value)


def similarity(first, second):
    """Return a text similarity score between zero and one."""
    first = normalize(first)
    second = normalize(second)

    if not first or not second:
        return 0.0

    return SequenceMatcher(None, first, second).ratio()


def distance_km(lat1, lon1, lat2, lon2):
    """Calculate straight-line distance between two coordinates."""
    radius = 6371

    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)

    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad)
        * math.cos(lat2_rad)
        * math.sin(delta_lon / 2) ** 2
    )

    return radius * 2 * math.asin(math.sqrt(a))


def grid_key(latitude, longitude):
    """Assign coordinates to a geographic search grid."""
    return (
        math.floor(latitude / GRID_SIZE),
        math.floor(longitude / GRID_SIZE),
    )


def load_csv(path):
    """Load a CSV file into memory."""
    if not path.exists():
        raise FileNotFoundError(f"Required file not found: {path}")

    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def main():
    print("Loading nationwide OSM fuel features...")
    features = load_csv(OSM_FILE)

    print(f"Fuel features loaded: {len(features)}")
    print("Loading nationwide settlements...")
    places = load_csv(PLACES_FILE)

    print(f"Settlements loaded: {len(places)}")

    # Set up Django so we can read the existing station database.
    sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "route_fuel.settings")

    import django
    django.setup()

    from fuel_optimizer.models import FuelStation

    stations = list(FuelStation.objects.all().order_by("state", "city", "name"))

    print(f"Database stations loaded: {len(stations)}")

    # Index OSM fuel features by geographic grid cell.
    feature_grid = defaultdict(list)
    feature_city_index = defaultdict(list)

    for feature in features:
        latitude = float(feature["latitude"])
        longitude = float(feature["longitude"])

        feature_grid[grid_key(latitude, longitude)].append(feature)

        city = normalize(feature.get("city", ""))
        if city:
            feature_city_index[city].append(feature)

    # Index settlements by normalized city name.
    place_index = defaultdict(list)

    for place in places:
        name = normalize(place.get("name", ""))
        if name:
            place_index[name].append(place)

    results = []
    map_markers = []

    for station_number, station in enumerate(stations, start=1):
        city_key = normalize(station.city)
        station_state = normalize_state(station.state)

        matching_places = place_index.get(city_key, [])

        # Use state information only when the OSM settlement actually
        # provides it. Missing state tags are not treated as proof.
        matching_places = [
            place for place in matching_places
            if not place.get("state")
            or normalize_state(place["state"]) == station_state
        ]

        nearby_features = {}

        # Search around matching settlement reference points.
        for place in matching_places:
            town_lat = float(place["latitude"])
            town_lon = float(place["longitude"])

            center_x, center_y = grid_key(town_lat, town_lon)

            # Search enough cells to cover the radius, including
            # longitude expansion at higher US latitudes.
            for x_offset in range(-2, 3):
                for y_offset in range(-4, 5):
                    cell = (
                        center_x + x_offset,
                        center_y + y_offset,
                    )

                    for feature in feature_grid.get(cell, []):
                        latitude = float(feature["latitude"])
                        longitude = float(feature["longitude"])

                        distance = distance_km(
                            town_lat,
                            town_lon,
                            latitude,
                            longitude,
                        )

                        if distance > SEARCH_RADIUS_KM:
                            continue

                        key = (
                            feature["osm_type"],
                            feature["osm_id"],
                        )

                        # Keep the closest matching settlement reference.
                        if (
                            key not in nearby_features
                            or distance < nearby_features[key][1]
                        ):
                            nearby_features[key] = (feature, distance)

        candidates = []

        for feature, distance in nearby_features.values():
            name_score = max(
                similarity(station.name, feature.get(field, ""))
                for field in ("name", "brand", "operator")
            )

            address_score = similarity(
                station.address,
                feature.get("address", ""),
            )

            geographic_score = max(
                0.0,
                1.0 - distance / SEARCH_RADIUS_KM,
            )

            total_score = (
                name_score * 0.60
                + address_score * 0.10
                + geographic_score * 0.30
            )

            candidates.append({
                "station_id": station.station_id,
                "station_name": station.name,
                "station_address": station.address,
                "station_city": station.city,
                "station_state": station.state,
                "osm_type": feature["osm_type"],
                "osm_id": feature["osm_id"],
                "osm_name": feature.get("name", ""),
                "osm_brand": feature.get("brand", ""),
                "osm_operator": feature.get("operator", ""),
                "osm_address": feature.get("address", ""),
                "osm_city": feature.get("city", ""),
                "latitude": feature["latitude"],
                "longitude": feature["longitude"],
                "distance_from_town_km": round(distance, 2),
                "name_score": round(name_score, 4),
                "address_score": round(address_score, 4),
                "geographic_score": round(geographic_score, 4),
                "total_score": round(total_score, 4),
            })

        # Fallback: use OSM city tags if no settlement reference
        # was available. These candidates have no town-distance score.
        if not candidates and city_key:
            for feature in feature_city_index.get(city_key, []):
                name_score = max(
                    similarity(station.name, feature.get(field, ""))
                    for field in ("name", "brand", "operator")
                )

                address_score = similarity(
                    station.address,
                    feature.get("address", ""),
                )

                total_score = (
                    name_score * 0.80
                    + address_score * 0.20
                )

                candidates.append({
                    "station_id": station.station_id,
                    "station_name": station.name,
                    "station_address": station.address,
                    "station_city": station.city,
                    "station_state": station.state,
                    "osm_type": feature["osm_type"],
                    "osm_id": feature["osm_id"],
                    "osm_name": feature.get("name", ""),
                    "osm_brand": feature.get("brand", ""),
                    "osm_operator": feature.get("operator", ""),
                    "osm_address": feature.get("address", ""),
                    "osm_city": feature.get("city", ""),
                    "latitude": feature["latitude"],
                    "longitude": feature["longitude"],
                    "distance_from_town_km": "",
                    "name_score": round(name_score, 4),
                    "address_score": round(address_score, 4),
                    "geographic_score": "",
                    "total_score": round(total_score, 4),
                })

        candidates.sort(
            key=lambda item: item["total_score"],
            reverse=True,
        )

        for rank, candidate in enumerate(
            candidates[:TOP_CANDIDATES],
            start=1,
        ):
            candidate["rank"] = rank
            candidate["review_status"] = "REVIEW_REQUIRED"
            results.append(candidate)

            # Keep only the highest-ranked candidate per station
            # on the map to make the nationwide map easier to use.
            if rank == 1:
                popup = (
                    f"<b>{html.escape(str(station.name))}</b><br>"
                    f"{html.escape(str(station.city))}, "
                    f"{html.escape(str(station.state))}<br>"
                    f"OSM: {html.escape(str(candidate['osm_name'] or candidate['osm_brand'] or 'Unnamed'))}<br>"
                    f"OSM ID: {candidate['osm_type']}/{candidate['osm_id']}<br>"
                    f"Score: {candidate['total_score']}<br>"
                    f"<a target='_blank' href='https://www.openstreetmap.org/"
                    f"{candidate['osm_type']}/{candidate['osm_id']}'>"
                    f"Open OSM feature</a>"
                )

                map_markers.append({
                    "lat": float(candidate["latitude"]),
                    "lon": float(candidate["longitude"]),
                    "popup": popup,
                })

        if station_number % 500 == 0:
            print(f"Processed {station_number}/{len(stations)} stations...")

    # Write all candidate records, including an empty result set safely.
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_FILE.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(results)

    # Prepare marker data safely for JavaScript.
    marker_json = json.dumps(map_markers).replace("</", "<\\/")

    map_html = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>US Fuel Station Candidate Review</title>
<link rel="stylesheet"
 href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
html,body,#map{height:100%;margin:0}
#info{
 position:absolute;top:10px;left:55px;z-index:1000;
 background:white;padding:12px;border-radius:6px;
 font:14px Arial;box-shadow:0 1px 5px #888
}
</style>
</head>
<body>
<div id="info">
<b>US Fuel Station Candidate Review</b><br>
One highest-ranked candidate per station.<br>
All candidates require verification.
</div>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const map = L.map('map').setView([39.5,-98.35], 4);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{
 attribution:'&copy; OpenStreetMap contributors'
}).addTo(map);

const markers = """ + marker_json + """;

markers.forEach(item => {
 L.marker([item.lat,item.lon])
  .bindPopup(item.popup)
  .addTo(map);
});
</script>
</body>
</html>"""

    MAP_FILE.write_text(map_html, encoding="utf-8")

    stations_with_candidates = len({
        item["station_id"] for item in results
    })

    print("\nNationwide matching complete.")
    print(f"Stations processed: {len(stations)}")
    print(f"Stations with candidates: {stations_with_candidates}")
    print(f"Stations without candidates: {len(stations) - stations_with_candidates}")
    print(f"Candidate records: {len(results)}")
    print(f"Map markers: {len(map_markers)}")
    print(f"CSV: {OUTPUT_FILE}")
    print(f"Interactive map: {MAP_FILE}")
    print("All candidates remain unverified.")
    print("No database coordinates were changed.")


if __name__ == "__main__":
    main()
