
import hashlib

import requests
from django.conf import settings
from django.core.cache import cache


GEOCODING_URL = "https://api.geoapify.com/v1/geocode/search"
REQUEST_TIMEOUT = 30


class GeocodingError(Exception):
    """Raised when an address cannot be converted into coordinates."""


def geocode_address(address: str) -> dict:
    """
    Convert a US address or place name into geographic coordinates.

    Returns latitude, longitude, and formatted address.
    """

    cache_key = "route_fuel:geocode:" + hashlib.sha256(
        address.strip().casefold().encode("utf-8")
    ).hexdigest()
    cached_location = cache.get(cache_key)
    if cached_location is not None:
        return cached_location

    api_key = getattr(settings, "GEOAPIFY_API_KEY", None)

    if not api_key:
        raise GeocodingError("The geocoding API key is not configured.")

    try:
        response = requests.get(
            GEOCODING_URL,
            params={
                "text": address,
                "filter": "countrycode:us",
                "format": "json",
                "limit": 1,
                "apiKey": api_key,
            },
            timeout=REQUEST_TIMEOUT,
        )

        response.raise_for_status()
        data = response.json()

    except requests.RequestException as exc:
        raise GeocodingError(
            "The address lookup service is currently unavailable."
        ) from exc
    except ValueError as exc:
        raise GeocodingError(
            "The address lookup service returned an invalid response."
        ) from exc

    results = data.get("results", [])

    if not results:
        raise GeocodingError(
            f"No matching US location was found for: {address}"
        )

    result = results[0]

    if "lat" not in result or "lon" not in result:
        raise GeocodingError(
            "The address lookup did not return valid coordinates."
        )

    location = {
        "latitude": float(result["lat"]),
        "longitude": float(result["lon"]),
        "formatted_address": result.get("formatted", address),
    }
    cache.set(cache_key, location, timeout=60 * 60 * 24)
    return location
