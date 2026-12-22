"""Find safe backup stations for each planned fuel stop."""

from bisect import bisect_left, bisect_right
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    FUEL_COMPARISON_TOLERANCE,
    MAX_ALTERNATIVES_PER_STOP,
    leg_miles,
    round_purchase_up,
)


def _get_alternative_context(
    *,
    stop_index: int,
    planned_stops: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    destination_reserve_gallons: float,
) -> dict[str, float]:
    """Describe the route interval and available fuel for one backup stop."""
    previous_stop = planned_stops[stop_index - 1] if stop_index else None
    next_stop = (
        planned_stops[stop_index + 1]
        if stop_index + 1 < len(planned_stops)
        else None
    )

    return {
        "previous_detour": (
            previous_stop.get("distance_from_route_miles", 0.0)
            if previous_stop
            else 0.0
        ),
        "next_detour": (
            next_stop.get("distance_from_route_miles", 0.0) if next_stop else 0.0
        ),
        "previous_route_distance": (
            previous_stop["route_distance_miles"] if previous_stop else 0.0
        ),
        "previous_departure_fuel": (
            previous_stop["estimated_departure_fuel_gallons"]
            if previous_stop
            else current_fuel_gallons
        ),
        "next_route_distance": (
            next_stop["route_distance_miles"]
            if next_stop
            else route_distance_miles
        ),
        "required_arrival_reserve": (
            destination_reserve_gallons
            if next_stop is None
            else MINIMUM_FUEL_RESERVE_GALLONS
        ),
    }


def _evaluate_alternative(
    *,
    station: dict[str, Any],
    planned_station_id: int,
    context: dict[str, float],
    tank_capacity_gallons: float,
    lower_mpg: float,
) -> dict[str, Any] | None:
    """Return a backup station only when both adjacent legs are fuel-safe."""
    if station.get("station_id") == planned_station_id:
        return None

    station_distance = station["route_distance_miles"]
    previous_distance = context["previous_route_distance"]
    next_distance = context["next_route_distance"]

    # A backup must preserve the planned order of stops.
    if not previous_distance < station_distance < next_distance:
        return None

    distance_from_previous = station_distance - previous_distance
    arrival_fuel = (
        context["previous_departure_fuel"]
        - (
            distance_from_previous
            + context["previous_detour"]
            + station.get("distance_from_route_miles", 0.0)
        )
        / lower_mpg
    )
    if (
        arrival_fuel + FUEL_COMPARISON_TOLERANCE
        < MINIMUM_FUEL_RESERVE_GALLONS
    ):
        return None

    next_leg_distance = next_distance - station_distance
    required_departure_fuel = (
        (
            next_leg_distance
            + station.get("distance_from_route_miles", 0.0)
            + context["next_detour"]
        )
        / lower_mpg
        + context["required_arrival_reserve"]
    )
    if (
        required_departure_fuel
        > tank_capacity_gallons + FUEL_COMPARISON_TOLERANCE
    ):
        return None

    raw_purchase = max(0.0, required_departure_fuel - arrival_fuel)
    if raw_purchase <= FUEL_COMPARISON_TOLERANCE:
        return None

    purchase_quantity = round_purchase_up(raw_purchase)
    available_tank_space = tank_capacity_gallons - arrival_fuel
    if (
        purchase_quantity
        > available_tank_space + FUEL_COMPARISON_TOLERANCE
    ):
        return None

    return {
        "station_id": station.get("station_id"),
        "name": station.get("name"),
        "address": station.get("address"),
        "latitude": station.get("latitude"),
        "longitude": station.get("longitude"),
        "city": station.get("city"),
        "state": station.get("state"),
        "retail_price": round(station["_price"], 4),
        "route_distance_miles": round(station_distance, 2),
        "distance_from_previous_stop_miles": round(
            distance_from_previous,
            2,
        ),
        "estimated_arrival_fuel_gallons": round(arrival_fuel, 2),
        "recommended_purchase_gallons": purchase_quantity,
    }


def _find_alternatives_for_stop(
    *,
    planned_stop: dict[str, Any],
    stations: list[dict[str, Any]],
    context: dict[str, float],
    tank_capacity_gallons: float,
    lower_mpg: float,
) -> list[dict[str, Any]]:
    """Collect, rank, and limit safe replacements for one planned stop."""
    route_distances = [station["route_distance_miles"] for station in stations]
    start_index = bisect_right(
        route_distances, context["previous_route_distance"]
    )
    end_index = bisect_left(
        route_distances, context["next_route_distance"]
    )

    alternatives = []
    for station in stations[start_index:end_index]:
        alternative = _evaluate_alternative(
            station=station,
            planned_station_id=planned_stop["station_id"],
            context=context,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
        )
        if alternative is not None:
            alternatives.append(alternative)

    alternatives.sort(key=lambda item: item["retail_price"])
    return alternatives[:MAX_ALTERNATIVES_PER_STOP]


def build_alternatives(
    planned_stops: list[dict[str, Any]],
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    destination_reserve_gallons: float,
) -> list[dict[str, Any]]:
    """Build safe backup-station lists, one list for each planned stop."""
    # Stations are prepared in route order by the optimizer. Sorting here as
    # well keeps this helper correct when called independently in tests or
    # from another service.
    stations = sorted(
        stations, key=lambda item: item["route_distance_miles"]
    )
    results = []
    for index, planned_stop in enumerate(planned_stops):
        context = _get_alternative_context(
            stop_index=index,
            planned_stops=planned_stops,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            destination_reserve_gallons=destination_reserve_gallons,
        )
        alternatives = _find_alternatives_for_stop(
            planned_stop=planned_stop,
            stations=stations,
            context=context,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
        )
        results.append(
            {
                "planned_station_id": planned_stop["station_id"],
                "alternatives": alternatives,
            }
        )
    return results
