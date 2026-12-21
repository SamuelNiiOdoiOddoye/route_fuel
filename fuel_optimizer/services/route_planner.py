
"""
Coordinates route generation, fuel calculations, station matching,
and fuel-stop optimization.

Data sources:
- Geoapify: address geocoding and driving route geometry.
- OpenStreetMap: accepted fuel-station coordinates.
- Assessment CSV: original fuel prices.

Fuel prices are never obtained from Geoapify or OpenStreetMap.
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

    Only stations with explicitly accepted OSM locations and
    original assessment CSV prices can be used by the optimizer.
    """

    try:
        # ---------------------------------------------------------
        # 1. Resolve the origin and destination addresses.
        # ---------------------------------------------------------
        origin_location = geocode_address(origin)
        destination_location = geocode_address(destination)

        # ---------------------------------------------------------
        # 2. Retrieve the driving route from Geoapify.
        # ---------------------------------------------------------
        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )

        distance_miles = meters_to_miles(
            route["distance_meters"]
        )

        # ---------------------------------------------------------
        # 3. Calculate expected and conservative fuel consumption.
        # ---------------------------------------------------------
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

        # ---------------------------------------------------------
        # 4. Retrieve accepted station locations and original prices.
        # ---------------------------------------------------------
        usable_stations = get_usable_fuel_stations()

        # ---------------------------------------------------------
        # 5. Project accepted stations onto the driving route.
        # ---------------------------------------------------------
        positioned_stations = project_stations_to_route(
            stations=usable_stations,
            route_geometry=route["geometry"],
        )

        # ---------------------------------------------------------
        # 6. Optimize the requested number of fuel stops.
        # ---------------------------------------------------------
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

        # ---------------------------------------------------------
        # 7. Retrieve nearby live station candidates for reference.
        #
        # These locations are not matched to CSV prices and are
        # never passed to the optimizer.
        # ---------------------------------------------------------
        live_station_candidates = find_fuel_stations_along_route(
            route_geometry=route["geometry"],
        )

        # ---------------------------------------------------------
        # 8. Assemble the response.
        # ---------------------------------------------------------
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
                "accepted_priced_station_count": len(
                    usable_stations
                ),
                "positioned_station_count": len(
                    positioned_stations
                ),
                "live_candidate_count": len(
                    live_station_candidates
                ),
                "price_source": (
                    "Original assessment CSV dataset"
                ),
                "location_source": (
                    "Accepted OpenStreetMap candidates"
                ),
                "live_candidate_note": (
                    "Live Geoapify station candidates are "
                    "location references only. They are not "
                    "matched to assessment fuel prices and "
                    "are excluded from optimization."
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
