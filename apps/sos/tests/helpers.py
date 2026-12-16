from apps.core.testing import make_driver
from apps.mechanical.tests.helpers import MechBase
from apps.sos.models import SOSAlert


class SOSBase(MechBase):
    """Trip `self.trip` is IN_PROGRESS with Driver T1 / Supervisor `sup`. Driver T2 has no trip yet."""

    def sos_payload(self, **over):
        data = {"category": "VEHICLE_BREAKDOWN", "description": "Engine seized on the highway",
                "location_text": "NH44 near Krishnagiri"}
        data.update(over)
        return data

    def raise_sos(self, user=None, expect=201, **over):
        return self.api(user or self.driver.user, "post", "sos-list", self.sos_payload(**over), expect=expect)

    def alert(self, pk):
        return SOSAlert.objects.get(pk=pk)

    def sos_id(self, user=None, **over):
        return self.raise_sos(user, **over).data["id"]

    def other_trip_for_driver2(self):
        """A second running trip (Driver T2, Supervisor sup2)."""
        trip = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk, supervisor=self.supervisor2)
        return self.started(trip, km=50)

    def driver3(self):
        return make_driver("T3")
