
import hashlib
import json

import requests

from django.conf import settings
from django.core.cache import cache


# These are the official Geoapify API endpoints used by the application.
ROUTING_URL = "https://api.geoapify.com/v1/routing"
PLACES_URL = "https://api.geoapify.com/v2/places"

# Prevent API requests from waiting indefinitely if the service is unavailable.
REQUEST_TIMEOUT = 30


# This exception class handles errors related to Geoapify API requests.
# It allows the rest of the application to distinguish external API errors
# from other errors that may occur within our own code.
class GeoapifyError(Exception):
    """Raised when a Geoapify request fails."""


# This function retrieves the Geoapify API key from Django settings.
# Keeping the key in the environment prevents us from exposing it in source code.
def _get_api_key():
    api_key = settings.GEOAPIFY_API_KEY

    if not api_key:
        raise GeoapifyError(
            "GEOAPIFY_API_KEY is missing from your environment."
        )

    return api_key


# This function calculates a driving route between two geographical coordinates.
# Geoapify returns the route as GeoJSON, including its geometry, distance,
# and estimated travel time.
def get_driving_route(
    start_latitude,
    start_longitude,
    end_latitude,
    end_longitude,
):
    """Calculate a driving route between two coordinates.

    Successful routes are cached for six hours to avoid repeat API calls.
    """

    cache_payload = {
        "start": [round(start_latitude, 5), round(start_longitude, 5)],
        "end": [round(end_latitude, 5), round(end_longitude, 5)],
        "mode": "drive",
    }
    cache_digest = hashlib.sha256(
        json.dumps(cache_payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    cache_key = f"route_fuel:route:{cache_digest}"
    cached_route = cache.get(cache_key)
    if cached_route is not None:
        return cached_route

    # Geoapify expects each waypoint in latitude,longitude order.
    # The pipe character separates the starting point from the destination.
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
            timeout=REQUEST_TIMEOUT,
        )

        # Raise an HTTP error if Geoapify does not accept the request.
        response.raise_for_status()

        # Convert the JSON response into a Python dictionary.
        data = response.json()

    except requests.HTTPError as exc:
        # Avoid including the full request URL in error messages because
        # it may contain our private API key.
        status_code = exc.response.status_code if exc.response else "unknown"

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

    # Geoapify returns routes inside a GeoJSON FeatureCollection.
    features = data.get("features", [])

    if not features:
        raise GeoapifyError(
            "Geoapify did not return a route."
        )

    # We only need the first route returned by the routing service.
    route = features[0]
    properties = route.get("properties", {})
    geometry = route.get("geometry")

    # Ensure the route contains usable GeoJSON geometry.
    if (
        not isinstance(geometry, dict)
        or geometry.get("type") not in {"LineString", "MultiLineString"}
        or not geometry.get("coordinates")
    ):
        raise GeoapifyError(
            "The routing response does not contain valid route geometry."
        )

    # Return only the information needed by the rest of the application.
    route_result = {
        "geometry": geometry,
        "distance_meters": properties.get("distance"),
        "time_seconds": properties.get("time"),
        "polyline6": properties.get("polyline6"),
    }
    cache.set(cache_key, route_result, timeout=60 * 60 * 6)
    return route_result


# This function searches for fuel stations within a specified distance
# of a driving route using the Geoapify Places API.
#
# Instead of geocoding all 6,626 stations in our database, we search
# only around the route the user intends to travel.
def find_fuel_stations_along_route(
    route_geometry,
    buffer_meters=2000,
    limit=500,
):
    """Find fuel stations within a buffer around a driving route."""

    # A route geometry is required before we can search along it.
    if not route_geometry:
        raise ValueError("Route geometry is required.")

    # Geoapify requires a valid GeoJSON LineString or MultiLineString.
    if (
        not isinstance(route_geometry, dict)
        or route_geometry.get("type") not in {"LineString", "MultiLineString"}
        or not route_geometry.get("coordinates")
    ):
        raise ValueError("A valid GeoJSON route geometry is required.")

    # The search buffer is measured in metres and must not exceed
    # Geoapify's maximum supported distance of 100,000 metres.
    if not 0 < buffer_meters <= 100000:
        raise ValueError(
            "Buffer must be greater than 0 and no more than 100,000 metres."
        )

    # Geoapify allows between 1 and 500 results per request.
    if not 1 <= limit <= 500:
        raise ValueError("The result limit must be between 1 and 500.")

    # The Places API accepts a GeoJSON route geometry directly.
    # The buffer defines how far from the route fuel stations may be found.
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
            timeout=REQUEST_TIMEOUT,
        )

        # Raise an HTTP error if the Places API rejects the request.
        response.raise_for_status()

        # Convert the JSON response into a Python dictionary.
        data = response.json()

    except requests.HTTPError as exc:
        # Report the HTTP status without exposing the API key.
        status_code = exc.response.status_code if exc.response else "unknown"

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

    # Each feature represents a fuel station or other matching place.
    return data.get("features", [])
