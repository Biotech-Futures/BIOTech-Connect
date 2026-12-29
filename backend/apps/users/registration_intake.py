"""Atomic student intake and staff-managed individual late links."""
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone as dt_timezone
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache
from django.core.signing import BadSignature, Signer
from django.db import IntegrityError, transaction
from django.db.models import DateTimeField, ExpressionWrapper, F, Value
from django.db.models.functions import Greatest, Lower
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException, PermissionDenied, Throttled
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.audit.services import log_audit_event
from apps.common.rbac import is_admin, user_has_role
from apps.common.role_names import ROLE_STUDENT, ROLE_SUPERVISOR, get_role_by_name
from apps.common.storage import get_profile_image_storage
from apps.groups.models import (
    Countries, CountryStates, GroupAutoNameUnavailable, GroupCodeReservation, GroupCodeUnavailable,
    GroupInterest, GroupMembership, Groups,
)
from apps.groups.services import sync_supervisor_memberships_for_student
from apps.resources.models import RoleAssignmentHistory
from apps.submissions.services import current_cohort
from .models import (
    AreasOfInterest, KnownUniversity, RegistrationInvitation, RegistrationStudent, RegistrationSubmission, RegistrationWindow,
    StudentProfile, StudentSupervisor, SupervisorProfile, User, UserInterest,
)
from .profile_images import save_profile_image, validate_profile_image
from .pronouns import pronouns_errors, pronouns_of
from .registration_code import HEADER as CODE_HEADER, EmailCodeNeeded, closed_while_confirming, confirm_email, send_code
from .returning import restart_guardian_permission, returning_student
from .serializers import (
    GUARDIAN_TOGETHER, REGISTRATION_OVERRIDES, UNKNOWN_OVERRIDE, StrictBooleanField, UserRegisterBodySerializer,
    registration_warnings, stored_email_answers,
)


JOURNEY = "student_individual"
# A supervisor's (or an admin's) Register one student.
JOURNEY_ONE_STUDENT = "supervisor_individual"
GROUP_JOURNEYS = {"student_team", "supervisor_group"}
SUPERVISOR_JOURNEYS = {"supervisor_individual", "supervisor_group", "supervisor_csv"}
STUDENT_JOURNEYS = [JOURNEY, "student_team", *sorted(SUPERVISOR_JOURNEYS)]
MAX_CSV_ROWS = 1000
# A group's most students: a student group may start with one (its creator),
# the rest joining by its code.
GROUP_MAX_STUDENTS = 5
LEGACY_FIELDS = {
    "Title": "students.0.email", "FirstName": "students.0.firstName",
    "Surname": "students.0.lastName", "Country": "students.0.country",
    "Region": "students.0.state", "SchoolName": "students.0.school",
    "YearLevel": "students.0.yearLevel", "Areaofinterest": "students.0.interests",
    "GuardianEmail": "students.0.guardian.email",
    "GuardianName": "students.0.guardian.firstName",
    "GuardianSurname": "students.0.guardian.lastName",
    "SupervisorEmail": "supervisor.email", "SupervisorFirstName": "supervisor.firstName",
    "SupervisorSurname": "supervisor.lastName",
}


class RegistrationWarnings(serializers.ValidationError):
    default_code = "registration_warnings"

    def __init__(self, warnings):
        super().__init__("Please acknowledge the registration warnings before continuing.")
        self.extra = {"warnings": warnings}


class RegistrationConflict(APIException):
    status_code = 409
    default_code = "registration_conflict"
    default_detail = "Registration changed concurrently. Please retry the unchanged request."


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({key: "Unknown registration field." for key in sorted(unknown)})
        return super().to_internal_value(data)


class GuardianInput(StrictInput):
    firstName = serializers.CharField(max_length=255, allow_blank=True, default="")
    lastName = serializers.CharField(max_length=255, allow_blank=True, default="")
    email = serializers.EmailField(max_length=254, allow_blank=True, default="")
    phone = serializers.CharField(max_length=50, allow_blank=True, default="")
    relationship = serializers.ChoiceField(choices=["", "Parent", "Legal guardian", "Other"], default="")
    relationshipOther = serializers.CharField(max_length=255, allow_blank=True, default="")


class PhotoMetadataInput(StrictInput):
    name = serializers.CharField(max_length=255)
    type = serializers.CharField(max_length=100)
    size = serializers.IntegerField(min_value=0, max_value=5 * 1024 * 1024)


class StudentInput(StrictInput):
    firstName = serializers.CharField(max_length=255)
    lastName = serializers.CharField(max_length=255)
    email = serializers.EmailField(max_length=254)
    school = serializers.CharField(max_length=255, allow_blank=True, default="")
    yearLevel = serializers.ChoiceField(choices=["", "9", "10", "11", "12"], default="")
    country = serializers.CharField(max_length=255, allow_blank=True, default="")
    state = serializers.CharField(max_length=255, allow_blank=True, default="")
    interests = serializers.ListField(child=serializers.CharField(max_length=255), max_length=100, default=list)
    guardian = GuardianInput(default=dict)
    guardianDeferred = StrictBooleanField(default=False)
    # Needed from a student registering themselves; a supervisor or an admin may
    # give their student's (apps.users.pronouns).
    pronouns = serializers.CharField(max_length=100, allow_blank=True, default="")
    pronounsOther = serializers.CharField(max_length=100, allow_blank=True, default="")
    profilePhoto = PhotoMetadataInput(allow_null=True, default=None)
    groupingPreference = serializers.ChoiceField(choices=["", "school_only", "cross_school"], default="")
    overrides = serializers.DictField(child=StrictBooleanField(), default=dict)

    def validate_overrides(self, value):
        if set(value) - REGISTRATION_OVERRIDES:
            raise serializers.ValidationError(UNKNOWN_OVERRIDE)
        return value

    def validate(self, data):
        errors = {}
        partial = self.context.get("partial_peer") and not any(
            data[field] for field in ("school", "yearLevel", "country")
        )
        if not partial:
            for field in ("school", "yearLevel", "country"):
                if not data[field]:
                    errors[field] = "This field is required."
        # A student's own interests are optional, a group member's too (apart
        # from the group's shared ones).
        if self.context.get("interests_needed") and not data["interests"]:
            errors["interests"] = "Choose at least one group interest."
        optional_guardian = self.context.get("guardian_optional", False)
        if data["guardianDeferred"] and not optional_guardian:
            errors["guardianDeferred"] = "A student registering themselves must provide guardian contact."
        given = [field for field in ("firstName", "lastName", "email") if data["guardian"].get(field)]
        if data["guardianDeferred"] and given and len(given) < 3:
            for field in {"firstName", "lastName", "email"} - set(given):
                errors[f"guardian.{field}"] = GUARDIAN_TOGETHER
        elif data["guardianDeferred"] and any(data["guardian"].values()):
            errors["guardianDeferred"] = "Clear guardian details or turn off deferral."
        if not self.context.get("legacy"):
            guardian = data["guardian"]
            if not (optional_guardian and data["guardianDeferred"]):
                # A guardian is their name and email; a relationship is optional.
                for field in ("firstName", "lastName", "email"):
                    if not guardian.get(field):
                        errors[f"guardian.{field}"] = "This field is required."
                if guardian.get("relationship") == "Other" and not guardian.get("relationshipOther"):
                    errors["guardian.relationshipOther"] = "Enter the guardian's relationship."
            if data["country"].casefold() == "australia" and not data["state"]:
                errors["state"] = "Choose your state or territory."
        if self.context.get("registrant") or data["pronouns"]:
            errors.update(pronouns_errors(data))
        if errors:
            raise serializers.ValidationError(errors)
        data["email"] = data["email"].lower()
        return data


