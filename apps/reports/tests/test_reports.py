from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase
from django.utils import timezone

from apps.reports.common import csv_safe

from .helpers import ReportBase

ALL_REPORTS = ("report-trips", "report-expenses", "report-sos", "report-drivers", "report-vehicles")


class ReportAccessTests(ReportBase):
    def test_drivers_have_no_reports_or_dashboard(self):
        for name in (*ALL_REPORTS, "report-dashboard"):
            with self.subTest(report=name):
                self.api(self.driver.user, "get", name, expect=403)

    def test_anonymous_denied(self):
        self.client.credentials()
        for path in ("dashboard", "trips-summary", "expenses-summary", "sos-summary",
                     "driver-performance", "vehicle-performance"):
            self.assertEqual(self.client.get(f"/api/v1/reports/{path}/").status_code, 401, path)

    def test_admin_manager_and_supervisor_can_read_every_report(self):
        for user in (self.admin, self.manager, self.supervisor):
            for name in (*ALL_REPORTS, "report-dashboard"):
                with self.subTest(user=user.username, report=name):
                    self.api(user, "get", name, self.rng() if name != "report-dashboard" else None, expect=200)

    def test_reports_are_read_only(self):
        for name in ALL_REPORTS:
            self.api(self.admin, "post", name, {}, expect=405)


class ReportQueryValidationTests(ReportBase):
    def test_default_range_is_the_last_30_days(self):
        resp = self.api(self.manager, "get", "report-trips", expect=200)
        today = timezone.localdate()
        self.assertEqual(resp.data["filters"]["date_to"], today.isoformat())
        self.assertEqual(resp.data["filters"]["date_from"], (today - timedelta(days=29)).isoformat())
        self.assertEqual(resp.data["totals"]["trips"], 0)  # the sample trips are scheduled in the future

    def test_only_date_from_given(self):
        past = timezone.localdate() - timedelta(days=5)
        resp = self.api(self.manager, "get", "report-trips", {"date_from": past.isoformat()}, expect=200)
        self.assertEqual(resp.data["filters"]["date_to"], timezone.localdate().isoformat())

    def test_bad_input_is_rejected(self):
        cases = {
            "group_by": ("report-trips", {"group_by": "colour"}),
            "date_from": ("report-trips", {"date_from": "2026-12-31", "date_to": "2026-01-01"}),
            "date_to": ("report-trips", {"date_from": "2020-01-01", "date_to": "2026-01-01"}),
            "export": ("report-trips", {"export": "xml"}),
            "limit": ("report-drivers", {"limit": 0}),
            "ordering": ("report-drivers", {"ordering": "luck"}),
        }
        for field, (name, params) in cases.items():
            with self.subTest(field=field):
                resp = self.api(self.manager, "get", name, params, expect=400)
                self.assertIn(field, resp.data["error"]["details"])
        self.api(self.manager, "get", "report-trips", {"date_from": "not-a-date"}, expect=400)
        self.api(self.manager, "get", "report-drivers", {"group_by": "status"}, expect=400)  # not groupable
        self.api(self.manager, "get", "report-trips", {"limit": 1000}, expect=400)
        self.api(self.manager, "get", "report-trips", {"limit": 50}, expect=200)  # accepted, unused here


