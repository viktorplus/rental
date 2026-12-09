"""Data migration: creates the role groups and the moderator group with their permissions."""

from collections.abc import Iterator
from typing import Any

from django.apps import apps as global_apps
from django.apps.registry import Apps
from django.contrib.auth.management import create_permissions
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

# The names and the permissions are written here instead of taken from the constants: a migration is a snapshot of
# history and does not change together with the code.
GROUP_PERMISSIONS = {
    "tenant": [("bookings", "add_booking"), ("reviews", "add_review")],
    "landlord": [("listings", "add_listing"), ("listings", "change_listing"), ("listings", "delete_listing")],
    "moderator": [("users", "verify_landlord"), ("users", "view_user"), ("listings", "view_listing"),
                  ("listings", "view_listingphoto"), ("listings", "delete_listingphoto"),
                  ("listings", "view_listingtranslation"), ("listings", "delete_listingtranslation"),
                  ("reviews", "view_review"), ("reviews", "delete_review")],
}
APPS = ("users", "listings", "bookings", "reviews")


def _permissions(apps: Apps, alias: str, pairs: list[tuple[str, str]]) -> Iterator[Any]:
    """Find the permissions by (app, codename) in the database the migration runs on."""
    Permission = apps.get_model("auth", "Permission")
    for app_label, codename in pairs:
        yield Permission.objects.using(alias).get(content_type__app_label=app_label, codename=codename)


def create_groups(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Create the permissions of the apps, then the groups with theirs; a rerun duplicates nothing."""
    alias = schema_editor.connection.alias
    # Permissions are normally created by the post_migrate signal, after all migrations; they are needed right now.
    for app_label in APPS:
        create_permissions(global_apps.get_app_config(app_label), verbosity=0, apps=apps, using=alias)
    Group = apps.get_model("auth", "Group")
    for name, pairs in GROUP_PERMISSIONS.items():
        group, _ = Group.objects.using(alias).get_or_create(name=name)
        group.permissions.add(*_permissions(apps, alias, pairs))


def delete_groups(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Roll the migration back: delete the groups."""
    apps.get_model("auth", "Group").objects.using(schema_editor.connection.alias).filter(
        name__in=GROUP_PERMISSIONS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("listings", "0001_initial"),
        ("bookings", "0001_initial"),
        ("reviews", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_groups, delete_groups),
    ]
