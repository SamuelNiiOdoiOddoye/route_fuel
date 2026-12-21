# Generated for persistent station and route data caches.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("fuel_optimizer", "0004_routestationpositioncache"),
    ]

    operations = [
        migrations.CreateModel(
            name="StationDatasetCache",
            fields=[
                (
                    "cache_key",
                    models.CharField(
                        default="osm",
                        max_length=32,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("stations", models.JSONField(default=list)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.AlterField(
            model_name="routestationpositioncache",
            name="station_signature",
            field=models.CharField(default="dataset-v1", max_length=64),
        ),
    ]
