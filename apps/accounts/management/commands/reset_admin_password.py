"""One-time, environment-authorised password recovery for an EXISTING Admin (for hosts without a shell, e.g. Render Free).

How it is authorised: only someone who can edit the service's environment variables (the Render dashboard) can run it.
Nothing is exposed over HTTP, and nothing is stored in the repository.

Environment (all three are needed to change a password; set them only for the recovery, remove them afterwards):
    ADMIN_RESET_USERNAME      username (or email) of the EXISTING, ACTIVE Admin account to recover
    ADMIN_RESET_TOKEN         a fresh random string of 32+ characters, valid for ONE use only
    ADMIN_RESET_NEW_PASSWORD  the new password (must pass the project's password validators)

Behaviour:
  * ADMIN_RESET_USERNAME only        -> prints a read-only account report (no change). Never prints the hash.
  * all three set, token never used  -> sets the password through services.set_password() (revokes that Admin's
                                        JWT refresh tokens), records the token fingerprint so it can never work again.
  * all three set, token used before -> refuses, changes nothing (so a forgotten variable cannot reset it twice).
  * nothing set                      -> does nothing.
Only an existing, active Admin can be targeted. No account is created, reactivated or deleted; no other row is touched.
The password and the token are never printed or logged.
"""
import os

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services

USERNAME_VAR = "ADMIN_RESET_USERNAME"
TOKEN_VAR = "ADMIN_RESET_TOKEN"
PASSWORD_VAR = "ADMIN_RESET_NEW_PASSWORD"


class Command(BaseCommand):
    help = "One-time recovery of an existing Admin's password from environment variables (no shell needed)."

    def handle(self, *args, **options):
        identifier = (os.environ.get(USERNAME_VAR) or "").strip()
        token = os.environ.get(TOKEN_VAR) or ""
        password = os.environ.get(PASSWORD_VAR) or ""
        tag = "[reset_admin_password]"

        if not identifier:
            self.stdout.write(f"{tag} {USERNAME_VAR} is not set: nothing to do.")
            return

        self._report(tag, identifier)

        if not token and not password:
            self.stdout.write(f"{tag} {TOKEN_VAR} / {PASSWORD_VAR} are not set: report only, no password was changed.")
            return
        if not token or not password:
            raise CommandError(f"{tag} Set BOTH {TOKEN_VAR} and {PASSWORD_VAR} (or neither). Nothing was changed.")

        try:
            user = services.redeem_admin_password_reset(identifier=identifier, token=token, new_password=password)
        except services.AdminResetError as exc:
            raise CommandError(f"{tag} REFUSED: {exc}")

        self.stdout.write(self.style.SUCCESS(
            f"{tag} Password changed for Admin '{user.get_username()}'. Their API refresh tokens were revoked. "
            f"This token is now spent. NEXT: delete {TOKEN_VAR}, {PASSWORD_VAR} and {USERNAME_VAR} from the "
            "service environment, then sign in."
        ))

    def _report(self, tag, identifier):
        info = services.describe_login_account(identifier)
        if not info["found"]:
            self.stdout.write(f"{tag} REPORT: no account matches '{identifier}' (by username or email).")
            return
        self.stdout.write(
            f"{tag} REPORT: account '{info['username']}' (matched by {info['matched_by']}) role={info['role']} "
            f"is_active={info['is_active']} usable_password={info['has_usable_password']} "
            f"hash_algorithm={info['hash_algorithm']} hash_is_current={info['hash_current']} "
            f"last_login={info['last_login']}"
        )
