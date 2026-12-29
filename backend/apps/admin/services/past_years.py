"""An admin looks back at an earlier challenge year's tasks, role tasks or group
plan, which Start new year (Management > New Year) archived."""
import re

from rest_framework.exceptions import ValidationError

from apps.submissions.services import current_cohort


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
