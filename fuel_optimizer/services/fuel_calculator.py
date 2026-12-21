
import math


METERS_TO_MILES = 0.000621371

# Initial configurable MVP assumption.
# This is a percentage, not a fixed MPG adjustment.
DEFAULT_MPG_VARIATION_PERCENT = 5.0

MINIMUM_FUEL_RESERVE_GALLONS = 1.0


class FuelCalculationError(ValueError):
    """Raised when fuel calculation inputs are invalid."""


def _validate_positive(value, field_name):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise FuelCalculationError(
            f"{field_name} must be a valid number."
        )

    if value <= 0:
        raise FuelCalculationError(
            f"{field_name} must be greater than zero."
        )


def meters_to_miles(distance_meters):
    """Convert route distance from metres to US miles."""
    if not isinstance(distance_meters, (int, float)):
        raise FuelCalculationError("Distance must be numeric.")

    if not math.isfinite(distance_meters) or distance_meters < 0:
        raise FuelCalculationError(
            "Distance cannot be negative or invalid."
        )

    return distance_meters * METERS_TO_MILES


def calculate_mpg_estimates(
    user_reported_mpg,
    variation_percent=DEFAULT_MPG_VARIATION_PERCENT,
):
    """
    Calculate lower, upper and average MPG estimates.

    The variation percentage is configurable.
    It is applied symmetrically around the driver's stated MPG.
    """
    _validate_positive(user_reported_mpg, "Reported MPG")

    if (
        not isinstance(variation_percent, (int, float))
        or not math.isfinite(variation_percent)
        or variation_percent < 0
        or variation_percent >= 100
    ):
        raise FuelCalculationError(
            "Variation percentage must be between 0 and 100."
        )

    variation = user_reported_mpg * (
        variation_percent / 100
    )

    lower_mpg = user_reported_mpg - variation
    upper_mpg = user_reported_mpg + variation

    average_mpg = (lower_mpg + upper_mpg) / 2

    return {
        "user_reported_mpg": round(user_reported_mpg, 2),
        "variation_percent": variation_percent,
        "variation_mpg": round(variation, 2),
        "lower_mpg": round(lower_mpg, 2),
        "average_mpg": round(average_mpg, 2),
        "upper_mpg": round(upper_mpg, 2),
    }


def calculate_fuel_consumption(
    distance_miles,
    fuel_economy_mpg,
):
    """
    Calculate fuel consumed.

    Pass average MPG for expected consumption estimates.
    Pass lower MPG for conservative safety calculations.
    """
    if (
        not isinstance(distance_miles, (int, float))
        or not math.isfinite(distance_miles)
        or distance_miles < 0
    ):
        raise FuelCalculationError(
            "Distance must be a valid non-negative number."
        )

    _validate_positive(fuel_economy_mpg, "Fuel economy")

    return distance_miles / fuel_economy_mpg


def calculate_remaining_fuel(
    current_fuel_gallons,
    distance_miles,
    fuel_economy_mpg,
):
    """Estimate fuel remaining after travelling a distance."""
    if (
        not isinstance(current_fuel_gallons, (int, float))
        or not math.isfinite(current_fuel_gallons)
        or current_fuel_gallons < 0
    ):
        raise FuelCalculationError(
            "Current fuel must be a valid non-negative number."
        )

    consumed = calculate_fuel_consumption(
        distance_miles,
        fuel_economy_mpg,
    )

    return current_fuel_gallons - consumed


def calculate_available_range(
    current_fuel_gallons,
    fuel_economy_mpg,
    reserve_fuel_gallons=MINIMUM_FUEL_RESERVE_GALLONS,
):
    """
    Calculate the distance available before reaching the
    specified minimum fuel reserve.
    """
    if (
        not isinstance(current_fuel_gallons, (int, float))
        or not math.isfinite(current_fuel_gallons)
        or current_fuel_gallons < 0
    ):
        raise FuelCalculationError(
            "Current fuel must be a valid non-negative number."
        )

    if (
        not isinstance(reserve_fuel_gallons, (int, float))
        or not math.isfinite(reserve_fuel_gallons)
        or reserve_fuel_gallons < MINIMUM_FUEL_RESERVE_GALLONS
    ):
        raise FuelCalculationError(
            "Fuel reserve cannot be less than 1 gallon."
        )

    _validate_positive(fuel_economy_mpg, "Fuel economy")

    usable_fuel = max(
        0,
        current_fuel_gallons - reserve_fuel_gallons,
    )

    return usable_fuel * fuel_economy_mpg


def calculate_required_refuel(
    distance_to_next_stop_miles,
    fuel_economy_mpg,
    current_fuel_gallons,
    tank_capacity_gallons,
    desired_arrival_fuel_gallons=MINIMUM_FUEL_RESERVE_GALLONS,
):
    """
    Calculate the fuel purchase required for the next leg.

    IMPORTANT:
    Pass lower_mpg from calculate_mpg_estimates() here
    when checking whether a planned leg is fuel-safe.
    """
    if (
        not isinstance(current_fuel_gallons, (int, float))
        or not math.isfinite(current_fuel_gallons)
        or current_fuel_gallons < 0
    ):
        raise FuelCalculationError(
            "Current fuel must be a valid non-negative number."
        )

    _validate_positive(tank_capacity_gallons, "Tank capacity")
    _validate_positive(fuel_economy_mpg, "Fuel economy")

    if current_fuel_gallons > tank_capacity_gallons:
        raise FuelCalculationError(
            "Current fuel cannot exceed tank capacity."
        )

    if (
        not isinstance(desired_arrival_fuel_gallons, (int, float))
        or not math.isfinite(desired_arrival_fuel_gallons)
        or desired_arrival_fuel_gallons
        < MINIMUM_FUEL_RESERVE_GALLONS
    ):
        raise FuelCalculationError(
            "Arrival fuel cannot be less than 1 gallon."
        )

    if desired_arrival_fuel_gallons > tank_capacity_gallons:
        raise FuelCalculationError(
            "Desired arrival fuel cannot exceed tank capacity."
        )

    fuel_needed = calculate_fuel_consumption(
        distance_to_next_stop_miles,
        fuel_economy_mpg,
    )

    required_departure_fuel = (
        fuel_needed + desired_arrival_fuel_gallons
    )

    if required_departure_fuel > tank_capacity_gallons:
        return {
            "feasible": False,
            "reason": (
                "The next leg requires more fuel than "
                "the vehicle's tank can hold."
            ),
            "fuel_needed_gallons": round(fuel_needed, 2),
            "purchase_quantity_gallons": None,
            "departure_fuel_gallons": None,
            "estimated_arrival_fuel_gallons": None,
        }

    purchase_quantity = max(
        0,
        required_departure_fuel - current_fuel_gallons,
    )

    if purchase_quantity > (
        tank_capacity_gallons - current_fuel_gallons
    ):
        return {
            "feasible": False,
            "reason": "There is insufficient tank capacity.",
            "fuel_needed_gallons": round(fuel_needed, 2),
            "purchase_quantity_gallons": None,
            "departure_fuel_gallons": None,
            "estimated_arrival_fuel_gallons": None,
        }

    departure_fuel = current_fuel_gallons + purchase_quantity
    arrival_fuel = departure_fuel - fuel_needed

    return {
        "feasible": True,
        "reason": None,
        "fuel_needed_gallons": round(fuel_needed, 2),
        "purchase_quantity_gallons": round(purchase_quantity, 2),
        "departure_fuel_gallons": round(departure_fuel, 2),
        "estimated_arrival_fuel_gallons": round(arrival_fuel, 2),
    }
