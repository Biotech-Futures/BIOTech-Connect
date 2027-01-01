from django.db import models


class RegistrationEmailCode(models.Model):
    """The code emailed to someone registering themselves, to confirm their
    address before anything is saved (apps.users.registration_code). One for
    each address, deleted once it's used, and otherwise a day after it
    expires: there's no account yet, so nothing else is kept of them."""

    email = models.EmailField(unique=True)
    code = models.CharField(max_length=6)
    # When they first pressed Submit: registration may close while they wait.
    started_at = models.DateTimeField()
    # This code's (a new one replaces it), and when it was last emailed.
    created_at = models.DateTimeField()
    sent_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "registration_email_code"
        verbose_name = "Registration Email Code"
        verbose_name_plural = "Registration Email Codes"

    def __str__(self):
        return f"Registration code, expires {self.expires_at:%Y-%m-%d %H:%M}"
