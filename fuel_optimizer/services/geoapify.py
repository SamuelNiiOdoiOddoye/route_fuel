"""Geoapify adapters for driving routes and optional place searches."""

import hashlib
import json
import math
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache


ROUTING_URL = "https://api.geoapify.com/v1/routing"
PLACES_URL = "https://api.geoapify.com/v2/places"
REQUEST_TIMEOUT_SECONDS = 30
ROUTE_CACHE_SECONDS = 60 * 60 * 6


class GeoapifyError(Exception):
    """Raised when a Geoapify API response cannot satisfy a service request."""


def _get_api_key() -> str:
    """Read the Geoapify key from Django settings without exposing it."""
    api_key = getattr(settings, "GEOAPIFY_API_KEY", None)
    if not api_key:
        raise GeoapifyError(
            "GEOAPIFY_API_KEY is missing from your environment."
        )
    return api_key


def _build_route_cache_key(
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
) -> str:
    """Create a stable cache key for a direction-specific driving route."""
    route_identity = {
        "start": [round(start_latitude, 5), round(start_longitude, 5)],
        "end": [round(end_latitude, 5), round(end_longitude, 5)],
        "mode": "drive",
    }
    serialized_identity = json.dumps(route_identity, sort_keys=True)
    digest = hashlib.sha256(serialized_identity.encode("utf-8")).hexdigest()
    return f"route_fuel:route:{digest}"


def _request_route_payload(
    *,
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
) -> dict[str, Any]:
    """Request one route from Geoapify and return its JSON payload."""
    params = {
        "waypoints": (
            f"{start_latitude},{start_longitude}|"
            f"{end_latitude},{end_longitude}"
        ),
        "mode": "drive",
        "units": "metric",
        "details": "polyline6",
        "apiKey": _get_api_key(),
    }

    try:
        response = requests.get(
            ROUTING_URL,
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        # Do not include the request URL: Geoapify embeds the API key in it.
        status_code = exc.response.status_code if exc.response is not None else "unknown"
        raise GeoapifyError(
            f"Routing request failed with HTTP status {status_code}."
        ) from exc
    except requests.RequestException as exc:
        raise GeoapifyError(
            "A network error occurred while requesting the driving route."
        ) from exc
    except ValueError as exc:
        raise GeoapifyError(
            "Geoapify returned an invalid routing response."
        ) from exc

    if not isinstance(payload, dict):
        raise GeoapifyError("Geoapify returned an invalid routing response.")
    return payload


def _parse_route_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate Geoapify's GeoJSON response and normalize the first route."""
    features = payload.get("features")
    if not isinstance(features, list) or not features:
        raise GeoapifyError("Geoapify did not return a route.")

    feature = features[0]
    if not isinstance(feature, dict):
        raise GeoapifyError("Geoapify returned an invalid route feature.")

    geometry = feature.get("geometry")
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise GeoapifyError("The routing response is missing route properties.")

    if (
        not isinstance(geometry, dict)
        or geometry.get("type") not in {"LineString", "MultiLineString"}
        or not geometry.get("coordinates")
    ):
        raise GeoapifyError(
            "The routing response does not contain valid route geometry."
        )

    try:
        distance_meters = float(properties["distance"])
        duration_seconds = float(properties["time"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise GeoapifyError(
            "The routing response is missing valid distance or duration data."
        ) from exc

    if (
        not math.isfinite(distance_meters)
        or distance_meters <= 0
        or not math.isfinite(duration_seconds)
        or duration_seconds < 0
    ):
        raise GeoapifyError(
            "The routing response contains invalid distance or duration data."
        )

    return {
        "geometry": geometry,
        "distance_meters": distance_meters,
        "time_seconds": duration_seconds,
        "polyline6": properties.get("polyline6"),
    }


def get_driving_route(
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
) -> dict[str, Any]:
    """Return a normalized driving route, caching successful responses."""
    cache_key = _build_route_cache_key(
        start_latitude,
        start_longitude,
        end_latitude,
        end_longitude,
    )
    cached_route = cache.get(cache_key)
    if cached_route is not None:
        return cached_route

    payload = _request_route_payload(
        start_latitude=start_latitude,
        start_longitude=start_longitude,
        end_latitude=end_latitude,
        end_longitude=end_longitude,
    )
    route = _parse_route_payload(payload)
    cache.set(cache_key, route, timeout=ROUTE_CACHE_SECONDS)
    return route


def _validate_places_search(
    route_geometry: dict[str, Any],
    buffer_meters: int,
    limit: int,
) -> None:
    """Validate the GeoJSON corridor and supported Places API limits."""
    if (
        not isinstance(route_geometry, dict)
        or route_geometry.get("type") not in {"LineString", "MultiLineString"}
        or not route_geometry.get("coordinates")
    ):
        raise ValueError("A valid GeoJSON route geometry is required.")

    if not 0 < buffer_meters <= 100000:
        raise ValueError(
            "Buffer must be greater than 0 and no more than 100,000 metres."
        )
    if not 1 <= limit <= 500:
        raise ValueError("The result limit must be between 1 and 500.")


def find_fuel_stations_along_route(
    route_geometry: dict[str, Any],
    buffer_meters: int = 2000,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Find fuel places near a route; not used by price-based optimization."""
    if not route_geometry:
        raise ValueError("Route geometry is required.")
    _validate_places_search(route_geometry, buffer_meters, limit)

    payload = {
        "categories": ["service.vehicle.fuel"],
        "filter": {
            "type": "polyline",
            "geometry": route_geometry,
            "buffer": buffer_meters,
        },
        "limit": limit,
        "offset": 0,
    }

    try:
        response = requests.post(
            PLACES_URL,
            params={"apiKey": _get_api_key()},
            json=payload,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        data = response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else "unknown"
        raise GeoapifyError(
            f"Fuel station search failed with HTTP status {status_code}."
        ) from exc
    except requests.RequestException as exc:
        raise GeoapifyError(
            "A network error occurred while searching for fuel stations."
        ) from exc
    except ValueError as exc:
        raise GeoapifyError(
            "Geoapify returned an invalid Places response."
        ) from exc

    if not isinstance(data, dict):
        raise GeoapifyError("Geoapify returned an invalid Places response.")
    return data.get("features", [])
