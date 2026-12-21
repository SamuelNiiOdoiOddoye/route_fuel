"""Unit tests for backup-station reachability and fuel requirements."""

from django.test import SimpleTestCase

from fuel_optimizer.services.stop_alternatives import build_alternatives


class AlternativeStationTests(SimpleTestCase):
    def test_returns_only_reachable_replacement_stations(self):
        planned_stops = [
            {
                "station_id": 1,
                "route_distance_miles": 100.0,
                "estimated_departure_fuel_gallons": 5.0,
            },
            {
                "station_id": 2,
                "route_distance_miles": 200.0,
                "estimated_departure_fuel_gallons": 10.0,
            },
        ]
        stations = [
            {
                "station_id": 1,
                "route_distance_miles": 100.0,
                "_price": 3.0,
            },
            {
                "station_id": 2,
                "route_distance_miles": 200.0,
                "_price": 3.0,
            },
            {
                "station_id": 3,
                "name": "Reachable backup",
                "address": "3 Backup Road",
                "latitude": 35.5,
                "longitude": -96.5,
                "route_distance_miles": 150.0,
                "_price": 2.75,
            },
            {
                "station_id": 4,
                "name": "Out of sequence",
                "route_distance_miles": 250.0,
                "_price": 1.0,
            },
        ]

        result = build_alternatives(
            planned_stops=planned_stops,
            stations=stations,
            route_distance_miles=300.0,
            current_fuel_gallons=10.0,
            tank_capacity_gallons=15.0,
            lower_mpg=20.0,
            destination_reserve_gallons=2.0,
        )

        first_stop_alternatives = result[0]["alternatives"]
        self.assertEqual(
            [station["station_id"] for station in first_stop_alternatives],
            [3],
        )
        self.assertEqual(
            first_stop_alternatives[0]["recommended_purchase_gallons"],
            1.0,
        )
        self.assertEqual(
            first_stop_alternatives[0]["latitude"],
            35.5,
        )