class SupervisorInput(StrictInput):
    """A student's nominated supervisor (a teacher or school supervisor): their
    name and email."""

    firstName = serializers.CharField(max_length=255)
    lastName = serializers.CharField(max_length=255)
    email = serializers.EmailField(max_length=254)


class SourceInput(StrictInput):
    method = serializers.ChoiceField(choices=STUDENT_JOURNEYS)
    fileName = serializers.CharField(max_length=255, required=False)
    rowNumbers = serializers.ListField(
        child=serializers.IntegerField(min_value=2), max_length=MAX_CSV_ROWS, required=False,
    )


class GroupInput(StrictInput):
    # The group's shared interests (none when joining one: it has its own).
    interests = serializers.ListField(
        child=serializers.CharField(max_length=255), max_length=100, default=list,
    )
    # A student group's held code (RegistrationGroupCodeView), for the group to take.
    codeToken = serializers.CharField(max_length=128, required=False, allow_blank=True)
    # The code of a registered group a student is joining instead of creating one.
    joinCode = serializers.CharField(max_length=12, required=False, allow_blank=True)
    # Register one student: one of their supervisor's groups to put them in.
    groupId = serializers.IntegerField(min_value=1, required=False)


class SheetGroupInput(StrictInput):
    """A group in a spreadsheet: the students whose rows have the same Group."""

    # As the supervisor typed it, to name it in an error: it gets a BTF name.
    label = serializers.CharField(max_length=255)
    # Its students' places in the registration.
    students = serializers.ListField(child=serializers.IntegerField(min_value=0), max_length=MAX_CSV_ROWS)
    # Its Area(s) of Interest, which every student in it gets.
    interests = serializers.ListField(child=serializers.CharField(max_length=255), max_length=100)


class PayloadInput(StrictInput):
    students = serializers.ListField(
        child=serializers.DictField(), min_length=1, max_length=MAX_CSV_ROWS,
    )
    source = SourceInput()
    supervisor = SupervisorInput(required=False)
    # An admin's students' supervisor (Management > Registration): an existing
    # supervisor, by their email.
    supervisorEmail = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    group = GroupInput(required=False)
    # Upload student details: the groups its rows make, if any.
    groups = SheetGroupInput(many=True, required=False)


def sheet_group_errors(groups, count) -> dict:
    """What's wrong with a spreadsheet's groups: each has 2 to 5 of its
    ``count`` students, none of them in another, and an area of interest."""
    errors, placed = {}, set()
    for index, group in enumerate(groups):
        where, members = f"payload.groups.{index}", group["students"]
        if len(set(members)) != len(members) or any(place >= count for place in members):
            errors[f"{where}.students"] = f"{group['label']} has a student who isn't in this registration."
        elif placed & set(members):
            errors[f"{where}.students"] = f"A student in {group['label']} is in another group too."
        elif not 2 <= len(members) <= GROUP_MAX_STUDENTS:
            errors[f"{where}.students"] = (
                f"{group['label']} has {len(members)} student{'' if len(members) == 1 else 's'}. "
                f"A group needs 2 to {GROUP_MAX_STUDENTS}."
            )
        if not any(name.strip() for name in group["interests"]):
            errors[f"{where}.interests"] = f"Enter Group's Area(s) of Interest for {group['label']}."
        placed |= set(members)
    return errors


class IntakeInput(StrictInput):
    journey = serializers.ChoiceField(choices=STUDENT_JOURNEYS)
    payload = PayloadInput()
    # The BIOTech Futures policies, ticked on the form's last step: needed.
    policiesAgreed = serializers.BooleanField(required=False, default=False)

    def validate(self, data):
        journey, payload = data["journey"], data["payload"]
        errors = {}
        count = len(payload["students"])
        if journey != JOURNEY_ONE_STUDENT and (payload.get("group") or {}).get("groupId"):
            errors["payload.group.groupId"] = "Only Register one student assigns a student to a group."
        if payload.get("groups"):
            if journey == "supervisor_csv":
                errors.update(sheet_group_errors(payload["groups"], count))
            else:
                errors["payload.groups"] = "Only a spreadsheet registers several groups."
        if journey in GROUP_JOURNEYS:
            group = payload.get("group") or {}
            joining = bool(group.get("joinCode"))
            if joining and journey != "student_team":
                errors["payload.group.joinCode"] = "Only a student can join a group by its code."
            elif joining:
                if count != 1:
                    errors["payload.students"] = "Joining a group registers only you."
            # A student's group may start with just them; a supervisor's has two or more.
            elif not (1 if journey == "student_team" else 2) <= count <= GROUP_MAX_STUDENTS:
                errors["payload.students"] = (
                    "A group can have up to five students." if journey == "student_team"
                    else "A group must contain two to five students."
                )
            # Shared interests are optional here: a student group's are sent as
            # each member's own (its creator's are needed, below). Register a
            # student group asks for them on its page.
        else:
            if "group" in payload and not (journey == JOURNEY_ONE_STUDENT and payload["group"].get("groupId")):
                errors["payload.group"] = "This journey does not create a group."
            if journey != "supervisor_csv" and count != 1:
                errors["payload.students"] = "This journey registers one student."
        source = payload["source"]
        if source["method"] != journey:
            errors["payload.source.method"] = "Source method must match the journey."
        if journey == "supervisor_csv":
            rows = source.get("rowNumbers", [])
            if not source.get("fileName") or len(rows) != count or rows != sorted(set(rows)):
                errors["payload.source.rowNumbers"] = "Provide the filename and one unique ordered CSV row number per student."
        elif set(source) - {"method"}:
            errors["payload.source"] = "CSV metadata is only accepted for CSV intake."
        # A student registering themselves must nominate a supervisor unless
        # joining a group that already has one recorded. Legacy submissions
        # and email address checks intentionally do not require the details.
        joining = bool((payload.get("group") or {}).get("joinCode"))
        if (
            journey in ("student_individual", "student_team")
            and not joining
            and not self.context.get("legacy")
            and not self.context.get("addresses_only")
            and "supervisor" not in payload
            and not self.context.get("email_precheck")
        ):
            errors["payload.supervisor.firstName"] = "Enter the supervisor first name."
            errors["payload.supervisor.lastName"] = "Enter the supervisor last name."
            errors["payload.supervisor.email"] = "Enter the supervisor email."
        # A supervisor is their own students'; an admin chooses one (register).
        if journey in SUPERVISOR_JOURNEYS and "supervisor" in payload:
            errors["payload.supervisor"] = "Supervisor identity comes from the authenticated session."
        if journey not in SUPERVISOR_JOURNEYS and payload.get("supervisorEmail"):
            errors["payload.supervisorEmail"] = "Only an admin registering students chooses their supervisor."
        students = []
        emails = {}
        for index, raw in enumerate(payload["students"]):
            parser = StudentInput(data=raw, context={
                **self.context,
                "partial_peer": journey == "student_team" and index > 0,
                # The one filling in the form, registering themselves.
                "registrant": (
                    not self.context.get("legacy") and journey not in SUPERVISOR_JOURNEYS and index == 0
                ),
                # Making a group: its interests are theirs, unless sent as the group's.
                "interests_needed": (
                    not self.context.get("legacy") and journey == "student_team" and index == 0
                    and not joining and not (payload.get("group") or {}).get("interests")
                ),
                "guardian_optional": journey in SUPERVISOR_JOURNEYS or (journey == "student_team" and index > 0),
                "group": journey in GROUP_JOURNEYS,
            })
            if not parser.is_valid():
                errors.update(error_fields(parser.errors, f"payload.students.{index}"))
                continue
            student = parser.validated_data
            students.append(student)
            email = student["email"]
            if email in emails:
                for duplicate in (emails[email], index):
                    errors[f"payload.students.{duplicate}.email"] = "A student email appears more than once."
            emails[email] = index
        if errors:
            raise serializers.ValidationError(errors)
        for index, student in enumerate(students):
            if student["guardian"].get("email", "").lower() in emails:
                errors[f"payload.students.{index}.guardian.email"] = "A registered student cannot be listed as a guardian."
        if errors:
            raise serializers.ValidationError(errors)
        payload["students"] = students
        return data


