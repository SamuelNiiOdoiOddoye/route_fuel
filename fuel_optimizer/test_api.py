
"""
Tests for the route preview REST API endpoint.

External route-planning services are mocked so these tests remain
independent of Geoapify and the fuel-station database.
"""

from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework import status
from rest_framework.test import APIClient

from fuel_optimizer.services.route_planner import RoutePlanningError


class RoutePreviewAPITests(SimpleTestCase):
    """Test successful, invalid, and failed route-preview requests."""

    endpoint = "/api/route/preview/"

    def setUp(self):
        self.client = APIClient()

        self.valid_payload = {
            "origin": "Austin, TX",
            "destination": "Dallas, TX",
            "fuel_economy_mpg": 25,
            "tank_capacity_gallons": 15,
            "fuel_type": "regular",
            "current_fuel_gallons": 4,
            "desired_remaining_fuel_gallons": 2,
            "target_stop_count": 1,
            "station_price_preference": "cheapest",
        }

        self.planned_result = {
            "route": {
                "distance_miles": 196.0,
                "duration_seconds": 10800,
            },
            "fuel_stop_plan": {
                "feasible": True,
                "target_stop_count": 1,
                "recommended_stop_count": 1,
                "target_was_met": True,
                "planned_stops": [],
                "alternatives": [],
            },
        }

    @patch("fuel_optimizer.views.plan_route")
    def test_valid_request_returns_successful_response(self, mock_plan):
        """A valid request should return the route-planning result."""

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

    def test_invalid_request_returns_validation_errors(self):
        """Invalid input should return HTTP 400 without planning a route."""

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
