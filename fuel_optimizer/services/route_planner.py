
"""Orchestrate route retrieval, station positioning, and fuel-stop planning."""

import logging
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    FuelCalculationError,
    calculate_fuel_consumption,
    calculate_mpg_estimates,
    meters_to_miles,
)
from fuel_optimizer.services.geocoding import (
    GeocodingError,
    geocode_address,
)
from fuel_optimizer.services.geoapify import GeoapifyError, get_driving_route
from fuel_optimizer.services.route_geometry import (
    RouteGeometryError,
    project_stations_to_route,
)
from fuel_optimizer.services.route_response import build_route_response
from fuel_optimizer.services.station_data import get_usable_fuel_stations
from fuel_optimizer.services.stop_optimizer import optimize_fuel_stops
from fuel_optimizer.services.stop_optimizer_utils import StopOptimizationError


logger = logging.getLogger(__name__)


class RoutePlanningError(Exception):
    """Raised when a route plan cannot be generated."""


def _log_timing(stage: str, started_at: float, **details: Any) -> None:
    """Log the duration of one route-planning stage."""
    elapsed = perf_counter() - started_at
    logger.info(
        "ROUTE PERFORMANCE | %s | %.3f seconds | %s",
        stage,
        elapsed,
        details,
    )


def _geocode_endpoints(
    origin: str,
    destination: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve both route endpoints concurrently."""
    with ThreadPoolExecutor(max_workers=2) as executor:
        origin_future = executor.submit(geocode_address, origin)
        destination_future = executor.submit(geocode_address, destination)
        return origin_future.result(), destination_future.result()


def _calculate_route_fuel(
    distance_miles: float,
    fuel_economy_mpg: float,
) -> tuple[dict[str, Any], float, float]:
    """Calculate expected and conservative fuel consumption."""
    mpg_estimates = calculate_mpg_estimates(fuel_economy_mpg)
    expected_fuel = calculate_fuel_consumption(
        distance_miles,
        mpg_estimates["average_mpg"],
    )
    conservative_fuel = calculate_fuel_consumption(
        distance_miles,
        mpg_estimates["lower_mpg"],
    )
    return mpg_estimates, expected_fuel, conservative_fuel


def _create_fuel_stop_plan(
    *,
    stations: list[dict[str, Any]],
    distance_miles: float,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int | None,
    station_price_preference: str,
) -> dict[str, Any]:
    """Apply the optimizer to the route's positioned station candidates."""
    return optimize_fuel_stops(
        stations=stations,
        route_distance_miles=distance_miles,
        fuel_economy_mpg=fuel_economy_mpg,
        tank_capacity_gallons=tank_capacity_gallons,
        current_fuel_gallons=current_fuel_gallons,
        desired_remaining_fuel_gallons=desired_remaining_fuel_gallons,
        target_stop_count=target_stop_count,
        station_price_preference=station_price_preference,
    )


def plan_route(
    origin: str,
    destination: str,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int | None,
    station_price_preference: str,
) -> dict[str, Any]:
    """Generate a route preview and its fuel-stop recommendation."""
    request_started = perf_counter()

    try:
        stage_started = perf_counter()
        origin_location, destination_location = _geocode_endpoints(
            origin,
            destination,
        )
        _log_timing("geocoding", stage_started)

        stage_started = perf_counter()
        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )
        _log_timing(
            "driving_route",
            stage_started,
            geometry_type=route["geometry"].get("type"),
            route_coordinates=sum(
                len(segment)
                for segment in (
                    [route["geometry"]["coordinates"]]
                    if route["geometry"].get("type") == "LineString"
                    else route["geometry"]["coordinates"]
                )
            ),
        )

        distance_miles = meters_to_miles(route["distance_meters"])

        mpg_estimates, expected_fuel, conservative_fuel = (
            _calculate_route_fuel(distance_miles, fuel_economy_mpg)
        )

        stage_started = perf_counter()
        usable_stations = get_usable_fuel_stations()
        _log_timing(
            "load_stations",
            stage_started,
            usable_station_count=len(usable_stations),
        )

        stage_started = perf_counter()
        positioned_stations = project_stations_to_route(
            stations=usable_stations,
            route_geometry=route["geometry"],
        )
        _log_timing(
            "project_stations",
            stage_started,
            input_station_count=len(usable_stations),
            positioned_station_count=len(positioned_stations),
        )

        stage_started = perf_counter()
        fuel_stop_plan = _create_fuel_stop_plan(
            stations=positioned_stations,
            distance_miles=distance_miles,
            fuel_economy_mpg=fuel_economy_mpg,
            tank_capacity_gallons=tank_capacity_gallons,
            current_fuel_gallons=current_fuel_gallons,
            desired_remaining_fuel_gallons=desired_remaining_fuel_gallons,
            target_stop_count=target_stop_count,
            station_price_preference=station_price_preference,
        )
        _log_timing(
            "fuel_stop_optimization",
            stage_started,
            positioned_station_count=len(positioned_stations),
            planned_stop_count=len(fuel_stop_plan.get("planned_stops", [])),
        )

        stage_started = perf_counter()
        response = build_route_response(
            origin=origin,
            destination=destination,
            origin_location=origin_location,
            destination_location=destination_location,
            route=route,
            distance_miles=distance_miles,
            mpg_estimates=mpg_estimates,
            expected_fuel=expected_fuel,
            conservative_fuel=conservative_fuel,
            current_fuel_gallons=current_fuel_gallons,
            positioned_stations=positioned_stations,
            usable_stations=usable_stations,
            fuel_stop_plan=fuel_stop_plan,
        )
        _log_timing("build_response", stage_started)

        _log_timing("TOTAL_ROUTE_PLANNING", request_started)
        return response

    except (
        FuelCalculationError,
        GeocodingError,
        GeoapifyError,
        RouteGeometryError,
        StopOptimizationError,
    ) as exc:
        _log_timing("FAILED_ROUTE_PLANNING", request_started)
        raise RoutePlanningError(str(exc)) from exc
