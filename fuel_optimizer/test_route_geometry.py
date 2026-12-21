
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


class RouteSpatialIndexPerformanceTests(SimpleTestCase):
    """Regression tests for the route-edge spatial index."""

    def test_long_route_checks_only_local_route_edges(self):
        """A station lookup should not scan every edge on a long route."""
        from unittest.mock import patch

        from fuel_optimizer.services import route_geometry

        coordinates = [
            [index / 1000, 0.0]
            for index in range(1001)
        ]
        route_geometry_data = {
            "type": "LineString",
            "coordinates": coordinates,
        }
        stations = [
            {
                "station_id": 99,
                "longitude": 0.5,
                "latitude": 0.005,
            }
        ]

        original_projection = route_geometry._project_point_onto_segment
        with patch(
            "fuel_optimizer.services.route_geometry._project_point_onto_segment",
            wraps=original_projection,
        ) as projection:
            result = route_geometry.project_stations_to_route(
                stations,
                route_geometry_data,
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["station_id"], 99)
        self.assertLess(
            projection.call_count,
            150,
            "The spatial index should avoid scanning all 1,000 route edges.",
        )

    def test_spatial_index_preserves_nearest_projection_on_multiline_route(self):
        """Nearby candidates on separate route segments retain exact ordering."""
        from fuel_optimizer.services.route_geometry import (
            project_stations_to_route,
        )

        route_geometry_data = {
            "type": "MultiLineString",
            "coordinates": [
                [
                    [-97.0, 30.0],
                    [-96.9, 30.0],
                    [-96.8, 30.0],
                ],
                [
                    [-96.8, 30.0],
                    [-96.7, 30.0],
                    [-96.6, 30.0],
                ],
            ],
        }
        stations = [
            {
                "station_id": 1,
                "longitude": -96.95,
                "latitude": 30.005,
            },
            {
                "station_id": 2,
                "longitude": -96.65,
                "latitude": 30.005,
            },
        ]

        result = project_stations_to_route(
            stations,
            route_geometry_data,
        )

        self.assertEqual(
            [station["station_id"] for station in result],
            [1, 2],
        )
        self.assertAlmostEqual(
            result[0]["distance_from_route_miles"],
            result[1]["distance_from_route_miles"],
            places=2,
        )
        self.assertLess(
            result[0]["route_distance_miles"],
            result[1]["route_distance_miles"],
        )
