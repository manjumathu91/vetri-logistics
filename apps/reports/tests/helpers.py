from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.testing import make_driver, make_vehicle
from apps.sos.tests.helpers import SOSBase
from apps.trips.tests.helpers import future


class ReportBase(SOSBase):
    """A small but complete data set (all trips are scheduled about two days from now):

    A  driver T1, vehicle 1, sup   COMPLETED   300 km, no scheduled end
    B  driver T2, vehicle 2, sup2  COMPLETED   150 km, finished before its scheduled end (on time)
    C  no driver, vehicle 1, sup   CANCELLED
    D  driver T1, vehicle 1, sup   SUBMITTED_TO_MANAGER
    E  driver T2, vehicle 2, sup2  MANAGER_APPROVED
    F  driver T3, vehicle 3, sup   MANAGER_CORRECTION
    Expenses on A: 3000 approved, 500 rejected, 2000 waiting for the Manager, 1000 submitted by the driver.
    SOS: breakdown (A, resolved), road accident (A, open), cargo emergency (B, open).
    Mechanical issue: one on A.
    """

    def setUp(self):
        super().setUp()
        self.t3 = make_driver("T3")
        self.vehicle3 = make_vehicle("TN40TR0003", inspected=True, capacity_tons=Decimal("10.00"))
        self.A = self.trip

        issue = self.issue_a = self.make_issue()
        self.exp_approved = self.pending_at_manager(issue_id=issue, bill_number="R-1", amount="3000.00")
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=self.exp_approved, expect=200)
        self.exp_rejected = self.pending_at_manager(issue_id=issue, bill_number="R-2", amount="500.00")
        self.api(self.manager, "post", "mechanical-expense-reject", {"reason": "Not a trip related repair"},
                 pk=self.exp_rejected, expect=200)
        self.exp_waiting = self.pending_at_manager(issue_id=issue, bill_number="R-3", amount="2000.00")
        self.exp_driver = self.make_expense(issue, bill_number="R-4", amount="1000.00")

        self.s_resolved = self.sos_id(category="VEHICLE_BREAKDOWN")
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.s_resolved, expect=200)
        self.api(self.manager, "post", "sos-resolve", {"resolution_summary": "Tow truck arrived"},
                 pk=self.s_resolved, expect=200)
        self.s_open = self.sos_id(category="ROAD_ACCIDENT")

        self.B = self.started(self.admin_approved(
            driver=self.driver2, vehicle=self.vehicle2.pk, supervisor=self.supervisor2,
            scheduled_end=future(days=5).isoformat()), km=100)
        self.s_b = self.sos_id(user=self.driver2.user, category="CARGO_EMERGENCY")

        self.finish(self.A, 1300)
        self.finish(self.B, 250)

        self.C = self.to_supervisor()
        self.call(self.manager, "trip-cancel", self.C, {"reason": "Customer cancelled the order"}, expect=200)
        self.D = self.submitted()
        self.E = self.manager_approved(driver=self.driver2, vehicle=self.vehicle2.pk, supervisor=self.supervisor2)
        self.F = self.submitted(driver=self.t3, vehicle=self.vehicle3.pk)
        self.call(self.manager, "trip-manager-request-correction", self.F, {"reason": "Wrong vehicle for this cargo"}, expect=200)

    def finish(self, trip, end_km):
        trip = self.refresh(trip)
        self.call(trip.driver.user, "trip-end", trip, {"end_odometer_km": end_km}, expect=200)
        self.call(trip.driver.user, "trip-complete", trip, {
            "summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"}, expect=200)

    # ---- request helpers
    def rng(self, **extra):
        today = timezone.localdate()
        params = {"date_from": (today - timedelta(days=1)).isoformat(),
                  "date_to": (today + timedelta(days=10)).isoformat()}
        params.update(extra)
        return params

    def report(self, user, name, expect=200, **params):
        return self.api(user, "get", name, self.rng(**params), expect=expect)

    @staticmethod
    def by_group(resp):
        return {row["group"]: row for row in resp.data["rows"]}