class WindowInput(serializers.ModelSerializer):
    # Who last saved the dates, and when: "Set by Sam Lee on ...".
    set_by = serializers.SerializerMethodField()

    class Meta:
        model = RegistrationWindow
        # ``closed_until_set``: a year Start new year began, closed until its start is set.
        fields = ["year", "opens_at", "closes_at", "updated_at", "set_by", "closed_until_set"]
        read_only_fields = ["updated_at", "closed_until_set"]

    def get_set_by(self, window):
        from apps.management.services.send_guard import person_name

        return person_name(window.updated_by) if window.updated_by else ""

    def validate(self, data):
        if data.get("year", self.instance.year) != self.instance.year:
            raise serializers.ValidationError({"year": "Manage the current registration year."})
        opens = data.get("opens_at", self.instance.opens_at)
        closes = data.get("closes_at", self.instance.closes_at)
        if opens and closes and opens >= closes:
            raise serializers.ValidationError({"closes_at": "Closing must be after opening."})
        # Opening before the challenge starts, closing before submissions close.
        from apps.management.services.date_order import registration_problems

        problems = registration_problems(opens, closes, self.instance.year)
        if problems:
            raise serializers.ValidationError(problems)
        return data


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def invitation_signer():
    return Signer(salt="registration-invitation", fallback_keys=[])


def invitation_token(invitation):
    value = f"{invitation.nonce}:{invitation.window_id}:{invitation.journey}"
    return invitation_signer().sign(value)


def _registered_email(invitation) -> str:
    """The email of the student who registered with a late link; "" until used."""
    try:
        return invitation.registrationsubmission.student.email
    except RegistrationSubmission.DoesNotExist:
        return ""


def invitation_payload(invitation, now):
    token = invitation_token(invitation)
    recoverable = hmac.compare_digest(token_hash(token), invitation.token_hash)
    return {
        "id": invitation.pk, "journey": invitation.journey,
        "email": _registered_email(invitation),
        "created_at": invitation.created_at, "expires_at": invitation.expires_at,
        "revoked_at": invitation.revoked_at, "used_at": invitation.used_at,
        "status": invitation.status_at(now) if recoverable else "signing_key_changed",
        "token": token if recoverable else None,
        "url": f"{settings.FRONTEND_BASE_URL.rstrip('/')}/#/register?invite={quote(token, safe='')}" if recoverable else None,
    }


def receipt(submission):
    return {
        "reference_code": str(submission.reference), "journey": submission.journey,
        "student_count": submission.student_count, "created_at": submission.created_at.isoformat(),
        # A student group's code, to save and share.
        **({"group_code": submission.group.code} if submission.group_id and submission.group.code else {}),
    }


def error_fields(error, prefix=""):
    result = {}
    if isinstance(error, dict):
        for field, value in error.items():
            path = f"{prefix}.{field}" if prefix else str(field)
            result.update(error_fields(value, path))
    elif isinstance(error, list) and error and isinstance(error[0], dict):
        for index, value in enumerate(error):
            result.update(error_fields(value, f"{prefix}.{index}"))
    else:
        result[prefix] = error if isinstance(error, list) else [error]
    return result


def legacy_request(body):
    if not isinstance(body, dict):
        raise serializers.ValidationError({"body": "Provide the registration body."})
    unknown = set(body) - set(UserRegisterBodySerializer().fields)
    if unknown:
        raise serializers.ValidationError({key: "Unknown registration field." for key in sorted(unknown)})
    return {
        "journey": JOURNEY,
        "payload": {
            "students": [{
                "email": body.get("Title", ""), "firstName": body.get("FirstName", ""),
                "lastName": body.get("Surname", ""), "country": body.get("Country", ""),
                "state": body.get("Region", ""), "school": body.get("SchoolName", ""),
                "yearLevel": body.get("YearLevel", ""),
                "interests": [body["Areaofinterest"]] if body.get("Areaofinterest") else [],
                "guardian": {
                    "email": body.get("GuardianEmail", ""), "firstName": body.get("GuardianName", ""),
                    "lastName": body.get("GuardianSurname", ""),
                },
                "overrides": {key: body[key] for key in REGISTRATION_OVERRIDES if key in body},
            }],
            "source": {"method": JOURNEY},
            # Preserve supplied details; intake rejects a missing supervisor.
            **({"supervisor": {
                "email": body.get("SupervisorEmail", ""), "firstName": body.get("SupervisorFirstName", ""),
                "lastName": body.get("SupervisorSurname", ""),
            }} if any(body.get(key) for key in ("SupervisorEmail", "SupervisorFirstName", "SupervisorSurname")) else {}),
        },
    }


def validation_body(student, supervisor, *, registered_by="self", group_interests=()):
    guardian = student["guardian"]
    return {
        "Title": student["email"], "FirstName": student["firstName"], "Surname": student["lastName"],
        "Country": student["country"], "Region": student["state"],
        "SchoolName": student["school"], "YearLevel": student["yearLevel"],
        "Areaofinterest": next(iter(student["interests"] or group_interests), ""),
        "GuardianEmail": guardian.get("email", ""), "GuardianName": guardian.get("firstName", ""),
        "GuardianSurname": guardian.get("lastName", ""),
        "SupervisorEmail": supervisor["email"], "SupervisorFirstName": supervisor["firstName"],
        "SupervisorSurname": supervisor["lastName"], "RegisteredBy": registered_by,
        **student["overrides"],
    }


def check_previous(key, digest):
    previous = RegistrationSubmission.objects.filter(idempotency_key=key).first()
    if previous is not None and not hmac.compare_digest(previous.request_digest, digest):
        raise RegistrationConflict("Use a new Idempotency-Key for changed registration details or identity.")
    return previous


def limit_submissions(request) -> None:
    """At most so many registrations sent from one connection in 15 minutes.
    One sent again with its email's code (``registration_code``) is counted
    apart, so confirming an address isn't a second registration."""
    from apps.services.views import _bump_window, _window_retry_after

    from .views import REGISTRATION_PER_IP_LIMIT, REGISTRATION_WINDOW_SECONDS, _client_ip

    kind = "registration_confirm_ip" if request.headers.get(CODE_HEADER) else "registration_ip"
    key = f"{kind}:{_client_ip(request)}"
    if cache.get(key, 0) >= REGISTRATION_PER_IP_LIMIT:
        raise Throttled(wait=_window_retry_after(key, REGISTRATION_WINDOW_SECONDS))
    _bump_window(key, REGISTRATION_WINDOW_SECONDS)


def current_window(*, lock=False):
    """The challenge year's registration window, made the first time it's needed."""
    window, _ = RegistrationWindow.objects.get_or_create(year=current_cohort())
    if lock:
        window = RegistrationWindow.objects.select_for_update().get(pk=window.pk)
    return window


def registration_end(window):
    """When this year's registration ends: its closing date, or with none set,
    the end of its year (when the next year's registration begins)."""
    return window.closes_at or datetime(window.year + 1, 1, 1, tzinfo=dt_timezone.utc)


def codes_held_until(window):
    """Until when a code held for a student group lasts: until the challenge
    starts (Management > Challenge Start), or until registration ends if
    that's later or no start is set. 4 months at least (``hold_new``)."""
    from apps.management.models import ChallengeStart

    ends = registration_end(window)
    starts_at = ChallengeStart.objects.filter(year=window.year).values_list("starts_at", flat=True).first()
    return max(starts_at, ends) if starts_at else ends


