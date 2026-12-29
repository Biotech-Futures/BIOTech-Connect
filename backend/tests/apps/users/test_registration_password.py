"""Setting a password straight after registering (apps.users.registration_password):
someone registering themselves gets a token with their receipt, which sets
their first password and signs them in. A student someone else registers is
emailed a link with one instead, and is asked for their guardian next if we
don't have them."""
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.management.models import ChallengeYear
from apps.resources.models import RoleAssignmentHistory, Roles
from apps.services.system_email import render_system_email
from apps.submissions.models import Deadline
from apps.users.guardian_consent import needs_guardian
from apps.users.models import RegistrationSubmission, StudentProfile, User
from apps.users.registration_password import MAX_AGE_SECONDS, needs_policies
from tests.apps.users.test_registration_latelink import RegistrationSetup
from tests.apps.users.test_registration_mentor import mentor_body
from tests.apps.users.test_registration_multi_student import MultiStudentSetup, batch, student
from tests.apps.users.test_registration_supervisor import supervisor_body

PASSWORD = "/api/v1/registration/password/"
SEND = "apps.users.registration_emails.send_system_email"


class RegistrationPasswordTests(RegistrationSetup, TestCase):
    def setUp(self):
        super().setUp()
        Roles.objects.get_or_create(role_name="mentor")

    def registered(self, body=None):
        with patch("apps.users.registration_emails.send_system_email"):
            response = self.submit(body=body)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def set_password(self, token, password="a-good-password"):
        return self.client.post(PASSWORD, {"token": token, "password": password}, format="json")

    def just_past_the_hour(self, receipt):
        """A second past the token's hour, counted from when the registration
        was saved: the time its token is signed with, on the app's clock,
        which the moved-clock runs move and time.time() doesn't."""
        registered_at = RegistrationSubmission.objects.get(reference=receipt["reference_code"]).created_at
        return registered_at.timestamp() + MAX_AGE_SECONDS + 1

    def test_a_student_sets_their_password_and_is_signed_in(self):
        receipt = self.registered()
        self.assertTrue(receipt["passwordToken"])
        response = self.set_password(receipt["passwordToken"])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["signedIn"])
        self.assertTrue(response.data["csrfToken"])
        user = User.objects.get(email="jordan.lee@example.com")
        self.assertTrue(user.check_password("a-good-password"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        # Signed in: their own details load.
        self.assertEqual(self.client.get("/api/v1/users/me/").status_code, 200)

    def test_a_supervisor_too(self):
        receipt = self.registered(supervisor_body())
        response = self.set_password(receipt["passwordToken"])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["signedIn"])

    def test_a_mentor_too_active_at_once(self):
        receipt = self.registered(mentor_body())
        response = self.set_password(receipt["passwordToken"])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["signedIn"])
        user = User.objects.get(email="jordan.ng@uni.example.test")
        self.assertTrue(user.check_password("a-good-password"))
        self.assertEqual(user.account_status, User.AccountStatus.ACTIVE)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_an_account_that_isnt_active_sets_its_password_but_isnt_signed_in(self):
        receipt = self.registered(mentor_body())
        User.objects.get(email="jordan.ng@uni.example.test").mark_pending()
        response = self.set_password(receipt["passwordToken"])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {"signedIn": False})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_once_only_and_at_least_eight_characters(self):
        receipt = self.registered()
        response = self.set_password(receipt["passwordToken"], "short")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data["fields"])
        self.assertEqual(self.set_password(receipt["passwordToken"]).status_code, 200)
        # Set: the reset link changes it, not this.
        again = self.set_password(receipt["passwordToken"], "another-password")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(again.data["error"], "Your password is already set. Sign in with it.")
        self.assertTrue(User.objects.get(email="jordan.lee@example.com").check_password("a-good-password"))

    def test_a_retry_a_moment_later_gets_the_very_same_token(self):
        key = "0b3c5a4e-8f61-4d2a-9c7e-5f1a2b3c4d5e"
        with patch("apps.users.registration_emails.send_system_email"):
            first = self.submit(key=key)
            later = time.time() + 5
            with patch("django.core.signing.time.time", return_value=later):
                again = self.submit(key=key)
        self.assertEqual(again.data["passwordToken"], first.data["passwordToken"])

    def test_the_hour_counts_from_registering(self):
        receipt = self.registered()
        later = self.just_past_the_hour(receipt)
        with patch("django.core.signing.time.time", return_value=later):
            response = self.set_password(receipt["passwordToken"])
        self.assertEqual(response.status_code, 400)

    def test_a_made_up_or_expired_token_is_refused(self):
        receipt = self.registered()
        token = receipt["passwordToken"]
        for bad in ("", "123:abc", token[:-1] + ("A" if token[-1] != "A" else "B")):
            with self.subTest(token=bad):
                self.assertEqual(self.set_password(bad).status_code, 400)
        later = self.just_past_the_hour(receipt)
        with patch("django.core.signing.time.time", return_value=later):
            response = self.set_password(token)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.get(email="jordan.lee@example.com").has_usable_password())

    def test_no_token_for_students_a_supervisor_registers(self):
        receipt = self.registered(supervisor_body())
        self.set_password(receipt["passwordToken"])
        # Signed in as that supervisor, they register a student.
        self.body["journey"] = "supervisor_individual"
        del self.body["payload"]["supervisor"]
        self.body["payload"]["source"] = {"method": "supervisor_individual"}
        self.body["payload"]["students"][0]["email"] = "pupil@example.com"
        receipt = self.registered()
        self.assertNotIn("passwordToken", receipt)

    def test_a_retry_gets_the_token_while_no_password_is_set(self):
        key = "6f1f8f8e-3b7a-4c1e-9a52-2b8f4c1d0e11"
        with patch("apps.users.registration_emails.send_system_email"):
            first = self.submit(key=key)
            again = self.submit(key=key)
        self.assertEqual(again.status_code, 200)
        # The same receipt, token and all, whenever the retry comes.
        self.assertEqual(again.data, first.data)
        self.assertEqual(self.set_password(first.data["passwordToken"]).status_code, 200)
        with patch("apps.users.registration_emails.send_system_email"):
            third = self.submit(key=key)
        self.assertNotIn("passwordToken", third.data)


