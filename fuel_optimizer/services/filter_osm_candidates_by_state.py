import csv
from pathlib import Path

import shapefile
from shapely.geometry import Point, shape
from shapely.prepared import prep

# Input files
BOUNDARY_FILE = Path("data/osm/state_boundaries/tl_2026_us_state.shp")
CANDIDATE_FILE = Path("data/osm/us_station_candidates.csv")

# Separate outputs; original candidate CSV remains unchanged.
ACCEPTED_FILE = Path("data/osm/us_station_candidates_state_filtered.csv")
REJECTED_FILE = Path("data/osm/us_station_candidates_wrong_state.csv")

# Load official Census state boundaries.
print("Loading Census state boundaries...")

reader = shapefile.Reader(str(BOUNDARY_FILE))
field_names = [field[0] for field in reader.fields[1:]]

state_index = field_names.index("STUSPS")
state_boundaries = {}

for record, shp in zip(reader.records(), reader.shapes()):
    state_code = record[state_index]
    geometry = shape(shp.__geo_interface__)
    state_boundaries[state_code] = prep(geometry)

print("State boundaries loaded:", len(state_boundaries))

# Read all OSM candidates.
with CANDIDATE_FILE.open(encoding="utf-8", newline="") as f:
    candidates = list(csv.DictReader(f))

print("Candidates loaded:", len(candidates))

accepted = []
rejected = []
unknown_state = []

for row in candidates:
    state_code = row["station_state"].strip().upper()

    boundary = state_boundaries.get(state_code)

    if boundary is None:
        unknown_state.append(row)
        continue

    latitude = float(row["latitude"])
    longitude = float(row["longitude"])

    # Shapely expects longitude first, then latitude.
    point = Point(longitude, latitude)

    if boundary.covers(point):
        accepted.append(row)
    else:
        rejected.append(row)

# Preserve every original CSV column.
fieldnames = list(candidates[0].keys()) if candidates else []

def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

write_csv(ACCEPTED_FILE, accepted)
write_csv(REJECTED_FILE, rejected)

print("\nSTATE FILTER COMPLETE")
print("Original candidates:", len(candidates))
print("Inside station state:", len(accepted))
print("Outside station state:", len(rejected))
print("Unknown station state:", len(unknown_state))
print("Accepted CSV:", ACCEPTED_FILE)
print("Rejected CSV:", REJECTED_FILE)

# Report the top-ranked candidate results.
top_candidates = [r for r in accepted if r["rank"] == "1"]
print("\nTOP-RANKED CANDIDATES RETAINED:", len(top_candidates))
