"""Upload student details making groups: the rows with the same Group."""
import uuid

from django.test import TestCase

from apps.groups.models import GroupInterest, GroupMembership
from apps.users.models import RegistrationStudent, RegistrationSubmission, User, UserInterest
from tests.apps.users.test_registration_latelink import INTAKE
from tests.apps.users.test_registration_multi_student import MultiStudentSetup, batch

GROUPS = "/api/v1/users/supervised-groups/"


def areas(queryset):
    return set(queryset.values_list("interest__interest_desc", flat=True))


class SheetGroupTests(MultiStudentSetup, TestCase):
    def upload(self, groups, count=6, journey="supervisor_csv"):
        body = batch(journey, count)
        body["payload"]["groups"] = [
            {"label": label, "students": places, "interests": interests} for label, places, interests in groups
        ]
        return self.post_batch(body)

    def person(self, place):
        return User.objects.get(email=f"learner{place}@students.example.test")

    def test_each_group_is_made_with_its_students_and_areas(self):
        response = self.upload([("Team A", [0, 4], ["Space"]), ("2", [1, 2, 3], ["Engineering", "Space"])])
        self.assertEqual(response.status_code, 201, response.data)

        groups = [GroupMembership.objects.get(user=self.person(place), left_at=None).group for place in (0, 1)]
        for group, places, interests in ((groups[0], [0, 4], {"Space"}), (groups[1], [1, 2, 3], {"Engineering", "Space"})):
            self.assertTrue(group.group_name.startswith("BTF"))
            members = GroupMembership.objects.filter(group=group, membership_role="student", left_at=None)
            self.assertEqual(set(members.values_list("user", flat=True)), {self.person(place).pk for place in places})
            self.assertEqual(areas(GroupInterest.objects.filter(group=group)), interests)
            for place in places:
                self.assertEqual(areas(UserInterest.objects.filter(user=self.person(place))), interests)
        self.assertNotEqual(*groups)
        # The one left is on their own, with their own.
        self.assertFalse(GroupMembership.objects.filter(user=self.person(5)).exists())
        self.assertEqual(areas(UserInterest.objects.filter(user=self.person(5))), {"Biotechnology"})
        self.assertIsNone(RegistrationSubmission.objects.get().group)
        self.assertEqual(
            list(RegistrationStudent.objects.order_by("position").values_list("group", flat=True)),
            [groups[0].pk, groups[1].pk, groups[1].pk, groups[1].pk, groups[0].pk, None],
        )

    def test_my_groups_shows_them_as_the_supervisor_registered(self):
        self.assertEqual(self.upload([("A", [0, 1], ["Space"])]).status_code, 201)
        [listed] = self.supervisor_client.get(GROUPS).json()
        self.assertEqual((listed["registered_by"], listed["placed"]), ("supervisor", False))
        # A student taken out goes back with Create all groups.
        self.supervisor_client.delete(
            f"{GROUPS}{listed['id']}/members/", {"user_ids": [self.person(0).pk]}, format="json",
        )
        [placed] = self.supervisor_client.post(f"{GROUPS}place/", {"registered_by": "supervisor"}, format="json").json()
        students = {member["id"] for member in placed["members"] if member["role"] == "student"}
        self.assertEqual(students, {self.person(0).pk, self.person(1).pk})

    def test_a_group_that_isnt_right_saves_nothing(self):
        for groups, field, message in (
            ([("Team A", [0], ["Space"])], "groups.0.students", "Team A has 1 student. A group needs 2 to 5."),
            ([("A", [0, 1, 2, 3, 4, 5], ["Space"])], "groups.0.students", "A has 6 students. A group needs 2 to 5."),
            ([("A", [0, 1], [])], "groups.0.interests", "Enter Group's Area(s) of Interest for A."),
            ([("A", [0, 1], ["Space"]), ("B", [1, 2], ["Space"])], "groups.1.students", "A student in B is in another group too."),
            ([("A", [0, 0], ["Space"])], "groups.0.students", "A has a student who isn't in this registration."),
            ([("A", [0, 9], ["Space"])], "groups.0.students", "A has a student who isn't in this registration."),
        ):
            with self.subTest(message=message):
                response = self.upload(groups)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["fields"][field], [message])
        self.assertFalse(User.objects.filter(email__startswith="learner").exists())

    def test_checked_without_saving(self):
        def check(body, client=None):
            return (client or self.supervisor_client).post(
                f"{INTAKE}?check=1", body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
            )

        body = batch("supervisor_csv", 3)
        body["payload"]["students"][1]["school"] = "University of Sydney"
        # Refused as saving them would be, until its warning's confirmed.
        warned = check(body)
        self.assertEqual(warned.status_code, 400)
        self.assertEqual(
            [warning["override_field"] for warning in warned.data["warnings"]],
            ["students.1.overrides.ConfirmSchoolOverride"],
        )
        body["payload"]["students"][1]["overrides"] = {"ConfirmSchoolOverride": True}
        self.assertEqual((check(body).status_code, check(body).data), (200, {"ok": True}))
        self.assertFalse(User.objects.filter(email__startswith="learner").exists())
        self.assertFalse(RegistrationSubmission.objects.exists())
        # Only a spreadsheet: nothing else is saved by mistake either.
        for journey in ("student_individual", "supervisor_group"):
            client = self.client if journey == "student_individual" else None
            self.assertEqual(check(batch(journey), client).status_code, 400)
        self.assertFalse(User.objects.filter(email__startswith="learner").exists())

    def test_only_a_spreadsheet_makes_several(self):
        self.assertEqual(self.upload([("A", [0, 1], ["Space"])], 2, "supervisor_group").status_code, 400)

    def test_an_upload_with_no_groups_is_as_it_was(self):
        self.assertEqual(self.post_batch(batch("supervisor_csv", 2)).status_code, 201)
        self.assertFalse(GroupMembership.objects.filter(membership_role="student").exists())
