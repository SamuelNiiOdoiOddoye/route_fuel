# Architecture and operational notes

This document describes the responsibilities and data flow of the Route Fuel Optimizer backend.

## Request flow

`POST /api/route/preview/` is handled by `RoutePreviewAPIView`.

1. `RouteRequestSerializer` validates fields and resolves dependent defaults.
2. `route_planner.plan_route()` orchestrates geocoding, routing, station positioning, optimization, and response construction.
3. `geocoding.py` resolves origin/destination addresses through Geoapify.
4. `geoapify.py` retrieves a driving route and normalizes the provider response.
5. `station_data.py` loads assessment-priced stations with eligible OSM candidate coordinates.
6. `route_geometry.py` uses a conservative geographic grid index to narrow candidate route edges, then projects candidate locations and calculates along-route distance and detour distance.
7. `stop_optimizer.py` coordinates validation, plan search, alternative selection, and response formatting.
8. `route_response.py` and related response modules produce the API payload and GeoJSON map features.

The view owns HTTP concerns. Domain calculations and provider adapters remain in services so they can be tested independently.

### Route-station projection index

`route_geometry.py` builds a geographic grid index over route-edge bounding boxes expanded by the configured corridor. Each station lookup checks only the route edges indexed in the station's grid cell. The index is a conservative candidate-pruning layer: exact point-to-segment projection, haversine distance, corridor filtering, along-route distance, and encounter ordering remain the final calculations. This reduces repeated Python-level station-by-edge comparisons on dense route geometries without changing the fuel-stop optimizer.

## Data model

### FuelStation

Stores station identity and retail price from the supplied assessment CSV. Its coordinate fields are nullable; route planning currently uses coordinates from candidate records.

A uniqueness constraint identifies a station by station ID, address, city, and state.

### FuelStationLocationCandidate

Stores a possible match between an assessment station and an external mapped feature:

- `review`: provisional candidate; eligible for route positioning.
- `accepted`: reviewed match; reported as verified.
- `rejected`: excluded from route positioning.

The confidence value is a heuristic score, not a statistical probability.

### Persistent caches

- `StationDatasetCache` stores the eligible priced-station snapshot.
- `RouteStationPositionCache` stores usable stations and their projections for a route geometry.

The route cache key is derived from route geometry. The `station_signature` field currently contains a fixed version marker rather than a hash of the candidate dataset.

## Data provenance and selection rules

Station prices come from `FuelStation.retail_price`. Coordinates, external IDs, confidence scores, and review status come from `FuelStationLocationCandidate`.

The station loader:

1. Considers OSM candidates with status `review` or `accepted`.
2. Excludes OSM feature IDs linked to multiple assessment stations.
3. Selects at most one candidate per assessment station.
4. Prefers accepted candidates, then higher confidence, then lower candidate ID.
5. Rejects invalid coordinates.
6. Combines the selected OSM location with the original assessment price.

Review candidates can be used provisionally for the assessment workflow, but their status is retained in the API response.

## Fuel-planning policy

- Reported MPG is varied symmetrically by 5% by default.
- Average MPG is used for expected consumption.
- Lower MPG is used for conservative reachability checks.
- A minimum one-gallon reserve is enforced; a higher requested destination reserve takes precedence.
- A supplied target stop count is attempted first; if infeasible, the nearest feasible count is selected.
- `cheapest` uses `cheapest_plan_search.py`. At each stop it either fills the tank or buys just enough for the next leg. States are keyed by station and arrival fuel, and by stop count when a target is supplied.
- Without a target count, the `cheapest` result has the lowest purchase cost for the fuel model. With a target, it is optimal among plans that use those two choices and buy at every stop.
- The other preferences buy only enough for the next leg. Without a target count, a shortest/longest-path dynamic program selects the best sequence; with one, a bitset reachability pass finds the nearest feasible count and a layered dynamic program optimizes it.
- Price preferences rank only plans that pass fuel-safety checks. Purchase costs, median-price deviation, and detour distance are additive path objectives.
- The route-ordered station graph is acyclic. For the just-enough preferences, intermediate arrival fuel after a rounded purchase is determined by cumulative distance and the one-cent gallon rounding remainder, so the optimizer does not need to retain or sample complete station combinations.
- Optimality applies only to the supplied route-positioned station candidates and the documented fuel model. It does not guarantee that the underlying station dataset or provisional OSM coordinates are complete or accurate.

## Cache behaviour and invalidation

### External API cache

`geocoding.py` caches successful geocoding results for 24 hours. `geoapify.py` caches successful driving routes for six hours. Both use the configured file-based Django cache in the checked-in settings.

### Station and route caches

The station snapshot and route projections are database records. Model `post_save` and `post_delete` signals invalidate both caches after ordinary `FuelStation` and `FuelStationLocationCandidate` writes.

Django bulk operations such as `bulk_create()` bypass those model signals. The application therefore exposes `invalidate_station_caches()` in `services/cache_invalidation.py`. Both data-import workflows call it explicitly after their bulk writes commit:

- `import_fuel_stations` invalidates after replacing assessment station rows.
- `import_osm_candidates.py` invalidates after importing new OSM candidates.

This ensures a subsequent API request rebuilds the eligible station snapshot and route projections from the current database contents.

## Offline OSM preparation

The scripts under `fuel_optimizer/services/` are offline data-preparation tools, not part of the API request path. The v2 workflow now uses consistent filenames:

1. `match_osm_candidates.py` writes `us_station_candidates_v2.csv`.
2. `build_osm_confidence_map.py` reads that file and writes `us_review_map_v2.html`.
3. `filter_osm_candidates_by_state.py` reads the v2 CSV and writes `us_station_candidates_state_filtered.csv`.
4. `import_osm_candidates.py` imports the state-filtered CSV.

The nationwide PBF, Census shapefile, and generated CSV files are local inputs/outputs and are not checked into Git. See `docs/data-preparation.md` for commands and expected files.

## Production readiness

The checked-in Django settings are for local development:

- `DEBUG=True`
- `ALLOWED_HOSTS=[]`
- SQLite database
- file-based local cache
- secret key loaded from environment

Before deployment, set `DEBUG=False`, configure allowed hosts, use a production database and suitable shared cache, configure HTTPS/security settings, and run Django's deployment checklist. Do not use Django's development server in production.
