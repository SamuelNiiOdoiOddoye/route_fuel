
"""
Build an interactive confidence map from existing OSM candidates.

This script does not perform matching, access the database,
change station coordinates, or modify fuel prices.

It plots the highest-ranked candidate for each assessment station.
Confidence colours are heuristic review levels, not probabilities.
"""

import csv
import html
import json
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]

INPUT_FILE = (
    PROJECT_ROOT
    / "data"
    / "osm"
    / "us_station_candidates_v2_confidence.csv"
)

OUTPUT_FILE = (
    PROJECT_ROOT
    / "data"
    / "osm"
    / "us_review_map_confidence.html"
)

COLORS = {
    "HIGH": "#16a34a",
    "MEDIUM": "#d97706",
    "LOW": "#dc2626",
}


def escape(value):
    """Safely escape values displayed in map popups."""
    return html.escape(str(value or "Not available"))


def load_best_candidates():
    """Load only the best-ranked candidate for each station."""
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Confidence CSV not found: {INPUT_FILE}"
        )

    best_candidates = {}

    with INPUT_FILE.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        reader = csv.DictReader(file)

        required_fields = {
            "station_id",
            "station_name",
            "station_city",
            "station_state",
            "osm_type",
            "osm_id",
            "osm_name",
            "latitude",
            "longitude",
            "match_confidence",
            "confidence_reason",
            "coordinate_precision",
            "rank",
        }

        missing = required_fields - set(reader.fieldnames or [])

        if missing:
            raise ValueError(
                "Confidence CSV is missing columns: "
                + ", ".join(sorted(missing))
            )

        for row in reader:
            if row["rank"].strip() != "1":
                continue

            station_id = row["station_id"]

            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
            except (TypeError, ValueError):
                continue

            if not (
                -90 <= latitude <= 90
                and -180 <= longitude <= 180
            ):
                continue

            confidence = row["match_confidence"].upper()

            if confidence not in COLORS:
                confidence = "LOW"

            row["latitude"] = latitude
            row["longitude"] = longitude
            row["match_confidence"] = confidence

            best_candidates[station_id] = row

    return list(best_candidates.values())


def create_popup(row):
    """Build the information shown when a map marker is clicked."""
    station_name = escape(row["station_name"])
    city = escape(row["station_city"])
    state = escape(row["station_state"])
    osm_name = escape(row["osm_name"])
    station_id = escape(row["station_id"])
    osm_type = escape(row["osm_type"])
    osm_id = escape(row["osm_id"])
    confidence = escape(row["match_confidence"])
    reason = escape(row["confidence_reason"])
    precision = escape(row["coordinate_precision"])

    latitude = row["latitude"]
    longitude = row["longitude"]

    osm_url = (
        f"https://www.openstreetmap.org/"
        f"{row['osm_type']}/{row['osm_id']}"
    )

    return f"""
    <div style="font-family:Arial;min-width:240px">
      <h3 style="margin-bottom:6px">{station_name}</h3>
      <b>Assessment station ID:</b> {station_id}<br>
      <b>Dataset location:</b> {city}, {state}<hr>
      <b>OSM name:</b> {osm_name}<br>
      <b>OSM feature:</b> {osm_type}/{osm_id}<br>
      <b>Confidence:</b>
      <span style="font-weight:bold">{confidence}</span><br>
      <b>Reason:</b> {reason}<br>
      <b>Coordinate precision:</b> {precision}<br>
      <b>Coordinates:</b> {latitude:.6f}, {longitude:.6f}<br><br>
      <a href="{osm_url}" target="_blank">
        Inspect OpenStreetMap feature
      </a>
    </div>
    """


def build_map(rows):
    """Generate a standalone Leaflet map with confidence colours."""
    markers = []

    for row in rows:
        markers.append({
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "color": COLORS[row["match_confidence"]],
            "confidence": row["match_confidence"],
            "popup": create_popup(row),
        })

    marker_json = json.dumps(markers).replace("</", "<\\/")

    map_html = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>US Fuel Station Location Confidence Map</title>

<link
 rel="stylesheet"
 href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
/>

<style>
html, body, #map {
    height: 100%;
    margin: 0;
}

#legend {
    position: absolute;
    top: 12px;
    right: 12px;
    z-index: 1000;
    background: white;
    padding: 14px;
    border-radius: 8px;
    box-shadow: 0 1px 6px #777;
    font: 13px Arial, sans-serif;
    line-height: 1.8;
}

.dot {
    display: inline-block;
    width: 11px;
    height: 11px;
    border-radius: 50%;
    margin-right: 7px;
}

#notice {
    position: absolute;
    bottom: 18px;
    left: 12px;
    z-index: 1000;
    max-width: 310px;
    background: white;
    padding: 10px;
    border-radius: 6px;
    box-shadow: 0 1px 6px #777;
    font: 12px Arial, sans-serif;
}
</style>
</head>

<body>
<div id="map"></div>

<div id="legend">
  <b>Location match confidence</b><br>
  <span class="dot" style="background:#16a34a"></span>High<br>
  <span class="dot" style="background:#d97706"></span>Medium<br>
  <span class="dot" style="background:#dc2626"></span>Low<br>
  <hr>
  <span id="counts"></span>
</div>

<div id="notice">
  These are proposed OSM locations, not verified station locations.
  Confidence describes matching evidence, not a statistical probability.
  Coordinate precision does not prove station identity.
</div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>

<script>
const markers = """ + marker_json + """;

const map = L.map('map').setView([39.5, -98.35], 4);

L.tileLayer(
    'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    {
        attribution: '&copy; OpenStreetMap contributors'
    }
).addTo(map);

const counts = {HIGH: 0, MEDIUM: 0, LOW: 0};
const bounds = [];

markers.forEach(item => {
    counts[item.confidence]++;

    const marker = L.circleMarker(
        [item.latitude, item.longitude],
        {
            radius: 6,
            color: item.color,
            fillColor: item.color,
            fillOpacity: 0.8,
            weight: 1
        }
    );

    marker.bindPopup(item.popup);
    marker.addTo(map);

    bounds.push([item.latitude, item.longitude]);
});

document.getElementById('counts').innerHTML =
    'Stations plotted: ' + markers.length + '<br>' +
    'High: ' + counts.HIGH + '<br>' +
    'Medium: ' + counts.MEDIUM + '<br>' +
    'Low: ' + counts.LOW;

if (bounds.length > 0) {
    map.fitBounds(bounds, {padding: [25, 25]});
}
</script>
</body>
</html>"""

    OUTPUT_FILE.write_text(
        map_html,
        encoding="utf-8",
    )

    return markers


def main():
    print("Loading existing confidence CSV...")
    rows = load_best_candidates()

    print("Best-ranked station candidates:", len(rows))

    counts = Counter(
        row["match_confidence"]
        for row in rows
    )

    markers = build_map(rows)

    print("\nCONFIDENCE MAP COMPLETE")
    print("Stations plotted:", len(markers))
    print("High confidence:", counts["HIGH"])
    print("Medium confidence:", counts["MEDIUM"])
    print("Low confidence:", counts["LOW"])
    print("Map:", OUTPUT_FILE)

    print("\nNo matching was rerun.")
    print("No database records or fuel prices were changed.")


if __name__ == "__main__":
    main()
