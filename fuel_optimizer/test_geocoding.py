"""Unit tests for the Geoapify geocoding adapter and its cache."""

from unittest.mock import Mock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuel_optimizer.services.geocoding import (
    GeocodingError,
    geocode_address,
)


@override_settings(GEOAPIFY_API_KEY="test-key")
class GeocodingServiceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_returns_normalized_location(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "results": [
                {
                    "lat": 30.2672,
                    "lon": -97.7431,
                    "formatted": "Austin, Texas, USA",
                }
            ]
        }
        mock_get.return_value = response

        result = geocode_address("Austin, TX")

        self.assertEqual(result["latitude"], 30.2672)
        self.assertEqual(result["longitude"], -97.7431)
        self.assertEqual(result["formatted_address"], "Austin, Texas, USA")
        mock_get.assert_called_once()

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_successful_lookup_is_cached(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "results": [{"lat": 30.0, "lon": -97.0, "formatted": "Austin"}]
        }
        mock_get.return_value = response

        first = geocode_address("Austin, TX")
        second = geocode_address("  AUSTIN, tx  ")

        self.assertEqual(first, second)
        mock_get.assert_called_once()

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_no_results_raises_domain_error(self, mock_get):
        response = Mock()
        response.json.return_value = {"results": []}
        mock_get.return_value = response

        with self.assertRaisesMessage(GeocodingError, "No matching US location"):
            geocode_address("Unknown place")

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_missing_coordinates_raise_domain_error(self, mock_get):
        response = Mock()
        response.json.return_value = {"results": [{"formatted": "Austin"}]}
        mock_get.return_value = response

        with self.assertRaises(GeocodingError):
            geocode_address("Austin, TX")

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_out_of_range_coordinates_are_rejected(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "results": [{"lat": 95.0, "lon": -97.0, "formatted": "Invalid"}]
        }
        mock_get.return_value = response

        with self.assertRaisesMessage(GeocodingError, "outside valid bounds"):
            geocode_address("Invalid location")

    @patch("fuel_optimizer.services.geocoding.requests.get")
    def test_network_failure_is_wrapped(self, mock_get):
        import requests

        mock_get.side_effect = requests.Timeout()

        with self.assertRaisesMessage(
            GeocodingError,
            "address lookup service is currently unavailable",
        ):
            geocode_address("Austin, TX")

    @override_settings(GEOAPIFY_API_KEY=None)
    def test_missing_api_key_fails_before_network_request(self):
        with patch("fuel_optimizer.services.geocoding.requests.get") as mock_get:
            with self.assertRaises(GeocodingError):
                geocode_address("Austin, TX")
        mock_get.assert_not_called()
