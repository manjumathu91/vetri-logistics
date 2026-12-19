# Admin password recovery without a shell (Render Free)

Use this only when the web Admin cannot sign in and no Shell is available. Nothing here is reachable over HTTP, no
password or token is stored in the repository, and no other data is touched.

## What it does / does not do
* Sets a new password for ONE existing, ACTIVE **Admin** account, through `apps.accounts.services.set_password()`
  (so that Admin's JWT refresh tokens are revoked).
* Refuses Managers, Supervisors, Drivers, unknown and inactive accounts. It never creates or reactivates an account.
* One-time: a SHA-256 fingerprint of the token is saved in `accounts_adminpasswordreset`; the same token is refused
  forever after. The table holds no password and no token.
* The password and the token are never printed or logged.
* With only `ADMIN_RESET_USERNAME` set it prints a read-only account report (role, active flag, hash algorithm, last
  login) to the Render Logs and changes nothing. The hash itself is never printed.

## Authorisation
Only people who can edit the service's Environment in the Render dashboard can run it. Anyone with that access can
already read `SECRET_KEY` and `DATABASE_URL`, so the dashboard is the security boundary; the token makes the reset a
single deliberate act and stops a forgotten variable from resetting the password again on every restart.

## Steps
1. Deploy this version with Start Command `bash start.sh` (applies the one additive migration, runs the recovery
   step, starts gunicorn). Without the three variables the recovery step does nothing.
2. Generate a token on your own computer: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
3. In Render > your service > Environment add (mark as secret / do not put in GitHub):
   `ADMIN_RESET_USERNAME` (the Admin's username or email), `ADMIN_RESET_TOKEN` (the token), `ADMIN_RESET_NEW_PASSWORD`
   (a new strong password: 10+ characters, not common, not all digits, not similar to the username/email).
4. Save. Render redeploys. In Logs look for `[reset_admin_password] Password changed for Admin '...'`.
   A line starting `REFUSED:` explains why nothing was changed.
5. **Immediately delete all three variables** and save. Sign in at `/login/`, then change the password from the
   dashboard if you want one nobody else saw.

## Reading failed web sign-ins
Every failed web sign-in now logs one line (logger `vetri.security`) such as
`Failed web login identifier='admin' reason=password_mismatch ip=...`. Reasons: `empty_field`, `no_such_user`,
`inactive_account`, `unusable_password_hash`, `password_mismatch`. The page still shows the same generic message.
