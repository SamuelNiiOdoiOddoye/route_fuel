
"""
URL configuration for the Fuel Optimizer application.

All routes in this file are mounted under /api/
by the main route_fuel URL configuration.
"""

from django.urls import path

from fuel_optimizer.views import RoutePreviewAPIView


urlpatterns = [
    # Generate a route preview and preliminary fuel estimates.
    path(
        "route/preview/",
        RoutePreviewAPIView.as_view(),
        name="route-preview",
    ),
]
