"""Coordinate fuel-stop validation, search, backup selection, and response building.

Detailed calculations and data preparation live in dedicated modules:
- stop_optimizer_validation validates request parameters.
- stop_plan_evaluation evaluates one proposed stop sequence.
- stop_plan_search finds and ranks feasible sequences (all preferences).
- stop_alternatives checks backup stations.
- stop_optimizer_response serializes feasible and infeasible outcomes.
"""

from typing import Any

from fuel_optimizer.services.fuel_calculator import calculate_mpg_estimates
from fuel_optimizer.services.stop_alternatives import build_alternatives
from fuel_optimizer.services.stop_optimizer_response import (
    build_feasible_plan_response,
    build_infeasible_plan_response,
)
from fuel_optimizer.services.stop_optimizer_validation import (
    validate_optimizer_inputs,
)
from fuel_optimizer.services.stop_plan_evaluation import _prepare_stations
from fuel_optimizer.services.stop_plan_search import find_best_plan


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
    """Return the best safe fuel-stop plan for a validated route.

    A supplied stop count is treated as a target. When it is omitted,
    dynamic programming selects the best feasible path under the selected
    preference. ``cheapest`` may carry fuel between stops; the other
    preferences buy only enough for the next leg. Conservative MPG is
    always used for safety checks.
    """
    inputs = validate_optimizer_inputs(
        route_distance_miles=route_distance_miles,
        fuel_economy_mpg=fuel_economy_mpg,
        tank_capacity_gallons=tank_capacity_gallons,
        current_fuel_gallons=current_fuel_gallons,
        desired_remaining_fuel_gallons=desired_remaining_fuel_gallons,
        target_stop_count=target_stop_count,
        station_price_preference=station_price_preference,
    )

    mpg_estimates = calculate_mpg_estimates(
        inputs.fuel_economy_mpg,
        variation_percent,
    )
    prepared_stations = _prepare_stations(
        stations,
        inputs.route_distance_miles,
    )
    selected_plan, selected_count = find_best_plan(
        stations=prepared_stations,
        route_distance_miles=inputs.route_distance_miles,
        current_fuel_gallons=inputs.current_fuel_gallons,
        tank_capacity_gallons=inputs.tank_capacity_gallons,
        lower_mpg=mpg_estimates["lower_mpg"],
        average_mpg=mpg_estimates["average_mpg"],
        destination_reserve_gallons=inputs.destination_reserve_gallons,
        target_stop_count=inputs.target_stop_count,
        preference=inputs.station_price_preference,
    )

    if selected_plan is None or selected_count is None:
        return build_infeasible_plan_response(
            target_stop_count=inputs.target_stop_count,
            station_count=len(prepared_stations),
            price_preference=inputs.station_price_preference,
            mpg_estimates=mpg_estimates,
            route_distance_miles=inputs.route_distance_miles,
            lower_mpg=mpg_estimates["lower_mpg"],
            average_mpg=mpg_estimates["average_mpg"],
            destination_reserve_gallons=inputs.destination_reserve_gallons,
        )

    alternatives = build_alternatives(
        planned_stops=selected_plan["stops"],
        stations=prepared_stations,
        route_distance_miles=inputs.route_distance_miles,
        current_fuel_gallons=inputs.current_fuel_gallons,
        tank_capacity_gallons=inputs.tank_capacity_gallons,
        lower_mpg=mpg_estimates["lower_mpg"],
        destination_reserve_gallons=inputs.destination_reserve_gallons,
    )

    return build_feasible_plan_response(
        selected_plan=selected_plan,
        selected_count=selected_count,
        target_stop_count=inputs.target_stop_count,
        station_count=len(prepared_stations),
        price_preference=inputs.station_price_preference,
        mpg_estimates=mpg_estimates,
        destination_reserve_gallons=inputs.destination_reserve_gallons,
        alternatives=alternatives,
    )
