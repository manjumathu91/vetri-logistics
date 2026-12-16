from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import make_mechanic
from apps.mechanical.models import MechanicalExpense
from apps.trips.tests.helpers import TripBase


def bill(name="bill.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 repair bill", content_type="application/pdf")


def png(name="p.png"):
    return SimpleUploadedFile(name, b"\x89PNG\r\n\x1a\n fake image bytes", content_type="image/png")


class MechBase(TripBase):
    """A trip that is IN_PROGRESS with Driver T1 (Supervisor `sup`, Manager `mgr`, Admin `adm`)."""

    def setUp(self):
        super().setUp()
        self.trip = self.started(km=1000)
        self.mechanic = make_mechanic("Selvam Garage")

    # ---- generic API call
    def api(self, user, method, name, data=None, fmt="json", expect=None, **url_kwargs):
        self.auth(user)
        url = reverse(name, kwargs=url_kwargs) if url_kwargs else reverse(name)
        client = getattr(self.client, method)
        resp = client(url, data, format=fmt) if method in ("post", "patch", "put") else client(url, data or {})
        if expect is not None:
            self.assertEqual(resp.status_code, expect, getattr(resp, "data", resp))
        return resp

    # ---- builders (all through the real API)
    def issue_payload(self, **over):
        data = {"trip": self.trip.pk, "category": "TYRE", "severity": "MAJOR",
                "description": "Rear left tyre burst", "location_text": "Near Hosur"}
        data.update(over)
        return data

    def make_issue(self, user=None, **over):
        resp = self.api(user or self.driver.user, "post", "mechanical-issue-list", self.issue_payload(**over), expect=201)
        return resp.data["id"]

    def expense_payload(self, issue_id, **over):
        data = {"issue": issue_id, "repair_details": "Replaced tyre and tube", "amount": "4500.00",
                "expense_date": timezone.localdate().isoformat(), "bill_number": "B-100", "bill": bill()}
        data.update(over)
        return {k: v for k, v in data.items() if v is not None}

    def make_expense(self, issue_id=None, user=None, expect=201, **over):
        issue_id = issue_id or self.make_issue()
        resp = self.api(user or self.driver.user, "post", "mechanical-expense-list",
                        self.expense_payload(issue_id, **over), fmt="multipart", expect=expect)
        return resp.data if expect != 201 else resp.data["id"]

    def verify_expense(self, eid, user=None, expect=200):
        return self.api(user or self.supervisor, "post", "mechanical-expense-verify", {}, pk=eid, expect=expect)

    def to_manager(self, eid, user=None, expect=200):
        return self.api(user or self.supervisor, "post", "mechanical-expense-submit-to-manager", {}, pk=eid, expect=expect)

    def pending_at_manager(self, **over):
        eid = self.make_expense(**over)
        self.verify_expense(eid)
        self.to_manager(eid)
        return eid

    def expense(self, eid):
        return MechanicalExpense.objects.get(pk=eid)
