"""Web views. Access control uses the permissions of the role groups."""
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import AccessMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from .forms import ArticleForm, NewsletterForm, RegistrationForm
from .models import Article, Newsletter, Publisher, User


def permission_denied_view(request, exception=None):
    """Render a friendly 403 page."""
    return render(request, "403.html", status=403)


class PermissionMixin(AccessMixin):
    """Require login, then one or more model permissions.

    Anonymous users go to the login page; logged-in users without the
    permission receive a 403.
    """

    permissions = ()

    def dispatch(self, request, *args, **kwargs):
        """Check login and permissions before running the view."""
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.has_perms(self.permissions):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class RegisterView(CreateView):
    """Let new readers and journalists create an account."""

    form_class = RegistrationForm
    template_name = "registration/register.html"
    success_url = reverse_lazy("article_list")

    def form_valid(self, form):
        """Log the new user straight in."""
        response = super().form_valid(form)
        login(self.request, self.object)
        return response


class ArticleListView(PermissionMixin, ListView):
    """Approved articles for everyone with the view permission."""

    permissions = ("news.view_article",)
    template_name = "news/article_list.html"
    context_object_name = "articles"

    def get_queryset(self):
        """Search by title/content and filter by publisher."""
        articles = Article.objects.approved().select_related(
            "author", "publisher"
        )
        query = self.request.GET.get("q", "").strip()
        if query:
            articles = articles.filter(
                Q(title__icontains=query) | Q(content__icontains=query)
            )
        return articles


class SubscribedArticleListView(PermissionMixin, ListView):
    """A reader's personal feed of subscribed content."""

    permissions = ("news.view_article",)
    template_name = "news/feed.html"
    context_object_name = "articles"

    def dispatch(self, request, *args, **kwargs):
        """Only readers have subscriptions."""
        if request.user.is_authenticated and not request.user.is_reader:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        """Approved articles from subscribed publishers/journalists."""
        return Article.objects.select_related(
            "author", "publisher"
        ).subscribed_to_by(self.request.user)


class MyArticlesView(PermissionMixin, ListView):
    """A journalist's own articles, including pending ones."""

    permissions = ("news.add_article",)
    template_name = "news/my_articles.html"
    context_object_name = "articles"

    def get_queryset(self):
        """Return only this journalist's articles."""
        return Article.objects.filter(author=self.request.user)


class ArticleDetailView(PermissionMixin, DetailView):
    """Show one article the user is allowed to see."""

    permissions = ("news.view_article",)
    template_name = "news/article_detail.html"
    context_object_name = "article"

    def get_queryset(self):
        """Hide articles the user may not see (404 rather than leak)."""
        return Article.objects.visible_to(self.request.user).select_related(
            "author", "publisher"
        )

    def get_context_data(self, **kwargs):
        """Tell the template whether the user can manage this article."""
        context = super().get_context_data(**kwargs)
        context["can_manage"] = self.object.is_manageable_by(
            self.request.user
        ) and self.request.user.has_perm("news.change_article")
        return context


class ArticleCreateView(PermissionMixin, CreateView):
    """Journalists write new articles (pending approval)."""

    permissions = ("news.add_article",)
    form_class = ArticleForm
    template_name = "news/article_form.html"
    success_url = reverse_lazy("my_articles")

    def get_form_kwargs(self):
        """Pass the author so publishers can be restricted."""
        kwargs = super().get_form_kwargs()
        kwargs["author"] = self.request.user
        return kwargs

    def form_valid(self, form):
        """Set the author and confirm submission."""
        form.instance.author = self.request.user
        messages.success(
            self.request, "Article submitted for editor approval."
        )
        return super().form_valid(form)


class ManagedArticleMixin(PermissionMixin):
    """Limit update/delete to articles the user may manage."""

    def get_object(self, queryset=None):
        """Return the article or raise 403/404."""
        article = get_object_or_404(
            Article.objects.visible_to(self.request.user),
            pk=self.kwargs["pk"],
        )
        if not article.is_manageable_by(self.request.user):
            raise PermissionDenied
        return article


class ArticleUpdateView(ManagedArticleMixin, UpdateView):
    """Edit an article (journalist: own; editor: in scope)."""

    permissions = ("news.change_article",)
    form_class = ArticleForm
    template_name = "news/article_form.html"

    def get_form_kwargs(self):
        """Restrict publishers to the article author's."""
        kwargs = super().get_form_kwargs()
        kwargs["author"] = self.object.author
        return kwargs

    def form_valid(self, form):
        """Journalist edits must be approved again."""
        if self.request.user.is_journalist:
            form.instance.approved = False
            form.instance.approved_by = None
            form.instance.approved_at = None
            messages.info(
                self.request, "Saved. The article needs approval again."
            )
        else:
            messages.success(self.request, "Article updated.")
        return super().form_valid(form)

    def get_success_url(self):
        """Return to the article page."""
        return reverse_lazy("article_detail", args=[self.object.pk])


class ArticleDeleteView(ManagedArticleMixin, DeleteView):
    """Delete an article after confirmation."""

    permissions = ("news.delete_article",)
    template_name = "news/confirm_delete.html"
    success_url = reverse_lazy("article_list")
    extra_context = {"kind": "article"}

    def form_valid(self, form):
        """Confirm deletion to the user."""
        messages.success(self.request, "Article deleted.")
        return super().form_valid(form)


