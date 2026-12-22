"""Automated tests for the models, signals, REST API and web views."""
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth.models import Group
from django.core import mail
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from .models import (
    ApprovedArticleLog,
    Article,
    Newsletter,
    Publisher,
    User,
)

PASSWORD = "StrongPass123!"


def make_user(username, role, email=None):
    """Create a user with the given role."""
    return User.objects.create_user(
        username=username,
        password=PASSWORD,
        role=role,
        email=email or f"{username}@example.com",
    )


class NewsTestBase:
    """Shared fixtures; the outgoing POST to /api/approved/ is mocked."""

    def create_fixtures(self):
        """Create users, a publisher and articles."""
        self.reader = make_user("reader", "reader")
        self.other_reader = make_user("reader2", "reader")
        self.journalist = make_user("journalist", "journalist")
        self.other_journalist = make_user("journalist2", "journalist")
        self.editor = make_user("editor", "editor")
        self.other_editor = make_user("editor2", "editor")
        self.publisher = Publisher.objects.create(name="Daily Planet")
        self.publisher.editors.add(self.editor)
        self.publisher.journalists.add(self.journalist)
        self.other_publisher = Publisher.objects.create(name="Other Press")
        self.other_publisher.editors.add(self.other_editor)

        self.publisher_article = Article.objects.create(
            title="Publisher story",
            content="Body",
            author=self.journalist,
            publisher=self.publisher,
            approved=True,
        )
        self.independent_article = Article.objects.create(
            title="Independent story",
            content="Body",
            author=self.other_journalist,
            approved=True,
        )
        self.unrelated_article = Article.objects.create(
            title="Unrelated story",
            content="Body",
            author=self.other_journalist,
            publisher=None,
            approved=True,
        )
        self.pending_article = Article.objects.create(
            title="Pending story",
            content="Body",
            author=self.journalist,
            publisher=self.publisher,
        )
        # Fixture articles were approved on creation; forget those calls.
        self.post_mock.reset_mock()
        mail.outbox.clear()

    def start_post_mock(self):
        """Replace requests.post so no real HTTP call is made."""
        patcher = patch("news.services.requests.post")
        self.post_mock = patcher.start()
        self.post_mock.return_value = MagicMock(status_code=201)
        self.addCleanup(patcher.stop)


class UserModelTests(NewsTestBase, TestCase):
    """Roles, groups and role-specific fields."""

    def setUp(self):
        self.start_post_mock()
        self.create_fixtures()

    def test_group_matches_role(self):
        """Each user is placed in the group for their role only."""
        self.assertEqual(
            list(self.reader.groups.values_list("name", flat=True)),
            ["Reader"],
        )
        self.assertEqual(
            list(self.editor.groups.values_list("name", flat=True)),
            ["Editor"],
        )
        self.assertEqual(
            list(self.journalist.groups.values_list("name", flat=True)),
            ["Journalist"],
        )

    def test_changing_role_changes_group(self):
        """Changing a role moves the user to the new group."""
        self.reader.role = "journalist"
        self.reader.save()
        self.assertEqual(
            list(self.reader.groups.values_list("name", flat=True)),
            ["Journalist"],
        )

    def test_group_permissions(self):
        """Groups hold exactly the permissions required by the brief."""
        reader = set(
            Group.objects.get(name="Reader").permissions.values_list(
                "codename", flat=True
            )
        )
        self.assertEqual(reader, {"view_article", "view_newsletter"})
        editor = set(
            Group.objects.get(name="Editor").permissions.values_list(
                "codename", flat=True
            )
        )
        self.assertNotIn("add_article", editor)
        self.assertIn("approve_article", editor)
        self.assertIn("delete_newsletter", editor)
        journalist = set(
            Group.objects.get(name="Journalist").permissions.values_list(
                "codename", flat=True
            )
        )
        self.assertIn("add_article", journalist)
        self.assertNotIn("approve_article", journalist)

    def test_reader_fields_are_none_for_journalist(self):
        """Journalists and editors have no reader subscriptions."""
        self.assertIsNone(self.journalist.get_subscribed_publishers())
        self.assertIsNone(self.journalist.get_subscribed_journalists())
        self.assertIsNone(self.editor.get_subscribed_publishers())

    def test_journalist_fields_are_none_for_reader(self):
        """Readers have no independent articles or newsletters."""
        self.assertIsNone(self.reader.get_independent_articles())
        self.assertIsNone(self.reader.get_independent_newsletters())
        self.assertEqual(
            self.other_journalist.get_independent_articles().count(), 2
        )

    def test_only_independent_articles_listed(self):
        """Publisher articles are not independent."""
        independent = self.journalist.get_independent_articles()
        self.assertEqual(independent.count(), 0)

    def test_non_reader_cannot_subscribe(self):
        """Adding a subscription to a journalist raises an error."""
        with self.assertRaises(ValueError), transaction.atomic():
            self.journalist.subscribed_publishers.add(self.publisher)
        with self.assertRaises(ValueError), transaction.atomic():
            self.publisher.subscribers.add(self.editor)
        with self.assertRaises(ValueError), transaction.atomic():
            self.editor.subscribed_journalists.add(self.journalist)

    def test_role_change_clears_subscriptions(self):
        """A reader who becomes a journalist loses subscriptions."""
        self.reader.subscribed_publishers.add(self.publisher)
        self.reader.role = "journalist"
        self.reader.save()
        self.assertEqual(self.reader.subscribed_publishers.count(), 0)

    def test_publisher_article_requires_member_journalist(self):
        """Article.clean rejects non-members writing for a publisher."""
        from django.core.exceptions import ValidationError

        article = Article(
            title="x",
            content="y",
            author=self.other_journalist,
            publisher=self.publisher,
        )
        with self.assertRaises(ValidationError):
            article.full_clean()


