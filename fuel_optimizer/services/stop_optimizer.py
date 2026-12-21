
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
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from itertools import combinations
from statistics import median
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
    calculate_mpg_estimates,
)


VALID_PRICE_PREFERENCES = {
    "cheapest",
    "moderate",
    "expensive",
    "no_preference",
}

# Prevent a large candidate set from causing an excessive search.
MAX_PLAN_COMBINATIONS = 50000

# Maximum number of alternative stations returned for each planned stop.
MAX_ALTERNATIVES_PER_STOP = 5

# Small tolerance for floating-point fuel comparisons.
FUEL_COMPARISON_TOLERANCE = 1e-9

# Fuel purchases are reported to two decimal places.
PURCHASE_PRECISION = Decimal("0.01")


class StopOptimizationError(ValueError):
    """Raised when fuel-stop optimization inputs are invalid."""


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


def _station_price(station: dict[str, Any]) -> float:
    """Read and validate the original assessment dataset price."""

    try:
        price = float(Decimal(str(station["retail_price"])))
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise StopOptimizationError(
            "Every station must have a valid dataset fuel price."
        ) from exc

    if not math.isfinite(price) or price <= 0:
        raise StopOptimizationError(
            "Station fuel prices must be greater than zero."
        )

    return price


def _round_purchase_up(quantity: float) -> float:
    """
    Round a fuel purchase up to the next 0.01 gallon.

    Rounding down could leave the vehicle marginally below its
    required arrival reserve.
    """

    if quantity <= 0:
        return 0.0

    rounded_quantity = Decimal(str(quantity)).quantize(
        PURCHASE_PRECISION,
        rounding=ROUND_CEILING,
    )

    return float(rounded_quantity)


def _prepare_stations(
    stations: list[dict[str, Any]],
    route_distance_miles: float,
) -> list[dict[str, Any]]:
    """Validate and sort positioned stations along the route."""

    if not isinstance(stations, list):
        raise StopOptimizationError(
            "Stations must be supplied as a list."
        )

    prepared = []
    seen_station_ids = set()

    for station in stations:
        if not isinstance(station, dict):
            continue

        route_distance = _number(
            station.get("route_distance_miles"),
            "Station route distance",
        )

        if not 0 <= route_distance <= route_distance_miles:
            continue

        price = _station_price(station)
        station_id = station.get("station_id")

        if station_id in seen_station_ids:
            continue

        seen_station_ids.add(station_id)

        detour_distance = _number(
            station.get("distance_from_route_miles", 0),
            "Station distance from route",
        )

        if detour_distance < 0:
            continue

        prepared_station = dict(station)
        prepared_station["route_distance_miles"] = route_distance
        prepared_station["distance_from_route_miles"] = detour_distance
        prepared_station["_price"] = price

        prepared.append(prepared_station)

    prepared.sort(
        key=lambda station: station["route_distance_miles"]
    )

    return prepared


