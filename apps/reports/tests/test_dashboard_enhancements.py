"""Dashboard enhancement phase: mechanical issue statistics, pending approvals, Driver/Supervisor totals, and the
role-based visibility of all of them. Uses the ReportBase data set (trips A-F, expenses, SOS, one issue on A)."""
from django.urls import reverse

from apps.mechanical.models import MechanicalIssue

from .helpers import ReportBase

ORIGINAL_KEYS = {"role", "generated_at", "trips", "approval_queue", "expenses", "sos"}


class DashboardEnhancementBase(ReportBase):
    def dash(self, user):
        return self.api(user, "get", "report-dashboard", expect=200).data

    def add_issue(self, trip, category, status):
        return MechanicalIssue.objects.create(
            trip=trip, reported_by=trip.driver.user, category=category, description="test issue", status=status
        )

    def add_more_issues(self):
        """Adds to the one REPORTED issue already on trip A (supervisor `sup`): three issues on trip B (`sup2`)."""
        S = MechanicalIssue.Status
        self.add_issue(self.B, "TYRE", S.UNDER_REPAIR)
        self.add_issue(self.B, "ENGINE", S.RESOLVED)
        self.add_issue(self.B, "BRAKE", S.REPORTED)


class MechanicalIssueStatisticsTests(DashboardEnhancementBase):
    def test_baseline_has_the_one_open_issue(self):
        issues = self.dash(self.manager)["mechanical_issues"]
        self.assertEqual((issues["total"], issues["open"], issues["in_progress"], issues["resolved"]), (1, 1, 0, 0))

    def test_counts_by_status_and_category(self):
        base_category = MechanicalIssue.objects.get(pk=self.issue_a).category
        self.add_more_issues()
        for user in (self.admin, self.manager):
            with self.subTest(role=user.role):
                issues = self.dash(user)["mechanical_issues"]
                self.assertEqual(issues["total"], 4)
                self.assertEqual((issues["open"], issues["in_progress"], issues["resolved"]), (2, 1, 1))
                self.assertEqual(issues["by_status"], {"REPORTED": 2, "UNDER_REPAIR": 1, "RESOLVED": 1})
                expected = {c: 0 for c in MechanicalIssue.Category.values}
                for category in (base_category, "TYRE", "ENGINE", "BRAKE"):
                    expected[category] += 1
                self.assertEqual(issues["by_category"], expected)
                self.assertEqual(sum(issues["by_category"].values()), issues["total"])
                self.assertEqual(issues["open"] + issues["in_progress"] + issues["resolved"], issues["total"])

    def test_every_category_is_listed_even_when_zero(self):
        by_category = self.dash(self.admin)["mechanical_issues"]["by_category"]
        self.assertEqual(set(by_category), set(MechanicalIssue.Category.values))

    def test_supervisors_only_count_issues_on_their_own_trips(self):
        self.add_more_issues()
        mine = self.dash(self.supervisor)["mechanical_issues"]   # trip A only
        other = self.dash(self.supervisor2)["mechanical_issues"]  # trip B only
        self.assertEqual((mine["total"], mine["open"]), (1, 1))
        self.assertEqual((other["total"], other["open"], other["in_progress"], other["resolved"]), (3, 1, 1, 1))

    def test_the_numbers_come_from_the_database_not_a_cache(self):
        self.assertEqual(self.dash(self.admin)["mechanical_issues"]["total"], 1)
        self.add_issue(self.A, "TYRE", MechanicalIssue.Status.RESOLVED)
        self.assertEqual(self.dash(self.admin)["mechanical_issues"]["total"], 2)
        self.assertEqual(self.dash(self.admin)["mechanical_issues"]["resolved"], 1)


