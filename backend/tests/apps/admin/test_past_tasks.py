"""Admin > Tasks, Role Tasks and Group Plans and Groups, looking back at an earlier challenge year:
the rows Start new year archived (?year=), and the years there are."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.groups.models import GroupMembership, Groups
from apps.management.models import ChallengeYear
from apps.plans.models import PlanStage, PlanTask
from apps.resources.models import Roles
from apps.tasks.models import RoleTask, RoleTaskCompletion, Task
from apps.users.models import AdminScope

User = get_user_model()
TASKS, ROLE_TASKS = "/api/v1/admin/task/", "/api/v1/admin/role-task/"
PLAN_STAGES, PLAN_TASKS = "/api/v1/admin/plan-stage/", "/api/v1/admin/plan-task/"
GROUPS = "/api/v1/admin/group/"


class PastTaskTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin@example.com", password="pw")
        AdminScope.objects.create(user=self.admin)
        ChallengeYear.objects.create(year=2027)
        now = timezone.now()
        away = {"year": 2026, "deleted_at": now, "archived_at": now}
        by_hand = {"year": 2026, "deleted_at": now}
        group = Groups.objects.create(group_name="BTF01")
        role = Roles.objects.create(role_name="mentor")
        for name, fields in (("Old", away), ("Deleted by hand", by_hand), ("New", {})):
            Task.objects.create(name=name, task_type="group", group=group, creator_role="global_admin", **fields)
            role_task = RoleTask.objects.create(name=name, role=role, creator_role="global_admin", **fields)
            for index in range(2):
                RoleTaskCompletion.objects.create(
                    role_task=role_task, completed=True,
                    user=User.objects.create_user(email=f"{index}{role_task.pk}@example.com", password="pw"),
                )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def _list(self, url, **query):
        response = self.client.get(url, query)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["data"]

    def test_this_years_list_is_as_it_was_and_says_which_years_there_are(self):
        for url in (TASKS, ROLE_TASKS):
            data = self._list(url)
            self.assertEqual([row["name"] for row in data["items"]], ["New"], url)
            self.assertEqual(data["past_years"], [2026], url)

    def test_a_past_year_lists_what_the_new_year_archived(self):
        for url in (TASKS, ROLE_TASKS):
            data = self._list(url, year=2026)
            self.assertEqual([row["name"] for row in data["items"]], ["Old"], url)
            self.assertEqual(data["total"], 1, url)
            self.assertEqual(self._list(url, year=2025)["items"], [], url)
            self.assertEqual(self._list(url, year=2026, search="nothing")["items"], [], url)
            self.assertEqual(self._list(url, year=2026, search="ol")["total"], 1, url)

    def test_a_past_role_task_says_how_many_completed_it(self):
        self.assertEqual(self._list(ROLE_TASKS, year=2026)["items"][0]["completed_count"], 2)

    def test_a_past_one_cant_be_changed(self):
        for url, model in ((TASKS, Task), (ROLE_TASKS, RoleTask)):
            address = f"{url}{model.objects.get(name='Old').pk}/"
            self.assertEqual(self.client.patch(address, {"name": "X"}, format="json").status_code, 404, url)
            self.assertEqual(self.client.delete(address).status_code, 404, url)

    def test_a_past_years_group_plan(self):
        now = timezone.now()
        away = {"year": 2026, "deleted_at": now, "archived_at": now}
        old, new = PlanStage.objects.create(name="Old", **away), PlanStage.objects.create(name="New")
        for name, stage, fields in (
            ("Old", old, away), ("Deleted by hand", old, {"year": 2026, "deleted_at": now}), ("New", new, {}),
        ):
            PlanTask.objects.create(stage=stage, name=name, audience_role="student", **fields)

        for query, name in (({}, "New"), ({"year": 2026}, "Old")):
            stages = self._list(PLAN_STAGES, **query)["items"]
            self.assertEqual([(stage["name"], stage["task_count"]) for stage in stages], [(name, 1)])
            tasks = self._list(PLAN_TASKS, **query)
            self.assertEqual([task["name"] for task in tasks["items"]], [name])
            self.assertEqual(tasks["past_years"], [2026])
        self.assertEqual(self._list(PLAN_TASKS, year=2026, stage_id=new.pk)["items"], [])
        for url in (PLAN_STAGES, PLAN_TASKS):
            self.assertEqual(self.client.get(url, {"year": "last"}).status_code, 400, url)
            self.assertEqual(self.client.delete(f"{url}{PlanStage.objects.get(name='Old').pk}/").status_code, 404, url)

    def test_a_past_years_groups_with_who_was_in_them_then(self):
        now = timezone.now()
        made = now - timedelta(days=40)
        old = Groups.objects.create(group_name="BTF07", year=2026, created_at=made, deleted_at=now, archived_at=now)
        Groups.objects.create(group_name="BTF08", year=2026, created_at=made, deleted_at=now)

        def member(name, role, group, left_at):
            user = User.objects.create_user(email=f"{name}@example.com", first_name=name, password="pw")
            GroupMembership.objects.create(
                group=group, user=user, membership_role=role, joined_at=now - timedelta(days=30), left_at=left_at,
            )

        member("Ava", "student", old, now)
        member("Kai", "student", old, now)
        member("Grace", "mentor", old, now)
        # Out of it before the year ended.
        member("Gone", "student", old, now - timedelta(days=3))
        member("Before", "mentor", old, now - timedelta(days=3))

        data = self._list(GROUPS)
        self.assertEqual([group["name"] for group in data["items"]], ["BTF01"])
        self.assertEqual(data["past_years"], [2026])
        data = self._list(GROUPS, year=2026)
        self.assertEqual((data["total"], [group["name"] for group in data["items"]]), (1, ["BTF07"]))
        group = data["items"][0]
        self.assertEqual(sorted(person["name"] for person in group["members"]), ["Ava", "Kai"])
        self.assertEqual(group["mentor"]["name"], "Grace")
        for query, total in (
            ({"search": "kai"}, 1), ({"search": "gone"}, 0), ({"search": "btf07"}, 1),
            ({"mentorStatus": "matched"}, 1), ({"mentorStatus": "unmatched"}, 0), ({"sortBy": "members"}, 1),
        ):
            self.assertEqual(self._list(GROUPS, year=2026, **query)["total"], total, query)

    def test_only_for_an_admin(self):
        self.client.force_authenticate(User.objects.create_user(email="student@example.com", password="pw"))
        for url in (TASKS, ROLE_TASKS, PLAN_STAGES, PLAN_TASKS, GROUPS):
            self.assertEqual(self.client.get(url, {"year": 2026}).status_code, 403, url)
