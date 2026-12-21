
"""
Coordinates route generation, fuel calculations, station matching,
and fuel-stop optimization.

Data sources:
- Geoapify: address geocoding and driving route geometry.
- OpenStreetMap: fuel-station candidate coordinates.
- Assessment CSV: original fuel prices.

Fuel prices are never obtained from Geoapify or OpenStreetMap.
OSM candidate locations may be unverified; their status is disclosed.
"""

from typing import Any
from concurrent.futures import ThreadPoolExecutor
from statistics import median

from fuel_optimizer.services.fuel_calculator import (
    calculate_fuel_consumption,
    calculate_mpg_estimates,
    meters_to_miles,
)
from fuel_optimizer.services.geocoding import (
    geocode_address,
    GeocodingError,
)
from fuel_optimizer.services.geoapify import (
    get_driving_route,
    GeoapifyError,
)
from fuel_optimizer.services.route_geometry import (
    project_stations_to_route,
    RouteGeometryError,
)
from fuel_optimizer.services.station_data import (
    get_usable_fuel_stations,
)
from fuel_optimizer.services.stop_optimizer import (
    optimize_fuel_stops,
    StopOptimizationError,
)


class RoutePlanningError(Exception):
    """Raised when a route plan cannot be generated."""


def plan_route(
    origin: str,
    destination: str,
    fuel_economy_mpg: float,
    tank_capacity_gallons: float,
    current_fuel_gallons: float,
    desired_remaining_fuel_gallons: float,
    target_stop_count: int | None,
    station_price_preference: str,
) -> dict[str, Any]:
    """
    Generate a route preview and optimize its fuel stops.

    Expected fuel consumption uses average MPG.
    Fuel safety checks use conservative lower-bound MPG.

    Accepted and unverified OSM candidates can be used, but their
    verification status is preserved in the station data.
    Fuel prices always come from the original assessment dataset.
    """

    try:
        # 1. Geocode both endpoints concurrently to reduce request latency.
        with ThreadPoolExecutor(max_workers=2) as executor:
            origin_future = executor.submit(geocode_address, origin)
            destination_future = executor.submit(
                geocode_address,
                destination,
            )
            origin_location = origin_future.result()
            destination_location = destination_future.result()

        # 2. Retrieve the driving route from Geoapify.
        route = get_driving_route(
            start_latitude=origin_location["latitude"],
            start_longitude=origin_location["longitude"],
            end_latitude=destination_location["latitude"],
            end_longitude=destination_location["longitude"],
        )

        distance_miles = meters_to_miles(
            route["distance_meters"]
        )

        # 3. Calculate expected and conservative fuel consumption.
        mpg_estimates = calculate_mpg_estimates(
            fuel_economy_mpg
        )

        expected_fuel = calculate_fuel_consumption(
            distance_miles,
            mpg_estimates["average_mpg"],
        )

        conservative_fuel = calculate_fuel_consumption(
            distance_miles,
            mpg_estimates["lower_mpg"],
        )

        # 4. Retrieve assessment-priced stations with OSM locations.
        usable_stations = get_usable_fuel_stations()

        verified_station_count = sum(
            1
            for station in usable_stations
            if station["location_verified"]
        )

        unverified_station_count = (
            len(usable_stations) - verified_station_count
        )

        # 5. Project candidate locations onto the driving route.
        positioned_stations = project_stations_to_route(
            stations=usable_stations,
            route_geometry=route["geometry"],
        )

        positioned_verified_count = sum(
            1
            for station in positioned_stations
            if station["location_verified"]
        )

        positioned_unverified_count = (
            len(positioned_stations) - positioned_verified_count
        )

        # 6. Optimize the requested number of fuel stops.
        fuel_stop_plan = optimize_fuel_stops(
            stations=positioned_stations,
            route_distance_miles=distance_miles,
            fuel_economy_mpg=fuel_economy_mpg,
            tank_capacity_gallons=tank_capacity_gallons,
            current_fuel_gallons=current_fuel_gallons,
            desired_remaining_fuel_gallons=(
                desired_remaining_fuel_gallons
            ),
            target_stop_count=target_stop_count,
            station_price_preference=station_price_preference,
        )

        # 7. Estimate the value of fuel consumed over the entire journey.
        # This uses the median assessment price of stations positioned
        # along this route. It is an estimate, not the historical receipt
        # price of fuel already in the tank.
        route_prices = [
            float(station["retail_price"])
            for station in positioned_stations
            if station.get("retail_price") is not None
        ]
        price_source_description = (
            "Median assessment-dataset price among stations positioned along this route."
        )
        if not route_prices:
            route_prices = [
                float(station["retail_price"])
                for station in usable_stations
                if station.get("retail_price") is not None
            ]
            price_source_description = (
                "Median assessment-dataset price across usable stations; "
                "no priced station was positioned along this route."
            )

        reference_price = median(route_prices) if route_prices else None
        estimated_consumed_fuel_cost = (
            round(expected_fuel * reference_price, 2)
            if reference_price is not None
            else None
        )
        first_stop_distance = (
            fuel_stop_plan.get("planned_stops", [{}])[0].get(
                "route_distance_miles",
                distance_miles,
            )
            if fuel_stop_plan.get("planned_stops")
            else distance_miles
        )
        starting_fuel_consumed = min(
            current_fuel_gallons,
            first_stop_distance / mpg_estimates["average_mpg"],
        )
        estimated_starting_fuel_cost = (
            round(starting_fuel_consumed * reference_price, 2)
            if reference_price is not None
            else None
        )

        # 8. Build a GeoJSON FeatureCollection for straightforward map rendering.
        map_features = [
            {
                "type": "Feature",
                "properties": {"feature_type": "route"},
                "geometry": route["geometry"],
            }
        ]

        for stop in fuel_stop_plan.get("planned_stops", []):
            latitude = stop.get("latitude")
            longitude = stop.get("longitude")
            if latitude is None or longitude is None:
                continue
            map_features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "feature_type": "planned_stop",
                        "station_id": stop.get("station_id"),
                        "name": stop.get("name"),
                        "retail_price": stop.get("retail_price"),
                        "route_distance_miles": stop.get("route_distance_miles"),
                    },
                    "geometry": {
                        "type": "Point",
                        "coordinates": [longitude, latitude],
                    },
                }
            )

        for alternative_group in fuel_stop_plan.get("alternatives", []):
            for alternative in alternative_group.get("alternatives", []):
                latitude = alternative.get("latitude")
                longitude = alternative.get("longitude")
                if latitude is None or longitude is None:
                    continue
                map_features.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "feature_type": "alternative_stop",
                            "station_id": alternative.get("station_id"),
                            "name": alternative.get("name"),
                            "retail_price": alternative.get("retail_price"),
                            "replaces_station_id": alternative_group.get(
                                "planned_station_id"
                            ),
                        },
                        "geometry": {
                            "type": "Point",
                            "coordinates": [longitude, latitude],
                        },
                    }
                )

        # 9. Assemble the response.
        return {
            "origin": {
                "input": origin,
                "formatted_address": origin_location[
                    "formatted_address"
                ],
                "latitude": origin_location["latitude"],
                "longitude": origin_location["longitude"],
            },
            "destination": {
                "input": destination,
                "formatted_address": destination_location[
                    "formatted_address"
                ],
                "latitude": destination_location["latitude"],
                "longitude": destination_location["longitude"],
            },
            "route": {
                "distance_miles": round(distance_miles, 2),
                "duration_seconds": route["time_seconds"],
                "geometry": route["geometry"],
                "polyline6": route.get("polyline6"),
            },
            "map_data": {
                "type": "FeatureCollection",
                "features": map_features,
                "note": (
                    "Station markers are included only when the underlying "
                    "OSM candidate has coordinates. Some station locations "
                    "are provisional and unverified."
                ),
            },
            "fuel_estimates": {
                **mpg_estimates,
                "expected_consumption_gallons": round(
                    expected_fuel,
                    2,
                ),
                "conservative_consumption_gallons": round(
                    conservative_fuel,
                    2,
                ),
            },
            "fuel_cost_estimates": {
                "estimated_cost_of_fuel_consumed": estimated_consumed_fuel_cost,
                "estimated_starting_fuel_consumed_gallons": round(
                    starting_fuel_consumed,
                    2,
                ),
                "estimated_cost_of_starting_fuel_consumed": estimated_starting_fuel_cost,
                "reference_price_per_gallon": (
                    round(reference_price, 4)
                    if reference_price is not None
                    else None
                ),
                "price_basis": price_source_description,
                "note": (
                    "These are market-price estimates for all fuel consumed "
                    "and the portion consumed from the starting tank. They "
                    "are not historical receipt values. Fuel purchases at "
                    "planned stops are reported separately in "
                    "fuel_stop_plan.summary.estimated_fuel_cost."
                ),
            },
            "fuel_stop_plan": fuel_stop_plan,
            "station_data": {
                "priced_station_count": len(usable_stations),
                "verified_location_count": verified_station_count,
                "unverified_location_count": unverified_station_count,
                "positioned_station_count": len(positioned_stations),
                "positioned_verified_count": positioned_verified_count,
                "positioned_unverified_count": positioned_unverified_count,
                "price_source": "Original assessment CSV dataset",
                "location_source": "OpenStreetMap candidate coordinates",
                "location_accuracy_note": (
                    "OSM candidate coordinates are used as supplied. "
                    "Some locations are unverified and may be approximate. "
                    "Location confidence scores are heuristic, not "
                    "statistical probabilities. Verify a station before "
                    "relying on its location for an actual journey."
                ),
                "external_station_search": (
                    "Not requested. Fuel-stop optimization uses only "
                    "assessment-priced stations with OSM candidate coordinates."
                ),
            },
        }

    except (
        GeocodingError,
        GeoapifyError,
        RouteGeometryError,
        StopOptimizationError,
    ) as exc:
        raise RoutePlanningError(str(exc)) from exc
