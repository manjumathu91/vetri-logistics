# Final integration report — Phase 9 base + Phase 8.1 + phone login

## 1. Method
Phase 9 is the base. The original Phase 8 ZIP was the common ancestor of Phase 8.1 and Phase 9, so a real three-way merge was possible. Only 5 files were edited on both sides: `config/settings.py`, `config/urls.py`, `docs/API.md`, `.env.example` (merged with no conflicts) and `README.md` (2 conflicts, resolved in favour of Phase 9 text). Every other 8.1 change touched files Phase 9 did not edit, so nothing from Phase 9 was overwritten. All Phase 9 additions are intact: throttling (`core/throttles.py`), `ApiNoStoreMiddleware`, upload magic-byte checks, `core/docs.py`, hardening tests, `seed_demo_data`, `tools/`, DEPLOYMENT/TESTING/WORKFLOWS docs.

## 2. Restored from Phase 8.1 (absent in Phase 9)
Trip Summary API (`apps/trips/summary.py`, `GET /trips/summary/`) · Available Drivers API (`GET /drivers/available/?trip=`) · `has_driver` trip filter · trip contact/odometer fields · mechanical `current_expense` + `expense_status/expense_stage` filters · Vehicle Inspection module (`apps/inspections`: models, serializers, views, URLs, admin, photo upload + protected download, tests; Admin/Manager/Supervisor only) · lower-case device platform · Expo push delivery · `EXPO_ACCESS_TOKEN` setting. No duplicate modules: `apps/reports` (Phase 9) keeps its own dashboards; `trips/summary` is the mobile dashboard feed.

## 3. New in this delivery: simple phone login
Driver and Supervisor sign in with phone + password only. Accepted: 10 digits, +91+10, 91+10 (leading 0, spaces, dashes tolerated). Normalized before lookup; existing rows are matched in all stored spellings and not rewritten. Only active Driver/Supervisor accounts match; Admin/Manager are unchanged (username/email) and cannot use phone login. Wrong password / unknown number / inactive / wrong role / shared number = identical 401; malformed number = 400. Optional `role` field blocks Driver↔Supervisor crossover. Phone numbers are normalized on write and a number already owned by another Driver/Supervisor is refused. Phase 9 login throttle and failed-login logging kept (phone masked). Files: `accounts/services.py`, `serializers.py`, `views.py`, `tests/test_phone_login.py`. Mobile: login screen unchanged in layout (already phone-only), error text updated, tests added.
Decision: username/email login still works for Driver/Supervisor accounts (compatibility, Phase 9 tests rely on it); the mobile app never sends it.

## 4. Mobile contract
Mobile Integrated ZIP used as contract. Endpoint/field mapping is in the mobile `src/api/proposed/adapters.ts`; backend-side mismatches fixed as listed in §2. Documented decisions: no expense "send back" step; SOS category `POLICE_CASE` (not `OTHER`); completion needs cargo condition + receiver name.

## 5. Test execution report — read carefully
Django, DRF and SimpleJWT **could not be installed** (no network in the build environment). Therefore:

| Command | Result |
|---|---|
| `python manage.py check` | **NOT RUN** |
| `python manage.py makemigrations --check` | **NOT RUN** |
| `python manage.py migrate` | **NOT RUN** |
| `python manage.py test` (backend, incl. new phone-login, inspections, mobile-integration, workflow tests) | **NOT RUN** — written, never executed |
| Python compile of every file (`compileall`) | Passed |
| Phase 9 `tools/static_check.py` | "no hard problems" (11 informational unused imports) |
| `tools/serializer_check.py` | all serializer fields exist (37 checked) |
| `tools/route_check.py`, `tools/lookup_check.py` | only the known harmless items listed in tools/README.md |
| Mobile jest-style tests runnable without React Native (phoneLogin 14, adapters 18, forms 22, tripRules 9, filters 5, dates 6, staff 8) | 82 passed, 0 failed (via a small stand-in runner, not jest) |
| Mobile `npm run typecheck`, full jest | **NOT RUN** (partial tsc with stubs only) |

