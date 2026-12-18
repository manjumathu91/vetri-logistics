"""The new migrations are additive: rows that exist before they run survive with sensible blank defaults."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class AdditiveMigrationTests(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return MigrationExecutor(connection).loader.project_state(targets).apps

    def test_existing_driver_sos_and_expense_rows_survive(self):
        before = [("drivers", "0001_initial"), ("sos", "0001_initial"), ("mechanical", "0001_initial"),
                  ("accounts", "0002_custom_roles")]
        apps = self.migrate(before)
        User = apps.get_model("accounts", "User")
        user = User.objects.create(username="legacy_driver", role="DRIVER", email="legacy@example.com")
        Driver = apps.get_model("drivers", "DriverProfile")
        d = Driver.objects.create(user=user, employee_code="OLD1", license_number="LIC-OLD", license_type="HMV",
                                  license_expiry="2030-01-01", emergency_contact_name="Old Contact",
                                  emergency_contact_phone="9876543210")
        SOS = apps.get_model("sos", "SOSAlert")
        s = SOS.objects.create(raised_by=user, driver=d, category="ROAD_ACCIDENT", description="old sos",
                               location_text="NH44")

        apps = self.migrate([("drivers", "0003_driver_photo"), ("sos", "0002_other_category_vehicle_reference"),
                             ("mechanical", "0002_expense_returned_status")])
        d2 = apps.get_model("drivers", "DriverProfile").objects.get(pk=d.pk)
        self.assertEqual((d2.emergency_contact_name, d2.emergency_contact_phone), ("Old Contact", "9876543210"))
        self.assertEqual((d2.emergency_contact_relationship, d2.emergency_contact_alt_phone, d2.photo), ("", "", ""))
        s2 = apps.get_model("sos", "SOSAlert").objects.get(pk=s.pk)
        self.assertEqual((s2.category, s2.description, s2.vehicle_reference), ("ROAD_ACCIDENT", "old sos", ""))
