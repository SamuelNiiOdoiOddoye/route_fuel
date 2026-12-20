
# this code imports fuel station data from a CSV file into the database 
import csv
from decimal import Decimal
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from fuel_optimizer.models import FuelStation

# US_STATES is a set containing the two-letter abbreviations of all 50 US states.
US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE",
    "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
    "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
    "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY",
    "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY",
}

# this Command class defines a custom Django management command for importing fuel station data from a CSV file into the database.
class Command(BaseCommand):
    help = "Import US fuel stations from the assessment CSV."

    def handle(self, *args, **options):
        csv_path = (
            Path(settings.BASE_DIR)
            / "fuel-prices-for-be-assessment.csv"
        )

        if not csv_path.exists():
            raise CommandError(f"CSV file not found: {csv_path}")

        # Group price observations by physical station location.
        stations = {}

        # this block of code opens the CSV file, reads its contents using a DictReader, 
        # and processes each row to extract relevant information about fuel stations. 
        # It filters out rows with invalid state abbreviations and groups price observations by physical station location, storing the minimum retail price for each unique station.
        with csv_path.open(
            mode="r",
            encoding="utf-8-sig",
            newline="",
        ) as csv_file:
            reader = csv.DictReader(csv_file)

            # this loop iterates through each row in the CSV file, 
            # extracting relevant information about fuel stations such as state, station ID, address, city, and retail price.
            for row in reader:
                state = row["State"].strip().upper()

                if state not in US_STATES:
                    continue

                station_id = int(row["OPIS Truckstop ID"])
                address = row["Address"].strip()
                city = row["City"].strip()

                key = (station_id, address, city, state)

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

        # this block of code creates a list of FuelStation objects based on the grouped price observations, deletes any existing fuel station records in the database, 
        # and then performs a bulk insert of the new FuelStation objects into the database. Finally, it outputs a success message indicating the number of fuel stations imported.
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

        # this line deletes all existing FuelStation records from the database to ensure that only the newly imported data is present.
        FuelStation.objects.all().delete()

        # this line performs a bulk insert of the new FuelStation objects into the database, using a batch size of 500 to optimize performance.
        FuelStation.objects.bulk_create(
            objects,
            batch_size=500,
        )

        # this line outputs a success message to the console, indicating the number of fuel stations that were successfully imported from the CSV file into the database.
        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully imported {len(objects)} US fuel stations."
            )
        )
