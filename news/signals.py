"""Signals: run email and API logging when an article is approved.

This project uses Option 1 (Django signals). ``pre_save`` remembers
whether the article was already approved, and ``post_save`` acts only on
the False -> True transition so editing an approved article never
re-sends emails.
"""
from django.db.models.signals import m2m_changed, post_save, pre_save
from django.dispatch import receiver

from .models import Article, Role, User
from .services import post_to_approved_api, send_approval_emails


@receiver(pre_save, sender=Article)
def remember_previous_approval(sender, instance, **kwargs):
    """Store whether the article was approved before this save."""
    instance._was_approved = (
        instance.pk is not None
        and Article.objects.filter(pk=instance.pk, approved=True).exists()
    )


@receiver(post_save, sender=Article)
def handle_article_approved(sender, instance, created, **kwargs):
    """Email subscribers and log to /api/approved/ on first approval."""
    just_approved = instance.approved and not instance._was_approved
    if just_approved:
        send_approval_emails(instance)
        post_to_approved_api(instance)


@receiver(m2m_changed, sender=User.subscribed_publishers.through)
@receiver(m2m_changed, sender=User.subscribed_journalists.through)
def block_subscriptions_for_non_readers(
    sender, instance, action, reverse, pk_set, **kwargs
):
    """Only readers may hold subscriptions."""
    if action != "pre_add":
        return
    if reverse:
        invalid = User.objects.filter(pk__in=pk_set).exclude(
            role=Role.READER
        )
        has_invalid = invalid.exists()
    else:
        has_invalid = instance.role != Role.READER
    if has_invalid:
        raise ValueError("Only users with the Reader role can subscribe.")
