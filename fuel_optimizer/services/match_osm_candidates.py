
"""
Generate improved OpenStreetMap fuel-station location candidates.

Important safeguards:
- Fuel prices are never read or modified by this script.
- Existing candidate CSV files are never overwritten.
- OSM features with contradictory state information are rejected.
- One OSM feature can be assigned to only one dataset station.
- Strong-looking matches still require manual verification.
"""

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


# ---------------------------------------------------------------------
# Project paths and matching configuration
# ---------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

OSM_FILE = PROJECT_ROOT / "data" / "osm" / "us_fuel_features.csv"
PLACES_FILE = PROJECT_ROOT / "data" / "osm" / "us_places.csv"

# Separate version-two outputs. Existing files remain untouched.
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_station_candidates_v2.csv"
MAP_FILE = PROJECT_ROOT / "data" / "osm" / "us_review_map_v2.html"

TOP_CANDIDATES = 5
SEARCH_RADIUS_KM = 30
GRID_SIZE = 0.25

# These are ranking thresholds, not probabilities.
STRONG_NAME_THRESHOLD = 0.85
SUPPORTING_NAME_THRESHOLD = 0.70
SUPPORTING_ADDRESS_THRESHOLD = 0.35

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
    "osm_state",
    "osm_postcode",
    "coordinate_method",
    "latitude",
    "longitude",
    "distance_from_town_km",
    "name_score",
    "address_score",
    "city_score",
    "geographic_score",
    "total_score",
    "match_classification",
    "match_evidence",
    "rank",
    "review_status",
]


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


# ---------------------------------------------------------------------
# Text normalization and comparison
# ---------------------------------------------------------------------

def normalize(value):
    """Normalize text for reliable comparison."""
    value = str(value or "").lower().replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def normalize_state(value):
    """Convert full US state names to their two-letter codes."""
    normalized = normalize(value)

    return STATE_NAMES.get(
        normalized,
        normalized.upper() if len(normalized) == 2 else normalized,
    )


def similarity(first, second):
    """Compare two text values using sequence similarity."""
    first = normalize(first)
    second = normalize(second)

    if not first or not second:
        return 0.0

    return SequenceMatcher(None, first, second).ratio()


def address_similarity(first, second):
    """
    Compare address text while also checking shared road identifiers.

    This helps compare highway-oriented dataset addresses with
    differently formatted OSM street addresses.
    """
    first_normalized = normalize(first)
    second_normalized = normalize(second)

    if not first_normalized or not second_normalized:
        return 0.0

    sequence_score = SequenceMatcher(
        None,
        first_normalized,
        second_normalized,
    ).ratio()

    first_tokens = set(first_normalized.split())
    second_tokens = set(second_normalized.split())

    union = first_tokens | second_tokens
    token_score = (
        len(first_tokens & second_tokens) / len(union)
        if union
        else 0.0
    )

    # Preserve road identifiers such as I-44, US-69 and SR-85.
    route_pattern = re.compile(
        r"\b(?:i|us|sr|state route|highway|hwy|cr|county road)\s*\d+[a-z]?\b"
    )

    first_routes = set(route_pattern.findall(first_normalized))
    second_routes = set(route_pattern.findall(second_normalized))

    route_score = 0.0

    if first_routes and second_routes:
        route_score = (
            len(first_routes & second_routes)
            / len(first_routes | second_routes)
        )

    return max(
        sequence_score,
        token_score,
        route_score,
    )


def grid_key(latitude, longitude):
    """Return the geographic grid cell containing a coordinate."""
    return (
        math.floor(latitude / GRID_SIZE),
        math.floor(longitude / GRID_SIZE),
    )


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


def load_csv(path):
    """Load a CSV file and fail clearly if it is missing."""
    if not path.exists():
        raise FileNotFoundError(f"Required file not found: {path}")

    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


# ---------------------------------------------------------------------
# Candidate scoring
# ---------------------------------------------------------------------