class ApprovalSignalTests(NewsTestBase, TestCase):
    """Emails and the POST to /api/approved/ after approval."""

    def setUp(self):
        self.start_post_mock()
        self.create_fixtures()
        self.reader.subscribed_publishers.add(self.publisher)
        self.other_reader.subscribed_journalists.add(self.journalist)
        mail.outbox.clear()

    def approve(self, article):
        """Approve an article the way the approval view does."""
        article.approved = True
        article.save()

    def test_approval_emails_publisher_and_journalist_subscribers(self):
        """Both subscriber types get the email, nobody else does."""
        self.approve(self.pending_article)
        recipients = sorted(m.to[0] for m in mail.outbox)
        self.assertEqual(
            recipients, ["reader2@example.com", "reader@example.com"]
        )
        self.assertIn("Pending story", mail.outbox[0].subject)

    def test_non_subscriber_gets_no_email(self):
        """An unsubscribed reader is not emailed."""
        make_user("lonely", "reader")
        self.approve(self.pending_article)
        self.assertNotIn(
            "lonely@example.com", [m.to[0] for m in mail.outbox]
        )

    def test_approval_posts_to_own_api(self):
        """The signal POSTs the article to the configured endpoint."""
        self.approve(self.pending_article)
        self.post_mock.assert_called_once()
        args, kwargs = self.post_mock.call_args
        self.assertTrue(args[0].endswith("/api/approved/"))
        self.assertEqual(kwargs["json"]["title"], "Pending story")
        self.assertIn("X-API-Key", kwargs["headers"])

    def test_saving_unapproved_article_does_nothing(self):
        """No email or POST when the article is not approved."""
        self.pending_article.title = "Edited"
        self.pending_article.save()
        self.assertEqual(len(mail.outbox), 0)
        self.post_mock.assert_not_called()

    def test_resaving_approved_article_does_not_resend(self):
        """Only the False -> True transition triggers notifications."""
        self.approve(self.pending_article)
        mail.outbox.clear()
        self.post_mock.reset_mock()
        self.pending_article.title = "Edited later"
        self.pending_article.save()
        self.assertEqual(len(mail.outbox), 0)
        self.post_mock.assert_not_called()

    def test_api_failure_does_not_break_approval(self):
        """A network error is logged but the article is still approved."""
        self.post_mock.side_effect = requests.ConnectionError("down")
        with self.assertLogs("news.services", level="ERROR"):
            self.approve(self.pending_article)
        self.pending_article.refresh_from_db()
        self.assertTrue(self.pending_article.approved)
        self.assertEqual(len(mail.outbox), 2)


