import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


def note_years_already_over(apps, schema_editor):
    """For a platform where Start new year was pressed before it noted who
    was in the year: everyone there by then, bar admins."""
    ChallengeYear = apps.get_model('management', 'ChallengeYear')
    Member = apps.get_model('management', 'ChallengeYearMember')
    User = apps.get_model('users', 'User')
    people = User.objects.filter(
        Q(studentprofile__isnull=False) | Q(mentorprofile__isnull=False) | Q(supervisorprofile__isnull=False),
        is_staff=False, is_superuser=False, adminscope__isnull=True,
    )
    for started in ChallengeYear.objects.order_by('year'):
        there = people.filter(date_joined__lt=started.started_at).exclude(pk__in=Member.objects.values('user_id'))
        Member.objects.bulk_create([
            Member(year=started.year - 1, user_id=pk) for pk in there.values_list('pk', flat=True).distinct()
        ])


class Migration(migrations.Migration):

    dependencies = [
        ('management', '0023_pages_visibility_default'),
        ('users', '0054_student_role_no_end'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ChallengeYearMember',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('year', models.PositiveSmallIntegerField()),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='challenge_years', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'challenge_year_member',
                'constraints': [models.UniqueConstraint(fields=('year', 'user'), name='challenge_year_member_once')],
            },
        ),
        migrations.RunPython(note_years_already_over, migrations.RunPython.noop),
    ]
