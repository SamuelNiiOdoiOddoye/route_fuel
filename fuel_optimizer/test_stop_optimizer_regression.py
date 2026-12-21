"""Regression tests for fuel-stop optimization edge cases."""

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_plan_evaluation import (
    _evaluate_plan,
    _prepare_stations,
)
from fuel_optimizer.services.stop_plan_search import find_best_plan


class FuelStopPrecisionRegressionTests(SimpleTestCase):
    """Protect fuel-reserve calculations against floating-point errors."""

    def setUp(self):
        self.route_distance = 195.971092835

        self.quiktrip = {
            "station_id": 72652,
            "name": "Quiktrip #4148",
            "address": "I-35 & GRAND AVE PKWY",
            "city": "Pflugerville",
            "state": "TX",
            "retail_price": 2.88233333,
            "route_distance_miles": 10.563,
            "distance_from_route_miles": 0.092,
        }

        self.exxon = {
            "station_id": 70579,
            "name": "Exxon/One9 #1338",
            "address": "I-35 & CR-372",
            "city": "Jarrell",
            "state": "TX",
            "retail_price": 2.88566666,
            "route_distance_miles": 42.49,
            "distance_from_route_miles": 0.061,
        }

    def test_quiktrip_is_not_rejected_by_float_precision(self):
        """A mathematically feasible two-gallon arrival remains feasible."""

        prepared = _prepare_stations(
            [self.quiktrip],
            self.route_distance,
        )

        plan = _evaluate_plan(
            selected_stations=tuple(prepared),
            route_distance_miles=self.route_distance,
            current_fuel_gallons=4.0,
            tank_capacity_gallons=15.0,
            lower_mpg=23.75,
            average_mpg=25.0,
            destination_reserve_gallons=2.0,
        )

        self.assertIsNotNone(plan)
        assert plan is not None

        self.assertEqual(plan["stops"][0]["station_id"], 72652)
        self.assertEqual(
            plan["stops"][0]["recommended_purchase_gallons"],
            6.26,
        )
        self.assertGreaterEqual(
            plan["estimated_arrival_fuel_gallons"],
            2.0,
        )

    def test_cheapest_feasible_station_is_selected(self):
        """The cheapest feasible station wins without retaining every plan."""

        prepared = _prepare_stations(
            [self.exxon, self.quiktrip],
            self.route_distance,
        )

        plan, selected_count = find_best_plan(
            stations=prepared,
            route_distance_miles=self.route_distance,
            current_fuel_gallons=4.0,
            tank_capacity_gallons=15.0,
            lower_mpg=23.75,
            average_mpg=25.0,
            destination_reserve_gallons=2.0,
            target_stop_count=1,
            preference="cheapest",
        )

        self.assertIsNotNone(plan)
        self.assertEqual(selected_count, 1)
        assert plan is not None
        self.assertEqual(plan["stops"][0]["station_id"], 72652)
