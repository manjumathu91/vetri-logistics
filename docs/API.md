# Vetri Logistics Management System - API Reference

Base URL: `/api/v1/`. JSON in and out (multipart for file uploads). Interactive documentation: `/api/v1/docs/`
(Swagger UI) and `/api/v1/schema/` (OpenAPI), available when `API_DOCS_ENABLED` is on.
This document is organised as: this overview, then one section per module (Phase 1 authentication and users,
Phase 2 master data, Phase 3 notifications, Phase 4 trips, Phase 5 updates and completion, Phase 6 mechanical,
Phase 7 SOS, Phase 8 reports). Each endpoint lists its roles, request body, response, validation rules and errors.

## Contents of this overview
1. Conventions (authentication, errors, pagination, rate limits)
2. Role and permission matrix
3. Endpoint index

## 1. Conventions

- **Authentication:** `POST /auth/login/` returns `access` and `refresh` tokens. Send `Authorization: Bearer <access>`
  on every other call (except `/health/`). Renew with `POST /auth/refresh/` (refresh tokens rotate; the old one stops
  working). Log out with `POST /auth/logout/`.
- **Errors:** always `{"error": {"code": "...", "message": "...", "details": {...}}}`.

| Status | `code` examples | Meaning |
|---|---|---|
| 400 | `validation_error` | Invalid input; `details` maps field names to messages |
| 401 | `not_authenticated`, `token_not_valid`, `no_active_account` | Missing/invalid/expired token or wrong credentials |
| 403 | `permission_denied` | The role may not perform this action |
| 404 | `not_found` | Does not exist **or is not visible to your role** |
| 405 | `method_not_allowed` | HTTP method not supported by the endpoint |
| 409 | `invalid_transition` | The object's current status does not allow the action (for example starting a trip that Admin has not approved) |
| 429 | `throttled` | Rate limit exceeded; the message says how long to wait. SOS endpoints are never rate limited |

- **Pagination:** list endpoints return `{"count", "next", "previous", "results"}`; use `page` and `page_size` (max 100).
  Audit/history sub-lists (`approval-history`, `sos/{id}/actions`, `mechanical-expenses/{id}/history`) are plain arrays.
- **Filtering:** query parameters named in each endpoint; most lists also accept `search` and `ordering`.
- **Dates and times:** ISO 8601 (`2026-12-10T06:00:00+05:30`, `2026-12-10`). Server time zone is `TIME_ZONE` (default Asia/Kolkata).
- **Files:** uploaded as `multipart/form-data`; downloaded only through the authenticated `.../download/` endpoints.
- **Rate limits:** login `LOGIN_THROTTLE_RATE` per IP address; all other endpoints `API_THROTTLE_RATE` per user (per IP when anonymous).
- **Caching:** every response under `/api/` carries `Cache-Control: no-store`.

## 2. Role and permission matrix

A = Admin, M = Manager, S = Supervisor, D = Driver. "own" = only records on trips assigned to that person.

| Capability | A | M | S | D |
|---|---|---|---|---|
| Manage users and roles | yes | - | - | - |
| Drivers, vehicles, mechanics: create/edit/deactivate | yes | yes | - | - |
| Drivers, vehicles, mechanics: view | yes | yes | yes | D: own profile only |
| Documents: upload/edit/delete | yes | yes | - | - |
| Documents: verify | yes | yes | yes | - |
| Documents: view/download | all | all | all | own and own-trip documents |
| Create trip, edit details, assign Supervisor | - | yes | - | - |
| Assign Driver, verify trip, submit to Manager | - | - | own | - |
| Approve/reject trip (stage 1) | - | yes | - | - |
| Final approve/reject trip (stage 2) | yes | - | - | - |
| Cancel trip (before it starts) | yes | yes | - | - |
| Start trip (only after Admin approval) | - | - | - | assigned driver |
| Post updates, record ending reading, file completion report | - | - | - | assigned driver |
| View trips, updates, completion reports | all | all | own | own |
| Report mechanical issue, submit/resubmit expense | - | - | - | assigned driver |
| Verify expense and submit it to the Manager | - | - | own | - |
| **Approve or reject an expense** | **no** | **yes (only)** | no | no |
| View expenses | all, read-only | all | own | own |
| Raise SOS | - | - | - | yes (never rate limited) |
| Acknowledge / resolve SOS, record actions | yes | yes | own (and trip-less alerts) | D: add notes to own SOS |
| View SOS | all | all | own (and trip-less alerts) | own |
| Notifications and devices | own | own | own | own |
| Notification delivery log, send test, retry | yes | - | - | - |
| Dashboard and reports | full | operational | own trips | - |

## 3. Endpoint index

| Module | Endpoint | Method | Roles |
|---|---|---|---|
| System | `/health/` | GET | public |
| System | `/schema/`, `/docs/` | GET | public when `API_DOCS_ENABLED` |
| Auth | `/auth/login/`, `/auth/refresh/` | POST | public |
| Auth | `/auth/logout/`, `/auth/change-password/` | POST | all |
| Auth | `/auth/me/` | GET, PATCH | all |
| Users | `/users/`, `/users/{id}/`, `/users/{id}/reset-password/` | GET, POST, PATCH/PUT, DELETE (deactivates), POST | A |
| Drivers | `/drivers/`, `/drivers/{id}/` | GET (A, M, S; D own), POST/PATCH/DELETE (A, M) | see matrix |
| Drivers | `/drivers/me/` | GET | D |
| Vehicles | `/vehicles/`, `/vehicles/{id}/` | GET (A, M, S), POST/PATCH/DELETE (A, M) | |
| Mechanics | `/mechanics/`, `/mechanics/{id}/` | GET (A, M, S), POST/PATCH/DELETE (A, M) | |
| Documents | `/documents/`, `/documents/{id}/` | GET, POST, PATCH/PUT, DELETE | see matrix |
| Documents | `/documents/{id}/verify/`, `/documents/expiring/` | POST, GET | A, M, S |
| Documents | `/documents/{id}/download/` | GET | scoped |
| Notifications | `/notifications/`, `/{id}/`, `/{id}/read/`, `/read-all/`, `/unread-count/` | GET, DELETE, POST | all (own) |
| Notifications | `/notifications/send-test/` | POST | A |
| Notifications | `/devices/`, `/devices/{id}/`, `/devices/unregister/` | GET, POST, DELETE | all (own) |
| Notifications | `/notification-deliveries/`, `/{id}/`, `/{id}/retry/` | GET, POST | A |
| Trips | `/trips/`, `/trips/{id}/` | GET (scoped), POST (M), PATCH/PUT (M) | |
| Trips | `/trips/{id}/assign-supervisor/`, `/manager-approve/`, `/manager-request-correction/`, `/manager-reject/` (final) | POST | M |
| Trips | `/trips/{id}/assign-driver/`, `/verify/`, `/submit-to-manager/` | POST | S (assigned) |
| Trips | `/trips/{id}/checks/`, `/approval-history/`, `/verifications/` | GET | A, M, S |
| Trips | `/trips/{id}/admin-approve/`, `/admin-reject/` | POST | A |
| Trips | `/trips/{id}/cancel/` | POST | A, M |
| Trips | `/trips/{id}/start/`, `/end/`, `/complete/` | POST | D (assigned) |
| Trips | `/trips/{id}/completion-report/` | GET | scoped |
| Updates | `/trips/{id}/updates/` | GET (scoped), POST (D) | |
| Updates | `/trips/{id}/updates/{uid}/`, `.../attachments/{aid}/download/`, `/trip-updates/` | GET | scoped |
| Mechanical | `/mechanical-issues/`, `/{id}/` | GET (scoped), POST (D), PATCH (D) | |
| Mechanical | `/mechanical-issues/{id}/resolve/`, `/photos/` | POST | D |
| Mechanical | `/mechanical-issues/{id}/photos/{pid}/download/` | GET | scoped |
| Mechanical | `/mechanical-expenses/`, `/{id}/` | GET (scoped), POST (D) | |
| Mechanical | `/mechanical-expenses/{id}/attachments/`, `/resubmit/` | POST | D |
| Mechanical | `/mechanical-expenses/{id}/verify/`, `/submit-to-manager/` | POST | S (assigned) |
| Mechanical | `/mechanical-expenses/{id}/approve/`, `/reject/` | POST | **M only** |
| Mechanical | `/mechanical-expenses/{id}/return-to-driver/` (body `{"reason"}` 5+ chars; undecided expenses only) | POST | S (assigned) |
| Drivers | `/drivers/{id}/photo/` GET (any signed-in role that can see the driver) / POST multipart `photo` (jpg/png, 5 MB; Admin, Manager, the Driver themself) / DELETE | - | see left |
| Mechanical | `/mechanical-expenses/{id}/history/`, `/attachments/{aid}/download/`, `/summary/` | GET | scoped |
| SOS | `/sos/` | POST (D), GET (scoped) | |
| SOS | `/sos/{id}/`, `/sos/{id}/actions/`, `/sos/summary/` | GET | scoped |
| SOS | `/sos/{id}/acknowledge/`, `/resolve/` | POST | A, M, S |
| SOS | `/sos/{id}/actions/` | POST | A, M, S (staff actions), D (own, note only) |
| Reports | `/reports/dashboard/` | GET | A, M, S |
| Reports | `/reports/trips-summary/`, `/expenses-summary/`, `/sos-summary/`, `/driver-performance/`, `/vehicle-performance/` | GET (`export=csv` available) | A, M, S |

