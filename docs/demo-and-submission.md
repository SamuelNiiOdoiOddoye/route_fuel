# Demo and submission runbook

This guide is a practical checklist for recording a short technical walkthrough of the Route Fuel Optimizer backend.

## Before recording

- [ ] Pull the latest submission branch into the local working copy after its review and merge.
- [ ] Activate the Python 3.13 virtual environment.
- [ ] Confirm `.env` contains a valid `DJANGO_SECRET_KEY` and `GEOAPIFY_API_KEY`. Never show or read these values on camera.
- [ ] Run database migrations if needed: `python manage.py migrate`.
- [ ] Confirm the assessment CSV and the prepared OSM candidate data are loaded in the local database.
- [ ] Run `python manage.py check` and `python manage.py test`; record the actual output and test count for the submission notes.
- [ ] Start the API with `python manage.py runserver 9000`.
- [ ] Open the Postman collection or saved request for `POST http://127.0.0.1:9000/api/route/preview/`.
- [ ] Close unrelated applications and hide terminal tabs, notifications, credentials, and personal files.

## Suggested 4–6 minute walkthrough

### 1. Introduce the problem (30–45 seconds)

Explain that the backend accepts a US origin and destination plus vehicle fuel information, retrieves a driving route, and plans safe fuel stops using the assessment's station-price data.

### 2. Explain the architecture (45–60 seconds)

Show the repository and briefly identify:

- Django REST Framework endpoint and request serializer.
- Geoapify geocoding and routing adapters.
- Assessment CSV prices and OpenStreetMap candidate coordinates.
- Route geometry projection and its geographic grid index.
- Fuel calculator and exact dynamic-programming stop optimizer.

Emphasize the data boundary: assessment CSV supplies station prices; OSM supplies candidate locations; Geoapify supplies endpoint geocoding and route geometry.

### 3. Demonstrate a short route (45–60 seconds)

Send a request such as:

```json
{
  "origin": "Kirkland, WA",
  "destination": "Redmond, WA",
  "fuel_economy_mpg": 10,
  "tank_capacity_gallons": 50
}
```

Show the HTTP status, resolved endpoints, route distance, duration, and route geometry. If showing response timing, distinguish the first request from subsequent cached requests.

### 4. Demonstrate a longer route (60–90 seconds)

Use a longer route such as Seattle, WA → Phoenix, AZ with the same vehicle values. Show that the API returns a route and inspect the actual fuel-plan fields in the response. Explain the selected stops, fuel quantities, feasibility, and price preference only where those fields are present in the captured response.

Do not imply that a station is independently verified if its candidate status is `review`. Point out the provenance/verification fields when discussing station recommendations.

### 5. Explain the optimization guarantees (45–60 seconds)

Describe the route-ordered station graph and dynamic programming:

- Fuel reachability is a hard constraint.
- Conservative MPG is used for safety checks.
- A minimum one-gallon reserve is enforced.
- If a target stop count is infeasible, the nearest feasible count is selected.
- Price preferences rank feasible plans.
- `cheapest` can fill up at a cheap station and buy less at a dearer one later.
- The mathematical optimum applies to the supplied route-positioned candidates and fuel model, not to missing stations or inaccurate provisional coordinates.

### 6. Show verification and close (30–45 seconds)

Show the actual output from:

```powershell
python manage.py check
python manage.py test
```

Mention the measured Postman timings as local observations, not guaranteed response times. Close by showing the README and architecture/data-preparation documentation.

## Submission evidence checklist

- [ ] Public GitHub repository URL is correct and opens without authentication.
- [ ] The final commit/branch is the one being demonstrated.
- [ ] README setup steps match the current dependency file and environment variables.
- [ ] API request and response shown in the video match the current implementation.
- [ ] Test output is captured from the final code revision.
- [ ] No API keys, secret keys, database credentials, or private local paths are visible.
- [ ] No unsupported claims are made about station verification, data completeness, global real-world optimality, or guaranteed latency.
- [ ] Video link and any requested assessment materials are accessible to the reviewer.

## Presenter notes

Keep the recording focused on the backend assessment. Prefer one clean short-route request and one longer-route request over repeatedly showing many similar calls. Spend more time explaining the fuel-safety constraints, exact optimizer, and data provenance than scrolling through raw route coordinates.
