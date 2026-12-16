# Vetri Logistics Management System - Backend

Django + Django REST Framework + JWT, SQLite out of the box (switchable through `DATABASE_URL`).
Four roles: **Admin** and **Manager** (web dashboard), **Trip Supervisor** and **Driver** (mobile app).

**Version: final integrated backend (Phases 1-9).**

## Status

| Phase | Scope | Status |
|---|---|---|
| 1 | Setup, JWT authentication, users and roles | Delivered |
| 2 | Drivers, vehicles, mechanics, documents | Delivered |
| 3 | Notification service (push / email / SMS, mock mode) | Delivered |
| 4 | Trips, Manager approval, Admin final approval, approval history, start guard | Delivered |
| 5 | Driver trip updates, ending reading, completion report | Delivered |
| 6 | Mechanical issues and expenses (Manager-only approval) | Delivered |
| 7 | SOS emergency management (internal alerts only) | Delivered |
| 8 | Reports and dashboard | Delivered |
| 9 | Security hardening, documentation, final integration | Delivered |

### Verification status (please read)

The environment this code was written in had **no network access**, so Django could not be installed and
**the automated tests, system checks and migrations have not been executed by me**. What was verified without
Django: every Python file compiles, and custom static checks found no undefined names, no broken imports between
project modules, no unknown URL names in tests, no serializer fields that do not exist on their models and no
unresolvable ORM lookup paths (see `docs/TESTING.md`).
You are the first to run the suite. Run it as described below and send me any failure output.

## Quick start

Linux / macOS: `./setup_dev.sh`   Windows: `setup_dev.bat`

The script creates a virtualenv, installs the requirements, creates `.env` with a random `SECRET_KEY`, generates the
migrations, migrates, runs `check` and the whole test suite, and loads demo data. Manual equivalent:

```
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                   # Windows: copy .env.example .env   (then set SECRET_KEY)
python manage.py makemigrations accounts
python manage.py makemigrations
python manage.py migrate
python manage.py check
python manage.py test
python manage.py seed_demo_data        # development only
python manage.py runserver
```

**Migrations are not in the ZIP.** They could not be generated without Django, so `makemigrations` creates them on
your machine (the first command, `makemigrations accounts`, must come before `migrate` because of the custom user
model). Commit the generated `apps/*/migrations/` files afterwards.

Open `http://localhost:8000/api/v1/docs/` for the interactive Swagger UI (enabled in DEBUG).

**Upgrading from an earlier phase ZIP:** extract over your project folder (the ZIP contains no `db.sqlite3`, `.env`
or generated migrations), then `pip install -r requirements.txt`, `python manage.py makemigrations`,
`python manage.py migrate`.

### Development accounts

`python manage.py seed_demo_data` creates `admin1`, `manager1`, `supervisor1`, `supervisor2`, `driver1`, `driver2`
(password = `SEED_DEFAULT_PASSWORD`, example `ChangeMe@12345`), driver profiles for the two drivers, three vehicles
and two mechanics. It refuses to run when `DEBUG=False` (unless `--force`). **Never use these accounts in
production.**

## What it does

| Module | Highlights |
|---|---|
| Authentication | JWT login (username or email), refresh rotation with blacklist, logout, change password (revokes all tokens), admin user management with deactivation instead of deletion |
| Master data | Drivers (licence tracking, active/leave/inactive), vehicles (insurance/fitness/permit/pollution dates, odometer), mechanic directory, documents with upload, verification, expiry tracking and authenticated download |
| Trips | Manager creates and assigns a Supervisor; Supervisor assigns a Driver, verifies (automated checks of licence, vehicle compliance, schedule conflicts, required documents) and submits; Manager approves/rejects; Admin gives final approval; **only after Admin approval can the Driver start**; every step and every rejection reason is stored in an append-only history |
| Driver updates | Progress and manually typed location with photos, ending kilometre reading, final completion report |
| Mechanical expenses | Driver reports issues and submits bill + photos; Supervisor verifies and submits; **only the Manager approves or rejects; Admin is read-only**; rejected expenses can be resubmitted as a new version |
| SOS | Eight emergency categories, instant alert to Manager, trip Supervisor and Admin by push/email/SMS, acknowledge, action-taken log, resolve, reminders. **Internal alert only: the system never contacts the police** |
| Notifications | In-app history with read/unread, push (FCM), email, SMS (Twilio), delivery log with retry, safe mock mode |
| Reports | Role-shaped dashboard, trip/expense/SOS summaries, driver and vehicle performance, CSV export |

Roles and permissions: see the matrix at the top of `docs/API.md`. Workflow diagrams: `docs/WORKFLOWS.md`.

**Out of scope by design:** GPS live tracking (the driver types the location), AI features, payment gateway and
payment tracking. They can be added later without changing the existing modules.

## Configuration

