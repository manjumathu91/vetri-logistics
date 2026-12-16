@echo off
REM One-shot development setup (Windows)
python -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
if not exist .env (
  copy .env.example .env
  python -c "import secrets,pathlib; p=pathlib.Path('.env'); p.write_text(p.read_text().replace('replace-me-with-a-long-random-string', secrets.token_urlsafe(50)))"
)
python manage.py makemigrations accounts
python manage.py makemigrations
python manage.py migrate
python manage.py check
python manage.py test
python manage.py seed_demo_data
echo Setup complete. Start the server with: python manage.py runserver
