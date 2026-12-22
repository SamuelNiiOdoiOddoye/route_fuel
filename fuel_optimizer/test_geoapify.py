"""Unit tests for Geoapify route retrieval and route-response caching."""

from unittest.mock import Mock, patch

import requests

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuel_optimizer.services.geoapify import GeoapifyError, get_driving_route


@override_settings(GEOAPIFY_API_KEY="test-key")
class GeoapifyRoutingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_normalizes_route_response(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "features": [
                {
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-97.0, 30.0], [-96.0, 31.0]],
                    },
                    "properties": {
                        "distance": 1609.344,
                        "time": 120,
                        "polyline6": "encoded",
                    },
                }
            ]
        }
        mock_get.return_value = response

        result = get_driving_route(30.0, -97.0, 31.0, -96.0)

        self.assertEqual(result["distance_meters"], 1609.344)
        self.assertEqual(result["time_seconds"], 120)
        self.assertEqual(result["polyline6"], "encoded")
        self.assertEqual(result["geometry"]["type"], "LineString")
        self.assertNotIn("apiKey", result)

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_successful_route_is_cached(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "features": [
                {
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-97.0, 30.0], [-96.0, 31.0]],
                    },
                    "properties": {"distance": 1000, "time": 60},
                }
            ]
        }
        mock_get.return_value = response

        first = get_driving_route(30.0, -97.0, 31.0, -96.0)
        second = get_driving_route(30.0, -97.0, 31.0, -96.0)

        self.assertEqual(first, second)
        mock_get.assert_called_once()

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_missing_route_raises_domain_error(self, mock_get):
        response = Mock()
        response.json.return_value = {"features": []}
        mock_get.return_value = response

        with self.assertRaisesMessage(GeoapifyError, "did not return a route"):
            get_driving_route(30.0, -97.0, 31.0, -96.0)

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_invalid_geometry_raises_domain_error(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "features": [{"geometry": {"type": "Point", "coordinates": [0, 0]}}]
        }
        mock_get.return_value = response

        with self.assertRaises(GeoapifyError):
            get_driving_route(30.0, -97.0, 31.0, -96.0)

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_missing_distance_data_raises_domain_error(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "features": [
                {
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-97.0, 30.0], [-96.0, 31.0]],
                    },
                    "properties": {"time": 60},
                }
            ]
        }
        mock_get.return_value = response

        with self.assertRaisesMessage(GeoapifyError, "distance or duration"):
            get_driving_route(30.0, -97.0, 31.0, -96.0)

    @override_settings(GEOAPIFY_API_KEY=None)
    def test_missing_api_key_fails_before_network_request(self):
        with patch("fuel_optimizer.services.geoapify.requests.get") as mock_get:
            with self.assertRaises(GeoapifyError):
                get_driving_route(30.0, -97.0, 31.0, -96.0)
        mock_get.assert_not_called()

    @patch("fuel_optimizer.services.geoapify.requests.get")
    def test_http_error_reports_status_code(self, mock_get):
        # A real Response is falsy for 4xx and 5xx statuses.
        response = requests.Response()
        response.status_code = 401
        mock_get.return_value = response

        with self.assertRaisesMessage(GeoapifyError, "HTTP status 401"):
            get_driving_route(30.0, -97.0, 31.0, -96.0)
