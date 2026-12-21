"""Validate and normalize fuel-stop optimizer request parameters."""

from dataclasses import dataclass

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    StopOptimizationError,
    finite_number,
)


VALID_PRICE_PREFERENCES = frozenset(
    {"cheapest", "moderate", "expensive", "no_preference"}
)


@dataclass(frozen=True, slots=True)
class ValidatedOptimizerInputs:
    """Normalized, cross-field-validated inputs for a planning run."""

    route_distance_miles: float
    fuel_economy_mpg: float
    tank_capacity_gallons: float
    current_fuel_gallons: float
    desired_remaining_fuel_gallons: float
    destination_reserve_gallons: float
    target_stop_count: int | None
    station_price_preference: str


def validate_optimizer_inputs(
    *,
    route_distance_miles: float,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int | None,
    station_price_preference: str,
) -> ValidatedOptimizerInputs:
    """Validate optimizer parameters and enforce the one-gallon reserve."""
    route_distance = finite_number(route_distance_miles, "Route distance")
    reported_mpg = finite_number(fuel_economy_mpg, "Fuel economy")
    tank_capacity = finite_number(tank_capacity_gallons, "Tank capacity")
    current_fuel = finite_number(current_fuel_gallons, "Current fuel")
    desired_reserve = finite_number(
        desired_remaining_fuel_gallons,
        "Desired remaining fuel",
    )

    if route_distance <= 0:
        raise StopOptimizationError("Route distance must be greater than zero.")
    if reported_mpg <= 0:
        raise StopOptimizationError("Fuel economy must be greater than zero.")
    if tank_capacity <= 0:
        raise StopOptimizationError("Tank capacity must be greater than zero.")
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
    if (
        not isinstance(station_price_preference, str)
        or station_price_preference not in VALID_PRICE_PREFERENCES
    ):
        raise StopOptimizationError("Unsupported station price preference.")

    destination_reserve = max(
        MINIMUM_FUEL_RESERVE_GALLONS,
        desired_reserve,
    )
    if destination_reserve > tank_capacity:
        raise StopOptimizationError(
            "The required destination reserve exceeds tank capacity."
        )

    return ValidatedOptimizerInputs(
        route_distance_miles=route_distance,
        fuel_economy_mpg=reported_mpg,
        tank_capacity_gallons=tank_capacity,
        current_fuel_gallons=current_fuel,
        desired_remaining_fuel_gallons=desired_reserve,
        destination_reserve_gallons=destination_reserve,
        target_stop_count=target_stop_count,
        station_price_preference=station_price_preference,
    )
