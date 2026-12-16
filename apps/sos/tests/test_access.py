from datetime import timedelta

from django.utils import timezone

from apps.sos.models import SOSAlert

from .helpers import SOSBase


class SOSAccessTests(SOSBase):
    def setUp(self):
        super().setUp()
        self.trip2 = self.other_trip_for_driver2()
        self.d3 = self.driver3()
        self.s1 = self.sos_id(category="VEHICLE_BREAKDOWN", location_text="Krishnagiri")          # trip 1, sup
        self.s2 = self.sos_id(user=self.driver2.user, category="ROAD_ACCIDENT", location_text="Salem")  # trip 2, sup2
        self.s3 = self.sos_id(user=self.d3.user, category="DRIVER_HEALTH", location_text="Vellore")     # no trip

    def ids(self, user, **params):
        resp = self.api(user, "get", "sos-list", params, expect=200)
        return {r["id"] for r in resp.data["results"]}

    def test_admin_and_manager_see_everything(self):
        everything = {self.s1, self.s2, self.s3}
        for user in (self.admin, self.manager, self.manager2):
            self.assertEqual(self.ids(user), everything)

    def test_supervisors_see_their_trips_and_trip_less_alerts(self):
        self.assertEqual(self.ids(self.supervisor), {self.s1, self.s3})
        self.assertEqual(self.ids(self.supervisor2), {self.s2, self.s3})
        self.api(self.supervisor, "get", "sos-detail", pk=self.s2, expect=404)
        self.api(self.supervisor2, "get", "sos-detail", pk=self.s1, expect=404)
        self.api(self.supervisor, "get", "sos-detail", pk=self.s3, expect=200)

    def test_drivers_see_only_their_own(self):
        self.assertEqual(self.ids(self.driver.user), {self.s1})
        self.assertEqual(self.ids(self.driver2.user), {self.s2})
        self.assertEqual(self.ids(self.d3.user), {self.s3})
        self.api(self.driver.user, "get", "sos-detail", pk=self.s2, expect=404)
        self.api(self.driver.user, "get", "sos-detail", pk=self.s1, expect=200)

    def test_anonymous_denied(self):
        self.client.credentials()
        self.assertEqual(self.client.get("/api/v1/sos/").status_code, 401)

    def test_newest_first(self):
        resp = self.api(self.admin, "get", "sos-list", expect=200)
        self.assertEqual([r["id"] for r in resp.data["results"]], [self.s3, self.s2, self.s1])

    def test_filters(self):
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.s1, expect=200)
        self.api(self.manager, "post", "sos-resolve", {"resolution_summary": "Tow truck arrived"}, pk=self.s2, expect=200)
        self.assertEqual(self.ids(self.manager, status="ACKNOWLEDGED"), {self.s1})
        self.assertEqual(self.ids(self.manager, status="RESOLVED"), {self.s2})
        self.assertEqual(self.ids(self.manager, active="true"), {self.s1, self.s3})
        self.assertEqual(self.ids(self.manager, active="false"), {self.s2})
        self.assertEqual(self.ids(self.manager, unacknowledged="true"), {self.s3})
        self.assertEqual(self.ids(self.manager, category="DRIVER_HEALTH"), {self.s3})
        self.assertEqual(self.ids(self.manager, trip=self.trip.pk), {self.s1})
        self.assertEqual(self.ids(self.manager, driver=self.driver2.pk), {self.s2})
        self.assertEqual(self.ids(self.manager, search="Salem"), {self.s2})
        today = timezone.localdate().isoformat()
        self.assertEqual(self.ids(self.manager, date_from=today, date_to=today), {self.s1, self.s2, self.s3})
        self.assertEqual(self.ids(self.manager, date_from=(timezone.localdate() + timedelta(days=1)).isoformat()), set())

    def test_summary(self):
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.s1, expect=200)
        resp = self.api(self.admin, "get", "sos-summary", expect=200)
        self.assertEqual(resp.data["by_status"], {"OPEN": 2, "ACKNOWLEDGED": 1, "RESOLVED": 0})
        self.assertEqual(resp.data["active"], 3)
        self.assertEqual(resp.data["unacknowledged"], 2)
        self.assertEqual(resp.data["by_category"]["ROAD_ACCIDENT"], 1)
        self.assertEqual(resp.data["by_category"]["POLICE_CASE"], 0)
        sup = self.api(self.supervisor, "get", "sos-summary", expect=200)
        self.assertEqual(sum(sup.data["by_status"].values()), 2)
        mine = self.api(self.driver.user, "get", "sos-summary", expect=200)
        self.assertEqual(sum(mine.data["by_status"].values()), 1)


