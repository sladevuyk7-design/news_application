"""Create demo users, a publisher and sample articles for testing."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from news.models import Article, Newsletter, Publisher, User

DEMO_PASSWORD = "DemoPass123!"


class Command(BaseCommand):
    """Usage: python manage.py seed_demo"""

    help = "Create demo editor, journalist and reader accounts and content."

    def handle(self, *args, **options):
        """Create the demo data (safe to run more than once)."""
        editor = self.make_user("demo_editor", "editor")
        journalist = self.make_user("demo_journalist", "journalist")
        freelancer = self.make_user("demo_freelancer", "journalist")
        reader = self.make_user("demo_reader", "reader")

        publisher, _ = Publisher.objects.get_or_create(
            name="City Chronicle",
            defaults={"description": "Local news for the city."},
        )
        publisher.editors.add(editor)
        publisher.journalists.add(journalist)

        # bulk_create skips signals: no email or API call during seeding.
        if not Article.objects.filter(
            title="Council approves new library"
        ).exists():
            Article.objects.bulk_create(
                [
                    Article(
                        title="Council approves new library",
                        content="The city council voted to build a library.",
                        author=journalist,
                        publisher=publisher,
                        approved=True,
                        approved_by=editor,
                        approved_at=timezone.now(),
                    )
                ]
            )
        approved = Article.objects.get(title="Council approves new library")
        Article.objects.get_or_create(
            title="Draft: Road works begin next week",
            defaults={
                "content": "Road works will start on Monday.",
                "author": journalist,
                "publisher": publisher,
            },
        )
        Article.objects.get_or_create(
            title="Independent report: local market",
            defaults={
                "content": "A freelance look at the weekend market.",
                "author": freelancer,
            },
        )
        newsletter, _ = Newsletter.objects.get_or_create(
            title="Weekly digest",
            defaults={
                "description": "The week's best stories.",
                "author": journalist,
            },
        )
        newsletter.articles.add(approved)
        reader.subscribed_publishers.add(publisher)
        self.stdout.write(
            self.style.SUCCESS(
                "Demo data ready. Usernames: demo_editor, demo_journalist, "
                f"demo_freelancer, demo_reader. Password: {DEMO_PASSWORD}"
            )
        )

    @staticmethod
    def make_user(username, role):
        """Get or create a demo user with the given role."""
        user, created = User.objects.get_or_create(
            username=username,
            defaults={"email": f"{username}@example.com", "role": role},
        )
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()
        return user
