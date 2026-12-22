"""Lowest-cost refuelling with fuel carried between stops.

Buying only enough to reach the next stop is not always cheapest: it can be
better to fill up at a cheap station and buy less at a dearer one later. With
a fixed set of stops, a cheapest schedule only ever needs two choices at each
stop: fill the tank, or buy just enough to reach the next stop (or the
destination) with the required reserve. The search tracks arrival fuel under
those two choices. All states that leave a station with the same amount of
fuel pay the same price per unit there, so only the best one is extended to
each later station. This keeps long, station-dense routes fast.

Fuel is counted in whole hundredths of a gallon. Consumption is rounded up and
available fuel is rounded down, so rounding never weakens a reserve.

Without a requested stop count the result is the lowest purchase cost for this
model. With a requested count, it is the cheapest plan among those that follow
the two choices above and buy fuel at every stop.
"""

import math
from bisect import bisect_left
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)


UNITS_PER_GALLON = 100
PRICE_SCALE = 100_000_000
_EPSILON = 1e-7


def _units_up(gallons: float) -> int:
    return math.ceil(gallons * UNITS_PER_GALLON - _EPSILON)


def _units_down(gallons: float) -> int:
    return math.floor(gallons * UNITS_PER_GALLON + _EPSILON)


# A label is (cost, stops, detour, price_deviation, history), stored by its
# arrival fuel. history is None or
# (station_index, arrival_units, departure_units, previous_history).


def _best_below(labels: dict, price: int) -> tuple[list[int], list[tuple]]:
    """Rank the states at one station for every possible departure level.

    Returns sorted arrival levels and, for each position, the best state with
    that level or less, so bisecting a departure level finds the best state
    that still needs to buy fuel to reach it.
    """
    levels = sorted(labels)
    ranked: list[tuple] = []
    for fuel in levels:
        cost, stops, detour, deviation, history = labels[fuel]
        entry = (cost - fuel * price, stops, detour, deviation, fuel, history)
        ranked.append(min(entry, ranked[-1]) if ranked else entry)
    return levels, ranked


def _build_plan(
    history: tuple | None,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    final_arrival_units: int,
    lower_mpg: float,
    average_mpg: float,
) -> dict[str, Any]:
    """Turn the chosen purchases into the evaluator's plan format."""
    chosen = []
    while history is not None:
        index, arrival, departure, history = history
        chosen.append((stations[index], arrival, departure))
    chosen.reverse()

    stops = []
    previous_distance = 0.0
    total_units = 0
    total_cost = 0.0

    for station, arrival, departure in chosen:
        bought = departure - arrival
        cost = bought / UNITS_PER_GALLON * station["_price"]
        distance = station["route_distance_miles"]
        stops.append(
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
                "route_distance_miles": round(distance, 2),
                "distance_from_route_miles": round(
                    station["distance_from_route_miles"], 3
                ),
                "distance_from_previous_stop_miles": round(
                    distance - previous_distance, 2
                ),
                "estimated_arrival_fuel_gallons": arrival / UNITS_PER_GALLON,
                "recommended_purchase_gallons": bought / UNITS_PER_GALLON,
                "estimated_purchase_cost": round(cost, 2),
                "estimated_departure_fuel_gallons": (
                    departure / UNITS_PER_GALLON
                ),
            }
        )
        previous_distance = distance
        total_units += bought
        total_cost += cost

    return {
        "stops": stops,
        "stop_count": len(stops),
        "total_purchase_gallons": total_units / UNITS_PER_GALLON,
        "estimated_fuel_cost": round(total_cost, 2),
        "expected_consumption_gallons": round(
            route_distance_miles / average_mpg, 2
        ),
        "conservative_consumption_gallons": round(
            route_distance_miles / lower_mpg, 2
        ),
        "estimated_arrival_fuel_gallons": (
            final_arrival_units / UNITS_PER_GALLON
        ),
        "total_detour_miles": round(
            sum(stop["distance_from_route_miles"] for stop in stops), 3
        ),
    }


