"""The emails sent once someone registers (System Emails > Registration), as
the client's Power Automate flows sent them. Sent after the registration is
saved, never for one that's rolled back, and each in the background so
registering doesn't wait on the mail server.

So far: a student registering on their own, including with a late link
(``registration_student``); a student registering a group, or joining one by
its code (``registration_group``), and each teammate they add to it
(``registration_by_teammate``); a supervisor registering
students, to each student (``registration_by_supervisor``) and once to the
supervisor for each registration (``registration_supervisor``); an admin
registering students, to each student, naming the supervisor the admin chose
(``registration_by_admin``); a mentor registering (``registration_mentor``);
a supervisor registering themselves (``registration_new_supervisor``); and a
supervisor a student names, when their account was created for them
(``registration_named_supervisor``).
"""
from __future__ import annotations

from django.conf import settings

from apps.services.system_email import send_system_email
from apps.submissions.services import current_cohort

STUDENT_KEY = "registration_student"
GROUP_KEY = "registration_group"
TEAMMATE_KEY = "registration_by_teammate"
# The same, to a student who already has a password (back for a later year).
RETURNING = "_returning"
SUPERVISOR_KEY = "registration_supervisor"
SUPERVISED_KEY = "registration_by_supervisor"
ADMIN_KEY = "registration_by_admin"
MENTOR_KEY = "registration_mentor"
NEW_SUPERVISOR_KEY = "registration_new_supervisor"
NAMED_SUPERVISOR_KEY = "registration_named_supervisor"

# Each journey's email, to each person it registered.
STUDENT_EMAILS = {
    "student_individual": STUDENT_KEY, "student_team": GROUP_KEY, "mentor": MENTOR_KEY,
    "supervisor": NEW_SUPERVISOR_KEY,
}


def registration_context(user) -> dict:
    """The merge values a registration email carries: who it's to, and the
    challenge year they registered for."""
    return {"First_Name": user.first_name, "YEAR": str(current_cohort())}


def supervisor_context(user) -> dict:
    """A supervisor's, with where they see their students: My Students."""
    return {**registration_context(user), "STUDENTS_URL": f"{settings.FRONTEND_BASE_URL}/#/my-students"}


def names_text(users) -> str:
    """Their names, as a sentence says them: "A", "A and B", "A, B and C"."""
    names = [user.get_full_name() or user.email for user in users]
    return " and ".join(names) if len(names) < 3 else f"{', '.join(names[:-1])} and {names[-1]}"


def named_supervisor_context(supervisor, students) -> dict:
    """A supervisor's a student named: who named them, and My Students."""
    return {**supervisor_context(supervisor), "STUDENT_NAMES": names_text(students)}


def send_named_supervisor_email(supervisor, students) -> None:
    """To the supervisor ``students`` named registering, whose account was
    created for them (``registration_intake.create_nominated_supervisor``)."""
    send_system_email(
        NAMED_SUPERVISOR_KEY, supervisor.email, named_supervisor_context(supervisor, students), background=True,
    )


def supervised_context(user, supervisor) -> dict:
    """A student's, registered by ``supervisor``: who registered them."""
    return {**registration_context(user), "SUPERVISOR_NAME": supervisor.get_full_name() or supervisor.email}


def send_registration_emails(journey: str, users, *, supervisor=None, admin_for=None, group=None) -> None:
    """Each registration email ``journey`` sends, to the people it saved
    (``users``, in their order on the form), and to the ``supervisor`` who
    registered them, if one did. ``admin_for``: an admin registered them,
    for the supervisor of that name. ``group``: the group they made or
    joined, whose code a student group's email carries.

    A student someone else registered (a teammate, and every student a
    supervisor or an admin registers) is sent a link to set their password
    (SET_PASSWORD_URL); one who already has one is sent that email's
    ``_returning`` one, to sign in with it (SIGN_IN_URL). Each template is the
    same for everyone it goes to, so an admin's saved version is too."""
    from .registration_password import emailed_password_url

    def send_registered(key: str, user, context: dict) -> None:
        if user.has_usable_password():
            key, link = key + RETURNING, {"SIGN_IN_URL": f"{settings.FRONTEND_BASE_URL}/#/login"}
        else:
            link = {"SET_PASSWORD_URL": emailed_password_url(user)}
        send_system_email(key, user.email, {**context, **link}, background=True)

    key = STUDENT_EMAILS.get(journey)
    if key:
        # Whoever sent the form, then a group's other members.
        first, *teammates = users
        context = registration_context(first)
        code = {"GROUP_CODE": group.code or ""} if key == GROUP_KEY and group is not None else {}
        send_system_email(key, first.email, {**context, **code}, background=True)
        added_by = first.get_full_name() or first.email
        for user in teammates:
            send_registered(TEAMMATE_KEY, user, {**registration_context(user), **code, "TEAMMATE_NAME": added_by})
    if supervisor is not None:
        # Each student they registered, then the supervisor.
        for user in users:
            send_registered(SUPERVISED_KEY, user, supervised_context(user, supervisor))
        send_system_email(SUPERVISOR_KEY, supervisor.email, supervisor_context(supervisor), background=True)
    if admin_for is not None:
        for user in users:
            send_registered(ADMIN_KEY, user, {**registration_context(user), "SUPERVISOR_NAME": admin_for})
