"""URL routes for the web interface."""
from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="article_list")),
    path("register/", views.RegisterView.as_view(), name="register"),
    path(
        "login/",
        auth_views.LoginView.as_view(),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("articles/", views.ArticleListView.as_view(), name="article_list"),
    path(
        "articles/feed/",
        views.SubscribedArticleListView.as_view(),
        name="feed",
    ),
    path("articles/mine/", views.MyArticlesView.as_view(), name="my_articles"),
    path(
        "articles/new/",
        views.ArticleCreateView.as_view(),
        name="article_create",
    ),
    path(
        "articles/<int:pk>/",
        views.ArticleDetailView.as_view(),
        name="article_detail",
    ),
    path(
        "articles/<int:pk>/edit/",
        views.ArticleUpdateView.as_view(),
        name="article_update",
    ),
    path(
        "articles/<int:pk>/delete/",
        views.ArticleDeleteView.as_view(),
        name="article_delete",
    ),
    path("review/", views.ReviewQueueView.as_view(), name="review_queue"),
    path(
        "review/<int:pk>/approve/",
        views.ApproveArticleView.as_view(),
        name="article_approve",
    ),
    path(
        "newsletters/",
        views.NewsletterListView.as_view(),
        name="newsletter_list",
    ),
    path(
        "newsletters/new/",
        views.NewsletterCreateView.as_view(),
        name="newsletter_create",
    ),
    path(
        "newsletters/<int:pk>/",
        views.NewsletterDetailView.as_view(),
        name="newsletter_detail",
    ),
    path(
        "newsletters/<int:pk>/edit/",
        views.NewsletterUpdateView.as_view(),
        name="newsletter_update",
    ),
    path(
        "newsletters/<int:pk>/delete/",
        views.NewsletterDeleteView.as_view(),
        name="newsletter_delete",
    ),
    path(
        "subscriptions/",
        views.SubscriptionsView.as_view(),
        name="subscriptions",
    ),
    path(
        "subscriptions/<str:kind>/<int:pk>/toggle/",
        views.ToggleSubscriptionView.as_view(),
        name="toggle_subscription",
    ),
]
