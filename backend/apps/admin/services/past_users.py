"""An earlier challenge year's people as they were when it ended: Admin >
Users > Past Years reads the details Start new year kept
(``ChallengeYearMember.details``), not the account's, which registering again
replaces. Only whether the account is on or has signed in is today's, and
their groups are that year's own (``apps.admin.services.group``).

An admin can correct what was kept (``update_past_user``): that year's copy
only, never the account or a later year's details."""
from typing import Any, Dict, List, Optional

from django.db import transaction

from apps.audit.services import log_audit_event
from apps.groups.models import GroupMembership
from apps.management.models import ChallengeYearMember
from apps.users.models import User
from apps.users.profile_images import photo_url

from .mentor import get_mentor_list
from .past_years import people_past_years, then_in_group
from .user import _natural_key, member_extras, update_user, user_rows


def details_now(user_ids, now) -> Dict[int, Dict[str, Any]]:
    """{user_id: what to keep of them}: their row on Admin > Users, their photo
    (its file stays while it's kept here), and a mentor's row on its Mentors tab."""
    photos = {
        pk: {"key": key, "type": content_type}
        for pk, key, content_type in User.objects.filter(pk__in=user_ids).values_list(
            "pk", "profile_image_key", "profile_image_content_type",
        )
    }
    mentors = {mentor["mentorId"]: mentor for mentor in get_mentor_list()}
    return {
        row["id"]: {
            "user": {**row, "profileImageUrl": None, "earlierChallengeYear": None, "asOf": now.isoformat()},
            "photo": photos[row["id"]],
            **({"mentor": mentors[row["id"]]} if row["id"] in mentors else {}),
        }
        for row in user_rows(list(user_ids))
    }


def _today(user) -> Dict[str, Any]:
    return {
        "isActive": user.is_active,
        "hasLoggedIn": user.last_login is not None,
        "lastLogin": user.last_login.isoformat() if user.last_login else None,
    }


def _rows(year: int, **which) -> List[Dict[str, Any]]:
    members = list(ChallengeYearMember.objects.filter(year=year, **which).select_related("user"))
    # Noted before details were kept: the account's own is all there is.
    missing = [member.user_id for member in members if not member.details.get("user")]
    live = {row["id"]: row for row in user_rows(missing, year)} if missing else {}
    groups = dict(
        GroupMembership.objects.filter(then_in_group(year), user_id__in=[member.user_id for member in members])
        .values_list("user_id", "group__group_name")
    )
    return [
        {
            **(member.details.get("user") or live[member.user_id]),
            **_today(member.user),
            "accountStatus": "active" if member.user.is_active else "deactivated",
            # Archived, so there's no group to act on.
            "groupId": None,
            "groupName": groups.get(member.user_id),
            "photo": member.details.get("photo") or {
                "key": member.user.profile_image_key, "type": member.user.profile_image_content_type,
            },
        }
        for member in members
    ]


def _shown(rows: List[Dict[str, Any]], year: int) -> List[Dict[str, Any]]:
    """Those on the page, with their photo, their groups then, and a
    supervisor's students then."""
    extras = member_extras([row["id"] for row in rows if row["role"] in ("mentor", "supervisor")], year)
    students: Dict[str, list] = {}
    emails = [row["email"] for row in rows if row["role"] == "supervisor"]
    for user_id, details in ChallengeYearMember.objects.filter(
        year=year, details__user__supervisorEmail__in=emails,
    ).order_by("user_id").values_list("user_id", "details"):
        student = details["user"]
        students.setdefault(student["supervisorEmail"], []).append({
            "id": user_id, "name": f"{student['firstName']} {student['lastName']}".strip(), "email": student["email"],
        })
    shown = []
    for row in rows:
        photo = row.pop("photo")
        groups = extras.get(row["id"], {}).get("groups", [])
        shown.append({
            **row,
            "profileImageUrl": photo_url(photo["key"], photo["type"]),
            "mentorGroups": groups if row["role"] == "mentor" else [],
            "supervisorGroups": groups if row["role"] == "supervisor" else [],
            "supervisees": students.get(row["email"], []) if row["role"] == "supervisor" else [],
        })
    return shown


