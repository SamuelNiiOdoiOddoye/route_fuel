"""Validate station candidates and evaluate fuel-safe stop sequences."""

import math
from decimal import Decimal, InvalidOperation
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    FUEL_COMPARISON_TOLERANCE,
    StopOptimizationError,
    finite_number as _number,
    normal_intermediate_arrival_fuel,
    round_purchase_up,
)



def _station_price(station: dict[str, Any]) -> float:
    """Read and validate the original assessment dataset price."""

    try:
        price = float(Decimal(str(station["retail_price"])))
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise StopOptimizationError(
            "Every station must have a valid dataset fuel price."
        ) from exc

    if not math.isfinite(price) or price <= 0:
        raise StopOptimizationError(
            "Station fuel prices must be greater than zero."
        )

    return price


def _prepare_stations(
    stations: list[dict[str, Any]],
    route_distance_miles: float,
) -> list[dict[str, Any]]:
    """Validate and sort positioned stations along the route."""

    if not isinstance(stations, list):
        raise StopOptimizationError(
            "Stations must be supplied as a list."
        )

    prepared = []
    seen_station_ids = set()

    for station in stations:
        if not isinstance(station, dict):
            continue

        route_distance = _number(
            station.get("route_distance_miles"),
            "Station route distance",
        )

        if not 0 <= route_distance <= route_distance_miles:
            continue

        price = _station_price(station)
        station_id = station.get("station_id")

        if station_id in seen_station_ids:
            continue

        seen_station_ids.add(station_id)

        detour_distance = _number(
            station.get("distance_from_route_miles", 0),
            "Station distance from route",
        )

        if detour_distance < 0:
            continue

        prepared_station = dict(station)
        prepared_station["route_distance_miles"] = route_distance
        prepared_station["distance_from_route_miles"] = detour_distance
        prepared_station["_price"] = price

        prepared.append(prepared_station)

    prepared.sort(
        key=lambda station: station["route_distance_miles"]
    )

    return prepared


def _evaluate_plan(
    selected_stations: tuple[dict[str, Any], ...],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
) -> dict[str, Any] | None:
    """
    Check a proposed sequence of stops.

    Fuel safety uses lower MPG.

    Intermediate stops must be reached with at least the
    minimum one-gallon reserve.

    The destination must be reached with the driver's
    requested reserve, subject to the application's
    minimum one-gallon reserve.
    """

    starting_fuel_gallons = current_fuel_gallons
    current_fuel = current_fuel_gallons
    previous_route_distance = 0.0
    planned_stops = []
    total_purchase = 0.0
    total_cost = 0.0
    total_expected_consumption = 0.0
    total_conservative_consumption = 0.0

    for index, station in enumerate(selected_stations):
        station_route_distance = station["route_distance_miles"]

        leg_distance = (
            station_route_distance - previous_route_distance
        )

        if leg_distance <= 0:
            return None

        conservative_consumption = leg_distance / lower_mpg
        expected_consumption = leg_distance / average_mpg

        if index == 0:
            arrival_fuel = current_fuel - conservative_consumption
        else:
            # Cent-rounded refuelling makes this remainder independent of
            # the earlier station choices. Keep evaluation and search on
            # the same deterministic fuel state.
            arrival_fuel = normal_intermediate_arrival_fuel(
                station_route_distance,
                starting_fuel_gallons,
                lower_mpg,
            )

        if (
            arrival_fuel + FUEL_COMPARISON_TOLERANCE
            < MINIMUM_FUEL_RESERVE_GALLONS
        ):
            return None

        next_route_distance = (
            selected_stations[index + 1]["route_distance_miles"]
            if index + 1 < len(selected_stations)
            else route_distance_miles
        )

        next_leg_distance = (
            next_route_distance - station_route_distance
        )

        if next_leg_distance <= 0:
            return None

        required_arrival_reserve = (
            destination_reserve_gallons
            if index == len(selected_stations) - 1
            else MINIMUM_FUEL_RESERVE_GALLONS
        )

        next_leg_consumption = next_leg_distance / lower_mpg

        required_departure_fuel = (
            next_leg_consumption + required_arrival_reserve
        )

        if (
            required_departure_fuel
            > tank_capacity_gallons + FUEL_COMPARISON_TOLERANCE
        ):
            return None

        raw_purchase_quantity = max(
            0.0,
            required_departure_fuel - arrival_fuel,
        )

        if raw_purchase_quantity <= FUEL_COMPARISON_TOLERANCE:
            return None

        # Always round the purchase upward, never downward.
        purchase_quantity = round_purchase_up(
            raw_purchase_quantity
        )

        available_tank_space = tank_capacity_gallons - arrival_fuel

        if (
            purchase_quantity
            > available_tank_space + FUEL_COMPARISON_TOLERANCE
        ):
            return None

        departure_fuel = arrival_fuel + purchase_quantity
        station_price = station["_price"]
        purchase_cost = purchase_quantity * station_price

        planned_stops.append(
            {
                "station_id": station.get("station_id"),
                "name": station.get("name"),
                "address": station.get("address"),
                "latitude": station.get("latitude"),
                "longitude": station.get("longitude"),
                "city": station.get("city"),
                "state": station.get("state"),
                "retail_price": round(station_price, 4),
                "route_distance_miles": round(
                    station_route_distance,
                    2,
                ),
                "distance_from_route_miles": round(
                    station["distance_from_route_miles"],
                    3,
                ),
                "distance_from_previous_stop_miles": round(
                    leg_distance,
                    2,
                ),
                "estimated_arrival_fuel_gallons": round(
                    arrival_fuel,
                    2,
                ),
                "recommended_purchase_gallons": purchase_quantity,
                "estimated_purchase_cost": round(
                    purchase_cost,
                    2,
                ),
                "estimated_departure_fuel_gallons": round(
                    departure_fuel,
                    2,
                ),
            }
        )

        total_purchase += purchase_quantity
        total_cost += purchase_cost
        total_expected_consumption += expected_consumption
        total_conservative_consumption += conservative_consumption

        current_fuel = departure_fuel
        previous_route_distance = station_route_distance

    final_leg_distance = (
        route_distance_miles - previous_route_distance
    )

    final_conservative_consumption = (
        final_leg_distance / lower_mpg
    )

    final_expected_consumption = (
        final_leg_distance / average_mpg
    )

    final_arrival_fuel = (
        current_fuel - final_conservative_consumption
    )

    if (
        final_arrival_fuel + FUEL_COMPARISON_TOLERANCE
        < destination_reserve_gallons
    ):
        return None

    total_expected_consumption += final_expected_consumption
    total_conservative_consumption += final_conservative_consumption

    return {
        "stops": planned_stops,
        "stop_count": len(planned_stops),
        "total_purchase_gallons": round(total_purchase, 2),
        "estimated_fuel_cost": round(total_cost, 2),
        "expected_consumption_gallons": round(
            total_expected_consumption,
            2,
        ),
        "conservative_consumption_gallons": round(
            total_conservative_consumption,
            2,
        ),
        "estimated_arrival_fuel_gallons": round(
            final_arrival_fuel,
            2,
        ),
        "total_detour_miles": round(
            sum(
                stop["distance_from_route_miles"]
                for stop in planned_stops
            ),
            3,
        ),
    }



