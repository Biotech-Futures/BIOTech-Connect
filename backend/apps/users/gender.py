"""Gender: asked of every student, mentor and supervisor, to report on who
takes part.

Someone registering themselves answers on the registration form; anyone
registered by someone else (a teammate, their supervisor, an admin or an
import) is never answered for, and is asked as they set their first password
(``needs_gender``). An answer is needed, and it can be not to say. Only admins
see it.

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


def gender_errors(data) -> dict:
    """What's missing or wrong with ``data``'s answer, by field."""
    gender = _text(data, "gender")
    if gender not in (*GENDERS, GENDER_OTHER):
        return {"gender": "Choose an answer."}
    if gender == GENDER_OTHER:
        term = _text(data, "genderOther")
        if not term:
            return {"genderOther": "Enter the term you use."}
        if len(term) > MAX_LENGTH:
            return {"genderOther": f"Keep this to {MAX_LENGTH} characters or fewer."}
    return {}


def needs_gender(user) -> bool:
    """A student, mentor or supervisor whose gender isn't on file. Never an
    admin or a support agent."""
    if user.gender or is_admin(user):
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
