#!/usr/bin/env bash
# One-shot development setup (Linux/macOS). Windows: see README.
set -e
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
if [ ! -f .env ]; then
  cp .env.example .env
  KEY=$(python -c "import secrets; print(secrets.token_urlsafe(50))")
  sed -i.bak "s|replace-me-with-a-long-random-string|$KEY|" .env && rm -f .env.bak
fi
python manage.py makemigrations accounts
python manage.py makemigrations
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py check
python manage.py test
python manage.py seed_demo_data
echo "Setup complete. Start the server with: python manage.py runserver"