class EmailedPasswordLinkTests(MultiStudentSetup, TestCase):
    """A student someone else registers (a teammate, their supervisor or an
    admin) is emailed a link to set their password, until submissions close."""

    def links(self, body, client=None):
        """Each email's link to set a password, by who it went to (None: none)."""
        with patch(SEND) as send, self.captureOnCommitCallbacks(execute=True):
            response = self.submit(body=body, client=client) if client else self.post_batch(body)
        self.assertEqual(response.status_code, 201, response.data)
        return {sent.args[1]: sent.args[2].get("SET_PASSWORD_URL") for sent in send.call_args_list}

    def teammate_link(self, body=None):
        body = body or batch("student_team")
        return self.links(body)[body["payload"]["students"][1]["email"]]

    @staticmethod
    def token(link):
        return parse_qs(urlsplit(link).fragment.partition("?")[2])["token"][0]

    def check(self, token):
        return self.client.get(PASSWORD, {"token": token})

    def set_password(self, token, *, agreed=True):
        body = {"token": token, "password": "a-good-password"}
        if agreed:
            body["policiesAgreed"] = True
        return self.client.post(PASSWORD, body, format="json")

    def test_they_agree_to_the_policies_with_their_password(self):
        token = self.token(self.teammate_link())
        self.assertTrue(self.check(token).data["needsPolicies"])
        refused = self.set_password(token, agreed=False)
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["fields"]["policiesAgreed"], ["Agree to the BIOTech Futures policies to continue."])
        teammate = User.objects.get(email="learner1@students.example.test")
        self.assertFalse(teammate.has_usable_password())
        self.assertIsNone(teammate.policies_agreed_at)

        self.assertEqual(self.set_password(token).status_code, 200)
        teammate.refresh_from_db()
        self.assertIsNotNone(teammate.policies_agreed_at)

    def test_first_sign_in_asks_the_same_of_someone_registered_by_others(self):
        body = batch("supervisor_individual")
        self.links(body)
        student = User.objects.get(email=body["payload"]["students"][0]["email"])
        client = APIClient()
        client.force_login(student)
        refused = client.post("/api/v1/set-password/", {"password": "a-good-password"}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("policiesAgreed", refused.data["fields"])
        student.refresh_from_db()
        self.assertFalse(student.has_usable_password())

        response = client.post(
            "/api/v1/set-password/", {"password": "a-good-password", "policiesAgreed": True}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        student.refresh_from_db()
        self.assertTrue(student.check_password("a-good-password"))
        self.assertIsNotNone(student.policies_agreed_at)
        # Read with their details, so the page knows not to ask again.
        self.assertTrue(client.get("/api/v1/users/me/").data["policies_agreed_at"])

    def test_not_asked_of_an_admin_or_someone_who_agreed_registering(self):
        admin = User.objects.create_user(email="first.admin@example.test", first_name="First", last_name="Admin")
        RoleAssignmentHistory.objects.create(
            user=admin, role=Roles.objects.get(role_name="admin"),
            valid_from=timezone.now() - timedelta(days=1), valid_to=timezone.now() + timedelta(days=30),
        )
        self.assertFalse(needs_policies(admin))
        # The person filling in a team's form agreed on it.
        body = batch("student_team")
        self.links(body)
        self.assertFalse(needs_policies(User.objects.get(email=body["payload"]["students"][0]["email"])))
        self.assertTrue(needs_policies(User.objects.get(email=body["payload"]["students"][1]["email"])))

    def test_a_teammate_is_emailed_a_link_but_not_the_one_who_registered_them(self):
        body = batch("student_team")
        links = self.links(body)
        first, second = (item["email"] for item in body["payload"]["students"])
        self.assertIsNone(links[first])
        self.assertTrue(links[second].startswith(f"{settings.FRONTEND_BASE_URL}/#/register/password?token="))

    def test_every_student_a_supervisor_or_an_admin_registers_is_too(self):
        body = batch("supervisor_group")
        links = self.links(body)
        for item in body["payload"]["students"]:
            self.assertTrue(links[item["email"]], item["email"])
        # Not the supervisor's own confirmation.
        self.assertIsNone(links["manager@example.test"])

        body = batch("supervisor_individual", offset=10)
        body["payload"]["supervisorEmail"] = "manager@example.test"
        links = self.links(body, client=self.staff_client)
        self.assertTrue(links[body["payload"]["students"][0]["email"]])

    def test_a_teammate_without_a_guardian_just_sets_a_password_and_is_asked_next(self):
        token = self.token(self.teammate_link())
        check = self.check(token)
        self.assertEqual((check.status_code, check.data), (200, {"needsPolicies": True}))

        response = self.set_password(token)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["signedIn"])
        teammate = User.objects.get(email="learner1@students.example.test")
        self.assertTrue(teammate.check_password("a-good-password"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), teammate.pk)
        # Used: the link's done with.
        self.assertEqual(self.check(token).status_code, 400)

        # Then their guardian, who's emailed the consent form; not their own email.
        self.assertTrue(self.client.get("/api/v1/users/me/").data["needs_guardian"])
        url = "/api/v1/users/me/guardian/"
        guardian = {"first_name": "Pat", "last_name": "Example", "email": "Pat@Guardians.example.test"}
        own = self.client.put(url, {**guardian, "email": teammate.email}, format="json")
        self.assertEqual(own.status_code, 400)
        self.assertIn("email", own.data["fields"])
        with patch("apps.users.views.email_new_guardian") as consent:
            saved = self.client.put(url, guardian, format="json")
        self.assertEqual((saved.status_code, saved.data["needs_guardian"]), (200, False))
        profile = StudentProfile.objects.get(user=teammate)
        self.assertEqual(
            (profile.pg_first_name, profile.pg_last_name, profile.pg_email),
            ("Pat", "Example", "pat@guardians.example.test"),
        )
        consent.assert_called_once_with(profile)

    def test_a_guardian_we_have_or_who_gave_permission_isnt_asked_for(self):
        body = batch("student_team", 3)
        body["payload"]["students"][1].update(guardianDeferred=False)
        body["payload"]["students"][1]["guardian"] = student(100, deferred=False)["guardian"]
        self.links(body)
        first, given, missing = (User.objects.get(email=item["email"]) for item in body["payload"]["students"])
        self.assertEqual([needs_guardian(user) for user in (first, given, missing)], [False, False, True])
        # Saving one would take the permission back.
        StudentProfile.objects.filter(user=missing).update(
            has_join_permission=True, parent_guardian_flag=True,
            pg_first_name=missing.first_name, pg_last_name=missing.last_name,
        )
        self.assertFalse(needs_guardian(missing))
        self.assertFalse(needs_guardian(User.objects.get(email="manager@example.test")))

    def works_after(self, token, days) -> bool:
        """Whether a link sent now still opens in ``days``, as its token's
        age is counted."""
        with patch("django.core.signing.time.time", return_value=time.time() + days * 24 * 60 * 60):
            return self.check(token).status_code == 200

    def deadline(self, days):
        """Submissions close in ``days``, counted from time.time() as the
        link's age is: the moved-clock runs move timezone.now() but not it."""
        Deadline.objects.all().delete()
        closes_at = datetime.fromtimestamp(time.time(), tz=dt_timezone.utc) + timedelta(days=days)
        # In the year in progress, however late in it this runs.
        ChallengeYear.objects.update_or_create(year=timezone.localtime(closes_at).year)
        return Deadline.objects.create(closes_at=closes_at, is_active=True)

    def test_the_link_works_until_submissions_close(self):
        token = self.token(self.teammate_link())
        deadline = self.deadline(100)
        self.assertTrue(self.works_after(token, 99))
        self.assertFalse(self.works_after(token, 101))
        # The deadline moved: links already sent move with it.
        deadline.closes_at += timedelta(days=30)
        deadline.save()
        self.assertTrue(self.works_after(token, 129))
        self.assertFalse(self.works_after(token, 131))

        with patch("django.core.signing.time.time", return_value=time.time() + 131 * 24 * 60 * 60):
            expired = self.check(token)
            self.assertEqual(self.set_password(token).status_code, 400)
        self.assertEqual(
            expired.data["error"], "This link to set your password has expired. Sign in with your email to set one.",
        )

    def test_the_link_works_two_weeks_at_least(self):
        token = self.token(self.teammate_link())
        self.deadline(3)
        self.assertTrue(self.works_after(token, 13))
        self.assertFalse(self.works_after(token, 15))

    def test_with_no_deadline_for_the_year_yet_only_a_year_stops_it(self):
        token = self.token(self.teammate_link())
        self.assertTrue(self.works_after(token, 364))
        self.assertFalse(self.works_after(token, 366))
        # Last year's, before this year's is set, isn't this year's.
        deadline = self.deadline(-1)
        ChallengeYear.objects.update_or_create(year=timezone.localtime(deadline.closes_at).year + 1)
        self.assertTrue(self.works_after(token, 364))

    def test_each_email_to_someone_registered_by_others_has_the_button(self):
        link = "https://portal.test/#/register/password?token=abc"
        context = {"First_Name": "Ben", "YEAR": "2026", "SUPERVISOR_NAME": "Sam Lee"}
        for key in ("registration_by_teammate", "registration_by_supervisor", "registration_by_admin"):
            with self.subTest(key):
                html = render_system_email(key, {**context, "SET_PASSWORD_URL": link}).html
                self.assertIn(f'href="{link}"', html)
                self.assertIn("Set your password", html)
                self.assertNotIn("The link works", html)

    def test_system_emails_test_sends_carry_a_link_that_sets_no_ones_password(self):
        from apps.admin.services.system_email_recipients import recipient_context

        body = batch("student_team")
        self.links(body)
        teammate = User.objects.get(email=body["payload"]["students"][1]["email"])
        for key in ("registration_by_teammate", "registration_by_supervisor", "registration_by_admin"):
            with self.subTest(key):
                link = recipient_context(key, str(teammate.pk))["SET_PASSWORD_URL"]
                self.assertEqual(self.token(link), "sample")
                self.assertEqual(self.check("sample").status_code, 400)
