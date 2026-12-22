"""Django admin configuration."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    ApprovedArticleLog,
    Article,
    Newsletter,
    Publisher,
    User,
)


@admin.register(User)
class NewsUserAdmin(UserAdmin):
    """Show the role and subscriptions on the user form."""

    fieldsets = UserAdmin.fieldsets + (
        (
            "News",
            {
                "fields": (
                    "role",
                    "subscribed_publishers",
                    "subscribed_journalists",
                )
            },
        ),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("News", {"fields": ("email", "role")}),
    )
    list_display = ("username", "email", "role", "is_staff")
    list_filter = UserAdmin.list_filter + ("role",)


@admin.register(Publisher)
class PublisherAdmin(admin.ModelAdmin):
    """Manage publishers and their staff."""

    list_display = ("name",)
    filter_horizontal = ("editors", "journalists")


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    """Manage articles."""

    list_display = ("title", "author", "publisher", "approved")
    list_filter = ("approved", "publisher")


@admin.register(Newsletter)
class NewsletterAdmin(admin.ModelAdmin):
    """Manage newsletters."""

    list_display = ("title", "author", "created_at")
    filter_horizontal = ("articles",)


@admin.register(ApprovedArticleLog)
class ApprovedArticleLogAdmin(admin.ModelAdmin):
    """Inspect the approved-article log."""

    list_display = ("title", "author_username", "received_at")
