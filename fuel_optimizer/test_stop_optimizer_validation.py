"""Tests for the optimizer's normalized input contract."""

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_optimizer_utils import StopOptimizationError
from fuel_optimizer.services.stop_optimizer_validation import (
    validate_optimizer_inputs,
)


class OptimizerInputValidationTests(SimpleTestCase):
    def setUp(self):
        self.inputs = {
            "route_distance_miles": 100,
            "fuel_economy_mpg": 25,
            "tank_capacity_gallons": 15,
            "current_fuel_gallons": 10,
            "desired_remaining_fuel_gallons": 0,
            "target_stop_count": None,
            "station_price_preference": "cheapest",
        }

    def test_normalizes_reserve_to_one_gallon(self):
        result = validate_optimizer_inputs(**self.inputs)

        self.assertEqual(result.destination_reserve_gallons, 1.0)
        self.assertIsNone(result.target_stop_count)

    def test_preserves_explicit_target_and_reserve(self):
        result = validate_optimizer_inputs(
            **{
                **self.inputs,
                "target_stop_count": 2,
                "desired_remaining_fuel_gallons": 3,
            }
        )

        self.assertEqual(result.target_stop_count, 2)
        self.assertEqual(result.destination_reserve_gallons, 3.0)

    def test_rejects_boolean_stop_count(self):
        with self.assertRaises(StopOptimizationError):
            validate_optimizer_inputs(
                **{**self.inputs, "target_stop_count": True}
            )

    def test_rejects_unhashable_price_preference(self):
        with self.assertRaises(StopOptimizationError):
            validate_optimizer_inputs(
                **{**self.inputs, "station_price_preference": []}
            )

    def test_rejects_non_finite_numeric_values(self):
        with self.assertRaises(StopOptimizationError):
            validate_optimizer_inputs(
                **{**self.inputs, "route_distance_miles": float("nan")}
            )
