"""Import the assessment CSV as the authoritative station-price dataset."""

import csv
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuel_optimizer.models import FuelStation
from fuel_optimizer.services.cache_invalidation import (
    invalidate_station_caches,
    suspend_station_cache_invalidation,
)


US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE",
    "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
    "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
    "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY",
    "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY",
}


class Command(BaseCommand):
    """Replace FuelStation rows using the supplied assessment CSV."""

    help = "Import US fuel stations from the assessment CSV."

    def handle(self, *args, **options):
        csv_path = Path(settings.BASE_DIR) / "fuel-prices-for-be-assessment.csv"
        if not csv_path.exists():
            raise CommandError(f"CSV file not found: {csv_path}")

        # Keep the lowest supplied retail price for each station identity.
        stations = {}
        with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.DictReader(csv_file)
            for row in reader:
                state = row["State"].strip().upper()
                if state not in US_STATES:
                    continue

                key = (
                    int(row["OPIS Truckstop ID"]),
                    row["Address"].strip(),
                    row["City"].strip(),
                    state,
                )
                price = Decimal(row["Retail Price"])

                if key not in stations:
                    stations[key] = {
                        "name": row["Truckstop Name"].strip(),
                        "price": price,
                    }
                else:
                    stations[key]["price"] = min(
                        stations[key]["price"],
                        price,
                    )

        objects = [
            FuelStation(
                station_id=key[0],
                address=key[1],
                city=key[2],
                state=key[3],
                name=data["name"],
                retail_price=data["price"],
            )
            for key, data in stations.items()
        ]

        # Deleting the old rows also cascades to their location candidates.
        # Explicit invalidation is still required because the replacement
        # uses bulk_create(), which does not emit post_save signals.
        with transaction.atomic():
            with suspend_station_cache_invalidation():
                FuelStation.objects.all().delete()
                FuelStation.objects.bulk_create(objects, batch_size=500)

        # Clear the derived snapshots once, not once per deleted station.
        invalidate_station_caches()

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully imported {len(objects)} US fuel stations."
            )
        )
