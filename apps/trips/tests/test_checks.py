from datetime import timedelta
from decimal import Decimal

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.documents import services as document_services

from .helpers import TripBase, future, pdf

ALL_OK = {"trip_details_ok": True, "driver_ok": True, "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}


class AutomatedCheckTests(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.to_supervisor()

    def checks(self, trip=None):
        resp = self.call(self.supervisor, "trip-checks", trip or self.trip, method="get", expect=200)
        return resp.data

    def test_checks_endpoint_roles(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.call(user, "trip-checks", self.trip, method="get", expect=200)
        self.call(self.driver.user, "trip-checks", self.trip, method="get", expect=403)

    def test_no_driver_is_reported(self):
        data = self.checks()
        self.assertEqual(data["driver"], ["No driver is assigned."])
        self.assertFalse(data["all_clear"])

    def test_clean_trip_is_all_clear(self):
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)
        data = self.checks()
        self.assertTrue(data["all_clear"], data)

    def test_cannot_claim_ok_for_missing_driver(self):
        resp = self.call(self.supervisor, "trip-verify", self.trip, ALL_OK, expect=400)
        self.assertEqual(resp.data["error"]["details"]["driver_ok"], ["No driver is assigned."])
        self.assertEqual(self.trip.verifications.count(), 0)

    def test_expired_licence_before_trip_date(self):
        self.driver.license_expiry = timezone.localdate() - timedelta(days=1)
        self.driver.save()
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)
        self.assertTrue(any("licence" in i.lower() for i in self.checks()["driver"]))
        resp = self.call(self.supervisor, "trip-verify", self.trip, ALL_OK, expect=400)
        self.assertIn("driver_ok", resp.data["error"]["details"])
        # honestly recording the failure is allowed
        self.call(self.supervisor, "trip-verify", self.trip, {**ALL_OK, "driver_ok": False}, expect=201)

    def test_licence_valid_on_trip_date_but_not_today_is_judged_by_trip_date(self):
        self.driver.license_expiry = timezone.localdate() + timedelta(days=5)
        self.driver.save()
        late = self.make_trip(scheduled_start=future(days=10).isoformat())
        late = self.to_supervisor(late)
        self.call(self.supervisor, "trip-assign-driver", late, {"driver": self.driver.pk}, expect=200)
        self.assertTrue(any("licence" in i.lower() for i in self.checks(late)["driver"]))

    def test_vehicle_compliance_dates_checked_against_trip_date(self):
        self.vehicle.insurance_expiry = timezone.localdate() + timedelta(days=1)  # trip is in 2 days
        self.vehicle.save()
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)
        issues = self.checks()["vehicle"]
        self.assertTrue(any("insurance" in i for i in issues), issues)
        resp = self.call(self.supervisor, "trip-verify", self.trip, ALL_OK, expect=400)
        self.assertIn("vehicle_ok", resp.data["error"]["details"])

    def test_vehicle_not_active(self):
        self.vehicle.status = "UNDER_MAINTENANCE"
        self.vehicle.save()
        self.assertTrue(any("not active" in i for i in self.checks()["vehicle"]))

    def test_cargo_over_capacity_is_flagged_if_capacity_drops_later(self):
        self.vehicle.capacity_tons = Decimal("5.00")  # cargo is 8 t
        self.vehicle.save()
        self.assertTrue(any("exceeds" in i for i in self.checks()["trip_details"]))

    def test_inactive_driver_login(self):
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)
        self.driver.user.is_active = False
        self.driver.user.save()
        self.assertTrue(any("login" in i for i in self.checks()["driver"]))


