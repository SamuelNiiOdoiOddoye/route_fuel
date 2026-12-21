
"""
Unit tests for fuel calculations and route planning.

External geocoding and routing services are mocked so tests do not
depend on network availability or live third-party API responses.
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from fuel_optimizer.models import (
    FuelStation,
    FuelStationLocationCandidate,
    RouteStationPositionCache,
)
from fuel_optimizer.services.station_data import get_usable_fuel_stations
from fuel_optimizer.services.route_planner import (
    _position_station_candidates,
)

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


class RoutePlannerTests(TestCase):
    """Tests for the integrated route and fuel-stop planning service."""

    def setUp(self):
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

        # Assessment dataset price with an unverified OSM location.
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
            "candidate_status": "review",
            "location_verified": False,
        }

        self.positioned_station = {
            **self.usable_station,
            "route_distance_miles": 150.0,
            "distance_from_route_miles": 0.2,
        }

    def _mock_route_services(self):
        """Mock external services and station-data dependencies."""

        return [
            patch(
                "fuel_optimizer.services.route_planner.geocode_address",
                side_effect=lambda address: (
                    self.origin_location
                    if address == ROUTE_INPUTS["origin"]
                    else self.destination_location
                ),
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
         ]

    def test_generates_route_and_fuel_estimates(self):
        """The planner should return route and MPG estimates."""

        patches = self._mock_route_services()

        with (
            patches[0] as geocode,
            patches[1],
            patches[2],
            patches[3],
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
        self.assertEqual(
            result["fuel_cost_estimates"]["estimated_cost_of_fuel_consumed"],
            39.0,
        )
        self.assertEqual(
            result["fuel_cost_estimates"]["estimated_starting_fuel_consumed_gallons"],
            6.0,
        )
        self.assertEqual(
            result["fuel_cost_estimates"]["estimated_cost_of_starting_fuel_consumed"],
            19.5,
        )
        self.assertEqual(result["map_data"]["type"], "FeatureCollection")
        self.assertEqual(
            result["map_data"]["features"][0]["properties"]["feature_type"],
            "route",
        )
        self.assertTrue(
            any(
                feature["properties"]["feature_type"] == "planned_stop"
                for feature in result["map_data"]["features"]
            )
        )

    def test_includes_vehicle_and_fuel_stop_plan_inputs(self):
        """The planner should use the driver's planning inputs."""

        patches = self._mock_route_services()

        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
        ):
            result = plan_route(**ROUTE_INPUTS)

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

        station_data = result["station_data"]

        self.assertEqual(station_data["priced_station_count"], 1)
        self.assertEqual(station_data["verified_location_count"], 0)
        self.assertEqual(station_data["unverified_location_count"], 1)

        self.assertEqual(station_data["positioned_station_count"], 1)
        self.assertEqual(station_data["positioned_verified_count"], 0)
        self.assertEqual(station_data["positioned_unverified_count"], 1)

 
    def test_uses_assessment_prices_and_discloses_unverified_locations(self):
        """
        Assessment prices and OSM candidate locations reach the optimizer.

        No additional live station search is made; only priced dataset stations are used.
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
         ):
            result = plan_route(**ROUTE_INPUTS)

        get_usable.assert_called_once()
        project.assert_called_once()

        station_data = result["station_data"]

        self.assertEqual(
            station_data["price_source"],
            "Original assessment CSV dataset",
        )

        self.assertEqual(
            station_data["location_source"],
            "OpenStreetMap candidate coordinates",
        )

        self.assertIn(
            "unverified",
            station_data["location_accuracy_note"].lower(),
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
                side_effect=lambda address: (
                    self.origin_location
                    if address == ROUTE_INPUTS["origin"]
                    else self.destination_location
                ),
            ),
            patch(
                "fuel_optimizer.services.route_planner.get_driving_route",
                side_effect=GeoapifyError("Routing unavailable"),
            ),
        ):
            with self.assertRaises(RoutePlanningError):
                plan_route(**ROUTE_INPUTS)


class RouteStationPositionCacheTests(TestCase):
    """Ensure route station projections are calculated once and then reused."""

    def setUp(self):
        self.route_geometry = {
            "type": "LineString",
            "coordinates": [
                [-97.0, 35.0],
                [-96.0, 36.0],
            ],
        }
        self.stations = [
            {
                "candidate_id": 101,
                "station_id": 1,
                "name": "Cached Station",
                "latitude": 35.5,
                "longitude": -96.5,
                "retail_price": 3.25,
            }
        ]
        self.positioned_station = {
            **self.stations[0],
            "route_distance_miles": 50.0,
            "distance_from_route_miles": 0.2,
        }

    @patch(
        "fuel_optimizer.services.route_planner.get_usable_fuel_stations",
    )
    @patch(
        "fuel_optimizer.services.route_planner.project_stations_to_route",
    )
    def test_second_request_reuses_saved_station_positions(
        self,
        project_stations,
        get_stations,
    ):
        get_stations.return_value = self.stations
        project_stations.return_value = [self.positioned_station]

        _, first_result = _position_station_candidates(self.route_geometry)
        _, second_result = _position_station_candidates(self.route_geometry)

        self.assertEqual(first_result, [self.positioned_station])
        self.assertEqual(second_result, [self.positioned_station])
        get_stations.assert_called_once()
        project_stations.assert_called_once()
        self.assertEqual(RouteStationPositionCache.objects.count(), 1)

    @patch(
        "fuel_optimizer.services.route_planner.get_usable_fuel_stations",
    )
    @patch(
        "fuel_optimizer.services.route_planner.project_stations_to_route",
    )
    def test_changed_station_coordinates_recalculate_positions(
        self,
        project_stations,
        get_stations,
    ):
        get_stations.return_value = self.stations
        project_stations.return_value = [self.positioned_station]
        _position_station_candidates(self.route_geometry)

        changed_station = {
            **self.stations[0],
            "latitude": 35.6,
        }
        # Simulate a source-record edit, which invalidates saved projections.
        RouteStationPositionCache.objects.all().delete()
        get_stations.return_value = [changed_station]
        project_stations.return_value = [
            {
                **changed_station,
                "route_distance_miles": 55.0,
                "distance_from_route_miles": 0.3,
            }
        ]

        _position_station_candidates(self.route_geometry)

        self.assertEqual(project_stations.call_count, 2)
        self.assertEqual(RouteStationPositionCache.objects.count(), 1)



class StationDatasetCacheTests(TestCase):
    """Ensure the eligible OSM station dataset is materialized in the DB."""

    def setUp(self):
        self.station = FuelStation.objects.create(
            station_id=7001,
            name="Cached Test Fuel",
            address="1 Cache Road",
            city="Austin",
            state="TX",
            retail_price=Decimal("3.25000000"),
        )
        self.candidate = FuelStationLocationCandidate.objects.create(
            fuel_station=self.station,
            location_provider="openstreetmap",
            external_place_id="node/7001",
            candidate_name="Cached Test Fuel",
            latitude=30.2672,
            longitude=-97.7431,
            confidence=0.95,
        )

    def test_reuses_snapshot_until_source_candidate_changes(self):
        first = get_usable_fuel_stations()
        second = get_usable_fuel_stations()

        self.assertEqual(first, second)
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["retail_price"], "3.25000000")

        self.candidate.latitude = 30.3
        self.candidate.save(update_fields=["latitude"])

        refreshed = get_usable_fuel_stations()
        self.assertEqual(refreshed[0]["latitude"], 30.3)
