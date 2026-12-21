
"""
Django Admin configuration for fuel stations and location candidates.

Location candidates must be manually reviewed before acceptance.
Accepting a candidate updates station coordinates and location metadata.
The original assessment fuel price is never modified.
"""

from typing import cast

from django.contrib import admin, messages
from django.db import transaction

from fuel_optimizer.models import (
    FuelStation,
    FuelStationLocationCandidate,
)
from fuel_optimizer.signals import invalidate_station_caches


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = (
        "station_id",
        "name",
        "city",
        "state",
        "retail_price",
        "location_status",
        "latitude",
        "longitude",
    )

    list_filter = ("state", "location_status")

    search_fields = (
        "name",
        "address",
        "city",
        "state",
        "station_id",
    )

    list_per_page = 50


@admin.register(FuelStationLocationCandidate)
class FuelStationLocationCandidateAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "assessment_station",
        "candidate_name",
        "candidate_status",
        "confidence_display",
        "location_provider",
        "candidate_address",
        "latitude",
        "longitude",
    )

    list_filter = (
        "candidate_status",
        "location_provider",
        "fuel_station__state",
    )

    search_fields = (
        "fuel_station__name",
        "fuel_station__address",
        "fuel_station__city",
        "fuel_station__state",
        "candidate_name",
        "candidate_address",
        "external_place_id",
    )

    readonly_fields = ("discovered_at",)

    list_per_page = 50

    actions = (
        "accept_selected_candidates",
        "reject_selected_candidates",
    )

    @admin.display(
        description="Assessment station",
        ordering="fuel_station__name",
    )
    def assessment_station(
        self,
        obj: FuelStationLocationCandidate,
    ) -> str:
        return str(obj.fuel_station)

    @admin.display(
        description="Confidence",
        ordering="confidence",
    )
    def confidence_display(
        self,
        obj: FuelStationLocationCandidate,
    ) -> str:
        if obj.confidence is None:
            return "Not scored"

        return f"{obj.confidence:.4f}"

    @admin.action(description="Accept selected location candidates")
    def accept_selected_candidates(self, request, queryset):
        accepted = 0
        skipped = 0

        candidate_ids = list(
            queryset.values_list("pk", flat=True)
        )

        for candidate_id in candidate_ids:
            with transaction.atomic():
                candidate = (
                    FuelStationLocationCandidate.objects
                    .select_for_update()
                    .select_related("fuel_station")
                    .get(pk=candidate_id)
                )

                # Retrieve the related station through the ForeignKey
                # object instead of accessing its generated ID attribute.
                related_station = cast(
                    FuelStation,
                    candidate.fuel_station,
                )

                station = (
                    FuelStation.objects
                    .select_for_update()
                    .get(pk=related_station.pk)
                )

                another_accepted = (
                    FuelStationLocationCandidate.objects
                    .filter(
                        fuel_station=station,
                        candidate_status=(
                            FuelStationLocationCandidate
                            .CandidateStatus.ACCEPTED
                        ),
                    )
                    .exclude(pk=candidate.pk)
                    .exists()
                )

                if (
                    candidate.candidate_status
                    != FuelStationLocationCandidate.CandidateStatus.REVIEW
                    or another_accepted
                ):
                    skipped += 1
                    continue

                # Copy location information only.
                # Never overwrite the assessment fuel price.
                station.latitude = candidate.latitude
                station.longitude = candidate.longitude
                station.location_status = (
                    FuelStation.LocationStatus.VERIFIED
                )
                station.location_provider = candidate.location_provider
                station.external_place_id = candidate.external_place_id
                station.location_confidence = candidate.confidence

                # Let the model record the verification timestamp.
                station.location_updated_at = None
                station.save()

                candidate.candidate_status = (
                    FuelStationLocationCandidate.CandidateStatus.ACCEPTED
                )
                candidate.save(update_fields=["candidate_status"])

                accepted += 1

        if accepted:
            self.message_user(
                request,
                (
                    f"{accepted} candidate(s) accepted. "
                    "Station coordinates updated; fuel prices unchanged."
                ),
                messages.SUCCESS,
            )

        if skipped:
            self.message_user(
                request,
                (
                    f"{skipped} candidate(s) skipped because they were "
                    "already reviewed or their station already has "
                    "an accepted candidate."
                ),
                messages.WARNING,
            )

    @admin.action(description="Reject selected location candidates")
    def reject_selected_candidates(self, request, queryset):
        updated = queryset.filter(
            candidate_status=(
                FuelStationLocationCandidate.CandidateStatus.REVIEW
            )
        ).update(
            candidate_status=(
                FuelStationLocationCandidate.CandidateStatus.REJECTED
            )
        )

        if updated:
            invalidate_station_caches()

        self.message_user(
            request,
            f"{updated} candidate(s) rejected.",
            messages.SUCCESS,
        )
