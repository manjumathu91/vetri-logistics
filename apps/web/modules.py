"""Declarative description of every dashboard page: which existing API endpoint it uses, its columns, filters,
create/edit form and row actions. The browser asks the API; the API decides what each role may do.

The two menus are different on purpose (Admin: system administration; Manager: logistics operations). Hiding a
button is only convenience: every request is checked again by the API's own permissions."""
from collections import OrderedDict

from apps.core.constants import Role
from apps.documents.models import Document
from apps.drivers.models import DriverProfile
from apps.mechanical.models import MechanicalExpense, MechanicalIssue
from apps.sos.models import SOSAlert
from apps.trips.constants import TripStatus
from apps.vehicles.models import Vehicle

AREAS = {"admin": "Admin", "manager": "Manager"}
API = "/api/v1/"


def ch(choices):
    return [{"value": v, "label": l} for v, l in choices]


def F(name, label, type="text", required=False, **kw):
    return {"name": name, "label": label, "type": type, "required": required, **kw}


def C(key, label, type="text"):
    return {"key": key, "label": label, "type": type}


def lookup(endpoint, label, params=""):
    return {"endpoint": API + endpoint, "label": label, "params": params}


def act(label, url, style="primary", when=None, confirm=None, prompt=None, method="POST"):
    return {"label": label, "url": API + url, "style": style, "when": when or {}, "confirm": confirm, "prompt": prompt,
            "method": method}


REASON = {"field": "reason", "label": "Reason (at least 5 characters)", "required": True}
REMARKS = {"field": "remarks", "label": "Remarks (optional)", "required": False}


def _users(role=None, title="Users", icon="people", can_create=True, role_choices=None, fixed_role=None):
    form = [
        F("username", "Username", required=True, create_only=True),
        F("email", "Email", "email", required=True),
        F("first_name", "First name"), F("last_name", "Last name"),
        F("phone", "Phone (Indian mobile for Driver/Supervisor)", "tel"),
    ]
    if fixed_role:
        form.append(F("role", "Role", "hidden", value=fixed_role))
    else:
        form.append(F("role", "Access level (base role)", "select", False, choices=ch(role_choices),
                      help="Used when no custom role is chosen. A custom role overrides it."))
    form.append(F("custom_role", "Custom role (optional)", "select", False,
                  lookup=lookup("roles/", "name", "is_active=true&page_size=100"),
                  help="Roles added under Roles. The user gets the access of the role's base role."))
    form.append(F("password", "Password", "password", required=True, create_only=True))
    form.append(F("is_active", "Active", "checkbox", edit_only=True))
    return {
        "title": title, "icon": icon, "kind": "crud", "endpoint": API + "users/",
        "params": {"role": fixed_role} if fixed_role else {},
        "columns": [C("username", "Username"), C("full_name", "Name"), C("phone", "Phone"), C("email", "Email"),
                    C("role", "Access", "badge"), C("custom_role_name", "Custom role"), C("is_active", "Active", "bool"), C("last_login", "Last login", "datetime")],
        "search": True,
        "filters": ([] if fixed_role else [{"name": "role", "label": "Role", "choices": ch(role_choices)}])
        + [{"name": "is_active", "label": "Status", "choices": ch([("true", "Active"), ("false", "Inactive")])}],
        "form": form, "can_create": can_create, "can_edit": True, "can_delete": True,
        "delete_label": "Deactivate", "delete_confirm": "Deactivate this account? The user will be signed out and can no longer log in.",
        "actions": [act("Reset password", "users/{id}/reset-password/", "warning",
                        prompt={"field": "new_password", "label": "New password", "required": True, "type": "password"},
                        confirm="Reset this user's password? They must log in again.")],
    }


