from datetime import timedelta
from io import StringIO

from django.core.management import call_command

from apps.notifications.models import Notification
from apps.sos.models import SOSAction
from apps.sos.services import send_reminders

from .helpers import SOSBase

STAFF_TYPES = ["CALLED_DRIVER", "MECHANIC_ARRANGED", "REPLACEMENT_VEHICLE", "MEDICAL_HELP_ARRANGED",
               "POLICE_INFORMED", "CUSTOMER_INFORMED", "NOTE"]


class ActionTakenTests(SOSBase):
    def setUp(self):
        super().setUp()
        self.sid = self.sos_id()

    def act(self, user, action_type, description="", expect=None, pk=None):
        return self.api(user, "post", "sos-actions", {"action_type": action_type, "description": description},
                        pk=pk or self.sid, expect=expect)

    def test_staff_record_every_kind_of_action(self):
        for user in (self.admin, self.manager, self.supervisor):
            for action_type in STAFF_TYPES:
                with self.subTest(user=user.username, action=action_type):
                    resp = self.act(user, action_type, "Done and confirmed with the driver", expect=201)
                    self.assertEqual(resp.data["action_type"], action_type)
                    self.assertEqual((resp.data["actor"], resp.data["actor_role"]), (user.pk, user.role))

    def test_police_informed_is_only_a_record_typed_by_staff(self):
        resp = self.act(self.manager, "POLICE_INFORMED", "Called Hosur police station, FIR ref 123", expect=201)
        self.assertIn("recorded manually", resp.data["action_type_display"])
        self.assertEqual(resp.data["description"], "Called Hosur police station, FIR ref 123")
        # nothing was sent anywhere except the in-app update for the driver
        self.assertEqual(Notification.objects.filter(event="SOS_UPDATE").count(), 1)
        self.assertEqual(Notification.objects.get(event="SOS_UPDATE").recipient, self.driver.user)

    def test_note_needs_text_other_actions_do_not(self):
        self.act(self.manager, "NOTE", "", expect=400)
        self.act(self.manager, "NOTE", "ok", expect=400)
        self.act(self.manager, "CALLED_DRIVER", "", expect=201)

    def test_invalid_and_system_types_are_refused(self):
        for bad in ("RAISED", "ACKNOWLEDGED", "RESOLVED", "REMINDER_SENT", "TELEPORT", "DRIVER_NOTE"):
            with self.subTest(action=bad):
                resp = self.act(self.manager, bad, "Trying something", expect=400)
                self.assertIn("action_type", resp.data["error"]["details"])
        self.assertEqual(self.alert(self.sid).actions.count(), 1)  # only the RAISED entry

    def test_driver_can_post_notes_on_their_own_sos_only(self):
        resp = self.act(self.driver.user, "DRIVER_NOTE", "Help has arrived, mechanic is here", expect=201)
        self.assertEqual(resp.data["action_type"], "DRIVER_NOTE")
        for bad in ("NOTE", "POLICE_INFORMED", "CALLED_DRIVER"):
            self.act(self.driver.user, bad, "I am staff now", expect=400)
        self.act(self.driver.user, "DRIVER_NOTE", "", expect=400)
        self.act(self.driver2.user, "DRIVER_NOTE", "Not my SOS here", expect=404)

    def test_unassigned_supervisor_cannot_act(self):
        self.other_trip_for_driver2()
        self.act(self.supervisor2, "NOTE", "Not my trip at all", expect=404)

    def test_staff_actions_notify_the_driver_and_driver_notes_notify_staff(self):
        self.act(self.manager, "MECHANIC_ARRANGED", "Mechanic Selvam is on the way", expect=201)
        note = Notification.objects.get(recipient=self.driver.user, event="SOS_UPDATE")
        self.assertIn("Mechanic arranged", note.body)
        self.assertIn("Selvam", note.body)
        self.act(self.driver.user, "DRIVER_NOTE", "Mechanic reached me", expect=201)
        for user in (self.manager, self.manager2, self.admin, self.supervisor):
            self.assertTrue(
                Notification.objects.filter(recipient=user, event="SOS_UPDATE", body__contains="Mechanic reached").exists(),
                user,
            )

    def test_history_listing(self):
        self.api(self.manager, "post", "sos-acknowledge", {"note": "On it"}, pk=self.sid, expect=200)
        self.act(self.supervisor, "CALLED_DRIVER", "Driver is safe", expect=201)
        self.act(self.driver.user, "DRIVER_NOTE", "Waiting near the toll", expect=201)
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            resp = self.api(user, "get", "sos-actions", pk=self.sid, expect=200)
            self.assertEqual([a["action_type"] for a in resp.data],
                             ["RAISED", "ACKNOWLEDGED", "CALLED_DRIVER", "DRIVER_NOTE"], user)
            self.assertEqual(resp.data[2]["actor_name"], "sup")
        self.api(self.driver2.user, "get", "sos-actions", pk=self.sid, expect=404)

    def test_actions_are_append_only_through_the_api(self):
        self.act(self.manager, "NOTE", "First note")
        action_id = SOSAction.objects.filter(action_type="NOTE").get().pk
        for method in ("patch", "put", "delete"):
            resp = self.api(self.admin, method, "sos-detail", {}, pk=self.sid)
            self.assertEqual(resp.status_code, 405)
        self.assertTrue(SOSAction.objects.filter(pk=action_id).exists())


class ReminderTests(SOSBase):
    def setUp(self):
        super().setUp()
        self.sid = self.sos_id()
        self.created = self.alert(self.sid).created_at

    def at(self, minutes, **kw):
        return send_reminders(minutes=10, now=self.created + timedelta(minutes=minutes), **kw)

    def test_reminder_goes_out_only_after_the_waiting_time(self):
        self.assertEqual(self.at(9), 0)
        self.assertEqual(self.at(11), 1)
        for user in (self.manager, self.manager2, self.admin, self.supervisor):
            note = Notification.objects.get(recipient=user, event="SOS_REMINDER")
            self.assertEqual(note.priority, "HIGH")
            self.assertIn("11 minutes", note.body)
        self.assertFalse(Notification.objects.filter(event="SOS_REMINDER", recipient=self.driver.user).exists())
        record = self.alert(self.sid).actions.get(action_type="REMINDER_SENT")
        self.assertIsNone(record.actor)

    def test_reminders_are_spaced_and_capped(self):
        self.assertEqual(self.at(11), 1)
        self.assertEqual(self.at(15), 0)      # too soon after the last reminder
        self.assertEqual(self.at(22), 1)
        self.assertEqual(self.at(33), 1)
        self.assertEqual(self.at(60), 0)      # SOS_MAX_REMINDERS (3) reached
        self.assertEqual(self.alert(self.sid).reminder_count, 3)
        self.assertEqual(Notification.objects.filter(event="SOS_REMINDER", recipient=self.manager).count(), 3)

    def test_acknowledged_alerts_are_not_reminded(self):
        self.api(self.manager, "post", "sos-acknowledge", {}, pk=self.sid, expect=200)
        self.assertEqual(self.at(30), 0)

    def test_management_command(self):
        from apps.sos.models import SOSAlert

        SOSAlert.objects.filter(pk=self.sid).update(created_at=self.created - timedelta(minutes=30))
        out = StringIO()
        call_command("remind_unacknowledged_sos", "--minutes", "10", stdout=out)
        self.assertIn("Sent 1 SOS reminder", out.getvalue())
        out = StringIO()
        call_command("remind_unacknowledged_sos", "--minutes", "10", stdout=out)
        self.assertIn("Sent 0 SOS reminder", out.getvalue())
