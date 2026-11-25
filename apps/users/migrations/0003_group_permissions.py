from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import migrations

GROUP_PERMISSIONS = {
    "landlord": [("listings", "add_listing"), ("listings", "change_listing"), ("listings", "delete_listing")],
    "tenant": [("bookings", "add_booking"), ("reviews", "add_review")],
}


def _permissions(apps, schema_editor, pairs):
    Permission = apps.get_model("auth", "Permission")
    for app_label, codename in pairs:
        yield Permission.objects.using(schema_editor.connection.alias).get(
            content_type__app_label=app_label, codename=codename)


def add_permissions(apps, schema_editor):
    for app_label in ("listings", "bookings", "reviews"):
        create_permissions(global_apps.get_app_config(app_label), verbosity=0, apps=apps,
                           using=schema_editor.connection.alias)
    Group = apps.get_model("auth", "Group")
    for group_name, pairs in GROUP_PERMISSIONS.items():
        group = Group.objects.using(schema_editor.connection.alias).get(name=group_name)
        group.permissions.add(*_permissions(apps, schema_editor, pairs))


def remove_permissions(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    for group_name, pairs in GROUP_PERMISSIONS.items():
        group = Group.objects.using(schema_editor.connection.alias).get(name=group_name)
        group.permissions.remove(*_permissions(apps, schema_editor, pairs))


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0002_create_groups"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("listings", "0002_listing"),
        ("bookings", "0001_initial"),
        ("reviews", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(add_permissions, remove_permissions),
    ]