def _roles():
    return {
        "title": "Roles", "icon": "person-badge", "kind": "crud", "endpoint": API + "roles/", "params": {},
        "columns": [C("name", "Role name"), C("base_role", "Access level", "badge"), C("description", "Description"),
                    C("user_count", "Users"), C("is_active", "Active", "bool")],
        "search": True, "filters": [{"name": "base_role", "label": "Access level", "choices": ch(Role.choices)}],
        "form": [F("name", "Role name (e.g. Accountant)", required=True),
                 F("base_role", "Access level (gets the permissions of)", "select", True, choices=ch(Role.choices)),
                 F("description", "Description"), F("is_active", "Active", "checkbox", edit_only=True)],
        "can_create": True, "can_edit": True, "can_delete": True,
        "delete_label": "Remove", "delete_confirm": "Remove this role? If people hold it, it is switched off instead of deleted.",
    }


def _drivers(can_delete=True):
    return {
        "title": "Drivers", "icon": "person-badge", "kind": "crud", "endpoint": API + "drivers/", "params": {},
        "columns": [C("employee_code", "Code"), C("user.full_name", "Name"), C("user.phone", "Phone"),
                    C("license_number", "Licence"), C("license_type", "Type"), C("license_expiry", "Licence expiry", "date"),
                    C("status", "Status", "badge")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(DriverProfile.Status.choices)}],
        "form": [
            F("new_user.username", "Login username", required=True, create_only=True),
            F("new_user.email", "Email", "email", True, create_only=True),
            F("new_user.first_name", "First name", create_only=True), F("new_user.last_name", "Last name", create_only=True),
            F("new_user.phone", "Phone (login number)", "tel", create_only=True),
            F("new_user.password", "Password", "password", True, create_only=True),
            F("employee_code", "Employee code", required=True),
            F("license_number", "Licence number", required=True),
            F("license_type", "Licence type", "select", True, choices=ch(DriverProfile._meta.get_field("license_type").choices)),
            F("license_expiry", "Licence expiry", "date", True),
            F("date_of_birth", "Date of birth", "date"), F("joining_date", "Joining date", "date"),
            F("address", "Address"), F("city", "City"), F("blood_group", "Blood group"),
            F("emergency_contact_name", "Emergency contact name", required=True),
            F("emergency_contact_relationship", "Relationship to driver", required=True),
            F("emergency_contact_phone", "Emergency phone", "tel", True),
            F("emergency_contact_alt_phone", "Alternate phone (optional)", "tel"),
            F("status", "Status", "select", choices=ch(DriverProfile.Status.choices), edit_only=True),
        ],
        "can_create": True, "can_edit": True, "can_delete": can_delete, "delete_label": "Deactivate",
        "delete_confirm": "Deactivate this driver? Drivers with active trips cannot be deactivated.", "actions": [],
    }


def _vehicles():
    return {
        "title": "Vehicles", "icon": "truck", "kind": "crud", "endpoint": API + "vehicles/", "params": {},
        "columns": [C("registration_number", "Registration"), C("vehicle_type", "Type"), C("make", "Make"),
                    C("model", "Model"), C("current_odometer_km", "Odometer (km)"), C("insurance_expiry", "Insurance", "date"),
                    C("fitness_expiry", "FC", "date"), C("permit_expiry", "Permit", "date"), C("status", "Status", "badge")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(Vehicle.Status.choices)}],
        "form": [
            F("registration_number", "Registration number", required=True),
            F("vehicle_type", "Vehicle type", "select", True, choices=ch(Vehicle.VehicleType.choices)),
            F("make", "Make"), F("model", "Model"), F("year_of_manufacture", "Year", "number"),
            F("capacity_tons", "Capacity (tons)", "number", step="0.01"),
            F("fuel_type", "Fuel", "select", choices=ch(Vehicle.FuelType.choices)),
            F("chassis_number", "Chassis number"), F("engine_number", "Engine number"),
            F("current_odometer_km", "Odometer (km)", "number"),
            F("status", "Status", "select", choices=ch(Vehicle.Status.choices)),
            F("insurance_expiry", "Insurance expiry", "date"), F("fitness_expiry", "FC (fitness) expiry", "date"),
            F("permit_expiry", "Permit expiry", "date"), F("pollution_expiry", "Pollution expiry", "date"),
        ],
        "can_create": True, "can_edit": True, "can_delete": True, "delete_label": "Deactivate",
        "delete_confirm": "Deactivate this vehicle? It cannot be assigned to new trips.", "actions": [],
    }


