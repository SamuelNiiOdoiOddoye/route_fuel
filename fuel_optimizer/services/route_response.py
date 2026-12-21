"""Build the public route-preview response from service results."""

from typing import Any

from fuel_optimizer.services.route_costs import estimate_fuel_costs
from fuel_optimizer.services.route_map import build_route_map


def _count_location_status(
    stations: list[dict[str, Any]],
) -> tuple[int, int]:
    """Count verified and provisional station locations."""
    verified = sum(bool(station.get("location_verified")) for station in stations)
    return verified, len(stations) - verified


def build_station_data_summary(
    usable_stations: list[dict[str, Any]],
    positioned_stations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Describe the source and verification status of station records."""
    verified_count, unverified_count = _count_location_status(usable_stations)
    positioned_verified, positioned_unverified = _count_location_status(
        positioned_stations
    )

    return {
        "priced_station_count": len(usable_stations),
        "verified_location_count": verified_count,
        "unverified_location_count": unverified_count,
        "positioned_station_count": len(positioned_stations),
        "positioned_verified_count": positioned_verified,
        "positioned_unverified_count": positioned_unverified,
        "price_source": "Original assessment CSV dataset",
        "location_source": "OpenStreetMap candidate coordinates",
        "location_accuracy_note": (
            "OSM candidate coordinates are used as supplied. Some locations "
            "are unverified and may be approximate. Location confidence "
            "scores are heuristic, not statistical probabilities. Verify "
            "a station before relying on its location for an actual journey."
        ),
        "external_station_search": (
            "Not requested. Fuel-stop optimization uses only assessment-priced "
            "stations with OSM candidate coordinates."
        ),
    }


def build_route_response(
    *,
    origin: str,
    destination: str,
    origin_location: dict[str, Any],
    destination_location: dict[str, Any],
    route: dict[str, Any],
    distance_miles: float,
    mpg_estimates: dict[str, Any],
    expected_fuel: float,
    conservative_fuel: float,
    current_fuel_gallons: float,
    positioned_stations: list[dict[str, Any]],
    usable_stations: list[dict[str, Any]],
    fuel_stop_plan: dict[str, Any],
) -> dict[str, Any]:
    """Assemble the stable API data structure from calculated components."""
    fuel_cost_estimates = estimate_fuel_costs(
        expected_fuel_gallons=expected_fuel,
        current_fuel_gallons=current_fuel_gallons,
        average_mpg=mpg_estimates["average_mpg"],
        route_distance_miles=distance_miles,
        planned_stops=fuel_stop_plan.get("planned_stops", []),
        positioned_stations=positioned_stations,
        usable_stations=usable_stations,
    )

    return {
        "origin": {
            "input": origin,
            "formatted_address": origin_location["formatted_address"],
            "latitude": origin_location["latitude"],
            "longitude": origin_location["longitude"],
        },
        "destination": {
            "input": destination,
            "formatted_address": destination_location["formatted_address"],
            "latitude": destination_location["latitude"],
            "longitude": destination_location["longitude"],
        },
        "route": {
            "distance_miles": round(distance_miles, 2),
            "duration_seconds": route["time_seconds"],
            "geometry": route["geometry"],
            "polyline6": route.get("polyline6"),
        },
        "map_data": build_route_map(
            route["geometry"],
            fuel_stop_plan,
        ),
        "fuel_estimates": {
            **mpg_estimates,
            "expected_consumption_gallons": round(expected_fuel, 2),
            "conservative_consumption_gallons": round(
                conservative_fuel,
                2,
            ),
        },
        "fuel_cost_estimates": fuel_cost_estimates,
        "fuel_stop_plan": fuel_stop_plan,
        "station_data": build_station_data_summary(
            usable_stations,
            positioned_stations,
        ),
    }
