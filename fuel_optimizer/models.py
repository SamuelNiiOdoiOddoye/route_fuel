"""Database models for assessment fuel stations and mapped locations."""

from django.db import models
from django.utils import timezone


class FuelStation(models.Model):
    """A station identity and retail price from the assessment CSV.

    Coordinates are nullable because the assessment dataset does not provide
    verified locations. OSM matches are stored separately as candidates.
    """

    class LocationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        REVIEW = "review", "Needs review"
        UNMATCHED = "unmatched", "Unmatched"

    station_id = models.IntegerField()
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    retail_price = models.DecimalField(max_digits=10, decimal_places=8)

    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    location_status = models.CharField(
        max_length=20,
        choices=LocationStatus.choices,
        default=LocationStatus.PENDING,
        db_index=True,
    )
    location_provider = models.CharField(max_length=50, blank=True)
    external_place_id = models.CharField(max_length=255, blank=True)
    location_confidence = models.FloatField(null=True, blank=True)
    location_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["station_id", "address", "city", "state"],
                name="unique_fuel_station_location",
            )
        ]
        ordering = ["retail_price"]

    def save(self, *args, **kwargs):
        """Prevent verified records from being saved without coordinates."""
        if (
            self.location_status == self.LocationStatus.VERIFIED
            and (self.latitude is None or self.longitude is None)
        ):
            raise ValueError(
                "A verified location must have latitude and longitude."
            )

        if (
            self.location_status == self.LocationStatus.VERIFIED
            and self.location_updated_at is None
        ):
            self.location_updated_at = timezone.now()

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} - {self.city}, {self.state}"


class FuelStationLocationCandidate(models.Model):
    """A possible OSM match kept separate from the assessment station.

    Review candidates may be used provisionally for route planning. Only
    accepted candidates are reported as verified by the API.
    """

    class CandidateStatus(models.TextChoices):
        REVIEW = "review", "Needs review"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    fuel_station = models.ForeignKey(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="location_candidates",
    )
    location_provider = models.CharField(max_length=50)
    external_place_id = models.CharField(max_length=255)
    candidate_name = models.CharField(max_length=255, blank=True)
    candidate_address = models.CharField(max_length=500, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    confidence = models.FloatField(null=True, blank=True)
    candidate_status = models.CharField(
        max_length=20,
        choices=CandidateStatus.choices,
        default=CandidateStatus.REVIEW,
        db_index=True,
    )
    notes = models.TextField(blank=True)
    discovered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "fuel_station",
                    "location_provider",
                    "external_place_id",
                ],
                name="unique_fuel_station_location_candidate",
            )
        ]
        ordering = ["candidate_status", "candidate_name"]

    def __str__(self):
        return (
            f"{self.candidate_name or self.external_place_id} "
            f"- {self.fuel_station}"
        )


class StationDatasetCache(models.Model):
    """Persist the eligible priced-station snapshot between API requests."""

    cache_key = models.CharField(max_length=32, primary_key=True, default="osm")
    stations = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)


class RouteStationPositionCache(models.Model):
    """Persist station projections for a previously processed route."""

    route_key = models.CharField(max_length=64, primary_key=True)
    station_signature = models.CharField(max_length=64, default="dataset-v1")
    positions = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["updated_at"],
                name="fuel_route_cache_updated",
            ),
        ]

    def __str__(self):
        return f"Cached station positions for route {self.route_key[:12]}"
