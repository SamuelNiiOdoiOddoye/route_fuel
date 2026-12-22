"""Shared constants and precision helpers for fuel-stop planning."""

import math
from decimal import Decimal, ROUND_CEILING
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)


# Small tolerance for floating-point comparisons at fuel-reserve boundaries.
FUEL_COMPARISON_TOLERANCE = 1e-9

# Fuel purchases are reported to two decimal places.
PURCHASE_PRECISION = Decimal("0.01")
UNITS_PER_GALLON = 100

# Return a concise set of backups rather than overwhelming the API response.
MAX_ALTERNATIVES_PER_STOP = 5


def units_up(gallons: float) -> int:
    """Convert gallons to hundredths, rounding up (consumption, reserves)."""
    return math.ceil(gallons * UNITS_PER_GALLON - 1e-7)


def units_down(gallons: float) -> int:
    """Convert gallons to hundredths, rounding down (fuel available)."""
    return math.floor(gallons * UNITS_PER_GALLON + 1e-7)


def leg_miles(
    start: dict[str, Any] | None,
    end: dict[str, Any] | None,
    route_distance_miles: float,
) -> float:
    """Return driving miles for a leg, including leaving and rejoining.

    ``None`` means the origin as ``start`` or the destination as ``end``.
    A stop's off-route distance is driven once on the way in and once on the
    way out. It is a straight-line estimate, not a road distance.
    """
    begin = start["route_distance_miles"] if start else 0.0
    finish = end["route_distance_miles"] if end else route_distance_miles
    return (
        finish
        - begin
        + (start["distance_from_route_miles"] if start else 0.0)
        + (end["distance_from_route_miles"] if end else 0.0)
    )


def round_purchase_up(quantity: float) -> float:
    """Round purchases upward so precision never undercuts a safety reserve."""
    if quantity <= 0:
        return 0.0

    rounded_quantity = Decimal(str(quantity)).quantize(
        PURCHASE_PRECISION,
        rounding=ROUND_CEILING,
    )
    return float(rounded_quantity)


class StopOptimizationError(ValueError):
    """Raised when fuel-stop optimization inputs are invalid."""


def finite_number(value: Any, field_name: str) -> float:
    """Convert an input to a finite float or raise a domain validation error."""
    if isinstance(value, bool):
        raise StopOptimizationError(f"{field_name} must be a valid number.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise StopOptimizationError(
            f"{field_name} must be a valid number."
        ) from exc
    if not math.isfinite(number):
        raise StopOptimizationError(f"{field_name} must be a finite number.")
    return number
