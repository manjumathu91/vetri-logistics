"""Executable form of docs/contracts/login_contract.json - the SAME file is copied to the mobile project and checked
by its Jest test, so Backend and Mobile cannot drift apart silently."""
import json
from pathlib import Path

from django.conf import settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import PASSWORD, make_user

CONTRACT = json.loads((Path(settings.BASE_DIR) / "docs" / "contracts" / "login_contract.json").read_text())


class LoginContractTests(APITestCase):
    def setUp(self):
        make_user(Role.DRIVER, "drv", phone="+919876543210")

    def login(self, **body):
        return self.client.post(reverse("auth-login"), body, format="json")

    def test_documented_request_succeeds_with_documented_shape(self):
        body = {**CONTRACT["request"], "password": PASSWORD}
        self.assertEqual(sorted(body), sorted(CONTRACT["request_keys"]))
        resp = self.login(**body)
        self.assertEqual(resp.status_code, CONTRACT["success"]["status"])
        for key in CONTRACT["success"]["keys"]:
            self.assertIn(key, resp.data)
        for key in CONTRACT["success"]["user_keys"]:
            self.assertIn(key, resp.data["user"])

    def test_documented_errors(self):
        bad = CONTRACT["errors"]["invalid_credentials"]
        resp = self.login(phone="+919876543210", password="wrong-password")
        self.assertEqual((resp.status_code, resp.data["error"]["code"]), (bad["status"], bad["code"]))
        malformed = CONTRACT["errors"]["malformed_phone"]
        resp = self.login(phone="123", password=PASSWORD)
        self.assertEqual((resp.status_code, resp.data["error"]["code"]), (malformed["status"], malformed["code"]))
        self.assertIn(malformed["details_key"], resp.data["error"]["details"])

    def test_username_login_remains_for_web_staff_only(self):
        make_user(Role.MANAGER, "mgr")
        self.assertEqual(self.login(username="mgr", password=PASSWORD).status_code, 200)
