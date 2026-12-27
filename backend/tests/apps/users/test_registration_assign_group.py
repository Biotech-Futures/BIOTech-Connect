"""Register one student straight into one of their supervisor's groups
(Assign to Group)."""
from django.test import TestCase
from django.utils import timezone

from apps.groups.models import GroupInterest, GroupMembership, Groups
from apps.users.models import (
    AreasOfInterest, RegistrationSubmission, StudentProfile, SupervisorProfile, User, UserInterest,
)
from tests.apps.users.test_registration_multi_student import MultiStudentSetup, batch

GROUPS = "/api/v1/registration/groups/"


class AssignGroupTests(MultiStudentSetup, TestCase):
    def group(self, students=0, *, supervisor=None, interests=()):
        group = Groups.create_auto_named()
        GroupMembership.objects.create(group=group, user=supervisor or self.supervisor, membership_role="supervisor")
        for index in range(students):
            user = User.objects.create_user(
                email=f"in{group.pk}-{index}@students.example.test", first_name="In", last_name="Group",
            )
            StudentProfile.objects.create(
                user=user, pg_first_name="Pat", pg_last_name="Group", pg_email=f"pg{group.pk}-{index}@example.test",
                school_name="Example High", year_lvl="10",
                supervisor=SupervisorProfile.objects.get(user=supervisor or self.supervisor),
            )
            GroupMembership.objects.create(group=group, user=user, membership_role="student")
        for name in interests:
            interest, _ = AreasOfInterest.objects.get_or_create(interest_desc=name)
            GroupInterest.objects.create(group=group, interest=interest)
        return group

    def register(self, group_id, *, offset=70, client=None, **payload):
        body = batch("supervisor_individual", offset=offset)
        body["payload"].update(group={"groupId": group_id}, **payload)
        return self.submit(body=body, client=client or self.supervisor_client)

    def interests(self, email="learner70@students.example.test"):
        return set(UserInterest.objects.filter(user__email=email).values_list("interest__interest_desc", flat=True))

    def other_supervisor(self):
        user = User.objects.create_user(email="other@example.test", first_name="Other", last_name="Supervisor")
        SupervisorProfile.objects.create(user=user, school_name="Other School")
        return user

    def test_the_student_is_in_the_group_with_its_interests(self):
        group = self.group(4, interests=["Engineering", "Space"])
        response = self.register(group.pk)
        self.assertEqual(response.status_code, 201, response.data)
        student = User.objects.get(email="learner70@students.example.test")
        self.assertTrue(GroupMembership.objects.filter(
            group=group, user=student, membership_role="student", left_at=None,
        ).exists())
        # The group's, not the ones on their form.
        self.assertEqual(self.interests(), {"Engineering", "Space"})
        self.assertTrue(GroupMembership.objects.filter(
            group=group, user=self.supervisor, membership_role="supervisor", left_at=None,
        ).exists())
        # Not a group this registration made: My Groups keeps it where it was.
        self.assertIsNone(RegistrationSubmission.objects.get().group)

    def test_a_group_with_no_interests_leaves_them_their_own(self):
        self.assertEqual(self.register(self.group().pk).status_code, 201)
        self.assertEqual(self.interests(), {"Biotechnology"})

    def test_a_full_group_is_refused_and_nothing_saved(self):
        group = self.group(5)
        response = self.register(group.pk)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data["fields"]["group.groupId"],
            [f"{group.group_name} already has 5 students. Choose another group."],
        )
        self.assertFalse(User.objects.filter(email="learner70@students.example.test").exists())

    def test_the_last_place_goes_once(self):
        group = self.group(4)
        self.assertEqual(self.register(group.pk).status_code, 201)
        self.assertEqual(self.register(group.pk, offset=71).status_code, 400)

    def test_another_supervisors_or_a_deleted_group_is_refused(self):
        theirs = self.group(1, supervisor=self.other_supervisor())
        gone = self.group(1)
        Groups.objects.filter(pk=gone.pk).update(deleted_at=timezone.now())
        for group_id in (theirs.pk, gone.pk, 999999):
            with self.subTest(group=group_id):
                response = self.register(group_id)
                self.assertEqual(response.status_code, 400)
                self.assertIn("group.groupId", response.data["fields"])
        self.assertFalse(User.objects.filter(email="learner70@students.example.test").exists())

    def test_only_register_one_student_can(self):
        group = self.group(1)
        for journey in ("student_individual", "student_team", "supervisor_group"):
            with self.subTest(journey=journey):
                body = batch(journey, offset=80)
                body["payload"]["group"] = {"groupId": group.pk}
                client = self.supervisor_client if journey.startswith("supervisor") else self.client
                self.assertEqual(self.submit(body=body, client=client).status_code, 400)
        self.assertEqual(GroupMembership.objects.filter(group=group, membership_role="student").count(), 1)

    def test_a_supervisor_lists_their_own_groups_with_whats_full(self):
        open_group = self.group(2, interests=["Space"])
        full = self.group(5)
        other = self.other_supervisor()
        self.group(1, supervisor=other)
        listed = self.supervisor_client.get(GROUPS)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json(), [
            {"id": open_group.pk, "name": open_group.group_name, "students": 2, "full": False, "interests": ["Space"]},
            {"id": full.pk, "name": full.group_name, "students": 5, "full": True, "interests": []},
        ])
        # Not another's by asking.
        self.assertEqual(self.supervisor_client.get(GROUPS, {"supervisor": other.email}).json(), listed.json())

    def test_an_admin_lists_and_uses_the_chosen_supervisors(self):
        group = self.group(1)
        self.assertEqual(self.staff_client.get(GROUPS).json(), [])
        listed = self.staff_client.get(GROUPS, {"supervisor": self.supervisor.email.upper()}).json()
        self.assertEqual([item["id"] for item in listed], [group.pk])
        other = self.other_supervisor()
        # The student's supervisor's groups only.
        refused = self.register(group.pk, client=self.staff_client, supervisorEmail=other.email)
        self.assertEqual(refused.status_code, 400)
        saved = self.register(group.pk, client=self.staff_client, supervisorEmail=self.supervisor.email)
        self.assertEqual(saved.status_code, 201, saved.data)

    def test_only_a_supervisor_or_an_admin_lists_groups(self):
        self.assertIn(self.client.get(GROUPS).status_code, (401, 403))
        student = User.objects.create_user(email="student@example.test", first_name="A", last_name="Student")
        student.activate()
        self.client.force_login(student)
        self.assertEqual(self.client.get(GROUPS).status_code, 403)
