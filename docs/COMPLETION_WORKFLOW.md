# Post-trip completion workflow (new)

Driver ends the trip -> status `COMPLETED` (= "awaiting Supervisor completion check").

| Step | Who | Endpoint | From -> To |
|---|---|---|---|
| Verify completion | assigned Supervisor | `POST /trips/{id}/verify-completion/` `{information_ok, cargo_ok, attachments_ok, remarks}` | COMPLETED / COMPLETION_RETURNED -> COMPLETION_SUBMITTED |
| Manager approve | Manager | `POST /trips/{id}/manager-approve-completion/` | COMPLETION_SUBMITTED -> COMPLETION_APPROVED |
| Manager return | Manager | `POST /trips/{id}/manager-return-completion/` `{reason>=5}` | -> COMPLETION_RETURNED |
| Admin close | Admin | `POST /trips/{id}/admin-close/` | COMPLETION_APPROVED -> CLOSED (final) |
| Admin return | Admin | `POST /trips/{id}/admin-return-completion/` `{reason>=5}` | -> COMPLETION_RETURNED |
| List checks | staff | `GET /trips/{id}/completion-verifications/` | |

Rules: all three checks must be true to submit; a failing check needs remarks of 5+ characters (400 otherwise). Wrong status -> 409. Every step is appended to the approval history; returns void the current verification, bump `completion_round` and notify the Supervisor once per round. The Driver keeps seeing the trip in every completion state.

## Migration
`python manage.py migrate` (adds `trips.0002_completion_workflow`: new `Trip.completion_round`, `Trip.closed_at`, table `TripCompletionVerification`). Then `collectstatic` for the updated dashboard JS.

## Web dashboards
Manager sees "Approve completion"/"Return completion" on COMPLETION_SUBMITTED trips; Admin sees "Close trip"/"Return completion" on COMPLETION_APPROVED trips. The trip detail panel shows the completion verification and report for all completion states.

## Live SOS alert on the web dashboards
Every Admin/Manager page polls `notifications/?is_read=false&event=SOS_CREATED|SOS_REMINDER` every 10 s and shows a red banner (beep, flashing tab title, optional browser notification) with "Open SOS" and "Dismiss". Dismissing marks only that person's notification read. Push/SMS/email run in *mock mode* until real provider credentials are set in the environment (see `apps/notifications/channels.py`), so no real SMS/email/push is sent by default.

## Custom roles (Admin > Roles)
Admin can add a role (e.g. "Accountant") from the **Roles** page: name + *access level* (one of Admin, Manager, Trip Supervisor, Driver). The role gets exactly that base role's permissions, so all permission checks, notifications and mobile/web logins work unchanged. In **Users**, pick the custom role (optional) when creating or editing a user. A Manager only sees and can assign roles based on Driver or Supervisor. Removing a role that people hold switches it off instead of deleting it; its access level cannot be changed while people hold it. Migration: `accounts.0002_custom_roles`. API: `/api/v1/roles/`.
Note: a custom role cannot invent new permissions (e.g. "Accountant sees only expenses"); that would need per-permission settings and is not built.