def _mechanics():
    return {
        "title": "Mechanics", "icon": "wrench-adjustable", "kind": "crud", "endpoint": API + "mechanics/", "params": {},
        "columns": [C("name", "Name"), C("shop_name", "Shop"), C("phone", "Phone"), C("city", "City"),
                    C("specialization", "Specialization"), C("is_active", "Active", "bool")],
        "search": True, "filters": [{"name": "is_active", "label": "Status", "choices": ch([("true", "Active"), ("false", "Inactive")])}],
        "form": [F("name", "Name", required=True), F("phone", "Phone", "tel", True), F("alternate_phone", "Alternate phone", "tel"),
                 F("shop_name", "Shop name"), F("address", "Address"), F("city", "City"),
                 F("specialization", "Specialization"), F("notes", "Notes", "textarea"),
                 F("is_active", "Active", "checkbox", edit_only=True)],
        "can_create": True, "can_edit": True, "can_delete": True, "delete_label": "Deactivate",
        "delete_confirm": "Deactivate this mechanic?", "actions": [],
    }


def _trips(area):
    manager = area == "manager"
    actions = [
        act("Assign supervisor", "trips/{id}/assign-supervisor/", "secondary",
            when={"status": ["CREATED", "ASSIGNED_TO_SUPERVISOR", "MANAGER_CORRECTION", "ADMIN_REJECTED"]} if manager else {"never": True},
            prompt={"field": "supervisor", "label": "Supervisor", "required": True, "type": "select",
                    "lookup": lookup("users/", "full_name", "role=SUPERVISOR&is_active=true&page_size=100")}),
    ]
    if manager:
        actions += [
            act("Approve", "trips/{id}/manager-approve/", "success", when={"status": ["SUBMITTED_TO_MANAGER"]},
                confirm="Approve this trip and send it to the Admin for final approval?", prompt=REMARKS),
            act("Request correction", "trips/{id}/manager-request-correction/", "warning", when={"status": ["SUBMITTED_TO_MANAGER"]},
                confirm="Send this trip back to the Supervisor for correction?", prompt=REASON),
            act("Reject trip", "trips/{id}/manager-reject/", "danger", when={"status": ["SUBMITTED_TO_MANAGER"]},
                confirm="Reject this trip? A rejection is final; use Request correction to let the Supervisor fix it.", prompt=REASON),
            act("Approve completion", "trips/{id}/manager-approve-completion/", "success", when={"status": ["COMPLETION_SUBMITTED"]},
                confirm="Approve the completion review and send it to the Admin for closure?", prompt=REMARKS),
            act("Return completion", "trips/{id}/manager-return-completion/", "warning", when={"status": ["COMPLETION_SUBMITTED"]},
                confirm="Send the completion back to the Supervisor?", prompt=REASON),
        ]
    else:
        actions += [
            act("Final approve", "trips/{id}/admin-approve/", "success", when={"status": ["MANAGER_APPROVED"]},
                confirm="Give final approval? The Driver will be notified and can start the trip.", prompt=REMARKS),
            act("Return for correction", "trips/{id}/admin-reject/", "warning", when={"status": ["MANAGER_APPROVED"]},
                confirm="Send this trip back to the Supervisor for correction?", prompt=REASON),
            act("Close trip", "trips/{id}/admin-close/", "success", when={"status": ["COMPLETION_APPROVED"]},
                confirm="Close this trip? Closure is final.", prompt=REMARKS),
            act("Return completion", "trips/{id}/admin-return-completion/", "warning", when={"status": ["COMPLETION_APPROVED"]},
                confirm="Send the completion back to the Supervisor?", prompt=REASON),
        ]
    actions.append(act("Cancel trip", "trips/{id}/cancel/", "danger",
                       when={"status": ["CREATED", "ASSIGNED_TO_SUPERVISOR", "SUBMITTED_TO_MANAGER", "MANAGER_APPROVED",
                                        "MANAGER_REJECTED", "MANAGER_CORRECTION", "ADMIN_REJECTED", "ADMIN_APPROVED"]},
                       confirm="Cancel this trip? This cannot be undone.", prompt=REASON))
    return {
        "title": "Trips", "icon": "signpost-split", "kind": "crud", "detail": "trip", "endpoint": API + "trips/", "params": {},
        "columns": [C("trip_no", "Trip"), C("origin", "From"), C("destination", "To"), C("scheduled_start", "Scheduled", "datetime"),
                    C("supervisor_name", "Supervisor"), C("driver_name", "Driver"), C("vehicle_registration", "Vehicle"),
                    C("status", "Status", "status")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(TripStatus.choices)},
                    {"name": "pending_my_action", "label": "Needs my action", "choices": ch([("true", "Only mine")])}],
        "form": [
            F("origin", "Source", required=True), F("destination", "Destination", required=True),
            F("scheduled_start", "Scheduled start", "datetime-local", True), F("scheduled_end", "Scheduled end", "datetime-local"),
            F("distance_km", "Distance / route (km)", "number"),
            F("cargo_description", "Cargo details", "textarea", True), F("cargo_weight_tons", "Cargo weight (tons)", "number", step="0.01"),
            F("customer_name", "Customer"), F("customer_phone", "Customer phone", "tel"),
            F("vehicle", "Vehicle", "select", True, lookup=lookup("vehicles/", "registration_number", "status=ACTIVE&page_size=100")),
            F("supervisor", "Assign to Supervisor", "select", False,
              lookup=lookup("users/", "full_name", "role=SUPERVISOR&is_active=true&page_size=100"), create_only=True),
            F("remarks", "Remarks", "textarea"),
        ],
        "can_create": manager, "can_edit": manager, "can_delete": False, "actions": actions,
    }


