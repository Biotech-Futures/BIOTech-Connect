"""Failed Sending Emails > QuickEmailVerification: the email checks that
failed, and their part in the count on its button."""
from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.users.email_verification import verify_email
from apps.users.models import AdminScope, EmailVerificationRequest, User

URL = "/api/v1/admin/email-log/email-checks/"
UNSEEN = "/api/v1/admin/email-log/unseen/"


@override_settings(QEV_API_KEY="free-key", QEV_PAID_API_KEY="", QEV_USE_SANDBOX=False)
class FailedEmailChecksTests(TestCase):
    def setUp(self):
        admin = User.objects.create_user(email="admin@example.test", password="a-good-password")
        AdminScope.objects.create(user=admin)
        self.client = APIClient()
        self.client.force_login(admin)

    def failed(self, outcome, minutes_ago=0, key="free"):
        return EmailVerificationRequest.objects.create(
            key=key, outcome=outcome, requested_at=timezone.now() - timedelta(minutes=minutes_ago),
        )

    def listed(self):
        return [(row["reason"], row["key"]) for row in self.client.get(URL).data["data"]["failures"]]

    def test_each_failure_newest_first_and_no_answers(self):
        for minutes, outcome in enumerate((
            "valid", "out_of_credit", "request_timeout", "invalid", "connection_error", "http_401", "http_429",
            "http_500", "bad_response", "unknown",
        )):
            self.failed(outcome, minutes, key="paid" if outcome == "out_of_credit" else "free")
        self.assertEqual(self.listed(), [
            ("Out of credits", "Paid"),
            ("QuickEmailVerification didn't answer in time", "Free"),
            ("QuickEmailVerification couldn't be reached", "Free"),
            ("The key was refused", "Free"),
            ("Too many requests at once", "Free"),
            ("QuickEmailVerification had a problem (error 500)", "Free"),
            ("QuickEmailVerification had a problem", "Free"),
        ])

    def test_a_wrong_key_is_listed_and_counted_until_its_seen(self):
        with patch("apps.users.email_verification.requests.get", return_value=Mock(status_code=401, headers={})):
            verify_email("amy@example.com")
        self.assertEqual(self.listed(), [("The key was refused", "Free")])
        self.assertEqual(self.client.get(UNSEEN).data["data"]["unseen"], 1)
        self.assertEqual(self.client.post(UNSEEN).data["data"]["unseen"], 0)
        # Seen, it's still listed.
        self.assertEqual(len(self.listed()), 1)

    def test_the_free_key_running_out_isnt_one_while_the_paid_key_takes_over(self):
        self.failed("out_of_credit")
        self.assertEqual(len(self.listed()), 1)
        with override_settings(QEV_PAID_API_KEY="paid-key"):
            self.assertEqual(self.listed(), [])
            self.assertEqual(self.client.get(UNSEEN).data["data"]["unseen"], 0)

    def test_says_when_no_key_is_set(self):
        self.assertTrue(self.client.get(URL).data["data"]["configured"])
        with override_settings(QEV_API_KEY=""):
            self.assertFalse(self.client.get(URL).data["data"]["configured"])

    def test_only_admins(self):
        self.assertIn(APIClient().get(URL).status_code, (401, 403))
