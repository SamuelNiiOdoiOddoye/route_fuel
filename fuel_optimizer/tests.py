
"""
Unit tests for fuel calculations and route planning.

External geocoding and routing services are mocked so tests do not
depend on network availability or live third-party API responses.
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from fuel_optimizer.services.fuel_calculator import (
    FuelCalculationError,
    calculate_available_range,
    calculate_fuel_consumption,
    calculate_mpg_estimates,
    calculate_remaining_fuel,
    calculate_required_refuel,
    meters_to_miles,
)
from fuel_optimizer.services.geocoding import GeocodingError
from fuel_optimizer.services.geoapify import GeoapifyError
from fuel_optimizer.services.route_planner import (
    plan_route,
    RoutePlanningError,
)


# Shared test inputs for the route planner.
ROUTE_INPUTS = {
    "origin": "Oklahoma City, OK",
    "destination": "Tulsa, OK",
    "fuel_economy_mpg": 25,
    "tank_capacity_gallons": 15,
    "current_fuel_gallons": 10,
    "desired_remaining_fuel_gallons": 1.5,
    "target_stop_count": 1,
    "station_price_preference": "cheapest",
}


class MPGEstimateTests(SimpleTestCase):
    """Tests for lower, average, and upper MPG estimates."""

    def test_calculates_lower_average_and_upper_mpg(self):
        result = calculate_mpg_estimates(25)

        self.assertEqual(result["lower_mpg"], 23.75)
        self.assertEqual(result["average_mpg"], 25.0)
        self.assertEqual(result["upper_mpg"], 26.25)
        self.assertEqual(result["variation_percent"], 5.0)

    def test_supports_custom_variation_percentage(self):
        result = calculate_mpg_estimates(25, 10)

        self.assertEqual(result["lower_mpg"], 22.5)
        self.assertEqual(result["average_mpg"], 25.0)
        self.assertEqual(result["upper_mpg"], 27.5)

    def test_zero_variation_returns_reported_mpg(self):
        result = calculate_mpg_estimates(25, 0)

        self.assertEqual(result["lower_mpg"], 25)
        self.assertEqual(result["average_mpg"], 25)
        self.assertEqual(result["upper_mpg"], 25)

    def test_rejects_invalid_reported_mpg(self):
        with self.assertRaises(FuelCalculationError):
            calculate_mpg_estimates(0)

    def test_rejects_invalid_variation_percentage(self):
        for percentage in (-1, 100, 150):
            with self.subTest(percentage=percentage):
                with self.assertRaises(FuelCalculationError):
                    calculate_mpg_estimates(25, percentage)


class DistanceConversionTests(SimpleTestCase):
    """Tests for converting route distances into US miles."""

    def test_converts_meters_to_miles(self):
        result = meters_to_miles(1609.344)

        self.assertAlmostEqual(result, 1.0, places=5)

    def test_rejects_negative_distance(self):
        with self.assertRaises(FuelCalculationError):
            meters_to_miles(-100)


class FuelConsumptionTests(SimpleTestCase):
    """Tests for fuel consumption and available range."""

    def test_calculates_fuel_consumption(self):
        result = calculate_fuel_consumption(100, 25)

        self.assertEqual(result, 4)

    def test_rejects_negative_distance(self):
        with self.assertRaises(FuelCalculationError):
            calculate_fuel_consumption(-100, 25)

    def test_rejects_zero_mpg(self):
        with self.assertRaises(FuelCalculationError):
            calculate_fuel_consumption(100, 0)

    def test_calculates_remaining_fuel(self):
        result = calculate_remaining_fuel(10, 100, 25)

        self.assertEqual(result, 6)

    def test_calculates_available_range_after_reserve(self):
        result = calculate_available_range(10, 25, 1)

        self.assertEqual(result, 225)

    def test_enforces_minimum_one_gallon_reserve(self):
        with self.assertRaises(FuelCalculationError):
            calculate_available_range(10, 25, 0.5)


class RefuellingTests(SimpleTestCase):
    """Tests for fuel required between journey stops."""

    def test_calculates_required_refuelling_quantity(self):
        result = calculate_required_refuel(
            distance_to_next_stop_miles=100,
            fuel_economy_mpg=25,
            current_fuel_gallons=2,
            tank_capacity_gallons=15,
            desired_arrival_fuel_gallons=1,
        )

        self.assertTrue(result["feasible"])
        self.assertEqual(result["fuel_needed_gallons"], 4)
        self.assertEqual(result["purchase_quantity_gallons"], 3)
        self.assertEqual(result["departure_fuel_gallons"], 5)
        self.assertEqual(result["estimated_arrival_fuel_gallons"], 1)

    def test_rejects_leg_that_exceeds_tank_capacity(self):
        result = calculate_required_refuel(
            distance_to_next_stop_miles=400,
            fuel_economy_mpg=25,
            current_fuel_gallons=2,
            tank_capacity_gallons=15,
            desired_arrival_fuel_gallons=1,
        )

        self.assertFalse(result["feasible"])
        self.assertIsNotNone(result["reason"])

    def test_rejects_current_fuel_above_tank_capacity(self):
        with self.assertRaises(FuelCalculationError):
            calculate_required_refuel(
                distance_to_next_stop_miles=100,
                fuel_economy_mpg=25,
                current_fuel_gallons=16,
                tank_capacity_gallons=15,
            )

    def test_rejects_arrival_reserve_below_one_gallon(self):
        with self.assertRaises(FuelCalculationError):
            calculate_required_refuel(
                distance_to_next_stop_miles=100,
                fuel_economy_mpg=25,
                current_fuel_gallons=10,
                tank_capacity_gallons=15,
                desired_arrival_fuel_gallons=0.5,
            )


class RoutePlannerTests(SimpleTestCase):
    """Tests for the integrated route and fuel-stop planning service."""

    def setUp(self):
        """Prepare reusable mocked journey and station data."""

        self.origin_location = {
            "latitude": 35.0,
            "longitude": -97.0,
            "formatted_address": "Oklahoma City, OK",
        }

        self.destination_location = {
            "latitude": 36.0,
            "longitude": -96.0,
            "formatted_address": "Tulsa, OK",
        }

        # A 300-mile route makes a fuel stop necessary with
        # the test vehicle's starting fuel quantity.
        self.route = {
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [-97.0, 35.0],
                    [-96.0, 36.0],
                ],
            },
            "distance_meters": 482803.2,
            "time_seconds": 10800,
            "polyline6": "test-polyline",
        }

        # This price is deliberately supplied as a dataset value.
        # The optimizer must not obtain prices from Geoapify.
        self.usable_station = {
            "station_id": 1001,
            "name": "Test Fuel Station",
            "address": "100 Test Road",
            "city": "Oklahoma City",
            "state": "OK",
            "retail_price": 3.25,
            "latitude": 35.5,
            "longitude": -96.5,
            "location_provider": "openstreetmap",
            "external_place_id": "way/1001",
            "location_confidence": 0.95,
            "candidate_id": 1,
        }

        # The station has already been projected onto the route.
        self.positioned_station = {
            **self.usable_station,
            "route_distance_miles": 150.0,
            "distance_from_route_miles": 0.2,
        }

    def _mock_route_services(self):
        """
        Return patches for the external and data-access dependencies.

        The station-location projection is mocked separately from
        the original price and accepted-location data retrieval.
        """

        patches = [
            patch(
                "fuel_optimizer.services.route_planner.geocode_address",
                side_effect=[
                    self.origin_location,
                    self.destination_location,
                ],
            ),
            patch(
                "fuel_optimizer.services.route_planner.get_driving_route",
                return_value=self.route,
            ),
            patch(
                "fuel_optimizer.services.route_planner.get_usable_fuel_stations",
                return_value=[self.usable_station],
            ),
            patch(
                "fuel_optimizer.services.route_planner.project_stations_to_route",
                return_value=[self.positioned_station],
            ),
            patch(
                "fuel_optimizer.services.route_planner.find_fuel_stations_along_route",
                return_value=[
                    {"properties": {"name": "Live Candidate"}}
                ],
            ),
        ]

        return patches

    def test_generates_route_and_fuel_estimates(self):
        """The planner should return route and MPG estimates."""

        patches = self._mock_route_services()

        with (
            patches[0] as geocode,
            patches[1],
            patches[2],
            patches[3],
            patches[4],
        ):
            result = plan_route(**ROUTE_INPUTS)

        self.assertAlmostEqual(
            result["route"]["distance_miles"],
            300,
            places=2,
        )

        self.assertEqual(
            result["fuel_estimates"]["average_mpg"],
            25,
        )

        self.assertEqual(
            result["fuel_estimates"]["lower_mpg"],
            23.75,
        )

        self.assertEqual(
            result["fuel_estimates"]["upper_mpg"],
            26.25,
        )

        self.assertEqual(
            result["fuel_estimates"]["expected_consumption_gallons"],
            12,
        )

        self.assertEqual(geocode.call_count, 2)

    def test_includes_vehicle_and_fuel_stop_plan_inputs(self):
        """The planner should use and return the driver's inputs."""

        patches = self._mock_route_services()

        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
        ):
            result = plan_route(**ROUTE_INPUTS)

        # Match the actual field names returned by the optimizer.
        self.assertEqual(
            result["fuel_stop_plan"]["target_stop_count"],
            ROUTE_INPUTS["target_stop_count"],
        )

        self.assertEqual(
            result["fuel_stop_plan"]["recommended_stop_count"],
            ROUTE_INPUTS["target_stop_count"],
        )

        self.assertTrue(
            result["fuel_stop_plan"]["target_was_met"]
        )

        self.assertEqual(
            result["station_data"]["accepted_priced_station_count"],
            1,
        )

        self.assertEqual(
            result["station_data"]["positioned_station_count"],
            1,
        )

        self.assertEqual(
            result["station_data"]["live_candidate_count"],
            1,
        )

    def test_uses_assessment_price_and_accepted_station_data(self):
        """
        Only accepted priced station records should reach the optimizer.

        Live Geoapify candidates are kept separate from the optimizer.
        """

        patches = self._mock_route_services()

        with (
            patches[0],
            patches[1],
            patch(
                "fuel_optimizer.services.route_planner.get_usable_fuel_stations",
                return_value=[self.usable_station],
            ) as get_usable,
            patch(
                "fuel_optimizer.services.route_planner.project_stations_to_route",
                return_value=[self.positioned_station],
            ) as project,
            patches[4],
        ):
            result = plan_route(**ROUTE_INPUTS)

        get_usable.assert_called_once()
        project.assert_called_once()

        self.assertEqual(
            result["station_data"]["price_source"],
            "Original assessment CSV dataset",
        )

        self.assertEqual(
            result["station_data"]["location_source"],
            "Accepted OpenStreetMap candidates",
        )

    def test_wraps_geocoding_errors(self):
        """Geocoding failures should become RoutePlanningError."""

        with patch(
            "fuel_optimizer.services.route_planner.geocode_address",
            side_effect=GeocodingError("Address not found"),
        ):
            with self.assertRaises(RoutePlanningError):
                plan_route(**ROUTE_INPUTS)

    def test_wraps_routing_errors(self):
        """Routing failures should become RoutePlanningError."""

        with (
            patch(
                "fuel_optimizer.services.route_planner.geocode_address",
                side_effect=[
                    self.origin_location,
                    self.destination_location,
                ],
            ),
            patch(
                "fuel_optimizer.services.route_planner.get_driving_route",
                side_effect=GeoapifyError("Routing unavailable"),
            ),
        ):
            with self.assertRaises(RoutePlanningError):
                plan_route(**ROUTE_INPUTS)
