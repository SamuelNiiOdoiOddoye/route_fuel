
"""
Tests for positioning fuel stations along route geometry.

These tests use artificial coordinates so they do not require
Geoapify, OpenStreetMap, an API key, or database records.
"""

from django.test import SimpleTestCase

from fuel_optimizer.services.route_geometry import (
    RouteGeometryError,
    project_stations_to_route,
)


class ProjectStationsToRouteTests(SimpleTestCase):
    """Tests for projecting fuel stations onto a driving route."""

    def setUp(self):
        # A simple route running east from longitude 0.0 to 0.1.
        self.route_geometry = {
            "type": "LineString",
            "coordinates": [
                [0.0, 0.0],
                [0.1, 0.0],
            ],
        }

    def test_station_on_route_is_positioned(self):
        """A station on the route should be included."""

        stations = [
            {
                "station_id": 1,
                "name": "Test Station",
                "longitude": 0.05,
                "latitude": 0.0,
            }
        ]

        result = project_stations_to_route(
            stations,
            self.route_geometry,
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["station_id"], 1)
        self.assertAlmostEqual(
            result[0]["distance_from_route_miles"],
            0.0,
            places=3,
        )

        # The station should be approximately halfway along the route.
        self.assertGreater(
            result[0]["route_distance_miles"],
            3.0,
        )
        self.assertLess(
            result[0]["route_distance_miles"],
            4.0,
        )

    def test_station_outside_route_corridor_is_excluded(self):
        """Stations too far from the route should be excluded."""

        stations = [
            {
                "station_id": 2,
                "name": "Distant Station",
                "longitude": 0.05,
                "latitude": 0.1,
            }
        ]

        result = project_stations_to_route(
            stations,
            self.route_geometry,
            max_distance_miles=2.0,
        )

        self.assertEqual(result, [])

    def test_stations_are_sorted_in_route_order(self):
        """Stations should be returned in the order encountered."""

        stations = [
            {
                "station_id": 3,
                "longitude": 0.08,
                "latitude": 0.0,
            },
            {
                "station_id": 1,
                "longitude": 0.02,
                "latitude": 0.0,
            },
            {
                "station_id": 2,
                "longitude": 0.05,
                "latitude": 0.0,
            },
        ]

        result = project_stations_to_route(
            stations,
            self.route_geometry,
        )

        self.assertEqual(
            [station["station_id"] for station in result],
            [1, 2, 3],
        )

    def test_invalid_station_coordinates_are_skipped(self):
        """Invalid station coordinates must not break processing."""

        stations = [
            {
                "station_id": 1,
                "longitude": None,
                "latitude": 0.0,
            },
            {
                "station_id": 2,
                "longitude": 200.0,
                "latitude": 0.0,
            },
            {
                "station_id": 3,
                "longitude": 0.05,
                "latitude": 0.0,
            },
        ]

        result = project_stations_to_route(
            stations,
            self.route_geometry,
        )

        self.assertEqual(
            [station["station_id"] for station in result],
            [3],
        )

    def test_boolean_coordinates_are_skipped(self):
        """Boolean values must not be treated as valid coordinates."""

        stations = [
            {
                "station_id": 1,
                "longitude": True,
                "latitude": 0.0,
            }
        ]

        result = project_stations_to_route(
            stations,
            self.route_geometry,
        )

        self.assertEqual(result, [])

    def test_input_station_data_is_not_modified(self):
        """Positioning should return copies instead of modifying input."""

        stations = [
            {
                "station_id": 1,
                "longitude": 0.05,
                "latitude": 0.0,
            }
        ]

        original_station = stations[0].copy()

        project_stations_to_route(
            stations,
            self.route_geometry,
        )

        self.assertEqual(stations[0], original_station)

    def test_multilinestring_geometry_is_supported(self):
        """The function should also support MultiLineString routes."""

        route_geometry = {
            "type": "MultiLineString",
            "coordinates": [
                [
                    [0.0, 0.0],
                    [0.05, 0.0],
                ],
                [
                    [0.05, 0.0],
                    [0.1, 0.0],
                ],
            ],
        }

        stations = [
            {
                "station_id": 1,
                "longitude": 0.075,
                "latitude": 0.0,
            }
        ]

        result = project_stations_to_route(
            stations,
            route_geometry,
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["station_id"], 1)

    def test_invalid_route_geometry_raises_error(self):
        """Unsupported GeoJSON geometry should raise an error."""

        invalid_geometry = {
            "type": "Point",
            "coordinates": [0.0, 0.0],
        }

        with self.assertRaises(RouteGeometryError):
            project_stations_to_route(
                [],
                invalid_geometry,
            )

    def test_invalid_route_coordinate_raises_error(self):
        """Invalid route coordinates should raise an error."""

        invalid_geometry = {
            "type": "LineString",
            "coordinates": [
                [0.0, 0.0],
                [200.0, 0.0],
            ],
        }

        with self.assertRaises(RouteGeometryError):
            project_stations_to_route(
                [],
                invalid_geometry,
            )

    def test_invalid_corridor_distance_raises_error(self):
        """Negative corridor distances should be rejected."""

        with self.assertRaises(RouteGeometryError):
            project_stations_to_route(
                [],
                self.route_geometry,
                max_distance_miles=-1,
            )