## 6. Migrations — NOT delivered, and why
The ZIP has empty `migrations/` packages (Phase 8 and 9 shipped the same way). Migrations must be produced by Django from the models; hand-writing them for ~30 models without being able to run `makemigrations --check` would risk a schema that silently differs from the models, which is worse than none. So the requirement "complete migrations" is **not met**. To produce them: `python manage.py makemigrations accounts && python manage.py makemigrations` (the setup scripts do this), commit the generated files, then `migrate`. New `inspections` models are included in that run. If `makemigrations` reports a conflict or dependency error, send me the output.

## 7. Known gaps
No live four-role run; no real Expo push; email/SMS providers unverified; Phase 9 `makemigrations --check` clean state unproven; frontend (web) not part of this delivery.

## 8. Local setup
`python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env` (set a long `SECRET_KEY`), then `python manage.py makemigrations accounts && python manage.py makemigrations && python manage.py migrate && python manage.py check && python manage.py test && python manage.py seed_demo_data && python manage.py runserver`. Or run `setup_dev.sh` / `setup_dev.bat`.

## 9. Deployment
Follow `docs/DEPLOYMENT.md`. Additionally: commit generated migrations; set `DATABASE_URL`, `DEBUG=False`, a strong `SECRET_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`; optional `EXPO_ACCESS_TOKEN`/`FCM_CREDENTIALS_FILE` and `NOTIFICATION_MODE=live` for real push; serve media privately. Run `python manage.py check --deploy`.

---

## Addendum — fixes for the 5 failures from the local run (548 tests: 543 passed, 5 failed)

Counts above are as reported by the project owner's local run. The fixes below were made by reading the code; they have **not** been executed by the author (no Django in the build environment), so the re-run results must come from a local run.

| # | Test | Root cause | Fix (where) |
|---|---|---|---|
| 1 | `test_create_normalizes_and_stores_one_canonical_form` | Real bug. The model's phone regex runs as a field validator *before* `validate_phone`, so `"98765 43210"` was rejected for its space before normalization. | `PhoneValidationMixin.to_internal_value` (`accounts/serializers.py`) now normalizes Indian formats first; the model regex, duplicate check and canonical `+91XXXXXXXXXX` storage are unchanged. Regression tests added: five spellings accepted and stored canonically; invalid numbers (`98765`, letters, foreign formats) still 400. |
| 2 | `test_create_user_for_each_role` | Test fixture. The loop created one user per role with the same phone, so the Driver collided with the Supervisor — correct behaviour of the duplicate-number protection. | Fixture gives each role its own number. Protection untouched (`test_duplicate_number_in_another_spelling_is_rejected` still covers it). |
| 3, 5 | `test_cannot_end_below_a_reading_reported_in_an_update`, `test_odometer_cannot_go_backwards` | Test payloads. `docs/API.md` and the serializer (identical in Phase 8 and Phase 9) require a `PROGRESS` update to carry notes or a percentage; both tests sent only an odometer value. The rule is a documented business requirement (and the mobile app always sends a description), so it is kept. | Payloads now include `notes`. The tests still check what they were written for (end KM below the reported reading → 400; odometer going backwards → 400 on `odometer_km`). |
| 4 | `test_supervisor_and_driver_summaries` | My test. `admin_approved(trip)` jumps straight to final approval when given a trip, skipping submit and Manager approval; the 409 was the state machine working correctly. | Test follows verify → submit → manager approve → admin approve. No workflow rule changed. |

No model, permission, throttling, upload-validation or workflow code was weakened. Models are unchanged by this fix, so migrations generated from the previous tree remain valid; the generated migration files were not included in what I received, so I could not inspect them. Run `python manage.py makemigrations --check` locally to confirm.
