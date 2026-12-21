from django.apps import AppConfig


class FuelOptimizerConfig(AppConfig):
    name = "fuel_optimizer"

    def ready(self):
        import fuel_optimizer.signals  # noqa: F401
