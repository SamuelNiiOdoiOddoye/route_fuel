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
    UNITS_PER_GALLON,
    leg_miles,
    units_down,
    units_up,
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
    departures: tuple[int, ...] | None = None,
) -> dict[str, Any] | None:
    """Simulate a sequence of stops, returning None if it is unsafe.

    Fuel is counted in hundredths of a gallon, using lower MPG with each
    leg's consumption rounded up. Legs include off-route driving.

    ``departures`` gives the fuel level on leaving each stop. Without it,
    each stop buys just enough for the next leg and its required reserve.
    """
    minimum = units_up(MINIMUM_FUEL_RESERVE_GALLONS)
    final_reserve = max(minimum, units_up(destination_reserve_gallons))
    capacity = units_down(tank_capacity_gallons)
    fuel = units_down(current_fuel_gallons)
    points = (None, *selected_stations, None)
    miles = [
        leg_miles(start, end, route_distance_miles)
        for start, end in zip(points, points[1:])
    ]
    burns = [units_up(leg / lower_mpg) for leg in miles]
    planned_stops = []
    total_units = 0
    total_cost = 0.0
    previous_position = 0.0

    for index, station in enumerate(selected_stations):
        position = station["route_distance_miles"]
        arrival = fuel - burns[index]
        if position <= previous_position or position >= route_distance_miles:
            return None
        if arrival < minimum:
            return None

        is_last = index == len(selected_stations) - 1
        required = burns[index + 1] + (final_reserve if is_last else minimum)
        departure = departures[index] if departures else required
        if not (arrival < departure <= capacity and departure >= required):
            return None

        bought = departure - arrival
        cost = bought / UNITS_PER_GALLON * station["_price"]
        planned_stops.append(
            {
                **{
                    field: station.get(field)
                    for field in (
                        "station_id",
                        "name",
                        "address",
                        "latitude",
                        "longitude",
                        "city",
                        "state",
                    )
                },
                "retail_price": round(station["_price"], 4),
                "route_distance_miles": round(position, 2),
                "distance_from_route_miles": round(
                    station["distance_from_route_miles"], 3
                ),
                "distance_from_previous_stop_miles": round(
                    position - previous_position, 2
                ),
                "estimated_arrival_fuel_gallons": arrival / UNITS_PER_GALLON,
                "recommended_purchase_gallons": bought / UNITS_PER_GALLON,
                "estimated_purchase_cost": round(cost, 2),
                "estimated_departure_fuel_gallons": (
                    departure / UNITS_PER_GALLON
                ),
            }
        )
        total_units += bought
        total_cost += cost
        fuel = departure
        previous_position = position

    final_arrival = fuel - burns[-1]
    if final_arrival < final_reserve:
        return None

    return {
        "stops": planned_stops,
        "stop_count": len(planned_stops),
        "total_purchase_gallons": total_units / UNITS_PER_GALLON,
        "estimated_fuel_cost": round(total_cost, 2),
        "expected_consumption_gallons": round(sum(miles) / average_mpg, 2),
        "conservative_consumption_gallons": round(sum(miles) / lower_mpg, 2),
        "estimated_arrival_fuel_gallons": final_arrival / UNITS_PER_GALLON,
        "total_detour_miles": round(
            sum(stop["distance_from_route_miles"] for stop in planned_stops),
            3,
        ),
    }
