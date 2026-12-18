# Change summary - 9 approved changes (December 2026)

| # | Change | Backend | Mobile | Web dashboard |
|---|---|---|---|---|
| 1 | Mandatory PASSED vehicle inspection before Supervisor submits to Manager (valid 7 days, `TRIP_INSPECTION_VALID_DAYS`) | `trips/checks.py` `inspection` area; `TripVerification.inspection_ok`; re-checked at every approval | Verification maps the "inspection" item to its own `inspection_ok` area; submit blocked until verified | n/a (Supervisor action) |
| 2 | One phone + password login contract | `docs/contracts/login_contract.json`, `test_login_contract.py`, docs aligned | Fixed `phone` identifier (env switch removed), `loginContract.test.ts` uses the same JSON | Admin/Manager keep username/email |
| 3 | Emergency contact: name, relationship, primary phone mandatory; alternate optional; visible to Admin, Manager, assigned Supervisor, the Driver | `drivers` model + serializers + `can_see_emergency_contact` | driver create/edit specs, profile + driver detail screens | driver form updated |
| 4 | Show/hide eye on every password field | (passwords stay hashed, unchanged) | `TextField` adds the eye to every `secureTextEntry` field (login, change password x2, create-driver temp password) | `password-toggle.js` decorates every password input on every page, incl. modals (create user, reset password) |
| 5 | SOS "Other Emergency" + optional vehicle registration | `OTHER` category, `vehicle_reference`, validation, included in notification text | category + optional field + validation | SOS list shows the registration |
| 6 | Driver photo | `DriverProfile.photo`, `/drivers/{id}/photo/` GET/POST/DELETE, jpg/png + signature + 5 MB check, nosniff, no-store, role rules | Add/change/remove photo on Driver profile, avatar on Supervisor driver screen | not added (API only) |
| 7 | Supervisor returns expense to Driver | `RETURNED` status, `return-to-driver` endpoint, `EXPENSE_RETURNED` notification, resubmit creates new version | Supervisor "Request correction from Driver" action, Driver "Correct and resubmit" screen | read-only (Admin), Manager unchanged |
| 8 | Trip start -> trip Supervisor + all Managers ONLY (no Admins); breakdown -> Supervisor + all Managers + all Admins | `trip_start_recipients`, `trip_operations_recipients` | (push arrives via existing notification list) | - |
| 9 | Manager Reject (final) vs Request Correction | `MANAGER_CORRECTION` status, `manager-request-correction` endpoint, `TRIP_MANAGER_CORRECTION` event | statuses, filters, banners, resubmit blocked after final reject | two buttons with mandatory reason |

Unchanged by design: Admin remains view-only for expenses; only the Manager approves/rejects expenses; GPS tracking and
payment tracking stay out of scope (manual location entry stays).

## Security notes
- Photos are stored under a random name, served only through the authenticated endpoint (never a public media URL) with
  `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store`.
- Emergency contact data is removed from the API response (not just hidden in the UI) for everyone outside the four allowed
  audiences; trip payloads never include it.
- The eye toggle only changes the input `type`; it never reads, stores or logs the value.