---

# Module reference: authentication and users (Phase 1)

Base URL: `/api/v1/`. JSON requests and responses. Protected endpoints need `Authorization: Bearer <access_token>`.

## Error format (all endpoints)

```json
{"error": {"code": "validation_error", "message": "Invalid input.", "details": {"email": ["..."]}}}
```

| HTTP | code | Meaning |
|---|---|---|
| 400 | validation_error | Invalid input; `details` lists fields |
| 401 | not_authenticated / token_not_valid / no_active_account | Missing, invalid or expired token; bad login |
| 403 | permission_denied | Role not allowed |
| 404 | not_found | Object does not exist |

Lists are paginated: `{"count", "next", "previous", "results"}`; query `page`, `page_size` (max 100).

## Health

| Endpoint | Method | Role |
|---|---|---|
| `/health/` | GET | Public |

Response 200: `{"status": "ok", "database": "ok"}`

## Authentication

### POST `/auth/login/` (public, rate limited)
Two ways to sign in (the machine-readable contract is `docs/contracts/login_contract.json`, checked by the backend test `apps/accounts/tests/test_login_contract.py` and by the mobile Jest test `loginContract.test.ts`):

| Who | Body | Notes |
|---|---|---|
| **Driver, Trip Supervisor** (mobile) | `{"phone": "9876543210", "password": "..."}` | No username/email needed. `phone` may be 10 digits, `+91` + 10 digits, or `91` + 10 digits (spaces/dashes ignored; a leading `0` is tolerated). Normalized to `+91XXXXXXXXXX`, then matched against every spelling already stored (existing records are never rewritten). Only **active Driver/Supervisor** accounts match. |
| **Admin, Manager** (web) | `{"username": "manager1", "password": "..."}` | Unchanged. `username` may also be the email. Admin/Manager cannot use phone login. |

Optional `"role": "DRIVER" \| "SUPERVISOR"` (phone or username login): the sign-in fails with the normal 401 unless the account has that role.

Response 200:
```json
{"access": "<jwt>", "refresh": "<jwt>",
 "user": {"id": 5, "username": "driver1", "email": "...", "first_name": "Ravi", "last_name": "K",
          "full_name": "Ravi K", "phone": "+919876543210", "role": "DRIVER",
          "is_active": true, "date_joined": "...", "last_login": "..."}}
```
The access token carries `role` and `username` claims; refresh, logout and `/auth/me/` work the same after phone login.

Errors: **400** `validation_error` (nothing supplied, malformed phone such as 9 digits / starting 0-5 / letters, bad `role`; details key `phone`);
**401** `no_active_account` for a wrong password, unknown number, inactive account, wrong role, an Admin/Manager number, or a number shared by two active Driver/Supervisor accounts (all identical, so numbers cannot be probed);
**429** too many attempts. Failed attempts are logged with the phone masked to its last 4 digits.

**Phone on write:** `POST/PATCH /users/`, `PATCH /auth/me/` and driver creation store Indian numbers as `+91XXXXXXXXXX` and reject (400, key `phone`) a number already registered to another Driver or Supervisor, because it identifies the login account.

### POST `/auth/refresh/` (public)
Body: `{"refresh": "<jwt>"}`. Response 200: `{"access": "<jwt>", "refresh": "<new jwt>"}`.
Refresh tokens rotate; the old one is blacklisted. Error 401 for invalid, expired or blacklisted tokens.

### POST `/auth/logout/` (any authenticated role)
Body: `{"refresh": "<jwt>"}`. Response 204. Blacklists the refresh token. The access token stays valid until it expires (default 30 minutes).
Errors: 400 invalid/used token; 403 token belongs to another user.

### GET `/auth/me/` (any role)
Response 200: user object (as above).

### PATCH `/auth/me/` (any role)
Body (any of): `first_name`, `last_name`, `email`, `phone`. Role and status cannot be changed here (ignored).
Validation: email unique (case-insensitive); phone matches `^\+?\d{10,15}$`. Response 200: user object.

### POST `/auth/change-password/` (any role)
Body: `{"old_password", "new_password", "confirm_password"}`.
Validation: old password correct; new equals confirm; new differs from old; new passes Django password validators (min length 8, not common, not purely numeric, not similar to user data).
Response 200: `{"detail": "Password changed. Please log in again on all devices."}`. All refresh tokens are revoked.

## User management (Admin only)

| Endpoint | Method | Description |
|---|---|---|
| `/users/` | GET | List. Filters: `role`, `is_active`; `search` (username, email, names, phone); `ordering` (id, username, date_joined, role) |
| `/users/` | POST | Create |
| `/users/{id}/` | GET | Detail |
| `/users/{id}/` | PATCH / PUT | Update `email, first_name, last_name, phone, role, is_active` |
| `/users/{id}/` | DELETE | Deactivate (204); revokes tokens; never hard-deletes |
| `/users/{id}/reset-password/` | POST | Body `{"new_password"}`; revokes tokens |

Roles: `ADMIN`, `MANAGER`, `SUPERVISOR`, `DRIVER`. Other roles get 403 on all of these.

