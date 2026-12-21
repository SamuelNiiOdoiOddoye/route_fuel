
"""
Selects fuel stops along a driving route.

Responsibilities:
1. Find fuel-safe combinations of the requested number of stops.
2. Use conservative MPG for fuel safety calculations.
3. Use average MPG for expected fuel consumption estimates.
4. Respect tank capacity and the minimum fuel reserve.
5. Apply the driver's station-price preference only to feasible plans.
6. Return alternative stations for each planned stop.
7. Round fuel purchases up to avoid falling below the required reserve.

Fuel prices must come from the original assessment dataset.
Station coordinates are supplied by the station-data service.

This module does not retrieve routes, stations, or fuel prices.
"""

import math
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
    calculate_mpg_estimates,
)
from fuel_optimizer.services.stop_alternatives import (
    build_alternatives as _build_alternatives,
)
from fuel_optimizer.services.stop_optimizer_utils import StopOptimizationError
from fuel_optimizer.services.stop_plan_search import (
    _find_plans,
    find_best_plan,
)
from fuel_optimizer.services.stop_plan_evaluation import (
    _evaluate_plan,
    _prepare_stations,
)


VALID_PRICE_PREFERENCES = {
    "cheapest",
    "moderate",
    "expensive",
    "no_preference",
}



def _number(value: Any, field_name: str) -> float:
    """Convert a numeric input to a finite float."""

    if isinstance(value, bool):
        raise StopOptimizationError(
            f"{field_name} must be a valid number."
        )

    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise StopOptimizationError(
            f"{field_name} must be a valid number."
        ) from exc

    if not math.isfinite(result):
        raise StopOptimizationError(
            f"{field_name} must be a finite number."
        )

    return result