class TripsSummaryTests(ReportBase):
    def test_totals(self):
        totals = self.report(self.manager, "report-trips").data["totals"]
        self.assertEqual(totals["trips"], 6)
        self.assertEqual(totals["completed"], 2)
        self.assertEqual(totals["cancelled"], 1)
        self.assertEqual(totals["in_progress"], 0)
        self.assertEqual(totals["distance_km"], 450)
        self.assertEqual((totals["timed_trips"], totals["on_time"], totals["on_time_rate_percent"]), (1, 1, 100.0))

    def test_group_by_status(self):
        resp = self.report(self.manager, "report-trips")
        rows = self.by_group(resp)
        self.assertEqual(set(rows), {"CANCELLED", "COMPLETED", "MANAGER_APPROVED", "MANAGER_CORRECTION",
                                     "SUBMITTED_TO_MANAGER"})
        self.assertEqual(rows["COMPLETED"]["trips"], 2)
        self.assertEqual(rows["COMPLETED"]["distance_km"], 450)
        self.assertEqual(rows["SUBMITTED_TO_MANAGER"]["trips"], 1)
        self.assertEqual(resp.data["group_by"], "status")

    def test_rejections_by_stage(self):
        self.assertEqual(self.report(self.manager, "report-trips").data["rejections_by_stage"],
                         {"MANAGER": 1, "ADMIN": 0})

    def test_group_by_driver_vehicle_supervisor(self):
        drivers = self.by_group(self.report(self.manager, "report-trips", group_by="driver"))
        self.assertEqual({k: v["trips"] for k, v in drivers.items()}, {"T1": 2, "T2": 2, "T3": 1, "Unassigned": 1})
        self.assertEqual(drivers["T1"]["distance_km"], 300)
        vehicles = self.by_group(self.report(self.manager, "report-trips", group_by="vehicle"))
        self.assertEqual({k: v["trips"] for k, v in vehicles.items()},
                         {"TN40TR0001": 3, "TN40TR0002": 2, "TN40TR0003": 1})
        supervisors = self.by_group(self.report(self.manager, "report-trips", group_by="supervisor"))
        self.assertEqual({k: v["trips"] for k, v in supervisors.items()}, {"sup": 4, "sup2": 2})

    def test_group_by_day_and_month_cover_all_trips(self):
        for group in ("day", "month"):
            with self.subTest(group=group):
                rows = self.report(self.manager, "report-trips", group_by=group).data["rows"]
                self.assertEqual(sum(r["trips"] for r in rows), 6)

    def test_filters(self):
        t1 = self.report(self.manager, "report-trips", driver=self.driver.pk).data["totals"]
        self.assertEqual(t1["trips"], 2)
        veh = self.report(self.manager, "report-trips", vehicle=self.vehicle2.pk).data["totals"]
        self.assertEqual(veh["trips"], 2)
        far = self.api(self.manager, "get", "report-trips",
                       {"date_from": "2020-01-01", "date_to": "2020-01-31"}, expect=200)
        self.assertEqual(far.data["totals"]["trips"], 0)
        self.assertEqual(far.data["rows"], [])

    def test_supervisors_only_see_their_own_trips(self):
        sup = self.report(self.supervisor, "report-trips").data
        self.assertEqual((sup["totals"]["trips"], sup["totals"]["completed"], sup["totals"]["distance_km"]), (4, 1, 300))
        self.assertIsNone(sup["totals"]["on_time_rate_percent"])
        sup2 = self.report(self.supervisor2, "report-trips").data
        self.assertEqual((sup2["totals"]["trips"], sup2["totals"]["distance_km"]), (2, 150))
        self.assertEqual(sup2["totals"]["on_time_rate_percent"], 100.0)
        self.assertEqual(sup["rejections_by_stage"]["MANAGER"], 1)
        self.assertEqual(sup2["rejections_by_stage"]["MANAGER"], 0)

    def test_admin_and_manager_see_the_same_numbers(self):
        a = self.report(self.admin, "report-trips").data["totals"]
        m = self.report(self.manager, "report-trips").data["totals"]
        self.assertEqual(a, m)