def move_held_codes(window) -> None:
    """Codes held for student groups move with the dates they last until, once
    either's changed: 4 months from being held at least."""
    GroupCodeReservation.objects.filter(expires_at__gt=timezone.now()).update(
        expires_at=Greatest(
            Value(codes_held_until(window), output_field=DateTimeField()),
            ExpressionWrapper(F("created_at") + GroupCodeReservation.HOLD, output_field=DateTimeField()),
        ),
    )


def registers_after_close(user) -> bool:
    """Whether ``user`` can register students while registration is closed by
    its dates: an admin, or a supervisor an admin has let (Management >
    Late Registration > Supervisors After Close)."""
    if not getattr(user, "is_authenticated", False):
        return False
    if is_admin(user):
        return True
    return SupervisorProfile.objects.filter(user=user, register_after_close=True).exists()


def valid_invitation(token, window, now, *, journey=JOURNEY):
    if not token:
        return None
    if journey != JOURNEY:
        raise serializers.ValidationError({"detail": "Late links permit only individual student registration."})
    message = {"detail": "This registration link is invalid, expired, revoked or already used."}
    if len(token) > 256:
        raise serializers.ValidationError(message)
    try:
        invitation_signer().unsign(token)
    except BadSignature:
        raise serializers.ValidationError(message)
    invitation = RegistrationInvitation.objects.select_for_update().filter(
        token_hash=token_hash(token), window=window, journey=JOURNEY,
        revoked_at__isnull=True, used_at__isnull=True, expires_at__gt=now,
    ).first()
    if invitation is None:
        raise serializers.ValidationError(message)
    return invitation


def resolve_location(student):
    country, _ = Countries.objects.get_or_create(
        country_name__iexact=student["country"], defaults={"country_name": student["country"]},
    )
    state = None
    region = student["state"]
    if region and region.casefold() != country.country_name.casefold():
        state, _ = CountryStates.objects.get_or_create(
            country=country, state_name__iexact=region, defaults={"state_name": region},
        )
    return country, state


class SubmissionLookups:
    """What every student in one submission shares, read once for it rather
    than once a student, so a thousand-row CSV doesn't repeat each read a
    thousand times: the student role, the challenge year, the supervisor named,
    and each place and area of interest by its spelling."""

    def __init__(self):
        self.role = get_role_by_name(ROLE_STUDENT)
        self.challenge_year = current_cohort()
        self._supervisors, self._places, self._interests = {}, {}, {}

    def supervisor(self, email):
        # Nomination is not a supervisor invitation or a role grant. Only link an
        # already-provisioned profile; preserve all existing account details.
        if email not in self._supervisors:
            self._supervisors[email] = (
                SupervisorProfile.objects.filter(user__email__iexact=email).first() if email else None
            )
        return self._supervisors[email]

    def place(self, student):
        key = (student["country"], student["state"])
        if key not in self._places:
            self._places[key] = resolve_location(student) if student["country"] else (None, None)
        return self._places[key]

    def interest(self, description):
        if description not in self._interests:
            self._interests[description], _ = AreasOfInterest.objects.get_or_create(
                interest_desc__iexact=description, defaults={"interest_desc": description},
            )
        return self._interests[description]


def save_student(student, supervisor, now, *, registered_by, lookups=None):
    lookups = lookups or SubmissionLookups()
    country, state = lookups.place(student)
    pronouns = pronouns_of(student)
    # A student back for a later year gets their account back, with this
    # form's details (apps.users.returning); anyone else gets a new one.
    user = returning_student(student["email"])
    returning = user is not None
    if returning:
        user.first_name, user.last_name = student["firstName"], student["lastName"]
        user.country, user.state = country, state
        # Their own pronouns stay over ones someone else gives.
        own = registered_by == StudentProfile.RegisteredBy.SELF
        user.pronouns = (pronouns or user.pronouns) if own else (user.pronouns or pronouns)
        user.activate(save=False)
        user.save()
    else:
        # Active as soon as they're registered: a student is never Pending.
        user = User.objects.create_user(
            email=student["email"], first_name=student["firstName"], last_name=student["lastName"],
            country=country, state=state, pronouns=pronouns,
            account_status=User.AccountStatus.ACTIVE, is_active=True, activated_at=now,
        )
    # The student role, unless they still hold it. It has no end date, as a
    # mentor's and a supervisor's hasn't: Start new year deactivates them.
    if not (returning and user_has_role(user, ROLE_STUDENT)):
        RoleAssignmentHistory.objects.create(user=user, role=lookups.role, valid_from=now, valid_to=None)
    sup = lookups.supervisor(supervisor["email"])
    guardian = student["guardian"]
    has_guardian = all(guardian.get(field) for field in ("firstName", "lastName", "email"))
    details = {
        "supervisor": sup, "school_name": student["school"], "year_lvl": student["yearLevel"],
        "pg_first_name": guardian.get("firstName", ""), "pg_last_name": guardian.get("lastName", ""),
        "pg_email": guardian.get("email", "").lower() or None, "parent_guardian_flag": has_guardian,
        "has_join_permission": False, "joinperm_responseID": None,
        "registered_by": registered_by,
    }
    if returning:
        # This year's details, and their guardian gives permission again.
        profile = StudentProfile.objects.get(user=user)
        for field, value in details.items():
            setattr(profile, field, value)
        profile.challenge_year = lookups.challenge_year
        profile.supervisor_edited_at = None
        restart_guardian_permission(profile, now)
        profile.save()
        # This form's interests replace last year's.
        UserInterest.objects.filter(user=user).delete()
    else:
        profile = StudentProfile.objects.create(user=user, challenge_year=lookups.challenge_year, **details)
    if sup:
        # A nominated supervisor is the student's teacher or school supervisor:
        # maybe already from last year for a returning student, never for a new one.
        relationship = {"relationship_type": StudentSupervisor.RelationshipTypeChoices.TEACHER}
        if returning:
            StudentSupervisor.objects.get_or_create(student_user=profile, supervisor_user=sup, defaults=relationship)
        else:
            StudentSupervisor.objects.create(student_user=profile, supervisor_user=sup, **relationship)
    # Each interest once, though two spellings may name the same one. The
    # student has none yet (a returning student's were just cleared), so all
    # are added together.
    interests = {}
    for description in dict.fromkeys(student["interests"]):
        interest = lookups.interest(description)
        interests.setdefault(interest.pk, interest)
    UserInterest.objects.bulk_create([UserInterest(user=user, interest=interest) for interest in interests.values()])
    return user


def create_nominated_supervisor(supervisor, student) -> User | None:
    """The supervisor a student names, when their email has no account: an
    active account with the supervisor role and a profile at the student's
    school, in the student's country and state, as an admin's student import
    creates one. They sign in with their email the first time, and set a
    password then. An existing supervisor is only linked (``save_student``),
    unchanged; any other account's email was refused before this. The
    supervisor created, if one was."""
    from apps.admin.services.user import _resolve_supervisor_id

    email = (supervisor.get("email") or "").strip()
    if not email or User.objects.filter(email__iexact=email).exists():
        return None
    country, state = resolve_location(student) if student["country"] else (None, None)
    created = _resolve_supervisor_id(
        email, supervisor.get("firstName"), supervisor.get("lastName"), school_name=student["school"],
        country_id=getattr(country, "pk", None), state_id=getattr(state, "pk", None),
    )
    return User.objects.get(pk=created) if created else None


def registering_as_admin(user) -> bool:
    """An admin registering students who must select their supervisor."""
    return (
        getattr(user, "is_authenticated", False)
        and (is_admin(user) or user.is_staff or user.is_superuser)
        and not SupervisorProfile.objects.filter(user=user).exists()
    )


