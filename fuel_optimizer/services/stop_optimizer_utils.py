"""Shared constants and precision helpers for fuel-stop planning."""

from decimal import Decimal, ROUND_CEILING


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