def _text(value) -> str:
    return str(value or "").casefold()


def _country(row) -> str:
    return (row["country"] or {}).get("countryName") or ""


def _state(row) -> str:
    return (row["state"] or {}).get("stateName") or ""


SORTS = {
    "name": lambda row: "",
    "email": lambda row: _text(row["email"]),
    "role": lambda row: _text(row["role"]),
    "country": lambda row: _text(_country(row)),
    "state": lambda row: _text(_state(row)),
    "status": lambda row: row["isActive"],
    "school": lambda row: _text(row["schoolName"]),
    "yearLevel": lambda row: row["yearLevel"] or 0,
    "group": lambda row: _natural_key(row["groupName"] or ""),
    "createdAt": lambda row: row["createdAt"],
    "lastLogin": lambda row: row["lastLogin"] or "",
    "hasLoggedIn": lambda row: row["lastLogin"] or "",
}


def query_past_users(
    year: int, page: int = 1, limit: int = 10, search: Optional[str] = None, role: Optional[str] = None,
    state: Optional[str] = None, country: Optional[str] = None, active: Optional[bool] = None,
    in_group: Optional[str] = None, sort_by: str = "createdAt", sort_order: str = "desc",
) -> Dict[str, Any]:
    """``query_users`` for an earlier challenge year: searched, filtered and
    sorted by what their details were then."""
    term = _text(search).strip()

    def matches(row) -> bool:
        return (
            (not term or any(term in _text(value) for value in (
                f"{row['firstName']} {row['lastName']}", row["email"], row["groupName"], row["adminNotes"],
            )))
            and (not role or row["role"] == role)
            and (not country or _country(row) == country)
            and (not state or _state(row) == state)
            and (active is None or row["isActive"] == active)
            and (in_group not in ("yes", "no") or bool(row["groupName"]) == (in_group == "yes"))
        )

    rows = [row for row in _rows(year) if matches(row)]
    key = SORTS.get(sort_by, SORTS["createdAt"])
    rows.sort(key=lambda row: (key(row), _text(row["firstName"]), _text(row["lastName"]), row["id"]), reverse=sort_order == "desc")
    offset = (page - 1) * limit
    return {
        "msg": "Users retrieved successfully",
        "data": {
            "items": _shown(rows[offset:offset + limit], year),
            "total": len(rows),
            "page": page,
            "limit": limit,
            "hasMore": offset + limit < len(rows),
            "past_years": people_past_years(),
        },
    }


def query_past_user(user_id: int, year: int) -> Dict[str, Any]:
    """One of them, or None when they weren't in that year."""
    rows = _rows(year, user_id=user_id)
    if not rows:
        return {"msg": "User not found", "data": None}
    return {"msg": "User retrieved successfully", "data": _shown(rows, year)[0]}


# What a form's field changes in the row, when it isn't of the same name.
CHANGES = {
    "countryId": ("country", "state"),
    "stateId": ("state",),
    "stateName": ("state",),
    "supervisorSchoolName": ("schoolName",),
    "supervisorEmail": ("supervisorEmail", "supervisorName"),
    "consentGiven": ("joinPermissionReceived", "joinpermResponseId", "joinPermissionGrantedAt", "mediaConsent", "mediaConsentAt"),
}
# Today's, or not theirs to correct here.
NOT_KEPT = {
    "id", "role", "isAdmin", "isActive", "accountStatus", "hasLoggedIn", "lastLogin", "profileImageUrl", "groupId",
    "groupName", "mentorGroups", "supervisorGroups", "supervisees", "earlierChallengeYear", "createdAt", "invitedAt",
    "activatedAt", "policiesAgreedAt",
}


