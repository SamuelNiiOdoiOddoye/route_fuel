"""Search and rank feasible fuel-stop combinations."""

from itertools import combinations
from math import comb
from statistics import median
from typing import Any, Iterator

from fuel_optimizer.services.stop_optimizer_utils import (
    MAX_PLAN_COMBINATIONS,
)
from fuel_optimizer.services.stop_plan_evaluation import _evaluate_plan


def _unrank_combination_indices(
    item_count: int,
    selection_count: int,
    rank: int,
) -> tuple[int, ...]:
    """Return one lexicographically ranked combination efficiently."""
    indices = []
    next_index = 0

    for position in range(selection_count):
        remaining = selection_count - position - 1
        last_candidate = item_count - remaining - 1
        combinations_from_start = comb(
            item_count - next_index,
            remaining + 1,
        )

        # Binary-search the candidate whose lexicographic block contains rank.
        low = next_index
        high = last_candidate
        while low < high:
            middle = (low + high) // 2
            combinations_through_middle = (
                combinations_from_start
                - comb(item_count - middle - 1, remaining + 1)
            )
            if rank < combinations_through_middle:
                high = middle
            else:
                low = middle + 1

        candidate = low
        combinations_before_candidate = (
            combinations_from_start
            - comb(item_count - candidate, remaining + 1)
        )
        rank -= combinations_before_candidate
        indices.append(candidate)
        next_index = candidate + 1

    return tuple(indices)

def _iter_bounded_combinations(
    stations: list[dict[str, Any]],
    stop_count: int,
    limit: int = MAX_PLAN_COMBINATIONS,
) -> Iterator[tuple[dict[str, Any], ...]]:
    """
    Iterate every combination when affordable, otherwise sample across the
    complete lexicographic combination space.

    Sampling evenly across combination ranks avoids the old prefix bias,
    where a hard limit examined only combinations containing early-route
    stations. Results remain bounded by the supplied limit.
    """
    if limit <= 0:
        return

    if stop_count == 0:
        yield ()
        return

    total_combinations = comb(len(stations), stop_count)
    if total_combinations <= limit:
        yield from combinations(stations, stop_count)
        return

    sample_count = max(1, limit)
    if sample_count == 1:
        ranks = [total_combinations // 2]
    else:
        ranks = [
            sample_index * (total_combinations - 1) // (sample_count - 1)
            for sample_index in range(sample_count)
        ]

    for rank in ranks:
        indices = _unrank_combination_indices(
            len(stations),
            stop_count,
            rank,
        )
        yield tuple(stations[index] for index in indices)


def _preference_score(
    plan: dict[str, Any],
    preference: str,
    median_price: float,
) -> float:
    """Calculate a score for a fuel-safe plan."""

    if preference == "cheapest":
        return plan["estimated_fuel_cost"]

    if preference == "expensive":
        return -plan["estimated_fuel_cost"]

    if preference == "moderate":
        return sum(
            abs(stop["retail_price"] - median_price)
            for stop in plan["stops"]
        )

    return plan["total_detour_miles"]


def _find_plans(
    stations: list[dict[str, Any]],
    stop_count: int,
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
    preference: str,
    median_price: float,
) -> list[dict[str, Any]]:
    """Find the preferred feasible plan for the requested stop count."""

    if stop_count > len(stations):
        return []

    best_plan = None

    for selected_stations in _iter_bounded_combinations(
        stations,
        stop_count,
    ):
        plan = _evaluate_plan(
            selected_stations=selected_stations,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            average_mpg=average_mpg,
            destination_reserve_gallons=destination_reserve_gallons,
        )

        if plan is None:
            continue

        plan["preference_score"] = _preference_score(
            plan,
            preference,
            median_price,
        )

        # Retain only the current winner to keep memory use predictable.
        if (
            best_plan is None
            or plan["preference_score"] < best_plan["preference_score"]
        ):
            best_plan = plan

    return [best_plan] if best_plan is not None else []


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
    """Find the preferred feasible plan under the requested count policy."""
    median_price = (
        median(station["_price"] for station in stations)
        if stations
        else 0.0
    )
    maximum_count = min(len(stations), 8)

    if target_stop_count is None:
        counts_to_check = range(maximum_count + 1)
    else:
        counts_to_check = sorted(
            range(maximum_count + 1),
            key=lambda count: (abs(count - target_stop_count), count),
        )

    candidates = []
    for count in counts_to_check:
        plans = _find_plans(
            stations=stations,
            stop_count=count,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            average_mpg=average_mpg,
            destination_reserve_gallons=destination_reserve_gallons,
            preference=preference,
            median_price=median_price,
        )
        if not plans:
            continue

        # A supplied target is honored as soon as its nearest feasible
        # stop count is found. Automatic mode compares each feasible count.
        if target_stop_count is not None:
            return plans[0], count
        candidates.append(plans[0])

    if not candidates:
        return None, None

    best_plan = min(candidates, key=lambda plan: plan["preference_score"])
    return best_plan, best_plan["stop_count"]