class PendingApprovalsTests(DashboardEnhancementBase):
    # Data set: D waits for the Manager, E waits for the Admin, one expense (2000) waits for the Manager.
    def test_manager_and_admin_see_the_same_total_but_their_own_share(self):
        manager = self.dash(self.manager)["approvals"]
        admin = self.dash(self.admin)["approvals"]
        for approvals in (manager, admin):
            self.assertEqual(approvals["trips_awaiting_manager"], 1)
            self.assertEqual(approvals["trips_awaiting_admin"], 1)
            self.assertEqual(approvals["expenses_awaiting_manager"], 1)
            self.assertEqual(approvals["total"], 3)
        self.assertEqual(manager["awaiting_my_approval"], 2)  # trip D + the 2000 expense
        self.assertEqual(admin["awaiting_my_approval"], 1)    # trip E: the Admin never decides on expenses

    def test_total_is_the_sum_of_its_parts(self):
        a = self.dash(self.manager)["approvals"]
        self.assertEqual(a["total"], a["trips_awaiting_manager"] + a["trips_awaiting_admin"] + a["expenses_awaiting_manager"])

    def test_total_moves_when_the_workflow_moves(self):
        self.call(self.admin, "trip-admin-approve", self.E, expect=200)
        a = self.dash(self.admin)["approvals"]
        self.assertEqual((a["trips_awaiting_admin"], a["total"], a["awaiting_my_approval"]), (0, 2, 0))
        self.call(self.manager, "trip-manager-approve", self.D, expect=200)
        a = self.dash(self.manager)["approvals"]
        self.assertEqual((a["trips_awaiting_manager"], a["trips_awaiting_admin"], a["total"]), (0, 1, 2))

    def test_supervisor_totals_are_limited_to_their_trips_and_they_approve_nothing(self):
        mine = self.dash(self.supervisor)["approvals"]    # trips A, C, D, F; expense waiting on A
        other = self.dash(self.supervisor2)["approvals"]  # trips B, E
        self.assertEqual((mine["trips_awaiting_manager"], mine["trips_awaiting_admin"], mine["expenses_awaiting_manager"], mine["total"]), (1, 0, 1, 2))
        self.assertEqual((other["trips_awaiting_manager"], other["trips_awaiting_admin"], other["expenses_awaiting_manager"], other["total"]), (0, 1, 0, 1))
        self.assertEqual((mine["awaiting_my_approval"], other["awaiting_my_approval"]), (0, 0))


class TotalsAndVisibilityTests(DashboardEnhancementBase):
    def test_manager_gets_driver_supervisor_and_vehicle_totals(self):
        totals = self.dash(self.manager)["totals"]
        self.assertEqual(totals["drivers"], {"total": 3, "active": 3})
        self.assertEqual(totals["supervisors"], {"total": 2, "active": 2})
        self.assertEqual(totals["vehicles"], {"total": 3, "active": 3})

    def test_totals_never_count_admin_or_manager_accounts(self):
        data = self.dash(self.manager)
        self.assertEqual(set(data["totals"]), {"drivers", "supervisors", "vehicles"})
        self.assertNotIn("system", data)
        self.assertNotIn("active_users_by_role", str(data))

    def test_inactive_supervisor_and_inactive_driver_are_counted_separately(self):
        self.supervisor2.is_active = False
        self.supervisor2.save()
        self.t3.status = "INACTIVE"
        self.t3.save()
        totals = self.dash(self.admin)["totals"]
        self.assertEqual(totals["supervisors"], {"total": 2, "active": 1})
        self.assertEqual(totals["drivers"], {"total": 3, "active": 2})

    def test_admin_dashboard_keeps_the_system_section_and_everything_before(self):
        data = self.dash(self.admin)
        self.assertTrue(ORIGINAL_KEYS <= set(data))
        for section in ("fleet", "compliance", "system", "totals", "approvals", "mechanical_issues"):
            self.assertIn(section, data)
        self.assertEqual(data["system"]["active_users_by_role"]["MANAGER"], 2)

    def test_manager_dashboard_keeps_everything_before_and_has_no_system_section(self):
        data = self.dash(self.manager)
        self.assertTrue(ORIGINAL_KEYS <= set(data))
        for section in ("fleet", "compliance", "totals", "approvals", "mechanical_issues"):
            self.assertIn(section, data)
        self.assertNotIn("system", data)

    def test_supervisor_does_not_get_company_wide_sections(self):
        data = self.dash(self.supervisor)
        for section in ("totals", "fleet", "compliance", "system"):
            self.assertNotIn(section, data)
        for section in ("approvals", "mechanical_issues"):
            self.assertIn(section, data)

    def test_drivers_and_anonymous_users_are_refused(self):
        self.api(self.driver.user, "get", "report-dashboard", expect=403)
        self.api(self.driver2.user, "get", "report-dashboard", expect=403)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("report-dashboard")).status_code, 401)

    def test_dashboard_is_read_only(self):
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                self.auth(self.admin)
                resp = getattr(self.client, method)(reverse("report-dashboard"), {}, format="json")
                self.assertEqual(resp.status_code, 405)

    def test_existing_dashboard_values_are_unchanged(self):
        manager = self.dash(self.manager)
        self.assertEqual(manager["trips"]["total"], 6)
        self.assertEqual(manager["trips"]["awaiting_my_action"], 1)
        self.assertEqual(manager["expenses"]["awaiting_my_action"], 1)
        self.assertEqual((manager["sos"]["active"], manager["sos"]["unacknowledged"]), (2, 2))
        self.assertEqual(manager["fleet"]["vehicles"]["ACTIVE"], 3)