class ExpensesSummaryTests(ReportBase):
    def test_totals_by_status(self):
        resp = self.report(self.manager, "report-expenses")
        totals = resp.data["totals"]
        self.assertEqual(totals["expenses"], 4)
        self.assertEqual(totals["total_amount"], "6500.00")
        self.assertEqual((totals["approved_count"], totals["approved_amount"]), (1, "3000.00"))
        self.assertEqual((totals["pending_count"], totals["pending_amount"]), (2, "3000.00"))
        self.assertEqual((totals["rejected_count"], totals["rejected_amount"]), (1, "500.00"))
        rows = self.by_group(resp)
        self.assertEqual(set(rows), {"APPROVED", "PENDING", "REJECTED"})
        self.assertEqual(rows["PENDING"]["total_amount"], "3000.00")

    def test_awaiting_manager_and_decision_time(self):
        data = self.report(self.manager, "report-expenses").data
        self.assertEqual(data["awaiting_manager"], {"count": 1, "amount": "2000.00"})
        self.assertIsNotNone(data["average_decision_hours"])
        self.assertGreaterEqual(data["average_decision_hours"], 0)

    def test_other_groupings(self):
        for group, key in (("category", "TYRE"), ("vehicle", "TN40TR0001"), ("driver", "T1"),
                           ("mechanic", "Unspecified")):
            with self.subTest(group=group):
                rows = self.by_group(self.report(self.manager, "report-expenses", group_by=group))
                self.assertEqual(set(rows), {key})
                self.assertEqual(rows[key]["expenses"], 4)
        for group in ("month", "day"):
            rows = self.report(self.manager, "report-expenses", group_by=group).data["rows"]
            self.assertEqual(sum(r["expenses"] for r in rows), 4)

    def test_mechanic_grouping_uses_directory_name_or_typed_name(self):
        # late bills may still be filed after the trip has been completed
        self.make_expense(self.issue_a, bill_number="M-1", amount="700.00", mechanic=self.mechanic.pk)
        self.make_expense(self.issue_a, bill_number="M-2", amount="300.00", mechanic_name="Roadside Raju")
        rows = self.by_group(self.report(self.manager, "report-expenses", group_by="mechanic"))
        self.assertEqual(rows["Selvam Garage"]["total_amount"], "700.00")
        self.assertEqual(rows["Roadside Raju"]["total_amount"], "300.00")

    def test_date_range_uses_the_expense_date(self):
        data = self.api(self.manager, "get", "report-expenses",
                        {"date_from": "2020-01-01", "date_to": "2020-12-31"}, expect=200).data
        self.assertEqual(data["totals"]["expenses"], 0)
        self.assertEqual(data["totals"]["total_amount"], "0.00")
        self.assertIsNone(data["average_decision_hours"])

    def test_scoping_and_admin_visibility(self):
        self.assertEqual(self.report(self.admin, "report-expenses").data["totals"]["expenses"], 4)
        self.assertEqual(self.report(self.supervisor, "report-expenses").data["totals"]["expenses"], 4)
        self.assertEqual(self.report(self.supervisor2, "report-expenses").data["totals"]["expenses"], 0)


class SOSSummaryTests(ReportBase):
    def test_totals_and_response_times(self):
        data = self.report(self.manager, "report-sos").data
        totals = data["totals"]
        self.assertEqual((totals["alerts"], totals["open"], totals["acknowledged"], totals["resolved"]), (3, 2, 0, 1))
        self.assertIsNotNone(totals["avg_minutes_to_acknowledge"])
        self.assertIsNotNone(totals["avg_minutes_to_resolve"])
        self.assertGreaterEqual(totals["avg_minutes_to_acknowledge"], 0)

    def test_groupings(self):
        by_category = self.by_group(self.report(self.manager, "report-sos"))
        self.assertEqual(set(by_category), {"Vehicle breakdown", "Road accident", "Cargo emergency"})
        self.assertEqual(by_category["Vehicle breakdown"]["resolved"], 1)
        by_status = self.by_group(self.report(self.manager, "report-sos", group_by="status"))
        self.assertEqual((by_status["OPEN"]["alerts"], by_status["RESOLVED"]["alerts"]), (2, 1))
        by_driver = self.by_group(self.report(self.manager, "report-sos", group_by="driver"))
        self.assertEqual({k: v["alerts"] for k, v in by_driver.items()}, {"T1": 2, "T2": 1})
        for group in ("day", "month"):
            rows = self.report(self.manager, "report-sos", group_by=group).data["rows"]
            self.assertEqual(sum(r["alerts"] for r in rows), 3)

    def test_scoping(self):
        self.assertEqual(self.report(self.admin, "report-sos").data["totals"]["alerts"], 3)
        self.assertEqual(self.report(self.supervisor, "report-sos").data["totals"]["alerts"], 2)
        self.assertEqual(self.report(self.supervisor2, "report-sos").data["totals"]["alerts"], 1)

    def test_driver_filter_and_empty_range(self):
        self.assertEqual(self.report(self.manager, "report-sos", driver=self.driver2.pk).data["totals"]["alerts"], 1)
        empty = self.api(self.manager, "get", "report-sos", {"date_from": "2020-01-01", "date_to": "2020-01-02"}, expect=200)
        self.assertEqual(empty.data["totals"]["alerts"], 0)
        self.assertIsNone(empty.data["totals"]["avg_minutes_to_resolve"])