class ReviewQueueView(PermissionMixin, ListView):
    """Editors see pending articles they are responsible for."""

    permissions = ("news.approve_article",)
    template_name = "news/review_queue.html"
    context_object_name = "articles"

    def get_queryset(self):
        """Pending articles within the editor's scope."""
        return Article.objects.awaiting_review_by(
            self.request.user
        ).select_related("author", "publisher")


class ApproveArticleView(PermissionMixin, View):
    """Approve an article (POST only).

    Saving with ``approved=True`` fires the post_save signal that emails
    subscribers and POSTs the article to /api/approved/.
    """

    permissions = ("news.approve_article",)
    http_method_names = ["post"]

    def post(self, request, pk):
        """Mark the article approved and record who approved it."""
        article = get_object_or_404(
            Article.objects.awaiting_review_by(request.user), pk=pk
        )
        article.approved = True
        article.approved_by = request.user
        article.approved_at = timezone.now()
        article.save()
        messages.success(
            request, f'"{article.title}" approved and sent to subscribers.'
        )
        return redirect("review_queue")


class NewsletterListView(PermissionMixin, ListView):
    """All newsletters, visible to every role."""

    permissions = ("news.view_newsletter",)
    template_name = "news/newsletter_list.html"
    context_object_name = "newsletters"
    queryset = Newsletter.objects.select_related("author")


class NewsletterDetailView(PermissionMixin, DetailView):
    """One newsletter with its approved articles."""

    permissions = ("news.view_newsletter",)
    model = Newsletter
    template_name = "news/newsletter_detail.html"
    context_object_name = "newsletter"

    def get_context_data(self, **kwargs):
        """Add the can_manage flag."""
        context = super().get_context_data(**kwargs)
        context["can_manage"] = self.object.is_manageable_by(
            self.request.user
        ) and self.request.user.has_perm("news.change_newsletter")
        context["articles"] = self.object.articles.approved()
        return context


class NewsletterCreateView(PermissionMixin, CreateView):
    """Journalists create newsletters."""

    permissions = ("news.add_newsletter",)
    form_class = NewsletterForm
    template_name = "news/newsletter_form.html"

    def form_valid(self, form):
        """Set the author."""
        form.instance.author = self.request.user
        messages.success(self.request, "Newsletter created.")
        return super().form_valid(form)

    def get_success_url(self):
        """Open the new newsletter."""
        return reverse_lazy("newsletter_detail", args=[self.object.pk])


class ManagedNewsletterMixin(PermissionMixin):
    """Limit update/delete to newsletters the user may manage."""

    def get_object(self, queryset=None):
        """Return the newsletter or raise 403."""
        newsletter = get_object_or_404(Newsletter, pk=self.kwargs["pk"])
        if not newsletter.is_manageable_by(self.request.user):
            raise PermissionDenied
        return newsletter


class NewsletterUpdateView(ManagedNewsletterMixin, UpdateView):
    """Edit a newsletter."""

    permissions = ("news.change_newsletter",)
    form_class = NewsletterForm
    template_name = "news/newsletter_form.html"

    def get_success_url(self):
        """Return to the newsletter."""
        return reverse_lazy("newsletter_detail", args=[self.object.pk])


class NewsletterDeleteView(ManagedNewsletterMixin, DeleteView):
    """Delete a newsletter after confirmation."""

    permissions = ("news.delete_newsletter",)
    template_name = "news/confirm_delete.html"
    success_url = reverse_lazy("newsletter_list")
    extra_context = {"kind": "newsletter"}


class SubscriptionsView(PermissionMixin, TemplateView):
    """Readers manage their publisher and journalist subscriptions."""

    permissions = ("news.view_article",)
    template_name = "news/subscriptions.html"

    def dispatch(self, request, *args, **kwargs):
        """Only readers can subscribe."""
        if request.user.is_authenticated and not request.user.is_reader:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """List everything a reader can subscribe to."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["publishers"] = Publisher.objects.all()
        context["journalists"] = User.objects.filter(role="journalist")
        context["my_publishers"] = set(
            user.subscribed_publishers.values_list("pk", flat=True)
        )
        context["my_journalists"] = set(
            user.subscribed_journalists.values_list("pk", flat=True)
        )
        return context


class ToggleSubscriptionView(PermissionMixin, View):
    """Subscribe to or unsubscribe from a publisher or journalist."""

    permissions = ("news.view_article",)
    http_method_names = ["post"]

    def post(self, request, kind, pk):
        """Toggle a subscription; ``kind`` is publisher or journalist."""
        if not request.user.is_reader:
            raise PermissionDenied
        if kind == "publisher":
            target = get_object_or_404(Publisher, pk=pk)
            relation = request.user.subscribed_publishers
        elif kind == "journalist":
            target = get_object_or_404(User, pk=pk, role="journalist")
            relation = request.user.subscribed_journalists
        else:
            raise Http404
        if relation.filter(pk=target.pk).exists():
            relation.remove(target)
            messages.info(request, f"Unsubscribed from {target}.")
        else:
            relation.add(target)
            messages.success(request, f"Subscribed to {target}.")
        return redirect("subscriptions")
