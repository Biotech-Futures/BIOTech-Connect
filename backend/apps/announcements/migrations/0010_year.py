import apps.groups.models.groups
from django.db import migrations, models


# Everything there already is from the platform's first year.
FIRST_YEAR = 2026


class Migration(migrations.Migration):

    dependencies = [
        ('announcements', '0009_announcement_seen'),
        ('groups', '0007_groups_year'),
    ]

    operations = [
        # The database gets a plain value, as a group's year does (groups
        # 0007): the default reads tables that may not be made yet.
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.AddField(
                    model_name='announcement',
                    name='year',
                    field=models.PositiveSmallIntegerField(default=FIRST_YEAR),
                ),
            ],
            state_operations=[
                migrations.AddField(
                    model_name='announcement',
                    name='year',
                    field=models.PositiveSmallIntegerField(default=apps.groups.models.groups.default_group_year),
                ),
            ],
        ),
    ]
