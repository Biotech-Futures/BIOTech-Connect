"""An admin looks back at an earlier challenge year's tasks or role tasks, which
Start new year (Management > New Year) archived."""
from apps.submissions.services import current_cohort


def archived_in(model, year: int):
    """``model``'s rows Start new year archived from ``year``: not one deleted by hand."""
    return model.objects.filter(year=year, archived_at__isnull=False)


def past_years(model) -> list:
    """The earlier challenge years with any, newest first."""
    return list(
        model.objects.filter(archived_at__isnull=False, year__lt=current_cohort())
        .order_by("-year").values_list("year", flat=True).distinct()
    )