def authenticated_supervisor(request):
    """Resolve the registering supervisor, or an admin awaiting a selection."""
    user = request.user
    if (
        not user.is_authenticated or user.account_status in User.INACTIVE_LOGIN_STATUSES
        or not (user_has_role(user, ROLE_SUPERVISOR) or is_admin(user) or user.is_staff or user.is_superuser)
    ):
        raise PermissionDenied("An authenticated current supervisor is required.")
    if registering_as_admin(user):
        return {"firstName": "", "lastName": "", "email": "", "school": "", "admin": True}
    profile = SupervisorProfile.objects.filter(user=user).first()
    if profile is None:
        raise PermissionDenied("An existing supervisor profile is required.")
    return {
        "firstName": user.first_name, "lastName": user.last_name,
        "email": user.email, "school": profile.school_name,
    }


def registration_field(field, index):
    return LEGACY_FIELDS.get(field, field).replace("students.0.", f"students.{index}.")


def participant_details(student):
    guardian = student["guardian"]
    return {
        "guardian_phone": guardian.get("phone", ""),
        "guardian_relationship": guardian.get("relationshipOther") or guardian.get("relationship", ""),
        "grouping_preference": student["groupingPreference"],
    }


def group_supervisor(group):
    """Use an assigned supervisor, or the group's original nomination."""
    member = GroupMembership.objects.filter(
        group=group, membership_role=GroupMembership.MembershipRoleChoices.SUPERVISOR, left_at__isnull=True,
        user__supervisorprofile__isnull=False,
    ).select_related("user").order_by("-pk").first()
    if member:
        return {
            "firstName": member.user.first_name, "lastName": member.user.last_name,
            "email": member.user.email,
        }
    submission = RegistrationSubmission.objects.filter(group=group).order_by("created_at", "pk").first()
    details = submission.supervisor_details if submission else {}
    if all(details.get(field, "").strip() for field in ("firstName", "lastName", "email")):
        return details
    raise serializers.ValidationError({
        "group.joinCode": "This group has no supervisor on record. Contact BIOTech Support.",
    })


def joinable_group(code, joining):
    """The registered group with this code, locked, if it has room for
    ``joining`` more students."""
    group = Groups.objects.select_for_update().filter(code=code, deleted_at__isnull=True).first()
    if group is None:
        raise serializers.ValidationError({"group.joinCode": ["No group has this code. Check it with your group."]})
    if student_count(group) + joining > GROUP_MAX_STUDENTS:
        raise serializers.ValidationError({"group.joinCode": ["This group already has 5 members."]})
    return group


def interests_of_groups(groups) -> dict[int, list[str]]:
    """Each group's Area(s) of Interest, by its id: its shared ones (a
    supervisor's group), else those of the student who made it, who chose
    them for every member."""
    ids = [group.pk for group in groups]
    found = {pk: [] for pk in ids}
    for pk, name in GroupInterest.objects.filter(group_id__in=ids).order_by("pk").values_list(
        "group_id", "interest__interest_desc",
    ):
        found[pk].append(name)
    first = {}
    for pk, user_id in GroupMembership.objects.filter(
        group_id__in=[pk for pk in ids if not found[pk]], left_at__isnull=True,
        membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
    ).order_by("pk").values_list("group_id", "user_id"):
        first.setdefault(pk, user_id)
    theirs = {}
    for user_id, name in UserInterest.objects.filter(user_id__in=first.values()).order_by("pk").values_list(
        "user_id", "interest__interest_desc",
    ):
        theirs.setdefault(user_id, []).append(name)
    return {pk: names or list(theirs.get(first.get(pk), [])) for pk, names in found.items()}


def group_interests(group) -> list[str]:
    """A group's Area(s) of Interest, for a student put in it."""
    return interests_of_groups([group])[group.pk]


def supervisors_groups(email):
    """The groups the supervisor with this email has, as My Groups lists them."""
    from .supervisor_group_views import _owned_groups

    profile = SupervisorProfile.objects.select_related("user").filter(user__email__iexact=email).first()
    return _owned_groups(profile.user) if profile else Groups.objects.none()


def assignable_group(group_id, supervisor_email):
    """The supervisor's group to put a student in as they're registered,
    locked, if it has room for them."""
    if not supervisors_groups(supervisor_email).filter(pk=group_id).exists():
        raise serializers.ValidationError({"group.groupId": ["Choose one of the supervisor's groups."]})
    group = Groups.objects.select_for_update().get(pk=group_id)
    if student_count(group) >= GROUP_MAX_STUDENTS:
        raise serializers.ValidationError({
            "group.groupId": [f"{group.group_name} already has {GROUP_MAX_STUDENTS} students. Choose another group."],
        })
    return group


def assign_to_group(user, group, actor) -> None:
    """Put a student just registered in ``group``, as My Groups does. Not
    recorded as the registration's own group, which is one it made (My Groups'
    Waiting Area goes by that)."""
    GroupMembership.objects.create(
        group=group, user=user, membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
    )
    if group.formed_by == Groups.FormedBy.MEMBERS:
        place_when_formed(group)
    sync_supervisor_memberships_for_student(user.pk)
    log_audit_event(
        actor=actor, entity_type="group", entity_id=group.pk, action="registration_assign",
        after_state={"group_name": group.group_name, "student_ids": [user.pk]},
    )


def student_count(group):
    return GroupMembership.objects.filter(
        group=group, left_at__isnull=True, membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
    ).count()


def place_when_formed(group):
    """A student group goes onto the Groups board by itself (as My Groups'
    Create all groups puts one there) once two of its students have
    registered. One student on their own waits in the Waiting Area for a
    teammate to join with the code."""
    if group.placed_at is None and student_count(group) >= 2:
        group.placed_at = timezone.now()
        group.save(update_fields=["placed_at"])


def save_group(users, payload, actor, *, joining=None):
    # A student joining a group (``joining``, from joinable_group) is a member
    # of it at once.
    if joining is not None:
        GroupMembership.objects.bulk_create([
            GroupMembership(
                group=joining, user=user, membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
            ) for user in users
        ])
        place_when_formed(joining)
        sync_supervisor_memberships_for_student(users[0].pk)
        log_audit_event(
            actor=actor, entity_type="group", entity_id=joining.pk, action="registration_join",
            after_state={"group_name": joining.group_name, "student_ids": [user.pk for user in users]},
        )
        return joining
    # A student group gets a code (the one held for it while registering, if
    # any) to share with its teammates.
    try:
        if payload["source"]["method"] == "student_team":
            group = Groups.create_with_code(payload.get("group", {}).get("codeToken", ""))
            # Formed by its members, while registering: the student creating it.
            group.mark_formed(Groups.FormedBy.MEMBERS, users[0])
        else:
            group = Groups.create_auto_named()
            # By an admin, from Management > Registration, when they aren't a supervisor.
            group.mark_formed(
                Groups.FormedBy.ADMIN if registering_as_admin(actor) else Groups.FormedBy.SUPERVISOR, actor,
            )
    except (GroupAutoNameUnavailable, GroupCodeUnavailable) as exc:
        raise RegistrationConflict(str(exc)) from exc
    GroupMembership.objects.bulk_create([
        GroupMembership(
            group=group, user=user, membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
        ) for user in users
    ])
    for description in dict.fromkeys(payload.get("group", {}).get("interests", [])):
        interest, _ = AreasOfInterest.objects.get_or_create(
            interest_desc__iexact=description, defaults={"interest_desc": description},
        )
        GroupInterest.objects.get_or_create(group=group, interest=interest)
    if group.formed_by == Groups.FormedBy.MEMBERS:
        place_when_formed(group)
    sync_supervisor_memberships_for_student(users[0].pk)
    log_audit_event(
        actor=actor, entity_type="group", entity_id=group.pk, action="registration",
        after_state={"group_name": group.group_name, "student_ids": [user.pk for user in users]},
    )
    return group


