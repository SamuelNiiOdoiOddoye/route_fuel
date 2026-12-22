
"""
API views for generating and managing fuel-efficient journeys.
"""

from typing import Any, cast

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from fuel_optimizer.serializers import RouteRequestSerializer
from fuel_optimizer.services.route_planner import (
    plan_route,
    RoutePlanningError,
)


class RoutePreviewAPIView(APIView):
    """
    Generate a driving route and an optimized fuel-stop plan.

    Responsibilities:
    1. Validate journey and vehicle information.
    2. Generate a driving route.
    3. Calculate expected and conservative fuel estimates.
    4. Find eligible fuel stations along the route.
    5. Optimize fuel stops using the driver's preferences.
    6. Return the route, fuel plan, vehicle, and preferences.

    Endpoint:
        POST /api/route/preview/
    """

    throttle_classes = [AnonRateThrottle]

    def post(self, request: Request) -> Response:
        """
        Validate the request and generate a fuel-stop plan.
        """

        # ---------------------------------------------------------
        # 1. Validate the driver's journey and vehicle information.
        # ---------------------------------------------------------
        serializer = RouteRequestSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "errors": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # DRF guarantees validated data after successful validation.
        # cast() gives Pylance the expected dictionary type.
        data = cast(
            dict[str, Any],
            serializer.validated_data,
        )

        try:
            # -----------------------------------------------------
            # 2. Generate the route and optimized fuel-stop plan.
            # -----------------------------------------------------
            result = plan_route(
                origin=data["origin"],
                destination=data["destination"],
                fuel_economy_mpg=data["fuel_economy_mpg"],
                tank_capacity_gallons=data[
                    "tank_capacity_gallons"
                ],
                current_fuel_gallons=data[
                    "current_fuel_gallons"
                ],
                desired_remaining_fuel_gallons=data[
                    "desired_remaining_fuel_gallons"
                ],
                target_stop_count=data["target_stop_count"],
                station_price_preference=data[
                    "station_price_preference"
                ],
            )

            # -----------------------------------------------------
            # 3. Include the vehicle details used for planning.
            # -----------------------------------------------------
            result["vehicle"] = {
                "fuel_economy_mpg": data["fuel_economy_mpg"],
                "tank_capacity_gallons": data[
                    "tank_capacity_gallons"
                ],
                "fuel_type": data["fuel_type"],
                "fuel_type_note": (
                    "Informational only: the dataset has one price per "
                    "station, so fuel type does not change the plan."
                ),
                "current_fuel_gallons": data[
                    "current_fuel_gallons"
                ],
                "desired_remaining_fuel_gallons": data[
                    "desired_remaining_fuel_gallons"
                ],
            }

            # -----------------------------------------------------
            # 4. Include the driver's requested planning preferences.
            # -----------------------------------------------------
            result["planning_preferences"] = {
                "target_stop_count": data["target_stop_count"],
                "station_price_preference": data[
                    "station_price_preference"
                ],
                "minimum_reserve_gallons": data[
                    "minimum_reserve_gallons"
                ],
            }

            # -----------------------------------------------------
            # 5. Return the completed route-planning response.
            # -----------------------------------------------------
            return Response(
                {
                    "success": True,
                    "data": result,
                },
                status=status.HTTP_200_OK,
            )

        except RoutePlanningError as exc:
            # 422 for an unknown address, 502 for a provider failure,
            # and 500 for a planning failure inside this service.
            return Response(
                {
                    "success": False,
                    "error": str(exc),
                },
                status=exc.status_code,
            )
