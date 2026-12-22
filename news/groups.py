"""Role groups and the permissions each group receives."""
from django.contrib.auth.models import Group, Permission

# Permission codenames per role (all belong to the "news" app).
ROLE_PERMISSIONS = {
    "reader": [
        "view_article",
        "view_newsletter",
    ],
    "editor": [
        "view_article",
        "change_article",
        "delete_article",
        "approve_article",
        "view_newsletter",
        "change_newsletter",
        "delete_newsletter",
    ],
    "journalist": [
        "view_article",
        "add_article",
        "change_article",
        "delete_article",
        "view_newsletter",
        "add_newsletter",
        "change_newsletter",
        "delete_newsletter",
    ],
}

GROUP_NAMES = {
    "reader": "Reader",
    "editor": "Editor",
    "journalist": "Journalist",
}


def get_role_group(role):
    """Return the group for a role, creating and filling it if needed."""
    group, _ = Group.objects.get_or_create(name=GROUP_NAMES[role])
    permissions = Permission.objects.filter(
        content_type__app_label="news",
        codename__in=ROLE_PERMISSIONS[role],
    )
    if group.permissions.count() != permissions.count():
        group.permissions.set(permissions)
    return group


def create_role_groups(**kwargs):
    """Create all role groups (used after migrations)."""
    for role in GROUP_NAMES:
        get_role_group(role)


def assign_role_group(user):
    """Put the user in the group for their role and no other role group."""
    wanted = get_role_group(user.role)
    other_groups = Group.objects.filter(
        name__in=GROUP_NAMES.values()
    ).exclude(pk=wanted.pk)
    user.groups.remove(*other_groups)
    user.groups.add(wanted)
