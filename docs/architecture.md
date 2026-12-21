# Architecture and operational notes

This document describes the responsibilities and data flow of the Route Fuel Optimizer backend.

## Request flow

`POST /api/route/preview/` is handled by `RoutePreviewAPIView`.

1. `RouteRequestSerializer` validates fields and resolves dependent defaults.
2. `route_planner.plan_route()` orchestrates geocoding, routing, station positioning, optimization, and response construction.
3. `geocoding.py` resolves origin/destination addresses through Geoapify.
4. `geoapify.py` retrieves a driving route and normalizes the provider response.
5. `station_data.py` loads assessment-priced stations with eligible OSM candidate coordinates.
6. `route_geometry.py` projects candidate locations onto the route and calculates along-route distance and detour distance.
7. `stop_optimizer.py` coordinates validation, search, alternative selection, and response formatting.
8. `route_response.py` and related response modules produce the API payload and GeoJSON map features.

The view owns HTTP concerns. Domain calculations and provider adapters remain in services so they can be tested independently.

## Data model

### FuelStation

Represents a station from the supplied assessment CSV. It stores the station identity and assessment retail price. Coordinates on this model are nullable and represent a separately maintained station location; the current route-planning loader obtains coordinates from candidate records.

The uniqueness constraint uses station ID, address, city, and state.

### FuelStationLocationCandidate

Represents a possible match between an assessment station and an external mapped feature. Candidate status is one of:

- `review`: provisional candidate; eligible for route positioning.
- `accepted`: accepted match; treated as verified by the application.
- `rejected`: excluded from route positioning.

The confidence value is a heuristic score. It must not be interpreted as a statistical probability.

### Persistent cache models

- `StationDatasetCache` stores the serialized list of eligible priced stations.
- `RouteStationPositionCache` stores both the usable station list and its projections for a route geometry.

The route cache key is derived from normalized route geometry. The current `station_signature` value is a fixed version marker (`dataset-v1`); it is not currently computed from a hash of the station dataset.

## Data provenance and selection rules

The optimizer's station price comes from `FuelStation.retail_price`. The candidate's coordinates, external ID, confidence, and candidate status come from `FuelStationLocationCandidate`.

The station loader:

1. Considers OSM candidates with status `review` or `accepted`.
2. Excludes OSM feature IDs associated with more than one assessment station.
3. Chooses no more than one candidate for each assessment station.
4. Prefers accepted candidates, then higher confidence, then lower candidate ID.
5. Rejects invalid latitude/longitude values.
6. Combines the selected candidate location with the original assessment station price.

This is a deliberate compromise for the assessment workflow: unverified candidate coordinates can be used, but their provisional status is included in the response.

## Fuel-planning policy

- Reported MPG is varied symmetrically by 5% by default.
- Average MPG is used for expected consumption.
- Lower MPG is used for conservative reachability checks.
- A minimum one-gallon reserve is enforced; a higher requested destination reserve takes precedence.
- A supplied target stop count is attempted first; if infeasible, the nearest feasible count is selected.
- With no target count, the optimizer compares feasible counts.
- Price preferences rank only plans that pass the fuel-safety checks.
- Search is bounded to eight stops and 50,000 combinations per stop count. When the full search space exceeds that bound, combinations are sampled across the lexicographic rank space. This bounds request work but means the best sampled plan is not guaranteed to be the global optimum.

## Cache behaviour and invalidation

### External API cache

`geocoding.py` stores successful geocoding results for 24 hours. `geoapify.py` stores successful route results for six hours. Both use Django's configured cache backend, which is file-based in the checked-in settings.

### Station dataset and route projection caches

The station snapshot and route-position caches are database records. Model `post_save` and `post_delete` signals on `FuelStation` and `FuelStationLocationCandidate` delete both cache tables.

Important implementation detail: Django `bulk_create()` and `QuerySet.update()` do not call each model's `save()` method and do not emit the usual per-instance save signals. The CSV import command deletes existing station rows before bulk-creating replacements, so its delete phase invalidates caches. The OSM candidate import utility bulk-creates candidates without a corresponding explicit cache invalidation. If that utility is run after caches have been populated, stale station snapshots or route projections can remain until they are cleared.

A robust follow-up is to centralize cache invalidation in an explicit service and call it after every bulk data import, and to version the station signature from the actual candidate dataset. Do not rely on model signals alone for bulk data workflows.

## Offline OSM preparation utilities

The scripts in `fuel_optimizer/services/` are data-preparation tools, not part of the API request path. They use local input/output paths and constants rather than a unified command-line configuration.

The current OSM candidate importer expects `data/osm/us_station_candidates_state_filtered.csv`. Check each script's configured paths before running it; intermediate filenames from the matching and state-filtering scripts must be aligned deliberately. The nationwide PBF and generated CSV files are not checked into the repository.

## Production readiness

The checked-in Django settings are for local development:

- `DEBUG=True`
- `ALLOWED_HOSTS=[]`
- SQLite database
- file-based local cache
- secret key loaded from environment

Before deployment, provide environment-specific settings, set `DEBUG=False`, configure allowed hosts, use a production database and shared cache where appropriate, configure HTTPS/security settings, and run Django's deployment checks. Never use the development server as a production server.
