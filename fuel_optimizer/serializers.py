"""Request serializers for route-preview API endpoints."""

from typing import Any

from rest_framework import serializers

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)


DEFAULT_FUEL_ECONOMY_MPG = 10.0
DEFAULT_MAX_RANGE_MILES = 500.0
DEFAULT_FUEL_TYPE = "regular"
DEFAULT_STATION_PRICE_PREFERENCE = "cheapest"


class RouteRequestSerializer(serializers.Serializer):
    """Validate journey inputs and apply documented vehicle defaults.

    Fuel quantities are expressed in US gallons and fuel economy in US MPG.
    When tank capacity is omitted, it is derived from the 500-mile range
    assumption rather than hard-coding a tank size for every MPG value.
    """

    origin = serializers.CharField(max_length=255, trim_whitespace=True)
    destination = serializers.CharField(max_length=255, trim_whitespace=True)

    fuel_economy_mpg = serializers.FloatField(
        min_value=0.1,
        required=False,
        default=DEFAULT_FUEL_ECONOMY_MPG,
    )
    tank_capacity_gallons = serializers.FloatField(
        min_value=0.1,
        required=False,
        allow_null=True,
        default=None,
    )
    fuel_type = serializers.ChoiceField(
        choices=("regular", "midgrade", "premium", "diesel", "e85"),
        required=False,
        default=DEFAULT_FUEL_TYPE,
    )
    current_fuel_gallons = serializers.FloatField(
        min_value=0,
        required=False,
        allow_null=True,
        default=None,
    )
    desired_remaining_fuel_gallons = serializers.FloatField(
        min_value=0,
        required=False,
        default=MINIMUM_FUEL_RESERVE_GALLONS,
    )
    target_stop_count = serializers.IntegerField(
        min_value=0,
        required=False,
        allow_null=True,
        default=None,
    )
    station_price_preference = serializers.ChoiceField(
        choices=("cheapest", "moderate", "expensive", "no_preference"),
        required=False,
        default=DEFAULT_STATION_PRICE_PREFERENCE,
    )

    @staticmethod
    def _resolve_tank_capacity(attrs: dict[str, Any]) -> float:
        """Use an explicit capacity or derive one from the range assumption."""
        capacity = attrs["tank_capacity_gallons"]
        if capacity is None:
            capacity = DEFAULT_MAX_RANGE_MILES / attrs["fuel_economy_mpg"]
            attrs["tank_capacity_gallons"] = capacity
        return capacity

    @staticmethod
    def _resolve_starting_fuel(
        attrs: dict[str, Any],
        tank_capacity: float,
    ) -> float:
        """Assume a full tank only when the request omits starting fuel."""
        current_fuel = attrs["current_fuel_gallons"]
        if current_fuel is None:
            current_fuel = tank_capacity
            attrs["current_fuel_gallons"] = current_fuel
        return current_fuel

    @staticmethod
    def _validate_fuel_levels(
        *,
        current_fuel: float,
        tank_capacity: float,
        desired_reserve: float,
    ) -> dict[str, list[str]]:
        """Validate tank bounds and the mandatory minimum reserve."""
        errors: dict[str, list[str]] = {}

        if current_fuel > tank_capacity:
            errors["current_fuel_gallons"] = [
                "Starting fuel cannot exceed tank capacity."
            ]

        if desired_reserve > tank_capacity:
            errors["desired_remaining_fuel_gallons"] = [
                "Desired remaining fuel cannot exceed tank capacity."
            ]

        if max(MINIMUM_FUEL_RESERVE_GALLONS, desired_reserve) > tank_capacity:
            errors["desired_remaining_fuel_gallons"] = [
                "Tank capacity must allow at least one gallon of reserve."
            ]

        return errors

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Apply dependent defaults and enforce cross-field constraints."""
        tank_capacity = self._resolve_tank_capacity(attrs)
        current_fuel = self._resolve_starting_fuel(attrs, tank_capacity)
        desired_reserve = attrs["desired_remaining_fuel_gallons"]

        errors = self._validate_fuel_levels(
            current_fuel=current_fuel,
            tank_capacity=tank_capacity,
            desired_reserve=desired_reserve,
        )
        if errors:
            raise serializers.ValidationError(errors)

        attrs["minimum_reserve_gallons"] = max(
            MINIMUM_FUEL_RESERVE_GALLONS,
            desired_reserve,
        )
        return attrs
