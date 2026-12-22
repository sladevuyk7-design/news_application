"""Database models for the news application.

Tables are normalised: every fact is stored once and tables are linked with
foreign keys or many-to-many relations (see docs/design.md for the ERD).
"""
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Role(models.TextChoices):
    """The three roles a user can have."""

    READER = "reader", "Reader"
    EDITOR = "editor", "Editor"
    JOURNALIST = "journalist", "Journalist"


class User(AbstractUser):
    """Custom user with a role and role-specific relations.

    * Readers subscribe to publishers and journalists.
    * Journalists own independent articles and newsletters (reverse
      relations from Article.author and Newsletter.author).
    * Reader fields are unavailable (``None``) for other roles, and
      journalist fields are unavailable (``None``) for readers.
    """

    role = models.CharField(
        max_length=20, choices=Role.choices, default=Role.READER
    )
    subscribed_publishers = models.ManyToManyField(
        "Publisher", blank=True, related_name="subscribers"
    )
    subscribed_journalists = models.ManyToManyField(
        "self",
        blank=True,
        symmetrical=False,
        related_name="subscribers",
        limit_choices_to={"role": Role.JOURNALIST},
    )

    def save(self, *args, **kwargs):
        """Save the user, sync their group and clear unusable fields."""
        super().save(*args, **kwargs)
        # Imported here to avoid a circular import at start-up.
        from .groups import assign_role_group

        assign_role_group(self)
        if self.role != Role.READER:
            self.subscribed_publishers.clear()
            self.subscribed_journalists.clear()

    @property
    def is_reader(self):
        """Return True for users with the Reader role."""
        return self.role == Role.READER

    @property
    def is_editor(self):
        """Return True for users with the Editor role."""
        return self.role == Role.EDITOR

    @property
    def is_journalist(self):
        """Return True for users with the Journalist role."""
        return self.role == Role.JOURNALIST

    def get_subscribed_publishers(self):
        """Return the reader's publishers, or None for non-readers."""
        if not self.is_reader:
            return None
        return self.subscribed_publishers.all()

    def get_subscribed_journalists(self):
        """Return the reader's journalists, or None for non-readers."""
        if not self.is_reader:
            return None
        return self.subscribed_journalists.all()

    def get_independent_articles(self):
        """Return a journalist's independent articles, None otherwise."""
        if not self.is_journalist:
            return None
        return self.articles.filter(publisher__isnull=True)

    def get_independent_newsletters(self):
        """Return a journalist's newsletters, or None for other roles."""
        if not self.is_journalist:
            return None
        return self.newsletters.all()

    def __str__(self):
        return self.username


class Publisher(models.Model):
    """A publication with its own editors and journalists."""

    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    editors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="editor_publishers",
        limit_choices_to={"role": Role.EDITOR},
    )
    journalists = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="journalist_publishers",
        limit_choices_to={"role": Role.JOURNALIST},
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ArticleQuerySet(models.QuerySet):
    """Query helpers that apply role-based visibility rules."""

    def approved(self):
        """Return only articles an editor has approved."""
        return self.filter(approved=True)

    def visible_to(self, user):
        """Return the articles a user is allowed to see.

        Everyone sees approved articles. Journalists also see their own
        pending articles; editors also see pending articles of the
        publishers they edit and pending independent articles.
        """
        if user.is_superuser:
            return self.all()
        if user.role == Role.JOURNALIST:
            return self.filter(Q(approved=True) | Q(author=user))
        if user.role == Role.EDITOR:
            return self.filter(
                Q(approved=True)
                | Q(publisher__isnull=True)
                | Q(publisher__editors=user)
            ).distinct()
        return self.approved()

    def awaiting_review_by(self, user):
        """Return pending articles an editor is responsible for."""
        return self.visible_to(user).filter(approved=False)

    def subscribed_to_by(self, reader):
        """Return approved articles from a reader's subscriptions."""
        return (
            self.approved()
            .filter(
                Q(publisher__in=reader.subscribed_publishers.all())
                | Q(author__in=reader.subscribed_journalists.all())
            )
            .distinct()
        )


class Article(models.Model):
    """A news article written by a journalist.

    An article with no publisher is an independent journalist article;
    otherwise it is publisher content written by one of its journalists.
    """

    title = models.CharField(max_length=200)
    content = models.TextField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="articles",
        limit_choices_to={"role": Role.JOURNALIST},
    )
    publisher = models.ForeignKey(
        Publisher,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="articles",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    approved = models.BooleanField(default=False)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_articles",
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    objects = ArticleQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        permissions = [("approve_article", "Can approve articles")]

    def clean(self):
        """A publisher article must be written by one of its journalists."""
        super().clean()
        if self.publisher_id and self.author_id:
            is_member = self.publisher.journalists.filter(
                pk=self.author_id
            ).exists()
            if not is_member:
                raise ValidationError(
                    "The author is not a journalist at this publisher."
                )

    @property
    def is_independent(self):
        """Return True when the article has no publisher."""
        return self.publisher_id is None

    def is_manageable_by(self, user):
        """Return True if the user may edit or delete this article."""
        if user.is_superuser:
            return True
        if user.role == Role.JOURNALIST:
            return self.author_id == user.id
        if user.role == Role.EDITOR:
            return self.publisher_id is None or (
                self.publisher.editors.filter(pk=user.pk).exists()
            )
        return False

    def __str__(self):
        return self.title


class Newsletter(models.Model):
    """A curated collection of articles created by a journalist."""

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="newsletters",
        limit_choices_to={"role": Role.JOURNALIST},
    )
    articles = models.ManyToManyField(
        Article, blank=True, related_name="newsletters"
    )

    class Meta:
        ordering = ["-created_at"]

    def is_manageable_by(self, user):
        """Journalists manage their own newsletters; editors manage all."""
        if user.is_superuser or user.role == Role.EDITOR:
            return True
        return user.role == Role.JOURNALIST and self.author_id == user.id

    def __str__(self):
        return self.title


class ApprovedArticleLog(models.Model):
    """A record of an approved article received at /api/approved/."""

    article = models.ForeignKey(
        Article,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approval_logs",
    )
    title = models.CharField(max_length=200)
    author_username = models.CharField(max_length=150)
    publisher_name = models.CharField(max_length=150, blank=True)
    payload = models.JSONField()
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"Approved: {self.title}"
