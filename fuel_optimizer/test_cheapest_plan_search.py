"""Tests for carrying fuel forward under the cheapest preference."""

import random

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_optimizer import optimize_fuel_stops


def _station(station_id, miles, price):
    return {
        "station_id": station_id,
        "route_distance_miles": miles,
        "distance_from_route_miles": 0,
        "retail_price": price,
    }


def _exhaustive_cost(stations, distance, start, tank):
    """Try every whole-gallon purchase; 10 miles uses one gallon."""
    points = [(s["route_distance_miles"], s["retail_price"]) for s in stations]
    costs = {start: 0}
    position = 0
    for miles, price in [*points, (distance, None)]:
        used = (miles - position) // 10
        position = miles
        costs = {f - used: c for f, c in costs.items() if f - used >= 1}
        if price is None:
            return min(costs.values(), default=None)
        for fuel, cost in list(costs.items()):
            for filled in range(fuel + 1, tank + 1):
                total = cost + (filled - fuel) * price
                if total < costs.get(filled, float("inf")):
                    costs[filled] = total


class CarryForwardTests(SimpleTestCase):
    def _plan(self, stations, distance, start, tank, target=None):
        return optimize_fuel_stops(
            stations=stations,
            route_distance_miles=distance,
            fuel_economy_mpg=10,
            tank_capacity_gallons=tank,
            current_fuel_gallons=start,
            desired_remaining_fuel_gallons=1,
            target_stop_count=target,
            station_price_preference="cheapest",
            variation_percent=0,
        )

    def test_fills_up_at_cheap_station(self):
        stations = [_station(1, 400, 3), _station(2, 700, 5)]
        for target in (None, 2):
            with self.subTest(target=target):
                plan = self._plan(stations, 1100, 50, 50, target)
                first, second = plan["planned_stops"]
                self.assertEqual(first["estimated_departure_fuel_gallons"], 50)
                self.assertEqual(second["recommended_purchase_gallons"], 21)
                self.assertEqual(plan["summary"]["estimated_fuel_cost"], 225)

    def test_matches_exhaustive_search(self):
        rng = random.Random(7)
        for case in range(400):
            miles = sorted(rng.sample(range(10, 400, 10), rng.randint(1, 7)))
            stations = [
                _station(i, m, rng.randint(2, 9)) for i, m in enumerate(miles)
            ]
            tank = rng.randint(8, 20)
            start = rng.randint(1, tank)
            with self.subTest(case=case):
                expected = _exhaustive_cost(stations, 400, start, tank)
                plan = self._plan(stations, 400, start, tank)
                if expected is None:
                    self.assertFalse(plan["feasible"])
                else:
                    self.assertEqual(
                        plan["summary"]["estimated_fuel_cost"], expected
                    )

    def test_requested_stop_count_stays_fuel_safe(self):
        rng = random.Random(11)
        for case in range(300):
            miles = sorted(rng.sample(range(10, 400, 10), rng.randint(2, 8)))
            stations = [
                _station(i, m, rng.randint(2, 9)) for i, m in enumerate(miles)
            ]
            tank = rng.randint(8, 20)
            start = rng.randint(1, tank)
            target = rng.randint(1, 5)
            with self.subTest(case=case):
                plan = self._plan(stations, 400, start, tank, target)
                fuel, position = start, 0
                for stop in plan["planned_stops"]:
                    fuel -= (stop["route_distance_miles"] - position) / 10
                    position = stop["route_distance_miles"]
                    self.assertGreaterEqual(fuel, 1)
                    self.assertGreater(stop["recommended_purchase_gallons"], 0)
                    fuel += stop["recommended_purchase_gallons"]
                    self.assertLessEqual(fuel, tank)
                if plan["feasible"]:
                    self.assertGreaterEqual(fuel - (400 - position) / 10, 1)