def _documents():
    return {
        "title": "Documents", "icon": "file-earmark-check", "kind": "crud", "endpoint": API + "documents/", "params": {},
        "multipart": True,
        "columns": [C("document_type", "Type"), C("owner_type", "Owner"), C("driver_name", "Driver"),
                    C("vehicle_registration", "Vehicle"), C("document_number", "Number"), C("expiry_date", "Expiry", "date"),
                    C("is_verified", "Verified", "bool")],
        "search": True,
        "filters": [{"name": "document_type", "label": "Type", "choices": ch(Document._meta.get_field("document_type").choices)},
                    {"name": "is_verified", "label": "Verification", "choices": ch([("true", "Verified"), ("false", "Unverified")])}],
        "form": [
            F("driver", "Driver", "select", lookup=lookup("drivers/", "employee_code", "page_size=100"), create_only=True),
            F("vehicle", "Vehicle", "select", lookup=lookup("vehicles/", "registration_number", "page_size=100"), create_only=True),
            F("document_type", "Document type", "select", True, choices=ch(Document._meta.get_field("document_type").choices)),
            F("document_number", "Document number"), F("issue_date", "Issue date", "date"), F("expiry_date", "Expiry date", "date"),
            F("notes", "Notes"), F("file", "File (PDF/JPG/PNG)", "file"),
        ],
        "can_create": True, "can_edit": True, "can_delete": True, "delete_label": "Delete",
        "delete_confirm": "Delete this document?",
        "actions": [act("Verify", "documents/{id}/verify/", "success", when={"is_verified": [False]}, prompt=REMARKS,
                        confirm="Mark this document as verified?")],
        "download": "documents/{id}/download/",
    }