class PerformanceReportTests(ReportBase):
    def drivers(self, user=None, **params):
        resp = self.report(user or self.manager, "report-drivers", **params)
        return {r["employee_code"]: r for r in resp.data["rows"]}, resp

    def test_driver_rows(self):
        rows, resp = self.drivers()
        self.assertEqual(set(rows), {"T1", "T2", "T3"})
        t1 = rows["T1"]
        self.assertEqual((t1["trips"], t1["completed"], t1["distance_km"]), (2, 1, 300))
        self.assertEqual((t1["sos_count"], t1["mechanical_issues"]), (2, 1))
        self.assertEqual((t1["expenses_approved_amount"], t1["expenses_rejected_count"]), ("3000.00", 1))
        self.assertIsNone(t1["on_time_rate_percent"])
        t2 = rows["T2"]
        self.assertEqual((t2["trips"], t2["completed"], t2["distance_km"], t2["sos_count"]), (2, 1, 150, 1))
        self.assertEqual((t2["on_time_rate_percent"], t2["avg_hours_late"]), (100.0, 0.0))
        self.assertEqual(t2["expenses_approved_amount"], "0.00")
        self.assertEqual((rows["T3"]["trips"], rows["T3"]["completed"]), (1, 0))
        self.assertNotIn("label", t1)

    def test_ordering_limit_and_driver_filter(self):
        by_distance = self.report(self.manager, "report-drivers", ordering="distance_km").data["rows"]
        self.assertEqual([r["employee_code"] for r in by_distance], ["T1", "T2", "T3"])
        by_sos = self.report(self.manager, "report-drivers", ordering="sos_count").data["rows"]
        self.assertEqual(by_sos[0]["employee_code"], "T1")
        self.assertEqual(len(self.report(self.manager, "report-drivers", limit=1).data["rows"]), 1)
        only = self.report(self.manager, "report-drivers", driver=self.driver2.pk).data["rows"]
        self.assertEqual([r["employee_code"] for r in only], ["T2"])

    def test_supervisor_only_sees_drivers_on_their_trips(self):
        rows, _ = self.drivers(self.supervisor)
        self.assertEqual(set(rows), {"T1", "T3"})
        rows, _ = self.drivers(self.supervisor2)
        self.assertEqual(set(rows), {"T2"})
        self.assertEqual(rows["T2"]["trips"], 2)

    def test_vehicle_rows(self):
        resp = self.report(self.manager, "report-vehicles")
        rows = {r["registration_number"]: r for r in resp.data["rows"]}
        v1 = rows["TN40TR0001"]
        self.assertEqual((v1["trips"], v1["completed"], v1["distance_km"], v1["issues"]), (3, 1, 300, 1))
        self.assertEqual((v1["approved_amount"], v1["pending_amount"], v1["cost_per_km"]), ("3000.00", "3000.00", 10.0))
        v2 = rows["TN40TR0002"]
        self.assertEqual((v2["trips"], v2["distance_km"], v2["approved_amount"], v2["cost_per_km"]), (2, 150, "0.00", 0.0))
        v3 = rows["TN40TR0003"]
        self.assertEqual((v3["trips"], v3["distance_km"]), (1, 0))
        self.assertIsNone(v3["cost_per_km"])
        self.assertEqual(v1["vehicle_status"], "ACTIVE")

    def test_vehicle_ordering_and_scoping(self):
        rows = self.report(self.manager, "report-vehicles", ordering="distance_km").data["rows"]
        self.assertEqual(rows[0]["registration_number"], "TN40TR0001")
        sup = self.report(self.supervisor2, "report-vehicles").data["rows"]
        self.assertEqual([r["registration_number"] for r in sup], ["TN40TR0002"])


