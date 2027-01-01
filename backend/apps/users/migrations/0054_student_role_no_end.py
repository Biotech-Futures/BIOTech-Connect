from datetime import timedelta

from django.db import migrations
from django.db.models import Q
from django.utils import timezone


SIX_WEEKS = timedelta(weeks=6)


def remove_the_end(apps, schema_editor):
    """Registering gave a student their role for 6 weeks only. Give it back,
    with no end, to each student still one: their latest such role, unless
    they hold another now. A role an admin ended has another length."""
    RoleAssignmentHistory = apps.get_model('resources', 'RoleAssignmentHistory')
    StudentProfile = apps.get_model('users', 'StudentProfile')
    now = timezone.now()
    current = Q(valid_to__isnull=True) | Q(valid_to__gte=now)
    latest = {}
    for role in RoleAssignmentHistory.objects.filter(
        role__role_name__iexact='student', valid_to__isnull=False,
        user_id__in=StudentProfile.objects.values('user_id'),
    ).order_by('valid_from', 'pk'):
        # The first registration form started it a second later.
        if SIX_WEEKS - timedelta(seconds=2) <= role.valid_to - role.valid_from <= SIX_WEEKS:
            latest[role.user_id] = role.pk
    others = set(
        RoleAssignmentHistory.objects.filter(current, user_id__in=latest)
        .exclude(pk__in=latest.values()).values_list('user_id', flat=True)
    )
    RoleAssignmentHistory.objects.filter(
        pk__in=[pk for user_id, pk in latest.items() if user_id not in others],
    ).update(valid_to=None)


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0053_supervisor_relationship'),
        ('resources', '0017_add_resource_recording_url'),
    ]

    operations = [
        migrations.RunPython(remove_the_end, migrations.RunPython.noop),
    ]
