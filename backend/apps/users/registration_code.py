"""Confirming the email address of someone registering themselves: a student
(on their own, making a group or joining one by its code), a mentor or a
supervisor. Nothing is saved until they do.

Their registration is checked in full as it's submitted. With nothing left to
correct or confirm, and no code given, it's answered ``202
{confirmEmail: {email, sent, resendIn}}`` and a 6-digit code is emailed to them
(System Emails > ``registration_code``). The page asks for the code and sends
the same registration again with it (``X-Registration-Code``): with the right
one it's saved, and its receipt's token sets their password
(``apps.users.registration_password``). Sending it again without a code sends
the code again.

Codes work as sign-in's do (``apps.services.models.LoginToken``): 10 minutes
each, the same code sent again while it lasts (30 minutes at most), a minute
between sends, 5 sends to an address in 15 minutes and 5 wrong codes in 5. A
class registering at school shares one connection, so its limits are higher.
Submitted before registration closes, it can still be confirmed after, for as
long as a first code could last.

Not for students a teammate, their supervisor or an admin registers: they set
their password from a link emailed to them, which confirms their address.
"""
from __future__ import annotations

import hmac
import logging
import math
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from apps.common.pii import email_log_tag
from apps.services.models import (
    LOGIN_OTP_EXPIRY_MINUTES, LOGIN_OTP_MAX_LIFETIME_MINUTES, LOGIN_OTP_MIN_REUSABLE_SECONDS, LoginToken,
)
from config.errors import RegistrationCodeRateLimited

from .models import RegistrationEmailCode

logger = logging.getLogger(__name__)

HEADER = "X-Registration-Code"
EMAIL_KEY = "registration_code"

RESEND_SECONDS = 60
SEND_WINDOW_SECONDS = 15 * 60
SENDS_PER_EMAIL = 5
SENDS_PER_IP = 100
ATTEMPT_WINDOW_SECONDS = 5 * 60
ATTEMPTS_PER_EMAIL = 5
ATTEMPTS_PER_IP = 100

WRONG = "That code isn't right, or it has expired. Use the code in your latest email, or send it again."
TOO_MANY = "Too many wrong codes. Try again in 5 minutes."
NOT_SENT = "There was a problem sending your code. Please contact BIOTech Support."


class EmailCodeNeeded(Exception):
    """Raised by a registration that's ready to save but for its code, so
    nothing of it is. ``send_code`` answers it."""

    def __init__(self, email: str, first_name: str):
        super().__init__("A code is needed to confirm this registration's email address.")
        self.email = email
        self.first_name = first_name


def _live(email: str, now) -> RegistrationEmailCode | None:
    return RegistrationEmailCode.objects.filter(email=email.strip().lower(), expires_at__gt=now).first()


def closed_while_confirming(email: str, window, now) -> bool:
    """Whether registration was open when they submitted, and closed while
    they were confirming their email: they can still finish."""
    row = _live(email, now)
    return (
        row is not None
        and window.is_open(row.started_at)
        and now < row.started_at + timedelta(minutes=LOGIN_OTP_MAX_LIFETIME_MINUTES)
    )


def confirm_email(request, email: str, first_name: str, now) -> None:
    """Called once a registration has nothing left to correct, in the
    transaction that saves it: raises unless it came with the code emailed to
    ``email``, which is then used (if it's saved)."""
    from apps.services.views import _bump_window

    from .views import _client_ip

    email = email.strip().lower()
    code = request.headers.get(HEADER, "").strip()
    if not code:
        raise EmailCodeNeeded(email, first_name)
    email_key, ip_key = f"registration_code_wrong:{email}", f"registration_code_wrong_ip:{_client_ip(request)}"
    if cache.get(email_key, 0) >= ATTEMPTS_PER_EMAIL or cache.get(ip_key, 0) >= ATTEMPTS_PER_IP:
        raise serializers.ValidationError({"emailCode": [TOO_MANY]})
    row = _live(email, now)
    if row is None or not hmac.compare_digest(row.code.encode(), code.encode()):
        for key in (email_key, ip_key):
            _bump_window(key, ATTEMPT_WINDOW_SECONDS)
        logger.warning("registration_code: wrong or expired email_tag=%s", email_log_tag(email))
        raise serializers.ValidationError({"emailCode": [WRONG]})
    row.delete()


