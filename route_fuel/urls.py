"""
Main URL configuration for the Route Fuel project.

Routes requests to the appropriate application:
- /admin/                 Django administration
- /api/                   Fuel optimizer API
"""

from django.contrib import admin
from django.urls import include, path


urlpatterns = [
    # Django administration.
    path("admin/", admin.site.urls),

    # All fuel optimizer API endpoints.
    path("api/", include("fuel_optimizer.urls")),
]