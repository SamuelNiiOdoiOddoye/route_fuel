"""Tests for carrying fuel forward under the cheapest preference."""

import random

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_optimizer import optimize_fuel_stops


def _station(station_id, miles, price, detour=0):
    return {
        "station_id": station_id,
        "route_distance_miles": miles,
        "distance_from_route_miles": detour,
        "retail_price": price,
    }


def _exhaustive_cost(stations, distance, start, tank):
    """Try every whole-gallon purchase, including skipping each station."""
    # States are (fuel, position, off-route miles of the last stop).
    states = {(start, 0, 0): 0}
    for station in stations:
        miles = station["route_distance_miles"]
        off = station["distance_from_route_miles"]
        for (fuel, position, last_off), cost in list(states.items()):
            arrival = fuel - (miles - position + last_off + off) // 10
            if arrival < 1:
                continue
            for filled in range(arrival + 1, tank + 1):
                key = (filled, miles, off)
                total = cost + (filled - arrival) * station["retail_price"]
                states[key] = min(total, states.get(key, total))
    return min(
        (
            cost
            for (fuel, position, off), cost in states.items()
            if fuel - (distance - position + off) // 10 >= 1
        ),
        default=None,
    )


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
                _station(i, m, rng.randint(2, 9), rng.choice((0, 10)))
                for i, m in enumerate(miles)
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

    def test_detour_fuel_is_counted(self):
        # 300 + 10 miles in, 10 miles back out + 300 to the destination.
        plan = self._plan([_station(1, 300, 3, 10)], 600, 35, 40)
        stop = plan["planned_stops"][0]
        self.assertEqual(stop["estimated_arrival_fuel_gallons"], 4)
        self.assertEqual(stop["recommended_purchase_gallons"], 28)
        self.assertEqual(
            plan["summary"]["conservative_consumption_gallons"], 62
        )