def score_candidate(station, feature, distance):
    """
    Calculate a transparent heuristic ranking score.

    A score is NOT a probability of a correct match.
    """

    station_state = normalize_state(station.state)
    feature_state = normalize_state(feature.get("state", ""))

    # Contradictory state information is a hard rejection.
    if feature_state and feature_state != station_state:
        return None

    station_city = normalize(station.city)
    feature_city = normalize(feature.get("city", ""))

    # Compare the station name against available OSM identity fields.
    name_score = max(
        similarity(station.name, feature.get(field, ""))
        for field in ("name", "brand", "operator")
    )

    address_score = address_similarity(
        station.address,
        feature.get("address", ""),
    )

    city_score = 0.0

    if station_city and feature_city:
        city_score = (
            1.0 if station_city == feature_city
            else similarity(station_city, feature_city)
        )

    geographic_score = max(
        0.0,
        1.0 - distance / SEARCH_RADIUS_KM,
    )

    # City and address are useful supporting evidence.
    # Distance is deliberately given a smaller contribution.
    total_score = (
        name_score * 0.45
        + address_score * 0.25
        + city_score * 0.20
        + geographic_score * 0.10
    )

    evidence = []

    if name_score >= STRONG_NAME_THRESHOLD:
        evidence.append("strong_name_similarity")
    elif name_score >= SUPPORTING_NAME_THRESHOLD:
        evidence.append("partial_name_similarity")

    if address_score >= SUPPORTING_ADDRESS_THRESHOLD:
        evidence.append("address_similarity")

    if city_score == 1.0:
        evidence.append("exact_city_match")
    elif city_score > 0:
        evidence.append("partial_city_similarity")

    if feature_state:
        evidence.append("state_matches")
    else:
        evidence.append("osm_state_missing")

    if feature.get("postcode"):
        evidence.append("osm_postcode_available")

    if feature.get("coordinate_method") == "exact_osm_node":
        evidence.append("exact_osm_node_coordinates")

    # A classification is a review priority, never an approval.
    if (
        name_score >= STRONG_NAME_THRESHOLD
        and city_score == 1.0
        and feature_state == station_state
    ):
        classification = "STRONG_CANDIDATE"

    elif (
        name_score >= SUPPORTING_NAME_THRESHOLD
        and address_score >= SUPPORTING_ADDRESS_THRESHOLD
        and city_score >= 0.8
    ):
        classification = "REVIEW_REQUIRED"

    else:
        classification = "WEAK_CANDIDATE"

    return {
        "name_score": round(name_score, 4),
        "address_score": round(address_score, 4),
        "city_score": round(city_score, 4),
        "geographic_score": round(geographic_score, 4),
        "total_score": round(total_score, 4),
        "match_classification": classification,
        "match_evidence": ";".join(evidence),
    }


# ---------------------------------------------------------------------
# Candidate generation
# ---------------------------------------------------------------------

