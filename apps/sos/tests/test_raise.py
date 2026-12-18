from django.test import override_settings

from apps.notifications.models import Notification, NotificationDelivery
from apps.sos.models import SOSAlert

from .helpers import SOSBase

EXPECTED_CATEGORIES = {
    "VEHICLE_BREAKDOWN": "Vehicle breakdown",
    "ROAD_ACCIDENT": "Road accident",
    "TYRE_MECHANICAL": "Tyre/mechanical problem",
    "DRIVER_HEALTH": "Driver health emergency",
    "SECURITY_SAFETY": "Security/safety issue",
    "CARGO_EMERGENCY": "Cargo emergency",
    "POLICE_ASSISTANCE": "Police assistance",
    "POLICE_CASE": "Police case",
    "OTHER": "Other Emergency",
}


class RaiseSOSTests(SOSBase):
    def test_driver_raises_sos_and_trip_driver_details_are_attached(self):
        self.driver.user.phone = "+919876500111"
        self.driver.user.save()
        resp = self.raise_sos(contact_phone="+919876500222")
        data = resp.data
        self.assertEqual((data["status"], data["category"]), ("OPEN", "VEHICLE_BREAKDOWN"))
        self.assertEqual(data["category_display"], "Vehicle breakdown")
        self.assertEqual(data["location_text"], "NH44 near Krishnagiri")
        self.assertEqual(data["contact_phone"], "+919876500222")
        self.assertEqual(data["raised_by"], self.driver.user.pk)
        self.assertEqual((data["driver"], data["driver_employee_code"]), (self.driver.pk, "T1"))
        self.assertEqual(data["driver_phone"], "+919876500111")
        self.assertEqual(data["trip"], self.trip.pk)
        self.assertEqual(data["trip_no"], self.trip.trip_no)
        self.assertEqual((data["trip_origin"], data["trip_destination"]), ("Chennai", "Bengaluru"))
        self.assertEqual(data["vehicle_registration"], "TN40TR0001")
        self.assertEqual((data["supervisor"], data["supervisor_name"]), (self.supervisor.pk, "sup"))
        self.assertIsNotNone(data["raised_at"])
        self.assertEqual(data["actions_count"], 1)
        self.assertFalse(data["duplicate"])
        first = self.alert(data["id"]).actions.get()
        self.assertEqual((first.action_type, first.actor), ("RAISED", self.driver.user))

    def test_response_tells_the_driver_it_is_internal_only(self):
        advisory = self.raise_sos().data["advisory"]
        self.assertIn("internal company alert", advisory)
        self.assertIn("does NOT contact the police", advisory)
        self.assertIn("call the emergency services yourself", advisory)

    def test_all_nine_emergency_categories(self):
        self.assertEqual(dict(SOSAlert.Category.choices), EXPECTED_CATEGORIES)
        for value, label in EXPECTED_CATEGORIES.items():
            with self.subTest(category=value):
                resp = self.raise_sos(category=value)
                self.assertEqual(resp.data["category_display"], label)
        self.assertEqual(SOSAlert.objects.count(), 9)

    def test_contact_phone_defaults_to_the_drivers_phone(self):
        self.driver.user.phone = "+919876500111"
        self.driver.user.save()
        self.assertEqual(self.raise_sos().data["contact_phone"], "+919876500111")

    def test_explicit_trip_must_be_the_drivers_own(self):
        other = self.other_trip_for_driver2()
        resp = self.raise_sos(trip=other.pk, expect=400)
        self.assertIn("trip", resp.data["error"]["details"])
        resp = self.raise_sos(trip=self.trip.pk)
        self.assertEqual(resp.data["trip"], self.trip.pk)

    def test_sos_is_never_blocked_when_there_is_no_running_trip(self):
        resp = self.raise_sos(user=self.driver2.user)
        self.assertEqual(resp.status_code, 201)
        self.assertIsNone(resp.data["trip"])
        self.assertIsNone(resp.data["trip_no"])
        self.assertIsNone(resp.data["supervisor"])
        self.assertEqual(resp.data["driver_employee_code"], "T2")

    def test_sos_works_on_a_trip_that_has_not_started_yet(self):
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        resp = self.raise_sos(user=self.driver2.user, trip=approved.pk)
        self.assertEqual(resp.data["trip"], approved.pk)

    def test_validation(self):
        resp = self.api(self.driver.user, "post", "sos-list", {}, expect=400)
        for field in ("category", "description", "location_text"):
            self.assertIn(field, resp.data["error"]["details"])
        for field, over in {
            "category": {"category": "ALIEN_ATTACK"},
            "description": {"description": "x"},
            "location_text": {"location_text": " "},
            "contact_phone": {"contact_phone": "abc"},
        }.items():
            with self.subTest(field=field):
                resp = self.raise_sos(expect=400, **over)
                self.assertIn(field, resp.data["error"]["details"])
        self.assertEqual(SOSAlert.objects.count(), 0)

    def test_only_drivers_can_raise_sos(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.raise_sos(user=user, expect=403)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/sos/", self.sos_payload(), format="json").status_code, 401)
        self.assertEqual(SOSAlert.objects.count(), 0)


class DuplicateProtectionTests(SOSBase):
    def test_double_tap_returns_the_existing_alert_without_alerting_again(self):
        first = self.raise_sos()
        before = Notification.objects.filter(event="SOS_CREATED").count()
        second = self.raise_sos(expect=200)
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertTrue(second.data["duplicate"])
        self.assertEqual(SOSAlert.objects.count(), 1)
        self.assertEqual(Notification.objects.filter(event="SOS_CREATED").count(), before)

    def test_a_different_category_is_a_new_alert(self):
        self.raise_sos(category="VEHICLE_BREAKDOWN")
        self.raise_sos(category="ROAD_ACCIDENT")
        self.assertEqual(SOSAlert.objects.count(), 2)

    def test_after_resolution_a_new_alert_is_allowed(self):
        sid = self.sos_id()
        self.api(self.manager, "post", "sos-resolve", {"resolution_summary": "Tow truck arrived"}, pk=sid, expect=200)
        self.assertNotEqual(self.sos_id(), sid)

    def test_another_drivers_alert_is_not_a_duplicate(self):
        self.other_trip_for_driver2()
        self.raise_sos()
        self.raise_sos(user=self.driver2.user)
        self.assertEqual(SOSAlert.objects.count(), 2)

    @override_settings(SOS_DUPLICATE_WINDOW_SECONDS=0)
    def test_protection_can_be_switched_off(self):
        self.raise_sos()
        self.raise_sos()
        self.assertEqual(SOSAlert.objects.count(), 2)


class SOSAlertRoutingTests(SOSBase):
    def created_for(self, user):
        return Notification.objects.filter(recipient=user, event="SOS_CREATED")

    def test_manager_supervisor_and_admin_are_alerted(self):
        sid = self.sos_id()
        for user in (self.manager, self.manager2, self.admin, self.supervisor):
            note = self.created_for(user).get()
            self.assertEqual(note.priority, "HIGH")
            self.assertEqual((note.related_type, note.related_id), ("sosalert", sid))
            self.assertIn("Vehicle breakdown", note.title)
            self.assertIn(self.trip.trip_no, note.body)
            self.assertIn("NH44 near Krishnagiri", note.body)
            self.assertIn("Engine seized", note.body)

    def test_only_the_trips_supervisor_and_never_the_driver(self):
        self.other_trip_for_driver2()
        self.sos_id()
        self.assertFalse(self.created_for(self.supervisor2).exists())
        self.assertFalse(self.created_for(self.driver.user).exists())
        self.assertFalse(self.created_for(self.driver2.user).exists())

    def test_without_a_trip_every_supervisor_is_alerted(self):
        self.raise_sos(user=self.driver2.user)
        for user in (self.supervisor, self.supervisor2, self.manager, self.admin):
            self.assertTrue(self.created_for(user).exists(), user)

    def test_alerts_use_push_email_and_sms(self):
        self.sos_id()
        note = self.created_for(self.manager).get()
        channels = set(NotificationDelivery.objects.filter(notification=note).values_list("channel", flat=True))
        self.assertEqual(channels, {"PUSH", "EMAIL", "SMS"})

    def test_deliveries_run_in_mock_mode_without_any_external_call(self):
        self.manager.phone = "+919876500333"
        self.manager.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.sos_id()
        note = self.created_for(self.manager).get()
        sms = note.deliveries.get(channel="SMS")
        self.assertEqual((sms.status, sms.provider), ("SENT", "mock"))

    def test_police_categories_do_not_claim_that_police_were_contacted(self):
        for category in ("POLICE_ASSISTANCE", "POLICE_CASE"):
            self.raise_sos(category=category)
        for note in Notification.objects.filter(event="SOS_CREATED", recipient=self.manager):
            text = (note.title + " " + note.body).lower()
            for phrase in ("has been contacted", "were contacted", "notified the police", "informed the police",
                           "police have been", "police were"):
                self.assertNotIn(phrase, text)
        self.assertEqual(Notification.objects.filter(event="SOS_CREATED", recipient=self.manager).count(), 2)


class SOSLiveAlertFeedTests(SOSBase):
    """What the web dashboards poll to show the live SOS banner."""

    def feed(self, user):
        resp = self.api(user, "get", "notification-list", {"is_read": "false", "event": "SOS_CREATED", "page_size": 10}, expect=200)
        return resp.data["results"]

    def test_admin_and_manager_each_get_an_unread_sos_alert_and_can_dismiss_it(self):
        sos_id = self.sos_id()
        for user in (self.admin, self.manager):
            items = self.feed(user)
            self.assertEqual(len(items), 1)
            self.assertEqual((items[0]["related_id"], items[0]["priority"]), (sos_id, "HIGH"))
        self.api(self.manager, "post", "notification-read", expect=200, pk=self.feed(self.manager)[0]["id"])
        self.assertEqual(self.feed(self.manager), [])
        self.assertEqual(len(self.feed(self.admin)), 1)  # dismissing is per person


class OtherEmergencyAndVehicleTests(SOSBase):
    def test_other_emergency_requires_a_real_description(self):
        resp = self.raise_sos(category="OTHER", description="help", expect=400)
        self.assertIn("description", resp.data["error"]["details"])
        ok = self.raise_sos(category="OTHER", description="Road blocked by protest, cannot move the truck")
        self.assertEqual(ok.data["category_display"], "Other Emergency")

    def test_vehicle_registration_is_optional_and_defaults_to_the_trip_vehicle(self):
        data = self.raise_sos().data
        self.assertEqual(data["vehicle_reference"], "")
        self.assertEqual(data["vehicle_registration"], "TN40TR0001")

    def test_vehicle_registration_is_normalised_stored_and_notified(self):
        data = self.raise_sos(category="TYRE_MECHANICAL", vehicle_registration=" tn 40-ab 1234 ").data
        self.assertEqual(data["vehicle_reference"], "TN40AB1234")
        self.assertEqual(data["vehicle_registration"], "TN40AB1234")
        note = Notification.objects.filter(event="SOS_CREATED").first()
        self.assertIn("TN40AB1234", note.body)

    def test_bad_vehicle_registration_rejected(self):
        for bad in ("A!", "TN40@@1234", "X" * 20):
            with self.subTest(bad=bad):
                resp = self.raise_sos(vehicle_registration=bad, expect=400)
                self.assertIn("vehicle_registration", resp.data["error"]["details"])
