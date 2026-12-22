# Preparing assessment station and OSM location data

The route API does not discover or price stations live. It combines the supplied assessment station records and prices with locally prepared OpenStreetMap (OSM) location candidates.

The preparation scripts now use a consistent version-two filename flow. They are still separate scripts rather than one configurable management command.

## 1. Import assessment prices

From the repository root, with the virtual environment active:

```powershell
python manage.py migrate
python manage.py import_fuel_stations
```

The command reads `fuel-prices-for-be-assessment.csv`, groups repeated observations by station ID, address, city, and state, and retains the minimum retail price for each grouped station.

**Warning:** importing the assessment CSV replaces all existing `FuelStation` records. Related location candidates are deleted through the foreign-key cascade. If you rerun this command, you must import the OSM candidates again.

## 2. Download the OSM and Census source data

The nationwide OSM extract and Census state-boundary shapefile are intentionally excluded from Git because the source files are large. From the repository root, use Windows PowerShell:

**United States OpenStreetMap extract (Geofabrik):**

```powershell
New-Item -ItemType Directory -Force data\osm | Out-Null
curl.exe -L --fail --retry 5 --retry-delay 10 `
  -o data\osm\us-latest.osm.pbf `
  https://download.geofabrik.de/north-america/us-latest.osm.pbf
```

**2026 Census TIGER/Line state boundaries:**

```powershell
New-Item -ItemType Directory -Force data\osm\state_boundaries | Out-Null
curl.exe -L --fail --retry 5 --retry-delay 10 `
  -o data\osm\state_boundaries\tl_2026_us_state.zip `
  https://www2.census.gov/geo/tiger/TIGER2026/STATE/tl_2026_us_state.zip
Expand-Archive `
  -Path data\osm\state_boundaries\tl_2026_us_state.zip `
  -DestinationPath data\osm\state_boundaries `
  -Force
```

Confirm the files exist:

```powershell
Test-Path data\osm\us-latest.osm.pbf
Test-Path data\osm\state_boundaries\tl_2026_us_state.shp
Get-FileHash data\osm\us-latest.osm.pbf -Algorithm SHA256
```

The OSM PBF is a multi-gigabyte download. The Geofabrik `us-latest` file changes over time; record the download date and SHA-256 hash, and retain the PBF if you need to reproduce an identical candidate dataset later. The PBF, ZIP, and generated intermediate files should remain local and must not be committed to Git. Keep every companion file from the extracted shapefile (including .shx, .dbf, and .prj) beside the .shp file.

The extraction scripts expect the PBF at `data/osm/us-latest.osm.pbf`; the state filter expects `data/osm/state_boundaries/tl_2026_us_state.shp`.

Run the extractors:

```powershell
python fuel_optimizer/services/extract_osm_fuel_stations.py
python fuel_optimizer/services/extract_osm_places.py
```

Outputs:

- `data/osm/us_fuel_features.csv`
- `data/osm/us_places.csv`

For OSM ways, the fuel extractor uses the mean of valid way vertices as a representative coordinate. It is an approximation, not a true polygon centroid.

## 3. Generate candidates, map them, and filter by state

Run these scripts in order:

```powershell
python fuel_optimizer/services/match_osm_candidates.py
python fuel_optimizer/services/build_osm_confidence_map.py
python fuel_optimizer/services/filter_osm_candidates_by_state.py
```

The matcher reads the assessment stations from Django and the two extracted OSM CSV files. It writes:

- `data/osm/us_station_candidates_v2.csv`
- `data/osm/us_review_map_v2.html`

The standalone map builder reads the same v2 CSV and writes `us_review_map_v2_review.html`, keeping its review map separate from the matcher's own map. It uses the matcher's actual score and evidence columns. The 70% map threshold is only a display classification.

The state filter reads `us_station_candidates_v2.csv` and the Census boundaries. It writes:

- `us_station_candidates_state_filtered.csv` — candidates inside the assessment station's state; this is the importer input.
- `us_station_candidates_wrong_state.csv` — candidates outside the station state or with invalid coordinates.
- `us_station_candidates_unknown_state.csv` — rows whose station state is not represented by the boundary file.

The original v2 matcher output is preserved. Candidate scores are heuristic ranking values, not match probabilities. Even strong-looking matches remain unverified until reviewed.

## 4. Import OSM candidates into Django

Run:

```powershell
python fuel_optimizer/services/import_osm_candidates.py
```

The importer initializes Django itself, so it can be run directly from the repository root or another working directory. It reads `us_station_candidates_state_filtered.csv` and matches rows using the complete assessment identity: station ID, address, city, and state.

New candidates are inserted with status `review`. The importer does not write coordinates to `FuelStation`, change assessment prices, or automatically accept matches. Invalid coordinates and scores, unmatched rows, and duplicates are skipped and counted.

After a successful bulk insert, the importer explicitly invalidates both the station-dataset snapshot and route-position caches. This is necessary because Django's `bulk_create()` does not emit model `post_save` signals.

## 5. Verify imported data

Use Django shell or the admin site to inspect:

- Total `FuelStation` records.
- Total `FuelStationLocationCandidate` records.
- Candidate counts grouped by `candidate_status`.
- Number of stations with eligible, valid candidate coordinates.
- Duplicate OSM feature IDs linked to multiple assessment stations.

Example read-only checks:

```powershell
python manage.py shell
```

```python
from django.db.models import Count
from fuel_optimizer.models import FuelStation, FuelStationLocationCandidate

print("Stations:", FuelStation.objects.count())
print("Candidates:", FuelStationLocationCandidate.objects.count())
print(
    "Candidate statuses:",
    list(
        FuelStationLocationCandidate.objects
        .values("candidate_status")
        .annotate(total=Count("id"))
        .order_by("candidate_status")
    ),
)
```

A non-zero positioned-station count does not mean every coordinate is verified. The API distinguishes accepted candidates from review candidates.

## 6. Data provenance rules

Keep these sources separate:

- `FuelStation.retail_price` is the assessment CSV price.
- `FuelStationLocationCandidate.latitude/longitude` are OSM candidate coordinates.
- Geoapify is used for origin/destination geocoding and driving routes.
- Geoapify Places results are not used to supply prices or replace assessment station records.

Do not update assessment prices from OSM or Geoapify.
