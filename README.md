# Route Fuel Optimizer

A Django REST Framework API for planning fuel-efficient road journeys across the United States.

The API calculates fuel requirements, evaluates assessment-priced fuel stations with OpenStreetMap candidate coordinates, and recommends fuel stops while prioritizing safe reachability and cost.

## Technology Stack

- Python 3.13
- Django 6.1 and Django REST Framework
- SQLite
- Geoapify Geocoding and Routing APIs
- OpenStreetMap station-location data
- Shapely and PyShp for geospatial processing

## Features

- Geocodes journey origins and destinations concurrently.
- Retrieves driving routes and returns route geometry as GeoJSON.
- Defaults to 10 MPG and a 500-mile full-tank range (50 gallons at 10 MPG); vehicle values can be overridden.
- Automatically compares feasible stop counts and selects the lowest-cost plan when no stop count is supplied.
- Supports an explicit target stop count.
- Supports cheapest, moderate, expensive, and no-preference station-price selection.
- Provides alternative stations for planned stops, including coordinates for map markers.
- Returns GeoJSON route, planned-stop, and backup-stop features for map rendering.
- Separates the estimated value of all fuel consumed from the cost of additional fuel purchased at planned stops.
- Uses conservative MPG for fuel safety and enforces at least one gallon of reserve.

## Data Sources and Provenance

| Information | Source | Purpose |
| --- | --- | --- |
| Fuel prices | Original assessment CSV dataset | Source of truth for station prices |
| Station coordinates | OpenStreetMap candidates | Geographic positioning of assessment stations |
| Route geometry and distance | Geoapify Routing API | Driving route generation |
| Address coordinates | Geoapify Geocoding API | Origin and destination geocoding |

Fuel prices are never invented or replaced using Geoapify or OpenStreetMap data. Geoapify Places is not called during route planning because its results are not matched to the assessment prices and are not used by the optimizer.

### Station Location Matching

OpenStreetMap candidates are associated with assessment fuel-station records using matching heuristics. Candidates awaiting review can be used, so station locations may be provisional rather than independently verified. Confidence scores are heuristic indicators, not statistical probabilities or proof of station identity. Rejected candidates and ambiguous duplicate OSM assignments are excluded.

## Getting Started

### 1. Clone the repository

```powershell
git clone https://github.com/SamuelNiiOdoiOddoye/route_fuel.git
cd route_fuel
```

### 2. Create a virtual environment

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a .env file in the project root:

```env
DJANGO_SECRET_KEY=your_secure_secret_key
GEOAPIFY_API_KEY=your_geoapify_api_key
```

A Geoapify API key is required for geocoding and routing. Never commit your .env file or expose API keys publicly.

### 5. Initialize the database

```powershell
python manage.py migrate
```

### 6. Prepare station data

The original assessment fuel-price CSV (fuel-prices-for-be-assessment.csv) is included in the repository. Large OpenStreetMap extracts and the prepared station-candidate database are not included.

A fresh installation must import the assessment CSV and prepare/import the OSM station-location candidates before station-based optimization can return useful results. The development database is not transferred by cloning the repository.

### 7. Start the development server

```powershell
python manage.py runserver
```

The development server will be available at http://127.0.0.1:8000/.

## API

### Generate a Route and Fuel-Stop Plan

**Endpoint:** POST /api/route/preview/

**Content-Type:** application/json

Minimal request (defaults are applied):

```json
{
  "origin": "Austin, TX",
  "destination": "Dallas, TX"
}
```

Full request with overrides:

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

### Request Parameters

| Parameter | Description | Default |
| --- | --- | --- |
| origin | Starting US location | Required |
| destination | Destination US location | Required |
| fuel_economy_mpg | Driver-reported fuel economy in US MPG | 10 |
| tank_capacity_gallons | Tank capacity in US gallons; when omitted, derived to preserve a 500-mile full-tank range | 50 at 10 MPG |
| fuel_type | Selected fuel type | regular |
| current_fuel_gallons | Fuel currently in the tank; omitted means full tank | Full tank |
| desired_remaining_fuel_gallons | Desired fuel at destination | 1 |
| target_stop_count | Preferred number of stops; omit or send null for automatic selection | Automatic |
| station_price_preference | Preferred station-price category | cheapest |

Supported fuel types: regular, midgrade, premium, diesel, e85.

Supported station-price preferences: cheapest, moderate, expensive, no_preference.

### Response

A successful response includes:
- Route information and route geometry.
- map_data, a GeoJSON FeatureCollection containing the route, planned stops, and available alternatives with coordinates.
- Expected and conservative fuel consumption.
- fuel_cost_estimates.estimated_cost_of_fuel_consumed, an estimate of the value of all fuel consumed.
- fuel_cost_estimates.estimated_cost_of_starting_fuel_consumed, an estimate of the value of fuel consumed from the starting tank before the first planned stop (or over the full journey when no stop is needed).
- fuel_stop_plan.summary.estimated_fuel_cost, the estimated additional spend at planned refuelling stops.
- Planned stations and safe alternative stations.
- Vehicle, planning preference, and station provenance information.