def register(request):
    """Save a registration and answer with its receipt; or, for someone
    registering themselves who hasn't confirmed their email address, save
    nothing and email them a code (``registration_code``). With ``?check=1``, a
    spreadsheet's students are only checked, and nothing's saved: refused as
    saving them would be, or ``{"ok": true}``."""
    try:
        return _register(request)
    except EmailCodeNeeded as needed:
        return send_code(request, needed)


def _register(request):
    raw = request.data
    if request.content_type.startswith("multipart/"):
        if len(raw.getlist("request")) != 1 or set(raw) - {"request"} - set(request.FILES):
            raise serializers.ValidationError({"detail": "Supply one JSON request and indexed student photo files."})
        try:
            raw = json.loads(raw["request"], parse_constant=reject_json_constant)
        except (ValueError, TypeError):
            raise serializers.ValidationError({"detail": "Invalid registration request JSON."})
    if not isinstance(raw, dict):
        raise serializers.ValidationError({"detail": "Provide a registration object."})
    legacy = "body" in raw and "journey" not in raw
    if legacy and set(raw) != {"body"}:
        raise serializers.ValidationError({"detail": "Provide only the legacy body wrapper."})
    if not legacy:
        SessionAuthentication().enforce_csrf(request)
    checking = request.query_params.get("check") == "1"
    if checking and raw.get("journey") != "supervisor_csv":
        raise serializers.ValidationError({"detail": "Only a spreadsheet is checked before it's submitted."})
    # A mentor registers on a path of their own (apps.users.mentor_registration).
    if not legacy and raw.get("journey") == "mentor":
        from .mentor_registration import register_mentor

        return register_mentor(request, raw)
    # A supervisor registering themselves, likewise (apps.users.supervisor_registration).
    if not legacy and raw.get("journey") == "supervisor":
        from .supervisor_registration import register_supervisor

        return register_supervisor(request, raw)
    envelope = legacy_request(raw["body"]) if legacy else raw
    parser = IntakeInput(data=envelope, context={"legacy": legacy})
    if not parser.is_valid():
        errors = error_fields(parser.errors)
        errors = {key.removeprefix("payload."): value for key, value in errors.items()}
        raise serializers.ValidationError(errors)
    payload = parser.validated_data["payload"]
    journey = parser.validated_data["journey"]
    # The old form's wrapper predates the box; the form now has it. Only a
    # student registering themselves agrees: a supervisor or admin registering
    # students isn't agreeing for them.
    if not legacy and journey not in SUPERVISOR_JOURNEYS:
        require_policies(parser.validated_data)
    students = payload["students"]
    # Resolve the supervisor from the session, admin selection, or nomination.
    if journey in SUPERVISOR_JOURNEYS:
        supervisor = authenticated_supervisor(request)
        chosen = (payload.get("supervisorEmail") or "").strip()
        if supervisor.get("admin") and not supervisor["email"] and not chosen:
            raise serializers.ValidationError({"supervisorEmail": "Choose a supervisor from the list."})
        if chosen:
            # An admin chooses their students' supervisor (Management >
            # Registration), even one who supervises too; a supervisor's
            # students are their own.
            user = request.user
            if not (is_admin(user) or user.is_staff or user.is_superuser):
                raise serializers.ValidationError(
                    {"supervisorEmail": "Only an admin chooses the students' supervisor."}
                )
            profile = SupervisorProfile.objects.select_related("user").filter(user__email__iexact=chosen).first()
            if profile is None:
                raise serializers.ValidationError({"supervisorEmail": "No supervisor has this email."})
            supervisor = {
                "firstName": profile.user.first_name, "lastName": profile.user.last_name,
                "email": profile.user.email, "school": profile.school_name, "admin": True,
            }
    else:
        supervisor = payload.get("supervisor") or {"firstName": "", "lastName": "", "email": ""}
    raw_token = request.headers.get("X-Registration-Invitation", "")
    key_value = request.headers.get("Idempotency-Key")
    try:
        key = uuid.UUID(key_value) if key_value and len(key_value) <= 64 else None
    except (ValueError, AttributeError):
        key = None
    if key is None:
        if not legacy or key_value:
            raise serializers.ValidationError({"detail": "A valid UUID Idempotency-Key is required."})
        key = uuid.uuid4()
    if set(request.FILES) - {f"students.{i}" for i in range(len(students))} or any(
        len(request.FILES.getlist(name)) != 1 for name in request.FILES
    ):
        raise serializers.ValidationError({"detail": "Attach at most one photo per indexed student."})
    photos = [request.FILES.get(f"students.{i}") for i in range(len(students))]
    photo_digests = []
    for index, (student, photo) in enumerate(zip(students, photos)):
        if photo:
            try:
                validate_profile_image(photo)
            except serializers.ValidationError as exc:
                detail = exc.detail.get("image", exc.detail) if isinstance(exc.detail, dict) else exc.detail
                raise serializers.ValidationError({
                    f"students.{index}.profilePhoto": detail if isinstance(detail, list) else [detail],
                })
        elif student["profilePhoto"] is not None:
            raise serializers.ValidationError({
                f"students.{index}.profilePhoto": ["Attach the actual image file, not only its metadata."],
            })
        photo_digests.append(hashlib.sha256(photo.read()).hexdigest() if photo else None)
        if photo:
            photo.seek(0)
    actor = request.user.pk if request.user.is_authenticated else None
    fingerprint = {
        "request": raw, "actor": actor, "invitation": token_hash(raw_token),
        **({"photo": photo_digests[0]} if len(students) == 1 else {"photos": photo_digests}),
    }
    digest = token_hash(json.dumps(fingerprint, sort_keys=True, separators=(",", ":"), allow_nan=False))
    previous = check_previous(key, digest)
    if previous:
        return Response(receipt(previous))
    limit_submissions(request)
    created_files = []
    try:
        with transaction.atomic():
            # All intake and management writes lock the same year before the
            # invitation. Recheck idempotency after waiting for another writer.
            window = current_window(lock=True)
            previous = check_previous(key, digest)
            if previous:
                return Response(receipt(previous))
            now = timezone.now()
            invitation = valid_invitation(raw_token, window, now, journey=journey)
            # Closed by its dates: but for a late link, or a supervisor let
            # register their students after it closes.
            after_close = journey in SUPERVISOR_JOURNEYS and registers_after_close(request.user)
            # A student registering themselves confirms their email address.
            confirming = not legacy and journey not in SUPERVISOR_JOURNEYS
            after_close = after_close or (confirming and closed_while_confirming(students[0]["email"], window, now))
            if not window.is_open(now) and invitation is None and not after_close:
                raise serializers.ValidationError({"detail": "Registration is closed. Contact an administrator for a late link."})
            # A student joining a group by its code: checked before anything's saved.
            join_code = payload.get("group", {}).get("joinCode", "") if journey == "student_team" else ""
            joining = joinable_group(join_code, len(students)) if join_code else None
            if joining:
                supervisor = group_supervisor(joining)
                # The group's interests are every member's.
                students[0]["interests"] = group_interests(joining) or students[0]["interests"]
            # Register one student, into one of their supervisor's groups.
            assign_id = payload.get("group", {}).get("groupId") if journey == JOURNEY_ONE_STUDENT else None
            assigning = assignable_group(assign_id, supervisor["email"]) if assign_id else None
            if assigning:
                students[0]["interests"] = group_interests(assigning) or students[0]["interests"]
            # A spreadsheet's groups: their areas are every member's.
            sheet_groups = payload.get("groups") or []
            for item in sheet_groups:
                for place in item["students"]:
                    students[place]["interests"] = list(item["interests"])
            errors, warnings, provenance = {}, [], []
            # Every address's email check on file, in one query for the submission:
            # the students', their guardians', and the supervisor a student named.
            named_supervisor = journey not in SUPERVISOR_JOURNEYS
            email_answers = stored_email_answers([
                *(address for student in students for address in (student["email"], student["guardian"].get("email"))),
                *((supervisor.get("email"),) if named_supervisor else ()),
            ])
            known_schools = KnownUniversity.matching(student.get("school", "") for student in students)
            guardian_accounts = set(
                User.objects.annotate(lowered=Lower("email")).filter(lowered__in={
                    (student["guardian"].get("email") or "").strip().lower() for student in students
                } - {""}).values_list("lowered", flat=True)
            )
            invalid_is_error = journey != "supervisor_csv"
            for index, student in enumerate(students):
                registered_by = (
                    (
                        StudentProfile.RegisteredBy.ADMIN if supervisor.get("admin")
                        else StudentProfile.RegisteredBy.SUPERVISOR
                    ) if journey in SUPERVISOR_JOURNEYS
                    else StudentProfile.RegisteredBy.PEER if index else StudentProfile.RegisteredBy.SELF
                )
                provenance.append(registered_by)
                validator = UserRegisterBodySerializer(
                    data=validation_body(
                        student, supervisor, registered_by=registered_by,
                        group_interests=payload.get("group", {}).get("interests", []),
                    ),
                    context={
                        "defer_warnings": True, "canonical_registration_fields": True,
                        "allow_partial_student": registered_by == StudentProfile.RegisteredBy.PEER,
                        "email_answers": email_answers, "invalid_is_error": invalid_is_error,
                        "check_supervisor": named_supervisor,
                    },
                )
                if not validator.is_valid():
                    errors.update({
                        registration_field(field, index): value if isinstance(value, list) else [value]
                        for field, value in validator.errors.items()
                    })
                    continue
                warnings.extend([{
                    **warning, "field": registration_field(warning["field"], index),
                    "override_field": f"students.{index}.overrides.{warning['override_field']}",
                } for warning in registration_warnings(
                    validator.validated_data, email_answers, known_schools,
                    check_supervisor=named_supervisor and index == 0, invalid_is_error=invalid_is_error,
                    guardian_accounts=guardian_accounts,
                )])
            if errors:
                raise serializers.ValidationError(errors)
            if warnings:
                raise RegistrationWarnings(warnings)
            if checking:
                return Response({"ok": True})
            if confirming:
                confirm_email(request, students[0]["email"], students[0]["firstName"], now)
            from .views import _registered_by
            if legacy:
                provenance[0] = _registered_by(raw["body"].get("RegisteredBy"))
            # A supervisor a student names who has no account yet is created
            # now, so the students are theirs straight away.
            new_supervisor = create_nominated_supervisor(supervisor, students[0]) if named_supervisor else None
            lookups = SubmissionLookups()
            users = [
                save_student(item, supervisor, now, registered_by=registered_by, lookups=lookups)
                for item, registered_by in zip(students, provenance)
            ]
            actor_user = request.user if actor else None
            # Who ticked the policies: the student registering (Member 1, or a
            # student joining by a group's code). None for a supervisor's journeys.
            if not legacy and journey not in SUPERVISOR_JOURNEYS:
                User.objects.filter(pk=users[0].pk).update(policies_agreed_at=now)
            group = (
                save_group(users, payload, actor_user, joining=joining) if journey in GROUP_JOURNEYS else None
            )
            if assigning:
                assign_to_group(users[0], assigning, actor_user)
            # Each as Register a student group makes one.
            groups_by_place = {}
            for item in sheet_groups:
                made = save_group(
                    [users[place] for place in item["students"]],
                    {"source": payload["source"], "group": {"interests": item["interests"]}}, actor_user,
                )
                groups_by_place.update(dict.fromkeys(item["students"], made))
            submission = RegistrationSubmission.objects.create(
                idempotency_key=key, request_digest=digest, window=window, student=users[0],
                student_count=len(users), journey=journey, group=group,
                invitation=invitation, created_by=actor_user,
                supervisor_details=supervisor if any(supervisor.values()) else {},
                source=payload["source"], **participant_details(students[0]),
            )
            RegistrationStudent.objects.bulk_create([
                RegistrationStudent(
                    submission=submission, student=user, position=index, group=groups_by_place.get(index),
                    **participant_details(item),
                ) for index, (user, item) in enumerate(zip(users, students))
            ])
            if invitation:
                updated = RegistrationInvitation.objects.filter(
                    pk=invitation.pk, used_at__isnull=True, revoked_at__isnull=True,
                    expires_at__gt=timezone.now(),
                ).update(used_at=timezone.now())
                if updated != 1:
                    raise RegistrationConflict("This late link is no longer available.")
            for user, photo in zip(users, photos):
                if photo:
                    created_files.append(save_profile_image(user=user, uploaded_file=photo))
            # Its registration emails, once it's saved (System Emails > Registration).
            from .registration_emails import send_registration_emails

            # A supervisor's confirmation too, never an admin's (registering
            # students for a supervisor or for none).
            registering = request.user if journey in SUPERVISOR_JOURNEYS and not supervisor.get("admin") else None
            # An admin's students hear who their supervisor is (the one the admin chose).
            admin_for = (
                f"{supervisor['firstName']} {supervisor['lastName']}".strip()
                if journey in SUPERVISOR_JOURNEYS and supervisor.get("admin") else None
            )
            transaction.on_commit(lambda: send_registration_emails(
                journey, users, supervisor=registering, admin_for=admin_for, group=group,
            ))
            # A supervisor created for them hears who named them (System Emails).
            if new_supervisor is not None:
                from .registration_emails import send_named_supervisor_email

                transaction.on_commit(lambda: send_named_supervisor_email(new_supervisor, users))
            # Each guardian named is sent the consent form ("Approval required")
            # as soon as it's saved, not at the next daily run.
            from .guardian_reminders import email_registered_guardians

            transaction.on_commit(lambda: email_registered_guardians([user.pk for user in users]))
            response = raw["body"] if legacy else receipt(submission)
    except IntegrityError:
        for created_file in created_files:
            get_profile_image_storage().delete(created_file)
        previous = check_previous(key, digest)
        if previous:
            return Response(receipt(previous))
        duplicates = {
            f"students.{index}.email": ["An account with this email already exists."]
            for index, student in enumerate(students)
            if User.objects.filter(email__iexact=student["email"]).exists()
        }
        if duplicates:
            raise serializers.ValidationError(duplicates)
        raise
    except Exception:
        for created_file in created_files:
            get_profile_image_storage().delete(created_file)
        raise
    return Response(response, status=200 if legacy else 201)


