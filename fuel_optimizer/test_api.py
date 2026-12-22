
"""
Tests for the route preview REST API endpoint.

The route planner is mocked so these tests do not make external
Geoapify requests or depend on live fuel-station data.
"""

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework.throttling import AnonRateThrottle

from fuel_optimizer.services.route_planner import RoutePlanningError


class RoutePreviewAPITests(SimpleTestCase):
    """Test successful, invalid, and failed route-preview requests."""

    endpoint = "/api/route/preview/"

    def setUp(self):
        cache.clear()  # throttle history
        self.client = APIClient()

        self.valid_payload = {
            "origin": "Oklahoma City, OK",
            "destination": "Dallas, TX",
            "fuel_economy_mpg": 25,
            "tank_capacity_gallons": 15,
            "fuel_type": "regular",
            "current_fuel_gallons": 10,
            "desired_remaining_fuel_gallons": 2,
            "target_stop_count": 2,
            "station_price_preference": "cheapest",
        }

        self.planned_result = {
            "route": {
                "distance_miles": 196.0,
                "duration_seconds": 10800,
            },
            "fuel_stop_plan": {
                "feasible": True,
                "target_stop_count": 2,
                "recommended_stop_count": 2,
                "target_was_met": True,
                "planned_stops": [],
                "alternatives": [],
            },
        }

    @patch("fuel_optimizer.views.plan_route")
    def test_valid_request_returns_successful_response(self, mock_plan):
        """A valid request should return the complete planning response."""

        mock_plan.return_value = self.planned_result

        response = self.client.post(
            self.endpoint,
            self.valid_payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response_data = response.json()

        self.assertTrue(response_data["success"])
        self.assertIn("data", response_data)
        self.assertIn("route", response_data["data"])
        self.assertIn("fuel_stop_plan", response_data["data"])
        self.assertIn("vehicle", response_data["data"])
        self.assertIn("planning_preferences", response_data["data"])

        mock_plan.assert_called_once()

    @patch("fuel_optimizer.views.plan_route")
    def test_defaults_allow_a_minimal_origin_and_destination_request(self, mock_plan):
        """The API should apply the documented vehicle and auto-plan defaults."""

        mock_plan.return_value = self.planned_result

        response = self.client.post(
            self.endpoint,
            {
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.json()["success"])

        call = mock_plan.call_args.kwargs
        self.assertEqual(call["fuel_economy_mpg"], 10.0)
        self.assertEqual(call["tank_capacity_gallons"], 50.0)
        self.assertEqual(call["current_fuel_gallons"], 50.0)
        self.assertEqual(call["desired_remaining_fuel_gallons"], 1.0)
        self.assertIsNone(call["target_stop_count"])
        self.assertEqual(call["station_price_preference"], "cheapest")

    @patch("fuel_optimizer.views.plan_route")
    def test_empty_origin_returns_validation_error(self, mock_plan):
        """An empty origin should be rejected before route planning."""

        invalid_payload = {
            **self.valid_payload,
            "origin": "",
        }

        response = self.client.post(
            self.endpoint,
            invalid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        response_data = response.json()

        self.assertFalse(response_data["success"])
        self.assertIn("errors", response_data)
        self.assertIn("origin", response_data["errors"])

        mock_plan.assert_not_called()

    @patch("fuel_optimizer.views.plan_route")
    def test_negative_mpg_returns_validation_error(self, mock_plan):
        """Negative fuel economy should be rejected before planning."""

        invalid_payload = {
            **self.valid_payload,
            "fuel_economy_mpg": -5,
        }

        response = self.client.post(
            self.endpoint,
            invalid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        response_data = response.json()

        self.assertFalse(response_data["success"])
        self.assertIn("errors", response_data)
        self.assertIn(
            "fuel_economy_mpg",
            response_data["errors"],
        )

        mock_plan.assert_not_called()

    @patch("fuel_optimizer.views.plan_route")
    def test_route_planning_error_returns_bad_gateway(self, mock_plan):
        """A route-planning failure should return HTTP 502."""

        mock_plan.side_effect = RoutePlanningError(
            "The routing service is temporarily unavailable."
        )

        response = self.client.post(
            self.endpoint,
            self.valid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_502_BAD_GATEWAY,
        )

        response_data = response.json()

        self.assertFalse(response_data["success"])
        self.assertIn("error", response_data)
        self.assertIn(
            "routing service",
            response_data["error"].lower(),
        )

        mock_plan.assert_called_once()

    @patch("fuel_optimizer.views.plan_route")
    def test_unknown_address_returns_unprocessable(self, mock_plan):
        mock_plan.side_effect = RoutePlanningError("Not found.", 422)

        response = self.client.post(
            self.endpoint, self.valid_payload, format="json"
        )

        self.assertEqual(response.status_code, 422)

    @patch("fuel_optimizer.views.plan_route")
    def test_excess_requests_are_throttled(self, mock_plan):
        mock_plan.return_value = self.planned_result

        with patch.object(AnonRateThrottle, "get_rate", return_value="1/min"):
            first = self.client.post(
                self.endpoint, self.valid_payload, format="json"
            )
            self.planned_result.pop("vehicle", None)
            second = self.client.post(
                self.endpoint, self.valid_payload, format="json"
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