def _issue(email: str, now) -> RegistrationEmailCode:
    """The address's code to email now: the one they have, while it has long
    enough left, else a new one."""
    minutes = timedelta(minutes=LOGIN_OTP_EXPIRY_MINUTES)
    with transaction.atomic():
        # Kept a day at most, for those who never finish.
        RegistrationEmailCode.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
        row, created = RegistrationEmailCode.objects.select_for_update().get_or_create(
            email=email,
            defaults={
                "code": LoginToken.generate_token(), "started_at": now, "created_at": now, "sent_at": now,
                "expires_at": now + minutes,
            },
        )
        if created:
            return row
        live = row.expires_at > now
        last = row.created_at + timedelta(minutes=LOGIN_OTP_MAX_LIFETIME_MINUTES)
        until = max(row.expires_at, min(now + minutes, last))
        if not live:
            row.started_at = now
        if not live or (until - now).total_seconds() < LOGIN_OTP_MIN_REUSABLE_SECONDS:
            row.code, row.created_at, until = LoginToken.generate_token(), now, now + minutes
        row.expires_at, row.sent_at = until, now
        row.save()
        return row


def code_context(first_name: str, code: str) -> dict:
    from apps.submissions.services import current_cohort

    return {
        "First_Name": first_name, "YEAR": str(current_cohort()), "OTP_CODE": code,
        "EXPIRY_MINUTES": LOGIN_OTP_EXPIRY_MINUTES,
    }


def send_code(request, needed: EmailCodeNeeded) -> Response:
    """Email the code ``needed`` asks for, and say when it can be sent again
    (``resendIn``, in seconds). Asked for again too soon, it isn't sent
    (``sent``): the one they have still works."""
    from apps.services.system_email import is_email_enabled, send_system_email
    from apps.services.views import _bump_window, _window_retry_after

    from .views import _client_ip

    # Switched off on System Emails.
    if not is_email_enabled(EMAIL_KEY):
        raise serializers.ValidationError({"detail": NOT_SENT})
    email, now = needed.email, timezone.now()
    row, sent = _live(email, now), False
    wait = math.ceil(RESEND_SECONDS - (now - row.sent_at).total_seconds()) if row else 0
    if wait <= 0:
        limits = (
            (f"registration_code_sent:{email}", SENDS_PER_EMAIL),
            (f"registration_code_sent_ip:{_client_ip(request)}", SENDS_PER_IP),
        )
        waits = [_window_retry_after(key, SEND_WINDOW_SECONDS) for key, most in limits if cache.get(key, 0) >= most]
        if waits and row is None:
            raise RegistrationCodeRateLimited(retry_after=max(waits))
        if waits:
            wait = max(waits)
        else:
            code = _issue(email, now).code
            for key, _ in limits:
                _bump_window(key, SEND_WINDOW_SECONDS)
            send_system_email(
                EMAIL_KEY, email, code_context(needed.first_name, code), background=True,
                default_text=(
                    f"Hi {needed.first_name or 'there'},\n\n"
                    f"Enter this code to confirm your email address and finish registering for {settings.BRAND_NAME}: "
                    f"{code}\n"
                    f"It expires in {LOGIN_OTP_EXPIRY_MINUTES} minutes. Don't share it with anyone.\n\n"
                    "If you didn't register, you can ignore this email."
                ),
            )
            logger.info("registration_code: sent email_tag=%s", email_log_tag(email))
            wait, sent = RESEND_SECONDS, True
    return Response({"confirmEmail": {"email": email, "sent": sent, "resendIn": wait}}, status=202)