class ConflictTests(TripBase):
    def setUp(self):
        super().setUp()
        self.first = self.submitted()  # driver T1 + vehicle 1, occupies the slot

    def second(self, **over):
        trip = self.to_supervisor(supervisor=self.supervisor2, **over)
        self.call(self.supervisor2, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        return trip

    def checks(self, trip):
        return self.call(self.supervisor2, "trip-checks", trip, method="get", expect=200).data

    def test_driver_double_booking_detected(self):
        trip = self.second(vehicle=self.vehicle2.pk)
        issues = self.checks(trip)["driver"]
        self.assertTrue(any(self.first.trip_no in i for i in issues), issues)
        resp = self.call(self.supervisor2, "trip-verify", trip, ALL_OK, expect=400)
        self.assertIn("driver_ok", resp.data["error"]["details"])

    def test_vehicle_double_booking_detected(self):
        trip = self.to_supervisor(supervisor=self.supervisor2)  # same vehicle
        self.call(self.supervisor2, "trip-assign-driver", trip, {"driver": self.driver2.pk}, expect=200)
        issues = self.checks(trip)["vehicle"]
        self.assertTrue(any(self.first.trip_no in i for i in issues), issues)

    def test_non_overlapping_slot_is_fine(self):
        trip = self.second(scheduled_start=future(days=5).isoformat())
        self.assertEqual(self.checks(trip)["driver"], [])

    def test_explicit_end_time_defines_the_window(self):
        short = self.make_trip(
            vehicle=self.vehicle2.pk, scheduled_start=future(days=2, hours=1).isoformat(),
            scheduled_end=future(days=2, hours=3).isoformat(),
        )
        self.call(self.manager, "trip-assign-supervisor", short, {"supervisor": self.supervisor2.pk}, expect=200)
        self.call(self.supervisor2, "trip-assign-driver", short, {"driver": self.driver.pk}, expect=200)
        self.assertTrue(self.checks(short)["driver"])  # inside the first trip's 24h default window

    def test_trips_still_being_prepared_do_not_block(self):
        other = self.to_supervisor(supervisor=self.supervisor2, vehicle=self.vehicle2.pk)
        self.call(self.supervisor2, "trip-assign-driver", other, {"driver": self.driver2.pk}, expect=200)
        third = self.to_supervisor(vehicle=self.vehicle2.pk)
        self.call(self.supervisor, "trip-assign-driver", third, {"driver": self.driver2.pk}, expect=200)
        self.assertEqual(self.call(self.supervisor, "trip-checks", third, method="get").data["driver"], [])

    def test_conflict_detected_again_at_submission(self):
        # two trips verified while the other was still unsubmitted, then one gets submitted first
        a = self.to_supervisor(supervisor=self.supervisor2, vehicle=self.vehicle2.pk)
        self.call(self.supervisor2, "trip-assign-driver", a, {"driver": self.driver2.pk}, expect=200)
        self.call(self.supervisor2, "trip-verify", a, ALL_OK, expect=201)
        b = self.to_supervisor(vehicle=self.vehicle2.pk)
        self.call(self.supervisor, "trip-assign-driver", b, {"driver": self.driver2.pk}, expect=200)
        self.call(self.supervisor, "trip-verify", b, ALL_OK, expect=201)
        self.call(self.supervisor2, "trip-submit-to-manager", a, expect=200)
        resp = self.call(self.supervisor, "trip-submit-to-manager", b, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])
        self.assertEqual(self.refresh(b).status, "ASSIGNED_TO_SUPERVISOR")

    def test_licence_expiring_after_verification_blocks_submission(self):
        trip = self.verified(driver=self.driver2, vehicle=self.vehicle2.pk)
        self.driver2.license_expiry = timezone.localdate()  # expires before the trip date now
        self.driver2.save()
        resp = self.call(trip.supervisor, "trip-submit-to-manager", trip, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])