class DashboardTests(ReportBase):
    def dash(self, user):
        return self.api(user, "get", "report-dashboard", expect=200).data

    def test_manager_dashboard(self):
        data = self.dash(self.manager)
        self.assertEqual(data["role"], "MANAGER")
        trips = data["trips"]
        self.assertEqual(trips["total"], 6)
        self.assertEqual(trips["by_status"]["COMPLETED"], 2)
        self.assertEqual(trips["by_status"]["SUBMITTED_TO_MANAGER"], 1)
        self.assertEqual(trips["awaiting_my_action"], 1)  # trip D
        self.assertEqual(trips["completed_this_month"], 2)
        self.assertEqual(trips["upcoming_next_7_days"], 3)  # D, E, F
        self.assertEqual(trips["scheduled_today"], 0)
        self.assertEqual([t["id"] for t in data["approval_queue"]], [self.D.pk])
        self.assertEqual(data["approval_queue"][0]["vehicle_registration"], "TN40TR0001")
        self.assertEqual(data["expenses"]["awaiting_my_action"], 1)
        self.assertEqual(data["expenses"]["by_status"]["APPROVED"], {"count": 1, "total": "3000.00"})
        self.assertEqual((data["sos"]["active"], data["sos"]["unacknowledged"]), (2, 2))
        self.assertEqual(len(data["sos"]["latest_active"]), 2)
        self.assertEqual(data["fleet"]["vehicles"]["ACTIVE"], 3)
        self.assertEqual(data["fleet"]["drivers"]["ACTIVE"], 3)
        self.assertIn("compliance", data)
        self.assertNotIn("system", data)

    def test_admin_dashboard_is_the_full_view(self):
        data = self.dash(self.admin)
        self.assertEqual(data["role"], "ADMIN")
        self.assertEqual(data["trips"]["awaiting_my_action"], 1)  # trip E waits for final approval
        self.assertEqual([t["id"] for t in data["approval_queue"]], [self.E.pk])
        self.assertEqual(data["expenses"]["awaiting_my_action"], 0)  # Admin never decides on expenses
        self.assertEqual(data["expenses"]["by_status"]["PENDING"]["count"], 2)
        self.assertEqual(data["system"]["active_users_by_role"]["MANAGER"], 2)
        self.assertEqual(data["system"]["active_users_by_role"]["ADMIN"], 1)
        self.assertIsInstance(data["system"]["failed_notification_deliveries"], int)
        self.assertIn("fleet", data)
        self.assertIn("compliance", data)

    def test_supervisor_dashboard_is_limited_to_their_trips(self):
        data = self.dash(self.supervisor)
        self.assertEqual(data["role"], "SUPERVISOR")
        self.assertEqual(data["trips"]["total"], 4)
        # trip F was rejected back to them, and a Driver-completed trip awaits their completion verification
        self.assertEqual(data["trips"]["awaiting_my_action"], 2)
        queue_ids = [t["id"] for t in data["approval_queue"]]
        self.assertEqual(len(queue_ids), 2)
        self.assertIn(self.F.pk, queue_ids)
        self.assertEqual(data["expenses"]["awaiting_my_action"], 1)  # the driver's 1000 expense
        self.assertEqual((data["sos"]["active"], data["sos"]["unacknowledged"]), (1, 1))
        for section in ("fleet", "compliance", "system"):
            self.assertNotIn(section, data)
        other = self.dash(self.supervisor2)
        self.assertEqual(other["trips"]["total"], 2)
        self.assertEqual(other["expenses"]["by_status"]["APPROVED"]["count"], 0)

    def test_compliance_numbers(self):
        today = timezone.localdate()
        self.vehicle.insurance_expiry = today - timedelta(days=1)
        self.vehicle.save()
        self.vehicle2.fitness_expiry = today + timedelta(days=10)
        self.vehicle2.save()
        self.driver.license_expiry = today - timedelta(days=1)
        self.driver.save()
        self.driver2.license_expiry = today + timedelta(days=5)
        self.driver2.save()
        compliance = self.dash(self.manager)["compliance"]
        self.assertEqual(compliance["window_days"], 30)
        self.assertEqual((compliance["licences_expired"], compliance["licences_expiring"]), (1, 1))
        self.assertEqual((compliance["vehicle_items_expired"], compliance["vehicle_items_expiring"]), (1, 1))

    def test_queue_is_capped_and_ordered(self):
        for _ in range(11):
            self.make_trip()
        queue = self.dash(self.manager)["approval_queue"]
        self.assertEqual(len(queue), 10)
        starts = [t["scheduled_start"] for t in queue]
        self.assertEqual(starts, sorted(starts))


