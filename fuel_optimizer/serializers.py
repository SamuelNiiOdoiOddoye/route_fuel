
from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    """
    Validates the information needed to plan a fuel-efficient journey.

    Fuel quantities use US gallons.
    Fuel economy uses US MPG.
    """

    # Journey
    origin = serializers.CharField(max_length=255)
    destination = serializers.CharField(max_length=255)

    # Vehicle
    fuel_economy_mpg = serializers.FloatField(min_value=0.1, required=False, default=10.0)
    tank_capacity_gallons = serializers.FloatField(min_value=0.1, required=False, allow_null=True, default=None)

    fuel_type = serializers.ChoiceField(
        choices=[
            "regular",
            "midgrade",
            "premium",
            "diesel",
            "e85",
        ],
        required=False,
        default="regular",
    )

    # Omitted starting fuel means the tank is assumed to be full.
    current_fuel_gallons = serializers.FloatField(
        min_value=0,
        required=False,
        allow_null=True,
        default=None,
    )
    desired_remaining_fuel_gallons = serializers.FloatField(
        min_value=0,
        required=False,
        default=1.0,
    )

    # Omitted stop count enables automatic cost-based optimization.
    target_stop_count = serializers.IntegerField(
        min_value=0,
        required=False,
        allow_null=True,
        default=None,
    )

    station_price_preference = serializers.ChoiceField(
        choices=[
            "cheapest",
            "moderate",
            "expensive",
            "no_preference",
        ],
        required=False,
        default="cheapest",
    )

    def validate(self, attrs):
        tank_capacity = attrs["tank_capacity_gallons"]
        if tank_capacity is None:
            # Preserve the assessment's 500-mile maximum-range assumption.
            tank_capacity = 500.0 / attrs["fuel_economy_mpg"]
            attrs["tank_capacity_gallons"] = tank_capacity

        current_fuel = attrs["current_fuel_gallons"]
        if current_fuel is None:
            current_fuel = tank_capacity
            attrs["current_fuel_gallons"] = current_fuel
        desired_remaining = attrs["desired_remaining_fuel_gallons"]

        errors = {}

        if current_fuel > tank_capacity:
            errors["current_fuel_gallons"] = (
                "Starting fuel cannot exceed tank capacity."
            )

        if desired_remaining > tank_capacity:
            errors["desired_remaining_fuel_gallons"] = (
                "Desired remaining fuel cannot exceed tank capacity."
            )

        # The optimizer must never plan to arrive with less than
        # one US gallon, even if the user requests a lower amount.
        effective_reserve = max(1.0, desired_remaining)

        if effective_reserve > tank_capacity:
            errors["desired_remaining_fuel_gallons"] = (
                "Tank capacity must allow at least one gallon "
                "of reserve."
            )

        if errors:
            raise serializers.ValidationError(errors)

        attrs["minimum_reserve_gallons"] = effective_reserve

        return attrs
