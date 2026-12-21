# Preparing assessment station and OSM location data

The route API does not discover or price stations live. It reads the supplied assessment station records and combines their prices with locally prepared OpenStreetMap location candidates.

This guide describes the files and safeguards. The current OSM utilities are scripts with paths defined in source code; they are not yet a single configurable, end-to-end management command.

## 1. Import assessment prices

From the repository root, with the virtual environment active:

```powershell
python manage.py migrate
python manage.py import_fuel_stations
```

The command reads `fuel-prices-for-be-assessment.csv` and rebuilds `FuelStation` records. It groups repeated observations by station ID, address, city, and state, retaining the minimum retail price for each grouped station.

**Warning:** the command deletes existing `FuelStation` records before inserting the CSV records. Because location candidates reference stations with `on_delete=CASCADE`, rerunning it also deletes all imported OSM candidates. Re-import candidates after running this command.

## 2. Obtain the OSM source extract

The extraction scripts expect the nationwide PBF file at:

`data/osm/us-latest.osm.pbf`

This large source file is intentionally not stored in Git. Obtain the appropriate OSM extract separately and place it at the expected path, or update the path constants in the scripts.

The extraction utilities are:

- `fuel_optimizer/services/extract_osm_fuel_stations.py`: extracts OSM objects tagged as fuel stations to `data/osm/us_fuel_features.csv`. For OSM ways, the representative coordinate is the mean of the available vertices, an approximation rather than a polygon centroid.
- `fuel_optimizer/services/extract_osm_places.py`: extracts named city, town, village, and hamlet nodes to `data/osm/us_places.csv`.

Run them from the repository root:

```powershell
python fuel_optimizer/services/extract_osm_fuel_stations.py
python fuel_optimizer/services/extract_osm_places.py
```

These steps can take time and disk space for a nationwide PBF file.

## 3. Generate and review candidate matches

The matching utilities compare assessment station identities with OSM fuel features using text, address, city, state, and geographic evidence. Their scores are ranking heuristics; they are not match probabilities.

Relevant scripts include:

- `match_osm_candidates.py`: generates a versioned candidate output and review map.
- `filter_osm_candidates_by_state.py`: uses Census state-boundary polygons to separate candidates inside and outside the assessment station's state.
- `build_osm_confidence_map.py`: creates an HTML review map from the confidence-enriched candidate CSV.

**Check the path constants before running the matching scripts.** In the checked-in revision, the matcher writes `us_station_candidates_v2.csv`, while the state-filter script reads `us_station_candidates.csv`. The state-filter script writes `us_station_candidates_state_filtered.csv`, which is the file expected by the Django candidate importer. These intermediate names must be deliberately aligned (for example, by updating the relevant path constant or preparing the expected input file). Do not overwrite source candidate files without keeping a recoverable copy.

Review candidates before accepting them. The application's route planner currently allows both `review` and `accepted` candidates to be positioned; the response should preserve whether a candidate is provisional or accepted. Never treat a high heuristic score by itself as verification.

## 4. Import OSM candidates into Django

The importer is currently a standalone script, not a Django management command. It expects to be run with the project root as the working directory and reads:

`data/osm/us_station_candidates_state_filtered.csv`

Run:

```powershell
python fuel_optimizer/services/import_osm_candidates.py
```

The importer matches each candidate to an assessment station using the full station identity (station ID, address, city, and state). It creates candidates with status `review`; it does not write coordinates to the `FuelStation` record or automatically accept any match.

The script uses `bulk_create()`. Django does not emit `post_save` signals for bulk-created objects. If the station snapshot or route-position cache has already been created, importing additional candidates may leave those caches stale. Clear/rebuild the station caches after bulk imports, or use an explicit cache-invalidation service. The current cache signal handlers alone do not cover this bulk-import path.

## 5. Verify the imported data

After import, use Django shell or the admin site to inspect:

- Total `FuelStation` records.
- Total `FuelStationLocationCandidate` records.
- Candidate counts grouped by `candidate_status`.
- Number of stations with eligible, valid candidate coordinates.
- Duplicate OSM feature IDs linked to more than one assessment station.

Example read-only shell checks:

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

The API's station-data summary distinguishes positioned stations from verified locations. A non-zero positioned count does not imply that every coordinate has been manually verified.

## 6. Data provenance rules

Keep these sources separate:

- `FuelStation.retail_price` is the assessment CSV price.
- `FuelStationLocationCandidate.latitude/longitude` are OSM candidate coordinates.
- Geoapify is used for origin/destination geocoding and driving routes.
- Geoapify Places results are not used to supply prices or to replace assessment station records.

Do not update assessment prices from OSM or Geoapify.