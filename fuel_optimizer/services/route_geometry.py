
"""
Provides geographic calculations for positioning fuel stations along a route.

The route geometry comes from Geoapify.
Fuel station coordinates come from accepted OpenStreetMap candidates.

This module does not retrieve or modify fuel prices.
"""

import math
from typing import Any


# Approximate mean radius of the Earth, expressed in US miles.
EARTH_RADIUS_MILES = 3958.7613

# Only consider stations within this distance of the driving route.
DEFAULT_ROUTE_CORRIDOR_MILES = 2.0


class RouteGeometryError(ValueError):
    """Raised when route geometry or station coordinates are invalid."""


def _validate_coordinate(
    longitude: Any,
    latitude: Any,
    description: str,
) -> None:
    """Validate a longitude/latitude coordinate pair."""

    if (
        isinstance(longitude, bool)
        or isinstance(latitude, bool)
        or not isinstance(longitude, (int, float))
        or not isinstance(latitude, (int, float))
        or not math.isfinite(longitude)
        or not math.isfinite(latitude)
        or not -180 <= longitude <= 180
        or not -90 <= latitude <= 90
    ):
        raise RouteGeometryError(
            f"{description} contains invalid coordinates."
        )


def _haversine_distance(
    longitude_one: float,
    latitude_one: float,
    longitude_two: float,
    latitude_two: float,
) -> float:
    """Calculate the great-circle distance between two coordinates."""

    latitude_one_rad = math.radians(latitude_one)
    latitude_two_rad = math.radians(latitude_two)

    latitude_difference = math.radians(
        latitude_two - latitude_one
    )
    longitude_difference = math.radians(
        longitude_two - longitude_one
    )

    haversine = (
        math.sin(latitude_difference / 2) ** 2
        + math.cos(latitude_one_rad)
        * math.cos(latitude_two_rad)
        * math.sin(longitude_difference / 2) ** 2
    )

    central_angle = 2 * math.asin(
        math.sqrt(min(1.0, haversine))
    )

    return EARTH_RADIUS_MILES * central_angle


def _extract_route_segments(
    route_geometry: dict[str, Any],
) -> list[list[tuple[float, float]]]:
    """
    Extract ordered coordinate sequences from GeoJSON route geometry.

    Supports LineString and MultiLineString geometry.
    Coordinates are stored as (longitude, latitude).
    """

    if not isinstance(route_geometry, dict):
        raise RouteGeometryError(
            "Route geometry must be a GeoJSON object."
        )

    geometry_type = route_geometry.get("type")
    coordinates = route_geometry.get("coordinates")

    if geometry_type == "LineString":
        raw_segments = [coordinates]
    elif geometry_type == "MultiLineString":
        raw_segments = coordinates
    else:
        raise RouteGeometryError(
            "Route geometry must be a LineString or MultiLineString."
        )

    if not isinstance(raw_segments, list) or not raw_segments:
        raise RouteGeometryError(
            "Route geometry contains no coordinate sequences."
        )

    segments: list[list[tuple[float, float]]] = []

    for raw_segment in raw_segments:
        if not isinstance(raw_segment, list) or len(raw_segment) < 2:
            continue

        segment: list[tuple[float, float]] = []

        for coordinate in raw_segment:
            if (
                not isinstance(coordinate, (list, tuple))
                or len(coordinate) < 2
            ):
                raise RouteGeometryError(
                    "Route geometry contains an invalid coordinate."
                )

            longitude = coordinate[0]
            latitude = coordinate[1]

            _validate_coordinate(
                longitude,
                latitude,
                "Route geometry",
            )

            segment.append(
                (float(longitude), float(latitude))
            )

        if len(segment) >= 2:
            segments.append(segment)

    if not segments:
        raise RouteGeometryError(
            "Route geometry contains no usable route segments."
        )

    return segments


def _project_point_onto_segment(
    point_longitude: float,
    point_latitude: float,
    start_longitude: float,
    start_latitude: float,
    end_longitude: float,
    end_latitude: float,
) -> tuple[float, float, float]:
    """
    Project a station onto one route segment.

    Returns projected longitude, projected latitude, and the
    fraction along the segment (0 to 1).
    """

    mean_latitude = math.radians(
        (start_latitude + end_latitude) / 2
    )

    miles_per_degree_latitude = (
        math.pi * EARTH_RADIUS_MILES / 180
    )

    miles_per_degree_longitude = (
        miles_per_degree_latitude * math.cos(mean_latitude)
    )

    # Convert the segment and station position into local miles.
    segment_x = (
        end_longitude - start_longitude
    ) * miles_per_degree_longitude

    segment_y = (
        end_latitude - start_latitude
    ) * miles_per_degree_latitude

    point_x = (
        point_longitude - start_longitude
    ) * miles_per_degree_longitude

    point_y = (
        point_latitude - start_latitude
    ) * miles_per_degree_latitude

    segment_length_squared = (
        segment_x ** 2 + segment_y ** 2
    )

    # Handle a segment whose endpoints are identical.
    if segment_length_squared == 0:
        fraction = 0.0
    else:
        fraction = (
            point_x * segment_x + point_y * segment_y
        ) / segment_length_squared

        # Keep the projected point on the segment.
        fraction = max(0.0, min(1.0, fraction))

    projected_longitude = (
        start_longitude
        + fraction * (end_longitude - start_longitude)
    )

    projected_latitude = (
        start_latitude
        + fraction * (end_latitude - start_latitude)
    )

    return (
        projected_longitude,
        projected_latitude,
        fraction,
    )


