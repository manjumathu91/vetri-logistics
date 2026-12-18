"""Trip-start alerts go to the trip Supervisor and every Manager ONLY (no Admin). Breakdown alerts go to the Supervisor,
the creating Manager, every Manager and every Admin."""
from apps.notifications.models import Notification

from .helpers import MechBase


class OperationsRecipientTests(MechBase):
    def recipients(self, event):
        qs = Notification.objects.filter(event=event)
        users = [n.recipient for n in qs]
        self.assertEqual(len(users), len(set(users)), "no user may be notified twice")
        return set(users)

    def test_trip_start_reaches_supervisor_and_all_managers_only(self):
        # MechBase.setUp already started the trip
        started = self.recipients("TRIP_STARTED")
        self.assertEqual(started, {self.supervisor, self.manager, self.manager2})
        self.assertNotIn(self.admin, started)
        self.assertNotIn(self.driver.user, started)

    def test_breakdown_report_reaches_supervisor_all_managers_and_admins(self):
        self.make_issue()
        self.assertEqual(self.recipients("MECHANICAL_ISSUE_REPORTED"),
                         {self.supervisor, self.manager, self.manager2, self.admin})

    def test_another_supervisor_is_not_notified(self):
        self.make_issue()
        self.assertNotIn(self.supervisor2, self.recipients("MECHANICAL_ISSUE_REPORTED"))
        self.assertNotIn(self.supervisor2, self.recipients("TRIP_STARTED"))