@override_settings(TRIP_REQUIRED_DRIVER_DOCS=["LICENSE"], TRIP_REQUIRED_VEHICLE_DOCS=["RC"])
class DocumentCheckTests(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.to_supervisor()
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)

    def issues(self):
        return self.call(self.supervisor, "trip-checks", self.trip, method="get", expect=200).data["documents"]

    def add(self, owner_field, owner, doc_type, **extra):
        return document_services.create_document(
            uploaded_by=self.manager, file=pdf(), document_type=doc_type, **{owner_field: owner}, **extra
        )

    def test_missing_documents(self):
        issues = self.issues()
        self.assertIn("Driver: LICENSE document is missing.", issues)
        self.assertIn("Vehicle: RC document is missing.", issues)

    def test_unverified_then_verified(self):
        lic = self.add("driver", self.driver, "LICENSE")
        rc = self.add("vehicle", self.vehicle, "RC")
        self.assertEqual(sorted(self.issues()),
                         ["Driver: LICENSE document is not verified.", "Vehicle: RC document is not verified."])
        resp = self.call(self.supervisor, "trip-verify", self.trip, ALL_OK, expect=400)
        self.assertIn("documents_ok", resp.data["error"]["details"])
        document_services.verify_document(lic, verified_by=self.supervisor)
        document_services.verify_document(rc, verified_by=self.supervisor)
        self.assertEqual(self.issues(), [])
        self.call(self.supervisor, "trip-verify", self.trip, ALL_OK, expect=201)

    def test_expired_document(self):
        lic = self.add("driver", self.driver, "LICENSE", expiry_date=timezone.localdate() - timedelta(days=1))
        document_services.verify_document(lic, verified_by=self.supervisor)
        self.assertIn("Driver: LICENSE document has expired.", self.issues())

    def test_a_valid_renewal_satisfies_the_requirement(self):
        old = self.add("driver", self.driver, "LICENSE", expiry_date=timezone.localdate() - timedelta(days=30))
        new = self.add("driver", self.driver, "LICENSE", expiry_date=timezone.localdate() + timedelta(days=400))
        document_services.verify_document(new, verified_by=self.supervisor)
        self.assertNotIn("Driver: LICENSE document has expired.", self.issues())
        self.assertNotIn("Driver: LICENSE document is not verified.", self.issues())

    def test_documents_judged_at_trip_date(self):
        lic = self.add("driver", self.driver, "LICENSE", expiry_date=timezone.localdate() + timedelta(days=1))
        document_services.verify_document(lic, verified_by=self.supervisor)
        self.assertIn("Driver: LICENSE document has expired.", self.issues())  # trip is in 2 days


class TripDocumentTests(TripBase):
    def upload(self, user, **over):
        self.auth(user)
        data = {"trip": self.trip.pk, "document_type": "EWAY_BILL", "document_number": "EW123", "file": pdf()}
        data.update(over)
        data = {k: v for k, v in data.items() if v is not None}
        return self.client.post(reverse("document-list"), data, format="multipart")

    def setUp(self):
        super().setUp()
        self.trip = self.to_supervisor()
        self.call(self.supervisor, "trip-assign-driver", self.trip, {"driver": self.driver.pk}, expect=200)

    def test_manager_uploads_trip_document(self):
        resp = self.upload(self.manager)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["owner_type"], "TRIP")
        self.assertEqual(resp.data["trip_no"], self.trip.trip_no)

    def test_wrong_type_or_multiple_owners_rejected(self):
        self.assertEqual(self.upload(self.manager, document_type="LICENSE").status_code, 400)
        self.assertEqual(self.upload(self.manager, driver=self.driver.pk).status_code, 400)

    def test_supervisor_and_driver_cannot_upload(self):
        self.assertEqual(self.upload(self.supervisor).status_code, 403)
        self.assertEqual(self.upload(self.driver.user).status_code, 403)

    def test_assigned_driver_sees_trip_documents_but_other_driver_does_not(self):
        doc_id = self.upload(self.manager).data["id"]
        self.auth(self.driver.user)
        self.assertEqual(self.client.get(reverse("document-list")).data["count"], 1)
        self.assertEqual(self.client.get(reverse("document-download", args=[doc_id])).status_code, 200)
        self.auth(self.driver2.user)
        self.assertEqual(self.client.get(reverse("document-list")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("document-detail", args=[doc_id])).status_code, 404)

    def test_filter_by_trip(self):
        self.upload(self.manager)
        self.auth(self.supervisor)
        self.assertEqual(self.client.get(reverse("document-list"), {"trip": self.trip.pk}).data["count"], 1)
        self.assertEqual(self.client.get(reverse("document-list"), {"owner_type": "TRIP"}).data["count"], 1)
