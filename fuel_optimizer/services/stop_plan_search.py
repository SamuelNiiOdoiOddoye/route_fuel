"""Dynamic-programming search for fuel-stop plans.

At each stop the search considers buying just enough for the next leg. The
``cheapest`` preference also considers filling the tank, so fuel bought at a
cheap station can be carried forward.

Fuel is counted in hundredths of a gallon and legs include off-route driving.
States that leave a station with the same fuel pay the same price per unit
there, so only the best one is extended to each later station.

Without a requested stop count the result is the best plan under these
purchase choices; for ``cheapest`` that is also the lowest purchase cost the
fuel model allows. With a requested count, it is the best plan among those
using these choices and buying fuel at every stop.
"""

from bisect import bisect_left
from statistics import median
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    StopOptimizationError,
    leg_miles,
    units_down,
    units_up,
)
from fuel_optimizer.services.stop_plan_evaluation import _evaluate_plan


PRICE_SCALE = 100_000_000

# A label is (cost, stops, detour, price_deviation, history), stored by its
# arrival fuel. history is None or
# (station_index, departure_units, previous_history).


def _rank(
    preference: str, cost: int, stops: int, detour: float, deviation: float
) -> tuple:
    """Order totals by preference, then by fewer stops."""
    if preference == "cheapest":
        return (cost, stops, detour, deviation)
    if preference == "expensive":
        return (-cost, stops, detour, deviation)
    if preference == "moderate":
        return (deviation, stops, cost, detour)
    return (detour, stops, cost, deviation)


def _best_below(
    labels: dict, price: int, preference: str
) -> tuple[list[int], list[tuple]]:
    """Return sorted arrival levels and the best state at or below each."""
    levels = sorted(labels)
    ranked: list[tuple] = []
    for fuel in levels:
        cost, stops, detour, deviation, history = labels[fuel]
        # Cost so far less the value of fuel on board at this station.
        key = _rank(preference, cost - fuel * price, stops, detour, deviation)
        entry = (key, fuel, labels[fuel])
        ranked.append(min(entry, ranked[-1]) if ranked else entry)
    return levels, ranked


def find_best_plan(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
    target_stop_count: int | None,
    preference: str,
) -> tuple[dict[str, Any] | None, int | None]:
    """Return the best feasible plan and its stop count.

    Stations must already be prepared and in route order. A target count that
    is not feasible is replaced by the nearest feasible one, preferring the
    lower count on a tie.
    """
    trip = {
        "route_distance_miles": route_distance_miles,
        "current_fuel_gallons": current_fuel_gallons,
        "tank_capacity_gallons": tank_capacity_gallons,
        "lower_mpg": lower_mpg,
        "average_mpg": average_mpg,
        "destination_reserve_gallons": destination_reserve_gallons,
    }
    direct_plan = _evaluate_plan(selected_stations=(), **trip)
    keep_counts = target_stop_count is not None

    # A direct trip buys nothing and makes no detour. Only "expensive" would
    # still rank a plan with stops above it.
    if direct_plan is not None and (
        target_stop_count == 0
        or (not keep_counts and preference != "expensive")
    ):
        return direct_plan, 0

    capacity = units_down(tank_capacity_gallons)
    starting_fuel = units_down(current_fuel_gallons)
    reserve = units_up(MINIMUM_FUEL_RESERVE_GALLONS)
    final_reserve = max(reserve, units_up(destination_reserve_gallons))
    distances = [station["route_distance_miles"] for station in stations]
    offsets = [station["distance_from_route_miles"] for station in stations]
    prices = [round(station["_price"] * PRICE_SCALE) for station in stations]
    median_price = (
        median(station["_price"] for station in stations) if stations else 0.0
    )
    # No leg can cover more route than this, whatever its detours.
    longest_leg = (capacity - reserve) / 100 * lower_mpg

    def burn(start: dict | None, end: dict | None) -> int:
        return units_up(
            leg_miles(start, end, route_distance_miles) / lower_mpg
        )

    # layer maps a station index to {arrival fuel: best label}.
    layer: dict[int, dict] = {}
    for index, station in enumerate(stations):
        arrival = starting_fuel - burn(None, station)
        if 0 < distances[index] < route_distance_miles and arrival >= reserve:
            layer[index] = {arrival: (0, 0, 0.0, 0.0, None)}

    # Terminal (key, history) by stop count; key 0 holds the automatic result.
    best: dict[int, tuple] = {}
    stop_number = 1

    while layer:
        following: dict[int, dict] = {} if keep_counts else layer
        result_key = stop_number if keep_counts else 0

        for index, station in enumerate(stations):
            if index not in layer:
                continue
            price = prices[index]
            levels, ranked = _best_below(layer[index], price, preference)
            deviation_here = abs(round(station["_price"], 4) - median_price)

            def buy(departure: int) -> tuple | None:
                """Return the best label after leaving with this much fuel."""
                position = bisect_left(levels, departure)
                if position == 0:
                    return None
                _, fuel, label = ranked[position - 1]
                cost, stops, detour, deviation, history = label
                return (
                    cost + (departure - fuel) * price,
                    stops + 1,
                    detour + offsets[index],
                    deviation + deviation_here,
                    (index, departure, history),
                )

            need = burn(station, None) + final_reserve
            if need <= capacity:
                values = buy(need)
                if values is not None:
                    key = _rank(preference, *values[:4])
                    if result_key not in best or key < best[result_key][0]:
                        best[result_key] = (key, values[4])

            filled = buy(capacity) if preference == "cheapest" else None

            for target in range(index + 1, len(stations)):
                gap = distances[target] - distances[index]
                if gap > longest_leg:
                    break
                if gap <= 0 or distances[target] >= route_distance_miles:
                    continue
                leg = burn(station, stations[target])
                if leg + reserve > capacity:
                    continue
                choices = [(leg + reserve, buy(leg + reserve))]
                if filled is not None:
                    choices.append((capacity, filled))

                for departure, values in choices:
                    if values is None:
                        continue
                    bucket = following.setdefault(target, {})
                    existing = bucket.get(departure - leg)
                    if existing is None or _rank(
                        preference, *values[:4]
                    ) < _rank(preference, *existing[:4]):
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
        return (direct_plan, 0) if direct_plan is not None else (None, None)
    else:
        count = 0

    chosen = []
    history = best[count][1]
    while history is not None:
        index, departure, history = history
        chosen.append((stations[index], departure))
    chosen.reverse()

    plan = _evaluate_plan(
        selected_stations=tuple(station for station, _ in chosen),
        departures=tuple(departure for _, departure in chosen),
        **trip,
    )
    if plan is None:
        raise StopOptimizationError(
            "The optimizer produced a plan that failed safety validation."
        )
    return plan, plan["stop_count"]
