"""Admin > Users, all four tabs, looking back at an earlier challenge year:
who was in it, as Start new year noted them, and this year's without those
who haven't come back."""
from datetime import timedelta
from importlib import import_module
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.announcements.models import Announcement
from apps.common.storage import get_profile_image_storage, reset_managed_storage_caches
from apps.events.models import EventRsvp, Events
from apps.groups.models import GroupMembership, Groups
from apps.management.models import ChallengeYear, ChallengeYearMember
from apps.management.services.new_year import _content, _people
from apps.resources.models import RoleAssignmentHistory, Roles
from apps.users.models import AdminScope, MentorProfile, StudentProfile, SupervisorProfile
from apps.users.profile_images import remove_profile_image, save_profile_image

User = get_user_model()
USERS, MENTORS = "/api/v1/admin/user/", "/api/v1/admin/mentor/"


class PastPeopleTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin@example.com", password="pw", is_staff=True)
        AdminScope.objects.create(user=self.admin)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.now = timezone.now()
        for name in ("Sam", "Stu"):
            self.person(name, "student", 2026)
        self.person("Out", "student", 2026, account_status="deactivated", is_active=False)
        self.person("Mia", "mentor")
        self.person("Sue", "supervisor")
        group = Groups.objects.create(
            group_name="BTF09", year=2026, created_at=self.now - timedelta(days=9),
        )
        for name, role in (("Sam", "student"), ("Mia", "mentor")):
            GroupMembership.objects.create(
                group=group, user=User.objects.get(first_name=name), membership_role=role,
                joined_at=self.now - timedelta(days=9),
            )
        # 2026 ends: the parts of Start new year that put its people and groups away.
        ChallengeYear.objects.create(year=2027)
        _people(self.admin, 2026, self.now)
        _content(self.now)
        # Sam is back for 2027, and Nia is new.
        sam = User.objects.get(first_name="Sam")
        sam.activate()
        StudentProfile.objects.filter(user=sam).update(challenge_year=2027)
        self.person("Nia", "student", 2027)

    def person(self, name, role, challenge_year=None, **fields):
        user = User.objects.create_user(email=f"{name.lower()}@example.com", first_name=name, password="pw", **fields)
        RoleAssignmentHistory.objects.create(
            user=user, role=Roles.objects.get_or_create(role_name=role)[0], valid_from=self.now - timedelta(days=30),
        )
        if role == "student":
            StudentProfile.objects.create(
                user=user, school_name="High", year_lvl="9", pg_first_name="Pat", pg_last_name="Parent",
                challenge_year=challenge_year,
            )
        elif role == "mentor":
            MentorProfile.objects.create(user=user, institution="UNSW", mentor_reason="Hi", max_group_count=3)
        else:
            SupervisorProfile.objects.create(user=user, school_name="High")
        return user

    def names(self, url=USERS, **query):
        response = self.client.get(url, {"limit": 50, **query})
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data["data"]
        return sorted(row["firstName"] for row in (data["items"] if isinstance(data, dict) else data) if row["email"] != self.admin.email)

    def test_a_past_year_lists_everyone_who_was_in_it_by_role_back_since_or_not(self):
        self.assertEqual(self.names(year=2026), ["Mia", "Out", "Sam", "Stu", "Sue"])
        self.assertEqual(self.names(year=2026, role="student"), ["Out", "Sam", "Stu"])
        self.assertEqual(self.names(year=2026, role="supervisor"), ["Sue"])
        self.assertEqual(self.names(MENTORS, year=2026), ["Mia"])
        self.assertEqual(self.names(year=2025), [])

    def test_this_year_leaves_out_those_who_havent_come_back(self):
        self.assertEqual(self.names(thisYear="true"), ["Nia", "Sam"])
        self.assertEqual(self.names(MENTORS, thisYear="true"), [])
        # Deactivated after coming back, Sam is still this year's.
        User.objects.get(first_name="Sam").deactivate()
        self.assertEqual(self.names(thisYear="true"), ["Nia", "Sam"])

    def test_other_lists_are_of_everyone_as_they_were(self):
        self.assertEqual(self.names(), ["Mia", "Nia", "Out", "Sam", "Stu", "Sue"])
        self.assertEqual(self.names(MENTORS), ["Mia"])

    def _add(self, **fields):
        with mock.patch("apps.users.guardian_reminders.email_registered_guardians") as email:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(USERS, fields, format="json")
        return response, email

    def test_add_user_brings_a_past_account_back_with_what_the_form_has(self):
        stu = User.objects.get(first_name="Stu")
        response, email = self._add(
            email="STU@example.com", firstName="Stu", lastName="Back", role="student", yearLevel=10, schoolName="",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["data"]["id"], stu.pk)
        profile = StudentProfile.objects.select_related("user").get(user=stu)
        # The form's details, and what they had where it was left empty.
        self.assertEqual((profile.user.last_name, profile.year_lvl, profile.school_name), ("Back", "10", "High"))
        self.assertEqual((profile.user.is_active, profile.challenge_year, profile.has_join_permission), (True, 2027, False))
        email.assert_called_once_with([stu.pk])
        self.assertIn("Stu", self.names(thisYear="true"))
        then = self.client.get(f"{USERS}{stu.pk}/", {"year": 2026}).data["data"]
        self.assertEqual((then["lastName"], then["yearLevel"]), ("", 9))

    def test_add_user_brings_back_a_supervisor_and_a_mentor_as_a_supervisor(self):
        for name in ("Sue", "Mia"):
            response, email = self._add(
                email=f"{name.lower()}@example.com", firstName=name, lastName="", role="supervisor", supervisorSchoolName="New High",
            )
            self.assertEqual(response.status_code, 201, response.data)
            user = User.objects.get(email=f"{name.lower()}@example.com")
            self.assertEqual((user.is_active, user.supervisorprofile.school_name), (True, "New High"))
            email.assert_not_called()
        self.assertEqual(self.names(thisYear="true", role="supervisor"), ["Mia", "Sue"])
        self.assertEqual(self.names(MENTORS, year=2026), ["Mia"])

    def test_add_user_still_refuses_what_it_should(self):
        # This year's, or a past one as an admin; and a refused form changes nothing.
        for fields in (
            {"email": "nia@example.com", "role": "student"},
            {"email": "stu@example.com", "role": "admin"},
            {"email": "stu@example.com", "role": "student", "guardianEmail": "stu@example.com"},
        ):
            response, _ = self._add(firstName="X", lastName="Y", **fields)
            self.assertEqual(response.status_code, 400, fields)
        self.assertEqual((User.objects.get(email="stu@example.com").is_active, self.names(thisYear="true")), (False, ["Nia", "Sam"]))

    def test_the_email_box_lets_a_past_account_be_added(self):
        def check(email):
            body = {"fields": [{"field": "email", "kind": "account", "email": email}]}
            with mock.patch("apps.admin.user_email_check.mailbox_warning", return_value=None):
                return self.client.post(f"{USERS}email-check/", body, format="json").data["results"]["email"]

        self.assertNotEqual(check("stu@example.com").get("severity"), "hard")
        self.assertEqual(check("nia@example.com")["severity"], "hard")

    def test_the_group_they_were_in_then(self):
        rows = {row["firstName"]: row for row in self.client.get(USERS, {"year": 2026, "limit": 50}).data["data"]["items"]}
        self.assertEqual((rows["Sam"]["groupName"], rows["Sam"]["groupId"]), ("BTF09", None))
        self.assertIsNone(rows["Stu"]["groupName"])
        self.assertEqual(self.names(year=2026, role="student", inGroup="yes"), ["Sam"])
        self.assertEqual(self.client.get(MENTORS, {"year": 2026}).data["data"][0]["currentAssignedCount"], 1)

    def _come_back_changed(self):
        """Sam and Mia register for 2027 with other details."""
        sam, mia = User.objects.get(first_name="Sam"), User.objects.get(first_name="Mia")
        User.objects.filter(pk=sam.pk).update(last_name="New", email="sam.new@example.com")
        StudentProfile.objects.filter(user=sam).update(
            school_name="Other High", year_lvl="10", pg_first_name="Gran", pg_email="gran@example.com",
        )
        mia.activate()
        MentorProfile.objects.filter(user=mia).update(institution="Melbourne", max_group_count=1)
        return sam, mia

    def test_a_past_year_shows_their_details_as_they_were_then(self):
        sam, _ = self._come_back_changed()
        then = next(row for row in self.client.get(USERS, {"year": 2026, "limit": 50}).data["data"]["items"] if row["id"] == sam.pk)
        now = next(row for row in self.client.get(USERS, {"thisYear": "true"}).data["data"]["items"] if row["id"] == sam.pk)
        shown = ("email", "lastName", "schoolName", "yearLevel", "guardianFirstName")
        self.assertEqual([then[key] for key in shown], ["sam@example.com", "", "High", 9, "Pat"])
        self.assertEqual([now[key] for key in shown], ["sam.new@example.com", "New", "Other High", 10, "Gran"])
        # Opened on their own, and in their group, the same.
        one = self.client.get(f"{USERS}{sam.pk}/", {"year": 2026}).data["data"]
        self.assertEqual([one[key] for key in shown], [then[key] for key in shown])
        self.assertEqual(self.client.get(f"{USERS}{sam.pk}/").data["data"]["schoolName"], "Other High")
        self.assertEqual(self.client.get(f"{USERS}{self.admin.pk}/", {"year": 2026}).status_code, 404)
        group = self.client.get("/api/v1/admin/group/", {"year": 2026}).data["data"]["items"][0]
        self.assertEqual([member["email"] for member in group["members"]], ["sam@example.com"])

    def test_a_past_year_is_searched_and_sorted_by_what_they_were(self):
        self._come_back_changed()
        self.assertEqual(self.names(year=2026, search="sam.new"), [])
        self.assertEqual(self.names(year=2026, search="sam@example"), ["Sam"])
        self.assertEqual(self.names(year=2026, search="btf09"), ["Mia", "Sam"])
        by_year = self.client.get(USERS, {"year": 2026, "role": "student", "sortBy": "yearLevel", "limit": 1}).data["data"]
        self.assertEqual((by_year["total"], len(by_year["items"]), by_year["hasMore"]), (3, 1, True))

    def test_a_past_mentor_is_as_they_were(self):
        self._come_back_changed()
        then = self.client.get(MENTORS, {"year": 2026}).data["data"][0]
        self.assertEqual((then["institution"], then["maxGroupCount"], then["currentAssignedCount"]), ("UNSW", 3, 1))
        now = self.client.get(MENTORS, {"thisYear": "true"}).data["data"][0]
        self.assertEqual((now["institution"], now["currentAssignedCount"]), ("Melbourne", 0))

    def test_the_years_there_are(self):
        self.assertEqual(self.client.get(USERS, {"thisYear": "true"}).data["data"]["past_years"], [2026])
        self.assertEqual(self.client.get(USERS, {"search": "nobody"}).data["data"]["past_years"], [2026])
        self.assertEqual(self.client.get(MENTORS).data["past_years"], [2026])

    def test_everything_matching_stays_within_the_year_shown(self):
        """Select all, then delete or deactivate: never someone not on the list."""
        for filters, gone in (({"thisYear": True, "role": "student"}, {"Nia", "Sam"}), ({"year": 2026}, {"Mia", "Out", "Sam", "Stu", "Sue"})):
            with mock.patch("apps.admin.services.user.bulk_delete_users", return_value={"msg": "", "data": None}) as delete:
                self.client.post(
                    f"{USERS}bulk-delete/", {"selectAll": True, "filters": filters, "userIds": []}, format="json",
                )
            self.assertEqual(set(User.objects.filter(pk__in=delete.call_args.args[0]).values_list("first_name", flat=True)), gone)

    def test_a_past_account_cant_be_changed_until_they_come_back(self):
        stu, mia, sue, sam = (User.objects.get(first_name=name) for name in ("Stu", "Mia", "Sue", "Sam"))
        refused = (
            self.client.put(f"{USERS}{stu.pk}/", {"firstName": "X"}, format="json"),
            self.client.delete(f"{USERS}{stu.pk}/profile-image/"),
            self.client.post(f"{USERS}{sue.pk}/supervisees/", {}, format="json"),
            self.client.post(f"{USERS}{stu.pk}/guardian-consent-request/", {}, format="json"),
        )
        self.assertEqual([response.status_code in (400, 404) for response in refused], [True] * 4, refused)
        self.assertIn("earlier challenge year", refused[0].data["msg"])
        # Sam came back: this year's, so as anyone else.
        self.assertEqual(self.client.put(f"{USERS}{sam.pk}/", {"firstName": "Samuel"}, format="json").status_code, 200)

    def _then(self, name):
        user = User.objects.get(first_name=name)
        return self.client.get(f"{USERS}{user.pk}/", {"year": 2026}).data["data"]

    def _edit_then(self, user, payload):
        with self.captureOnCommitCallbacks(execute=True) as after_saving:
            response = self.client.put(f"{USERS}{user.pk}/?year=2026", payload, format="json")
        return response, after_saving

    def test_a_past_years_details_are_corrected_there_and_nowhere_else(self):
        """Back this year or not: only the copy kept of 2026 changes."""
        sam, mia = self._come_back_changed()
        stu = User.objects.get(first_name="Stu")
        for user in (sam, stu):
            response, after_saving = self._edit_then(user, {
                "firstName": "Fixed", "schoolName": "Right High", "yearLevel": 11, "interests": ["Biotechnology"],
                "guardianFirstName": "Gail", "guardianLastName": "Guard", "guardianEmail": "gail@example.com",
            })
            self.assertEqual(response.status_code, 200, response.data)
            row = response.data["data"]
            self.assertEqual(
                (row["firstName"], row["schoolName"], row["yearLevel"], row["interests"], row["guardianEmail"]),
                ("Fixed", "Right High", 11, ["Biotechnology"], "gail@example.com"),
            )
            self.assertEqual(after_saving, [])
        self.assertEqual(self.names(year=2026, search="right"), [])
        self.assertEqual(self.names(year=2026, search="fixed"), ["Fixed", "Fixed"])
        # This year's Sam, and Stu's own account, are as they were.
        sam.refresh_from_db(), stu.refresh_from_db()
        self.assertEqual((sam.first_name, sam.studentprofile.school_name, sam.studentprofile.year_lvl), ("Sam", "Other High", "10"))
        self.assertEqual((stu.first_name, stu.studentprofile.pg_first_name, stu.is_active), ("Stu", "Pat", False))
        # What isn't in the change is as it was then, not as it is now.
        self.assertEqual(self._then("Sam")["email"], "sam@example.com")

    def test_the_same_value_as_now_is_still_kept(self):
        sam, _ = self._come_back_changed()
        self._edit_then(sam, {"schoolName": "Other High"})
        self.assertEqual((self._then("Sam")["schoolName"], self._then("Sam")["yearLevel"]), ("Other High", 9))

    def test_a_past_mentor_and_supervisor_even_with_another_role_since(self):
        _, mia = self._come_back_changed()
        response, _ = self._edit_then(mia, {"mentorInstitution": "Monash", "mentorMaxGroupCount": 2})
        self.assertEqual(response.status_code, 200, response.data)
        then = self.client.get(MENTORS, {"year": 2026}).data["data"][0]
        self.assertEqual((then["institution"], then["maxGroupCount"], then["remainingCapacity"]), ("Monash", 2, 1))
        self.assertEqual(MentorProfile.objects.get(user=mia).institution, "Melbourne")
        # Sue is a mentor this year: her 2026 is still a supervisor's.
        self._add(email="sue@example.com", firstName="Sue", lastName="", role="mentor", mentorInstitution="UTS",
                  mentorReason="Hi", mentorMaxGroupCount=1)
        sue = User.objects.get(first_name="Sue")
        response, _ = self._edit_then(sue, {"supervisorSchoolName": "Fixed High"})
        self.assertEqual((response.data["data"]["role"], response.data["data"]["schoolName"]), ("supervisor", "Fixed High"))
        self.assertTrue(MentorProfile.objects.filter(user=sue).exists())

    def test_the_photo_they_had_is_kept_for_that_year(self):
        def image(colour):
            data = BytesIO()
            Image.new("RGB", (4, 4), colour).save(data, "PNG")
            return SimpleUploadedFile("me.png", data.getvalue(), content_type="image/png")

        root = self.enterContext(TemporaryDirectory(prefix="biotech-past-photo-test-"))
        self.enterContext(override_settings(MEDIA_ROOT=root, USE_AZURE_BLOB_STORAGE=False))
        reset_managed_storage_caches()
        self.addCleanup(reset_managed_storage_caches)
        storage = get_profile_image_storage()
        nia = User.objects.get(first_name="Nia")
        old = save_profile_image(user=nia, uploaded_file=image("red"))
        _people(self.admin, 2027, self.now)
        ChallengeYear.objects.create(year=2028)
        nia.refresh_from_db()

        def then():
            return self.client.get(f"{USERS}{nia.pk}/", {"year": 2027}).data["data"]["profileImageUrl"]

        self.assertIn(old, then())
        # A new photo, then none: the one from 2027 stays; the one in between doesn't.
        new = save_profile_image(user=nia, uploaded_file=image("blue"))
        self.assertIn(old, then())
        remove_profile_image(user=nia)
        self.assertIn(old, then())
        self.assertEqual((storage.exists(old), storage.exists(new)), (True, False))
        # One who had none then has none there, whatever they add since.
        sam = User.objects.get(first_name="Sam")
        added = save_profile_image(user=sam, uploaded_file=image("green"))
        self.assertIsNone(self.client.get(f"{USERS}{sam.pk}/", {"year": 2027}).data["data"]["profileImageUrl"])
        # Deleting the account deletes both.
        with self.captureOnCommitCallbacks(execute=True):
            for user in (nia, sam):
                self.assertLess(self.client.delete(f"{USERS}{user.pk}/").status_code, 300)
        self.assertEqual((storage.exists(old), storage.exists(added)), (False, False))

    def test_a_past_edit_is_checked_as_any_other(self):
        stu = User.objects.get(first_name="Stu")
        for payload in ({"email": "nonsense"}, {"email": "mia@example.com"}, {"guardianEmail": "stu@example.com"}):
            self.assertEqual(self._edit_then(stu, payload)[0].status_code, 400, payload)
        self.assertEqual(self._then("Stu")["email"], "stu@example.com")
        self.assertEqual(self._edit_then(self.admin, {"firstName": "X"})[0].status_code, 400)

    def test_a_past_supervisor_and_their_students_follow_each_other(self):
        stu, sue = User.objects.get(first_name="Stu"), User.objects.get(first_name="Sue")
        self._edit_then(stu, {"supervisorEmail": "sue@example.com"})
        self.assertEqual([student["name"] for student in self._then("Sue")["supervisees"]], ["Stu"])
        self._edit_then(sue, {"firstName": "Susan", "email": "susan@example.com"})
        then = self._then("Stu")
        self.assertEqual((then["supervisorName"], then["supervisorEmail"]), ("Susan", "susan@example.com"))
        self.assertEqual([student["name"] for student in self._then("Sue")["supervisees"]], ["Stu"])

    def test_a_past_group_is_corrected(self):
        group = Groups.objects.get(group_name="BTF09")
        address = f"/api/v1/admin/group/{group.pk}/"
        sam, stu, mia, nia = (User.objects.get(first_name=name) for name in ("Sam", "Stu", "Mia", "Nia"))
        renamed = self.client.put(f"{address}?year=2026", {"name": "BTF77"}, format="json")
        self.assertEqual((renamed.status_code, renamed.data["data"]["name"]), (200, "BTF77"), renamed.data)
        self.assertEqual(self._then("Sam")["groupName"], "BTF77")
        added = self.client.post(f"{address}members/?year=2026", {"userIds": [stu.pk]}, format="json")
        self.assertEqual([member["name"] for member in added.data["data"]["members"]], ["Sam", "Stu"], added.data)
        self.assertEqual(self._then("Stu")["groupName"], "BTF77")
        for user in (sam, mia):
            self.assertEqual(self.client.delete(f"{address}members/{user.pk}/?year=2026").status_code, 200)
        listed = self.client.get("/api/v1/admin/group/", {"year": 2026}).data["data"]["items"][0]
        self.assertEqual(([member["name"] for member in listed["members"]], listed["mentor"]), (["Stu"], None))
        self.assertEqual(self.client.get(MENTORS, {"year": 2026}).data["data"][0]["currentAssignedCount"], 0)
        # Never into a group of this year's: she wasn't there, and he's in one.
        for user in (nia, stu):
            refused = self.client.post(f"{address}members/?year=2026", {"userIds": [user.pk]}, format="json")
            self.assertEqual(refused.status_code, 400)
        self.assertFalse(GroupMembership.objects.filter(left_at__isnull=True).exists())

    def test_past_events_and_announcements_cant_be_changed(self):
        before = self.now - timedelta(days=9)
        event = Events.objects.create(
            event_name="Old", location="Hall", start_datetime=before, ends_datetime=before + timedelta(hours=1),
            year=2026, deleted_at=self.now, archived_at=self.now,
        )
        rsvp = EventRsvp.objects.create(event=event, user=User.objects.get(first_name="Sam"), rsvp_status="accepted")
        post = Announcement.objects.create(
            author_user=self.admin, title="Old", body="Hi", visibility_scope="global", published_at=before,
            year=2026, archived_at=self.now,
        )
        events, posts = "/api/v1/admin/event/", f"/api/v1/admin/announcement/{post.pk}/"
        refused = (
            self.client.patch(f"{events}{event.pk}/", {"eventName": "X"}, format="json"),
            self.client.put(f"{events}{event.pk}/", {"eventName": "X"}, format="json"),
            self.client.delete(f"{events}{event.pk}/"),
            self.client.post(f"{events}{event.pk}/rsvp/", {"userId": self.admin.pk, "rsvpStatus": "accepted"}, format="json"),
            self.client.put(f"{events}rsvp/{rsvp.pk}/", {"rsvpStatus": "declined"}, format="json"),
            self.client.patch(posts, {"title": "X"}, format="json"),
            self.client.put(posts, {"title": "X"}, format="json"),
            self.client.delete(posts),
            self.client.patch(f"/announcements/v1/{post.pk}/", {"title": "X"}, format="json"),
            self.client.delete(f"/announcements/v1/{post.pk}/"),
        )
        self.assertFalse([response.status_code for response in refused if response.status_code < 400])
        self.assertEqual(self.client.post(f"{posts}notify/", {}, format="json").data.get("status"), "skipped")
        event.refresh_from_db(), post.refresh_from_db(), rsvp.refresh_from_db()
        self.assertEqual((event.event_name, post.title, rsvp.rsvp_status), ("Old", "Old", "accepted"))

    def test_the_next_year_notes_only_its_own(self):
        _people(self.admin, 2027, self.now)
        noted = ChallengeYearMember.objects.filter(year=2027).values_list("user__first_name", flat=True)
        self.assertEqual(sorted(noted), ["Nia", "Sam"])

    def test_the_migration_notes_a_year_already_over(self):
        ChallengeYearMember.objects.all().delete()
        ChallengeYear.objects.update(started_at=self.now)
        User.objects.exclude(first_name="Nia").update(date_joined=self.now - timedelta(days=30))
        User.objects.filter(first_name="Nia").update(date_joined=self.now + timedelta(days=1))
        import_module("apps.management.migrations.0024_challenge_year_member").note_years_already_over(apps, None)
        self.assertEqual(self.names(year=2026), ["Mia", "Out", "Sam", "Stu", "Sue"])
