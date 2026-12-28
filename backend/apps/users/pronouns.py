"""Pronouns: needed from every student, mentor and supervisor.

Someone registering themselves gives them on the registration form. A
supervisor or an admin registering a student may give theirs, if they know.
Anyone registered by someone else (a teammate, their supervisor, an admin or an
import) whose pronouns aren't on file is asked once they're signed in, from
their first password on, until they answer (``needs_pronouns``,
``MePronounsView``). An answer is needed, and it can be not to say.

Sent as ``pronouns`` with ``pronounsOther``, their own words when the choice is
to type them (``Other``: "I use a different term" on the page, as
frontend/src/utils/pronouns.ts lists it); what's saved is the choice, or their
own words.
"""
from __future__ import annotations

from rest_framework import serializers

from apps.common.rbac import is_admin, user_has_role
from apps.common.role_names import ROLE_MENTOR, ROLE_STUDENT, ROLE_SUPERVISOR

OTHER = "Other"
MAX_LENGTH = 100


def _text(data, field) -> str:
    value = data.get(field)
    return " ".join(value.split()) if isinstance(value, str) else ""


def pronouns_of(data) -> str:
    """``data``'s pronouns as they're saved; blank when not given."""
    pronouns = _text(data, "pronouns")
    return _text(data, "pronounsOther") if pronouns == OTHER else pronouns


def pronouns_errors(data) -> dict:
    """What's missing or wrong with ``data``'s pronouns, by field."""
    if not _text(data, "pronouns"):
        return {"pronouns": "Choose your pronouns."}
    pronouns = pronouns_of(data)
    if not pronouns:
        return {"pronounsOther": "Enter your pronouns."}
    if len(pronouns) > MAX_LENGTH:
        return {"pronounsOther": f"Keep this to {MAX_LENGTH} characters or fewer."}
    return {}


def needs_pronouns(user) -> bool:
    """A student, mentor or supervisor whose pronouns aren't on file. Never an
    admin or a support agent."""
    if user.pronouns or is_admin(user):
        return False
    return user_has_role(user, ROLE_STUDENT, ROLE_MENTOR, ROLE_SUPERVISOR)


def require_pronouns(user, data) -> list[str]:
    """Set the pronouns someone who's asked for them gives on ``user`` (not
    saved). The fields set, none when they aren't asked. Raises when they're
    missing."""
    if not needs_pronouns(user):
        return []
    errors = pronouns_errors(data)
    if errors:
        raise serializers.ValidationError({field: [message] for field, message in errors.items()})
    user.pronouns = pronouns_of(data)
    return ["pronouns"]
