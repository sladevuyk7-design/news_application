"""Application configuration for the news app."""
from django.apps import AppConfig
from django.db.models.signals import post_migrate


class NewsConfig(AppConfig):
    """Registers signals and creates the role groups after migrating."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "news"

    def ready(self):
        """Connect signal handlers."""
        from . import signals  # noqa: F401
        from .groups import create_role_groups

        post_migrate.connect(create_role_groups, sender=self)
