from decimal import Decimal

from django.test import TestCase

from fuel_optimizer.models import (
    FuelStation,
    FuelStationLocationCandidate,
    RouteStationPositionCache,
    StationDatasetCache,
)
from fuel_optimizer.services.cache_invalidation import (
    invalidate_station_caches,
    suspend_station_cache_invalidation,
)
from fuel_optimizer.services.station_data import get_usable_fuel_stations


class StationDataTests(TestCase):
    """Tests for retrieving assessment prices with OSM locations."""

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

    def test_review_candidates_are_returned_as_unverified(self):
        station = self.create_station(1001)

        self.create_candidate(
            station,
            "node/1001",
            status=FuelStationLocationCandidate.CandidateStatus.REVIEW,
        )

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["candidate_status"], "review")
        self.assertFalse(results[0]["location_verified"])

    def test_accepted_candidates_are_returned_as_verified(self):
        station = self.create_station(1002)

        self.create_candidate(station, "node/1002")

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["candidate_status"], "accepted")
        self.assertTrue(results[0]["location_verified"])

    def test_rejected_candidates_are_excluded(self):
        station = self.create_station(1003)

        self.create_candidate(
            station,
            "node/1003",
            status=FuelStationLocationCandidate.CandidateStatus.REJECTED,
        )

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_original_dataset_price_is_preserved(self):
        station = self.create_station(1004)

        self.create_candidate(station, "node/1004")

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        # JSONField snapshots store prices as strings to preserve precision.
        self.assertEqual(
            Decimal(results[0]["retail_price"]),
            Decimal("3.25900000"),
        )

    def test_feature_linked_to_multiple_stations_is_excluded(self):
        station_one = self.create_station(1005, "Station One")
        station_two = self.create_station(1006, "Station Two")

        self.create_candidate(station_one, "node/shared")
        self.create_candidate(station_two, "node/shared")

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_highest_confidence_candidate_is_selected(self):
        station = self.create_station(1007)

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

    def test_accepted_candidate_is_preferred_over_lower_confidence_review(self):
        station = self.create_station(1008)

        self.create_candidate(
            station,
            "node/review",
            confidence=0.99,
            status=FuelStationLocationCandidate.CandidateStatus.REVIEW,
        )
        self.create_candidate(
            station,
            "node/accepted",
            confidence=0.80,
            status=FuelStationLocationCandidate.CandidateStatus.ACCEPTED,
        )

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["external_place_id"],
            "node/accepted",
        )
        self.assertTrue(results[0]["location_verified"])

    def test_invalid_coordinates_are_excluded(self):
        station = self.create_station(1009)

        self.create_candidate(
            station,
            "node/invalid",
            latitude=120.0,
            longitude=-97.7431,
        )

        self.assertEqual(get_usable_fuel_stations(), [])

    def test_different_valid_stations_are_returned(self):
        station_one = self.create_station(1010, "Station One")
        station_two = self.create_station(1011, "Station Two")

        self.create_candidate(station_one, "node/1010")
        self.create_candidate(
            station_two,
            "node/1011",
            latitude=31.0,
            longitude=-98.0,
        )

        results = get_usable_fuel_stations()

        self.assertEqual(len(results), 2)
        self.assertEqual(
            {item["station_id"] for item in results},
            {1010, 1011},
        )

    def test_explicit_invalidation_refreshes_snapshot_after_bulk_create(self):
        station = self.create_station(1012)
        initial_snapshot = get_usable_fuel_stations()

        RouteStationPositionCache.objects.create(
            route_key="a" * 64,
            positions={
                "usable_stations": initial_snapshot,
                "positioned_stations": [],
            },
        )
        StationDatasetCache.objects.get(pk="osm")

        # bulk_create intentionally bypasses post_save signal handlers.
        FuelStationLocationCandidate.objects.bulk_create(
            [
                FuelStationLocationCandidate(
                    fuel_station=station,
                    location_provider="openstreetmap",
                    external_place_id="node/better",
                    candidate_name=station.name,
                    latitude=30.3,
                    longitude=-97.8,
                    confidence=0.99,
                    candidate_status=(
                        FuelStationLocationCandidate.CandidateStatus.REVIEW
                    ),
                )
            ]
        )

        # The materialized snapshot remains unchanged until invalidated.
        self.assertEqual(get_usable_fuel_stations(), initial_snapshot)

        invalidate_station_caches()

        self.assertFalse(StationDatasetCache.objects.exists())
        self.assertFalse(RouteStationPositionCache.objects.exists())

        refreshed = get_usable_fuel_stations()
        self.assertEqual(len(refreshed), 1)
        self.assertEqual(refreshed[0]["external_place_id"], "node/better")

    def test_bulk_import_context_suppresses_repeated_signal_invalidation(self):
        station = self.create_station(1013)
        candidate = self.create_candidate(station, "node/1013")
        snapshot = get_usable_fuel_stations()
        RouteStationPositionCache.objects.create(
            route_key="b" * 64,
            positions={
                "usable_stations": snapshot,
                "positioned_stations": [],
            },
        )

        with suspend_station_cache_invalidation():
            candidate.latitude = 30.4
            candidate.save(update_fields=["latitude"])

        self.assertTrue(StationDatasetCache.objects.exists())
        self.assertTrue(RouteStationPositionCache.objects.exists())

        invalidate_station_caches()

        self.assertFalse(StationDatasetCache.objects.exists())
        self.assertFalse(RouteStationPositionCache.objects.exists())