def update_past_user(user_id: int, year: int, input_data: Dict[str, Any], initiated_by=None) -> Dict[str, Any]:
    """Correct what was kept of someone in an earlier challenge year. The change
    is made to their account as editing it would be, so it's checked and
    worked out the same way, then undone there, and only the outcome kept in
    that year's copy: no email goes, and their account stays as it is."""
    member = ChallengeYearMember.objects.filter(year=year, user_id=user_id).first()
    if member is None:
        return {"msg": "User not found", "data": None}
    kept = dict(member.details.get("user") or user_rows([user_id], year)[0])
    given = {key: value for key, value in input_data.items() if key not in ("role", "active", "isActive")}
    after = None
    with transaction.atomic():
        before = user_rows([user_id])[0]
        result = {"data": True}
        # Another role since: checked as what they were then.
        if kept["role"] and before["role"] != kept["role"]:
            result = update_user(user_id, {"role": kept["role"]}, initiated_by=initiated_by, past_year=True)
            before = user_rows([user_id])[0]
        if result["data"]:
            result = update_user(user_id, given, initiated_by=initiated_by, past_year=True)
        if result["data"]:
            after = user_rows([user_id])[0]
        transaction.set_rollback(True)
    if after is None:
        return {"msg": result["msg"], "data": None}

    changed = {key for key in after if after[key] != before.get(key)} | {key for key in given if key in after}
    for key in given:
        changed.update(CHANGES.get(key, ()))
    changed = {key for key in changed - NOT_KEPT if key in after}
    was = {key: kept.get(key) for key in changed}
    kept.update({key: after[key] for key in changed})
    with transaction.atomic():
        member.details = {**member.details, "user": kept, **_mentor_too(member.details.get("mentor"), kept)}
        member.save(update_fields=["details"])
        if kept["role"] == "supervisor" and was.keys() & {"email", "firstName", "lastName"}:
            _rename_supervisor(year, was.get("email") or kept["email"], kept)
        log_audit_event(
            actor=initiated_by, entity_type="challenge_year_member", entity_id=member.pk, action="update",
            before_state=was, after_state={"year": year, "user_id": user_id, **{key: kept[key] for key in changed}},
        )
    return {"msg": "User updated successfully", "data": query_past_user(user_id, year)["data"]}


def _mentor_too(mentor: Optional[Dict[str, Any]], kept: Dict[str, Any]) -> Dict[str, Any]:
    """Their row on the Mentors tab, following a change to them."""
    if not mentor:
        return {}
    return {"mentor": {
        **mentor,
        "firstName": kept["firstName"], "lastName": kept["lastName"],
        "name": f"{kept['firstName']} {kept['lastName']}".strip(), "email": kept["email"],
        "institution": kept["mentorInstitution"], "countryName": _country(kept) or None,
        "maxGroupCount": kept["mentorMaxGroupCount"], "interests": kept["interests"],
    }}


def _rename_supervisor(year: int, old_email: str, kept: Dict[str, Any]) -> None:
    """That year's students name their supervisor: as corrected."""
    students = list(ChallengeYearMember.objects.filter(year=year, details__user__supervisorEmail=old_email))
    for student in students:
        student.details["user"].update(
            supervisorEmail=kept["email"], supervisorName=f"{kept['firstName']} {kept['lastName']}".strip(),
        )
    ChallengeYearMember.objects.bulk_update(students, ["details"])


def past_mentors(year: int) -> List[Dict[str, Any]]:
    """``get_mentor_list`` for an earlier challenge year, as each was then."""
    members = list(ChallengeYearMember.objects.filter(year=year).select_related("user").order_by("user_id"))
    counts = {
        user_id: len(extra["groups"])
        for user_id, extra in member_extras([m.user_id for m in members if m.details.get("mentor")], year).items()
    }
    kept = [
        {
            **member.details["mentor"], **_today(member.user), "currentAssignedCount": counts[member.user_id],
            "remainingCapacity": (member.details["mentor"]["maxGroupCount"] or 0) - counts[member.user_id],
        }
        for member in members if member.details.get("mentor")
    ]
    missing = {member.user_id for member in members if not member.details}
    if missing:
        kept += [mentor for mentor in get_mentor_list(year=year) if mentor["mentorId"] in missing]
    return sorted(kept, key=lambda mentor: mentor["mentorId"])
