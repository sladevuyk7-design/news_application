"""RESTful API views (token authentication, role-based permissions)."""
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Article, Newsletter, Publisher
from .permissions import (
    ArticlePermission,
    InternalApiKeyPermission,
    NewsletterPermission,
)
from .serializers import (
    ApprovedArticleLogSerializer,
    ArticleSerializer,
    NewsletterSerializer,
    PublisherSerializer,
    UserSerializer,
)


class ObtainTokenView(ObtainAuthToken):
    """POST username and password to receive an API token."""

    def post(self, request, *args, **kwargs):
        """Return the token together with the user's id and role."""
        serializer = self.serializer_class(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {"token": token.key, "user_id": user.pk, "role": user.role}
        )


class ArticleViewSet(viewsets.ModelViewSet):
    """Articles: list/retrieve/create/update/delete plus approve."""

    serializer_class = ArticleSerializer
    permission_classes = [ArticlePermission]

    def get_queryset(self):
        """Lists show approved articles; other actions use visibility."""
        base = Article.objects.select_related(
            "author", "publisher", "approved_by"
        )
        if self.action in ("list", "subscribed"):
            return base.approved()
        return base.visible_to(self.request.user)

    def perform_update(self, serializer):
        """Save the update (the serializer handles approval rules)."""
        serializer.save()

    @action(detail=False, methods=["get"])
    def subscribed(self, request):
        """Approved articles from the reader's subscriptions only."""
        articles = Article.objects.select_related(
            "author", "publisher", "approved_by"
        ).subscribed_to_by(request.user)
        serializer = self.get_serializer(articles, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """Editor-only: approve the article (signals fire on save)."""
        article = self.get_object()
        if not article.approved:
            article.approved = True
            article.approved_by = request.user
            article.approved_at = timezone.now()
            article.save()
        return Response(self.get_serializer(article).data)


class NewsletterViewSet(viewsets.ModelViewSet):
    """Newsletters: readers view, journalists create, editors manage."""

    serializer_class = NewsletterSerializer
    permission_classes = [NewsletterPermission]
    queryset = Newsletter.objects.select_related("author").prefetch_related(
        "articles"
    )


class PublisherViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only list of publishers."""

    serializer_class = PublisherSerializer
    queryset = Publisher.objects.prefetch_related("editors", "journalists")


class CurrentUserView(APIView):
    """Return the authenticated user's own profile."""

    def get(self, request):
        """Serialise the requesting user."""
        return Response(UserSerializer(request.user).data)


class ApprovedArticleLogView(APIView):
    """Receives approved-article notifications from the signal handler."""

    authentication_classes = []
    permission_classes = [InternalApiKeyPermission]

    def post(self, request):
        """Validate and store the approved-article payload."""
        serializer = ApprovedArticleLogSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        log = serializer.save()
        return Response(
            {"logged": True, "id": log.pk}, status=status.HTTP_201_CREATED
        )
