
from django.db import models
from django.utils import timezone


# This model represents a fuel station from the assessment CSV.
# It stores the station's identifying information, fuel price,
# geographical coordinates, and location-matching information.
class FuelStation(models.Model):

    # These statuses help us track the progress and reliability
    # of finding the real-world geographical location of a station.
    class LocationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        REVIEW = "review", "Needs review"
        UNMATCHED = "unmatched", "Unmatched"

    # Original station information imported from the assessment CSV.
    station_id = models.IntegerField()
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)

    # Retail fuel price per gallon, stored as a decimal for accuracy.
    retail_price = models.DecimalField(
        max_digits=10,
        decimal_places=8,
    )

    # Geographical coordinates used for mapping stations and
    # calculating their proximity to a driving route.
    # These fields remain nullable until a location is identified.
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    # Tracks whether a station's geographical location has been
    # identified, verified, flagged for review, or left unmatched.
    # The database index makes status-based filtering more efficient.
    location_status = models.CharField(
        max_length=20,
        choices=LocationStatus.choices,
        default=LocationStatus.PENDING,
        db_index=True,
    )

    # Records the service that supplied the station's coordinates,
    # such as Geoapify, to maintain the origin of location data.
    location_provider = models.CharField(
        max_length=50,
        blank=True,
    )

    # Stores the external identifier of the matching real-world place.
    # This helps us recognise previously discovered locations and
    # avoid repeatedly searching for the same place.
    external_place_id = models.CharField(
        max_length=255,
        blank=True,
    )

    # Stores the confidence score assigned by our matching process.
    # It can be used to distinguish reliable matches from uncertain ones.
    location_confidence = models.FloatField(
        null=True,
        blank=True,
    )

    # Records the date and time when the station's location was last
    # successfully verified or updated.
    location_updated_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # This Meta class defines database-level rules for fuel stations.
    class Meta:
        # Prevents the same physical station location from being
        # imported more than once, even if it appears repeatedly in the CSV.
        constraints = [
            models.UniqueConstraint(
                fields=["station_id", "address", "city", "state"],
                name="unique_fuel_station_location",
            )
        ]

        # Displays stations in ascending order of their retail fuel price.
        ordering = ["retail_price"]

    def save(self, *args, **kwargs):
        # A station cannot be marked as verified unless both coordinates
        # are available. This prevents incomplete locations from being
        # accidentally treated as reliable.
        if (
            self.location_status == self.LocationStatus.VERIFIED
            and (self.latitude is None or self.longitude is None)
        ):
            raise ValueError(
                "A verified location must have latitude and longitude."
            )

        # Automatically records the verification time when a verified
        # location is saved for the first time.
        if self.location_status == self.LocationStatus.VERIFIED:
            if self.location_updated_at is None:
                self.location_updated_at = timezone.now()

        # Calls Django's original save method to persist the station.
        super().save(*args, **kwargs)

    # Provides a readable representation of a fuel station in the
    # Django admin, shell, and other parts of the application.
    def __str__(self):
        return f"{self.name} - {self.city}, {self.state}"


# This model stores possible real-world locations discovered through
# external location services such as Geoapify.
#
# A fuel station may have multiple possible matches. Keeping those
# candidates separately allows us to review them without incorrectly
# assigning unverified coordinates to the original CSV record.
class FuelStationLocationCandidate(models.Model):

    # These statuses track the outcome of reviewing a possible match.
    class CandidateStatus(models.TextChoices):
        REVIEW = "review", "Needs review"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    # Connects each possible location to the original fuel station
    # record that we are trying to identify.
    # If the original station is deleted, its candidates are deleted too.
    fuel_station = models.ForeignKey(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="location_candidates",
    )

    # Identifies the external service that supplied the candidate.
    location_provider = models.CharField(max_length=50)

    # Stores the unique identifier assigned to the candidate by
    # the external location service, such as an OpenStreetMap ID.
    external_place_id = models.CharField(max_length=255)

    # Stores the name and address returned by the external service.
    candidate_name = models.CharField(max_length=255, blank=True)
    candidate_address = models.CharField(max_length=500, blank=True)

    # Stores the geographical coordinates returned for this candidate.
    latitude = models.FloatField()
    longitude = models.FloatField()

    # Stores the confidence score from our matching process, when available.
    # We leave it empty rather than inventing a confidence score.
    confidence = models.FloatField(
        null=True,
        blank=True,
    )

    # Records whether this candidate still needs review, has been accepted,
    # or has been rejected as a match for the original fuel station.
    candidate_status = models.CharField(
        max_length=20,
        choices=CandidateStatus.choices,
        default=CandidateStatus.REVIEW,
        db_index=True,
    )

    # Stores additional observations explaining why a candidate
    # was discovered or why it may not match the original CSV record.
    notes = models.TextField(blank=True)

    # Automatically records when this candidate was first saved.
    discovered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Prevents the same external candidate from being recorded
        # more than once for the same original fuel station.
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

        # Show candidates awaiting review before completed decisions.
        ordering = ["candidate_status", "candidate_name"]

    # Provides a readable representation in the Django shell and admin.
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