### POST `/users/` body
```json
{"username": "driver3", "email": "driver3@example.com", "first_name": "Ravi", "last_name": "K",
 "phone": "+919876500000", "role": "DRIVER", "password": "Fr3sh!Account#2026"}
```
Validation: username unique; email unique (case-insensitive, stored lowercase); role one of the four; password passes validators. Response 201: user object (password never returned).

### Rules
- An Admin cannot change their own role, deactivate or delete themselves (400).
- Duplicate email returns 400 with `details.email`.

---
# Phase 2 additions

Role key: **A** Admin, **M** Manager, **S** Supervisor, **D** Driver. Paginated lists support `search`, `ordering`, `page`, `page_size`.
Errors use the same envelope as Phase 1.

## Drivers (`DriverProfile`)

| Endpoint | Method | Roles | Notes |
|---|---|---|---|
| `/drivers/` | GET | A, M, S (all); D (own profile only) | Filters: `status`, `city`, `license_type`, `license_expiring_in=N`, `license_expired=true/false`; search: employee code, licence no., name, username, phone |
| `/drivers/` | POST | A, M | Create |
| `/drivers/{id}/` | GET | A, M, S; D own only (others 404) | |
| `/drivers/{id}/` | PATCH/PUT | A, M | |
| `/drivers/{id}/` | DELETE | A, M | Sets status `INACTIVE`, disables the login and revokes tokens (204) |
| `/drivers/me/` | GET | D | Own profile; 404 if none |

**POST body** (provide exactly one of `user` or `new_user`):
```json
{"user": 7,
 "employee_code": "emp100", "license_number": "TN 01-2020-0001", "license_type": "HMV",
 "license_expiry": "2028-05-01", "date_of_birth": "1990-05-10", "address": "...", "city": "Chennai",
 "blood_group": "O+", "emergency_contact_name": "Lakshmi", "emergency_contact_phone": "+919876500001",
 "joining_date": "2024-01-15", "status": "ACTIVE"}
```
or `"new_user": {"username","email","password","first_name","last_name","phone"}` to create the DRIVER login and profile together.

**Response** (201/200): profile fields plus `user` (user object), `license_expired`, `license_days_to_expiry`.

**Validation:** `user` must have role DRIVER and no existing profile; `employee_code` (stored uppercase) and `license_number` (spaces/hyphens removed, uppercase) unique; required: `employee_code`, `license_number`, `license_type` (LMV/HMV/HGMV/HPMV/OTHER), `license_expiry`; `date_of_birth` means age 18+; phone `^\+?\d{10,15}$`; `status` ACTIVE/ON_LEAVE/INACTIVE. Setting `INACTIVE` disables login; setting it back re-enables it.
**Errors:** 400 validation; 403 role not allowed; 404.

## Vehicles

| Endpoint | Method | Roles |
|---|---|---|
| `/vehicles/`, `/vehicles/{id}/` | GET | A, M, S (Drivers: 403) |
| `/vehicles/` | POST | A, M |
| `/vehicles/{id}/` | PATCH/PUT | A, M |
| `/vehicles/{id}/` | DELETE | A, M (sets `INACTIVE`, 204) |

Filters: `status`, `vehicle_type`, `fuel_type`, `expiring_in=N` (any of insurance/fitness/permit/pollution expiring within N days), `expired=true/false`.
Search: registration, make, model, chassis.

Body: `registration_number`, `vehicle_type` (TRUCK/MINI_TRUCK/TRAILER/TANKER/CONTAINER/VAN/OTHER) required; optional `make`, `model`, `year_of_manufacture`, `capacity_tons`, `fuel_type` (DIESEL/PETROL/CNG/ELECTRIC), `chassis_number`, `engine_number`, `current_odometer_km`, `status` (ACTIVE/UNDER_MAINTENANCE/INACTIVE), `insurance_expiry`, `fitness_expiry`, `permit_expiry`, `pollution_expiry`.
Response adds `compliance_alerts`: `[{"field": "insurance_expiry", "expiry_date": "...", "days_left": -2, "status": "EXPIRED"}]` (expired or within 30 days).
Validation: registration normalised (uppercase, spaces/hyphens removed, 6-15 letters/digits) and unique; year 1980..next year; capacity > 0; odometer can never be reduced.

## Mechanics (directory only, no login)

Same role pattern as vehicles: GET A, M, S; POST/PATCH/PUT/DELETE A, M; DELETE sets `is_active=false`.
Endpoints `/mechanics/`, `/mechanics/{id}/`. Filters: `is_active`, `city`, `specialization`; search name, shop, phone, city.
Body: `name`, `phone` required; optional `alternate_phone`, `shop_name`, `address`, `city`, `specialization`, `notes`, `is_active`. Phone `^\+?\d{10,15}$`; blank name rejected.

## Documents

| Endpoint | Method | Roles |
|---|---|---|
| `/documents/` | GET | A, M, S (all); D (own driver documents only) |
| `/documents/` | POST (multipart) | A, M |
| `/documents/{id}/` | GET | as list (others 404 for D) |
| `/documents/{id}/` | PATCH/PUT (multipart or JSON) | A, M |
| `/documents/{id}/` | DELETE | A, M (also deletes the stored file) |
| `/documents/{id}/verify/` | POST `{"remarks": ""}` | A, M, S |
| `/documents/{id}/download/` | GET | as list; streams the file |
| `/documents/expiring/?days=30` | GET | A, M, S: already expired or expiring within N days (max 365), soonest first |

Filters: `owner_type`, `document_type`, `is_verified`, `driver`, `vehicle`, `expired`, `expiring_in=N`.

**POST (multipart/form-data):** exactly one of `driver` (profile id) or `vehicle` (id); `document_type`; `file`; optional `document_number`, `issue_date`, `expiry_date`, `notes`.
Driver types: LICENSE, AADHAAR, PAN, MEDICAL_CERTIFICATE, PHOTO, OTHER. Vehicle types: RC, INSURANCE, FITNESS, PERMIT, POLLUTION, ROAD_TAX, OTHER.

**Response:** `id, owner_type, driver, driver_name, vehicle, vehicle_registration, document_type, document_number, issue_date, expiry_date, notes, original_filename, download_url, is_verified, verified_by, verified_at, verification_remarks, is_expired, days_to_expiry, uploaded_by, created_at, updated_at`. The raw file path is never exposed; use `download_url` (needs a bearer token).

**Validation:** one owner only (also enforced by a database constraint); document type must fit the owner; expiry not before issue; file extension in `ALLOWED_UPLOAD_EXTENSIONS` (default jpg, jpeg, png, pdf) and size up to `MAX_UPLOAD_SIZE_MB` (default 10).
**Verification rule:** changing the file, type, number, issue or expiry date clears an earlier verification; changing only notes does not. The owner of a document cannot be changed.

---
# Phase 3 additions: Notifications

All endpoints need a bearer token. **Every role (Admin, Manager, Supervisor, Driver) sees only their own notifications and devices.**
Notifications are created by the system (workflow events), never through the API. Errors use the standard envelope.

