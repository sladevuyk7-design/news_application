"""Forms for registration, articles and newsletters."""
from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Article, Newsletter, Role, User

# Editors are created by an administrator, never through self-signup.
SELF_SIGNUP_ROLES = [
    (Role.READER, "Reader"),
    (Role.JOURNALIST, "Journalist"),
]


class RegistrationForm(UserCreationForm):
    """Sign-up form with a role choice (reader or journalist)."""

    email = forms.EmailField(required=True)
    role = forms.ChoiceField(choices=SELF_SIGNUP_ROLES)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "role")

    def save(self, commit=True):
        """Save the user with the chosen role (group is set in save)."""
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.role = self.cleaned_data["role"]
        if commit:
            user.save()
        return user


class ArticleForm(forms.ModelForm):
    """Create or edit an article; publishers limited to the author's."""

    class Meta:
        model = Article
        fields = ["title", "content", "publisher"]

    def __init__(self, *args, author=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.author = author
        self.fields["publisher"].required = False
        self.fields["publisher"].empty_label = "Independent (no publisher)"
        if author is not None and not author.is_superuser:
            self.fields["publisher"].queryset = (
                author.journalist_publishers.all()
            )

    def clean(self):
        """Check the author belongs to the chosen publisher."""
        cleaned = super().clean()
        publisher = cleaned.get("publisher")
        author = self.author or getattr(self.instance, "author", None)
        if publisher and author and not publisher.journalists.filter(
            pk=author.pk
        ).exists():
            raise forms.ValidationError(
                "The author is not a journalist at this publisher."
            )
        return cleaned


class NewsletterForm(forms.ModelForm):
    """Create or edit a newsletter from approved articles."""

    articles = forms.ModelMultipleChoiceField(
        queryset=Article.objects.approved(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Newsletter
        fields = ["title", "description", "articles"]