class AcknowledgeTests(SOSBase):
    def setUp(self):
        super().setUp()
        self.sid = self.sos_id()

    def ack(self, user, data=None, expect=None, pk=None):
        return self.api(user, "post", "sos-acknowledge", data or {}, pk=pk or self.sid, expect=expect)

    def test_manager_acknowledges(self):
        resp = self.ack(self.manager, {"note": "Calling the driver now"}, expect=200)
        self.assertEqual(resp.data["status"], "ACKNOWLEDGED")
        self.assertEqual((resp.data["acknowledged_by"], resp.data["acknowledged_by_name"]), (self.manager.pk, "mgr"))
        self.assertIsNotNone(resp.data["acknowledged_at"])
        self.assertGreaterEqual(resp.data["minutes_to_acknowledge"], 0)
        record = self.alert(self.sid).actions.get(action_type="ACKNOWLEDGED")
        self.assertEqual((record.actor, record.description), (self.manager, "Calling the driver now"))

    def test_admin_manager_and_assigned_supervisor_can_each_acknowledge(self):
        for user, category in ((self.admin, "ROAD_ACCIDENT"), (self.manager2, "CARGO_EMERGENCY"),
                               (self.supervisor, "SECURITY_SAFETY")):
            with self.subTest(user=user.username):
                sid = self.sos_id(category=category)
                self.assertEqual(self.ack(user, pk=sid, expect=200).data["acknowledged_by"], user.pk)

    def test_driver_and_unassigned_supervisor_cannot_acknowledge(self):
        self.other_trip_for_driver2()
        self.ack(self.driver.user, expect=403)
        self.ack(self.supervisor2, expect=404)  # not their trip, so the alert is not even visible
        self.assertEqual(self.alert(self.sid).status, "OPEN")

    def test_everyone_else_and_the_driver_are_told_but_not_the_actor(self):
        self.ack(self.manager, expect=200)
        from apps.notifications.models import Notification

        for user in (self.driver.user, self.manager2, self.admin, self.supervisor):
            self.assertTrue(Notification.objects.filter(recipient=user, event="SOS_ACKNOWLEDGED").exists(), user)
        self.assertFalse(Notification.objects.filter(recipient=self.manager, event="SOS_ACKNOWLEDGED").exists())

    def test_second_acknowledgement_is_rejected_and_names_the_first(self):
        self.ack(self.manager, expect=200)
        resp = self.ack(self.admin, expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")
        self.assertIn("mgr", resp.data["error"]["message"])
        self.assertEqual(self.alert(self.sid).acknowledged_by, self.manager)

    def test_resolved_alert_cannot_be_acknowledged(self):
        self.api(self.manager, "post", "sos-resolve", {"resolution_summary": "Driver is safe, help arrived"}, pk=self.sid, expect=200)
        self.ack(self.admin, expect=409)


class ResolveTests(SOSBase):
    def setUp(self):
        super().setUp()
        self.sid = self.sos_id()

    def resolve(self, user, summary="Tow truck arrived and the vehicle was repaired", expect=None, pk=None):
        data = {} if summary is None else {"resolution_summary": summary}
        return self.api(user, "post", "sos-resolve", data, pk=pk or self.sid, expect=expect)

    def test_resolve_after_acknowledgement(self):
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.sid, expect=200)
        resp = self.resolve(self.supervisor, expect=200)
        self.assertEqual(resp.data["status"], "RESOLVED")
        self.assertEqual(resp.data["resolved_by"], self.supervisor.pk)
        self.assertEqual(resp.data["resolution_summary"], "Tow truck arrived and the vehicle was repaired")
        self.assertEqual(resp.data["acknowledged_by"], self.manager.pk)  # acknowledger is kept
        self.assertGreaterEqual(resp.data["minutes_to_resolve"], 0)

    def test_resolving_an_open_alert_also_records_the_acknowledgement(self):
        resp = self.resolve(self.admin, expect=200)
        self.assertEqual(resp.data["status"], "RESOLVED")
        self.assertEqual(resp.data["acknowledged_by"], self.admin.pk)
        self.assertIsNotNone(resp.data["acknowledged_at"])

    def test_summary_is_required(self):
        self.resolve(self.manager, summary=None, expect=400)
        self.resolve(self.manager, summary="ok", expect=400)
        self.resolve(self.manager, summary="     ", expect=400)
        self.assertEqual(self.alert(self.sid).status, "OPEN")

    def test_driver_and_unassigned_supervisor_cannot_resolve(self):
        self.other_trip_for_driver2()
        self.resolve(self.driver.user, expect=403)
        self.resolve(self.supervisor2, expect=404)
        self.assertEqual(self.alert(self.sid).status, "OPEN")

    def test_resolution_is_final(self):
        self.resolve(self.manager, expect=200)
        resp = self.resolve(self.admin, expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")
        self.api(self.manager, "post", "sos-actions", {"action_type": "NOTE", "description": "Late note"},
                 pk=self.sid, expect=409)

    def test_driver_and_staff_are_told(self):
        from apps.notifications.models import Notification

        self.resolve(self.manager, expect=200)
        for user in (self.driver.user, self.admin, self.supervisor, self.manager2):
            self.assertTrue(Notification.objects.filter(recipient=user, event="SOS_RESOLVED").exists(), user)

    def test_history_ends_with_the_resolution(self):
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.sid, expect=200)
        self.resolve(self.manager, expect=200)
        resp = self.api(self.admin, "get", "sos-actions", pk=self.sid, expect=200)
        self.assertEqual([a["action_type"] for a in resp.data], ["RAISED", "ACKNOWLEDGED", "RESOLVED"])


class SOSNotThrottledTests(SOSBase):
    def test_emergency_requests_are_never_rate_limited(self):
        from django.core.cache import cache
        from django.test import override_settings

        cache.clear()
        self.addCleanup(cache.clear)
        categories = ["VEHICLE_BREAKDOWN", "ROAD_ACCIDENT", "DRIVER_HEALTH", "SECURITY_SAFETY", "CARGO_EMERGENCY"]
        with override_settings(API_THROTTLE_RATE="2/min"):
            for category in categories:
                self.raise_sos(category=category)  # 5 requests against a limit of 2 per minute
            self.api(self.driver.user, "get", "sos-list", expect=200)
            # other endpoints for the same user are limited as configured
            statuses = [self.api(self.driver.user, "get", "auth-me").status_code for _ in range(4)]
        self.assertIn(429, statuses)
