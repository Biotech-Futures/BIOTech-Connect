"""Pronouns (apps.users.pronouns): needed from anyone registering themselves,
and asked of everyone else right after their first password."""
import uuid
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs

from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.resources.models import RoleAssignmentHistory, Roles
from apps.users.models import StudentProfile, User
from apps.users.pronouns import needs_pronouns
from apps.users.registration_password import emailed_password_url
from tests.apps.users.test_registration_latelink import INTAKE, RegistrationSetup, request_body
from tests.apps.users.test_registration_mentor import mentor_body
from tests.apps.users.test_registration_multi_student import MultiStudentSetup, batch
from tests.apps.users.test_registration_supervisor import supervisor_body
from tests.apps.users.test_returning import _last_years_student


class PronounsSetup(RegistrationSetup):
    def setUp(self):
        super().setUp()
        Roles.objects.get_or_create(role_name="mentor")


def person_in(body):
    """The one registering, in ``body``, and where their fields' errors are."""
    payload = body["payload"]
    if body["journey"] in ("mentor", "supervisor"):
        return payload[body["journey"]], body["journey"]
    return payload["students"][0], "students.0"


class RegisteringThemselvesTests(PronounsSetup, TestCase):
    BODIES = {
        "student": request_body, "group": lambda: batch("student_team"),
        "mentor": mentor_body, "supervisor": supervisor_body,
    }

    def submit(self, body):
        return self.client.post(INTAKE, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))

    def test_needed_of_everyone(self):
        for who, make in self.BODIES.items():
            with self.subTest(who=who):
                body = make()
                person, prefix = person_in(body)
                person.update(email=f"{who}@own.example.test", pronouns="", pronounsOther="")
                refused = self.submit(body)
                self.assertEqual(refused.status_code, 400, refused.data)
                self.assertEqual(refused.data["fields"], {f"{prefix}.pronouns": ["Choose your pronouns."]})

                person.update(pronouns="Other")
                self.assertEqual(
                    self.submit(body).data["fields"], {f"{prefix}.pronounsOther": ["Enter your pronouns."]},
                )

                # Not to say is an answer.
                person.update(pronouns="Prefer not to answer")
                self.assertEqual(self.submit(body).status_code, 201)
                user = User.objects.get(email__iexact=person["email"])
                self.assertEqual(user.pronouns, "Prefer not to answer")
                self.assertFalse(needs_pronouns(user))

    def test_their_own_words(self):
        self.assertEqual(self.submit(mentor_body(pronouns="Other", pronounsOther=" xe/xem ")).status_code, 201)

        self.assertEqual(User.objects.get(email="jordan.ng@uni.example.test").pronouns, "xe/xem")

    def test_not_asked_of_a_teammate_until_their_password(self):
        body = batch("student_team")
        self.assertEqual(self.submit(body).status_code, 201)

        teammate = User.objects.get(email=body["payload"]["students"][1]["email"])
        self.assertEqual(teammate.pronouns, "")
        self.assertTrue(needs_pronouns(teammate))

    def test_a_returning_teammate_keeps_theirs(self):
        body = batch("student_team")
        user, _ = _last_years_student(body["payload"]["students"][1]["email"], pronouns="She/her")

        self.assertEqual(self.submit(body).status_code, 201)

        user.refresh_from_db()
        self.assertEqual(user.pronouns, "She/her")