Everything is read from environment variables (or `.env`). The full list with comments is in `.env.example`.
The important ones:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Required. 32+ random characters. Startup fails in production if it is missing, short or the example value |
| `DEBUG`, `ALLOWED_HOSTS`, `ADMIN_URL` | Standard Django switches; change `ADMIN_URL` in production |
| `DATABASE_URL` | Empty = SQLite. Example: `postgres://user:pass@host:5432/db` |
| `CACHE_URL` | Cache for rate limiting; use a shared cache with several workers |
| `JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS` | Token lifetimes |
| `LOGIN_THROTTLE_RATE`, `API_THROTTLE_RATE` | Rate limits (`20/min`); empty disables |
| `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` | Web dashboard origins |
| `API_DOCS_ENABLED` | Swagger UI and OpenAPI schema (default: on in DEBUG, off otherwise) |
| `USE_X_FORWARDED_PROTO`, `SECURE_SSL_REDIRECT`, `SECURE_COOKIES`, `SECURE_HSTS_*` | HTTPS settings |
| `MAX_UPLOAD_SIZE_MB`, `ALLOWED_UPLOAD_EXTENSIONS` | Upload limits |
| `NOTIFICATION_MODE` | `mock` (default, nothing is sent) or `live` |
| `FCM_CREDENTIALS_FILE`, `TWILIO_*`, `EMAIL_*`, `DEFAULT_FROM_EMAIL` | Provider credentials for live mode |
| `TRIP_REQUIRED_DRIVER_DOCS`, `TRIP_REQUIRED_VEHICLE_DOCS` | Documents needed to pass trip verification |
| `SOS_DUPLICATE_WINDOW_SECONDS`, `SOS_MAX_REMINDERS` | SOS double-tap protection and reminders |

### External providers (live notifications only)

| Channel | Provider | Setup |
|---|---|---|
| Push | Firebase Cloud Messaging | `pip install -r requirements-optional.txt`, set `FCM_CREDENTIALS_FILE` to the service-account JSON |
| Email | SMTP (any Django email backend) | `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` and the `EMAIL_*` variables |
| SMS | Twilio | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` |

Set `NOTIFICATION_MODE=live` only after filling these in, then check with `POST /api/v1/notifications/send-test/`
(Admin) and `GET /api/v1/notification-deliveries/`.

## Scheduled jobs

Run from cron / Windows Task Scheduler (details in `docs/DEPLOYMENT.md`):

| Command | Suggested schedule |
|---|---|
| `python manage.py remind_unacknowledged_sos --minutes 10` | every 1-2 minutes |
| `python manage.py retry_failed_notifications` | every 5 minutes |
| `python manage.py send_expiry_alerts --days 30` | daily |

## Project structure

```
config/              settings, urls
apps/core/           roles, permissions, errors, pagination, throttles, upload validation, shared test helpers
apps/accounts/       User, JWT auth, user management, seed_dev_data
apps/drivers/ vehicles/ mechanics/ documents/    master data
apps/notifications/  notification service, channels, device tokens, delivery log, expiry alerts
apps/trips/          trips, state machine (services.py), automated checks, history, completion report
apps/tripupdates/    driver progress/location updates with photos
apps/mechanical/     mechanical issues and expenses
apps/sos/            SOS alerts and action history
apps/reports/        dashboard and reports
docs/                API.md, WORKFLOWS.md, DEPLOYMENT.md, TESTING.md
```

Design rules: one permission class per role and every protected endpoint declares its roles; workflow rules live
in `services.py`, never in views; every error uses `{"error": {"code", "message", "details"}}`; users and master
data are deactivated, never hard-deleted; secrets only come from the environment.

## Documentation

- `docs/API.md` - complete API reference (start with the permission matrix and endpoint index)
- `docs/WORKFLOWS.md` - trip approval, expense approval and SOS flows
- `docs/DEPLOYMENT.md` - production checklist, environment, HTTPS, database, scheduled jobs, backups
- `docs/TESTING.md` - how to run the tests, what they cover, verification status
- Swagger UI `/api/v1/docs/` and the OpenAPI schema `/api/v1/schema/` (or `python manage.py spectacular --file schema.yml`)

## Security summary

JWT with rotating, blacklisted refresh tokens; password policy (10+ characters, Django validators); login and API
rate limiting; failed logins logged; role checks on every endpoint plus object-level scoping (a Supervisor or Driver
can never read another user's trips, expenses or SOS); services re-check permissions; uploads limited by type, size
and file content and served only through authenticated endpoints under random names; `Cache-Control: no-store` on all
API responses; HTTPS, HSTS and secure-cookie settings; startup refuses a weak `SECRET_KEY` in production; API
documentation hidden unless enabled. Run `python manage.py check --deploy` before going live.


## Web dashboards (Admin and Manager)
`python manage.py runserver`, then open http://127.0.0.1:8000/ and sign in. Admin and Manager have separate dashboards; Supervisors and Drivers use the mobile app. Details, role matrix, CRUD checklist and the list of not-yet-implemented items: `docs/WEB_DASHBOARD.md`.
