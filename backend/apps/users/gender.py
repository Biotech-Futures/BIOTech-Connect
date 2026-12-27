"""Gender: asked of every student, mentor and supervisor, to report on who
takes part.

Someone registering themselves answers on the registration form. Anyone
registered by someone else (a teammate, their supervisor, an admin or an
import) is asked as they set their first password (``needs_gender``). Their
supervisor or an admin may answer for them on the form, if they know: the
student is still asked then, with that answer filled in, to keep or correct.
No one answers for a teammate. An answer is needed, and it can be not to say.
Only admins see it.

The choices are word for word the Australian Bureau of Statistics' standard
question's (Standard for Sex, Gender, Variations of Sex Characteristics and
Sexual Orientation Variables, 2020), so the numbers compare with other
Australian ones: don't reword them. To report as it does, count someone's own
term as Non-binary, and "Prefer not to answer" as Not stated. Sent as
``gender`` with ``genderOther``, their own term when the choice is to type it;
what's stored is the choice, or their own term.
"""
from __future__ import annotations

from rest_framework import serializers

from apps.common.rbac import is_admin, user_has_role
from apps.common.role_names import ROLE_MENTOR, ROLE_STUDENT, ROLE_SUPERVISOR

from .models import StudentProfile

# As frontend/src/utils/gender.ts lists them.
GENDERS = ("Man or male", "Woman or female", "Non-binary", "Prefer not to answer")
GENDER_OTHER = "I use a different term (please specify)"
MAX_LENGTH = 100


def _text(data, field) -> str:
    value = data.get(field)
    return " ".join(value.split()) if isinstance(value, str) else ""


def gender_of(data) -> str:
    """``data``'s gender as it's stored; blank when not given."""
    gender = _text(data, "gender")
    return _text(data, "genderOther") if gender == GENDER_OTHER else gender


def gender_errors(data, *, own=True) -> dict:
    """What's missing or wrong with ``data``'s answer, by field. Not their
    ``own``, but given by who registers them, it can be left out."""
    gender = _text(data, "gender")
    if not own and not gender:
        return {}
    if gender not in (*GENDERS, GENDER_OTHER):
        return {"gender": "Choose an answer."}
    if gender == GENDER_OTHER:
        term = _text(data, "genderOther")
        if not term:
            return {"genderOther": "Enter the term you use." if own else "Enter the term they use."}
        if len(term) > MAX_LENGTH:
            return {"genderOther": f"Keep this to {MAX_LENGTH} characters or fewer."}
    return {}


def _answered_for(user) -> bool:
    """Whether someone else may have given a student's gender, and the student
    hasn't seen it yet."""
    if user.has_usable_password():
        return False
    others = (StudentProfile.RegisteredBy.SUPERVISOR, StudentProfile.RegisteredBy.ADMIN)
    return StudentProfile.objects.filter(user=user, registered_by__in=others).exists()


def needs_gender(user) -> bool:
    """A student, mentor or supervisor whose gender isn't on file; or a
    student whose supervisor or an admin gave it, until they set a password.
    Never an admin or a support agent."""
    if is_admin(user) or (user.gender and not _answered_for(user)):
        return False
    return user_has_role(user, ROLE_STUDENT, ROLE_MENTOR, ROLE_SUPERVISOR)


def require_about_you(user, data) -> list[str]:
    """Set what someone who's asked their gender gives with their first
    password on ``user`` (not saved): it, and their pronouns if they gave them,
    as the registration form asks. The fields set, none when they aren't asked.
    Raises when their gender's missing."""
    if not needs_gender(user):
        return []
    errors = gender_errors(data)
    pronouns = _text(data, "pronouns")
    if pronouns == "Other":
        pronouns = _text(data, "pronounsOther")
        if not pronouns:
            errors["pronounsOther"] = "Enter your pronouns."
    if len(pronouns) > MAX_LENGTH:
        errors["pronounsOther"] = f"Keep this to {MAX_LENGTH} characters or fewer."
    if errors:
        raise serializers.ValidationError({field: [message] for field, message in errors.items()})
    user.gender = gender_of(data)
    # Left out, any an admin gave them stay.
    user.pronouns = pronouns or user.pronouns
    return ["gender", "pronouns"]