def _issues():
    return {
        "title": "Mechanical issues", "icon": "tools", "kind": "crud", "endpoint": API + "mechanical-issues/", "params": {},
        "columns": [C("trip_no", "Trip"), C("vehicle_registration", "Vehicle"), C("category", "Category"), C("severity", "Severity", "badge"),
                    C("description", "Description"), C("location_text", "Location"), C("status", "Status", "badge"),
                    C("created_at", "Reported", "datetime")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(MechanicalIssue.Status.choices)},
                    {"name": "category", "label": "Category", "choices": ch(MechanicalIssue.Category.choices)}],
        "form": [], "can_create": False, "can_edit": False, "can_delete": False,
        "actions": [act("Mark resolved", "mechanical-issues/{id}/resolve/", "success",
                        when={"status": ["REPORTED", "UNDER_REPAIR"]}, prompt=REMARKS, confirm="Mark this issue as resolved?")],
    }


def _expenses(can_decide):
    actions = []
    if can_decide:
        actions = [act("Approve", "mechanical-expenses/{current_expense_id}/approve/", "success", when={"expense_stage": ["SUBMITTED_TO_MANAGER"], "expense_status": ["PENDING"]},
                       prompt=REMARKS, confirm="Approve this expense?"),
                   act("Reject", "mechanical-expenses/{current_expense_id}/reject/", "danger", when={"expense_stage": ["SUBMITTED_TO_MANAGER"], "expense_status": ["PENDING"]},
                       prompt=REASON, confirm="Reject this expense?")]
    return {
        "title": "Mechanical expenses", "icon": "cash-coin", "kind": "crud", "endpoint": API + "mechanical-expenses/", "params": {},
        "columns": [C("trip_no", "Trip"), C("issue_category", "Category"), C("repair_details", "Repair"), C("amount", "Amount (₹)"),
                    C("expense_date", "Date", "date"), C("stage", "Stage", "badge"), C("status", "Status", "badge")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(MechanicalExpense.Status.choices)},
                    {"name": "stage", "label": "Stage", "choices": ch(MechanicalExpense.Stage.choices)}],
        "form": [], "can_create": False, "can_edit": False, "can_delete": False, "actions": [
            {**a, "url": a["url"].replace("{current_expense_id}", "{id}"),
             "when": {"stage": ["SUBMITTED_TO_MANAGER"], "status": ["PENDING"]}} for a in actions],
        "read_only_note": None if can_decide else "Expense decisions are made by the Manager. The Admin has read-only access.",
    }


def _sos():
    return {
        "title": "SOS alerts", "icon": "exclamation-octagon", "kind": "crud", "endpoint": API + "sos/", "params": {},
        "columns": [C("category_display", "Category"), C("trip_no", "Trip"), C("raised_by_name", "Driver"), C("location_text", "Location"),
                    C("contact_phone", "Contact"), C("status", "Status", "badge"), C("raised_at", "Raised", "datetime")],
        "search": True,
        "filters": [{"name": "status", "label": "Status", "choices": ch(SOSAlert.Status.choices)}],
        "form": [], "can_create": False, "can_edit": False, "can_delete": False,
        "actions": [act("Acknowledge", "sos/{id}/acknowledge/", "warning", when={"status": ["OPEN"]}, prompt={"field": "note", "label": "Note", "required": False}),
                    act("Resolve", "sos/{id}/resolve/", "success", when={"status": ["OPEN", "ACKNOWLEDGED"]},
                        prompt={"field": "resolution_summary", "label": "Resolution summary", "required": True}, confirm="Mark this SOS as resolved?")],
    }


def _notifications():
    return {
        "title": "Notifications", "icon": "bell", "kind": "crud", "endpoint": API + "notifications/", "params": {},
        "columns": [C("title", "Title"), C("body", "Message"), C("priority", "Priority", "badge"), C("is_read", "Read", "bool"),
                    C("created_at", "Received", "datetime")],
        "search": True, "filters": [{"name": "is_read", "label": "Read", "choices": ch([("true", "Read"), ("false", "Unread")])}],
        "form": [], "can_create": False, "can_edit": False, "can_delete": True, "delete_label": "Delete",
        "delete_confirm": "Delete this notification?",
        "actions": [act("Mark read", "notifications/{id}/read/", "secondary", when={"is_read": [False]})],
        "toolbar": [act("Mark all read", "notifications/read-all/", "secondary", confirm="Mark every notification as read?")],
    }


