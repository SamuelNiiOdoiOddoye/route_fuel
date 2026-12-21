"""Find safe backup stations for each planned fuel stop."""

from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    FUEL_COMPARISON_TOLERANCE,
    MAX_ALTERNATIVES_PER_STOP,
    round_purchase_up,
)


def build_alternatives(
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

            purchase_quantity = round_purchase_up(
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



