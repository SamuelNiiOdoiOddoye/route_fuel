"""Shared constants and precision helpers for fuel-stop planning."""

import math
from decimal import Decimal, ROUND_CEILING
from typing import Any


# Small tolerance for floating-point comparisons at fuel-reserve boundaries.
FUEL_COMPARISON_TOLERANCE = 1e-9

# Fuel purchases are reported to two decimal places.
PURCHASE_PRECISION = Decimal("0.01")

# Bound combinatorial search work for predictable request latency.
MAX_PLAN_COMBINATIONS = 50000

# Return a concise set of backups rather than overwhelming the API response.
MAX_ALTERNATIVES_PER_STOP = 5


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
