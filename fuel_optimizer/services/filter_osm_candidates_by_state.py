"""Keep OSM candidate matches inside the assessment station's state.

The matcher writes us_station_candidates_v2.csv. This script uses official
Census state boundaries to create the state-filtered file consumed by the
Django candidate importer. It never edits the original matcher output.
"""

import csv
from pathlib import Path

import shapefile
from shapely.geometry import Point, shape
from shapely.prepared import prep


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BOUNDARY_FILE = (
    PROJECT_ROOT
    / "data"
    / "osm"
    / "state_boundaries"
    / "tl_2026_us_state.shp"
)
CANDIDATE_FILE = PROJECT_ROOT / "data" / "osm" / "us_station_candidates_v2.csv"
ACCEPTED_FILE = (
    PROJECT_ROOT / "data" / "osm" / "us_station_candidates_state_filtered.csv"
)
REJECTED_FILE = (
    PROJECT_ROOT / "data" / "osm" / "us_station_candidates_wrong_state.csv"
)
UNKNOWN_STATE_FILE = (
    PROJECT_ROOT / "data" / "osm" / "us_station_candidates_unknown_state.csv"
)


def load_state_boundaries():
    """Load Census state polygons keyed by their two-letter abbreviation."""
    if not BOUNDARY_FILE.exists():
        raise FileNotFoundError(f"Census state boundaries not found: {BOUNDARY_FILE}")

    reader = shapefile.Reader(str(BOUNDARY_FILE))
    field_names = [field[0] for field in reader.fields[1:]]
    if "STUSPS" not in field_names:
        raise ValueError("Census boundary file does not contain the STUSPS field.")

    state_index = field_names.index("STUSPS")
    return {
        record[state_index]: prep(shape(geometry.__geo_interface__))
        for record, geometry in zip(reader.records(), reader.shapes())
    }


def write_rows(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    """Write candidate rows while preserving the matcher's original columns."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    """Split candidates into in-state, out-of-state, and unknown-state files."""
    if not CANDIDATE_FILE.exists():
        raise FileNotFoundError(
            f"Matcher output not found: {CANDIDATE_FILE}. "
            "Run match_osm_candidates.py first."
        )

    boundaries = load_state_boundaries()
    with CANDIDATE_FILE.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])

    required_fields = {"station_state", "latitude", "longitude"}
    missing_fields = required_fields - set(fieldnames)
    if missing_fields:
        raise ValueError(
            "Matcher CSV is missing required columns: "
            + ", ".join(sorted(missing_fields))
        )

    in_state = []
    out_of_state = []
    unknown_state = []
    invalid_coordinates = 0

    for row in rows:
        state_code = row["station_state"].strip().upper()
        boundary = boundaries.get(state_code)
        if boundary is None:
            unknown_state.append(row)
            continue

        try:
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
        except (TypeError, ValueError):
            invalid_coordinates += 1
            out_of_state.append(row)
            continue

        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            invalid_coordinates += 1
            out_of_state.append(row)
            continue

        # Shapely uses longitude as x and latitude as y.
        if boundary.covers(Point(longitude, latitude)):
            in_state.append(row)
        else:
            out_of_state.append(row)

    for output_path in (ACCEPTED_FILE, REJECTED_FILE, UNKNOWN_STATE_FILE):
        output_path.parent.mkdir(parents=True, exist_ok=True)

    write_rows(ACCEPTED_FILE, fieldnames, in_state)
    write_rows(REJECTED_FILE, fieldnames, out_of_state)
    write_rows(UNKNOWN_STATE_FILE, fieldnames, unknown_state)

    top_ranked = sum(row.get("rank") == "1" for row in in_state)
    print("State filtering complete.")
    print(f"Candidates read: {len(rows)}")
    print(f"Inside station state: {len(in_state)}")
    print(f"Outside/invalid coordinates: {len(out_of_state)}")
    print(f"Unknown station state: {len(unknown_state)}")
    print(f"Invalid coordinate rows: {invalid_coordinates}")
    print(f"Top-ranked in-state candidates: {top_ranked}")
    print(f"Importer input: {ACCEPTED_FILE}")
    print(f"Out-of-state review file: {REJECTED_FILE}")
    print(f"Unknown-state review file: {UNKNOWN_STATE_FILE}")


if __name__ == "__main__":
    main()