## Notifications

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/notifications/` | GET | All (own) | History, newest first. Filters: `is_read`, `event`, `priority` (`NORMAL`/`HIGH`), `date_from`, `date_to` (YYYY-MM-DD); `search` title/body |
| `/notifications/{id}/` | GET | All (own; others 404) | Detail |
| `/notifications/{id}/` | DELETE | All (own) | Remove from history (204) |
| `/notifications/{id}/read/` | POST | All (own) | Mark read (idempotent). Returns the notification |
| `/notifications/read-all/` | POST | All | Response `{"updated": 3}` |
| `/notifications/unread-count/` | GET | All | Response `{"unread": 3}` |
| `/notifications/send-test/` | POST | Admin | Sends a TEST notification to yourself on push, email and SMS to verify provider setup (201) |

POST/PUT/PATCH on `/notifications/` and PATCH on a notification return 405.

**Notification object**
```json
{"id": 12, "event": "TRIP_ASSIGNED_TO_SUPERVISOR", "title": "New trip assigned",
 "body": "Trip T-100 has been assigned to you for verification.", "priority": "NORMAL",
 "data": {}, "related_type": "trip", "related_id": 5, "is_read": false, "read_at": null,
 "created_at": "2026-12-04T10:00:00+05:30",
 "deliveries": [{"channel": "PUSH", "status": "SENT", "provider": "fcm", "sent_at": "..."},
                {"channel": "EMAIL", "status": "SKIPPED", "provider": "", "sent_at": null}]}
```
Events: `TRIP_ASSIGNED_TO_SUPERVISOR, TRIP_SUBMITTED_TO_MANAGER, TRIP_MANAGER_APPROVED, TRIP_MANAGER_REJECTED, TRIP_MANAGER_CORRECTION, TRIP_ADMIN_APPROVED, TRIP_ADMIN_REJECTED, DRIVER_ASSIGNED, TRIP_STARTED, TRIP_UPDATED, TRIP_COMPLETED, TRIP_CANCELLED, MECHANICAL_ISSUE_REPORTED, EXPENSE_SUBMITTED, EXPENSE_SUBMITTED_TO_MANAGER, EXPENSE_APPROVED, EXPENSE_REJECTED, EXPENSE_RETURNED, SOS_CREATED, SOS_ACKNOWLEDGED, SOS_RESOLVED, SOS_UPDATE, SOS_REMINDER, DOCUMENT_VERIFIED, DOCUMENT_EXPIRING, LICENSE_EXPIRING, VEHICLE_COMPLIANCE_EXPIRING, TEST`.
SOS events are `HIGH` priority; `SOS_CREATED` and `SOS_REMINDER` go over push, email and SMS.

## Devices (push tokens)

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/devices/` | POST | All | Register or refresh this device. Body `{"token": "<fcm token>", "platform": "ANDROID|IOS|WEB"}`. 201 if new, 200 if the token already existed (a token moving to another account is reassigned and reactivated) |
| `/devices/` | GET | All | Own devices |
| `/devices/{id}/` | DELETE | All (own) | Remove (204) |
| `/devices/unregister/` | POST | All | Body `{"token": "..."}`; call on logout. 204, or 400 if the token is not yours |

Validation: token at least 10 characters (max 512); platform one of the three values.

## Delivery log (Admin only)

| Endpoint | Method | Description |
|---|---|---|
| `/notification-deliveries/` | GET | All deliveries. Filters: `status` (`PENDING/SENT/FAILED/SKIPPED`), `channel`, `provider`, `event`, `recipient` (user id), `date_from`, `date_to`; `search` |
| `/notification-deliveries/{id}/` | GET | Detail |
| `/notification-deliveries/{id}/retry/` | POST | Retry a `FAILED` delivery now. 400 if it is not failed |

Item: `id, notification, event, title, recipient, recipient_username, channel, status, provider, attempts, error, sent_at, last_attempt_at, created_at`.
Manager, Supervisor and Driver get 403.

## Management commands
`send_expiry_alerts [--days 30]` and `retry_failed_notifications` (see README).

---
# Phase 4 additions: Trips and approvals

Role key: **A** Admin, **M** Manager, **S** Supervisor, **D** Driver. Standard error envelope. **409 `invalid_transition`** means the trip is not in a status that allows the action.
Visibility: A and M see all trips; S only trips assigned to them; D only trips assigned to them (others return 404).

## Status flow
`CREATED -> ASSIGNED_TO_SUPERVISOR -> SUBMITTED_TO_MANAGER -> MANAGER_APPROVED -> ADMIN_APPROVED -> IN_PROGRESS -> COMPLETED`.
Manager: `SUBMITTED_TO_MANAGER -> MANAGER_CORRECTION` (returns to the Supervisor) or `-> MANAGER_REJECTED` (final). Admin: `MANAGER_APPROVED -> ADMIN_REJECTED` (returns to the Supervisor). `CANCELLED` is possible until the trip starts.

## Trip object (list and detail)
`id, trip_no (TRP-2026-00001), status, status_display, next_action_by (MANAGER|SUPERVISOR|ADMIN|DRIVER|null), can_start, round_no, origin, destination, scheduled_start, scheduled_end, cargo_description, cargo_weight_tons, customer_name, customer_phone, distance_km, remarks, vehicle, vehicle_registration, driver, driver_name, driver_employee_code, supervisor, supervisor_name, created_by, created_by_name, supervisor_assigned_at, submitted_at, manager_decided_at, admin_decided_at, start_odometer_km, actual_start, created_at, updated_at`.
Detail adds `current_verification` (or null). `can_start` is true only in `ADMIN_APPROVED` with a driver assigned.

## Endpoints

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/trips/` | GET | all (scoped) | Paginated list. Filters: `status`, `status_in` (comma list), `supervisor`, `driver`, `vehicle`, `created_by`, `scheduled_from`, `scheduled_to` (dates), `pending_my_action=true`; `search` trip no, origin, destination, customer, registration; `ordering` |
| `/trips/` | POST | M | Create (optionally with `supervisor`) |
| `/trips/{id}/` | GET | all (scoped) | Detail |
| `/trips/{id}/` | PATCH/PUT | M | Edit details while status is CREATED, ASSIGNED_TO_SUPERVISOR, MANAGER_CORRECTION or ADMIN_REJECTED (else 409). Voids the current verification when something changed |
| `/trips/{id}/assign-supervisor/` | POST `{"supervisor": id}` | M | Same editable statuses; sets ASSIGNED_TO_SUPERVISOR; reassigning to another supervisor voids verification |
| `/trips/{id}/assign-driver/` | POST `{"driver": profile_id}` | S (assigned) | Supervisor-stage statuses only. Driver must be active. A different driver voids verification |
| `/trips/{id}/checks/` | GET | A, M, S | Automated findings `{"trip_details": [], "driver": [], "vehicle": [], "documents": [], "all_clear": true}` |
| `/trips/{id}/verify/` | POST | S (assigned) | Body: `trip_details_ok, driver_ok, vehicle_ok, documents_ok` (all required booleans) and optional `remarks`. 201 returns the verification. 400 if an area is ticked OK while the system finds problems (`details.<area>_ok` lists them) |
| `/trips/{id}/submit-to-manager/` | POST `{"remarks": ""}` | S (assigned) | Needs a driver and a passed, current verification; re-runs the checks. Notifies all Managers |
| `/trips/{id}/manager-approve/` | POST `{"remarks": ""}` | M | Only from SUBMITTED_TO_MANAGER. Notifies Admins |
| `/trips/{id}/manager-request-correction/` | POST `{"reason": "..."}` | M | Reason 5-1000 chars. Status `MANAGER_CORRECTION`; round +1; trip returns to the Supervisor, who corrects, re-verifies and resubmits |
| `/trips/{id}/manager-reject/` | POST `{"reason": "..."}` | M | Reason 5-1000 chars. **Final**: status `MANAGER_REJECTED`, no resubmission. Notifies the Supervisor, the creator and all Admins |
| `/trips/{id}/admin-approve/` | POST `{"remarks": ""}` | A | Only from MANAGER_APPROVED. Notifies Driver, Supervisor, creating Manager |
| `/trips/{id}/admin-reject/` | POST `{"reason": "..."}` | A | Only from MANAGER_APPROVED. Round +1, returns to the Supervisor |
| `/trips/{id}/cancel/` | POST `{"reason": "..."}` | A, M | Any status before IN_PROGRESS |
| `/trips/{id}/start/` | POST `{"start_odometer_km": 12345}` | D (assigned) | **Only from ADMIN_APPROVED.** See rules below |
| `/trips/{id}/approval-history/` | GET | A, M, S | Full audit trail (not paginated, oldest first) |
| `/trips/{id}/verifications/` | GET | A, M, S | All verification records |

Wrong role: 403. Trip not visible to the caller: 404. Status does not allow the action: 409.

### POST `/trips/` body
```json
{"origin": "Chennai", "destination": "Bengaluru", "scheduled_start": "2026-12-10T06:00:00+05:30",
 "scheduled_end": "2026-12-11T06:00:00+05:30", "cargo_description": "Steel coils", "cargo_weight_tons": "8.00",
 "customer_name": "ACME Steels", "customer_phone": "+919876543210", "distance_km": 350,
 "remarks": "", "vehicle": 3, "supervisor": 5}