@override_settings(INTERNAL_API_KEY="secret-key")
class ApprovedLogEndpointTests(APITestCase):
    """The /api/approved/ endpoint that receives the signal's POST."""

    url = "/api/approved/"
    payload = {
        "article_id": 1,
        "title": "Headline",
        "content": "Text",
        "author": "jane",
        "publisher": None,
        "approved_at": "2026-01-01T10:00:00+00:00",
    }

    def test_valid_post_is_logged(self):
        """A correct key and payload create a log row."""
        response = self.client.post(
            self.url, self.payload, format="json", HTTP_X_API_KEY="secret-key"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(ApprovedArticleLog.objects.count(), 1)

    def test_missing_key_is_rejected(self):
        """Without the API key the request is refused."""
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(ApprovedArticleLog.objects.count(), 0)

    def test_wrong_key_is_rejected(self):
        """A wrong API key is refused."""
        response = self.client.post(
            self.url, self.payload, format="json", HTTP_X_API_KEY="nope"
        )
        self.assertEqual(response.status_code, 403)

    def test_invalid_payload_is_rejected(self):
        """A payload without a title is a 400."""
        bad = {k: v for k, v in self.payload.items() if k != "title"}
        response = self.client.post(
            self.url, bad, format="json", HTTP_X_API_KEY="secret-key"
        )
        self.assertEqual(response.status_code, 400)


class ApiBase(NewsTestBase, APITestCase):
    """Create users with tokens for API tests."""

    def setUp(self):
        self.start_post_mock()
        self.create_fixtures()

    def auth(self, user):
        """Authenticate the test client with the user's token."""
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class ApiAuthenticationTests(ApiBase):
    """Token authentication and per-role access."""

    def test_token_endpoint_returns_token_and_role(self):
        """Valid credentials return a token."""
        response = self.client.post(
            "/api/token/",
            {"username": "journalist", "password": PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.data)
        self.assertEqual(response.data["role"], "journalist")

    def test_token_endpoint_rejects_bad_password(self):
        """Wrong credentials are refused."""
        response = self.client.post(
            "/api/token/",
            {"username": "journalist", "password": "wrong"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_anonymous_is_unauthorised(self):
        """No token means 401."""
        self.assertEqual(self.client.get("/api/articles/").status_code, 401)

    def test_every_role_can_list_articles(self):
        """Readers, journalists and editors can all read."""
        for user in (self.reader, self.journalist, self.editor):
            self.auth(user)
            response = self.client.get("/api/articles/")
            self.assertEqual(response.status_code, 200, user.username)

    def test_me_endpoint_shows_role_fields(self):
        """Role-specific fields are null for the wrong role."""
        self.auth(self.journalist)
        data = self.client.get("/api/me/").data
        self.assertIsNone(data["subscribed_publishers"])
        self.assertIsNotNone(data["independent_articles"])
        self.auth(self.reader)
        data = self.client.get("/api/me/").data
        self.assertIsNone(data["independent_articles"])
        self.assertIsNotNone(data["subscribed_publishers"])


class ArticleReadApiTests(ApiBase):
    """Listing, subscribed feed and retrieval."""

    def titles(self, response):
        """Return the set of titles in a list response."""
        return {item["title"] for item in response.data}

    def test_list_returns_only_approved_articles(self):
        """Pending articles never appear in the list."""
        self.auth(self.reader)
        titles = self.titles(self.client.get("/api/articles/"))
        self.assertIn("Publisher story", titles)
        self.assertNotIn("Pending story", titles)

    def test_reader_subscribed_to_publisher_sees_only_that_content(self):
        """A publisher subscription returns that publisher's articles."""
        self.reader.subscribed_publishers.add(self.publisher)
        self.auth(self.reader)
        titles = self.titles(self.client.get("/api/articles/subscribed/"))
        self.assertEqual(titles, {"Publisher story"})

    def test_reader_subscribed_to_journalist_sees_only_that_content(self):
        """A journalist subscription returns that journalist's articles."""
        self.reader.subscribed_journalists.add(self.other_journalist)
        self.auth(self.reader)
        titles = self.titles(self.client.get("/api/articles/subscribed/"))
        self.assertEqual(
            titles, {"Independent story", "Unrelated story"}
        )

    def test_reader_with_both_subscriptions_gets_union(self):
        """Both kinds of subscription combine without duplicates."""
        self.reader.subscribed_publishers.add(self.publisher)
        self.reader.subscribed_journalists.add(self.journalist)
        self.auth(self.reader)
        response = self.client.get("/api/articles/subscribed/")
        self.assertEqual(len(response.data), 1)

    def test_reader_without_subscriptions_gets_nothing(self):
        """No subscriptions means an empty feed."""
        self.auth(self.reader)
        self.assertEqual(
            self.client.get("/api/articles/subscribed/").data, []
        )

    def test_subscribed_feed_excludes_pending_articles(self):
        """Unapproved articles never reach subscribers."""
        self.reader.subscribed_publishers.add(self.publisher)
        self.auth(self.reader)
        titles = self.titles(self.client.get("/api/articles/subscribed/"))
        self.assertNotIn("Pending story", titles)

    def test_subscribed_feed_is_readers_only(self):
        """Journalists and editors get 403 on the subscribed feed."""
        for user in (self.journalist, self.editor):
            self.auth(user)
            response = self.client.get("/api/articles/subscribed/")
            self.assertEqual(response.status_code, 403)

    def test_retrieve_approved_article(self):
        """Any role can retrieve an approved article."""
        self.auth(self.reader)
        response = self.client.get(
            f"/api/articles/{self.publisher_article.pk}/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["title"], "Publisher story")

    def test_reader_cannot_retrieve_pending_article(self):
        """Pending articles are hidden from readers (404)."""
        self.auth(self.reader)
        response = self.client.get(
            f"/api/articles/{self.pending_article.pk}/"
        )
        self.assertEqual(response.status_code, 404)

    def test_author_and_editor_can_retrieve_pending_article(self):
        """The author and a responsible editor can see pending work."""
        for user in (self.journalist, self.editor):
            self.auth(user)
            response = self.client.get(
                f"/api/articles/{self.pending_article.pk}/"
            )
            self.assertEqual(response.status_code, 200, user.username)

    def test_editor_of_another_publisher_cannot_see_pending(self):
        """Editors only see pending articles in their own scope."""
        self.auth(self.other_editor)
        response = self.client.get(
            f"/api/articles/{self.pending_article.pk}/"
        )
        self.assertEqual(response.status_code, 404)


class ArticleWriteApiTests(ApiBase):
    """Create, update, approve and delete rules."""

    def test_journalist_can_create_article(self):
        """Journalists can POST; the article starts unapproved."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/articles/",
            {"title": "New", "content": "Text", "approved": True},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        article = Article.objects.get(pk=response.data["id"])
        self.assertEqual(article.author, self.journalist)
        self.assertFalse(article.approved)

    def test_journalist_can_create_for_own_publisher(self):
        """A journalist may publish for a publisher they belong to."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/articles/",
            {"title": "T", "content": "C", "publisher": self.publisher.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)

    def test_journalist_cannot_create_for_foreign_publisher(self):
        """Publishing for someone else's publisher is rejected."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/articles/",
            {
                "title": "T",
                "content": "C",
                "publisher": self.other_publisher.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_create_requires_title(self):
        """Invalid data returns 400."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/articles/", {"content": "C"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_reader_and_editor_cannot_create(self):
        """Only journalists can POST articles."""
        for user in (self.reader, self.editor):
            self.auth(user)
            response = self.client.post(
                "/api/articles/",
                {"title": "x", "content": "y"},
                format="json",
            )
            self.assertEqual(response.status_code, 403, user.username)

    def test_anonymous_cannot_create(self):
        """Unauthenticated POST is refused."""
        response = self.client.post(
            "/api/articles/", {"title": "x", "content": "y"}, format="json"
        )
        self.assertEqual(response.status_code, 401)

    def test_journalist_can_update_own_article(self):
        """Journalists can PUT their own article."""
        self.auth(self.journalist)
        response = self.client.put(
            f"/api/articles/{self.pending_article.pk}/",
            {"title": "Changed", "content": "New body"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.pending_article.refresh_from_db()
        self.assertEqual(self.pending_article.title, "Changed")

    def test_journalist_edit_resets_approval(self):
        """Editing an approved article sends it back for review."""
        self.auth(self.journalist)
        self.client.put(
            f"/api/articles/{self.publisher_article.pk}/",
            {"title": "Edited", "content": "Body"},
            format="json",
        )
        self.publisher_article.refresh_from_db()
        self.assertFalse(self.publisher_article.approved)

    def test_journalist_cannot_update_others_article(self):
        """A journalist cannot change another journalist's article."""
        self.auth(self.journalist)
        response = self.client.put(
            f"/api/articles/{self.independent_article.pk}/",
            {"title": "Hijack", "content": "Body"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_reader_cannot_update(self):
        """Readers can only view."""
        self.auth(self.reader)
        response = self.client.put(
            f"/api/articles/{self.publisher_article.pk}/",
            {"title": "x", "content": "y"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_journalist_cannot_approve_via_put(self):
        """The approved flag is ignored for journalists."""
        self.auth(self.journalist)
        self.client.put(
            f"/api/articles/{self.pending_article.pk}/",
            {"title": "T", "content": "C", "approved": True},
            format="json",
        )
        self.pending_article.refresh_from_db()
        self.assertFalse(self.pending_article.approved)

    def test_editor_can_approve_via_put(self):
        """Editors can approve with PUT; subscribers are notified."""
        self.reader.subscribed_publishers.add(self.publisher)
        mail.outbox.clear()
        self.auth(self.editor)
        response = self.client.put(
            f"/api/articles/{self.pending_article.pk}/",
            {"title": "Pending story", "content": "Body", "approved": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.pending_article.refresh_from_db()
        self.assertTrue(self.pending_article.approved)
        self.assertEqual(self.pending_article.approved_by, self.editor)
        self.assertEqual(len(mail.outbox), 1)
        self.post_mock.assert_called_once()

    def test_editor_can_approve_with_action(self):
        """POST /approve/ approves and triggers the signal logic."""
        self.auth(self.editor)
        response = self.client.post(
            f"/api/articles/{self.pending_article.pk}/approve/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["approved"])
        self.post_mock.assert_called_once()

    def test_journalist_cannot_approve_with_action(self):
        """Journalists are refused on the approve endpoint."""
        self.auth(self.journalist)
        response = self.client.post(
            f"/api/articles/{self.pending_article.pk}/approve/"
        )
        self.assertEqual(response.status_code, 403)
        self.post_mock.assert_not_called()

    def test_reader_cannot_approve(self):
        """Readers are refused on the approve endpoint."""
        self.auth(self.reader)
        response = self.client.post(
            f"/api/articles/{self.publisher_article.pk}/approve/"
        )
        self.assertEqual(response.status_code, 403)

    def test_editor_of_other_publisher_cannot_approve(self):
        """Editors approve only inside their scope."""
        self.auth(self.other_editor)
        response = self.client.post(
            f"/api/articles/{self.pending_article.pk}/approve/"
        )
        self.assertEqual(response.status_code, 404)
        self.pending_article.refresh_from_db()
        self.assertFalse(self.pending_article.approved)

    def test_editor_can_delete_article(self):
        """Editors can DELETE articles in their scope."""
        self.auth(self.editor)
        response = self.client.delete(
            f"/api/articles/{self.publisher_article.pk}/"
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(
            Article.objects.filter(pk=self.publisher_article.pk).exists()
        )

    def test_journalist_can_delete_own_article(self):
        """Journalists can delete their own article."""
        self.auth(self.journalist)
        response = self.client.delete(
            f"/api/articles/{self.pending_article.pk}/"
        )
        self.assertEqual(response.status_code, 204)

    def test_journalist_cannot_delete_others_article(self):
        """Journalists cannot delete other people's articles."""
        self.auth(self.journalist)
        response = self.client.delete(
            f"/api/articles/{self.independent_article.pk}/"
        )
        self.assertEqual(response.status_code, 403)

    def test_reader_cannot_delete(self):
        """Readers cannot delete."""
        self.auth(self.reader)
        response = self.client.delete(
            f"/api/articles/{self.publisher_article.pk}/"
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            Article.objects.filter(pk=self.publisher_article.pk).exists()
        )


class NewsletterApiTests(ApiBase):
    """Newsletter behaviour over the API."""

    def setUp(self):
        super().setUp()
        self.newsletter = Newsletter.objects.create(
            title="Weekly", description="Digest", author=self.journalist
        )
        self.newsletter.articles.add(self.publisher_article)

    def test_reader_can_list_and_retrieve(self):
        """Readers can view newsletters."""
        self.auth(self.reader)
        listing = self.client.get("/api/newsletters/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data), 1)
        detail = self.client.get(f"/api/newsletters/{self.newsletter.pk}/")
        self.assertEqual(detail.data["articles"], [self.publisher_article.pk])

    def test_journalist_can_create_newsletter(self):
        """Journalists create newsletters from approved articles."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/newsletters/",
            {
                "title": "Mine",
                "description": "D",
                "articles": [self.independent_article.pk],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        created = Newsletter.objects.get(pk=response.data["id"])
        self.assertEqual(created.author, self.journalist)
        self.assertEqual(created.articles.count(), 1)

    def test_pending_article_cannot_join_newsletter(self):
        """Only approved articles can be added."""
        self.auth(self.journalist)
        response = self.client.post(
            "/api/newsletters/",
            {"title": "Bad", "articles": [self.pending_article.pk]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_reader_and_editor_cannot_create_newsletter(self):
        """Only journalists create newsletters."""
        for user in (self.reader, self.editor):
            self.auth(user)
            response = self.client.post(
                "/api/newsletters/", {"title": "x"}, format="json"
            )
            self.assertEqual(response.status_code, 403, user.username)

    def test_editor_can_update_and_delete_newsletter(self):
        """Editors can update and delete any newsletter."""
        self.auth(self.editor)
        url = f"/api/newsletters/{self.newsletter.pk}/"
        response = self.client.put(
            url, {"title": "Retitled", "description": "D"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_journalist_edits_only_own_newsletter(self):
        """Another journalist cannot change this newsletter."""
        self.auth(self.other_journalist)
        response = self.client.put(
            f"/api/newsletters/{self.newsletter.pk}/",
            {"title": "Hijack"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_reader_cannot_modify_newsletter(self):
        """Readers cannot update or delete newsletters."""
        self.auth(self.reader)
        url = f"/api/newsletters/{self.newsletter.pk}/"
        self.assertEqual(
            self.client.put(url, {"title": "x"}, format="json").status_code,
            403,
        )
        self.assertEqual(self.client.delete(url).status_code, 403)


class PublisherApiTests(ApiBase):
    """Publishers are read-only."""

    def test_list_publishers(self):
        """Authenticated users can list publishers."""
        self.auth(self.reader)
        response = self.client.get("/api/publishers/")
        self.assertEqual(response.status_code, 200)
        names = {p["name"] for p in response.data}
        self.assertEqual(names, {"Daily Planet", "Other Press"})

    def test_publishers_cannot_be_created_via_api(self):
        """POST is not allowed (405)."""
        self.auth(self.editor)
        response = self.client.post(
            "/api/publishers/", {"name": "X"}, format="json"
        )
        self.assertEqual(response.status_code, 405)


class WebViewTests(NewsTestBase, TestCase):
    """Browser views and their access control."""

    def setUp(self):
        self.start_post_mock()
        self.create_fixtures()

    def login(self, user):
        """Log the test client in as the user."""
        self.client.login(username=user.username, password=PASSWORD)

    def test_login_required(self):
        """Anonymous visitors are redirected to the login page."""
        response = self.client.get(reverse("article_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_reader_sees_only_approved_articles(self):
        """The article list hides pending articles."""
        self.login(self.reader)
        response = self.client.get(reverse("article_list"))
        self.assertContains(response, "Publisher story")
        self.assertNotContains(response, "Pending story")

    def test_reader_cannot_open_pending_article(self):
        """Direct links to pending articles give 404 for readers."""
        self.login(self.reader)
        response = self.client.get(
            reverse("article_detail", args=[self.pending_article.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_reader_cannot_create_article(self):
        """Readers get 403 on the create page."""
        self.login(self.reader)
        self.assertEqual(
            self.client.get(reverse("article_create")).status_code, 403
        )

    def test_journalist_can_create_article(self):
        """Journalists submit an article that starts pending."""
        self.login(self.journalist)
        response = self.client.post(
            reverse("article_create"),
            {"title": "Web story", "content": "Text", "publisher": ""},
        )
        self.assertEqual(response.status_code, 302)
        article = Article.objects.get(title="Web story")
        self.assertFalse(article.approved)
        self.assertIsNone(article.publisher)

    def test_journalist_cannot_choose_foreign_publisher(self):
        """The publisher choice is limited to the journalist's own."""
        self.login(self.journalist)
        response = self.client.post(
            reverse("article_create"),
            {
                "title": "Sneaky",
                "content": "Text",
                "publisher": self.other_publisher.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Article.objects.filter(title="Sneaky").exists())

    def test_journalist_cannot_edit_others_article(self):
        """Editing another journalist's article gives 403."""
        self.login(self.journalist)
        response = self.client.get(
            reverse("article_update", args=[self.independent_article.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_review_queue_only_for_editors(self):
        """Readers and journalists cannot open the review queue."""
        for user in (self.reader, self.journalist):
            self.login(user)
            response = self.client.get(reverse("review_queue"))
            self.assertEqual(response.status_code, 403, user.username)

    def test_editor_sees_pending_articles(self):
        """The queue lists pending articles in the editor's scope."""
        self.login(self.editor)
        response = self.client.get(reverse("review_queue"))
        self.assertContains(response, "Pending story")
        self.assertNotContains(response, "Publisher story")

    def test_editor_approval_triggers_notifications(self):
        """Approving in the browser emails subscribers and logs via API."""
        self.reader.subscribed_publishers.add(self.publisher)
        mail.outbox.clear()
        self.login(self.editor)
        response = self.client.post(
            reverse("article_approve", args=[self.pending_article.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.pending_article.refresh_from_db()
        self.assertTrue(self.pending_article.approved)
        self.assertEqual(self.pending_article.approved_by, self.editor)
        self.assertEqual(len(mail.outbox), 1)
        self.post_mock.assert_called_once()

    def test_approve_requires_post(self):
        """GET on the approve URL is not allowed."""
        self.login(self.editor)
        response = self.client.get(
            reverse("article_approve", args=[self.pending_article.pk])
        )
        self.assertEqual(response.status_code, 405)

    def test_journalist_cannot_approve(self):
        """Journalists cannot approve, even their own work."""
        self.login(self.journalist)
        response = self.client.post(
            reverse("article_approve", args=[self.pending_article.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.pending_article.refresh_from_db()
        self.assertFalse(self.pending_article.approved)

    def test_editor_can_delete_article(self):
        """Editors can delete articles in their scope."""
        self.login(self.editor)
        url = reverse("article_delete", args=[self.publisher_article.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(
            Article.objects.filter(pk=self.publisher_article.pk).exists()
        )

    def test_reader_toggles_subscriptions(self):
        """Readers can subscribe and unsubscribe."""
        self.login(self.reader)
        url = reverse(
            "toggle_subscription", args=["publisher", self.publisher.pk]
        )
        self.client.post(url)
        self.assertIn(self.publisher, self.reader.subscribed_publishers.all())
        self.client.post(url)
        self.assertEqual(self.reader.subscribed_publishers.count(), 0)

    def test_reader_can_subscribe_to_journalist(self):
        """Journalist subscriptions work too."""
        self.login(self.reader)
        url = reverse(
            "toggle_subscription", args=["journalist", self.journalist.pk]
        )
        self.client.post(url)
        self.assertIn(
            self.journalist, self.reader.subscribed_journalists.all()
        )

    def test_journalist_cannot_subscribe(self):
        """Only readers have subscriptions."""
        self.login(self.journalist)
        url = reverse(
            "toggle_subscription", args=["publisher", self.publisher.pk]
        )
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_feed_shows_only_subscribed_articles(self):
        """The reader feed matches their subscriptions."""
        self.reader.subscribed_publishers.add(self.publisher)
        self.login(self.reader)
        response = self.client.get(reverse("feed"))
        self.assertContains(response, "Publisher story")
        self.assertNotContains(response, "Independent story")

    def test_newsletters_visible_to_readers(self):
        """Readers can view newsletters but not create them."""
        newsletter = Newsletter.objects.create(
            title="Digest", author=self.journalist
        )
        self.login(self.reader)
        self.assertContains(
            self.client.get(reverse("newsletter_list")), "Digest"
        )
        self.assertEqual(
            self.client.get(
                reverse("newsletter_detail", args=[newsletter.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("newsletter_create")).status_code, 403
        )

    def test_journalist_creates_newsletter(self):
        """Journalists can build a newsletter from approved articles."""
        self.login(self.journalist)
        response = self.client.post(
            reverse("newsletter_create"),
            {
                "title": "Mine",
                "description": "D",
                "articles": [self.publisher_article.pk],
            },
        )
        self.assertEqual(response.status_code, 302)
        newsletter = Newsletter.objects.get(title="Mine")
        self.assertEqual(newsletter.articles.count(), 1)

    def test_registration_creates_reader_in_group(self):
        """Self-registration creates a user in the matching group."""
        response = self.client.post(
            reverse("register"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "role": "reader",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="newbie")
        self.assertEqual(user.role, "reader")
        self.assertTrue(user.groups.filter(name="Reader").exists())

    def test_registration_cannot_create_editor(self):
        """The editor role is not available through sign-up."""
        response = self.client.post(
            reverse("register"),
            {
                "username": "sneaky",
                "email": "s@example.com",
                "role": "editor",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="sneaky").exists())
