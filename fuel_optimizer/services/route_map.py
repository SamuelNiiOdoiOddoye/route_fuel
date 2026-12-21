"""GeoJSON serialization for route and fuel-station map layers."""

import math
from typing import Any


MAP_DATA_NOTE = (
    "Station markers are included only when the underlying OSM candidate "
    "has coordinates. Some station locations are provisional and unverified."
)


def _point_feature(
    station: dict[str, Any],
    feature_type: str,
    **extra_properties: Any,
) -> dict[str, Any] | None:
    """Serialize one station as a GeoJSON Point when coordinates exist."""
    latitude = station.get("latitude")
    longitude = station.get("longitude")
    if latitude is None or longitude is None:
        return None
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError, OverflowError):
        return None
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return None

    properties = {
        "feature_type": feature_type,
        "station_id": station.get("station_id"),
        "name": station.get("name"),
        "retail_price": station.get("retail_price"),
        **extra_properties,
    }
    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {
            "type": "Point",
            "coordinates": [longitude, latitude],
        },
    }


def _planned_stop_features(
    planned_stops: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create map features for primary recommended stations."""
    features = []
    for stop in planned_stops:
        feature = _point_feature(
            stop,
            "planned_stop",
            route_distance_miles=stop.get("route_distance_miles"),
        )
        if feature is not None:
            features.append(feature)
    return features


def _alternative_stop_features(
    alternative_groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create map features for backup stations and their replaced stops."""
    features = []
    for group in alternative_groups:
        for station in group.get("alternatives", []):
            feature = _point_feature(
                station,
                "alternative_stop",
                replaces_station_id=group.get("planned_station_id"),
            )
            if feature is not None:
                features.append(feature)
    return features


def build_route_map(
    route_geometry: dict[str, Any],
    fuel_stop_plan: dict[str, Any],
) -> dict[str, Any]:
    """Build a GeoJSON FeatureCollection for the route and its stations."""
    features = [
        {
            "type": "Feature",
            "properties": {"feature_type": "route"},
            "geometry": route_geometry,
        }
    ]
    features.extend(
        _planned_stop_features(fuel_stop_plan.get("planned_stops", []))
    )
    features.extend(
        _alternative_stop_features(fuel_stop_plan.get("alternatives", []))
    )
    return {
        "type": "FeatureCollection",
        "features": features,
        "note": MAP_DATA_NOTE,
    }