class RegisteredByTheirSupervisorTests(MultiStudentSetup, TestCase):
    def test_the_student_is_asked_right_after_their_first_password(self):
        with patch("apps.users.registration_emails.send_system_email"):
            self.assertEqual(self.post_batch(batch("supervisor_individual")).status_code, 201)
        student = User.objects.get(email__startswith="learner")
        self.assertEqual(student.pronouns, "")
        token = parse_qs(emailed_password_url(student).split("?", 1)[1])["token"][0]
        # Not with it: their password's set, and they're signed in by it.
        done = self.client.post("/api/v1/registration/password/", {
            "token": token, "password": "a-good-password", "policiesAgreed": True,
        }, format="json")
        self.assertEqual(done.status_code, 200, done.data)
        self.assertTrue(self.client.get("/api/v1/users/me/").data["needs_pronouns"])

        # Theirs to give, even with their details managed by their supervisor.
        self.assertTrue(StudentProfile.objects.get(user=student).details_locked)
        given = self.client.post("/api/v1/users/me/pronouns/", {"pronouns": "They/them"}, format="json")
        self.assertEqual((given.status_code, given.data["needs_pronouns"]), (200, False))
        student.refresh_from_db()
        self.assertEqual(student.pronouns, "They/them")

    def register(self, journey, **answer):
        body = batch(journey)
        for student in body["payload"]["students"]:
            student.update(answer)
        with patch("apps.users.registration_emails.send_system_email"):
            return self.post_batch(body)

    def test_not_asked_when_their_supervisor_gave_them(self):
        for journey, answer, saved in (
            ("supervisor_individual", {"pronouns": "Other", "pronounsOther": "xe/xem"}, ["xe/xem"]),
            ("supervisor_group", {"pronouns": "She/her"}, ["She/her"] * 2),
        ):
            with self.subTest(journey=journey), transaction.atomic():
                self.assertEqual(self.register(journey, **answer).status_code, 201)
                students = User.objects.filter(email__startswith="learner")
                self.assertEqual([student.pronouns for student in students], saved)
                self.assertFalse(any(needs_pronouns(student) for student in students))
                transaction.set_rollback(True)

    def test_a_returning_students_own_stay(self):
        student, _ = _last_years_student("learner0@students.example.test", pronouns="They/them")
        self.assertEqual(self.register("supervisor_individual", pronouns="She/her").status_code, 201)
        student.refresh_from_db()
        self.assertEqual(student.pronouns, "They/them")


class AfterTheirFirstPasswordTests(PronounsSetup, TestCase):
    def person(self, role="student", **extra):
        user = User.objects.create_user(
            email=f"{role}@first.example.test", account_status="active", is_active=True, **extra,
        )
        RoleAssignmentHistory.objects.create(
            user=user, role=Roles.objects.get(role_name=role), valid_from=timezone.now() - timedelta(days=1),
        )
        client = APIClient()
        client.force_login(user)
        return user, client

    def give(self, client, **answer):
        return client.post("/api/v1/users/me/pronouns/", answer, format="json")

    def test_asked_when_not_on_file(self):
        user, client = self.person()
        # Their password doesn't wait for them.
        password = {"password": "a-good-password", "policiesAgreed": True}
        self.assertEqual(client.post("/api/v1/set-password/", password, format="json").status_code, 200)
        self.assertTrue(client.get("/api/v1/users/me/").data["needs_pronouns"])
        for answer, field, message in (
            ({}, "pronouns", "Choose your pronouns."),
            ({"pronouns": "Other"}, "pronounsOther", "Enter your pronouns."),
            ({"pronouns": "Other", "pronounsOther": "x" * 101}, "pronounsOther", "Keep this to 100 characters or fewer."),
        ):
            with self.subTest(answer=answer):
                refused = self.give(client, **answer)
                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.data["fields"], {field: [message]})

        self.assertEqual(self.give(client, pronouns="Other", pronounsOther="xe/xem").status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.pronouns, "xe/xem")
        self.assertFalse(client.get("/api/v1/users/me/").data["needs_pronouns"])

    def test_not_asked_nor_changed_when_on_file(self):
        user, client = self.person("mentor", pronouns="He/him")
        self.assertFalse(client.get("/api/v1/users/me/").data["needs_pronouns"])

        self.assertEqual(self.give(client, pronouns="They/them").status_code, 200)

        user.refresh_from_db()
        self.assertEqual(user.pronouns, "He/him")

    def test_still_asked_once_their_guardian_is_saved(self):
        user, client = self.person(first_name="Alex", last_name="Lee")
        StudentProfile.objects.create(
            user=user, school_name="Example High", year_lvl="10", registered_by=StudentProfile.RegisteredBy.ADMIN,
        )
        with patch("apps.users.views.email_new_guardian"):
            saved = client.put("/api/v1/users/me/guardian/", {
                "first_name": "Pat", "last_name": "Example", "email": "pat@guardians.example.test",
            }, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual((saved.data["pg_email"], saved.data["needs_pronouns"]), ("pat@guardians.example.test", True))

    def test_only_when_signed_in(self):
        self.assertIn(self.give(APIClient(), pronouns="They/them").status_code, (401, 403))

    def test_never_asked_of_an_admin(self):
        user, _ = self.person("admin")
        self.assertFalse(needs_pronouns(user))