def own_photo(request, person: dict, part: str):
    """The photo of a mentor or supervisor registering themselves (``person``,
    their form), checked as a student's is: one file, sent as ``part``, and the
    image itself, as its metadata says. None when there's none."""
    if set(request.FILES) - {part} or len(request.FILES.getlist(part)) > 1:
        raise serializers.ValidationError({"detail": f"Attach at most one photo, as {part}."})
    photo = request.FILES.get(part)
    if photo is None:
        if person["profilePhoto"] is not None:
            raise serializers.ValidationError({
                f"{part}.profilePhoto": ["Attach the actual image file, not only its metadata."],
            })
        return None
    try:
        validate_profile_image(photo)
    except serializers.ValidationError as exc:
        detail = exc.detail.get("image", exc.detail) if isinstance(exc.detail, dict) else exc.detail
        raise serializers.ValidationError({
            f"{part}.profilePhoto": detail if isinstance(detail, list) else [detail],
        })
    return photo


def require_policies(validated: dict) -> None:
    """A registration needs the BIOTech Futures policies agreed to."""
    if not validated.get("policiesAgreed"):
        raise serializers.ValidationError(
            {"policiesAgreed": ["Agree to the BIOTech Futures policies to register."]}
        )


def reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


class RegistrationIntakeView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = [SessionAuthentication]
    parser_classes = [JSONParser, MultiPartParser]

    def get(self, request):
        return Response(WindowInput(current_window()).data)

    def post(self, request):
        from .registration_password import with_password_token

        response = register(request)
        # Someone registering themselves sets their password next.
        response.data = with_password_token(response.data)
        return response


