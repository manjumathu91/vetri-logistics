"""Admin/Manager web dashboards: login, sessions, CSRF, role separation, menus, and that every page's data source works."""
import re

from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from apps.core.constants import Role
from apps.core.testing import PASSWORD
from apps.reports.tests.helpers import ReportBase
from apps.web.modules import build_modules


class WebBase(ReportBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.web = Client()

    def post_login(self, username, password=PASSWORD, client=None, **extra):
        return (client or self.web).post(reverse("web:login"), {"username": username, "password": password, **extra})

    def login_as(self, user):
        client = Client()
        self.assertEqual(self.post_login(user.username, client=client).status_code, 302)
        return client


class LoginTests(WebBase):
    def test_root_and_protected_pages_redirect_anonymous_users_to_login(self):
        self.assertRedirects(self.web.get("/"), "/login/", fetch_redirect_response=False)
        self.assertEqual(self.web.get("/login/").status_code, 200)
        for url in ("/app/", "/app/admin/", "/app/manager/trips/"):
            resp = self.web.get(url)
            self.assertEqual(resp.status_code, 302)
            self.assertTrue(resp["Location"].startswith("/login/?next="))

    def test_every_page_loads_the_show_hide_password_script(self):
        """The eye toggle is injected by one script on every web page (login and dashboard modals alike)."""
        html = self.web.get("/login/").content.decode()
        self.assertIn("web/password-toggle.js", html)
        from django.contrib.staticfiles import finders
        path = finders.find("web/password-toggle.js")
        self.assertTrue(path)
        js = open(path).read()
        self.assertIn('input[type="password"]', js)
        self.assertIn("MutationObserver", js)  # covers fields created later (create user, reset password prompts)
        self.assertNotIn("localStorage", js)  # passwords are never stored by the toggle

    def test_login_page_has_a_csrf_form(self):
        html = self.web.get("/login/").content.decode()
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertIn('name="password"', html)

    def test_admin_goes_to_admin_dashboard_and_manager_to_manager_dashboard(self):
        self.assertRedirects(self.post_login(self.admin.username), "/app/", fetch_redirect_response=False)
        self.assertRedirects(self.web.get("/app/"), "/app/admin/", fetch_redirect_response=False)
        other = Client()
        self.post_login(self.manager.username, client=other)
        self.assertRedirects(other.get("/app/"), "/app/manager/", fetch_redirect_response=False)
        self.assertEqual(other.get("/app/manager/").status_code, 200)

    def test_login_with_email_works(self):
        self.assertEqual(self.post_login(self.manager.email).status_code, 302)

    def test_supervisor_and_driver_cannot_sign_in_to_the_web_dashboard(self):
        for user in (self.supervisor, self.driver.user):
            with self.subTest(role=user.role):
                client = Client()
                resp = self.post_login(user.username, client=client)
                self.assertEqual(resp.status_code, 403)
                self.assertIn("mobile app", resp.content.decode())
                self.assertNotIn("_auth_user_id", client.session)
                self.assertEqual(client.get("/app/admin/").status_code, 302)

    def test_wrong_password_unknown_user_and_inactive_account_are_refused_without_a_session(self):
        self.manager2.is_active = False
        self.manager2.save()
        for username, password in ((self.admin.username, "nope"), ("ghost", PASSWORD), (self.manager2.username, PASSWORD)):
            with self.subTest(username=username):
                client = Client()
                resp = self.post_login(username, password, client=client)
                self.assertEqual(resp.status_code, 400)
                self.assertNotIn("_auth_user_id", client.session)

    def test_repeated_failures_lock_the_login_temporarily(self):
        for _ in range(5):
            self.assertEqual(self.post_login(self.admin.username, "bad").status_code, 400)
        self.assertEqual(self.post_login(self.admin.username, PASSWORD).status_code, 429)

    def test_unsafe_next_urls_are_ignored(self):
        resp = self.post_login(self.admin.username, next="https://evil.example/steal")
        self.assertRedirects(resp, "/app/", fetch_redirect_response=False)

    def test_login_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        resp = client.post("/login/", {"username": self.admin.username, "password": PASSWORD})
        self.assertEqual(resp.status_code, 403)

    def test_logout_is_post_only_and_ends_the_session(self):
        client = self.login_as(self.admin)
        self.assertEqual(client.get("/logout/").status_code, 405)
        self.assertEqual(client.get("/app/admin/").status_code, 200)
        self.assertRedirects(client.post("/logout/"), "/login/", fetch_redirect_response=False)
        self.assertEqual(client.get("/app/admin/").status_code, 302)
        self.assertEqual(client.get("/api/v1/reports/dashboard/").status_code, 401)

    def test_logout_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.post("/login/", {"username": self.admin.username, "password": PASSWORD}, HTTP_X_CSRFTOKEN="x")
        client2 = self.login_as(self.admin)
        client2.handler.enforce_csrf_checks = True
        self.assertEqual(client2.post("/logout/").status_code, 403)

    def test_pages_are_not_cached(self):
        resp = self.login_as(self.admin).get("/app/admin/")
        self.assertIn("no-cache", resp["Cache-Control"])


class RoleSeparationTests(WebBase):
    def test_each_role_can_only_open_its_own_area(self):
        admin, manager = self.login_as(self.admin), self.login_as(self.manager)
        self.assertEqual(admin.get("/app/admin/").status_code, 200)
        self.assertEqual(manager.get("/app/manager/").status_code, 200)
        self.assertEqual(admin.get("/app/manager/").status_code, 403)
        self.assertEqual(manager.get("/app/admin/").status_code, 403)
        self.assertEqual(manager.get("/app/admin/users/").status_code, 403)
        self.assertEqual(admin.get("/app/nope/").status_code, 404)

    def test_menus_are_different(self):
        admin_menu = {m for m in build_modules("admin")}
        manager_menu = {m for m in build_modules("manager")}
        self.assertTrue({"users", "mechanics", "system", "activity", "deliveries"} <= admin_menu)
        self.assertFalse({"users", "mechanics", "system", "activity", "deliveries"} & manager_menu)
        self.assertTrue({"trips", "drivers", "supervisors", "vehicles", "documents", "issues", "expenses", "sos",
                         "notifications", "reports"} <= manager_menu)
        html = self.login_as(self.manager).get("/app/manager/trips/").content.decode()
        self.assertNotIn("/app/admin/", html)
        self.assertEqual(self.login_as(self.manager).get("/app/manager/users/").status_code, 404)
        self.assertEqual(self.login_as(self.manager).get("/app/manager/mechanics/").status_code, 404)

    def test_every_page_of_each_area_renders(self):
        for area, user in (("admin", self.admin), ("manager", self.manager)):
            client = self.login_as(user)
            for key in build_modules(area):
                with self.subTest(area=area, module=key):
                    resp = client.get(f"/app/{area}/{key}/" if key != "dashboard" else f"/app/{area}/")
                    self.assertEqual(resp.status_code, 200)
                    self.assertIn('id="module-config"', resp.content.decode())

    def test_manager_trip_page_offers_manager_actions_and_admin_page_offers_admin_actions(self):
        mgr = build_modules("manager")["trips"]
        adm = build_modules("admin")["trips"]
        self.assertTrue(mgr["can_create"] and not adm["can_create"])
        self.assertIn("trips/{id}/manager-approve/", " ".join(a["url"] for a in mgr["actions"]))
        self.assertNotIn("admin-approve", " ".join(a["url"] for a in mgr["actions"]))
        self.assertIn("trips/{id}/admin-approve/", " ".join(a["url"] for a in adm["actions"]))
        self.assertNotIn("manager-approve", " ".join(a["url"] for a in adm["actions"]))

    def test_user_form_for_manager_cannot_offer_admin_or_manager_roles(self):
        form = {f["name"]: f for f in build_modules("manager")["supervisors"]["form"]}
        self.assertEqual(form["role"]["value"], Role.SUPERVISOR)
        self.assertNotIn("users", build_modules("manager"))


class SessionApiTests(WebBase):
    """The dashboards call the existing API with the session. It must stay as strict as the JWT API."""

    def test_admin_and_manager_sessions_can_read_the_dashboard_api(self):
        for user in (self.admin, self.manager):
            resp = self.login_as(user).get("/api/v1/reports/dashboard/")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["role"], user.role)

    def test_unsafe_api_calls_with_a_session_need_the_csrf_token(self):
        client = self.login_as(self.admin)
        client.handler.enforce_csrf_checks = True
        resp = client.post("/api/v1/mechanics/", {"name": "M", "phone": "9876500000"}, content_type="application/json")
        self.assertEqual(resp.status_code, 403)
        token = client.get("/app/admin/").cookies["csrftoken"].value if "csrftoken" in client.cookies else client.cookies["csrftoken"].value
        resp = client.post("/api/v1/mechanics/", {"name": "M", "phone": "9876500000"}, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_supervisor_and_driver_sessions_get_no_api_access(self):
        for user in (self.supervisor, self.driver.user):
            with self.subTest(role=user.role):
                client = Client()
                client.force_login(user)  # even a valid session of these roles must not authenticate
                self.assertEqual(client.get("/api/v1/trips/").status_code, 401)
                self.assertEqual(client.get("/api/v1/reports/dashboard/").status_code, 401)

    def test_jwt_clients_are_unaffected(self):
        self.api(self.supervisor, "get", "trip-list", expect=200)
        self.api(self.driver.user, "get", "trip-list", expect=200)

    def test_manager_session_cannot_do_admin_only_things(self):
        client = self.login_as(self.manager)
        self.assertEqual(client.get("/api/v1/notification-deliveries/").status_code, 403)
        self.assertEqual(client.get("/api/v1/users/?role=ADMIN").json()["count"], 0)

    def test_every_dashboard_data_source_works_for_its_role_and_columns_exist(self):
        for area, user in (("admin", self.admin), ("manager", self.manager)):
            client = self.login_as(user)
            for key, mod in build_modules(area).items():
                if mod["kind"] != "crud":
                    continue
                with self.subTest(area=area, module=key):
                    params = "&".join(f"{k}={v}" for k, v in mod.get("params", {}).items())
                    resp = client.get(f"{mod['endpoint']}?{params}")
                    self.assertEqual(resp.status_code, 200, (mod["endpoint"], resp.content[:200]))
                    results = resp.json()["results"]
                    if results:
                        row = results[0]
                        for col in mod["columns"]:
                            node = row
                            for part in col["key"].split("."):
                                self.assertIsInstance(node, dict, col["key"])
                                self.assertIn(part, node, f"{key}: column '{col['key']}' missing from API row")
                                node = node[part]
                    for f in mod.get("filters", []):
                        self.assertEqual(client.get(f"{mod['endpoint']}?{f['name']}={f['choices'][0]['value']}").status_code, 200, f["name"])


class StaticContractTests(WebBase):
    """Every column and form field of every page must exist in the real serializers (also for pages with no rows)."""

    def serializer_fields(self, endpoint, action, method):
        from django.urls import resolve
        from rest_framework.test import APIRequestFactory

        match = resolve(endpoint)
        view = match.func.cls(**match.func.initkwargs)
        view.action = action
        from rest_framework.request import Request

        view.request = Request(getattr(APIRequestFactory(), method)(endpoint))
        view.request.user = self.admin
        view.format_kwarg = None
        return set(view.get_serializer_class()().fields)

    def test_columns_exist_in_the_list_serializers(self):
        for area in ("admin", "manager"):
            for key, mod in build_modules(area).items():
                if mod["kind"] != "crud":
                    continue
                with self.subTest(area=area, module=key):
                    fields = self.serializer_fields(mod["endpoint"], "list", "get")
                    for col in mod["columns"]:
                        self.assertIn(col["key"].split(".")[0], fields, f"{key}: column {col['key']}")

    def test_create_and_edit_form_fields_exist_in_the_write_serializers(self):
        for area in ("admin", "manager"):
            for key, mod in build_modules(area).items():
                if mod["kind"] != "crud" or not mod.get("form"):
                    continue
                with self.subTest(area=area, module=key):
                    if mod["can_create"]:
                        create = self.serializer_fields(mod["endpoint"], "create", "post")
                        for f in mod["form"]:
                            if not f.get("edit_only"):
                                self.assertIn(f["name"].split(".")[0], create, f"{key}: create field {f['name']}")
                    if mod["can_edit"]:
                        update = self.serializer_fields(mod["endpoint"] + "1/", "partial_update", "patch")
                        for f in mod["form"]:
                            if not f.get("create_only") and f["type"] != "hidden":
                                self.assertIn(f["name"], update, f"{key}: edit field {f['name']}")

    def test_row_action_urls_point_at_real_routes(self):
        from django.urls import resolve

        for area in ("admin", "manager"):
            for key, mod in build_modules(area).items():
                for a in mod.get("actions", []) + mod.get("toolbar", []):
                    with self.subTest(area=area, module=key, action=a["label"]):
                        resolve(a["url"].replace("{id}", "1"))


class CompletionActionTests(WebBase):
    """The completion-workflow buttons are offered to the right role at the right status, and call real API routes."""

    def actions(self, area):
        return {(a["label"], a["url"].split("/api/v1/")[1]): a["when"].get("status") for a in build_modules(area)["trips"]["actions"]}

    def test_manager_gets_completion_review_buttons_only_when_submitted(self):
        acts = self.actions("manager")
        self.assertEqual(acts[("Approve completion", "trips/{id}/manager-approve-completion/")], ["COMPLETION_SUBMITTED"])
        self.assertEqual(acts[("Return completion", "trips/{id}/manager-return-completion/")], ["COMPLETION_SUBMITTED"])
        self.assertFalse(any("admin-close" in k[1] for k in acts))

    def test_admin_gets_close_and_return_only_when_completion_approved(self):
        acts = self.actions("admin")
        self.assertEqual(acts[("Close trip", "trips/{id}/admin-close/")], ["COMPLETION_APPROVED"])
        self.assertEqual(acts[("Return completion", "trips/{id}/admin-return-completion/")], ["COMPLETION_APPROVED"])
        self.assertFalse(any("manager-approve-completion" in k[1] for k in acts))
