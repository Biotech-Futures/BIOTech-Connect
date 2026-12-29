"""An admin looks back at an earlier challenge year's tasks, role tasks, group
plan, groups or people, which Start new year (Management > New Year) archived."""
import re

from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from apps.management.models import ChallengeYearMember
from apps.submissions.services import current_cohort
from apps.users.models import RegistrationSubmission, StudentProfile, User


def chosen_year(value) -> int | None:
    """A ``?year=``; None without one, for this year's."""
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{4}", value):
        raise ValidationError({"year": "Enter a year, like 2026."})
    return int(value)


def archived_in(model, year: int):
    """``model``'s rows Start new year archived from ``year``: not one deleted by hand."""
    return model.objects.filter(year=year, archived_at__isnull=False)


def past_years(model) -> list:
    """The earlier challenge years with any, newest first."""
    return list(
        model.objects.filter(archived_at__isnull=False, year__lt=current_cohort())
        .order_by("-year").values_list("year", flat=True).distinct()
    )


def in_group(*, past: bool = False, prefix: str = "") -> Q:
    """The memberships that count: those not left, or for an earlier challenge
    year's groups (``past``) those Start new year ended as it archived them,
    not ones who'd left before. ``prefix`` reaches them from a group."""
    if not past:
        return Q(**{f"{prefix}left_at__isnull": True})
    return Q(**{f"{prefix}left_at__gte": F("archived_at" if prefix else "group__archived_at")})


def then_in_group(year: int) -> Q:
    """The memberships of ``year``'s groups as that challenge year ended."""
    return in_group(past=True) & Q(group__year=year, group__archived_at__isnull=False)


def people_of(year: int) -> Q:
    """The accounts that were in an earlier challenge year, back since or not."""
    return Q(pk__in=ChallengeYearMember.objects.filter(year=year).values("user_id"))


def this_years_people() -> Q:
    """Every account but an earlier challenge year's that hasn't come back."""
    year = current_cohort()
    return (
        Q(is_active=True)
        | ~Q(pk__in=ChallengeYearMember.objects.values("user_id"))
        # Back this year, and deactivated since.
        | Q(pk__in=StudentProfile.objects.filter(challenge_year=year).values("user_id"))
        | Q(pk__in=RegistrationSubmission.objects.filter(window__year=year).values("student_id"))
    )


PAST_PERSON = (
    "This account is from an earlier challenge year, so it can't be changed until they register or are added again."
)


def past_people(user_ids) -> set:
    """Which of these accounts are an earlier challenge year's that hasn't
    come back: to look at only."""
    return set(User.objects.filter(pk__in=user_ids).exclude(this_years_people()).values_list("pk", flat=True))


def saved_details(year: int, user_ids) -> dict:
    """{user_id: their details as ``year`` ended}, for those kept."""
    return {
        user_id: details["user"]
        for user_id, details in ChallengeYearMember.objects.filter(
            year=year, user_id__in=user_ids,
        ).values_list("user_id", "details") if details.get("user")
    }


def past_account(email: str) -> User | None:
    """The account Add user brings back for ``email``: an earlier challenge
    year's student, mentor or supervisor, deactivated since."""
    user = User.objects.filter(
        email__iexact=email, account_status=User.AccountStatus.DEACTIVATED,
    ).order_by("pk").first()
    return user if user is not None and past_people([user.pk]) else None


def people_past_years() -> list:
    """The earlier challenge years with people noted, newest first."""
    return list(
        ChallengeYearMember.objects.order_by("-year").values_list("year", flat=True).distinct()
    )
