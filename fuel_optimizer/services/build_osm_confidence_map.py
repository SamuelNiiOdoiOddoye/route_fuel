"""Build an interactive review map from the v2 OSM matcher output.

The map plots original OSM coordinates. Scores are heuristic ranking values,
not match probabilities, and markers are not automatically accepted.
"""

import csv
import html
import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_station_candidates_v2.csv"
OUTPUT_FILE = PROJECT_ROOT / "data" / "osm" / "us_review_map_v2_review.html"
DISPLAY_THRESHOLD = 0.70

REQUIRED_FIELDS = {
    "station_id",
    "station_name",
    "station_address",
    "station_city",
    "station_state",
    "osm_type",
    "osm_id",
    "osm_name",
    "osm_brand",
    "osm_address",
    "latitude",
    "longitude",
    "total_score",
    "name_score",
    "address_score",
    "city_score",
    "geographic_score",
    "match_classification",
    "match_evidence",
    "coordinate_method",
    "rank",
}


def escape(value) -> str:
    """Escape untrusted CSV text before embedding it in a Leaflet popup."""
    return html.escape(str(value or "Not provided"), quote=True)


def load_candidates() -> list[dict]:
    """Load matcher rows with valid coordinates and normalized score values."""
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Matcher output not found: {INPUT_FILE}. "
            "Run match_osm_candidates.py first."
        )

    candidates = []
    with INPUT_FILE.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = REQUIRED_FIELDS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(
                "Matcher output is missing columns: "
                + ", ".join(sorted(missing))
            )

        for row in reader:
            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
                score = float(row["total_score"])
            except (TypeError, ValueError):
                continue

            if not (
                -90 <= latitude <= 90
                and -180 <= longitude <= 180
                and 0 <= score <= 1
            ):
                continue

            row["latitude"] = latitude
            row["longitude"] = longitude
            row["total_score"] = score
            candidates.append(row)

    return candidates


def create_popup(row: dict) -> str:
    """Create a popup showing both assessment identity and OSM evidence."""
    osm_type = escape(row["osm_type"])
    osm_id = escape(row["osm_id"])
    osm_url = (
        f"https://www.openstreetmap.org/{osm_type}/{osm_id}"
    )

    return f"""
    <div style="font-family:Arial,sans-serif;min-width:260px">
        <h3>{escape(row["station_name"])}</h3>
        <b>Assessment ID:</b> {escape(row["station_id"])}<br>
        <b>Assessment address:</b> {escape(row["station_address"])}<br>
        <b>Assessment city:</b> {escape(row["station_city"])},
        {escape(row["station_state"])}
        <hr>
        <b>OSM name:</b>
        {escape(row["osm_name"] or row["osm_brand"])}<br>
        <b>OSM address:</b> {escape(row["osm_address"])}<br>
        <b>OSM feature:</b> {osm_type}/{osm_id}<br>
        <hr>
        <b>Total heuristic score:</b> {row["total_score"]:.2%}<br>
        <b>Name:</b> {float(row["name_score"]):.2f}<br>
        <b>Address:</b> {float(row["address_score"]):.2f}<br>
        <b>City:</b> {float(row["city_score"]):.2f}<br>
        <b>Geographic:</b> {float(row["geographic_score"]):.2f}<br>
        <b>Classification:</b> {escape(row["match_classification"])}<br>
        <b>Evidence:</b> {escape(row["match_evidence"])}<br>
        <b>Candidate rank:</b> {escape(row["rank"])}<br>
        <b>Coordinate method:</b> {escape(row["coordinate_method"])}<br>
        <a href="{osm_url}" target="_blank" rel="noopener">
            Inspect OSM feature
        </a>
        <p><i>Review required. The score is not a probability or verification.</i></p>
    </div>
    """


def build_map(candidates: list[dict]) -> None:
    """Write a standalone Leaflet map containing every valid candidate."""
    markers = []
    for row in candidates:
        score = row["total_score"]
        markers.append(
            {
                "latitude": row["latitude"],
                "longitude": row["longitude"],
                "score": score,
                "color": "#16a34a" if score >= DISPLAY_THRESHOLD else "#ea580c",
                "popup": create_popup(row),
            }
        )

    marker_json = json.dumps(markers, ensure_ascii=False).replace("</", "<\\/")
    map_html = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OSM Fuel Candidate Review Map</title>
<link rel="stylesheet"
 href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
html, body, #map { height: 100%; margin: 0; }
#legend {
 position: absolute; top: 12px; right: 12px; z-index: 1000;
 background: white; padding: 14px; border-radius: 8px;
 box-shadow: 0 1px 6px #777; font: 13px Arial, sans-serif;
 line-height: 1.8;
}
.dot {
 display: inline-block; width: 11px; height: 11px;
 border-radius: 50%; margin-right: 7px;
}
#notice {
 position: absolute; bottom: 18px; left: 12px; z-index: 1000;
 max-width: 340px; background: white; padding: 12px;
 border-radius: 6px; box-shadow: 0 1px 6px #777;
 font: 12px Arial, sans-serif; line-height: 1.5;
}
</style>
</head>
<body>
<div id="map"></div>
<div id="legend">
 <b>Heuristic match score</b><br>
 <span class="dot" style="background:#16a34a"></span>
 70% or higher<br>
 <span class="dot" style="background:#ea580c"></span>
 Below 70%<hr>
 <div id="counts">Loading...</div>
</div>
<div id="notice">
 <b>Review map only.</b> Green means the heuristic score meets the
 display threshold; it does not mean the station match is verified.
 All markers use their original OSM coordinates. No assessment prices
 or database records are changed by this script.
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const markers = """ + marker_json + """;
const map = L.map('map', {preferCanvas: true}).setView([39.5, -98.35], 4);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
 attribution: '&copy; OpenStreetMap contributors',
 maxZoom: 19
}).addTo(map);

const bounds = [];
let above = 0;
const renderer = L.canvas({padding: 0.5});

markers.forEach(item => {
 if (item.score >= """ + str(DISPLAY_THRESHOLD) + """) above++;
 const marker = L.circleMarker([item.latitude, item.longitude], {
  renderer: renderer, radius: 5, color: item.color,
  fillColor: item.color, fillOpacity: 0.75, weight: 1
 });
 marker.bindPopup(item.popup).addTo(map);
 bounds.push([item.latitude, item.longitude]);
});

document.getElementById('counts').textContent =
 'Candidates plotted: ' + markers.length +
 ' | At/above threshold: ' + above +
 ' | Below threshold: ' + (markers.length - above);

if (bounds.length) map.fitBounds(bounds, {padding: [30, 30], maxZoom: 12});
</script>
</body>
</html>"""

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(map_html, encoding="utf-8")


def main() -> None:
    """Load matcher output and generate the review map."""
    candidates = load_candidates()
    build_map(candidates)

    above_threshold = sum(
        row["total_score"] >= DISPLAY_THRESHOLD for row in candidates
    )
    print("OSM candidate review map created.")
    print(f"Candidates plotted: {len(candidates)}")
    print(f"At/above {DISPLAY_THRESHOLD:.0%}: {above_threshold}")
    print(f"Below threshold: {len(candidates) - above_threshold}")
    print(f"Output: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