class CsvExportTests(ReportBase):
    def export(self, name, user=None, **params):
        resp = self.api(user or self.manager, "get", name, self.rng(export="csv", **params), expect=200)
        self.assertTrue(resp["Content-Type"].startswith("text/csv"))
        self.assertIn("attachment; filename=", resp["Content-Disposition"])
        return resp, resp.content.decode().strip().splitlines()

    def test_trips_export(self):
        resp, lines = self.export("report-trips")
        self.assertIn("trips-summary-", resp["Content-Disposition"])
        self.assertTrue(lines[0].startswith("group,trips,completed,cancelled"))
        self.assertEqual(len(lines), 1 + 5)  # header + one row per status
        self.assertNotIn(",key", lines[0])

    def test_every_report_exports(self):
        for name in ALL_REPORTS:
            with self.subTest(report=name):
                resp, lines = self.export(name)
                self.assertGreaterEqual(len(lines), 2)

    def test_export_is_scoped_like_the_json(self):
        _, lines = self.export("report-trips", user=self.supervisor2, group_by="driver")
        self.assertEqual(len(lines), 1 + 1)
        self.assertTrue(lines[1].startswith("T2,"))

    def test_empty_report_exports_an_empty_file(self):
        resp = self.api(self.manager, "get", "report-trips",
                        {"date_from": "2020-01-01", "date_to": "2020-01-02", "export": "csv"}, expect=200)
        self.assertEqual(resp.content.decode(), "")

    def test_driver_cannot_export(self):
        self.api(self.driver.user, "get", "report-trips", self.rng(export="csv"), expect=403)


class CsvSafetyTests(SimpleTestCase):
    def test_formula_injection_is_neutralised(self):
        for dangerous in ("=cmd|' /C calc'!A0", "+1+1", "-2+3", "@SUM(A1)", "\tTAB", "\rCR"):
            self.assertTrue(csv_safe(dangerous).startswith("'"), dangerous)

    def test_normal_values_are_untouched(self):
        self.assertEqual(csv_safe("T1"), "T1")
        self.assertEqual(csv_safe(-5), -5)
        self.assertEqual(csv_safe(10.5), 10.5)
        self.assertEqual(csv_safe(Decimal("3.20")), Decimal("3.20"))
        self.assertEqual(csv_safe(None), "")
        self.assertEqual(csv_safe(True), "yes")
        self.assertEqual(csv_safe(False), "no")
