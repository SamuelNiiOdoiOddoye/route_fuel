"""Orchestrate route retrieval, station positioning, and fuel-stop planning."""

import hashlib
import json
import logging
from time import perf_counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from django.utils import timezone

from fuel_optimizer.models import RouteStationPositionCache
from fuel_optimizer.services.fuel_calculator import (
    FuelCalculationError,
    calculate_fuel_consumption,
    calculate_mpg_estimates,
    meters_to_miles,
)
from fuel_optimizer.services.geocoding import (
    AddressNotFoundError,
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

ROUTE_POSITION_CACHE_AGE = timedelta(days=7)
ROUTE_POSITION_CACHE_MAX_ENTRIES = 200


class RoutePlanningError(Exception):
    """Raised when a route plan cannot be generated."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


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
        distance_miles, mpg_estimates["average_mpg"]
    )
    conservative_fuel = calculate_fuel_consumption(
        distance_miles, mpg_estimates["lower_mpg"]
    )
    return mpg_estimates, expected_fuel, conservative_fuel


def _route_cache_key(route_geometry: dict[str, Any]) -> str:
    """Create a stable key for the route geometry alone."""
    route_payload = json.dumps(
        route_geometry, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(route_payload.encode("utf-8")).hexdigest()


def _position_station_candidates(
    route_geometry: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load complete saved route data or calculate and persist it once."""
    route_key = _route_cache_key(route_geometry)
    cached = (
        RouteStationPositionCache.objects
        .filter(
            route_key=route_key,
            updated_at__gte=timezone.now() - ROUTE_POSITION_CACHE_AGE,
        )
        .values_list("positions", flat=True)
        .first()
    )

    # New cache entries store both source stations and route projections.
    # This means repeat requests do not query, rank, deduplicate, or hash
    # thousands of OSM candidate rows again.
    if isinstance(cached, dict):
        usable = cached.get("usable_stations")
        positioned = cached.get("positioned_stations")
        if isinstance(usable, list) and isinstance(positioned, list):
            logger.info(
                "route_station_cache=hit usable=%d positioned=%d",
                len(usable),
                len(positioned),
            )
            return usable, positioned

    logger.info("route_station_cache=miss")
    usable_stations = get_usable_fuel_stations()
    positioned_stations = project_stations_to_route(
        stations=usable_stations,
        route_geometry=route_geometry,
    )
    RouteStationPositionCache.objects.update_or_create(
        route_key=route_key,
        defaults={
            "station_signature": "dataset-v1",
            "positions": {
                "usable_stations": usable_stations,
                "positioned_stations": positioned_stations,
            },
        },
    )
    _prune_route_position_cache()
    return usable_stations, positioned_stations


def _prune_route_position_cache() -> None:
    """Delete expired entries, then the oldest ones beyond the size limit."""
    RouteStationPositionCache.objects.filter(
        updated_at__lt=timezone.now() - ROUTE_POSITION_CACHE_AGE
    ).delete()
    surplus = list(
        RouteStationPositionCache.objects
        .order_by("-updated_at")
        .values_list("pk", flat=True)[ROUTE_POSITION_CACHE_MAX_ENTRIES:]
    )
    if surplus:
        RouteStationPositionCache.objects.filter(pk__in=surplus).delete()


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
            origin, destination
        )
        logger.info(
            "route_preview_timing stage=geocoding duration_ms=%.1f",
            (perf_counter() - stage_started) * 1000,
        )

        stage_started = perf_counter()
        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )
        logger.info(
            "route_preview_timing stage=driving_route duration_ms=%.1f",
            (perf_counter() - stage_started) * 1000,
        )
        distance_miles = meters_to_miles(route["distance_meters"])
        mpg_estimates, expected_fuel, conservative_fuel = (
            _calculate_route_fuel(distance_miles, fuel_economy_mpg)
        )
        stage_started = perf_counter()
        usable_stations, positioned_stations = _position_station_candidates(
            route["geometry"]
        )
        logger.info(
            "route_preview_timing stage=station_positions duration_ms=%.1f "
            "usable=%d positioned=%d",
            (perf_counter() - stage_started) * 1000,
            len(usable_stations),
            len(positioned_stations),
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
        logger.info(
            "route_preview_timing stage=stop_optimizer duration_ms=%.1f",
            (perf_counter() - stage_started) * 1000,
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
        logger.info(
            "route_preview_timing stage=response_build duration_ms=%.1f",
            (perf_counter() - stage_started) * 1000,
        )
        logger.info(
            "route_preview_timing stage=total duration_ms=%.1f",
            (perf_counter() - request_started) * 1000,
        )
        return response
    except AddressNotFoundError as exc:
        raise RoutePlanningError(str(exc), 422) from exc
    except (GeocodingError, GeoapifyError) as exc:
        raise RoutePlanningError(str(exc), 502) from exc
    except (
        FuelCalculationError,
        RouteGeometryError,
        StopOptimizationError,
    ) as exc:
        logger.exception("route planning failed")
        raise RoutePlanningError(str(exc), 500) from exc
