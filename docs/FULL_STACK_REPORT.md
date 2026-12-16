# Full-stack release report

## Test report (executed)
Environment: Python 3.12, Django 5.2.20, DRF 5.x from the project's own `venv` packages, SQLite. A test-only settings overlay switched the password hasher to MD5 for speed (outside the project); no project setting was changed for testing.

| Command | Result |
|---|---|
| `python manage.py check` | System check identified no issues |
| `python manage.py makemigrations --check --dry-run` | No changes detected (your generated migrations are intact and match the models) |
| `python manage.py migrate` on a fresh SQLite database | all migrations applied |
| `python manage.py test` (complete suite) | **Ran 605 tests, OK (0 failures, 0 errors)** |
| Uploaded baseline before my changes | 550 tests, OK |
| Live HTTP session test with `curl` against `runserver` | `/` -> login; admin and manager login -> 302; admin dashboard page 200; admin on manager area 403; static JS/CSS 200; dashboard API via session 200 (admin has `system`, manager has `totals` but no `system`); driver web login 403; driver phone JWT login OK; session POST without CSRF 403 |
| `node --check` on the dashboard JavaScript | syntax OK |
| Mobile tests | **not run here** (no node_modules / Expo). Your own run reported 108 passed, 2 failed, both in `secureStorage.test.ts`; unrelated to this release and untouched |
| Visual check of the pages in a browser | **not done** (no browser available) |

New tests: web login/logout/CSRF/lockout/role separation/menus/session API/contract (26), approval re-validation (4), Manager-scoped user management (6), dashboard enhancement (18, earlier), phone login (earlier), driver notification timing and visibility (updated and added).

## Changes in this release
**Web (new `apps/web`)**: login at `/`, role redirect, logout, Admin and Manager dashboards (see `docs/WEB_DASHBOARD.md`).
**Rules changed (each tested, each documented in `docs/API.md`)**
1. Driver notification only after Admin final approval (`assign-driver` no longer notifies; `admin-approve` sends one deduplicated `DRIVER_ASSIGNED`).
2. A Driver sees a trip only after final approval. Eight older tests that encoded the previous behaviour were rewritten to assert the new rule; the start guard remains in the service as well.
3. Manager approval and Admin final approval re-validate availability, licence, documents and conflicts.
4. Managers manage Driver and Supervisor accounts only (cannot see, create or grant Admin/Manager). The old test asserting Manager gets 403 on `/users/` was replaced by stricter scoped tests.
5. API accepts Admin/Manager **sessions** (CSRF enforced), never Driver/Supervisor sessions.
6. A time-zone-dependent assertion in an earlier test of mine was fixed (it failed between 00:00 and 05:30 IST).

## Requirements NOT done
See section 7 of `docs/WEB_DASHBOARD.md`: workflow steps 8-10 (supervisor completion verification, manager completion review, admin closure) are not implemented; no system-wide audit-log model; pages not checked in a real browser; mobile app unchanged (no mobile feature was added; the mobile ZIP is your uploaded project as received).

---
## Addendum - completion workflow (workflow steps 8-10)
Implemented: see `COMPLETION_WORKFLOW.md`. Executed test result for this build: full suite run with `manage.py test` (test-only fast password hasher) - see the final hand-off report for the exact count. Still NOT done: a system-wide audit-log model, viewing the web pages in a real browser, live push/email/SMS providers.