class GroupCodeThrottle(AnonRateThrottle):
    scope = "registration_group_code"
    rate = "30/hour"


class RegistrationGroupCodeView(APIView):
    """POST: hold a new group code (numbers only) for a student creating a
    group, to show (and share) while they register; the group takes it when
    it's registered. Open to anyone, as registration is."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [GroupCodeThrottle]

    def post(self, request):
        try:
            # Held until the challenge starts, so the code shared stays the group's.
            held = GroupCodeReservation.hold_new(until=codes_held_until(current_window()))
        except GroupCodeUnavailable as exc:
            raise RegistrationConflict(str(exc)) from exc
        return Response(
            {"code": held.code, "token": held.token, "expires_at": held.expires_at.isoformat()},
            status=201,
        )


class RegistrationGroupsView(APIView):
    """GET: a supervisor's groups, to put a student in as they're registered
    (Register one student): ``[{id, name, students, full, interests}]``, in
    their order on My Groups. An admin gives the supervisor they chose
    (``?supervisor=<email>``), and gets none without one."""

    permission_classes = [permissions.IsAuthenticated]
    authentication_classes = [SessionAuthentication]

    def get(self, request):
        email = authenticated_supervisor(request)["email"]
        chosen = (request.query_params.get("supervisor") or "").strip()
        if chosen and (is_admin(request.user) or request.user.is_staff or request.user.is_superuser):
            email = chosen
        groups = list(supervisors_groups(email).order_by("group_name", "id")) if email else []
        order = SupervisorProfile.objects.filter(user__email__iexact=email).values_list("group_order", flat=True).first()
        place = {group_id: index for index, group_id in enumerate(order or [])}
        groups.sort(key=lambda group: place.get(group.pk, len(place)))
        counts = {}
        for group_id in GroupMembership.objects.filter(
            group__in=groups, left_at__isnull=True,
            membership_role=GroupMembership.MembershipRoleChoices.STUDENT,
        ).values_list("group_id", flat=True):
            counts[group_id] = counts.get(group_id, 0) + 1
        interests = interests_of_groups(groups)
        return Response([
            {
                "id": group.pk, "name": group.group_name, "students": counts.get(group.pk, 0),
                "full": counts.get(group.pk, 0) >= GROUP_MAX_STUDENTS, "interests": interests[group.pk],
            }
            for group in groups
        ])


class GroupJoinThrottle(AnonRateThrottle):
    scope = "registration_group_join"
    rate = "60/hour"


class RegistrationGroupJoinView(APIView):
    """GET: whether a student can join the registered group with this code
    (it has room) and how many students it has, for the Group step to check
    the code as it's typed. Open to anyone, as registration is."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [GroupJoinThrottle]

    def get(self, request, code):
        group = (
            Groups.objects.filter(code=code, deleted_at__isnull=True).first() if code.isdigit() else None
        )
        if group is None:
            return Response({"detail": "No group has this code."}, status=404)
        members = student_count(group)
        return Response({"code": group.code, "members": members, "full": members >= GROUP_MAX_STUDENTS})


class RegistrationCountriesView(APIView):
    """GET: every country as the database holds them (loaded by groups' 0012
    migration), for the registration form's dropdown. Open to anyone, as
    registration is."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        countries = Countries.objects.order_by("country_name").values_list("country_name", flat=True).distinct()
        return Response({"countries": list(countries)})


class RegistrationStatesView(APIView):
    """GET ?country=Australia: that country's states as the database holds
    them (Australia's loaded by groups' 0013 migration), for the registration
    form's dropdown. Open to anyone, as registration is."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        country = (request.query_params.get("country") or "").strip()
        states = (
            CountryStates.objects.filter(country__country_name__iexact=country)
            .order_by("state_name")
            .values_list("state_name", flat=True)
            .distinct()
            if country
            else []
        )
        return Response({"states": list(states)})


class RegistrationUniversitiesView(APIView):
    """GET: the universities admins keep on Management > Known Universities,
    offered as a mentor types their university or institution. Open to
    anyone, as registration is."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        names = KnownUniversity.objects.order_by("full_name").values_list("full_name", flat=True)
        return Response({"universities": list(names)})


class IsRegistrationManager(permissions.BasePermission):
    message = "Staff or administrator permission is required."

    def has_permission(self, request, view):
        user = request.user
        return (
            user.is_authenticated and user.account_status not in User.INACTIVE_LOGIN_STATUSES
            and (user.is_staff or user.is_superuser or is_admin(user))
        )


class RegistrationManagementView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsRegistrationManager]
    authentication_classes = [SessionAuthentication]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def get(self, request):
        window = current_window()
        try:
            page = serializers.IntegerField(min_value=1).run_validation(request.query_params.get("page", 1))
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"page": exc.detail})
        invitations = (
            RegistrationInvitation.objects.filter(window=window)
            .select_related("registrationsubmission__student")
            .order_by("-created_at", "-id")
        )
        now = timezone.now()
        return Response({
            "window": WindowInput(window).data,
            "count": invitations.count(), "page": page,
            "invitations": [invitation_payload(item, now) for item in invitations[(page - 1) * 100:page * 100]],
        })

    def post(self, request):
        if not isinstance(request.data, dict):
            raise serializers.ValidationError({"detail": "Provide a management action."})
        action = request.data.get("action")
        allowed = {
            "window": {"action", "year", "opens_at", "closes_at"},
            "invite": {"action", "expires_at"},
            "revoke_invite": {"action", "id"},
        }
        if not isinstance(action, str) or action not in allowed:
            raise serializers.ValidationError({"action": "Choose window, invite or revoke_invite."})
        if set(request.data) - allowed[action]:
            raise serializers.ValidationError({"detail": "Unknown management field."})
        with transaction.atomic():
            window = current_window(lock=True)
            if action == "window":
                serializer = WindowInput(window, data=request.data, partial=True, context={"request": request})
                serializer.is_valid(raise_exception=True)
                serializer.save(updated_by=request.user, updated_at=timezone.now())
                move_held_codes(serializer.instance)
                return Response({"window": serializer.data})
            if action == "invite":
                try:
                    expires = serializers.DateTimeField().run_validation(request.data.get("expires_at"))
                except serializers.ValidationError as exc:
                    raise serializers.ValidationError({"expires_at": exc.detail})
                if expires <= timezone.now():
                    raise serializers.ValidationError({"expires_at": "Choose a future expiry."})
                item = RegistrationInvitation(
                    window=window, expires_at=expires, created_by=request.user,
                )
                item.token_hash = token_hash(invitation_token(item))
                item.save()
                return Response(invitation_payload(item, timezone.now()), status=201)
            try:
                pk = serializers.IntegerField(min_value=1).run_validation(request.data.get("id"))
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"id": exc.detail})
            invitation = get_object_or_404(
                RegistrationInvitation.objects.select_for_update(), pk=pk, window=window,
            )
            if invitation.used_at is not None:
                raise RegistrationConflict("A used link cannot be revoked.")
            if invitation.revoked_at is None:
                invitation.revoked_at = timezone.now()
                invitation.save(update_fields=["revoked_at"])
            return Response(invitation_payload(invitation, timezone.now()))
