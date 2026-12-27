"""Gender (apps.users.gender): needed from anyone registering themselves, asked
of everyone else with their first password, and kept to admins. Pronouns,
beside it on the form, stay optional."""
import uuid
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.admin.services.user import fetch_user_by_id, update_user
from apps.admin.services.views import build_view_queryset
from apps.resources.models import RoleAssignmentHistory, Roles
from apps.users.gender import GENDER_OTHER, needs_gender
from apps.users.models import User
from apps.users.registration_password import emailed_password_url
from tests.apps.users.test_registration_latelink import INTAKE, RegistrationSetup, request_body
from tests.apps.users.test_registration_mentor import mentor_body
from tests.apps.users.test_registration_multi_student import MultiStudentSetup, batch
from tests.apps.users.test_registration_supervisor import supervisor_body
from tests.apps.users.test_returning import _last_years_student


class GenderSetup(RegistrationSetup):
    def setUp(self):
        super().setUp()
        Roles.objects.get_or_create(role_name="mentor")


def person_in(body):
    """The one registering, in ``body``, and where their fields' errors are."""
    payload = body["payload"]
    if body["journey"] in ("mentor", "supervisor"):
        return payload[body["journey"]], body["journey"]
    return payload["students"][0], "students.0"


class RegisteringThemselvesTests(GenderSetup, TestCase):
    BODIES = {
        "student": request_body, "group": lambda: batch("student_team"),
        "mentor": mentor_body, "supervisor": supervisor_body,
    }

    def submit(self, body):
        return self.client.post(INTAKE, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))

    def test_needed_but_not_their_pronouns(self):
        for who, make in self.BODIES.items():
            with self.subTest(who=who):
                body = make()
                person, prefix = person_in(body)
                person.update(email=f"{who}@own.example.test", gender="", genderOther="")
                person.update(pronouns="", pronounsOther="")

                refused = self.submit(body)

                self.assertEqual(refused.status_code, 400, refused.data)
                self.assertEqual(refused.data["fields"], {f"{prefix}.gender": ["Choose an answer."]})

                person.update(gender="Man or male")
                self.assertEqual(self.submit(body).status_code, 201)
                user = User.objects.get(email__iexact=person["email"])
                self.assertEqual((user.pronouns, user.gender), ("", "Man or male"))
                self.assertFalse(needs_gender(user))

    def test_their_own_term(self):
        body = mentor_body(gender=GENDER_OTHER)
        self.assertEqual(
            self.submit(body).data["fields"], {"mentor.genderOther": ["Enter the term you use."]},
        )

        self.assertEqual(self.submit(mentor_body(gender=GENDER_OTHER, genderOther=" Agender ")).status_code, 201)

        self.assertEqual(User.objects.get(email="jordan.ng@uni.example.test").gender, "Agender")

    def test_no_one_answers_for_a_teammate(self):
        body = batch("student_team")
        body["payload"]["students"][1].update(gender="Man or male")

        self.assertEqual(self.submit(body).status_code, 201)

        teammate = User.objects.get(email=body["payload"]["students"][1]["email"])
        self.assertEqual(teammate.gender, "")
        self.assertTrue(needs_gender(teammate))

    def test_a_returning_teammate_keeps_what_they_answered(self):
        body = batch("student_team")
        user, _ = _last_years_student(body["payload"]["students"][1]["email"], gender="Woman or female")

        self.assertEqual(self.submit(body).status_code, 201)

        user.refresh_from_db()
        self.assertEqual(user.gender, "Woman or female")