```
Required: `origin, destination, scheduled_start, cargo_description, vehicle`. Validation: start not more than 1 hour in the past (create only); end after start; cargo weight above zero and not above the vehicle's capacity; vehicle must be ACTIVE; `supervisor` must be an active Supervisor; phone `^\+?\d{10,15}$`.

### History entry
`{"id", "round_no", "stage": "MANAGER|SUPERVISOR|ADMIN|DRIVER", "action": "CREATED|UPDATED|SUPERVISOR_ASSIGNED|DRIVER_ASSIGNED|VERIFIED|SUBMITTED|APPROVED|REJECTED|CANCELLED|STARTED", "from_status", "to_status", "actor", "actor_name", "actor_role", "reason", "created_at"}`

### Start rules (`/trips/{id}/start/`)
- 403 unless the caller is a Driver; 404 if the trip is not theirs.
- 409 unless the status is `ADMIN_APPROVED`. In `SUBMITTED_TO_MANAGER` or `MANAGER_APPROVED` the message says the Admin's final approval is required.
- 400 when: driver not active or licence expired; vehicle not active; `start_odometer_km` below the vehicle's recorded odometer; the driver or vehicle is already on another trip in progress.
- On success: status `IN_PROGRESS`, `start_odometer_km` and `actual_start` saved, vehicle odometer updated, history entry `STARTED`; `TRIP_STARTED` goes to the trip's Supervisor and all active Managers only (never Admins).

## Documents on trips
`POST /documents/` now also accepts `trip` (exactly one of `driver`, `vehicle`, `trip`). Trip document types: `CONSIGNMENT_NOTE, EWAY_BILL, DELIVERY_PROOF, OTHER`. Upload remains Admin/Manager; Admin, Manager and Supervisor see all; a Driver sees documents of trips assigned to them. Filter `trip=<id>`, `owner_type=TRIP`. Responses include `trip` and `trip_no`.

## Notifications
New event `TRIP_CANCELLED`. Workflow events from Phase 3 are now sent by the actions above.


---
# Phase 5 additions: Driver trip updates and completion

Role key: **A** Admin, **M** Manager, **S** Supervisor, **D** Driver. Standard error envelope; 409 `invalid_transition` when the trip status does not allow the action.
Visibility is the same as for trips: A and M all trips, S and D only trips assigned to them (otherwise 404).

New trip fields (list/detail): `end_odometer_km, actual_end, completed_at, distance_travelled_km`.

## Updates

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/trips/{id}/updates/` | GET | A, M, S, D (scoped) | Updates of one trip, newest first. Filters: `update_type`, `date_from`, `date_to` |
| `/trips/{id}/updates/` | POST (JSON or multipart) | D (assigned) | Post an update. Trip must be `IN_PROGRESS` (409 otherwise) |
| `/trips/{id}/updates/{update_id}/` | GET | A, M, S, D (scoped) | Detail with attachments |
| `/trips/{id}/updates/{update_id}/attachments/{attachment_id}/download/` | GET | A, M, S, D (scoped) | Stream a photo (login required) |
| `/trip-updates/` | GET | A, M, S, D (scoped) | Feed across visible trips. Filters: `trip`, `driver` (driver profile id), `update_type`, `date_from`, `date_to`; `search` location, notes, trip no |

**POST body** (multipart when sending photos):
```json
{"update_type": "LOCATION", "location_text": "Krishnagiri toll plaza", "progress_percent": 40,
 "odometer_km": 1150, "notes": "Smooth run", "photos": ["<file>", "<file>"]}
```
`update_type`: `PROGRESS, LOCATION, DELAY, LOADING, UNLOADING, REST_STOP, OTHER`.
Validation: `LOCATION` needs `location_text`; `DELAY` needs `notes`; `PROGRESS` needs `notes` or `progress_percent`; at least one of location, notes, progress, odometer or photo for any type; `progress_percent` 0-100 and not lower than an earlier report; `odometer_km` not lower than the vehicle's last recorded reading (the vehicle record is updated); up to 5 photos, only `.jpg/.jpeg/.png`, each within `MAX_UPLOAD_SIZE_MB`.
Notifies the Supervisor and the creating Manager (`TRIP_UPDATED`).

**Update object:** `id, trip, trip_no, update_type, update_type_display, location_text, progress_percent, odometer_km, notes, attachments[{id, original_filename, download_url, created_at}], created_by, created_by_name, created_at`.