def _deliveries():
    return {
        "title": "Notification delivery", "icon": "send-check", "kind": "crud", "endpoint": API + "notification-deliveries/", "params": {},
        "columns": [C("title", "Notification"), C("recipient_username", "Recipient"), C("channel", "Channel"),
                    C("status", "Status", "badge"), C("attempts", "Attempts"), C("error", "Error"), C("created_at", "Created", "datetime")],
        "search": True, "filters": [{"name": "status", "label": "Status", "choices": ch([("PENDING", "Pending"), ("SENT", "Sent"), ("FAILED", "Failed")])}],
        "form": [], "can_create": False, "can_edit": False, "can_delete": False,
        "actions": [act("Retry", "notification-deliveries/{id}/retry/", "warning", when={"status": ["FAILED"]}, confirm="Retry this delivery?")],
    }


def _inspections():
    return {
        "title": "Vehicle inspections", "icon": "clipboard-check", "kind": "crud", "endpoint": API + "inspections/", "params": {},
        "columns": [C("vehicle_registration", "Vehicle"), C("inspected_on", "Date", "date"), C("engine", "Engine"), C("tyres", "Tyres"),
                    C("brakes", "Brakes"), C("lights", "Lights"), C("general", "General"), C("status", "Result", "badge"),
                    C("inspector_name", "Inspector")],
        "search": True, "filters": [], "form": [], "can_create": False, "can_edit": False, "can_delete": False, "actions": [],
    }


def _reports():
    return {"title": "Reports & analytics", "icon": "graph-up", "kind": "reports", "reports": [
        {"key": "trips", "label": "Trips summary", "url": API + "reports/trips-summary/"},
        {"key": "expenses", "label": "Expenses summary", "url": API + "reports/expenses-summary/"},
        {"key": "sos", "label": "SOS summary", "url": API + "reports/sos-summary/"},
        {"key": "drivers", "label": "Driver performance", "url": API + "reports/driver-performance/"},
        {"key": "vehicles", "label": "Vehicle performance", "url": API + "reports/vehicle-performance/"},
    ]}


def _dashboard():
    return {"title": "Dashboard", "icon": "speedometer2", "kind": "dashboard"}


def build_modules(area):
    m = OrderedDict()
    m["dashboard"] = _dashboard()
    if area == "admin":
        m["users"] = _users(title="Users", role_choices=Role.choices)
        m["roles"] = _roles()
        m["drivers"] = _drivers()
        m["supervisors"] = _users(title="Supervisors", icon="person-gear", fixed_role=Role.SUPERVISOR)
        m["vehicles"] = _vehicles()
        m["mechanics"] = _mechanics()
        m["trips"] = _trips("admin")
        m["documents"] = _documents()
        m["issues"] = _issues()
        m["expenses"] = _expenses(can_decide=False)
        m["inspections"] = _inspections()
        m["sos"] = _sos()
        m["notifications"] = _notifications()
        m["reports"] = _reports()
        m["system"] = {"title": "System monitoring", "icon": "activity", "kind": "system"}
        m["activity"] = {"title": "Activity & audit", "icon": "clock-history", "kind": "activity"}
        m["deliveries"] = _deliveries()
    else:
        m["drivers"] = _drivers(can_delete=True)
        m["supervisors"] = _users(title="Supervisors", icon="person-gear", fixed_role=Role.SUPERVISOR)
        m["vehicles"] = _vehicles()
        m["trips"] = _trips("manager")
        m["documents"] = _documents()
        m["issues"] = _issues()
        m["expenses"] = _expenses(can_decide=True)
        m["inspections"] = _inspections()
        m["sos"] = _sos()
        m["notifications"] = _notifications()
        m["reports"] = _reports()
    m["profile"] = {"title": "My profile", "icon": "person-circle", "kind": "profile"}
    for key, mod in m.items():
        mod["key"] = key
    return m