def _evaluate_plan(
    selected_stations: tuple[dict[str, Any], ...],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
) -> dict[str, Any] | None:
    """
    Check a proposed sequence of stops.

    Fuel safety uses lower MPG.

    Intermediate stops must be reached with at least the
    minimum one-gallon reserve.

    The destination must be reached with the driver's
    requested reserve, subject to the application's
    minimum one-gallon reserve.
    """

    current_fuel = current_fuel_gallons
    previous_route_distance = 0.0
    planned_stops = []
    total_purchase = 0.0
    total_cost = 0.0
    total_expected_consumption = 0.0
    total_conservative_consumption = 0.0

    for index, station in enumerate(selected_stations):
        station_route_distance = station["route_distance_miles"]

        leg_distance = (
            station_route_distance - previous_route_distance
        )

        if leg_distance <= 0:
            return None

        conservative_consumption = leg_distance / lower_mpg
        expected_consumption = leg_distance / average_mpg

        arrival_fuel = current_fuel - conservative_consumption

        if (
            arrival_fuel + FUEL_COMPARISON_TOLERANCE
            < MINIMUM_FUEL_RESERVE_GALLONS
        ):
            return None

        next_route_distance = (
            selected_stations[index + 1]["route_distance_miles"]
            if index + 1 < len(selected_stations)
            else route_distance_miles
        )

        next_leg_distance = (
            next_route_distance - station_route_distance
        )

        if next_leg_distance <= 0:
            return None

        required_arrival_reserve = (
            destination_reserve_gallons
            if index == len(selected_stations) - 1
            else MINIMUM_FUEL_RESERVE_GALLONS
        )

        next_leg_consumption = next_leg_distance / lower_mpg

        required_departure_fuel = (
            next_leg_consumption + required_arrival_reserve
        )

        if (
            required_departure_fuel
            > tank_capacity_gallons + FUEL_COMPARISON_TOLERANCE
        ):
            return None

        raw_purchase_quantity = max(
            0.0,
            required_departure_fuel - arrival_fuel,
        )

        if raw_purchase_quantity <= FUEL_COMPARISON_TOLERANCE:
            return None

        # Always round the purchase upward, never downward.
        purchase_quantity = _round_purchase_up(
            raw_purchase_quantity
        )

        available_tank_space = tank_capacity_gallons - arrival_fuel

        if (
            purchase_quantity
            > available_tank_space + FUEL_COMPARISON_TOLERANCE
        ):
            return None

        departure_fuel = arrival_fuel + purchase_quantity
        station_price = station["_price"]
        purchase_cost = purchase_quantity * station_price

        planned_stops.append(
            {
                "station_id": station.get("station_id"),
                "name": station.get("name"),
                "address": station.get("address"),
                "latitude": station.get("latitude"),
                "longitude": station.get("longitude"),
                "city": station.get("city"),
                "state": station.get("state"),
                "retail_price": round(station_price, 4),
                "route_distance_miles": round(
                    station_route_distance,
                    2,
                ),
                "distance_from_route_miles": round(
                    station["distance_from_route_miles"],
                    3,
                ),
                "distance_from_previous_stop_miles": round(
                    leg_distance,
                    2,
                ),
                "estimated_arrival_fuel_gallons": round(
                    arrival_fuel,
                    2,
                ),
                "recommended_purchase_gallons": purchase_quantity,
                "estimated_purchase_cost": round(
                    purchase_cost,
                    2,
                ),
                "estimated_departure_fuel_gallons": round(
                    departure_fuel,
                    2,
                ),
            }
        )

        total_purchase += purchase_quantity
        total_cost += purchase_cost
        total_expected_consumption += expected_consumption
        total_conservative_consumption += conservative_consumption

        current_fuel = departure_fuel
        previous_route_distance = station_route_distance

    final_leg_distance = (
        route_distance_miles - previous_route_distance
    )

    final_conservative_consumption = (
        final_leg_distance / lower_mpg
    )

    final_expected_consumption = (
        final_leg_distance / average_mpg
    )

    final_arrival_fuel = (
        current_fuel - final_conservative_consumption
    )

    if (
        final_arrival_fuel + FUEL_COMPARISON_TOLERANCE
        < destination_reserve_gallons
    ):
        return None

    total_expected_consumption += final_expected_consumption
    total_conservative_consumption += final_conservative_consumption

    return {
        "stops": planned_stops,
        "stop_count": len(planned_stops),
        "total_purchase_gallons": round(total_purchase, 2),
        "estimated_fuel_cost": round(total_cost, 2),
        "expected_consumption_gallons": round(
            total_expected_consumption,
            2,
        ),
        "conservative_consumption_gallons": round(
            total_conservative_consumption,
            2,
        ),
        "estimated_arrival_fuel_gallons": round(
            final_arrival_fuel,
            2,
        ),
        "total_detour_miles": round(
            sum(
                stop["distance_from_route_miles"]
                for stop in planned_stops
            ),
            3,
        ),
    }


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

    feasible_plans = []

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

        feasible_plans.append(plan)

    feasible_plans.sort(
        key=lambda plan: plan["preference_score"]
    )

    return feasible_plans


