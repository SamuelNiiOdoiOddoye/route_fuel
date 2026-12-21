
"""
API endpoint tests for Route Fuel.

These tests verify:
1. Successful route-preview requests.
2. Invalid request validation.
3. Route-planning error handling.

The route planner is mocked so these tests do not make
real requests to Geoapify or depend on external services.
"""

from typing import Any
from unittest.mock import patch

from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from fuel_optimizer.services.route_planner import RoutePlanningError


class RoutePreviewAPITests(APITestCase):
    """Tests for POST /api/route/preview/."""

    endpoint = "/api/route/preview/"

    def setUp(self) -> None:
        """Prepare a valid journey request for the tests."""

        self.client = APIClient()

        self.valid_payload = {
            "origin": "Austin, TX",
            "destination": "Dallas, TX",
            "fuel_economy_mpg": 25,
            "tank_capacity_gallons": 15,
            "fuel_type": "regular",
            "current_fuel_gallons": 10,
            "desired_remaining_fuel_gallons": 1.5,
            "target_stop_count": 2,
            "station_price_preference": "no_preference",
        }

        self.mock_plan = {
            "route": {
                "distance_miles": 196,
            },
            "fuel_stop_plan": {
                "feasible": True,
                "recommended_stop_count": 2,
            },
        }

    @patch("fuel_optimizer.views.plan_route")
    def test_valid_request_returns_success(
        self,
        mock_plan_route: Any,
    ) -> None:
        """A valid request should return a successful journey plan."""

        mock_plan_route.return_value = self.mock_plan

        response: Any = self.client.post(
            self.endpoint,
            self.valid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertTrue(response.data["success"])

        self.assertIn("route", response.data["data"])
        self.assertIn(
            "fuel_stop_plan",
            response.data["data"],
        )
        self.assertIn("vehicle", response.data["data"])
        self.assertIn(
            "planning_preferences",
            response.data["data"],
        )

        mock_plan_route.assert_called_once()

    @patch("fuel_optimizer.views.plan_route")
    def test_invalid_request_returns_validation_errors(
        self,
        mock_plan_route: Any,
    ) -> None:
        """Invalid input should return HTTP 400 without planning."""

        invalid_payload = self.valid_payload.copy()
        invalid_payload["origin"] = ""

        response: Any = self.client.post(
            self.endpoint,
            invalid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertFalse(response.data["success"])
        self.assertIn("errors", response.data)

        mock_plan_route.assert_not_called()

    @patch("fuel_optimizer.views.plan_route")
    def test_route_planning_error_returns_bad_gateway(
        self,
        mock_plan_route: Any,
    ) -> None:
        """Route-planning failures should return HTTP 502."""

        mock_plan_route.side_effect = RoutePlanningError(
            "The route provider could not generate a route."
        )

        response: Any = self.client.post(
            self.endpoint,
            self.valid_payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_502_BAD_GATEWAY,
        )
        self.assertFalse(response.data["success"])
        self.assertIn("error", response.data)