## End and completion

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/trips/{id}/end/` | POST `{"end_odometer_km": 1350}` | D (assigned) | Records the ending reading and arrival time; status stays `IN_PROGRESS`. 400 if lower than the last recorded reading; 409 if already recorded or not in progress |
| `/trips/{id}/complete/` | POST | D (assigned) | Files the completion report; status becomes `COMPLETED`. 409 if the ending reading has not been recorded |
| `/trips/{id}/completion-report/` | GET | A, M, S, D (scoped) | The report; 404 until the trip is completed |

**`complete` body:** `summary` (required), `cargo_condition` (required: `DELIVERED_OK, DELIVERED_DAMAGED, PARTIALLY_DELIVERED, REFUSED`), `receiver_name` (required), optional `receiver_phone` (`^\+?\d{10,15}$`), `delivered_at` (not before the start, not in the future; defaults to now), `delivery_notes`, `delay_reason`.

**Report object:** `id, trip, trip_no, origin, destination, vehicle_registration, driver_name, submitted_by, submitted_by_name, scheduled_start, scheduled_end, actual_start, actual_end, completed_at, delivered_at, start_odometer_km, end_odometer_km, distance_travelled_km, duration_hours, hours_late (negative = early, null without a scheduled end), cargo_condition, receiver_name, receiver_phone, summary, delivery_notes, delay_reason, updates_count, created_at`.

History gains the actions `ENDED` and `COMPLETED` (stage `DRIVER`). Completion notifies the Supervisor and the creating Manager (`TRIP_COMPLETED`).


---
# Phase 6 additions: Mechanical issues and expenses

Role key: **A** Admin, **M** Manager, **S** Supervisor, **D** Driver. Standard error envelope; 409 `invalid_transition` when the current status/stage does not allow the action.
Visibility follows the trip: A and M see all; S and D only records of trips assigned to them (others 404).

## Mechanical issues

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/mechanical-issues/` | GET | A, M, S, D (scoped) | Filters: `trip`, `status`, `severity`, `category`, `driver` (profile id), `date_from`, `date_to`; `search` description, location, trip no, mechanic |
| `/mechanical-issues/` | POST (JSON or multipart) | D | Report an issue; trip must be `IN_PROGRESS` (409 otherwise) |
| `/mechanical-issues/{id}/` | GET | A, M, S, D (scoped) | Detail |
| `/mechanical-issues/{id}/` | PATCH | D (reporter) | Update `severity, description, location_text, mechanic, mechanic_name, mechanic_phone, repair_details, status` (`REPORTED` or `UNDER_REPAIR` only). 409 once resolved |
| `/mechanical-issues/{id}/resolve/` | POST `{"repair_details": "..."}` | D (reporter) | Marks `RESOLVED` with `resolved_at` (5+ characters of repair details) |
| `/mechanical-issues/{id}/photos/` | POST multipart `photos` | D (reporter) | Add up to 5 photos at a time (20 per issue) |
| `/mechanical-issues/{id}/photos/{photo_id}/download/` | GET | A, M, S, D (scoped) | Stream a photo (login required) |

