"""Orchestrate route retrieval, station positioning, and fuel-stop planning.

This module coordinates focused services. It does not implement GeoJSON
serialization, fuel-cost estimation, geocoding, or station-selection rules.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fuel_optimizer.models import RouteStationPositionCache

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


class RoutePlanningError(Exception):
    """Raised when a route plan cannot be generated."""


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


def _build_route_position_cache_keys(
    route_geometry: dict[str, Any],
    stations: list[dict[str, Any]],
) -> tuple[str, str]:
    """Build stable keys for route geometry and the current station locations."""
    route_payload = json.dumps(
        route_geometry,
        sort_keys=True,
        separators=(",", ":"),
    )
    station_locations = [
        (
            station.get("candidate_id"),
            station.get("latitude"),
            station.get("longitude"),
        )
        for station in stations
    ]
    station_payload = json.dumps(
        station_locations,
        separators=(",", ":"),
    )
    route_key = hashlib.sha256(route_payload.encode("utf-8")).hexdigest()
    station_signature = hashlib.sha256(
        station_payload.encode("utf-8")
    ).hexdigest()
    return route_key, station_signature


def _position_station_candidates(
    route_geometry: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reuse saved route projections, calculating them only for a new route."""
    usable_stations = get_usable_fuel_stations()
    route_key, station_signature = _build_route_position_cache_keys(
        route_geometry,
        usable_stations,
    )

    cached_positions = (
        RouteStationPositionCache.objects
        .filter(
            route_key=route_key,
            station_signature=station_signature,
        )
        .values_list("positions", flat=True)
        .first()
    )

    if cached_positions is not None:
        positions_by_candidate = {
            item["candidate_id"]: item
            for item in cached_positions
        }
        positioned_stations = []

        for station in usable_stations:
            position = positions_by_candidate.get(station["candidate_id"])
            if position is None:
                continue

            positioned_station = dict(station)
            positioned_station.update(
                {
                    "route_distance_miles": position[
                        "route_distance_miles"
                    ],
                    "distance_from_route_miles": position[
                        "distance_from_route_miles"
                    ],
                }
            )
            positioned_stations.append(positioned_station)

        positioned_stations.sort(
            key=lambda item: item["route_distance_miles"]
        )
        return usable_stations, positioned_stations

    positioned_stations = project_stations_to_route(
        stations=usable_stations,
        route_geometry=route_geometry,
    )

    saved_positions = [
        {
            "candidate_id": station["candidate_id"],
            "route_distance_miles": station["route_distance_miles"],
            "distance_from_route_miles": station[
                "distance_from_route_miles"
            ],
        }
        for station in positioned_stations
    ]

    RouteStationPositionCache.objects.update_or_create(
        route_key=route_key,
        defaults={
            "station_signature": station_signature,
            "positions": saved_positions,
        },
    )

    return usable_stations, positioned_stations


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
    """Generate a route preview and its fuel-stop recommendation.

    Expected consumption uses average MPG; reachability is checked using
    conservative lower-bound MPG. Fuel prices come only from the assessment
    dataset, while station coordinates come from OpenStreetMap candidates.
    """
    try:
        origin_location, destination_location = _geocode_endpoints(
            origin,
            destination,
        )

        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )
        distance_miles = meters_to_miles(route["distance_meters"])

        mpg_estimates, expected_fuel, conservative_fuel = (
            _calculate_route_fuel(distance_miles, fuel_economy_mpg)
        )

        usable_stations, positioned_stations = _position_station_candidates(
            route["geometry"]
        )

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

        return build_route_response(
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

    except (
        FuelCalculationError,
        GeocodingError,
        GeoapifyError,
        RouteGeometryError,
        StopOptimizationError,
    ) as exc:
        raise RoutePlanningError(str(exc)) from exc
