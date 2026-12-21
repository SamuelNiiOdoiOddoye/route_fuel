"""Shape optimizer results into the public fuel-stop response contract."""

from typing import Any


ALTERNATIVE_STATION_NOTE = (
    "Alternatives are checked as replacements for the corresponding planned "
    "stop and for reachability to the next planned stop. If an alternative "
    "is used, recalculate the remaining journey from the vehicle's actual "
    "location and fuel level before continuing, because downstream "
    "purchase quantities may change."
)


def build_infeasible_plan_response(
    *,
    target_stop_count: int | None,
    station_count: int,
    price_preference: str,
    mpg_estimates: dict[str, Any],
    route_distance_miles: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
) -> dict[str, Any]:
    """Return a consistent response when no safe stop sequence exists."""
    return {
        "feasible": False,
        "target_stop_count": target_stop_count,
        "recommended_stop_count": None,
        "target_was_met": False,
        "adjustment_required": True,
        "message": (
            "No fuel-safe stop plan could be found with the available "
            "priced station locations."
        ),
        "station_count_available": station_count,
        "station_price_preference": price_preference,
        "mpg_estimates": mpg_estimates,
        "minimum_reserve_gallons": round(destination_reserve_gallons, 2),
        "planned_stops": [],
        "alternatives": [],
        "summary": {
            "stop_count": None,
            "total_purchase_gallons": 0.0,
            "estimated_fuel_cost": 0.0,
            "expected_consumption_gallons": round(
                route_distance_miles / average_mpg,
                2,
            ),
            "conservative_consumption_gallons": round(
                route_distance_miles / lower_mpg,
                2,
            ),
            "estimated_arrival_fuel_gallons": None,
            "total_detour_miles": 0.0,
        },
    }


def _build_plan_message(
    target_stop_count: int | None,
    selected_count: int,
    target_was_met: bool,
    price_preference: str,
) -> str:
    """Explain whether the stop count was automatic, met, or adjusted."""
    if target_stop_count is None:
        if price_preference == "cheapest":
            return (
                "Automatically selected the optimal feasible "
                f"lowest-cost plan with {selected_count} fuel stops."
            )

        return (
            "Automatically selected the optimal feasible plan under the "
            f"{price_preference} preference with {selected_count} fuel stops."
        )
    if target_was_met:
        return "The requested number of fuel stops is feasible."
    return (
        f"The requested {target_stop_count} fuel stops were not feasible. "
        f"A plan with {selected_count} stops was found."
    )


def build_feasible_plan_response(
    *,
    selected_plan: dict[str, Any],
    selected_count: int,
    target_stop_count: int | None,
    station_count: int,
    price_preference: str,
    mpg_estimates: dict[str, Any],
    destination_reserve_gallons: float,
    alternatives: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a consistent response for the selected feasible plan."""
    target_was_met = (
        target_stop_count is None or selected_count == target_stop_count
    )
    summary = {
        "stop_count": selected_plan["stop_count"],
        "total_purchase_gallons": selected_plan["total_purchase_gallons"],
        "estimated_fuel_cost": selected_plan["estimated_fuel_cost"],
        "expected_consumption_gallons": selected_plan[
            "expected_consumption_gallons"
        ],
        "conservative_consumption_gallons": selected_plan[
            "conservative_consumption_gallons"
        ],
        "estimated_arrival_fuel_gallons": selected_plan[
            "estimated_arrival_fuel_gallons"
        ],
        "total_detour_miles": selected_plan["total_detour_miles"],
    }

    return {
        "feasible": True,
        "target_stop_count": target_stop_count,
        "recommended_stop_count": selected_count,
        "target_was_met": target_was_met,
        "adjustment_required": not target_was_met,
        "message": _build_plan_message(
            target_stop_count,
            selected_count,
            target_was_met,
            price_preference,
        ),
        "station_count_available": station_count,
        "station_price_preference": price_preference,
        "mpg_estimates": mpg_estimates,
        "minimum_reserve_gallons": round(destination_reserve_gallons, 2),
        "planned_stops": selected_plan["stops"],
        "alternatives": alternatives,
        "alternative_station_note": ALTERNATIVE_STATION_NOTE,
        "summary": summary,
    }