def main():
    print("Loading nationwide OSM fuel features...")
    features = load_csv(OSM_FILE)

    print("Fuel features loaded:", len(features))

    print("Loading nationwide settlement references...")
    places = load_csv(PLACES_FILE)

    print("Settlements loaded:", len(places))

    # Initialize Django to read the assessment station records.
    sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE",
        "route_fuel.settings",
    )

    import django
    django.setup()

    from fuel_optimizer.models import FuelStation

    stations = list(
        FuelStation.objects.all().order_by(
            "state",
            "city",
            "name",
        )
    )

    print("Database stations loaded:", len(stations))

    # Index fuel features by geographic grid and normalized city.
    feature_grid = defaultdict(list)
    feature_city_index = defaultdict(list)

    for feature in features:
        try:
            latitude = float(feature["latitude"])
            longitude = float(feature["longitude"])

            if not (
                -90 <= latitude <= 90
                and -180 <= longitude <= 180
            ):
                continue

            feature_grid[
                grid_key(latitude, longitude)
            ].append(feature)

            city = normalize(feature.get("city", ""))

            if city:
                feature_city_index[city].append(feature)

        except (TypeError, ValueError, KeyError):
            continue

    # Index settlements by city and compatible state.
    place_index = defaultdict(list)

    for place in places:
        city = normalize(place.get("name", ""))

        if city:
            place_index[city].append(place)

    # Store all possible station-to-OSM matches before assigning
    # an OSM feature to a single assessment station.
    all_matches = []

    rejected_state_count = 0

    for station_number, station in enumerate(stations, start=1):
        city_key = normalize(station.city)
        station_state = normalize_state(station.state)

        matching_places = [
            place
            for place in place_index.get(city_key, [])
            if (
                not place.get("state")
                or normalize_state(place["state"]) == station_state
            )
        ]

        nearby_features = {}

        # Search around matching settlement reference points.
        for place in matching_places:
            town_lat = float(place["latitude"])
            town_lon = float(place["longitude"])

            center_x, center_y = grid_key(
                town_lat,
                town_lon,
            )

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

                        if (
                            key not in nearby_features
                            or distance < nearby_features[key][1]
                        ):
                            nearby_features[key] = (
                                feature,
                                distance,
                            )

        # Include OSM features tagged with the same city.
        # State contradictions are still rejected during scoring.
        for feature in feature_city_index.get(city_key, []):
            key = (
                feature["osm_type"],
                feature["osm_id"],
            )

            if key not in nearby_features:
                nearby_features[key] = (feature, None)

        for feature, distance in nearby_features.values():
            feature_state = normalize_state(
                feature.get("state", "")
            )

            if feature_state and feature_state != station_state:
                rejected_state_count += 1
                continue

            # A feature without a settlement-distance measurement
            # receives a neutral geographic contribution.
            if distance is None:
                distance_for_score = SEARCH_RADIUS_KM
                distance_display = ""
            else:
                distance_for_score = distance
                distance_display = round(distance, 2)

            scores = score_candidate(
                station,
                feature,
                distance_for_score,
            )

            if scores is None:
                rejected_state_count += 1
                continue

            candidate = {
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
                "osm_state": feature.get("state", ""),
                "osm_postcode": feature.get("postcode", ""),
                "coordinate_method": feature.get(
                    "coordinate_method",
                    "",
                ),
                "latitude": feature["latitude"],
                "longitude": feature["longitude"],
                "distance_from_town_km": distance_display,
                **scores,
            }

            all_matches.append(candidate)

        if station_number % 500 == 0:
            print(
                f"Processed {station_number}/{len(stations)} "
                "stations..."
            )

    print("\nCandidate pairs generated:", len(all_matches))
    print("Contradictory-state pairs rejected:", rejected_state_count)

    # -----------------------------------------------------------------
    # Prevent one OSM feature from being assigned to multiple
    # assessment station records.
    # -----------------------------------------------------------------

    all_matches.sort(
        key=lambda item: item["total_score"],
        reverse=True,
    )

    assigned_osm_features = set()
    assigned_matches = []

    for candidate in all_matches:
        osm_key = (
            candidate["osm_type"],
            candidate["osm_id"],
        )

        if osm_key in assigned_osm_features:
            continue

        assigned_osm_features.add(osm_key)
        assigned_matches.append(candidate)

    print(
        "Unique OSM feature assignments:",
        len(assigned_matches),
    )

    # Group the uniquely assigned candidates by assessment station.
    station_matches = defaultdict(list)

    for candidate in assigned_matches:
        station_matches[candidate["station_id"]].append(candidate)

    results = []
    map_markers = []

    for station in stations:
        candidates = station_matches.get(
            station.station_id,
            [],
        )

        candidates.sort(
            key=lambda item: item["total_score"],
            reverse=True,
        )

        for rank, candidate in enumerate(
            candidates[:TOP_CANDIDATES],
            start=1,
        ):
            candidate["rank"] = rank

            # No candidate is approved automatically.
            candidate["review_status"] = "REVIEW_REQUIRED"

            results.append(candidate)

            if rank == 1:
                popup = (
                    f"<b>{html.escape(str(station.name))}</b><br>"
                    f"{html.escape(str(station.city))}, "
                    f"{html.escape(str(station.state))}<br>"
                    f"OSM: {html.escape(str(candidate['osm_name'] or candidate['osm_brand'] or 'Unnamed'))}<br>"
                    f"OSM ID: {candidate['osm_type']}/{candidate['osm_id']}<br>"
                    f"Classification: {candidate['match_classification']}<br>"
                    f"Heuristic score: {candidate['total_score']}<br>"
                    f"Evidence: {html.escape(candidate['match_evidence'])}<br>"
                    f"<a target='_blank' href='https://www.openstreetmap.org/"
                    f"{candidate['osm_type']}/{candidate['osm_id']}'>"
                    f"Open OSM feature</a>"
                )

                map_markers.append({
                    "lat": float(candidate["latitude"]),
                    "lon": float(candidate["longitude"]),
                    "popup": popup,
                })

    # -----------------------------------------------------------------
    # Write a new CSV without changing the original candidate file.
    # -----------------------------------------------------------------

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with OUTPUT_FILE.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=CSV_FIELDS,
        )

        writer.writeheader()
        writer.writerows(results)

    # -----------------------------------------------------------------
    # Generate an interactive review map.
    # -----------------------------------------------------------------

    marker_json = json.dumps(map_markers).replace(
        "</",
        "<\\/",
    )

    map_html = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>US Fuel Station Candidate Review V2</title>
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
<b>US Fuel Station Candidate Review V2</b><br>
Unique OSM assignments only.<br>
All locations require manual verification.<br>
Scores are ranking values, not probabilities.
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

    MAP_FILE.write_text(
        map_html,
        encoding="utf-8",
    )

    stations_with_candidates = len(station_matches)

    classifications = defaultdict(int)

    for candidate in results:
        classifications[
            candidate["match_classification"]
        ] += 1

    print("\nMATCHING V2 COMPLETE")
    print("Stations processed:", len(stations))
    print("Stations with candidates:", stations_with_candidates)
    print(
        "Stations without candidates:",
        len(stations) - stations_with_candidates,
    )
    print("Candidate records:", len(results))
    print("Map markers:", len(map_markers))
    print("Classification counts:", dict(classifications))
    print("CSV:", OUTPUT_FILE)
    print("Interactive map:", MAP_FILE)
    print("\nAll candidates remain unverified.")
    print("No database coordinates or fuel prices were changed.")
    print("The original candidate CSV was not overwritten.")


if __name__ == "__main__":
    main()
