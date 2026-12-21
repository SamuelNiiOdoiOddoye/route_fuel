
from decimal import Decimal

from django.test import TestCase

from fuel_optimizer.models import (
    FuelStation,
    FuelStationLocationCandidate,
)
from fuel_optimizer.services.station_data import (
    get_usable_fuel_stations,
)


class StationDataTests(TestCase):
    """Tests for safely retrieving fuel stations with accepted OSM locations."""

    def create_station(self, station_id, name="Test Fuel Station"):
        return FuelStation.objects.create(
            station_id=station_id,
            name=name,
            address=f"{station_id} Main Street",
            city="Austin",
            state="TX",
            retail_price=Decimal("3.25900000"),
        )

    def create_candidate(
        self,
        station,
        external_place_id,
        confidence=0.9,
        latitude=30.2672,
        longitude=-97.7431,
        status=FuelStationLocationCandidate.CandidateStatus.ACCEPTED,
    ):
        return FuelStationLocationCandidate.objects.create(
            fuel_station=station,
            location_provider="openstreetmap",
            external_place_id=external_place_id,
            candidate_name=station.name,
            candidate_status=status,
            confidence=confidence,
            latitude=latitude,
            longitude=longitude,
        )

    def test_only_accepted_candidates_are_returned(self):
        station = self.create_station(1001)

        self.create_candidate(
            station,
            "node/1001",
            status=FuelStationLocationCandidate.CandidateStatus.REVIEW,
        )

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_original_dataset_price_is_preserved(self):
        station = self.create_station(1002)

        self.create_candidate(station, "node/1002")

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["retail_price"],
            Decimal("3.25900000"),
        )

    def test_feature_linked_to_multiple_stations_is_excluded(self):
        station_one = self.create_station(1003, "Station One")
        station_two = self.create_station(1004, "Station Two")

        self.create_candidate(station_one, "node/shared")
        self.create_candidate(station_two, "node/shared")

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_highest_confidence_candidate_is_selected(self):
        station = self.create_station(1005)

        self.create_candidate(
            station,
            "node/low",
            confidence=0.7,
        )
        self.create_candidate(
            station,
            "node/high",
            confidence=0.95,
        )

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["external_place_id"],
            "node/high",
        )

    def test_invalid_coordinates_are_excluded(self):
        station = self.create_station(1006)

        self.create_candidate(
            station,
            "node/invalid",
            latitude=120.0,
            longitude=-97.7431,
        )

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_different_valid_stations_are_returned(self):
        station_one = self.create_station(1007, "Station One")
        station_two = self.create_station(1008, "Station Two")

        self.create_candidate(station_one, "node/1007")
        self.create_candidate(
            station_two,
            "node/1008",
            latitude=31.0,
            longitude=-98.0,
        )

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 2)
        self.assertEqual(
            {item["station_id"] for item in results},
            {1007, 1008},
        )
