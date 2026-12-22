"""DRF serializers for articles, users, newsletters and publishers."""
from django.utils import timezone
from rest_framework import serializers

from .models import ApprovedArticleLog, Article, Newsletter, Publisher, User


class PublisherSerializer(serializers.ModelSerializer):
    """Read-only view of a publisher with its staff usernames."""

    editors = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="username"
    )
    journalists = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="username"
    )

    class Meta:
        model = Publisher
        fields = ["id", "name", "description", "editors", "journalists"]


class UserSerializer(serializers.ModelSerializer):
    """Read-only user data; role-specific fields are None when unused."""

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "role",
            "subscribed_publishers",
            "subscribed_journalists",
            "independent_articles",
            "independent_newsletters",
        ]
        read_only_fields = fields

    subscribed_publishers = serializers.SerializerMethodField()
    subscribed_journalists = serializers.SerializerMethodField()
    independent_articles = serializers.SerializerMethodField()
    independent_newsletters = serializers.SerializerMethodField()

    def get_subscribed_publishers(self, user):
        """Return publisher ids for readers, otherwise None."""
        publishers = user.get_subscribed_publishers()
        return None if publishers is None else [p.pk for p in publishers]

    def get_subscribed_journalists(self, user):
        """Return journalist ids for readers, otherwise None."""
        journalists = user.get_subscribed_journalists()
        return None if journalists is None else [j.pk for j in journalists]

    def get_independent_articles(self, user):
        """Return article ids for journalists, otherwise None."""
        articles = user.get_independent_articles()
        return None if articles is None else [a.pk for a in articles]

    def get_independent_newsletters(self, user):
        """Return newsletter ids for journalists, otherwise None."""
        newsletters = user.get_independent_newsletters()
        return None if newsletters is None else [n.pk for n in newsletters]


class ArticleSerializer(serializers.ModelSerializer):
    """Article data. Only editors may change ``approved``."""

    author = serializers.CharField(source="author.username", read_only=True)
    publisher = serializers.PrimaryKeyRelatedField(
        queryset=Publisher.objects.all(), required=False, allow_null=True
    )
    approved_by = serializers.CharField(
        source="approved_by.username", read_only=True, default=None
    )

    class Meta:
        model = Article
        fields = [
            "id",
            "title",
            "content",
            "author",
            "publisher",
            "created_at",
            "approved",
            "approved_by",
            "approved_at",
        ]
        read_only_fields = ["created_at", "approved_at"]

    def validate_publisher(self, publisher):
        """A journalist may only publish for their own publishers."""
        user = self.context["request"].user
        if publisher and not publisher.journalists.filter(
            pk=user.pk
        ).exists():
            raise serializers.ValidationError(
                "You are not a journalist at this publisher."
            )
        return publisher

    def create(self, validated_data):
        """New articles always start unapproved and belong to the author."""
        user = self.context["request"].user
        validated_data.pop("approved", None)
        return Article.objects.create(author=user, **validated_data)

    def update(self, instance, validated_data):
        """Apply changes; stamp approval details when an editor approves."""
        user = self.context["request"].user
        can_approve = user.has_perm("news.approve_article")
        wants_approval = validated_data.pop("approved", None)
        if can_approve and wants_approval is not None:
            validated_data["approved"] = wants_approval
            if wants_approval and not instance.approved:
                validated_data["approved_by"] = user
                validated_data["approved_at"] = timezone.now()
        elif user.is_journalist:
            # Journalist edits must be reviewed again by an editor.
            validated_data.update(
                approved=False, approved_by=None, approved_at=None
            )
        return super().update(instance, validated_data)


class NewsletterSerializer(serializers.ModelSerializer):
    """Newsletter data; only approved articles can be included."""

    author = serializers.CharField(source="author.username", read_only=True)
    articles = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Article.objects.filter(approved=True),
        required=False,
    )

    class Meta:
        model = Newsletter
        fields = [
            "id",
            "title",
            "description",
            "author",
            "created_at",
            "articles",
        ]
        read_only_fields = ["created_at"]

    def create(self, validated_data):
        """Create the newsletter for the requesting journalist."""
        articles = validated_data.pop("articles", [])
        user = self.context["request"].user
        newsletter = Newsletter.objects.create(author=user, **validated_data)
        newsletter.articles.set(articles)
        return newsletter


class ApprovedArticleLogSerializer(serializers.Serializer):
    """Validates the payload POSTed to /api/approved/."""

    article_id = serializers.IntegerField()
    title = serializers.CharField(max_length=200)
    content = serializers.CharField()
    author = serializers.CharField(max_length=150)
    publisher = serializers.CharField(
        max_length=150, allow_null=True, required=False
    )
    approved_at = serializers.CharField(allow_null=True, required=False)

    def create(self, validated_data):
        """Store the received data as an ApprovedArticleLog row."""
        return ApprovedArticleLog.objects.create(
            article=Article.objects.filter(
                pk=validated_data["article_id"]
            ).first(),
            title=validated_data["title"],
            author_username=validated_data["author"],
            publisher_name=validated_data.get("publisher") or "",
            payload=dict(validated_data),
        )
