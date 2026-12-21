"""Regression tests for bounded fuel-stop combination coverage."""

from itertools import combinations
from unittest import TestCase

from fuel_optimizer.services.stop_plan_search import (
    _iter_bounded_combinations,
    _unrank_combination_indices,
)


class CombinationSamplingTests(TestCase):
    """Check that bounded search covers the full combination space."""

    def test_unranking_matches_lexicographic_combination_order(self):
        expected = list(combinations(range(6), 3))
        actual = [
            _unrank_combination_indices(6, 3, rank)
            for rank in range(len(expected))
        ]

        self.assertEqual(actual, expected)

    def test_bounded_search_samples_from_start_middle_and_end(self):
        stations = [{"station_id": index} for index in range(6)]

        sampled = list(
            _iter_bounded_combinations(
                stations,
                stop_count=2,
                limit=4,
            )
        )

        sampled_ids = [
            tuple(station["station_id"] for station in selection)
            for selection in sampled
        ]

        self.assertEqual(len(sampled_ids), 4)
        self.assertEqual(len(set(sampled_ids)), 4)
        self.assertEqual(sampled_ids[0], (0, 1))
        self.assertEqual(sampled_ids[-1], (4, 5))
        self.assertIn((2, 3), sampled_ids)

    def test_small_search_spaces_are_still_exhaustive(self):
        stations = [{"station_id": index} for index in range(5)]

        sampled = list(
            _iter_bounded_combinations(
                stations,
                stop_count=2,
                limit=20,
            )
        )

        expected = list(combinations(stations, 2))
        self.assertEqual(sampled, expected)
