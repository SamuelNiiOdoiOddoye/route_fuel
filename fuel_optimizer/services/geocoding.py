"""Geoapify address geocoding adapter with bounded response caching."""

import hashlib
import math
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache


GEOCODING_URL = "https://api.geoapify.com/v1/geocode/search"
REQUEST_TIMEOUT_SECONDS = 30
GEOCODING_CACHE_SECONDS = 60 * 60 * 24


class GeocodingError(Exception):
    """Raised when an address cannot be resolved into valid coordinates."""


class AddressNotFoundError(GeocodingError):
    """Raised when no US location matches the supplied address."""


def _build_cache_key(address: str) -> str:
    """Build a normalized cache key without storing the raw address."""
    normalized_address = " ".join(address.split()).casefold()
    digest = hashlib.sha256(normalized_address.encode("utf-8")).hexdigest()
    return f"route_fuel:geocode:{digest}"


def _get_api_key() -> str:
    """Read the Geoapify key from Django configuration."""
    api_key = getattr(settings, "GEOAPIFY_API_KEY", None)
    if not api_key:
        raise GeocodingError("The geocoding API key is not configured.")
    return api_key


def _request_geocoding(address: str) -> dict[str, Any]:
    """Make one bounded Geoapify request and return its JSON payload."""
    try:
        response = requests.get(
            GEOCODING_URL,
            params={
                "text": address,
                "filter": "countrycode:us",
                "format": "json",
                "limit": 1,
                "apiKey": _get_api_key(),
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise GeocodingError(
            "The address lookup service is currently unavailable."
        ) from exc
    except ValueError as exc:
        raise GeocodingError(
            "The address lookup service returned an invalid response."
        ) from exc

    if not isinstance(payload, dict):
        raise GeocodingError(
            "The address lookup service returned an invalid response."
        )
    return payload


def _parse_geocoding_result(
    payload: dict[str, Any],
    original_address: str,
) -> dict[str, Any]:
    """Validate and normalize the first geocoding result."""
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        raise AddressNotFoundError(
            f"No matching US location was found for: {original_address}"
        )

    result = results[0]
    if not isinstance(result, dict):
        raise GeocodingError(
            "The address lookup did not return valid coordinates."
        )

    try:
        latitude = float(result["lat"])
        longitude = float(result["lon"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise GeocodingError(
            "The address lookup did not return valid coordinates."
        ) from exc

    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise GeocodingError(
            "The address lookup returned coordinates outside valid bounds."
        )

    return {
        "latitude": latitude,
        "longitude": longitude,
        "formatted_address": result.get("formatted", original_address),
    }


def geocode_address(address: str) -> dict[str, Any]:
    """Resolve a US address, reusing successful lookups for 24 hours."""
    cache_key = _build_cache_key(address)
    cached_location = cache.get(cache_key)
    if cached_location is not None:
        return cached_location

    payload = _request_geocoding(address)
    location = _parse_geocoding_result(payload, address)
    cache.set(cache_key, location, timeout=GEOCODING_CACHE_SECONDS)
    return location
