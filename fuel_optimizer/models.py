from django.db import models


# this model represents a fuel station with its details such as name, address, city, state, retail price, and geographical coordinates (latitude and longitude).
# It also includes a unique constraint to ensure that each fuel station is uniquely identified by its station_id, address, city, and state combination. 
# The ordering of the fuel stations is based on their retail price in ascending order.
class FuelStation(models.Model):
    station_id = models.IntegerField()
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    retail_price = models.DecimalField(
        max_digits=10,
        decimal_places=8,
    )
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

# this Meta class defines the unique constraint for the FuelStation model, 
# ensuring that each fuel station is uniquely identified by its station_id, address, city, and state combination.
# It also specifies that the default ordering of fuel stations should be based on their retail price in ascending order.
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["station_id", "address", "city", "state"],
                name="unique_fuel_station_location",
            )
        ]
        ordering = ["retail_price"]

    def __str__(self):
        return f"{self.name} - {self.city}, {self.state}"
