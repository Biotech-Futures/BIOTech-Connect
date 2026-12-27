"""An API client that confirms a registration's email address as its page
does: asked for the code (202), it sends the same registration again with the
one it was emailed (apps.users.registration_code). For tests about anything
but the code; test_registration_code covers that."""
from rest_framework.test import APIClient

from apps.users.models import RegistrationEmailCode


class ConfirmingClient(APIClient):
    def post(self, path, data=None, format=None, content_type=None, follow=False, **extra):
        response = super().post(path, data, format=format, content_type=content_type, follow=follow, **extra)
        asked = getattr(response, "data", None)
        if response.status_code != 202 or not isinstance(asked, dict) or "confirmEmail" not in asked:
            return response
        for part in (data or {}).values():
            # A photo, read once already.
            if hasattr(part, "seek"):
                part.seek(0)
        code = RegistrationEmailCode.objects.get(email=asked["confirmEmail"]["email"]).code
        return super().post(
            path, data, format=format, content_type=content_type, follow=follow,
            **{**extra, "HTTP_X_REGISTRATION_CODE": code},
        )
