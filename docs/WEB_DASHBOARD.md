# Web dashboards (Admin and Manager)

## 1. Open it
```
python manage.py runserver
```
Open **http://127.0.0.1:8000/** : the login page. Sign in with username (or email) and password.

| Role | After login | Notes |
|---|---|---|
| ADMIN | `/app/admin/` Admin dashboard | full administration |
| MANAGER | `/app/manager/` Manager dashboard | logistics operations |
| SUPERVISOR, DRIVER | **refused** (403, no session is created) | mobile app only (phone + password) |

An Admin opening `/app/manager/...` or a Manager opening `/app/admin/...` gets 403.

## 2. Accounts
* First Admin: `python manage.py createsuperuser` (role becomes ADMIN automatically).
* Development only: `python manage.py seed_demo_data` creates `admin1`, `manager1`, supervisors and drivers (password: `SEED_DEFAULT_PASSWORD` or the default printed by the command).
* More accounts from the dashboard: Admin > Users (any role); Manager > Supervisors / Drivers (Driver and Supervisor only).
* Django's `/admin/` site is a separate tool for superusers; the dashboards do not need it.

## 3. How it works
Django templates (`apps/web/templates/web`) render the shell (sidebar, top bar, Bootstrap 5). JavaScript (`apps/web/static/web/app.js`) loads data from the **existing REST API** with the login session: same permissions, validation and business rules as the mobile app, nothing duplicated.
* Login: `apps/web/views.py` (session, CSRF, 5-failure lockout per IP+username for 10 min, safe `next`, 8 h session, logout is POST).
* API access by session: `apps/web/auth.py` `WebSessionAuthentication`, **only Admin/Manager sessions** authenticate; CSRF is enforced on every unsafe call. JWT (mobile) is untouched and still first.
* Menus and page definitions: `apps/web/modules.py` (Admin and Manager menus differ).
* Bootstrap, Bootstrap Icons and Chart.js load from the jsDelivr CDN, so the browser needs internet access (or vendor the files into `static/web/`).

## 4. Role permission matrix (enforced by the API; buttons are hidden as a convenience only)
| Capability | Admin | Manager | Supervisor | Driver |
|---|---|---|---|---|
| Web dashboard login | yes | yes | no (mobile) | no (mobile) |
| Create/edit/deactivate **Admin or Manager** accounts | yes | **no** | no | no |
| Create/edit/deactivate/reset password of **Driver/Supervisor** accounts | yes | yes (only those roles; other accounts are invisible, 404) | no | no |
| Driver profiles, vehicles | CRUD | CRUD | read | own profile |
| Mechanics | CRUD | read (no menu) | read | - |
| Create trip, assign to Supervisor, edit trip | no | yes | no | no |
| Select driver, verify, submit | no | no | yes (assigned trips) | no |
| Manager approve / return for correction | no | yes | no | no |
| **Final approval** / return for correction | **yes** | **no** | no | no |
| Cancel trip | yes | yes | no | no |
| Start/update/complete trip, report issues, SOS | no | no | no | yes (own, approved trips) |
| Expense approve/reject | no (read only) | yes | verify + submit | submit |
| SOS acknowledge/resolve | yes | yes | yes | raise |
| System monitoring, notification delivery retry, activity | yes | no | no | no |
| Reports + CSV | yes | yes | no | no |

## 5. Trip workflow as implemented
1. Manager creates the trip (source, destination, distance, cargo, schedule, vehicle) and assigns a Supervisor.
2. Supervisor (mobile) selects an available Driver, verifies trip/driver/vehicle/documents, submits to Manager.
3. Manager reviews (verification result, system checks, history, driver updates in the trip detail panel) and **approves** or **returns for correction**.
4. Admin gives **final approval** or returns for correction. Cancelling is available to Admin and Manager.
5. **Only now** the Driver is notified (`DRIVER_ASSIGNED`, once, deduplicated, retried by the delivery worker) and the trip appears in the Driver app with Start enabled. Before final approval the Driver neither receives a notification nor sees the trip (changed in this release; see the integration report).
6. Driver starts, updates (photos, delays, mechanical issues, SOS), ends, completes. The Supervisor and Manager see everything in real time.
7. **Availability, licence and document checks are repeated at Manager approval and at final approval**; a failed re-check blocks the approval and the trip can be returned for correction.

Return for correction = the existing reject transition: the trip goes back to the Supervisor, the round number increases, the old verification becomes void, and the reason is recorded in the approval history.

## 6. CRUD checklist
Add / edit / deactivate-or-delete / search / filter / pagination / validation messages / confirmation dialogs / toasts are generic for every page below.
| Module | Admin | Manager |
|---|---|---|
| Dashboard (cards, 3 charts, approval queue, SOS, compliance, recent activity) | yes | yes |
| Users | CRUD (deactivate) + reset password | - |
| Drivers | CRUD (deactivate) | CRUD (deactivate) |
| Supervisors | CRUD (deactivate) + reset password | CRUD (deactivate) + reset password |
| Vehicles | CRUD (deactivate) | CRUD (deactivate) |
| Mechanics | CRUD (deactivate) | - |
| Trips | view, detail panel, final approve, return, cancel | create, edit, assign, detail panel, approve, return, cancel |
| Documents | upload, edit, verify, download, delete | same |
| Mechanical issues | view, mark resolved | same |
| Mechanical expenses | view (read-only) | view, approve, reject |
| Inspections | view | view |
| SOS | view, acknowledge, resolve | same |
| Notifications | list, mark read, delete | same |
| Reports | 5 reports + date range + CSV | same |
| System monitoring | health, failed deliveries, users by role | - |
| Activity | accounts, driver updates, deliveries | - |
| Notification delivery | list, retry | - |

## 7. NOT implemented / partial (please read)
* **Steps 8-10 of your workflow** (Supervisor completion verification -> Manager completion review -> Admin final closure): **not built.** Today a Driver's *Complete* moves the trip straight to COMPLETED, and the Supervisor and Manager review it in the detail panel / completion report. Adding the three review stages needs new trip statuses, transitions, migrations, mobile screens and tests; it was left out rather than done half-way. 
* **User activity and audit history**: there is no system-wide audit-log model. The Activity page shows what is recorded (accounts and last login, driver updates, notification deliveries); each trip's approval history is in the trip detail panel.
* **"Reject" as a separate terminal decision**: the existing workflow has *return for correction* (reject) and *cancel*. The pages offer both.
* **Route** is origin, destination and distance (the trip model has no route/waypoint field).
* **Mechanical readiness** in the Supervisor verification is checked through the existing driver/vehicle/documents checks and the mobile inspection screens; there is no separate "mechanic review" record type.
* Trip **execution actions are mobile-only** by design; the web shows them.
* The pages were verified through HTTP/API tests and a live curl session test, **not in a real browser** (none available in the build environment): please open each page once and report visual problems.
* Charts and Bootstrap come from a CDN.

## 8. Deployment additions
`python manage.py collectstatic --noinput` (the dashboard CSS/JS are static files; serve `STATIC_ROOT` with nginx or WhiteNoise), HTTPS, `SECURE_COOKIES` default on when `DEBUG=False`, `CSRF_TRUSTED_ORIGINS=https://your-host`, `ALLOWED_HOSTS`. Everything else: `docs/DEPLOYMENT.md`.
