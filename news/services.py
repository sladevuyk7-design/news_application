"""Helpers used when an article is approved: email and API logging."""
import logging

import requests
from django.conf import settings
from django.core.mail import send_mass_mail
from django.db.models import Q

from .models import User

logger = logging.getLogger(__name__)


def get_subscriber_emails(article):
    """Return emails of readers subscribed to the article's source.

    Readers subscribed to the publisher or to the author both receive it.
    """
    match = Q(subscribed_journalists=article.author)
    if article.publisher_id:
        match |= Q(subscribed_publishers=article.publisher)
    readers = (
        User.objects.filter(role="reader")
        .exclude(email="")
        .filter(match)
        .distinct()
    )
    return sorted(set(readers.values_list("email", flat=True)))


def send_approval_emails(article):
    """Email the approved article to each subscriber; return the count."""
    recipients = get_subscriber_emails(article)
    if not recipients:
        return 0
    source = article.publisher.name if article.publisher else "Independent"
    subject = f"New article: {article.title}"
    body = (
        f"{article.title}\n"
        f"By {article.author.get_username()} ({source})\n\n"
        f"{article.content}\n"
    )
    messages = tuple(
        (subject, body, settings.DEFAULT_FROM_EMAIL, [email])
        for email in recipients
    )
    try:
        return send_mass_mail(messages, fail_silently=False)
    except OSError:
        logger.exception("Could not email subscribers of %s", article.pk)
        return 0


def build_approval_payload(article):
    """Return the JSON-serialisable data sent to /api/approved/."""
    return {
        "article_id": article.pk,
        "title": article.title,
        "content": article.content,
        "author": article.author.get_username(),
        "publisher": article.publisher.name if article.publisher else None,
        "approved_at": (
            article.approved_at.isoformat() if article.approved_at else None
        ),
    }


def post_to_approved_api(article):
    """POST the approved article to this project's own API.

    Returns True on success. Network errors are logged, never raised, so
    a failure here cannot break the approval itself.
    """
    try:
        response = requests.post(
            settings.APPROVED_API_URL,
            json=build_approval_payload(article),
            headers={"X-API-Key": settings.INTERNAL_API_KEY},
            timeout=settings.APPROVED_API_TIMEOUT,
        )
        response.raise_for_status()
    except requests.RequestException:
        logger.exception("Could not log approved article %s", article.pk)
        return False
    return True
