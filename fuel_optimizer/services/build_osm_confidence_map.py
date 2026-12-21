"""
Build an interactive map of every OSM fuel-station candidate.

All candidates are plotted at their original OSM coordinates.
No coordinates, station prices, or database records are modified.

The 70% threshold is a heuristic matching-score threshold,
not a statistically calculated probability or confidence interval.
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

MATCH_THRESHOLD_PERCENT = 70.0

COLORS = {
    "ABOVE_THRESHOLD": "#16a34a",
    "BELOW_THRESHOLD": "#ea580c",
}


def escape(value):
    """Escape text before displaying it inside an HTML popup."""
    return html.escape(str(value or "Not available"), quote=True)


def load_candidates():
    """Load every valid candidate without filtering by rank."""
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Confidence CSV not found: {INPUT_FILE}"
        )

    candidates = []

    with INPUT_FILE.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        reader = csv.DictReader(file)

        required_fields = {
            "station_id",
            "station_name",
            "station_address",
            "station_city",
            "station_state",
            "osm_type",
            "osm_id",
            "osm_name",
            "osm_address",
            "latitude",
            "longitude",
            "total_score",
            "geographic_score",
            "name_score",
            "address_score",
            "match_confidence",
            "confidence_reason",
            "coordinate_precision",
            "coordinate_method",
            "rank",
        }

        missing = required_fields - set(reader.fieldnames or [])

        if missing:
            raise ValueError(
                "Confidence CSV is missing columns: "
                + ", ".join(sorted(missing))
            )

        invalid_coordinates = 0
        invalid_scores = 0

        for row in reader:
            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
                score = float(row["total_score"])
            except (TypeError, ValueError):
                invalid_coordinates += 1
                continue

            if not (
                -90 <= latitude <= 90
                and -180 <= longitude <= 180
            ):
                invalid_coordinates += 1
                continue

            if not 0 <= score <= 1:
                invalid_scores += 1
                continue

            # Convert the original heuristic score into a percentage.
            match_score_percent = score * 100

            # Measure the gap to the 70% display threshold.
            # This is a score difference, NOT a coordinate adjustment.
            gap_to_threshold = max(
                0.0,
                MATCH_THRESHOLD_PERCENT - match_score_percent,
            )

            above_threshold = (
                match_score_percent >= MATCH_THRESHOLD_PERCENT
            )

            row["latitude"] = latitude
            row["longitude"] = longitude
            row["match_score_percent"] = match_score_percent
            row["gap_to_threshold"] = gap_to_threshold
            row["above_threshold"] = above_threshold

            # Coordinates are deliberately left unchanged.
            row["coordinate_adjustment_meters"] = 0.0

            candidates.append(row)

    print("Invalid coordinates:", invalid_coordinates)
    print("Invalid matching scores:", invalid_scores)

    return candidates


def create_popup(row):
    """Create the information displayed when a marker is clicked."""

    station_name = escape(row["station_name"])
    station_address = escape(row["station_address"])
    station_city = escape(row["station_city"])
    station_state = escape(row["station_state"])
    station_id = escape(row["station_id"])

    osm_name = escape(row["osm_name"])
    osm_address = escape(row["osm_address"])
    osm_type = escape(row["osm_type"])
    osm_id = escape(row["osm_id"])

    confidence = escape(row["match_confidence"])
    reason = escape(row["confidence_reason"])
    precision = escape(row["coordinate_precision"])
    method = escape(row["coordinate_method"])

    latitude = row["latitude"]
    longitude = row["longitude"]

    score = row["match_score_percent"]
    gap = row["gap_to_threshold"]

    if row["above_threshold"]:
        classification = "AT OR ABOVE 70% THRESHOLD"
        score_explanation = (
            "This candidate meets the selected matching-score threshold."
        )
    else:
        classification = "BELOW 70% THRESHOLD"
        score_explanation = (
            f"{gap:.2f} percentage points below the 70% threshold."
        )

    osm_url = (
        "https://www.openstreetmap.org/"
        f"{row['osm_type']}/{row['osm_id']}"
    )

    return f"""
    <div style="font-family:Arial,sans-serif;min-width:260px">
        <h3>{station_name}</h3>

        <b>Assessment station ID:</b> {station_id}<br>
        <b>Dataset address:</b> {station_address}<br>
        <b>Dataset city:</b> {station_city}, {station_state}

        <hr>

        <b>OSM name:</b> {osm_name}<br>
        <b>OSM address:</b> {osm_address}<br>
        <b>OSM feature:</b> {osm_type}/{osm_id}<br>

        <hr>

        <b>Matching score:</b>
        <span style="font-size:17px;font-weight:bold">
            {score:.2f}%
        </span>
        <br>

        <b>Classification:</b> {classification}<br>
        <b>Distance below threshold:</b> {score_explanation}<br>
        <b>Original confidence category:</b> {confidence}<br>
        <b>Matching reason:</b> {reason}<br>

        <hr>

        <b>Original OSM coordinates:</b><br>
        Latitude: {latitude:.8f}<br>
        Longitude: {longitude:.8f}<br>

        <b>Coordinate method:</b> {method}<br>
        <b>Coordinate precision:</b> {precision}<br>

        <hr>

        <b>Coordinate adjustment:</b> 0 metres<br>
        <b>Coordinates changed:</b> No<br>

        <a href="{osm_url}" target="_blank" rel="noopener">
            Inspect this OpenStreetMap feature
        </a>
    </div>
    """


def build_map(candidates):
    """Generate a standalone interactive Leaflet map."""

    markers = []

    for row in candidates:
        above_threshold = row["above_threshold"]

        markers.append({
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "color": (
                COLORS["ABOVE_THRESHOLD"]
                if above_threshold
                else COLORS["BELOW_THRESHOLD"]
            ),
            "above_threshold": above_threshold,
            "score": round(row["match_score_percent"], 2),
            "gap": round(row["gap_to_threshold"], 2),
            "popup": create_popup(row),
        })

    marker_json = json.dumps(
        markers,
        ensure_ascii=False,
    ).replace("</", "<\\/")

    map_html = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">

<title>US Fuel Station OSM Candidate Map</title>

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
    max-width: 250px;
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
    max-width: 340px;
    background: white;
    padding: 12px;
    border-radius: 6px;
    box-shadow: 0 1px 6px #777;
    font: 12px Arial, sans-serif;
    line-height: 1.5;
}
</style>
</head>

<body>

<div id="map"></div>

<div id="legend">
    <b>OSM candidate matching scores</b><br>

    <span class="dot" style="background:#16a34a"></span>
    70% or higher<br>

    <span class="dot" style="background:#ea580c"></span>
    Below 70%<br>

    <hr>

    <div id="counts">Loading...</div>
</div>

<div id="notice">
    <b>Important:</b><br>
    Every marker uses the original OSM coordinates.
    No coordinates have been adjusted.<br><br>

    The score is a heuristic matching score, not a
    statistical probability or confidence interval.<br><br>

    A 70% threshold is a review classification,
    not proof that a station is correctly identified.
</div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>

<script>
const markers = """ + marker_json + """;

const map = L.map('map', {
    preferCanvas: true
}).setView([39.5, -98.35], 4);

L.tileLayer(
    'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 19
    }
).addTo(map);

const counts = {
    above: 0,
    below: 0
};

const bounds = [];

const renderer = L.canvas({
    padding: 0.5
});

markers.forEach(item => {
    if (item.above_threshold) {
        counts.above++;
    } else {
        counts.below++;
    }

    const marker = L.circleMarker(
        [item.latitude, item.longitude],
        {
            renderer: renderer,
            radius: 5,
            color: item.color,
            fillColor: item.color,
            fillOpacity: 0.75,
            weight: 1
        }
    );

    marker.bindPopup(item.popup);
    marker.addTo(map);

    bounds.push([item.latitude, item.longitude]);
});

document.getElementById('counts').innerHTML =
    'Total candidates plotted: ' + markers.length + '<br>' +
    '70% or higher: ' + counts.above + '<br>' +
    'Below 70%: ' + counts.below + '<br>' +
    'Coordinate adjustments: 0';

if (bounds.length > 0) {
    map.fitBounds(bounds, {
        padding: [30, 30],
        maxZoom: 12
    });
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
    print("Loading all OSM confidence candidates...")

    candidates = load_candidates()

    above = sum(
        1 for row in candidates
        if row["above_threshold"]
    )

    below = len(candidates) - above

    build_map(candidates)

    print("\nOSM CANDIDATE MAP COMPLETE")
    print("Total candidates plotted:", len(candidates))
    print("At or above 70%:", above)
    print("Below 70%:", below)
    print("Threshold:", MATCH_THRESHOLD_PERCENT, "%")
    print("Coordinate adjustments: 0 metres")
    print("Map:", OUTPUT_FILE)

    print("\nOriginal OSM coordinates were preserved.")
    print("No database records or fuel prices were changed.")


if __name__ == "__main__":
    main()