def _build_alternatives(
    planned_stops: list[dict[str, Any]],
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    destination_reserve_gallons: float,
) -> list[dict[str, Any]]:
    """Find safe alternative stations for each planned stop."""

    results = []

    for index, planned_stop in enumerate(planned_stops):
        previous_route_distance = (
            0.0
            if index == 0
            else planned_stops[index - 1]["route_distance_miles"]
        )

        previous_departure_fuel = (
            current_fuel_gallons
            if index == 0
            else planned_stops[index - 1][
                "estimated_departure_fuel_gallons"
            ]
        )

        next_route_distance = (
            planned_stops[index + 1]["route_distance_miles"]
            if index + 1 < len(planned_stops)
            else route_distance_miles
        )

        alternatives = []

        for station in stations:
            if station.get("station_id") == planned_stop["station_id"]:
                continue

            station_distance = station["route_distance_miles"]

            if not (
                previous_route_distance
                < station_distance
                < next_route_distance
            ):
                continue

            distance_to_alternative = (
                station_distance - previous_route_distance
            )

            fuel_needed_to_alternative = (
                distance_to_alternative / lower_mpg
            )

            arrival_fuel = (
                previous_departure_fuel
                - fuel_needed_to_alternative
            )

            if (
                arrival_fuel + FUEL_COMPARISON_TOLERANCE
                < MINIMUM_FUEL_RESERVE_GALLONS
            ):
                continue

            next_leg_distance = (
                next_route_distance - station_distance
            )

            required_arrival_reserve = (
                destination_reserve_gallons
                if index == len(planned_stops) - 1
                else MINIMUM_FUEL_RESERVE_GALLONS
            )

            required_departure_fuel = (
                next_leg_distance / lower_mpg
                + required_arrival_reserve
            )

            if (
                required_departure_fuel
                > tank_capacity_gallons + FUEL_COMPARISON_TOLERANCE
            ):
                continue

            raw_purchase_quantity = max(
                0.0,
                required_departure_fuel - arrival_fuel,
            )

            if raw_purchase_quantity <= FUEL_COMPARISON_TOLERANCE:
                continue

            purchase_quantity = _round_purchase_up(
                raw_purchase_quantity
            )

            if (
                purchase_quantity
                > tank_capacity_gallons
                - arrival_fuel
                + FUEL_COMPARISON_TOLERANCE
            ):
                continue

            alternatives.append(
                {
                    "station_id": station.get("station_id"),
                    "name": station.get("name"),
                    "address": station.get("address"),
                    "latitude": station.get("latitude"),
                    "longitude": station.get("longitude"),
                    "city": station.get("city"),
                    "state": station.get("state"),
                    "retail_price": round(station["_price"], 4),
                    "route_distance_miles": round(
                        station_distance,
                        2,
                    ),
                    "distance_from_previous_stop_miles": round(
                        distance_to_alternative,
                        2,
                    ),
                    "estimated_arrival_fuel_gallons": round(
                        arrival_fuel,
                        2,
                    ),
                    "recommended_purchase_gallons": purchase_quantity,
                }
            )

        alternatives.sort(
            key=lambda item: item["retail_price"]
        )

        results.append(
            {
                "planned_station_id": planned_stop["station_id"],
                "alternatives": alternatives[
                    :MAX_ALTERNATIVES_PER_STOP
                ],
            }
        )

    return results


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

    if prepared_stations:
        median_price = median(
            station["_price"]
            for station in prepared_stations
        )
    else:
        median_price = 0.0

    maximum_count = min(
        len(prepared_stations),
        8,
    )

    counts_to_check = (
        list(range(maximum_count + 1))
        if target_stop_count is None
        else sorted(
            range(maximum_count + 1),
            key=lambda count: (
                abs(count - target_stop_count),
                count,
            ),
        )
    )

    selected_plan = None
    selected_count = None
    automatic_candidates = []

    for count in counts_to_check:
        plans = _find_plans(
            stations=prepared_stations,
            stop_count=count,
            route_distance_miles=route_distance,
            current_fuel_gallons=current_fuel,
            tank_capacity_gallons=tank_capacity,
            lower_mpg=lower_mpg,
            average_mpg=average_mpg,
            destination_reserve_gallons=effective_destination_reserve,
            preference=station_price_preference,
            median_price=median_price,
        )

        if plans:
            if target_stop_count is None:
                automatic_candidates.append(plans[0])
            else:
                selected_plan = plans[0]
                selected_count = count
                break

    if target_stop_count is None and automatic_candidates:
        automatic_candidates.sort(
            key=lambda plan: plan["preference_score"]
        )
        selected_plan = automatic_candidates[0]
        selected_count = selected_plan["stop_count"]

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
