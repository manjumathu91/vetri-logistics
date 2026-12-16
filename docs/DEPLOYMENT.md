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