def find_cheapest_plan(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
    target_stop_count: int | None,
    median_price: float,
    direct_plan: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, int | None]:
    """Return the cheapest plan, carrying fuel forward where it saves money.

    Stations must already be prepared and in route order.
    """
    if target_stop_count is None and direct_plan is not None:
        return direct_plan, 0
    if target_stop_count == 0 and direct_plan is not None:
        return direct_plan, 0

    capacity = _units_down(tank_capacity_gallons)
    starting_fuel = _units_down(current_fuel_gallons)
    reserve = _units_up(MINIMUM_FUEL_RESERVE_GALLONS)
    final_reserve = _units_up(
        max(destination_reserve_gallons, MINIMUM_FUEL_RESERVE_GALLONS)
    )
    keep_counts = target_stop_count is not None
    distances = [station["route_distance_miles"] for station in stations]
    prices = [round(station["_price"] * PRICE_SCALE) for station in stations]

    def burn(miles: float) -> int:
        return _units_up(miles / lower_mpg)

    # layer maps a station index to {arrival fuel: best label}.
    layer: dict[int, dict] = {}
    for index, distance in enumerate(distances):
        arrival = starting_fuel - burn(distance)
        if 0 < distance < route_distance_miles and arrival >= reserve:
            layer[index] = {arrival: (0, 0, 0.0, 0.0, None)}

    # Terminal results by stop count (all under key 0 in automatic mode).
    best: dict[int, tuple] = {}
    stop_number = 1

    while layer:
        following: dict[int, dict] = {} if keep_counts else layer
        result_key = stop_number if keep_counts else 0

        for index, station in enumerate(stations):
            if index not in layer:
                continue
            price = prices[index]
            levels, ranked = _best_below(layer[index], price)
            detour_here = station["distance_from_route_miles"]
            deviation_here = abs(station["_price"] - median_price)

            def buy(departure: int) -> tuple | None:
                """Return the best label after leaving with this much fuel."""
                position = bisect_left(levels, departure)
                if position == 0:
                    return None
                cost, stops, detour, deviation, fuel, history = ranked[
                    position - 1
                ]
                return (
                    cost + departure * price,
                    stops + 1,
                    detour + detour_here,
                    deviation + deviation_here,
                    (index, fuel, departure, history),
                )

            need = burn(route_distance_miles - distances[index]) + final_reserve
            if need <= capacity:
                values = buy(need)
                if values is not None and (
                    result_key not in best
                    or values[:4] < best[result_key][:4]
                ):
                    best[result_key] = values

            filled = buy(capacity)

            for target in range(index + 1, len(stations)):
                if not (
                    distances[index]
                    < distances[target]
                    < route_distance_miles
                ):
                    continue
                leg = burn(distances[target] - distances[index])
                if leg + reserve > capacity:
                    break
                for departure, values in (
                    (leg + reserve, buy(leg + reserve)),
                    (capacity, filled),
                ):
                    if values is None:
                        continue
                    bucket = following.setdefault(target, {})
                    existing = bucket.get(departure - leg)
                    if existing is None or values[:4] < existing[:4]:
                        bucket[departure - leg] = values

        if not keep_counts:
            break
        if any(count >= target_stop_count for count in best):
            break
        layer = following
        stop_number += 1

    if keep_counts:
        counts = list(best) + ([0] if direct_plan is not None else [])
        if not counts:
            return None, None
        count = min(
            counts,
            key=lambda item: (abs(item - target_stop_count), item),
        )
        if count == 0:
            return direct_plan, 0
    elif not best:
        return None, None
    else:
        count = 0

    label = best[count]
    plan = _build_plan(
        label[4],
        stations,
        route_distance_miles,
        final_reserve,
        lower_mpg,
        average_mpg,
    )
    return plan, plan["stop_count"]
