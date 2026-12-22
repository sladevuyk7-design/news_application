"""Root URL configuration for the news project."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("news.api_urls")),
    path("", include("news.urls")),
]

handler403 = "news.views.permission_denied_view"
