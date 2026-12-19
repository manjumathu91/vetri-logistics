# Deployment guide

## 1. Checklist before going live

1. `DEBUG=False`; a random `SECRET_KEY` of 32+ characters (startup fails otherwise); `ALLOWED_HOSTS` set to your domain.
2. Serve over HTTPS. Behind a TLS-terminating proxy set `USE_X_FORWARDED_PROTO=True`, then `SECURE_SSL_REDIRECT=True`,
   `SECURE_HSTS_SECONDS=31536000` (once HTTPS works everywhere) and leave `SECURE_COOKIES` unset (defaults to on).
3. Change `ADMIN_URL`, keep `API_DOCS_ENABLED` off unless you need Swagger.
4. Do **not** run the seed commands (they refuse to run with `DEBUG=False` anyway). Create the first Admin with
   `python manage.py createsuperuser` (the role is set to ADMIN automatically), then add users through the API.
5. Set `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` to the web dashboard origins.
6. Switch to a real database (see 3) and a shared cache for rate limiting (see 4).
7. Configure notification providers and set `NOTIFICATION_MODE=live` (README, "External providers"); test with
   `POST /api/v1/notifications/send-test/`.
8. Schedule the jobs (see 6) and set up backups (see 7).
9. Run `python manage.py check --deploy` and fix every warning that applies to you.

## 2. Running the application

```
pip install -r requirements.txt gunicorn
python manage.py migrate
gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3
```
Put nginx (or another reverse proxy) in front for TLS. Uploaded files live in `MEDIA_ROOT` (default `media/`); they
are **not** served by Django in production, because every download goes through the authenticated endpoints, so do
not expose the media folder through the web server.

## 3. Database

SQLite is fine for development and very small installations. For production use PostgreSQL:
`pip install "psycopg[binary]"` and `DATABASE_URL=postgres://user:password@host:5432/vetri`, then `migrate`.
No code changes are needed. To move existing data use `dumpdata` / `loaddata` or start fresh.

## 4. Cache (rate limiting)

`CACHE_URL` empty = per-process memory, which is only correct with a single worker. With several workers use a
shared cache, for example Redis (`pip install django-redis`, `CACHE_URL=rediscache://127.0.0.1:6379/1`) or the
database cache (`python manage.py createcachetable`, `CACHE_URL=dbcache://cache_table`).

## 5. Environment variables

See `.env.example` (every variable has a comment) and the table in the README.

## 6. Scheduled jobs

| Command | Purpose | Schedule |
|---|---|---|
| `python manage.py remind_unacknowledged_sos --minutes 10` | re-alert unacknowledged SOS (max `SOS_MAX_REMINDERS`) | every 1-2 minutes |
| `python manage.py retry_failed_notifications` | retry failed deliveries (max `NOTIFICATION_MAX_ATTEMPTS`) | every 5 minutes |
| `python manage.py send_expiry_alerts --days 30` | licence, document and vehicle compliance expiry alerts | daily |

Linux cron example (`crontab -e`, adjust paths):
```
* * * * *   cd /srv/vetri && .venv/bin/python manage.py remind_unacknowledged_sos --minutes 10
*/5 * * * * cd /srv/vetri && .venv/bin/python manage.py retry_failed_notifications
0 7 * * *   cd /srv/vetri && .venv/bin/python manage.py send_expiry_alerts --days 30
```
On Windows use Task Scheduler with `.venv\Scripts\python.exe manage.py <command>`.

## 7. Backups and retention

Back up the database (for PostgreSQL `pg_dump`; for SQLite copy `db.sqlite3` while the app is idle) **and** the
`media/` folder (documents, bills, photos) together, daily, and test a restore. Approval histories and SOS action logs are
append-only audit data: keep them.

## 8. Logging and monitoring

Logs go to the console (`LOG_LEVEL`). Failed logins are logged under the `vetri.security` logger. Watch for HTTP 429
(throttling), HTTP 5xx, the Admin dashboard's `failed_notification_deliveries` figure, and SOS alerts that stay OPEN.

## 9. Updating

Stop the app, back up, `pip install -r requirements.txt`, `python manage.py migrate`, restart. Generate and commit
migrations in development (`makemigrations`), never on the production server.

## 8. Release notes for the December 2026 change set (9 approved changes)

**Before you deploy (existing production):**
1. Back up the database (`pg_dump` / copy the SQLite file) **and** the `media/` folder. Do not skip this.
2. Do **not** overwrite `.env`, `db.sqlite3`, `media/`, `venv/` or any production API configuration with files from the ZIP. Copy only the code.
3. Do **not** run `seed_dev_data` / `seed_demo_data` on production, and do not reset the database.

**Deploy:**
```
pip install -r requirements.txt
python manage.py migrate          # additive only, see list below
python manage.py collectstatic --noinput   # web password-toggle.js
# restart gunicorn
python manage.py check --deploy
```
Optional settings: `TRIP_INSPECTION_VALID_DAYS` (default 7).

**New migrations (all additive: add columns or widen choices; no data is dropped or rewritten):**

| App | Migration | What it does |
|---|---|---|
| accounts | `0002_custom_roles` | custom role table (earlier round) |
| trips | `0002_completion_workflow` | completion workflow statuses (earlier round) |
| trips | `0003_inspection_gate_and_manager_correction` | `TripVerification.inspection_ok` (default True for old rows), `MANAGER_CORRECTION` status and history action |
| drivers | `0002_emergency_contact_details` | `emergency_contact_relationship`, `emergency_contact_alt_phone` (blank for old rows) |
| drivers | `0003_driver_photo` | `photo` file field (empty for old rows) |
| sos | `0002_other_category_vehicle_reference` | `OTHER` category, `vehicle_reference` (blank for old rows) |
| mechanical | `0002_expense_returned_status` | `RETURNED` expense status and `RETURNED_TO_DRIVER` history action |

Existing drivers without the new emergency fields keep working; the three mandatory emergency fields are enforced when a
driver's emergency details are created or edited (so a legacy driver can still have e.g. its status changed). Trips
already in `MANAGER_REJECTED` before this release are now final (previously they returned to the Supervisor): check for
any you expect to be corrected and cancel/recreate them if necessary. Trips already `SUBMITTED_TO_MANAGER` are not
re-checked until the next approval step, where the inspection gate applies.

**Mobile:** build with the production `EXPO_PUBLIC_API_BASE_URL` you already use (the ZIP contains no `.env`). Rebuild/OTA
the Driver/Supervisor app; the old app keeps working for login/trips, but does not know the new statuses.

**Rollback:**
1. Stop the application.
2. Restore the code from the previous release.
3. The new migrations only add nullable/blank columns and choices, so the previous code runs against the new schema
   unchanged. If you must also revert the schema, restore the database backup taken in step 1 (this loses data entered
   after the deploy), or run `python manage.py migrate <app> <previous migration>` for `trips 0002`, `drivers 0001`,
   `sos 0001`, `mechanical 0001` (this drops only the columns listed above: new photos / emergency details /
   inspection flags).
4. Restart and verify `/api/v1/health/`.

## 10. Admin cannot sign in and there is no shell (e.g. Render Free)

See `docs/ADMIN_PASSWORD_RECOVERY.md`: one-time, environment-authorised recovery of an existing Admin's password
(`python manage.py reset_admin_password`, run by `start.sh`). Migration `accounts 0003_admin_password_reset` is additive
(one new table); run `python manage.py migrate` as usual.
