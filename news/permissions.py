"""Role-based DRF permissions built on the group permissions."""
from django.conf import settings
from rest_framework.permissions import BasePermission


class ModelActionPermission(BasePermission):
    """Map each viewset action to a Django model permission.

    Subclasses set ``permission_map`` (action -> permission codename).
    Object-level checks use the model's ``is_manageable_by`` method.
    """

    permission_map = {}

    def has_permission(self, request, view):
        """Allow only authenticated users holding the mapped permission."""
        if not request.user.is_authenticated:
            return False
        codename = self.permission_map.get(view.action)
        return bool(codename) and request.user.has_perm(codename)

    def has_object_permission(self, request, view, obj):
        """Reading is open; changes need ownership or editor scope."""
        if view.action == "retrieve":
            return True
        return obj.is_manageable_by(request.user)


class ArticlePermission(ModelActionPermission):
    """Journalists create, editors/journalists change, editors approve."""

    permission_map = {
        "list": "news.view_article",
        "retrieve": "news.view_article",
        "create": "news.add_article",
        "update": "news.change_article",
        "partial_update": "news.change_article",
        "destroy": "news.delete_article",
        "approve": "news.approve_article",
        "subscribed": "news.view_article",
    }

    def has_permission(self, request, view):
        """The subscribed feed is only for readers."""
        allowed = super().has_permission(request, view)
        if allowed and view.action == "subscribed":
            return request.user.is_reader
        return allowed


class NewsletterPermission(ModelActionPermission):
    """Readers view; journalists create; editors/journalists change."""

    permission_map = {
        "list": "news.view_newsletter",
        "retrieve": "news.view_newsletter",
        "create": "news.add_newsletter",
        "update": "news.change_newsletter",
        "partial_update": "news.change_newsletter",
        "destroy": "news.delete_newsletter",
    }


class InternalApiKeyPermission(BasePermission):
    """Allow requests carrying the project's shared API key."""

    def has_permission(self, request, view):
        """Compare the X-API-Key header with the configured secret."""
        supplied = request.headers.get("X-API-Key", "")
        return bool(supplied) and supplied == settings.INTERNAL_API_KEY
