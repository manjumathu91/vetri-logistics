# Dashboard Enhancement Report

## Scope kept small
`GET /api/v1/reports/dashboard/` is unchanged in route, permission class (`IsStaffRole`), view (`apps/reports/views.py`) and every existing key/value. Only `apps/reports/dashboard.py` changed (+ tests + docs). No models, serializers, URLs, migrations, mobile APIs, authentication or trip/expense/SOS workflows were touched. No second dashboard endpoint was created.

## What was added (all reuse existing querysets)
| New section | Roles | Source (reused) |
|---|---|---|
| `mechanical_issues` (total, open, in_progress, resolved, by_status, by_category) | Admin, Manager (all); Supervisor (own trips) | `apps.mechanical.access.issues_visible_to` |
| `approvals` (total, trips_awaiting_manager, trips_awaiting_admin, expenses_awaiting_manager, awaiting_my_approval) | Admin, Manager (all); Supervisor (own trips) | `trips_visible_to`, `expenses_visible_to`, same status/stage constants the workflow uses |
| `totals` (drivers, supervisors, vehicles: total + active) | Admin, Manager | `DriverProfile`, `User(role=SUPERVISOR)`, `Vehicle` |

## Metric definitions and what could not be invented
- Open / in progress / resolved map to the model's only statuses REPORTED / UNDER_REPAIR / RESOLVED. There is no separate "closed" or "cancelled" status, so none is reported.
- "Total pending approvals" is defined explicitly (see API.md) as trips waiting for the Manager + trips waiting for the Admin + expenses waiting for the Manager. Trips in `CREATED` (waiting to be assigned to a Supervisor) and expenses at Supervisor stage are not approvals and are excluded; they remain visible in `awaiting_my_action`.
- Supervisors have no "profile" model: the Supervisor total is the count of user accounts with role SUPERVISOR (active = `is_active`). Drivers are counted from `DriverProfile` (active = profile status ACTIVE; ON_LEAVE and INACTIVE are in the total only).

## Role review (no security weakened)
- Admin and Manager already see all trips/issues/expenses/SOS (`trips_visible_to`); unchanged. Admin stays read-only on expenses (their expense `awaiting_my_action` stays 0).
- Manager gets Driver/Supervisor/vehicle totals but deliberately not Admin/Manager account counts or `system`.
- Supervisor sees only their own trips' issues and approvals and gets no `totals`, `fleet`, `compliance` or `system`.
- Driver 403, anonymous 401, non-GET 405 (tested).
- A separate Admin-only/Manager-only endpoint was judged unnecessary: the single endpoint is already role-shaped and tested; splitting it would duplicate logic.

## Tests added: `apps/reports/tests/test_dashboard_enhancements.py` (18 tests)
Mechanical statistics (5), pending approvals (4), totals and visibility (9: Admin dashboard, Manager dashboard, Supervisor limits, inactive accounts, no Admin/Manager leakage, Driver/anonymous refused, read-only, existing values unchanged). The existing `DashboardTests` are untouched and should still pass because all changes are additive.

## Test execution — NOT RUN
Django is not installable in the build environment, so the new tests and the complete suite were **not executed**; there are no pass/fail counts to report. Only these checks ran: `compileall` on the project, and Phase 9 `tools/static_check.py`. Expected totals if everything passes: your previous 548 tests (after the five fixes) + the new ones. Please run `python manage.py test` and send any failure output.
