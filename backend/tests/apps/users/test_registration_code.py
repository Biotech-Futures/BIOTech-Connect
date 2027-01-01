"""Confirming the email address of someone registering themselves, before
anything is saved (apps.users.registration_code)."""
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.resources.models import RoleAssignmentHistory, Roles
from apps.services.models import SystemEmailTemplate
from apps.users import registration_code
from apps.users.models import (
    AdminScope, RegistrationEmailCode, RegistrationSubmission, StudentProfile, SupervisorProfile, User,
)
from tests.apps.users.test_registration_latelink import RegistrationSetup, request_body
from tests.apps.users.test_registration_mentor import mentor_body
from tests.apps.users.test_registration_supervisor import supervisor_body

INTAKE = "/api/v1/registration"
STUDENT = "jordan.lee@example.com"


class RegistrationCodeTests(RegistrationSetup, TestCase):
    def setUp(self):
        super().setUp()
        Roles.objects.get_or_create(role_name="mentor")
        # Not the client that confirms by itself.
        self.client = APIClient()
        self.key = uuid.uuid4()

    def send(self, body=None, code=None, key=None, token=""):
        extra = {} if code is None else {"HTTP_X_REGISTRATION_CODE": code}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                INTAKE, body or self.body, format="json", HTTP_IDEMPOTENCY_KEY=str(key or self.key),
                HTTP_X_REGISTRATION_INVITATION=token, **extra,
            )

    def row(self, email=STUDENT):
        return RegistrationEmailCode.objects.get(email=email)

    def later(self, **ago):
        """As if it was all sent this long ago."""
        moved = timedelta(**ago)
        for row in RegistrationEmailCode.objects.all():
            for field in ("started_at", "created_at", "sent_at", "expires_at"):
                setattr(row, field, getattr(row, field) - moved)
            row.save()

    def assert_nothing_saved(self):
        self.assertEqual(RegistrationSubmission.objects.count(), 0)
        self.assertEqual(StudentProfile.objects.count(), 0)
        self.assertEqual(SupervisorProfile.objects.count(), 0)
        self.assertEqual(list(User.objects.values_list("email", flat=True)), [self.staff.email])

    def wrong(self, email=STUDENT):
        return "000000" if self.row(email).code != "000000" else "111111"

    def test_nothing_is_saved_or_sent_to_anyone_else_until_the_code(self):
        response = self.send()
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data, {"confirmEmail": {"email": STUDENT, "sent": True, "resendIn": 60}})
        self.assert_nothing_saved()
        [sent] = mail.outbox
        self.assertEqual(sent.to, [STUDENT])
        self.assertEqual(sent.subject, "BIOTech Futures: Confirm your email")
        html = sent.alternatives[0][0]
        for text in ("Hi Jordan,", self.row().code, "10 minutes", str(timezone.now().year)):
            self.assertIn(text, html)
        self.assertIn(self.row().code, sent.body)

    def test_the_right_code_saves_it_and_lets_them_set_a_password(self):
        self.send()
        response = self.send(code=self.row().code)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["passwordToken"])
        self.assertTrue(User.objects.filter(email=STUDENT, is_active=True).exists())
        # Used: gone, and the rest of the emails are sent now.
        self.assertFalse(RegistrationEmailCode.objects.exists())
        self.assertGreater(len(mail.outbox), 1)

    def test_a_mentor_and_a_supervisor_confirm_theirs_too(self):
        for body, email in ((mentor_body(), "jordan.ng@uni.example.test"), (supervisor_body(), "teacher@example.com")):
            with self.subTest(journey=body["journey"]):
                key = uuid.uuid4()
                asked = self.send(body, key=key)
                self.assertEqual(asked.status_code, 202, asked.data)
                self.assertFalse(User.objects.filter(email=email).exists())
                saved = self.send(body, code=self.row(email).code, key=key)
                self.assertEqual(saved.status_code, 201, saved.data)
                self.assertTrue(saved.data["passwordToken"])

    def test_an_email_typed_in_capitals_is_the_same_address(self):
        self.body["payload"]["students"][0]["email"] = "Jordan.Lee@Example.com"
        self.assertEqual(self.send().status_code, 202)
        self.assertEqual(self.send(code=self.row().code).status_code, 201)

    def test_a_wrong_code_saves_nothing_and_leaves_the_right_one_working(self):
        self.send()
        response = self.send(code=self.wrong())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["fields"], {"emailCode": [registration_code.WRONG]})
        self.assert_nothing_saved()
        self.assertEqual(self.send(code=self.row().code).status_code, 201)

    def test_a_code_that_isnt_a_number_is_only_wrong(self):
        self.send()
        for code in ("abc", "12345\u0663", " "):
            with self.subTest(code=code):
                # A blank one is none at all: asked for again.
                self.assertIn(self.send(code=code).status_code, (400, 202))
        self.assert_nothing_saved()

    def test_a_code_with_none_asked_for_is_refused(self):
        response = self.send(code="123456")
        self.assertEqual(response.status_code, 400)
        self.assertIn("emailCode", response.data["fields"])
        self.assert_nothing_saved()

    def test_someone_elses_code_doesnt_confirm_an_address(self):
        self.send()
        code = self.row().code
        other = request_body()
        other["payload"]["students"][0].update(email="jordan.lee@other.example.com")
        with patch.object(registration_code.LoginToken, "generate_token", return_value="000001" if code != "000001" else "000002"):
            self.send(other, key=uuid.uuid4())
        self.assertEqual(self.send(other, code=code, key=uuid.uuid4()).status_code, 400)
        self.assert_nothing_saved()

    def test_an_expired_code_is_refused(self):
        self.send()
        code = self.row().code
        self.later(minutes=11)
        self.assertEqual(self.send(code=code).status_code, 400)
        self.assert_nothing_saved()

    def test_five_wrong_codes_then_not_even_the_right_one(self):
        self.send()
        for _ in range(registration_code.ATTEMPTS_PER_EMAIL):
            self.assertEqual(self.send(code=self.wrong()).data["fields"]["emailCode"], [registration_code.WRONG])
        response = self.send(code=self.row().code)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["fields"]["emailCode"], [registration_code.TOO_MANY])
        self.assert_nothing_saved()

    def test_sent_again_within_a_minute_it_isnt_and_after_it_is_the_same_code(self):
        self.send()
        code = self.row().code
        self.later(seconds=20)
        again = self.send()
        self.assertEqual(again.status_code, 202)
        self.assertIn(again.data["confirmEmail"]["resendIn"], (39, 40))
        self.assertFalse(again.data["confirmEmail"]["sent"])
        self.assertEqual(len(mail.outbox), 1)
        self.later(seconds=41)
        again = self.send()
        self.assertEqual(again.data["confirmEmail"]["resendIn"], 60)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(self.row().code, code)
        # Its 10 minutes start again.
        self.assertGreater(self.row().expires_at, timezone.now() + timedelta(minutes=9))

    def test_a_code_lasts_half_an_hour_at_most_however_often_its_sent(self):
        self.send()
        row = self.row()
        row.created_at = timezone.now() - timedelta(minutes=29)
        row.sent_at = timezone.now() - timedelta(minutes=2)
        row.expires_at = timezone.now() + timedelta(minutes=1)
        row.save()
        with patch.object(registration_code.LoginToken, "generate_token", return_value="654321"):
            self.send()
        self.assertEqual(self.row().code, "654321")

    def test_five_codes_in_fifteen_minutes_then_the_last_still_works(self):
        for _ in range(registration_code.SENDS_PER_EMAIL):
            self.send()
            self.later(seconds=61)
        self.assertEqual(len(mail.outbox), 5)
        waiting = self.send()
        self.assertEqual(waiting.status_code, 202)
        self.assertGreater(waiting.data["confirmEmail"]["resendIn"], 60)
        self.assertEqual(len(mail.outbox), 5)
        self.assertEqual(self.send(code=self.row().code).status_code, 201)

    def test_with_no_code_left_to_use_the_limit_says_how_long_to_wait(self):
        cache.set(f"registration_code_sent:{STUDENT}", registration_code.SENDS_PER_EMAIL)
        response = self.send()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(mail.outbox, [])

    def test_a_class_on_one_connection_can_all_register(self):
        for index in range(30):
            body = request_body()
            body["payload"]["students"][0].update(email=f"jordan.lee@school{index}.example.com")
            key = uuid.uuid4()
            self.assertEqual(self.send(body, key=key).status_code, 202)
            self.assertEqual(
                self.send(body, code=self.row(f"jordan.lee@school{index}.example.com").code, key=key).status_code, 201,
            )

    def test_registration_closing_while_they_wait_doesnt_stop_them(self):
        self.send()
        self.later(minutes=5)
        self.close_window()
        self.assertEqual(self.send(code=self.row().code).status_code, 201)

    def test_nor_sending_it_again_but_only_for_half_an_hour(self):
        self.send()
        self.later(minutes=5)
        self.close_window()
        self.assertEqual(self.send().status_code, 202)
        row = self.row()
        row.started_at = timezone.now() - timedelta(minutes=31)
        row.save()
        response = self.send(code=row.code)
        self.assertEqual(response.status_code, 400)
        self.assertIn("closed", str(response.data))
        self.assert_nothing_saved()

    def test_starting_after_it_closed_is_refused(self):
        self.close_window()
        for body in (self.body, mentor_body(), supervisor_body()):
            self.assertEqual(self.send(body, key=uuid.uuid4()).status_code, 400)
        self.assertEqual(mail.outbox, [])

    def test_something_to_correct_or_confirm_comes_first(self):
        student = self.body["payload"]["students"][0]
        student.update(firstName="William", lastName="Nixon", email="wiliam.nixon@example.com")
        response = self.send()
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data["warnings"])
        self.assertEqual(mail.outbox, [])
        self.assertFalse(RegistrationEmailCode.objects.exists())

    def test_sent_again_once_saved_its_the_same_receipt_and_no_code(self):
        self.send()
        saved = self.send(code=self.row().code)
        sent = len(mail.outbox)
        for code in (None, "123456"):
            again = self.send(code=code)
            self.assertEqual(again.status_code, 200)
            self.assertEqual(again.data["reference_code"], saved.data["reference_code"])
        self.assertEqual(len(mail.outbox), sent)

    def test_a_late_link_is_used_only_once_its_confirmed(self):
        invite = self.mint()
        self.close_window()
        self.assertEqual(self.send(token=invite["token"]).status_code, 202)
        self.assert_not_consumed(invite)
        self.assertEqual(self.send(code=self.row().code, token=invite["token"]).status_code, 201)

    def test_a_supervisor_registering_students_isnt_asked(self):
        teacher = User.objects.create_user(
            email="ms.teacher@example.com", password="a-good-password", first_name="Sam", last_name="Teacher",
        )
        SupervisorProfile.objects.create(user=teacher, school_name="Example High")
        RoleAssignmentHistory.objects.create(
            user=teacher, role=Roles.objects.get(role_name="supervisor"), valid_from=timezone.now(),
        )
        self.client.force_login(teacher)
        self.body["journey"] = "supervisor_individual"
        self.body["payload"]["source"] = {"method": "supervisor_individual"}
        self.body["payload"].pop("supervisor", None)
        self.body.pop("policiesAgreed", None)
        response = self.send()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(RegistrationEmailCode.objects.exists())

    def test_codes_never_used_are_deleted_a_day_after(self):
        self.send()
        self.later(days=1, minutes=11)
        other = request_body()
        other["payload"]["students"][0].update(email="jordan.lee@other.example.com")
        self.send(other, key=uuid.uuid4())
        self.assertEqual(
            list(RegistrationEmailCode.objects.values_list("email", flat=True)), ["jordan.lee@other.example.com"],
        )

    def test_with_the_email_switched_off_it_says_there_was_a_problem(self):
        SystemEmailTemplate.objects.create(key="registration_code", is_enabled=False)
        for _ in range(2):
            refused = self.send()
            self.assertEqual(refused.status_code, 400)
            self.assertEqual(
                refused.data["error"], "There was a problem sending your code. Please contact BIOTech Support.",
            )
        self.assert_nothing_saved()

    def test_an_admins_test_send_carries_a_sample_code_that_confirms_nothing(self):
        from apps.admin.services.system_email import send_test_email

        AdminScope.objects.create(user=self.staff)
        result = send_test_email(
            "registration_code", requested_by=self.staff, to="tester@example.com", of=str(self.staff.pk),
        )
        self.assertIsNotNone(result["data"], result)
        [sent] = mail.outbox
        self.assertEqual(sent.to, ["tester@example.com"])
        self.assertIn("Hi Staff,", sent.alternatives[0][0])
        self.assertIn("123456", sent.alternatives[0][0])
        self.assertFalse(RegistrationEmailCode.objects.exists())

    def test_the_browser_may_send_the_code(self):
        response = self.client.options(
            INTAKE, HTTP_ORIGIN="http://localhost:5173", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="x-registration-code",
        )
        self.assertIn("x-registration-code", response["Access-Control-Allow-Headers"])
