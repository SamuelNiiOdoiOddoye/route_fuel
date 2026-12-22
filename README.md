# Route Fuel Optimizer

A Django REST Framework API that plans driving routes and recommends fuel stops using vehicle range constraints, route geometry, and the fuel prices supplied with the assessment dataset.

The application keeps **price data** and **location data** separate:

- Fuel prices come from `fuel-prices-for-be-assessment.csv`.
- Fuel-station coordinates come from OpenStreetMap (OSM) candidate matches.
- Origin/destination geocoding and driving-route geometry come from Geoapify.

OSM and Geoapify data do not replace or invent assessment fuel prices.

## Contents

- [Features](#features)
- [Technology](#technology)
- [How planning works](#how-planning-works)
- [Data sources and location confidence](#data-sources-and-location-confidence)
- [Getting started](#getting-started)
- [Preparing station data](#preparing-station-data)
- [API reference](#api-reference)
- [Response overview](#response-overview)
- [Project structure](#project-structure)
- [Caching and performance](#caching-and-performance)
- [Tests](#tests)
- [Demo and submission runbook](docs/demo-and-submission.md)
- [Limitations and operational notes](#limitations-and-operational-notes)

## Features

- Accepts US journey origins and destinations.
- Geocodes both endpoints concurrently and retrieves a driving route.
- Returns route geometry and map-ready GeoJSON features.
- Uses a default fuel economy of 10 US MPG and a default full-tank range assumption of 500 miles. If tank capacity is omitted, it is derived as `500 / fuel_economy_mpg` gallons.
- Supports explicit tank capacity, starting fuel, destination reserve, target stop count, and station-price preference.
- Evaluates stop sequences using conservative fuel economy for safety.
- Enforces a minimum one-US-gallon reserve at intermediate stops and at the destination.
- Provides alternative stations for planned stops when safe replacements are available.
- Uses a conservative geographic grid index to reduce route-edge projection work while retaining exact projection and distance checks.
- Caches successful geocoding, route, station-dataset, and route-positioning results.

## Technology

| Component | Technology |
| --- | --- |
| Language | Python 3.13 |
| Web framework | Django 6.1.4 |
| API | Django REST Framework 3.18.3 |
| Database | SQLite by default |
| Geocoding and routing | Geoapify |
| Station-location candidates | OpenStreetMap |
| OSM extraction | PyOsmium |
| Geospatial processing | Shapely and PyShp |
| Tabular processing | pandas / CSV utilities |

Dependencies are pinned in `requirements.txt`.

## How planning works

At a high level, a request passes through these stages:

1. **Validate inputs.** The serializer checks required addresses, MPG, tank capacity, starting fuel, reserve, stop count, and price preference. Missing vehicle values receive documented defaults.
2. **Resolve addresses.** Geoapify geocodes the origin and destination concurrently. Only US results are requested.
3. **Get the driving route.** Geoapify returns route geometry, distance, and duration.
4. **Load priced station candidates.** The application combines each assessment station's CSV price and identity with an eligible OSM candidate location.
5. **Position stations along the route.** A conservative geographic grid index narrows the route segments considered for each candidate. Exact point-to-segment projection and distance checks determine the final route position; stations outside the route corridor are excluded.
6. **Search for feasible stop plans.** The optimizer checks fuel reachability using the lower MPG estimate, then ranks feasible plans according to the requested preference.
7. **Build the response.** Route details, fuel estimates, planned stops, alternatives, provenance, and map features are returned.

### Fuel-economy safety margin

The default MPG variation is 5% around the driver's reported MPG. For a reported 25 MPG:

- Lower estimate: 23.75 MPG
- Average estimate: 25 MPG
- Upper estimate: 26.25 MPG

Expected consumption uses average MPG. Reachability and reserve checks use lower MPG, which is the conservative assumption.

### Stop-count and price preferences

- If `target_stop_count` is supplied, the optimizer tries that count first. If it is infeasible, it checks the nearest feasible count, preferring the lower count when two counts are equally close.
- If `target_stop_count` is omitted or `null`, the optimizer compares feasible counts and selects the best-ranked plan found.
- The optimizer models route-ordered stations as a directed acyclic graph and uses dynamic programming. There is no eight-stop cap or sampled-combination cutoff.
- `cheapest` carries fuel between stops. At each stop it considers filling the tank or buying just enough for the next leg, so it can stock up at a cheap station and buy less at a dearer one. Without a requested stop count, this gives the lowest purchase cost over the positioned stations and the stated fuel model. With a requested count, it gives the cheapest plan among those that follow the same two purchase choices and buy fuel at every stop. Fuel is counted in hundredths of a gallon, with consumption rounded up for each leg. Each leg includes driving to and from off-route stations, using their straight-line distance from the route.
- The other preferences buy only enough to reach the next stop or the destination, and are exact under that purchase rule.
- Neither guarantee can compensate for missing stations or inaccurate, unverified coordinates.
- `cheapest` ranks by estimated stop-purchase cost (fuel left over from the starting tank is not valued); `moderate` prefers station prices near the median of positioned candidates; `expensive` prefers higher-priced stations; `no_preference` ranks by detour distance.
- Fuel safety is a hard constraint and takes priority over price preference.

The optimizer rounds recommended purchases upward to hundredths of a gallon so rounding does not undercut the calculated reserve.

## Data sources and location confidence

| Data | Source | Used for |
| --- | --- | --- |
| Station identity and retail price | Assessment CSV | Station identity and price |
| Candidate station coordinates | OpenStreetMap | Mapping and route proximity |
| Origin and destination coordinates | Geoapify Geocoding API | Route endpoints |
| Driving route and distance | Geoapify Routing API | Route geometry and fuel-distance calculations |

### Important distinction: candidate versus verified location

An OSM candidate with status `review` is eligible for route planning, but it is **not independently verified**. An accepted candidate is treated as verified by the application. Confidence scores are heuristic matching scores, not probabilities and not proof that two records refer to the same physical station.

The station-data loader excludes OSM features linked to multiple assessment stations and selects at most one eligible candidate per assessment station. It prefers accepted candidates over review candidates, then higher confidence.

The API can therefore return useful station recommendations while some displayed coordinates remain provisional. Check the station provenance and verification fields in the response before treating a location as confirmed.

## Getting started

These instructions assume Windows PowerShell. The API itself does not require port 9000; Django's default development port is 8000, and any available port can be selected with `runserver`.

### 1. Clone the repository

```powershell
git clone https://github.com/SamuelNiiOdoiOddoye/route_fuel.git
cd route_fuel
```

### 2. Create and activate a virtual environment

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use the Python executable inside the environment directly or follow your machine's approved PowerShell execution-policy guidance.

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

Copy `.env.example` to `.env` and add your own values:

```env
DJANGO_SECRET_KEY=replace-with-a-long-random-secret
GEOAPIFY_API_KEY=your-geoapify-api-key
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
ROUTE_RATE_LIMIT=30/min
```

`DJANGO_SECRET_KEY` is required when Django starts. A valid Geoapify key is required for live geocoding and route requests. Keep `.env` private and never commit real credentials.

### 5. Create the database tables

```powershell
python manage.py migrate
```

### 6. Import the assessment fuel-price data

The assessment CSV is included in the repository:

```powershell
python manage.py import_fuel_stations
```

This command rebuilds the `FuelStation` table from the CSV. **It deletes the existing FuelStation rows first**, which also deletes their related location-candidate rows through the database cascade. Do not rerun it after OSM candidates have been imported unless you intend to rebuild those candidates too.

### 7. Download OSM and prepare station candidates

A fresh clone does not include the nationwide OSM PBF extract, Census boundary shapefile, generated candidate CSVs, or a pre-populated database. Download the two source datasets before running the preparation scripts.

**Download the United States OSM extract (large file):**

The project uses Geofabrik's United States extract. It is a multi-gigabyte download; allow sufficient disk space and time.

```powershell
New-Item -ItemType Directory -Force data\osm | Out-Null
curl.exe -L --fail --retry 5 --retry-delay 10 `
  -o data\osm\us-latest.osm.pbf `
  https://download.geofabrik.de/north-america/us-latest.osm.pbf
```

The downloaded file must be named `us-latest.osm.pbf` and saved directly under `data/osm/`.

**Download the US Census state boundaries:**

The state filter expects the Census TIGER/Line 2026 state shapefile. Download and extract it as follows:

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

After extraction, confirm that `data/osm/state_boundaries/tl_2026_us_state.shp` exists. Keep the companion `.shx`, `.dbf`, `.prj`, and other shapefile files in the same directory.

**Verify the downloads:**

```powershell
Test-Path data\osm\us-latest.osm.pbf
Test-Path data\osm\state_boundaries\tl_2026_us_state.shp
Get-FileHash data\osm\us-latest.osm.pbf -Algorithm SHA256
```

Keep the SHA-256 output with your preparation notes if you need to reproduce the exact same source extract later. The Geofabrik `us-latest` URL is updated periodically, so a later download may contain newer OSM data and produce different candidate matches. For repeatable results, archive the downloaded PBF and record its hash and download date. Do not commit the PBF or extracted intermediate data to Git.

Once both source files are in place, continue with the extraction, matching, state filtering, and import steps in [the data-preparation guide](docs/data-preparation.md).

### 8. Start the server

```powershell
python manage.py runserver
```

Django prints the actual local address. To choose another port:

```powershell
python manage.py runserver 9000
```

To bind to a different interface for a controlled development environment, Django also accepts a host argument, for example `python manage.py runserver 0.0.0.0:8000`. Do not expose the development server directly to the public internet.

### 9. (Optional) Create an admin account

```powershell
python manage.py createsuperuser
```

Then open `/admin/` on the local development server to review stations and candidate locations.

## API reference

### Preview a route and fuel-stop plan

- **Method:** `POST`
- **Path:** `/api/route/preview/`
- **Content type:** `application/json`

Example using defaults:

```json
{
  "origin": "Austin, TX",
  "destination": "Dallas, TX"
}
```

Example with vehicle and planning overrides:

```json
{
  "origin": "Austin, TX",
  "destination": "Dallas, TX",
  "fuel_economy_mpg": 25,
  "tank_capacity_gallons": 15,
  "fuel_type": "regular",
  "current_fuel_gallons": 10,
  "desired_remaining_fuel_gallons": 2,
  "target_stop_count": 1,
  "station_price_preference": "cheapest"
}
```

### Request fields

| Field | Type | Required | Default / allowed values |
| --- | --- | --- | --- |
| `origin` | string | Yes | US starting address or place |
| `destination` | string | Yes | US destination address or place |
| `fuel_economy_mpg` | number | No | `10`; must be greater than 0 |
| `tank_capacity_gallons` | number or null | No | Derived as `500 / MPG` when omitted or null |
| `fuel_type` | string | No | `regular`; choices: `regular`, `midgrade`, `premium`, `diesel`, `e85` |
| `current_fuel_gallons` | number or null | No | Full tank when omitted or null |
| `desired_remaining_fuel_gallons` | number | No | `1`; the effective reserve cannot be below 1 gallon |
| `target_stop_count` | integer or null | No | Automatic selection when omitted or null; must be 0 or greater |
| `station_price_preference` | string | No | `cheapest`; choices: `cheapest`, `moderate`, `expensive`, `no_preference` |

Fuel economy is in US miles per gallon; fuel quantities are in US gallons. Starting fuel and desired reserve cannot exceed tank capacity. The requested reserve is raised to the one-gallon minimum for safety.

**Fuel-grade limitation:** the supplied dataset has one retail-price field per station, not separate price observations for each fuel grade. The `fuel_type` field is accepted and echoed in vehicle details, but it does not currently select a grade-specific price.

### PowerShell request

```powershell
$body = @{
    origin = "Austin, TX"
    destination = "Dallas, TX"
    fuel_economy_mpg = 25
    tank_capacity_gallons = 15
    fuel_type = "regular"
    current_fuel_gallons = 10
    desired_remaining_fuel_gallons = 2
    target_stop_count = 1
    station_price_preference = "cheapest"
} | ConvertTo-Json

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/api/route/preview/" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body
```

Change the port in the URL if you started Django on a different port.

### HTTP status codes

| Status | Meaning |
| --- | --- |
| `200` | The route-planning request was processed; inspect the response's planning feasibility fields for the result |
| `400` | Request validation failed |
| `422` | No matching US location was found for an address |
| `429` | Too many requests from this client |
| `500` | Planning failed inside the service |
| `502` | Geocoding or routing through Geoapify failed |

A successful HTTP response does not mean that every station coordinate is verified. Review the response's station provenance and feasibility details.

## Response overview

The response is wrapped in a `success` flag and a `data` object on success. The data includes:

- Origin and destination details.
- Driving-route distance, duration, and geometry.
- `map_data`: a GeoJSON FeatureCollection for the route and available planned/alternative station markers.
- Vehicle and planning-preference values used for the calculation.
- Expected fuel consumption using average MPG and conservative consumption using lower MPG.
- A fuel-stop plan with feasibility, selected stop count, planned station details, purchase quantities, purchase estimates, and alternatives where available.
- Station-data counts and source/provenance information.

Fuel-cost fields represent different concepts:

- The consumed-fuel estimate values fuel consumed across the journey using the median assessment-dataset price among stations positioned along the route. It is an estimate, not the price actually paid for fuel already in the tank.
- The stop-plan estimated fuel cost is the additional amount spent purchasing fuel at the recommended stops.

Alternative stations are evaluated as replacements for their corresponding planned stop and for reachability to the next planned stop. If a driver uses an alternative, the remaining journey should be recalculated from the actual station and actual fuel level; later purchase quantities may change. An alternative's quantity (which includes its off-route driving) covers only the next leg, so more fuel may be needed at the following stop than originally planned.

## Project structure

```text
route_fuel/
├── route_fuel/                 # Django project configuration
│   ├── settings.py
│   └── urls.py
├── fuel_optimizer/
│   ├── models.py                # Stations, OSM candidates, persistent caches
│   ├── serializers.py           # API input validation and defaults
│   ├── views.py                 # HTTP endpoint
│   ├── admin.py                 # Station and candidate review in Django admin
│   ├── migrations/
│   ├── management/commands/
│   │   └── import_fuel_stations.py
│   ├── services/
│   │   ├── route_planner.py     # End-to-end orchestration
│   │   ├── geocoding.py         # Geoapify address lookup
│   │   ├── geoapify.py          # Geoapify driving-route adapter
│   │   ├── station_data.py      # Eligible priced-station snapshot
│   │   ├── cache_invalidation.py # Shared invalidation for bulk imports
│   │   ├── route_geometry.py    # Project station coordinates onto route
│   │   ├── fuel_calculator.py   # Fuel, MPG, range and reserve calculations
│   │   ├── stop_optimizer.py    # Optimizer orchestration
│   │   ├── stop_plan_search.py  # Dynamic programming over a station DAG
│   │   ├── stop_plan_evaluation.py
│   │   ├── stop_optimizer_validation.py
│   │   ├── stop_alternatives.py
│   │   ├── route_costs.py
│   │   ├── route_map.py
│   │   ├── route_response.py
│   │   ├── match_osm_candidates.py
│   │   ├── filter_osm_candidates_by_state.py
│   │   └── import_osm_candidates.py
│   └── test_*.py / tests.py     # Automated tests
├── data/osm/                   # Local OSM source/preparation files (not included)
├── fuel-prices-for-be-assessment.csv
├── requirements.txt
└── manage.py
```

See [the architecture and operational notes](docs/architecture.md) for service responsibilities and cache behaviour.

## Caching and performance

The project uses several distinct caches:

| Cached data | Storage | Lifetime / invalidation |
| --- | --- | --- |
| Geocoding results | Django cache backend | 24 hours |
| Driving-route results | Django cache backend | 6 hours |
| Eligible station snapshot | `StationDatasetCache` database model | Invalidated by station/candidate signals and explicitly after bulk imports |
| Station projections for a route | `RouteStationPositionCache` database model | Invalidated by station/candidate signals and explicitly after bulk imports |

The configured Django cache backend is file-based and writes under `.django_cache/`. The per-entry geocoding and route timeouts override the backend's default timeout. This means successful address and route lookups can survive a server restart on the same machine.

The station snapshot and route-position caches are stored in the database. They avoid rebuilding the station list and re-projecting every candidate on every request.

**Bulk operations do not emit Django model save signals.** Both import workflows therefore call the shared `invalidate_station_caches()` service after their bulk writes commit. The assessment CSV importer also suppresses per-row delete-signal invalidation while replacing thousands of records, then clears the caches once. See [the data-preparation guide](docs/data-preparation.md).

### Observed local API timings

The following are user-recorded Postman measurements from the development environment. They are illustrative observations, not a performance guarantee or a controlled benchmark. First-request timings depend on provider latency and cache state; subsequent requests benefit from cached geocoding and routing data.

| Route | Distance | First request | Subsequent request |
| --- | ---: | ---: | ---: |
| Kirkland, WA → Redmond, WA | 4.27 mi | 1.88 s | 58 ms |
| Redmond, WA → Bellevue, WA | 7.21 mi | 1.61 s | 58 ms |
| Tacoma, WA → Seattle, WA | 33.16 mi | 1.79 s | 68 ms |
| New York, NY → Atlanta, GA | 881.65 mi | 4.45 s | 122 ms |
| Seattle, WA → Phoenix, AZ | 1,427.90 mi | 5.03 s | 108 ms |

These measurements show the observed behaviour of the tested requests only. They should not be presented as an SLA or as proof that every route will complete within the same time.

## Tests

Run the Django system check and full automated test suite:

```powershell
python manage.py check
python manage.py test
```

The suite uses Django's test runner and mocks external HTTP requests; tests should not need a live Geoapify key or make real API calls.

The GitHub Actions workflow in `.github/workflows/tests.yml` runs the system check and test suite on pushes to `main` / `feature/**` and pull requests targeting `main`.

## Demo and submission runbook

### Full backend demonstration

[Watch the complete Route Fuel Optimizer demonstration on YouTube](https://youtu.be/Mp4wN-QPp0I)

This extended walkthrough covers API requests and responses, short- and long-distance routes, fuel-stop optimisation, data integration, performance, caching, and automated testing.

### Short technical presentation

[Watch the 5-minute project overview on Loom](https://www.loom.com/share/c0734add16cb4b79a3d922731e6984cf)

For the recording checklist, suggested walkthrough structure, demonstration requests, and final submission evidence checklist, see [the demo and submission guide](docs/demo-and-submission.md).

## Repository conventions

`.editorconfig` defines consistent UTF-8 encoding, LF line endings, final newlines, and indentation for Python and configuration files. `requirements.txt` is the dependency source of truth for this repository.

## Limitations and operational notes

- The geocoding request is restricted to US results; the application is intended for US journeys.
- Fuel prices are limited to the supplied assessment dataset.
- The dataset contains one retail-price field per station; prices are not separated by fuel grade.
- OSM review candidates can be used for mapping before manual verification. Their coordinates may be provisional.
- OSM ways are represented by an approximate mean of their node vertices during extraction; this is not a true polygon centroid.
- Optimality is limited to the route-positioned candidate stations and the documented fuel model (see [stop-count and price preferences](#stop-count-and-price-preferences)). It does not make incomplete station data complete or provisional coordinates accurate.
- Consumed-fuel cost is a market-price estimate, not a historical receipt value.
- A backup station is not a complete replacement plan for every downstream stop; recalculate after using one.
- SQLite is configured by default. Production deployment should use a production-appropriate database, shared cache, secure secret management, HTTPS, restricted hosts, and Django's deployment checklist.
- `DEBUG` is off by default; set `DJANGO_DEBUG=true` for local development. `DJANGO_ALLOWED_HOSTS` defaults to `localhost,127.0.0.1`.
- Anonymous requests are limited to 30 per minute per client by default (`ROUTE_RATE_LIMIT`).
- Errors return 400 for invalid input, 422 for an address with no US match, 429 when throttled, 502 for a Geoapify failure and 500 for an internal planning failure.
- Route position cache entries expire after 7 days and are capped at 200.
- `fuel_type` is informational and does not change prices or the plan.
- This repository contains the backend API; a frontend is outside its current scope.

## License

No license has been specified for this repository.