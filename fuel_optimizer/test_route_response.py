"""Focused tests for the route response's derived data."""

from django.test import SimpleTestCase

from fuel_optimizer.services.route_costs import estimate_fuel_costs
from fuel_optimizer.services.route_map import build_route_map\nfrom fuel_optimizer.services.route_response import build_station_data_summary


class RouteCostEstimateTests(SimpleTestCase):
    def setUp(self):
        self.stations = [
            {"retail_price": "3.00"},
            {"retail_price": "4.00"},
            {"retail_price": "5.00"},
        ]

    def test_uses_route_station_median_price(self):
        result = estimate_fuel_costs(
            expected_fuel_gallons=10,
            current_fuel_gallons=8,
            average_mpg=20,
            route_distance_miles=100,
            planned_stops=[{"route_distance_miles": 40}],
            positioned_stations=self.stations,
            usable_stations=[],
        )

        self.assertEqual(result["reference_price_per_gallon"], 4.0)
        self.assertEqual(result["estimated_cost_of_fuel_consumed"], 40.0)
        self.assertEqual(result["estimated_starting_fuel_consumed_gallons"], 2.0)
        self.assertEqual(result["estimated_cost_of_starting_fuel_consumed"], 8.0)

    def test_falls_back_to_usable_station_prices(self):
        result = estimate_fuel_costs(
            expected_fuel_gallons=5,
            current_fuel_gallons=5,
            average_mpg=25,
            route_distance_miles=125,
            planned_stops=[],
            positioned_stations=[],
            usable_stations=self.stations,
        )

        self.assertEqual(result["reference_price_per_gallon"], 4.0)
        self.assertIn("across usable stations", result["price_basis"])
        self.assertEqual(result["estimated_starting_fuel_consumed_gallons"], 5.0)

    def test_ignores_non_finite_dataset_prices(self):
        result = estimate_fuel_costs(
            expected_fuel_gallons=5,
            current_fuel_gallons=5,
            average_mpg=25,
            route_distance_miles=125,
            planned_stops=[],
            positioned_stations=[{"retail_price": float("inf")}],
            usable_stations=[],
        )

        self.assertIsNone(result["reference_price_per_gallon"])

    def test_returns_none_cost_when_no_dataset_prices_exist(self):
        result = estimate_fuel_costs(
            expected_fuel_gallons=5,
            current_fuel_gallons=5,
            average_mpg=25,
            route_distance_miles=125,
            planned_stops=[],
            positioned_stations=[],
            usable_stations=[],
        )

        self.assertIsNone(result["estimated_cost_of_fuel_consumed"])
        self.assertIsNone(result["estimated_cost_of_starting_fuel_consumed"])
        self.assertIsNone(result["reference_price_per_gallon"])


class RouteMapSerializationTests(SimpleTestCase):
    def test_builds_route_and_station_features(self):
        route_geometry = {
            "type": "LineString",
            "coordinates": [[-97.0, 35.0], [-96.0, 36.0]],
        }
        plan = {
            "planned_stops": [
                {
                    "station_id": 1,
                    "name": "Primary",
                    "latitude": 35.5,
                    "longitude": -96.5,
                    "retail_price": 3.25,
                    "route_distance_miles": 150,
                },
                {"station_id": 2, "name": "No coordinates"},
            ],
            "alternatives": [
                {
                    "planned_station_id": 1,
                    "alternatives": [
                        {
                            "station_id": 3,
                            "name": "Backup",
                            "latitude": 35.6,
                            "longitude": -96.4,
                            "retail_price": 3.10,
                        }
                    ],
                }
            ],
        }

        result = build_route_map(route_geometry, plan)

        self.assertEqual(result["type"], "FeatureCollection")
        self.assertEqual(
            [feature["properties"]["feature_type"] for feature in result["features"]],
            ["route", "planned_stop", "alternative_stop"],
        )
        self.assertEqual(
            result["features"][1]["geometry"]["coordinates"],
            [-96.5, 35.5],
        )
        self.assertEqual(
            result["features"][2]["properties"]["replaces_station_id"],
            1,
        )

    def test_ignores_invalid_station_coordinates(self):
        result = build_route_map(
            {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            {
                "planned_stops": [
                    {
                        "station_id": 4,
                        "latitude": float("nan"),
                        "longitude": 1,
                    }
                ],
                "alternatives": [],
            },
        )

        self.assertEqual(len(result["features"]), 1)

    def test_route_is_returned_when_stations_have_no_coordinates(self):
        result = build_route_map(
            {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            {"planned_stops": [], "alternatives": []},
        )

        self.assertEqual(len(result["features"]), 1)
        self.assertEqual(result["features"][0]["properties"]["feature_type"], "route")


class StationDataSummaryTests(SimpleTestCase):
    def test_counts_verified_and_provisional_locations(self):
        summary = build_station_data_summary(
            [
                {"location_verified": True},
                {"location_verified": False},
            ],
            [
                {"location_verified": False},
            ],
        )

        self.assertEqual(summary["priced_station_count"], 2)
        self.assertEqual(summary["verified_location_count"], 1)
        self.assertEqual(summary["unverified_location_count"], 1)
        self.assertEqual(summary["positioned_station_count"], 1)
        self.assertEqual(summary["positioned_unverified_count"], 1)
        self.assertEqual(summary["price_source"], "Original assessment CSV dataset")
