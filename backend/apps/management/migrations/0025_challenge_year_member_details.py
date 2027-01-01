import django.core.serializers.json
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('management', '0024_challenge_year_member'),
    ]

    operations = [
        migrations.AddField(
            model_name='challengeyearmember',
            name='details',
            field=models.JSONField(blank=True, default=dict, encoder=django.core.serializers.json.DjangoJSONEncoder),
        ),
    ]
