"""Search and rank feasible fuel-stop combinations."""

from itertools import combinations
from statistics import median
from typing import Any

from fuel_optimizer.services.stop_optimizer_utils import (
    MAX_PLAN_COMBINATIONS,
)
from fuel_optimizer.services.stop_plan_evaluation import _evaluate_plan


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
    """Find feasible combinations of exactly the requested stop count."""

    if stop_count == 0:
        combinations_to_check = [()]
    elif stop_count > len(stations):
        return []
    else:
        combinations_to_check = combinations(stations, stop_count)

    best_plan = None

    for combination_index, selected_stations in enumerate(
        combinations_to_check
    ):
        if combination_index >= MAX_PLAN_COMBINATIONS:
            break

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

        # Keep only the current winner. Retaining and sorting tens of\n        # thousands of complete response dictionaries wastes memory and\n        # adds work without changing the selected plan.\n        if (\n            best_plan is None\n            or plan["preference_score"] < best_plan["preference_score"]\n        ):\n            best_plan = plan\n\n    return [best_plan] if best_plan is not None else []\n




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
