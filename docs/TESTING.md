# Testing

## Run the tests

```
python manage.py check
python manage.py test                    # everything (rate limiting is switched off automatically)
python manage.py test apps.trips         # one app
python manage.py test apps.trips.tests.test_start_guard   # one module
python manage.py test --parallel         # faster on multi-core machines
python manage.py makemigrations --check --dry-run   # fails if a model change has no migration
```
Use `manage.py test` (or pytest); tests rely on `TESTING` being detected so that rate limits do not interfere.
Tests use an in-memory SQLite database, mock notification mode and a temporary media folder, so they touch no real data
and send no real messages.

## What is covered

| Area | Test modules | Main checks |
|---|---|---|
| Core | `apps/core/tests` | role permissions, upload validation (type, size, content), health, OpenAPI schema, system check, security headers, rate limits, docs gating, password policy, demo seed |
| Accounts | `apps/accounts/tests` | login (phone for Driver/Supervisor, username/email for Admin/Manager), shared login contract, token rotation and logout, profile, password change, user management rules, seed command |
| Master data | `drivers`, `vehicles`, `mechanics`, `documents` tests | role access, validation, normalisation, soft deactivation, expiry filters, document upload/verify/download scoping |
| Notifications | `apps/notifications/tests` | event registry, deduplication, delivery outcomes, live providers with mocked FCM/Twilio/SMTP, API scoping, delivery log and retry, expiry alerts |
| Trips | `apps/trips/tests` | creation and visibility, every workflow transition and rejection, automated checks and conflicts, **start guard**, end and completion, history |
| Driver updates | `apps/tripupdates/tests` | progress/location/photos, validation, scoping, downloads, feed |
| Mechanical | `apps/mechanical/tests` | issues, expense chain, **Admin read-only**, **Manager-only decisions**, resubmission, filters, summary |
| SOS | `apps/sos/tests` | categories, routing of alerts, duplicates, acknowledge/resolve, action history, reminders, no rate limit |
| Reports | `apps/reports/tests` | scoping per role, figures against a known data set, validation, CSV export and formula-injection protection |

Shared fixtures live in `apps/core/testing.py` and the `tests/helpers.py` files (they drive the real API end to end).

## Verification status of this delivery

The sandbox this code was produced in had no network access, so Django could not be installed. Consequently:

- **Not executed by the author:** `manage.py check`, migrations, and the whole test suite.
- **Executed:** Python compilation of every file and the four static checkers in `tools/` (undefined names, project
  imports, URL names used by tests, serializer fields versus models, ORM lookup paths), all clean apart from the known
  harmless output listed in `tools/README.md`.

Please run the commands above. If anything fails, send the full output (test name and traceback) and it will be fixed.
Expect that a first run of untested code may show some failures; the most likely places are noted in the project
history: the interaction of `captureOnCommitCallbacks` with notification delivery in tests, multipart/list uploads in
the DRF test client, and drf-spectacular schema generation warnings (warnings are fine, errors are not).

## Test counts (number of test methods)

| App | Test methods |
|---|---|
| `apps/core` | 25 |
| `apps/accounts` | 32 |
| `apps/drivers` | 23 |
| `apps/vehicles` | 16 |
| `apps/mechanics` | 5 |
| `apps/documents` | 31 |
| `apps/notifications` | 79 |
| `apps/trips` | 124 |
| `apps/tripupdates` | 19 |
| `apps/mechanical` | 70 |
| `apps/sos` | 54 |
| `apps/reports` | 42 |
| **Total** | **520** |
