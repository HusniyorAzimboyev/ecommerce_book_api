from django.db import migrations


def create_group(apps, schema_editor):
    # Members are added to it in the admin. The name matches team.permissions.TEAM_GROUP.
    apps.get_model("auth", "Group").objects.get_or_create(name="Team")


class Migration(migrations.Migration):

    dependencies = [
        ("team", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [migrations.RunPython(create_group, migrations.RunPython.noop)]