The consumed-fuel cost uses the median assessment-dataset price among stations positioned along the route. It is a market-price estimate, not the historical receipt price of fuel already in the tank. Stop-purchase expenditure is reported separately.

Alternative stations are checked as replacements for their corresponding planned stop and for reachability to the next planned stop. If a backup is used, recalculate the remaining journey using the actual location and fuel level because downstream purchase quantities may change.

HTTP status codes:
- 200: route-planning request processed successfully.
- 400: invalid or incomplete request.
- 502: external geocoding, routing, or route-planning dependency failed.

### PowerShell Example

```powershell
$body = @{
    origin = "Austin, TX"
    destination = "Dallas, TX"
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/route/preview/" -Method Post -ContentType "application/json" -Body $body
```

## Fuel-Planning Logic

### Fuel Economy Variation

The optimizer models a default 5% variation around the driver's reported MPG. For a reported 25 MPG, the lower, average, and upper estimates are 23.75, 25, and 26.25 MPG. Expected consumption uses average MPG; fuel-safety checks use lower MPG.

### Stop-Count Optimization

When a target count is supplied, it is treated as a target. If infeasible, a nearby feasible count is selected. When omitted, feasible stop counts are compared and the lowest-cost plan found within the bounded search is selected using the chosen price preference. Fuel safety takes priority. Search is bounded to at most eight stops and 50,000 combinations per stop count.

### Minimum Fuel Reserve

The optimizer enforces at least one US gallon of reserve. A higher requested destination reserve takes precedence. Purchase quantities are rounded upward to hundredths of a gallon.

## Application Structure

The backend is organized by responsibility so route orchestration, external
integrations, domain calculations, and response formatting can be tested
independently.

| Module | Responsibility |
| --- | --- |
| `views.py` | HTTP request/response handling |
| `serializers.py` | Request validation and dependent defaults |
| `services/route_planner.py` | Coordinates the route-planning workflow |
| `services/geocoding.py` | Geoapify address lookup, validation, and cache |
| `services/geoapify.py` | Geoapify routing and optional Places adapter |
| `services/route_geometry.py` | Projects station coordinates onto route geometry |
| `services/station_data.py` | Loads CSV-priced stations and eligible OSM locations |
| `services/fuel_calculator.py` | Fuel, range, MPG, and distance calculations |
| `services/stop_optimizer_validation.py` | Validates and normalizes optimizer inputs |
| `services/stop_plan_evaluation.py` | Validates stations and evaluates one proposed stop sequence |
| `services/stop_plan_search.py` | Searches and ranks feasible stop combinations |
| `services/stop_alternatives.py` | Evaluates backup station reachability |
| `services/stop_optimizer_response.py` | Builds feasible and infeasible optimizer responses |
| `services/route_costs.py` | Estimates consumed-fuel value from assessment prices |
| `services/route_map.py` | Serializes route and station features as GeoJSON |
| `services/route_response.py` | Assembles the route-preview response |

Functions should have one clear responsibility. The route planner and stop
optimizer are orchestration layers; calculations, validation, search,
integration, and serialization belong in their dedicated modules.

## Automated Tests

Tests use Django's test runner and mock external HTTP requests. The suite
covers request defaults and validation, fuel calculations, route planning,
Geoapify/geocoding response handling and caching, station provenance,
route geometry, stop optimization, backup stations, and response
serialization.

Run the full suite:

```powershell
python manage.py check
python manage.py test
```

Tests do not require a live Geoapify API key or make real external requests.
The GitHub Actions workflow runs the Django system check and test suite for
pull requests targeting `main`.

## External API Efficiency

- Origin and destination geocoding requests run concurrently.
- Successful geocoding results are cached for 24 hours.
- Successful route results are cached for 6 hours.
- The planner makes no separate Places API lookup.
- The cache uses Django's default in-process backend. Entries are cleared when the process restarts; deployments with multiple workers should configure a shared cache backend.

## Current Limitations

- The current geocoding and routing configuration is intended for US journeys.
- Fuel prices are limited to the original assessment dataset.
- The assessment CSV is included, but large OSM source files and prepared candidate database are not distributed with the repository.
- OSM candidate coordinates are provisional where not independently verified.
- The assessment dataset provides one retail-price field; selecting a fuel type does not currently filter separate grade-specific price records.
- The consumed-fuel cost is an estimate, not a historical receipt value.
- Alternative stops require recalculation of the remaining plan after use.
- The project currently uses SQLite.
- This repository provides a backend API; a separate frontend is outside the backend scope.

## Running Tests

```powershell
python manage.py test
```

## License

No license has been specified for this repository.
