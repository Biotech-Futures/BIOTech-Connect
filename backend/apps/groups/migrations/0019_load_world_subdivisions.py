"""Seed state and equivalent region choices from country-region-data 4.1.0.

https://github.com/country-regions/country-region-data (MIT, see NOTICE).
The snapshot includes app country-name aliases, omits country-only placeholders,
and uses UK constituent countries and US states plus DC. Australia is seeded
separately in 0013 with the abbreviations used throughout the app.
"""
import json
from collections import defaultdict
from pathlib import Path

from django.db import migrations


def add_missing_subdivisions(apps, schema_editor):
    database = schema_editor.connection.alias
    countries = apps.get_model("groups", "Countries").objects.using(database)
    states = apps.get_model("groups", "CountryStates").objects.using(database)
    with Path(__file__).with_name("world_subdivisions_4_1_0.json").open(encoding="utf-8") as source:
        subdivisions = {name.casefold(): regions for name, regions in json.load(source).items()}
    subdivisions["usa"] = subdivisions["us"] = subdivisions["united states"]

    existing = defaultdict(set)
    for country_id, state_name in states.values_list("country_id", "state_name").iterator():
        existing[country_id].add(state_name.casefold())

    states.bulk_create(
        [
            states.model(country_id=country_id, state_name=region)
            for country_id, country_name in countries.values_list("id", "country_name")
            for region in subdivisions.get(country_name.strip().casefold(), ())
            if region.casefold() not in existing[country_id]
        ],
        ignore_conflicts=True,
        batch_size=500,
    )


class Migration(migrations.Migration):
    dependencies = [("groups", "0018_groups_archived_at")]

    operations = [
        # Keep the rows on rollback because users may already reference them.
        migrations.RunPython(add_missing_subdivisions, migrations.RunPython.noop),
    ]
