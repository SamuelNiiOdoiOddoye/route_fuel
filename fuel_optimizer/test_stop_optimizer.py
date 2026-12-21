
"""
Tests for the fuel-stop optimization service.

Synthetic station records are used so these tests do not depend
on external APIs or unverified real-world station locations.

The tests cover:
- Requested stop counts and station price preferences.
- Fuel safety using conservative MPG estimates.
- Destination fuel reserves.
- Alternative station recommendations.
- Fallback when the requested stop count is not feasible.
- Journeys that can safely be completed without refuelling.
- Journeys that cannot safely be completed with available fuel.
"""

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_optimizer import optimize_fuel_stops
from fuel_optimizer.services.stop_optimizer_utils import StopOptimizationError


class StopOptimizerTests(SimpleTestCase):
    """Tests for fuel-stop selection and safety."""

    def setUp(self):
        # Synthetic stations positioned along a 300-mile route.
        # Prices represent the original assessment dataset price field.
        self.stations = [
            {
                "station_id": 1,
                "name": "Station A",
                "address": "100 Test Road",
                "city": "Test City",
                "state": "TX",
                "retail_price": "3.00000000",
                "route_distance_miles": 70.0,
                "distance_from_route_miles": 0.2,
            },
            {
                "station_id": 2,
                "name": "Station B",
                "address": "200 Test Road",
                "city": "Test City",
                "state": "TX",
                "retail_price": "2.50000000",
                "route_distance_miles": 140.0,
                "distance_from_route_miles": 0.3,
            },
            {
                "station_id": 3,
                "name": "Station C",
                "address": "300 Test Road",
                "city": "Test City",
                "state": "TX",
                "retail_price": "3.50000000",
                "route_distance_miles": 210.0,
                "distance_from_route_miles": 0.1,
            },
            {
                "station_id": 4,
                "name": "Station D",
                "address": "400 Test Road",
                "city": "Test City",
                "state": "TX",
                "retail_price": "2.80000000",
                "route_distance_miles": 250.0,
                "distance_from_route_miles": 0.4,
            },
        ]

    def optimize(self, **overrides):
        """Run optimization with common test vehicle settings."""

        settings = {
            "stations": self.stations,
            "route_distance_miles": 300.0,
            "fuel_economy_mpg": 25.0,
            "tank_capacity_gallons": 15.0,
            "current_fuel_gallons": 10.0,
            "desired_remaining_fuel_gallons": 1.5,
            "target_stop_count": 2,
            "station_price_preference": "no_preference",
        }

        settings.update(overrides)

        return optimize_fuel_stops(**settings)

    def test_selects_requested_number_of_stops(self):
        """The optimizer should meet the requested count when feasible."""

        result = self.optimize()

        self.assertTrue(result["feasible"])
        self.assertTrue(result["target_was_met"])
        self.assertEqual(result["recommended_stop_count"], 2)
        self.assertEqual(len(result["planned_stops"]), 2)

    def test_automatically_compares_feasible_stop_counts(self):
        """Omitting the target should choose the cheapest feasible plan."""

        result = self.optimize(
            target_stop_count=None,
            station_price_preference="cheapest",
        )

        self.assertTrue(result["feasible"])
        self.assertIsNone(result["target_stop_count"])
        self.assertTrue(result["target_was_met"])
        self.assertGreaterEqual(result["recommended_stop_count"], 1)
        self.assertIn("lowest-cost", result["message"])

    def test_automatic_planning_uses_zero_stops_when_safe(self):
        """A safe direct trip should not add an unnecessary fuel purchase."""

        result = self.optimize(
            stations=[],
            route_distance_miles=196.0,
            current_fuel_gallons=10.0,
            target_stop_count=None,
            station_price_preference="cheapest",
        )

        self.assertTrue(result["feasible"])
        self.assertEqual(result["recommended_stop_count"], 0)
        self.assertTrue(result["target_was_met"])
        self.assertEqual(result["summary"]["estimated_fuel_cost"], 0.0)
        self.assertEqual(result["summary"]["total_purchase_gallons"], 0.0)

    def test_cheapest_preference_selects_cheaper_stations(self):
        """Cheapest preference should minimize estimated purchase cost."""

        result = self.optimize(
            target_stop_count=1,
            station_price_preference="cheapest",
        )

        self.assertTrue(result["feasible"])

        selected_station = result["planned_stops"][0]

        # The selected station must be both useful and reachable.
        self.assertLessEqual(
            selected_station["retail_price"],
            3.0,
        )

    def test_expensive_preference_selects_higher_prices(self):
        """Expensive preference should prefer higher priced feasible stops."""

        result = self.optimize(
            target_stop_count=1,
            station_price_preference="expensive",
        )

        self.assertTrue(result["feasible"])

        selected_station = result["planned_stops"][0]

        self.assertGreaterEqual(
            selected_station["retail_price"],
            2.8,
        )

    def test_moderate_preference_uses_middle_of_price_range(self):
        """Moderate preference should favour prices near the median."""

        result = self.optimize(
            target_stop_count=1,
            station_price_preference="moderate",
        )

        self.assertTrue(result["feasible"])

        selected_station = result["planned_stops"][0]

        self.assertIn(
            selected_station["retail_price"],
            [2.8, 3.0],
        )

    def test_lower_mpg_is_used_for_fuel_safety(self):
        """Conservative MPG must determine required fuel."""

        result = self.optimize(
            target_stop_count=1,
        )

        self.assertTrue(result["feasible"])

        mpg = result["mpg_estimates"]

        self.assertLess(
            mpg["lower_mpg"],
            mpg["average_mpg"],
        )

        for stop in result["planned_stops"]:
            self.assertGreaterEqual(
                stop["estimated_arrival_fuel_gallons"],
                1.0,
            )

    def test_destination_reserve_is_enforced(self):
        """The destination reserve must not fall below the requested value."""

        result = self.optimize(
            desired_remaining_fuel_gallons=3.0,
        )

        self.assertTrue(result["feasible"])

        self.assertGreaterEqual(
            result["summary"]["estimated_arrival_fuel_gallons"],
            3.0,
        )

    def test_minimum_one_gallon_reserve_is_enforced(self):
        """A requested reserve below one gallon must be raised."""

        result = self.optimize(
            desired_remaining_fuel_gallons=0.25,
        )

        self.assertEqual(
            result["minimum_reserve_gallons"],
            1.0,
        )

    def test_returns_alternatives_for_planned_stops(self):
        """Each planned stop should have an alternatives entry."""

        result = self.optimize()

        self.assertTrue(result["feasible"])

        self.assertEqual(
            len(result["alternatives"]),
            len(result["planned_stops"]),
        )

    def test_unreachable_stations_are_not_selected(self):
        """A station beyond the vehicle's safe range must not be selected."""

        result = self.optimize(
            stations=[
                {
                    "station_id": 10,
                    "name": "Unreachable Station",
                    "retail_price": "1.00000000",
                    "route_distance_miles": 250.0,
                    "distance_from_route_miles": 0.1,
                }
            ],
            current_fuel_gallons=5.0,
            target_stop_count=1,
        )

        self.assertFalse(result["feasible"])
        self.assertEqual(result["planned_stops"], [])

    def test_falls_back_to_zero_stops_when_journey_is_safe(self):
        """
        A requested stop count should fall back to zero when the vehicle
        can safely complete the journey without refuelling.
        """

        result = self.optimize(
            stations=[],
            route_distance_miles=196.0,
            current_fuel_gallons=10.0,
            target_stop_count=3,
        )

        self.assertTrue(result["feasible"])
        self.assertEqual(result["target_stop_count"], 3)
        self.assertEqual(result["recommended_stop_count"], 0)
        self.assertFalse(result["target_was_met"])
        self.assertTrue(result["adjustment_required"])

        self.assertEqual(result["planned_stops"], [])
        self.assertEqual(result["alternatives"], [])

        self.assertEqual(result["summary"]["stop_count"], 0)
        self.assertEqual(
            result["summary"]["total_purchase_gallons"],
            0.0,
        )

        # Conservative fuel estimates must preserve the destination reserve.
        self.assertGreaterEqual(
            result["summary"]["estimated_arrival_fuel_gallons"],
            1.5,
        )

    def test_accepts_zero_stops_when_driver_requests_zero(self):
        """A safe direct journey should meet an explicit zero-stop request."""

        result = self.optimize(
            stations=[],
            route_distance_miles=196.0,
            current_fuel_gallons=10.0,
            target_stop_count=0,
        )

        self.assertTrue(result["feasible"])
        self.assertEqual(result["target_stop_count"], 0)
        self.assertEqual(result["recommended_stop_count"], 0)
        self.assertTrue(result["target_was_met"])
        self.assertFalse(result["adjustment_required"])

        self.assertEqual(result["planned_stops"], [])
        self.assertEqual(result["alternatives"], [])
        self.assertEqual(result["summary"]["stop_count"], 0)

        self.assertGreaterEqual(
            result["summary"]["estimated_arrival_fuel_gallons"],
            1.5,
        )

    def test_rejects_unsafe_journey_when_no_stations_are_available(self):
        """
        The optimizer must reject a journey when available fuel cannot
        cover the route and no usable refuelling stations exist.
        """

        result = self.optimize(
            stations=[],
            route_distance_miles=300.0,
            current_fuel_gallons=10.0,
            target_stop_count=0,
        )

        self.assertFalse(result["feasible"])
        self.assertIsNone(result["recommended_stop_count"])
        self.assertEqual(result["planned_stops"], [])

    def test_station_without_dataset_price_is_rejected(self):
        """A station without an original dataset price is invalid."""

        stations = [
            {
                "station_id": 99,
                "name": "Missing Price Station",
                "route_distance_miles": 100.0,
                "distance_from_route_miles": 0.1,
            }
        ]

        with self.assertRaises(StopOptimizationError):
            self.optimize(stations=stations)

    def test_invalid_price_preference_is_rejected(self):
        """Unsupported price preferences must be rejected."""

        with self.assertRaises(StopOptimizationError):
            self.optimize(
                station_price_preference="random",
            )

    def test_non_finite_route_distance_is_rejected(self):
        """NaN and infinity must not enter route feasibility calculations."""

        for distance in (float("nan"), float("inf")):
            with self.subTest(distance=distance):
                with self.assertRaises(StopOptimizationError):
                    self.optimize(route_distance_miles=distance)

    def test_invalid_stop_count_is_rejected(self):
        """Negative stop counts must be rejected."""

        with self.assertRaises(StopOptimizationError):
            self.optimize(target_stop_count=-1)
