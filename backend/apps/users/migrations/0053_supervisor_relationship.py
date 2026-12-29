from django.db import migrations, models


def from_registrations(apps, schema_editor):
    """What each supervisor who registered themselves answered, latest last."""
    RegistrationSubmission = apps.get_model('users', 'RegistrationSubmission')
    SupervisorProfile = apps.get_model('users', 'SupervisorProfile')
    answers = dict(
        RegistrationSubmission.objects.filter(journey='supervisor')
        .order_by('created_at', 'pk').values_list('student_id', 'supervisor_mode')
    )
    for user_id, mode in answers.items():
        SupervisorProfile.objects.filter(user_id=user_id).update(
            relationship='parent' if mode == 'parent' else 'teacher',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0052_remove_user_gender'),
    ]

    operations = [
        migrations.AddField(
            model_name='supervisorprofile',
            name='relationship',
            field=models.CharField(blank=True, choices=[('teacher', 'Teacher'), ('parent', 'Parent')], default='', max_length=16),
        ),
        migrations.RunPython(from_registrations, migrations.RunPython.noop),
    ]
