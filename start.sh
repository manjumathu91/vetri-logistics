
#!/usr/bin/env bash
# Render start command: bash start.sh
# 1. Apply pending migrations.
# 2. Run optional one-time Admin creation.
# 3. Run optional Admin password recovery.
# 4. Start the web server.

set -o errexit

python manage.py migrate --noinput

# Creates an Admin only when all CREATE_ADMIN_* variables are configured.
# Safe no-op when configuration is absent or creation is already completed.
python manage.py create_admin

# Optional password recovery.
python manage.py reset_admin_password || echo "[reset_admin_password] did not change anything - see the message above. Starting the web service anyway."

exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" --workers "${WEB_CONCURRENCY:-2}"