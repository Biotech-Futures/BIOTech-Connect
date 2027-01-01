from django.db import migrations
from django.db.models.functions import Lower, Trim


def merge_new_south_wales(apps, schema_editor):
    database = schema_editor.connection.alias
    countries = apps.get_model("groups", "Countries").objects.using(database)
    states = apps.get_model("groups", "CountryStates").objects.using(database)
    users = apps.get_model("users", "User").objects.using(database)

    for country in countries.filter(country_name__iexact="Australia"):
        aliases = states.filter(country=country).alias(
            normalized_name=Lower(Trim("state_name")),
        ).filter(normalized_name__in=("nsw", "new south wales"))
        canonical = aliases.filter(state_name="NSW").first() or aliases.first()
        if canonical is None:
            continue
        if canonical.state_name != "NSW":
            canonical.state_name = "NSW"
            canonical.save(update_fields=["state_name"])

        duplicates = aliases.exclude(pk=canonical.pk)
        users.filter(state_id__in=duplicates.values("pk")).update(state_id=canonical.pk)
        duplicates.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("groups", "0019_load_world_subdivisions"),
        ("users", "0011_user_country"),
    ]

    operations = [
        # The previous label of a merged user cannot be reconstructed.
        migrations.RunPython(merge_new_south_wales, migrations.RunPython.noop),
    ]
