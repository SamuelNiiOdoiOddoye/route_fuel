
"""
Coordinates route generation, fuel calculations, station matching,
and fuel-stop optimization.

Data sources:
- Geoapify: address geocoding and driving route geometry.
- OpenStreetMap: fuel-station candidate coordinates.
- Assessment CSV: original fuel prices.

Fuel prices are never obtained from Geoapify or OpenStreetMap.
OSM candidate locations may be unverified; their status is disclosed.
"""

from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    calculate_fuel_consumption,
    calculate_mpg_estimates,
    meters_to_miles,
)
from fuel_optimizer.services.geocoding import (
    geocode_address,
    GeocodingError,
)
from fuel_optimizer.services.geoapify import (
    get_driving_route,
    GeoapifyError,
    find_fuel_stations_along_route,
)
from fuel_optimizer.services.route_geometry import (
    project_stations_to_route,
    RouteGeometryError,
)
from fuel_optimizer.services.station_data import (
    get_usable_fuel_stations,
)
from fuel_optimizer.services.stop_optimizer import (
    optimize_fuel_stops,
    StopOptimizationError,
)


class RoutePlanningError(Exception):
    """Raised when a route plan cannot be generated."""


def plan_route(
    origin: str,
    destination: str,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int,
    station_price_preference: str,
) -> dict[str, Any]:
    """
    Generate a route preview and optimize its fuel stops.

    Expected fuel consumption uses average MPG.
    Fuel safety checks use conservative lower-bound MPG.

    Accepted and unverified OSM candidates can be used, but their
    verification status is preserved in the station data.
    Fuel prices always come from the original assessment dataset.
    """

    try:
        # 1. Resolve the origin and destination.
        origin_location = geocode_address(origin)
        destination_location = geocode_address(destination)

        # 2. Retrieve the driving route from Geoapify.
        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )

        distance_miles = meters_to_miles(
            route["distance_meters"]
        )

        # 3. Calculate expected and conservative fuel consumption.
        mpg_estimates = calculate_mpg_estimates(
            fuel_economy_mpg
        )

        expected_fuel = calculate_fuel_consumption(
            distance_miles,
            mpg_estimates["average_mpg"],
        )

        conservative_fuel = calculate_fuel_consumption(
            distance_miles,
            mpg_estimates["lower_mpg"],
        )

        # 4. Retrieve assessment-priced stations with OSM locations.
        usable_stations = get_usable_fuel_stations()

        verified_station_count = sum(
            1
            for station in usable_stations
            if station["location_verified"]
        )

        unverified_station_count = (
            len(usable_stations) - verified_station_count
        )

        # 5. Project candidate locations onto the driving route.
        positioned_stations = project_stations_to_route(
            stations=usable_stations,
            route_geometry=route["geometry"],
        )

        positioned_verified_count = sum(
            1
            for station in positioned_stations
            if station["location_verified"]
        )

        positioned_unverified_count = (
            len(positioned_stations) - positioned_verified_count
        )

        # 6. Optimize the requested number of fuel stops.
        fuel_stop_plan = optimize_fuel_stops(
            stations=positioned_stations,
            route_distance_miles=distance_miles,
            fuel_economy_mpg=fuel_economy_mpg,
            tank_capacity_gallons=tank_capacity_gallons,
            current_fuel_gallons=current_fuel_gallons,
            desired_remaining_fuel_gallons=(
                desired_remaining_fuel_gallons
            ),
            target_stop_count=target_stop_count,
            station_price_preference=station_price_preference,
        )

        # 7. Retrieve live Geoapify station candidates for reference.
        # These candidates have no assessment-price association and
        # are not passed to the optimizer.
        live_station_candidates = find_fuel_stations_along_route(
            route_geometry=route["geometry"],
        )

        # 8. Assemble the response.
        return {
            "origin": {
                "input": origin,
                "formatted_address": origin_location[
                    "formatted_address"
                ],
                "latitude": origin_location["latitude"],
                "longitude": origin_location["longitude"],
            },
            "destination": {
                "input": destination,
                "formatted_address": destination_location[
                    "formatted_address"
                ],
                "latitude": destination_location["latitude"],
                "longitude": destination_location["longitude"],
            },
            "route": {
                "distance_miles": round(distance_miles, 2),
                "duration_seconds": route["time_seconds"],
                "geometry": route["geometry"],
                "polyline6": route.get("polyline6"),
            },
            "fuel_estimates": {
                **mpg_estimates,
                "expected_consumption_gallons": round(
                    expected_fuel,
                    2,
                ),
                "conservative_consumption_gallons": round(
                    conservative_fuel,
                    2,
                ),
            },
            "fuel_stop_plan": fuel_stop_plan,
            "station_data": {
                "priced_station_count": len(usable_stations),
                "verified_location_count": verified_station_count,
                "unverified_location_count": unverified_station_count,
                "positioned_station_count": len(positioned_stations),
                "positioned_verified_count": positioned_verified_count,
                "positioned_unverified_count": positioned_unverified_count,
                "live_candidate_count": len(live_station_candidates),
                "price_source": "Original assessment CSV dataset",
                "location_source": "OpenStreetMap candidate coordinates",
                "location_accuracy_note": (
                    "OSM candidate coordinates are used as supplied. "
                    "Some locations are unverified and may be approximate. "
                    "Location confidence scores are heuristic, not "
                    "statistical probabilities. Verify a station before "
                    "relying on its location for an actual journey."
                ),
                "live_candidate_note": (
                    "Live Geoapify station candidates are location "
                    "references only. They are not matched to assessment "
                    "fuel prices and are excluded from optimization."
                ),
            },
        }

    except (
        GeocodingError,
        GeoapifyError,
        RouteGeometryError,
        StopOptimizationError,
    ) as exc:
        raise RoutePlanningError(str(exc)) from exc
