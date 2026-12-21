"""Validation tests for the route-preview request contract."""

from django.test import SimpleTestCase
from rest_framework.exceptions import ErrorDetail

from fuel_optimizer.serializers import RouteRequestSerializer


class RouteRequestSerializerTests(SimpleTestCase):
    def test_minimal_request_applies_documented_defaults(self):
        serializer = RouteRequestSerializer(
            data={"origin": "Austin, TX", "destination": "Dallas, TX"}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["fuel_economy_mpg"], 10.0)
        self.assertEqual(serializer.validated_data["tank_capacity_gallons"], 50.0)
        self.assertEqual(serializer.validated_data["current_fuel_gallons"], 50.0)
        self.assertEqual(serializer.validated_data["desired_remaining_fuel_gallons"], 1.0)
        self.assertIsNone(serializer.validated_data["target_stop_count"])
        self.assertEqual(serializer.validated_data["station_price_preference"], "cheapest")

    def test_tank_capacity_defaults_to_500_mile_range_for_custom_mpg(self):
        serializer = RouteRequestSerializer(
            data={
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
                "fuel_economy_mpg": 25,
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["tank_capacity_gallons"], 20.0)
        self.assertEqual(serializer.validated_data["current_fuel_gallons"], 20.0)

    def test_explicit_vehicle_values_are_preserved(self):
        serializer = RouteRequestSerializer(
            data={
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
                "fuel_economy_mpg": 25,
                "tank_capacity_gallons": 15,
                "current_fuel_gallons": 8,
                "desired_remaining_fuel_gallons": 2,
                "target_stop_count": 2,
                "station_price_preference": "moderate",
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["tank_capacity_gallons"], 15)
        self.assertEqual(serializer.validated_data["current_fuel_gallons"], 8)
        self.assertEqual(serializer.validated_data["target_stop_count"], 2)

    def test_rejects_starting_fuel_above_tank_capacity(self):
        serializer = RouteRequestSerializer(
            data={
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
                "tank_capacity_gallons": 15,
                "current_fuel_gallons": 16,
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("current_fuel_gallons", serializer.errors)

    def test_rejects_reserve_above_tank_capacity(self):
        serializer = RouteRequestSerializer(
            data={
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
                "tank_capacity_gallons": 15,
                "desired_remaining_fuel_gallons": 16,
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("desired_remaining_fuel_gallons", serializer.errors)

    def test_rejects_invalid_station_price_preference(self):
        serializer = RouteRequestSerializer(
            data={
                "origin": "Austin, TX",
                "destination": "Dallas, TX",
                "station_price_preference": "random",
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("station_price_preference", serializer.errors)

    def test_rejects_blank_origin(self):
        serializer = RouteRequestSerializer(
            data={"origin": " ", "destination": "Dallas, TX"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("origin", serializer.errors)
