from datetime import datetime, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from api.views.reading import LOCAL_TZ

from .models import Project, WorkSession

User = get_user_model()


class TeamCase(APITestCase):
    def setUp(self):
        self.group = Group.objects.get(name="Team")  # created by the migration
        self.ali = self.member("ali@example.com", first_name="Ali")
        self.vali = self.member("vali@example.com")
        self.project = Project.objects.create(name="Website")
        self.client.force_authenticate(self.ali)

    def member(self, email, **extra):
        user = User.objects.create_user(email=email, password="x", **extra)
        user.groups.add(self.group)
        return user

    def start(self, **data):
        return self.client.post(reverse("team-sessions"), {"project": self.project.id, **data}, format="json")

    def stop(self, **data):
        return self.client.post(reverse("team-stop"), data, format="json")

    def dashboard(self):
        return self.client.get(reverse("team-dashboard")).data

    def worked(self, user, started, minutes, project=None):
        return WorkSession.objects.create(user=user, project=project or self.project, started_at=started,
                                          ended_at=started + timedelta(minutes=minutes), summary="s")


class AccessTests(TeamCase):
    def urls(self):
        return [("get", "team-dashboard"), ("get", "team-sessions"), ("post", "team-sessions"),
                ("post", "team-stop"), ("post", "team-projects")]

    def test_visitors_are_refused(self):
        self.client.force_authenticate(None)
        for method, name in self.urls():
            self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401, name)

    def test_readers_and_catalog_staff_are_refused(self):
        for extra in ({}, {"is_staff": True}):
            user = User.objects.create_user(email=f"r{len(extra)}@example.com", password="x", **extra)
            self.client.force_authenticate(user)
            for method, name in self.urls():
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 403, name)

    def test_superuser_is_in_without_the_group(self):
        boss = User.objects.create_superuser("+998900000001", password="x")
        self.client.force_authenticate(boss)
        self.assertEqual(self.client.get(reverse("team-dashboard")).status_code, 200)

    def test_me_says_who_is_a_member(self):
        self.assertTrue(self.client.get(reverse("auth-me")).data["is_team_member"])
        reader = User.objects.create_user(email="x@example.com", password="x")
        self.client.force_authenticate(reader)
        self.assertFalse(self.client.get(reverse("auth-me")).data["is_team_member"])

    def test_membership_gives_no_catalog_rights(self):
        r = self.client.post(reverse("genre-list"), {"name": "New"}, format="json")
        self.assertEqual(r.status_code, 403)


