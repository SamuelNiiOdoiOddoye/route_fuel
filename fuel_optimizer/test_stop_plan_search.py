"""Regression tests for the exact fuel-stop dynamic program."""

from itertools import combinations
from statistics import median

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_plan_evaluation import _evaluate_plan
from fuel_optimizer.services.stop_plan_search import find_best_plan


class ExactStopPlanSearchTests(SimpleTestCase):
    """Compare the dynamic program with exhaustive search on small inputs."""

    def setUp(self):
        distances = [25, 55, 90, 125, 160, 190]
        prices = [3.50, 3.10, 3.90, 3.00, 3.40, 3.20]
        detours = [0.20, 0.10, 0.30, 0.05, 0.15, 0.25]
        self.stations = [
            {
                "station_id": index + 1,
                "name": f"Station {index + 1}",
                "address": f"{index + 1} Test Road",
                "city": "Austin",
                "state": "TX",
                "latitude": 30.0,
                "longitude": -97.0,
                "route_distance_miles": distance,
                "distance_from_route_miles": detours[index],
                "retail_price": prices[index],
                "_price": prices[index],
            }
            for index, distance in enumerate(distances)
        ]
        self.route_distance = 210.0
        self.current_fuel = 4.0
        self.tank_capacity = 12.0
        self.lower_mpg = 10.0
        self.average_mpg = 10.0
        self.reserve = 1.5

    def _evaluate(self, selected_stations):
        return _evaluate_plan(
            selected_stations=tuple(selected_stations),
            route_distance_miles=self.route_distance,
            current_fuel_gallons=self.current_fuel,
            tank_capacity_gallons=self.tank_capacity,
            lower_mpg=self.lower_mpg,
            average_mpg=self.average_mpg,
            destination_reserve_gallons=self.reserve,
        )

    def _primary_score(self, plan, preference, median_price):
        if preference == "cheapest":
            return plan["estimated_fuel_cost"]
        if preference == "expensive":
            return -plan["estimated_fuel_cost"]
        if preference == "moderate":
            return sum(
                abs(stop["retail_price"] - median_price)
                for stop in plan["stops"]
            )
        return plan["total_detour_miles"]

    def _brute_force(self, preference, target_stop_count):
        """Exhaustively enumerate all station subsets for this small fixture."""
        median_price = median(station["_price"] for station in self.stations)
        feasible_by_count = {}

        for count in range(len(self.stations) + 1):
            plans = []
            for selected in combinations(self.stations, count):
                plan = self._evaluate(selected)
                if plan is not None:
                    plans.append(plan)
            if plans:
                feasible_by_count[count] = plans

        if target_stop_count is None:
            candidate_counts = list(feasible_by_count)
        else:
            selected_count = min(
                feasible_by_count,
                key=lambda count: (
                    abs(count - target_stop_count),
                    count,
                ),
            )
            candidate_counts = [selected_count]

        best_count = None
        best_plan = None
        best_score = None

        for count in candidate_counts:
            for plan in feasible_by_count[count]:
                score = self._primary_score(
                    plan,
                    preference,
                    median_price,
                )
                if best_plan is None or score < best_score:
                    best_count = count
                    best_plan = plan
                    best_score = score

        return best_plan, best_count, best_score

    def test_matches_exhaustive_optimum_for_each_preference(self):
        """The exact algorithm must match exhaustive enumeration."""
        preferences = (
            "cheapest",
            "moderate",
            "expensive",
            "no_preference",
        )

        for preference in preferences:
            with self.subTest(preference=preference):
                expected, expected_count, expected_score = self._brute_force(
                    preference,
                    target_stop_count=None,
                )
                actual, actual_count = find_best_plan(
                    stations=self.stations,
                    route_distance_miles=self.route_distance,
                    current_fuel_gallons=self.current_fuel,
                    tank_capacity_gallons=self.tank_capacity,
                    lower_mpg=self.lower_mpg,
                    average_mpg=self.average_mpg,
                    destination_reserve_gallons=self.reserve,
                    target_stop_count=None,
                    preference=preference,
                )

                self.assertIsNotNone(expected)
                self.assertIsNotNone(actual)
                self.assertEqual(actual_count, expected_count)
                actual_score = self._primary_score(
                    actual,
                    preference,
                    median(
                        station["_price"] for station in self.stations
                    ),
                )
                self.assertAlmostEqual(
                    actual_score,
                    expected_score,
                    places=2,
                )

    def test_target_count_uses_nearest_feasible_count_and_is_optimal(self):
        """An infeasible target falls back to the nearest feasible count."""
        for preference in (
            "cheapest",
            "moderate",
            "expensive",
            "no_preference",
        ):
            with self.subTest(preference=preference):
                expected, expected_count, expected_score = self._brute_force(
                    preference,
                    target_stop_count=1,
                )
                actual, actual_count = find_best_plan(
                    stations=self.stations,
                    route_distance_miles=self.route_distance,
                    current_fuel_gallons=self.current_fuel,
                    tank_capacity_gallons=self.tank_capacity,
                    lower_mpg=self.lower_mpg,
                    average_mpg=self.average_mpg,
                    destination_reserve_gallons=self.reserve,
                    target_stop_count=1,
                    preference=preference,
                )

                self.assertEqual(actual_count, expected_count)
                actual_score = self._primary_score(
                    actual,
                    preference,
                    median(
                        station["_price"] for station in self.stations
                    ),
                )
                self.assertAlmostEqual(
                    actual_score,
                    expected_score,
                    places=2,
                )

    def test_supports_more_than_eight_stops_without_a_search_cap(self):
        """A feasible 13-stop journey is not truncated to eight stops."""
        stations = [
            {
                "station_id": index + 1,
                "name": f"Long Route Station {index + 1}",
                "address": "Test Road",
                "city": "Texas",
                "state": "TX",
                "route_distance_miles": 10.0 + index * 15.0,
                "distance_from_route_miles": 0.0,
                "retail_price": 3.25,
                "_price": 3.25,
            }
            for index in range(13)
        ]

        plan, selected_count = find_best_plan(
            stations=stations,
            route_distance_miles=200.0,
            current_fuel_gallons=2.0,
            tank_capacity_gallons=3.0,
            lower_mpg=10.0,
            average_mpg=10.0,
            destination_reserve_gallons=1.0,
            target_stop_count=12,
            preference="cheapest",
        )

        self.assertIsNotNone(plan)
        self.assertEqual(selected_count, 13)
        self.assertEqual(plan["stop_count"], 13)

    def test_zero_stop_plan_remains_available_when_direct_route_is_safe(self):
        """A direct trip is selected when no refuelling is required."""
        plan, selected_count = find_best_plan(
            stations=self.stations,
            route_distance_miles=20.0,
            current_fuel_gallons=4.0,
            tank_capacity_gallons=12.0,
            lower_mpg=10.0,
            average_mpg=10.0,
            destination_reserve_gallons=1.0,
            target_stop_count=None,
            preference="cheapest",
        )

        self.assertIsNotNone(plan)
        self.assertEqual(selected_count, 0)
        self.assertEqual(plan["stops"], [])
