"""Fuel-cost estimates derived only from assessment-dataset station prices."""

import math
from statistics import median
from typing import Any


def _extract_prices(stations: list[dict[str, Any]]) -> list[float]:
    """Return valid positive retail prices from station records."""
    prices = []
    for station in stations:
        raw_price = station.get("retail_price")
        if raw_price is None:
            continue
        try:
            price = float(raw_price)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(price) and price > 0:
            prices.append(price)
    return prices


def _select_reference_price(
    positioned_stations: list[dict[str, Any]],
    usable_stations: list[dict[str, Any]],
) -> tuple[float | None, str]:
    """Prefer route-positioned prices, falling back to all usable prices."""
    route_prices = _extract_prices(positioned_stations)
    if route_prices:
        return (
            median(route_prices),
            "Median assessment-dataset price among stations positioned along this route.",
        )

    all_prices = _extract_prices(usable_stations)
    if all_prices:
        return (
            median(all_prices),
            "Median assessment-dataset price across usable stations; no priced station was positioned along this route.",
        )

    return None, "No usable assessment-dataset fuel prices were available."


def estimate_fuel_costs(
    *,
    expected_fuel_gallons: float,
    current_fuel_gallons: float,
    average_mpg: float,
    route_distance_miles: float,
    planned_stops: list[dict[str, Any]],
    positioned_stations: list[dict[str, Any]],
    usable_stations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Estimate journey fuel value and the starting-tank portion separately.

    These estimates use a current dataset reference price. They are not
    historical receipt values for fuel already in the vehicle.
    """
    reference_price, price_basis = _select_reference_price(
        positioned_stations,
        usable_stations,
    )

    first_stop_distance = (
        float(planned_stops[0]["route_distance_miles"])
        if planned_stops
        else route_distance_miles
    )
    starting_fuel_consumed = min(
        current_fuel_gallons,
        first_stop_distance / average_mpg,
    )

    total_cost = (
        round(expected_fuel_gallons * reference_price, 2)
        if reference_price is not None
        else None
    )
    starting_fuel_cost = (
        round(starting_fuel_consumed * reference_price, 2)
        if reference_price is not None
        else None
    )

    return {
        "estimated_cost_of_fuel_consumed": total_cost,
        "estimated_starting_fuel_consumed_gallons": round(
            starting_fuel_consumed,
            2,
        ),
        "estimated_cost_of_starting_fuel_consumed": starting_fuel_cost,
        "reference_price_per_gallon": (
            round(reference_price, 4)
            if reference_price is not None
            else None
        ),
        "price_basis": price_basis,
        "note": (
            "These are market-price estimates for all fuel consumed and "
            "the portion consumed from the starting tank. They are not "
            "historical receipt values. Fuel purchases at planned stops "
            "are reported separately in fuel_stop_plan.summary.estimated_fuel_cost."
        ),
    }
