# Route Fuel Optimizer

A Django REST Framework API for planning fuel-efficient road journeys across the United States. The application calculates fuel requirements, evaluates available fuel stations, and recommends refuelling stops based on vehicle specifications, fuel requirements, and station-price preferences.

## Technology

- Python 3.13
- Django 6.1
- Django REST Framework
- SQLite
- Geoapify Routing and Geocoding APIs
- OpenStreetMap station-location data
- Shapely and PyShp for geospatial processing

## Features

- Geocodes journey origins and destinations.
- Retrieves driving routes and route distances.
- Converts route distances into miles.
- Calculates expected and conservative fuel consumption.
- Accounts for variation in real-world fuel economy.
- Evaluates fuel stops against tank capacity and fuel reserves.
- Supports a driver-selected target number of stops.
- Supports cheapest, moderate, expensive, and no-preference station-price selection.
- Provides alternative station candidates for planned stops.
- Reports when a fuel-safe plan cannot be found.
- Separates assessment fuel prices from third-party location data.

## Data Sources

The application deliberately separates fuel prices, station locations, and route information.

| Information                      | Source                            | Purpose                         |
| -------------------------------- | --------------------------------- | ------------------------------- |
| Fuel prices                      | Original assessment CSV dataset   | Source of truth for fuel prices |
| Station coordinates              | Accepted OpenStreetMap candidates | Positioning assessment stations |
| Route geometry and distance      | Geoapify                          | Driving route generation        |
| Supplementary station candidates | Geoapify Places API               | Additional location references  |

Fuel prices are never invented or replaced using Geoapify or OpenStreetMap data.

OSM matches are not automatically accepted. Only explicitly accepted candidates are eligible for fuel-stop optimization. Matching confidence scores are heuristic review indicators, not statistical probabilities or proof of station identity.

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/SamuelNiiOdoiOddoye/route_fuel.git
cd route_fuel
```

### 2. Create a virtual environment

Windows PowerShell:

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

Create a `.env` file in the project root:

```env
DJANGO_SECRET_KEY=your_secure_secret_key
GEOAPIFY_API_KEY=your_geoapify_api_key
```

Never commit your `.env` file or expose API keys publicly.

### 5. Initialize the database

```powershell
python manage.py migrate
```

### 6. Start the development server

```powershell
python manage.py runserver
```

The development server will be available at:

`http://127.0.0.1:8000/`

## API Documentation

### Generate a Route and Fuel-Stop Plan

**Endpoint:** `POST /api/route/preview/`

**Content-Type:** `application/json`

Example request:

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

| Parameter                        | Description                                    |
| -------------------------------- | ---------------------------------------------- |
| `origin`                         | Starting location                              |
| `destination`                    | Destination location                           |
| `fuel_economy_mpg`               | Driver-reported vehicle fuel economy in US MPG |
| `tank_capacity_gallons`          | Vehicle tank capacity in US gallons            |
| `fuel_type`                      | Selected fuel type                             |
| `current_fuel_gallons`           | Fuel currently in the tank                     |
| `desired_remaining_fuel_gallons` | Desired fuel remaining at the destination      |
| `target_stop_count`              | Driver's preferred number of refuelling stops  |
| `station_price_preference`       | Preferred station-price category               |

Supported fuel types:

- `regular`
- `midgrade`
- `premium`
- `diesel`
- `e85`

Supported station-price preferences:

- `cheapest`
- `moderate`
- `expensive`
- `no_preference`

### Example PowerShell Request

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

### Response Behavior

A successful response includes route information, fuel estimates, vehicle details, planning preferences, fuel-stop optimization results, and station-data availability information.

Check the returned plan's `feasible` field before treating a result as a usable fuel-stop plan.

HTTP status codes:

| Status            | Meaning                                                             |
| ----------------- | ------------------------------------------------------------------- |
| `200 OK`          | Route-planning request processed successfully                       |
| `400 Bad Request` | Invalid or incomplete request data                                  |
| `502 Bad Gateway` | An external routing, geocoding, or route-planning dependency failed |

## Fuel-Planning Logic

### Fuel Economy Variation

The optimizer models a configurable 5% variation around the driver's reported MPG.

For a reported fuel economy of 25 MPG:

- Lower estimate: 23.75 MPG
- Average estimate: 25 MPG
- Upper estimate: 26.25 MPG

Expected fuel consumption and cost estimates use average MPG. Conservative fuel-reachability calculations use lower MPG.

The 5% allowance is a modelling assumption, not a guarantee of actual vehicle performance.

### Minimum Fuel Reserve

The optimizer enforces a minimum planning reserve of one US gallon. If the driver requests a higher destination reserve, that higher value is used.

This is an application planning constraint, not a universal safety guarantee.

### Stop-Count Optimization

The driver's requested stop count is treated as a target.

The optimizer attempts to find a feasible plan using the requested number of stops. If that count is not feasible, it searches for a nearby feasible alternative.

Fuel safety takes priority over the requested stop count and station-price preference.

## Project Structure

```text
route_fuel/
├── fuel_optimizer/
│   ├── services/
│   │   ├── fuel_calculator.py
│   │   ├── geocoding.py
│   │   ├── geoapify.py
│   │   ├── route_geometry.py
│   │   ├── route_planner.py
│   │   ├── station_data.py
│   │   ├── stop_optimizer.py
│   │   ├── match_osm_candidates.py
│   │   └── build_osm_confidence_map.py
│   ├── serializers.py
│   ├── views.py
│   ├── urls.py
│   └── tests.py
├── route_fuel/
│   ├── settings.py
│   └── urls.py
├── data/
├── manage.py
├── requirements.txt
├── Pipfile
└── README.md
```

## Running Tests

Run the application test suite:

```powershell
python manage.py test fuel_optimizer -v 1
```

The current test suite covers:

- API request validation and response behavior.
- Fuel consumption and MPG variation calculations.
- Route geometry and station projection.
- Station-data handling.
- Route-planning behavior.
- Fuel-stop optimization and feasibility.

## Current Limitations

- The current geocoding and routing configuration is intended for US journeys.
- Fuel prices are limited to the original assessment dataset.
- Only explicitly accepted OSM station matches are eligible for optimization.
- OSM confidence categories do not independently verify station identity.
- Geoapify-discovered station candidates are not automatically matched to assessment fuel prices.
- The project currently uses SQLite.
- A fresh installation requires the assessment dataset and accepted station-location records to be populated before station-based optimization can produce useful results.
- The current implementation provides a backend API; a frontend is outside the scope of this backend implementation.

## License

Develop