class RegisteredByTheirSupervisorTests(MultiStudentSetup, TestCase):
    """Their supervisor may answer, and the student keeps or corrects it."""

    def register(self, journey="supervisor_individual", **answer):
        body = batch(journey)
        for student in body["payload"]["students"]:
            student.update({"gender": "", "genderOther": "", **answer})
        with patch("apps.users.registration_emails.send_system_email"):
            return self.post_batch(body)

    def students(self):
        return list(User.objects.filter(email__startswith="learner").order_by("pk"))

    def test_it_can_be_left_out_or_given_for_each_student(self):
        self.assertEqual(self.register().status_code, 201)
        [student] = self.students()
        self.assertEqual(student.gender, "")
        self.assertTrue(needs_gender(student))

    def test_given_for_a_group(self):
        self.assertEqual(self.register("supervisor_group", gender="Woman or female").status_code, 201)
        self.assertEqual([student.gender for student in self.students()], ["Woman or female"] * 2)

    def test_not_half_answered_nor_made_up(self):
        for answer, field, message in (
            ({"gender": GENDER_OTHER}, "genderOther", "Enter the term they use."),
            ({"gender": "Girl"}, "gender", "Choose an answer."),
        ):
            with self.subTest(answer=answer):
                refused = self.register(**answer)
                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.data["fields"], {f"students.0.{field}": [message]})

    def test_the_student_is_still_asked_with_it_filled_in(self):
        self.assertEqual(self.register(gender=GENDER_OTHER, genderOther="Agender").status_code, 201)
        [student] = self.students()
        token = parse_qs(emailed_password_url(student).split("?", 1)[1])["token"][0]
        url = "/api/v1/registration/password/"
        asked = self.client.get(url, {"token": token}).data
        self.assertEqual((asked["needsGender"], asked["gender"]), (True, "Agender"))
        # Signed in with an emailed code instead: the same.
        client = APIClient()
        client.force_login(student)
        me = client.get("/api/v1/users/me/").data
        self.assertEqual((me["needs_gender"], me["gender_given"]), (True, "Agender"))

        # Theirs to correct.
        done = client.post("/api/v1/set-password/", {
            "password": "a-good-password", "policiesAgreed": True, "gender": "Non-binary",
        }, format="json")
        self.assertEqual(done.status_code, 200, done.data)
        student.refresh_from_db()
        self.assertEqual(student.gender, "Non-binary")
        me = client.get("/api/v1/users/me/").data
        self.assertEqual((me["needs_gender"], me["gender_given"]), (False, ""))

    def test_a_returning_students_own_answer_stays(self):
        student, _ = _last_years_student("learner0@students.example.test", gender="Non-binary")
        self.assertEqual(self.register(gender="Man or male").status_code, 201)
        student.refresh_from_db()
        self.assertEqual(student.gender, "Non-binary")


class FirstPasswordTests(GenderSetup, TestCase):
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

    def set(self, client, **answer):
        return client.post(
            "/api/v1/set-password/", {"password": "a-good-password", "policiesAgreed": True, **answer}, format="json",
        )

    def test_asked_with_it_when_not_on_file(self):
        user, client = self.person()
        self.assertTrue(client.get("/api/v1/users/me/").data["needs_gender"])

        refused = self.set(client)

        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["fields"], {"gender": ["Choose an answer."]})
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())

        self.assertEqual(self.set(client, gender="Woman or female").status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.gender, "Woman or female")
        self.assertFalse(client.get("/api/v1/users/me/").data["needs_gender"])

    def test_their_pronouns_too_if_they_like(self):
        user, client = self.person(pronouns="He/him")
        refused = self.set(client, gender="Non-binary", pronouns="Other")
        self.assertEqual(refused.data["fields"], {"pronounsOther": ["Enter your pronouns."]})

        self.assertEqual(self.set(client, gender="Non-binary").status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.pronouns, "He/him")

        other, client = self.person("mentor")
        answer = {"gender": "Non-binary", "pronouns": "Other", "pronounsOther": "xe/xem"}
        self.assertEqual(self.set(client, **answer).status_code, 200)
        other.refresh_from_db()
        self.assertEqual((other.pronouns, other.gender), ("xe/xem", "Non-binary"))

    def test_not_asked_once_answered(self):
        _, client = self.person("mentor", gender="Non-binary")

        self.assertEqual(self.set(client).status_code, 200)


class WhoSeesItTests(GenderSetup, TestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            email="ana@example.test", first_name="Ana", last_name="Lee", gender="Woman or female",
            account_status="active", is_active=True,
        )

    def test_not_in_their_details(self):
        client = APIClient()
        client.force_login(self.user)

        self.assertNotIn("gender", client.get("/api/v1/users/me/").data)

    def test_admins_see_and_correct_it(self):
        self.assertEqual(fetch_user_by_id(self.user.pk)["gender"], "Woman or female")

        update_user(self.user.pk, {"gender": "Prefer not to answer"})
        # Left out, it stays.
        update_user(self.user.pk, {"firstName": "Anna"})

        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.gender), ("Anna", "Prefer not to answer"))

    def test_a_saved_view_filters_by_it(self):
        User.objects.create_user(email="ben@example.test", gender="Man or male")

        queryset, _ = build_view_queryset(criteria={
            "target_roles": [], "account_status": "all", "engagement_status": "all",
            "advanced_conditions": [{"field": "gender", "operator": "equals", "value": "Woman or female"}],
        })

        self.assertEqual([user.email for user in queryset], ["ana@example.test"])