class NameLoginTests(TeamCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(None)
        cache.clear()  # the sign-in throttle counts across tests

    def login(self, name, password):
        return self.client.post(reverse("team-login"), {"name": name, "password": password}, format="json")

    def test_member_signs_in_with_name_and_password(self):
        r = self.login(" ali ", "x")
        self.assertEqual(r.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get(reverse("team-dashboard")).data["members"][0]["name"], "Ali")

    def test_wrong_password_unknown_name_and_outsiders_look_the_same(self):
        User.objects.create_user(email="z@example.com", password="x", first_name="Zed")
        for name, password in (("Ali", "nope"), ("Nobody", "x"), ("Zed", "x")):
            r = self.login(name, password)
            self.assertEqual((r.status_code, r.data["detail"]), (401, "Wrong name or password."), name)

    def test_disabled_member_is_refused(self):
        self.ali.is_active = False
        self.ali.save()
        self.assertEqual(self.login("Ali", "x").status_code, 401)


# Admin pages link stylesheets; without collectstatic the manifest storage can't name them.
@override_settings(STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                             "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class MemberAdminTests(TeamCase):
    PASSWORD = "harbor-kettle-42"

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(None)
        self.client.force_login(User.objects.create_superuser("+998900000001", password="x"))
        cache.clear()

    def add(self, name, first=PASSWORD, second=PASSWORD):
        return self.client.post(reverse("admin:team_member_add"),
                                {"first_name": name, "password1": first, "password2": second, "is_active": "on"})

    def test_add_a_member_with_only_a_name_and_password(self):
        self.assertEqual(self.add("Sardor").status_code, 302)
        member = User.objects.get(first_name="Sardor")
        self.assertIsNone(member.email)
        self.assertTrue(member.groups.filter(name="Team").exists() and member.check_password(self.PASSWORD))
        self.assertFalse(member.is_staff)
        r = self.client.post(reverse("team-login"), {"name": "sardor", "password": self.PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_bad_entries_are_refused(self):
        for args in (("ali",), ("New", "12345", "12345"), ("New", self.PASSWORD, "different-9981"), ("New", "", "")):
            self.assertEqual(self.add(*args).status_code, 200, args)  # the form again, with errors
        self.assertFalse(User.objects.filter(first_name="New").exists())

    def test_change_keeps_the_password_unless_a_new_one_is_typed(self):
        url = reverse("admin:team_member_change", args=[self.ali.pk])
        self.assertEqual(self.client.post(url, {"first_name": "Alisher", "is_active": "on"}).status_code, 302)
        self.ali.refresh_from_db()
        self.assertTrue(self.ali.first_name == "Alisher" and self.ali.check_password("x"))

    def test_removing_keeps_the_account(self):
        self.client.post(reverse("admin:team_member_changelist"),
                         {"action": "remove_from_team", "_selected_action": [self.ali.pk]})
        self.assertTrue(User.objects.filter(pk=self.ali.pk).exists())
        self.assertFalse(self.ali.groups.filter(name="Team").exists())


class StopwatchTests(TeamCase):
    def test_start_shows_to_the_whole_team(self):
        self.assertEqual(self.start(plan="Fix header").status_code, 201)
        self.client.force_authenticate(self.vali)
        data = self.dashboard()
        self.assertIsNone(data["mine"])
        self.assertEqual([(s["person"]["name"], s["plan"]) for s in data["running"]], [("Ali", "Fix header")])

    def test_only_one_stopwatch_each(self):
        self.start()
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(WorkSession.objects.count(), 1)
        self.client.force_authenticate(self.vali)
        self.assertEqual(self.start().status_code, 201)

    def test_stopping_needs_a_summary(self):
        self.start()
        for data in ({}, {"summary": ""}, {"summary": "   "}):
            self.assertEqual(self.stop(**data).status_code, 400, data)
        self.assertIsNone(WorkSession.objects.get().ended_at)
        r = self.stop(summary="Fixed the header")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["summary"], r.data["edited"]), ("Fixed the header", False))
        self.assertIsNone(self.dashboard()["mine"])

    def test_cannot_stop_what_is_not_running(self):
        self.client.force_authenticate(self.vali)
        self.start()
        self.client.force_authenticate(self.ali)
        self.assertEqual(self.stop(summary="x").status_code, 409)
        self.assertIsNone(WorkSession.objects.get().ended_at)

    def test_forgotten_stopwatch_end_time_can_be_corrected(self):
        started = timezone.now() - timedelta(hours=10)
        WorkSession.objects.create(user=self.ali, project=self.project, started_at=started)
        self.assertTrue(self.dashboard()["mine"]["long"])
        for bad in (started - timedelta(minutes=1), timezone.now() + timedelta(hours=1)):
            self.assertEqual(self.stop(summary="x", ended_at=bad.isoformat()).status_code, 400)
        r = self.stop(summary="x", ended_at=(started + timedelta(hours=2)).isoformat())
        self.assertEqual((r.data["seconds"], r.data["edited"], r.data["long"]), (7200, True, False))

    def test_archived_project_cannot_be_started(self):
        self.project.is_active = False
        self.project.save()
        self.assertEqual(self.start().status_code, 400)
        self.assertEqual(self.dashboard()["projects"], [])

    def test_add_project(self):
        r = self.client.post(reverse("team-projects"), {"name": "  Mobile   app "}, format="json")
        self.assertEqual((r.status_code, r.data["name"]), (201, "Mobile app"))
        for name in ("mobile app", " "):
            self.assertEqual(self.client.post(reverse("team-projects"), {"name": name}).status_code, 400, name)


class LogAndTotalsTests(TeamCase):
    # Wednesday noon in Tashkent: the week began on Monday the 14th.
    NOW = datetime(2026, 9, 16, 12, 0, tzinfo=LOCAL_TZ)

    def at(self, day, hour, minute=0):
        return datetime(2026, 9, day, hour, minute, tzinfo=LOCAL_TZ)

    def test_totals_by_day_week_and_all_time(self):
        self.worked(self.ali, self.at(16, 9), 60)        # today
        self.worked(self.ali, self.at(15, 23, 30), 60)   # crosses midnight: half is today's
        self.worked(self.ali, self.at(13, 23), 120)      # Sunday into Monday: one hour this week
        self.worked(self.ali, self.at(2, 9), 60)         # long ago
        self.worked(self.vali, self.at(16, 10), 30, Project.objects.create(name="App"))
        WorkSession.objects.create(user=self.vali, project=self.project, started_at=self.at(16, 11))  # running
        with mock.patch("django.utils.timezone.now", return_value=self.NOW):
            data = self.dashboard()
        self.assertEqual(data["people"], [
            {"id": self.ali.id, "name": "Ali", "today": 5400, "week": 10800, "all": 18000},
            {"id": self.vali.id, "name": "vali", "today": 1800, "week": 1800, "all": 1800},
        ])
        self.assertEqual([(p["name"], p["all"]) for p in data["project_totals"]], [("Website", 18000), ("App", 1800)])

    def test_members_put_me_first_with_my_last_seven_days(self):
        self.worked(self.vali, self.at(15, 23, 30), 60)   # half on the 15th, half today
        self.worked(self.vali, self.at(1, 9), 60)         # older than a week
        User.objects.create_user(email="reader@example.com", password="x")
        self.client.force_authenticate(self.vali)
        with mock.patch("django.utils.timezone.now", return_value=self.NOW):
            members = self.dashboard()["members"]
        self.assertEqual([(m["name"], m["is_me"]) for m in members], [("vali", True), ("Ali", False)])
        self.assertEqual(members[0]["days"], [0, 0, 0, 0, 0, 1800, 1800])
        self.assertEqual(members[0]["last"]["summary"], "s")
        self.assertEqual((members[1]["days"], members[1]["last"]), ([0] * 7, None))

    def test_log_lists_finished_sessions_and_filters(self):
        app = Project.objects.create(name="App")
        self.worked(self.ali, self.at(15, 9), 60)
        self.worked(self.vali, self.at(16, 9), 60, app)
        WorkSession.objects.create(user=self.ali, project=self.project, started_at=self.at(16, 11))

        def log(query=""):
            return [s["person"]["id"] for s in self.client.get(reverse("team-sessions") + query).data["results"]]

        self.assertEqual(log(), [self.vali.id, self.ali.id])
        self.assertEqual(log(f"?person={self.ali.id}"), [self.ali.id])
        self.assertEqual(log(f"?project={app.id}"), [self.vali.id])
        self.assertEqual(log("?person=abc"), [self.vali.id, self.ali.id])