**POST body:** `trip` (required), `category` (`ENGINE, TYRE, BRAKE, ELECTRICAL, TRANSMISSION, SUSPENSION, COOLING, FUEL_SYSTEM, BODY, OTHER`), `severity` (`MINOR, MAJOR, CRITICAL`), `description` (5+ characters), optional `location_text` (typed, no GPS), `odometer_km` (not below the vehicle's last reading), `mechanic` (active directory mechanic id), `mechanic_name`, `mechanic_phone`, `photos` (up to 5 `.jpg/.jpeg/.png`).
**Issue object:** the fields above plus `id, trip_no, reported_by, reported_by_name, category_display, severity_display, status, status_display, mechanic_directory_name, repair_details, resolved_at, photos[{id, original_filename, download_url}], expenses_count, created_at, updated_at`.
Notifies the Supervisor and the creating Manager (`MECHANICAL_ISSUE_REPORTED`).

## Mechanical expenses

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/mechanical-expenses/` | GET | A, M, S, D (scoped) | Filters: `status` (`PENDING/APPROVED/REJECTED`), `stage`, `trip`, `issue`, `mechanic`, `driver`, `date_from`, `date_to` (expense date), `amount_min`, `amount_max`, `awaiting_my_action=true`; `search` repair details, bill no, mechanic, trip no |
| `/mechanical-expenses/` | POST multipart | D | Submit an expense (trip `IN_PROGRESS` or `COMPLETED`) |
| `/mechanical-expenses/{id}/` | GET | A, M, S, D (scoped) | Detail with attachments |
| `/mechanical-expenses/{id}/attachments/` | POST multipart `kind` (`BILL`/`PHOTO`) + `files` | D (submitter) | Only before the Supervisor verifies |
| `/mechanical-expenses/{id}/verify/` | POST `{"remarks": ""}` | S (assigned) | Stage `DRIVER_SUBMITTED` -> `SUPERVISOR_VERIFIED`; a bill must be attached |
| `/mechanical-expenses/{id}/submit-to-manager/` | POST `{"remarks": ""}` | S (assigned) | `SUPERVISOR_VERIFIED` -> `SUBMITTED_TO_MANAGER`; notifies all Managers |
| `/mechanical-expenses/{id}/approve/` | POST `{"remarks": ""}` | **M only** | Only from `SUBMITTED_TO_MANAGER`; status `APPROVED` |
| `/mechanical-expenses/{id}/reject/` | POST `{"reason": "..."}` | **M only** | Reason 5-1000 characters; status `REJECTED` |
| `/mechanical-expenses/{id}/resubmit/` | POST multipart | D (submitter) | Only for a `REJECTED` expense that has no newer version. Creates version +1 |
| `/mechanical-expenses/{id}/history/` | GET | A, M, S, D (scoped) | Audit trail, oldest first |
| `/mechanical-expenses/{id}/attachments/{attachment_id}/download/` | GET | A, M, S, D (scoped) | Stream a bill/photo (login required) |
| `/mechanical-expenses/summary/` | GET | A, M, S, D (scoped) | `{"PENDING": {"count": 2, "total": "3000.00"}, "APPROVED": {...}, "REJECTED": {...}}`; accepts the list filters |

**Admin:** read-only. Admin gets 403 on create, attachments, verify, submit-to-manager, approve, reject and resubmit.

**POST body (multipart):** `issue` (required id), `repair_details` (5+ characters), `amount` (above 0, up to 10 digits and 2 decimals), `expense_date` (not future, not before the trip started), `bill` (required file: `.pdf/.jpg/.jpeg/.png`), optional `bill_number`, `mechanic`, `mechanic_name`, `photos` (up to 5 images).
**Resubmit body:** every field optional; anything omitted is copied from the rejected expense, and earlier files are carried over unless a new `bill` is supplied.
**Validation:** duplicate `bill_number` on the same trip is rejected while an earlier expense with it is not `REJECTED`.

**Expense object:** `id, issue, issue_category, trip, trip_no, submitted_by, submitted_by_name, mechanic, mechanic_directory_name, mechanic_name, repair_details, amount, expense_date, bill_number, status, status_display, stage, stage_display, next_action_by (SUPERVISOR|MANAGER|DRIVER|null), version, previous, has_newer_version, verified_by, verified_by_name, verified_at, verification_remarks, submitted_to_manager_at, decided_by, decided_by_name, decided_at, decision_remarks, attachments[{id, kind, original_filename, download_url}], created_at, updated_at`.
**History entry:** `{"id", "action": "SUBMITTED|RESUBMITTED|VERIFIED|SUBMITTED_TO_MANAGER|APPROVED|REJECTED", "status_after", "stage_after", "actor", "actor_name", "actor_role", "reason", "created_at"}`.

## Completion report additions
`GET /trips/{id}/completion-report/` now also returns `mechanical_issues_count` and `mechanical_expenses` (`{"PENDING": {"count", "total"}, "APPROVED": ..., "REJECTED": ...}`).


---
# Phase 7 additions: SOS emergency management

> **Internal company alert only.** The system does not contact the police or any emergency service. Category `POLICE_ASSISTANCE`/`POLICE_CASE` and the action `POLICE_INFORMED` are descriptions/records typed by people.

Role key: **A** Admin, **M** Manager, **S** Supervisor, **D** Driver. Standard error envelope; 409 `invalid_transition` when the alert's status does not allow the action.
Visibility: A and M all alerts; S alerts on trips assigned to them plus alerts without a trip; D only their own (others 404).

## Endpoints

| Endpoint | Method | Roles | Description |
|---|---|---|---|
| `/sos/` | POST | D | Raise an SOS. 201 when new; **200** with `"duplicate": true` when the same category was already raised by this driver within the duplicate window and is unresolved |
| `/sos/` | GET | A, M, S, D (scoped) | Newest first. Filters: `status` (`OPEN/ACKNOWLEDGED/RESOLVED`), `category`, `trip`, `driver` (profile id), `active=true/false`, `unacknowledged=true/false`, `date_from`, `date_to`; `search` description, location, trip no, driver name, resolution; `ordering` |
| `/sos/{id}/` | GET | A, M, S, D (scoped) | Detail |
| `/sos/{id}/acknowledge/` | POST `{"note": ""}` | A, M, S (trip's) | OPEN -> ACKNOWLEDGED. 409 if already acknowledged (the message names who) or resolved |
| `/sos/{id}/resolve/` | POST `{"resolution_summary": "..."}` | A, M, S (trip's) | From OPEN or ACKNOWLEDGED -> RESOLVED. Summary 5+ characters. Resolving an OPEN alert also records the resolver as acknowledger. 409 if already resolved |
| `/sos/{id}/actions/` | GET | A, M, S, D (scoped) | Action-taken history, oldest first (not paginated) |
| `/sos/{id}/actions/` | POST `{"action_type": "...", "description": "..."}` | A, M, S (trip's): staff types; D (own): `DRIVER_NOTE` only | Record an action. 409 once resolved |
| `/sos/summary/` | GET | A, M, S, D (scoped) | `{"by_status": {...}, "by_category": {...}, "active": n, "unacknowledged": n}`; accepts the list filters |

Wrong role: 403. Alert not visible to the caller: 404. Anonymous: 401.

## POST `/sos/` body
```json
{"category": "ROAD_ACCIDENT", "description": "Collided with a car near the toll, no injuries",
 "location_text": "NH44 near Krishnagiri toll plaza", "contact_phone": "+919876500222", "trip": 12}
```
`category` (required): `VEHICLE_BREAKDOWN, ROAD_ACCIDENT, TYRE_MECHANICAL, DRIVER_HEALTH, SECURITY_SAFETY, CARGO_EMERGENCY, POLICE_ASSISTANCE, POLICE_CASE`.
`description` (required, 3-3000 chars), `location_text` (required, 2-255 chars, typed by the driver), optional `contact_phone` (`^\+?\d{10,15}$`; defaults to the driver's account phone), optional `trip` (must be one of the driver's own trips; if omitted the driver's running trip is attached automatically, and if there is none the SOS is still accepted without a trip).

**Response** (alert object plus two extra fields on this call): `advisory` (text saying this is an internal alert and the driver must call emergency services themselves if needed) and `duplicate` (boolean).

## Alert object
`id, category, category_display, description, location_text, contact_phone, status, status_display, raised_by, raised_by_name, driver, driver_employee_code, driver_phone, trip, trip_no, trip_status, trip_origin, trip_destination, vehicle_registration, supervisor, supervisor_name, raised_at, acknowledged_by, acknowledged_by_name, acknowledged_at, resolved_by, resolved_by_name, resolved_at, resolution_summary, minutes_to_acknowledge, minutes_to_resolve, reminder_count, actions_count, updated_at`.

## Action types
- Written by the system: `RAISED, ACKNOWLEDGED, RESOLVED, REMINDER_SENT` (cannot be posted).
- Staff (Admin/Manager/Supervisor): `CALLED_DRIVER, MECHANIC_ARRANGED, REPLACEMENT_VEHICLE, MEDICAL_HELP_ARRANGED, POLICE_INFORMED` (manual record), `CUSTOMER_INFORMED, NOTE`. `NOTE` needs a description of 3+ characters.
- Driver: `DRIVER_NOTE` (description required).
**Action object:** `id, action_type, action_type_display, description, actor, actor_name, actor_role, created_at`.

## Notifications
| Event | Recipients | Channels |
|---|---|---|
| `SOS_CREATED` (HIGH) | all Managers, all Admins, the trip's Supervisor (all Supervisors if no trip) | push, email, SMS |
| `SOS_ACKNOWLEDGED`, `SOS_RESOLVED` | the Driver and the Manager/Admin/Supervisor group, except the person who acted | push (resolved: push + email) |
| `SOS_UPDATE` | the Driver when staff add an action; the staff group when the Driver adds a note | push |
| `SOS_REMINDER` (HIGH) | the staff group, for alerts still OPEN | push, email, SMS |

## Reminder job
`python manage.py remind_unacknowledged_sos --minutes 10` (schedule every 1-2 minutes). Sends at most `SOS_MAX_REMINDERS` reminders per alert, at least `--minutes` apart, and records a `REMINDER_SENT` entry.


---
# Phase 8 additions: Reports and dashboard

All endpoints are `GET`, read-only and need a bearer token. Roles: **Admin, Manager, Supervisor**; Drivers get 403. Numbers are scoped like the lists they summarise: Admin and Manager see everything, a Supervisor only trips assigned to them and the issues, expenses and SOS on those trips.
Errors use the standard envelope; invalid query parameters return 400 `validation_error` with the field in `details`.

## Common query parameters (report endpoints)

| Parameter | Meaning |
|---|---|
| `date_from`, `date_to` | `YYYY-MM-DD`. Default: the last 30 days ending today (or `date_from + 29 days` if only `date_from` is in the future). `date_from` must not be after `date_to`; the range may not exceed 731 days |
| `group_by` | Only on the three summary reports (see below). Default is the first listed value |
| `driver` | Driver profile id |
| `vehicle` | Vehicle id |
| `ordering` | Only on performance reports. Always sorted high to low |
| `limit` | 1-500, default 100 (performance reports) |
| `export=csv` | Returns `text/csv` (attachment) containing the `rows` of the report. An empty report gives an empty file |

Response shape of every report: `{"report": "...", "filters": {"date_from", "date_to"}, "group_by": "...", "totals": {...}, "rows": [{"group": "...", "key": ..., ...}]}`.

## GET `/reports/dashboard/`
No parameters. Sections by role:

| Section | Admin | Manager | Supervisor |
|---|---|---|---|
| `trips`: `total, by_status{every status}, in_progress, awaiting_my_action, scheduled_today, upcoming_next_7_days, completed_this_month` | yes | yes | own trips |
| `approval_queue`: up to 10 trips waiting for the caller's role, oldest schedule first (`id, trip_no, status, origin, destination, scheduled_start, supervisor_name, driver_name, vehicle_registration`) | yes | yes | yes |
| `expenses`: `by_status{PENDING/APPROVED/REJECTED: {count, total}}, awaiting_my_action` (always 0 for Admin, who is read-only) | yes | yes | own trips |
| `sos`: `active, unacknowledged, latest_active[up to 5]` | yes | yes | own trips (plus trip-less alerts) |
| `fleet`: `vehicles{status: n}, drivers{status: n}` | yes | yes | - |
| `compliance`: `window_days (30), licences_expired, licences_expiring, vehicle_items_expired, vehicle_items_expiring, documents_expired, documents_expiring, documents_unverified` | yes | yes | - |
| `approvals` *(added)*: `total, trips_awaiting_manager, trips_awaiting_admin, expenses_awaiting_manager, awaiting_my_approval` | yes (all) | yes (all) | own trips |
| `mechanical_issues` *(added)*: `total, open, in_progress, resolved, by_status{REPORTED, UNDER_REPAIR, RESOLVED}, by_category{every category, zero-filled}` | yes (all) | yes (all) | own trips |
| `totals` *(added)*: `drivers{total, active}, supervisors{total, active}, vehicles{total, active}` | yes | yes | - |
| `system`: `active_users_by_role, failed_notification_deliveries, pending_notification_deliveries` | yes | - | - |

"Awaiting my action": Manager - trips `CREATED` or `SUBMITTED_TO_MANAGER`; Supervisor - `ASSIGNED_TO_SUPERVISOR` or rejected back to them; Admin - `MANAGER_APPROVED`.
Also returns `role` and `generated_at`.

**Added in the dashboard enhancement phase (all additive; every pre-existing key and value is unchanged):**
- `mechanical_issues`: `open` = status `REPORTED`, `in_progress` = `UNDER_REPAIR`, `resolved` = `RESOLVED` (the model has exactly these three statuses, so `open + in_progress + resolved = total`). Scoped with the same `issues_visible_to` rule as the Mechanical API.
- `approvals.total` = trips `SUBMITTED_TO_MANAGER` + trips `MANAGER_APPROVED` (waiting for the Admin's final approval) + expenses `PENDING` at stage `SUBMITTED_TO_MANAGER`. `awaiting_my_approval` is the part the caller decides: Manager = Manager trips + expenses, Admin = final-approval trips, Supervisor = 0.
- `totals.drivers` counts driver profiles; `totals.supervisors` counts Supervisor user accounts (`active` = login enabled). `totals` has no Admin/Manager counts, so a Manager learns nothing about other privileged accounts; those stay in `system.active_users_by_role` (Admin only).
- Permissions are unchanged: `IsStaffRole` (Driver 403, anonymous 401), read-only (other methods 405).

## GET `/reports/trips-summary/`
`group_by`: `status` (default), `day`, `month`, `driver`, `vehicle`, `supervisor`. Trips are selected by scheduled start date.
Row/total fields: `trips, completed, cancelled, in_progress, distance_km` (completed trips, end minus start odometer), `on_time` and `timed_trips` (completed trips that have a scheduled end), `on_time_rate_percent` (null when no timed trips).
Extra: `rejections_by_stage` `{"MANAGER": n, "ADMIN": n}` counting rejection events of the selected trips.

## GET `/reports/expenses-summary/`
`group_by`: `status` (default), `month`, `day`, `vehicle`, `driver`, `mechanic` (directory name, typed name or "Unspecified"), `category` (issue category). Selected by expense date.
Row/total fields: `expenses, total_amount, approved_count, approved_amount, pending_count, pending_amount, rejected_count, rejected_amount` (amounts are strings with 2 decimals).
Extra: `awaiting_manager {count, amount}` (pending expenses already submitted to the Manager) and `average_decision_hours` (submission to manager decision, null if none decided).

## GET `/reports/sos-summary/`
`group_by`: `category` (default), `status`, `month`, `day`, `driver`. Selected by the time the alert was raised.
Row/total fields: `alerts, open, acknowledged, resolved, avg_minutes_to_acknowledge, avg_minutes_to_resolve` (null when none).

## GET `/reports/driver-performance/`
`ordering` (default `trips`): `trips, completed, distance_km, on_time_rate_percent, sos_count, expenses_approved_amount`. One row per driver with trips in the range:
`driver, employee_code, name, trips, completed, cancelled, distance_km, on_time_rate_percent, avg_hours_late` (average over completed trips with a scheduled end, early trips count as 0), `sos_count, mechanical_issues, expenses_approved_amount, expenses_rejected_count`.

## GET `/reports/vehicle-performance/`
`ordering` (default `trips`): `trips, completed, distance_km, issues, approved_amount, cost_per_km`. One row per vehicle with trips in the range:
`vehicle, registration_number, vehicle_status, trips, completed, distance_km, issues, approved_amount, pending_amount, cost_per_km` (approved expense amount per completed kilometre; null without distance).

---

## Mobile integration additions (merged from Phase 8.1)

| Change | Detail |
|---|---|
| `POST /auth/login/` | Phone login for Driver/Supervisor (see section above). |
| `GET /trips/summary/` | Role-scoped counts (Supervisor: assigned, pending_verification, driver_assignment_pending, submitted_to_manager, manager_approved, rejected, active, completed, driver_updates, mechanical_reports, pending_expense_verification, sos_alerts. Driver: approved, upcoming, active, completed, pending_updates, mechanical_reports). |
| `GET /drivers/available/?trip=<id>` | Supervisor only, own trip. Each driver has `available` and `unavailable_reason`. |
| `GET /trips/?has_driver=true|false` | New filter. |
| Trip payload | Added `driver_phone`, `supervisor_phone`, `created_by_phone` (the Manager), `vehicle_odometer_km`. |
| Mechanical issue payload | Added `vehicle_registration` and `current_expense` (newest expense version). `GET /mechanical-issues/?expense_status=&expense_stage=a,b` filters by it. |
| `POST /devices/` | `platform` accepted in any case. Expo push tokens (`ExponentPushToken[...]`) are delivered through the Expo push service; other tokens through FCM. Optional env `EXPO_ACCESS_TOKEN`. |
| `/inspections/` (new app `apps.inspections`) | `GET` list/detail, `POST` multipart (`vehicle, inspected_on, engine, tyres, brakes, lights, general, status, remarks, photos[]`), photo download. Admin/Manager/Supervisor only. `remarks` required for FAILED / NEEDS_REPAIR. |


---

## Web dashboards, session access and rule changes (this release)

* **Session authentication (web only):** the Admin/Manager dashboards call the API with their login session. `WebSessionAuthentication` accepts a session **only for ADMIN and MANAGER**; CSRF is required on POST/PUT/PATCH/DELETE (`X-CSRFToken`). Supervisor/Driver sessions never authenticate. JWT remains the first authenticator; mobile behaviour is unchanged. Web pages: see `docs/WEB_DASHBOARD.md`.
* **`/users/` for Managers:** `IsAdminOrManager`. A Manager sees and manages ONLY DRIVER and SUPERVISOR accounts (others are 404); creating or granting ADMIN/MANAGER returns 403. Admin is unchanged.
* **Driver visibility:** a Driver sees a trip only after the Admin's final approval (`ADMIN_APPROVED`, `IN_PROGRESS`, `COMPLETED`, or `CANCELLED` after approval). Before that it is a 404 for the Driver on every trip-related endpoint.
* **Driver notification:** `assign-driver` no longer notifies the Driver. `admin-approve` sends the Driver one `DRIVER_ASSIGNED` notification (deduplicated per trip/driver/round); Supervisor and Manager still get `TRIP_ADMIN_APPROVED`.
* **Re-validation:** `manager-approve` and `admin-approve` re-run the trip checks (driver/vehicle availability and eligibility, licence, documents, schedule conflicts). On failure: 400 with the failing areas under `details`, and the trip stays where it was (it can be returned for correction).