def optimize_fuel_stops(
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int | None,
    station_price_preference: str = "no_preference",
    variation_percent: float = 5.0,
) -> dict[str, Any]:
    """
    Optimize fuel stops for a driving journey.

    The requested stop count is treated as the target, not a minimum
    or maximum.

    If the exact count is infeasible, the optimizer searches for
    the nearest feasible stop count and explains the adjustment.

    Fuel safety always takes priority over price preference.
    """

    route_distance = _number(
        route_distance_miles,
        "Route distance",
    )
    reported_mpg = _number(
        fuel_economy_mpg,
        "Fuel economy",
    )
    tank_capacity = _number(
        tank_capacity_gallons,
        "Tank capacity",
    )
    current_fuel = _number(
        current_fuel_gallons,
        "Current fuel",
    )
    desired_reserve = _number(
        desired_remaining_fuel_gallons,
        "Desired remaining fuel",
    )

    if route_distance <= 0:
        raise StopOptimizationError(
            "Route distance must be greater than zero."
        )

    if reported_mpg <= 0:
        raise StopOptimizationError(
            "Fuel economy must be greater than zero."
        )

    if tank_capacity <= 0:
        raise StopOptimizationError(
            "Tank capacity must be greater than zero."
        )

    if not 0 <= current_fuel <= tank_capacity:
        raise StopOptimizationError(
            "Current fuel must be between zero and tank capacity."
        )

    if not 0 <= desired_reserve <= tank_capacity:
        raise StopOptimizationError(
            "Desired remaining fuel must be between zero and tank capacity."
        )

    if target_stop_count is not None and (
        isinstance(target_stop_count, bool)
        or not isinstance(target_stop_count, int)
        or target_stop_count < 0
    ):
        raise StopOptimizationError(
            "Target stop count must be a non-negative integer or null."
        )

    if station_price_preference not in VALID_PRICE_PREFERENCES:
        raise StopOptimizationError(
            "Unsupported station price preference."
        )

    effective_destination_reserve = max(
        MINIMUM_FUEL_RESERVE_GALLONS,
        desired_reserve,
    )

    if effective_destination_reserve > tank_capacity:
        raise StopOptimizationError(
            "The required destination reserve exceeds tank capacity."
        )

    mpg_estimates = calculate_mpg_estimates(
        reported_mpg,
        variation_percent,
    )

    lower_mpg = mpg_estimates["lower_mpg"]
    average_mpg = mpg_estimates["average_mpg"]

    prepared_stations = _prepare_stations(
        stations,
        route_distance,
    )

    selected_plan, selected_count = find_best_plan(
        stations=prepared_stations,
        route_distance_miles=route_distance,
        current_fuel_gallons=current_fuel,
        tank_capacity_gallons=tank_capacity,
        lower_mpg=lower_mpg,
        average_mpg=average_mpg,
        destination_reserve_gallons=effective_destination_reserve,
        target_stop_count=target_stop_count,
        preference=station_price_preference,
    )

    if selected_plan is None:
        return {
            "feasible": False,
            "target_stop_count": target_stop_count,
            "recommended_stop_count": None,
            "target_was_met": False,
            "adjustment_required": True,
            "message": (
                "No fuel-safe stop plan could be found with the "
                "available priced station locations."
            ),
            "station_count_available": len(prepared_stations),
            "station_price_preference": station_price_preference,
            "mpg_estimates": mpg_estimates,
            "minimum_reserve_gallons": round(
                effective_destination_reserve,
                2,
            ),
            "planned_stops": [],
            "alternatives": [],
            "summary": {
                "stop_count": None,
                "total_purchase_gallons": 0.0,
                "estimated_fuel_cost": 0.0,
                "expected_consumption_gallons": round(
                    route_distance / average_mpg,
                    2,
                ),
                "conservative_consumption_gallons": round(
                    route_distance / lower_mpg,
                    2,
                ),
                "estimated_arrival_fuel_gallons": None,
                "total_detour_miles": 0.0,
            },
        }

    alternatives = _build_alternatives(
        planned_stops=selected_plan["stops"],
        stations=prepared_stations,
        route_distance_miles=route_distance,
        current_fuel_gallons=current_fuel,
        tank_capacity_gallons=tank_capacity,
        lower_mpg=lower_mpg,
        destination_reserve_gallons=effective_destination_reserve,
    )

    target_was_met = (
        True
        if target_stop_count is None
        else selected_count == target_stop_count
    )

    message = (
        f"Automatically selected the lowest-cost feasible plan found by the bounded search "
        f"with {selected_count} fuel stops."
        if target_stop_count is None
        else (
            "The requested number of fuel stops is feasible."
            if target_was_met
            else (
                f"The requested {target_stop_count} fuel stops were not "
                f"feasible. A plan with {selected_count} stops was found."
            )
        )
    )

    return {
        "feasible": True,
        "target_stop_count": target_stop_count,
        "recommended_stop_count": selected_count,
        "target_was_met": target_was_met,
        "adjustment_required": not target_was_met,
        "message": message,
        "station_count_available": len(prepared_stations),
        "station_price_preference": station_price_preference,
        "mpg_estimates": mpg_estimates,
        "minimum_reserve_gallons": round(
            effective_destination_reserve,
            2,
        ),
        "planned_stops": selected_plan["stops"],
        "alternatives": alternatives,
        "alternative_station_note": (
            "Alternatives are checked as replacements for the corresponding "
            "planned stop and for reachability to the next planned stop. "
            "If an alternative is used, recalculate the remaining journey "
            "from the vehicle's actual location and fuel level before "
            "continuing, because downstream purchase quantities may change."
        ),
        "summary": {
            "stop_count": selected_plan["stop_count"],
            "total_purchase_gallons": selected_plan[
                "total_purchase_gallons"
            ],
            "estimated_fuel_cost": selected_plan[
                "estimated_fuel_cost"
            ],
            "expected_consumption_gallons": selected_plan[
                "expected_consumption_gallons"
            ],
            "conservative_consumption_gallons": selected_plan[
                "conservative_consumption_gallons"
            ],
            "estimated_arrival_fuel_gallons": selected_plan[
                "estimated_arrival_fuel_gallons"
            ],
            "total_detour_miles": selected_plan[
                "total_detour_miles"
            ],
        },
    }
