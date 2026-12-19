#!/usr/bin/env bash
# Render start command:  bash start.sh
# 1. applies pending migrations (additive; the same `migrate` the deployment guide already requires);
# 2. runs the optional one-time Admin recovery - a no-op unless ADMIN_RESET_USERNAME is set in the environment;
# 3. starts the web server. A refused/failed recovery never stops the web service from starting.
set -o errexit

python manage.py migrate --noinput
python manage.py reset_admin_password || echo "[reset_admin_password] did not change anything - see the message above. Starting the web service anyway."

exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" --workers "${WEB_CONCURRENCY:-2}"
