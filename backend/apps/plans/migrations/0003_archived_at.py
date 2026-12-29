from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('plans', '0002_remove_plantask_default_ordering'),
    ]

    operations = [
        migrations.AddField(
            model_name='planstage',
            name='archived_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='plantask',
            name='archived_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