def project_stations_to_route(
    stations: list[dict[str, Any]],
    route_geometry: dict[str, Any],
    max_distance_miles: float = DEFAULT_ROUTE_CORRIDOR_MILES,
) -> list[dict[str, Any]]:
    """
    Position fuel stations along a driving route.

    Each returned station includes:
        route_distance_miles:
            Cumulative distance from the route origin to the
            station's nearest projected point on the route.

        distance_from_route_miles:
            Straight-line distance between the station and its
            nearest point on the route.

    Stations outside the configured route corridor are excluded.

    Input station dictionaries are copied, not modified.
    """

    if (
        isinstance(max_distance_miles, bool)
        or not isinstance(max_distance_miles, (int, float))
        or not math.isfinite(max_distance_miles)
        or max_distance_miles < 0
    ):
        raise RouteGeometryError(
            "Maximum route distance must be a valid non-negative number."
        )

    if not isinstance(stations, list):
        raise RouteGeometryError(
            "Stations must be supplied as a list."
        )

    route_segments = _extract_route_segments(route_geometry)

    # Build route edges with their cumulative distance from the origin.
    route_edges: list[dict[str, Any]] = []
    cumulative_distance = 0.0

    for coordinate_sequence in route_segments:
        for index in range(len(coordinate_sequence) - 1):
            start = coordinate_sequence[index]
            end = coordinate_sequence[index + 1]

            segment_distance = _haversine_distance(
                start[0],
                start[1],
                end[0],
                end[1],
            )

            route_edges.append(
                {
                    "start": start,
                    "end": end,
                    "cumulative_distance": cumulative_distance,
                    "segment_distance": segment_distance,
                }
            )

            cumulative_distance += segment_distance

    if not route_edges:
        raise RouteGeometryError(
            "Route geometry does not contain usable edges."
        )

    # Cheaply discard stations outside the route's expanded bounding box.
    # Any point within the configured corridor must fall inside this box;
    # the exact segment projection below remains the final distance check.
    route_coordinates = [
        coordinate
        for sequence in route_segments
        for coordinate in sequence
    ]
    minimum_longitude = min(point[0] for point in route_coordinates)
    maximum_longitude = max(point[0] for point in route_coordinates)
    minimum_latitude = min(point[1] for point in route_coordinates)
    maximum_latitude = max(point[1] for point in route_coordinates)
    latitude_margin = max_distance_miles / 69.0
    expanded_max_latitude = min(
        89.9,
        max(abs(minimum_latitude), abs(maximum_latitude))
        + latitude_margin,
    )
    longitude_scale = max(
        0.01,
        math.cos(math.radians(expanded_max_latitude)),
    )
    longitude_margin = (
        max_distance_miles / (69.172 * longitude_scale)
    )

    positioned_stations: list[dict[str, Any]] = []

    for station in stations:
        if not isinstance(station, dict):
            continue

        longitude = station.get("longitude")
        latitude = station.get("latitude")

        # Reject missing or non-numeric station coordinates.
        if (
            isinstance(longitude, bool)
            or isinstance(latitude, bool)
            or not isinstance(longitude, (int, float))
            or not isinstance(latitude, (int, float))
        ):
            continue

        try:
            _validate_coordinate(
                longitude,
                latitude,
                "Fuel station",
            )
        except RouteGeometryError:
            # Invalid station locations cannot be used safely.
            continue

        # Convert validated coordinates to floats for calculations.
        longitude = float(longitude)
        latitude = float(latitude)

        # This filter is deliberately conservative. It cannot remove a
        # station that is within max_distance_miles of any route segment.
        if (
            longitude < minimum_longitude - longitude_margin
            or longitude > maximum_longitude + longitude_margin
            or latitude < minimum_latitude - latitude_margin
            or latitude > maximum_latitude + latitude_margin
        ):
            continue

        best_match: dict[str, float] | None = None

        # Find the nearest point on any route edge.
        for edge in route_edges:
            start_longitude, start_latitude = edge["start"]
            end_longitude, end_latitude = edge["end"]

            (
                projected_longitude,
                projected_latitude,
                fraction,
            ) = _project_point_onto_segment(
                longitude,
                latitude,
                start_longitude,
                start_latitude,
                end_longitude,
                end_latitude,
            )

            distance_from_route = _haversine_distance(
                longitude,
                latitude,
                projected_longitude,
                projected_latitude,
            )

            distance_along_route = (
                edge["cumulative_distance"]
                + fraction * edge["segment_distance"]
            )

            if (
                best_match is None
                or distance_from_route
                < best_match["distance_from_route_miles"]
            ):
                best_match = {
                    "route_distance_miles": distance_along_route,
                    "distance_from_route_miles": distance_from_route,
                }

        if best_match is None:
            continue

        # Exclude stations outside the configured route corridor.
        if (
            best_match["distance_from_route_miles"]
            > max_distance_miles
        ):
            continue

        positioned_station = dict(station)

        positioned_station.update(
            {
                "route_distance_miles": round(
                    best_match["route_distance_miles"],
                    3,
                ),
                "distance_from_route_miles": round(
                    best_match["distance_from_route_miles"],
                    3,
                ),
            }
        )

        positioned_stations.append(positioned_station)

    # Sort stations in the order a driver encounters them.
    positioned_stations.sort(
        key=lambda item: item["route_distance_miles"]
    )

    return positioned_stations
