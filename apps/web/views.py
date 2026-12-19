"""Server-rendered shell of the Admin and Manager dashboards.

Pages are Django templates; the data is loaded by JavaScript from the EXISTING REST API (same permissions, same
validation, same business rules), using the login session + CSRF token. No business logic is duplicated here.
"""
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from apps.accounts.models import User
from apps.core.constants import Role

from .auth import WEB_ROLES
from .modules import AREAS, build_modules

logger = logging.getLogger("vetri.security")

MAX_FAILURES = 5
LOCK_SECONDS = 600
SESSION_SECONDS = 8 * 60 * 60
AREA_OF_ROLE = {Role.ADMIN: "admin", Role.MANAGER: "manager"}
ROLE_OF_AREA = {v: k for k, v in AREA_OF_ROLE.items()}
MOBILE_ONLY = "Supervisor and Driver accounts sign in through the mobile app, not the web dashboard."


def _client_ip(request):
    return request.META.get("REMOTE_ADDR", "")


def _lock_key(request, identifier):
    return f"web-login:{_client_ip(request)}:{identifier.lower()[:150]}"


def _resolve_username(identifier):
    if "@" in identifier:
        match = User.objects.filter(email__iexact=identifier).first()
        if match:
            return match.get_username()
    return identifier


def _failure_reason(identifier, password):
    """Why a web sign-in failed, for the SERVER LOG only. The browser always gets the same generic message, so this
    cannot be used to find out which accounts exist. It never includes the password."""
    if not identifier or not password:
        return "empty_field"
    account = User.objects.filter(username=_resolve_username(identifier)).first()
    if account is None:
        return "no_such_user"
    if not account.is_active:
        return "inactive_account"
    if not account.has_usable_password():
        return "unusable_password_hash"
    return "password_mismatch"


def root(request):
    return redirect("web:home" if request.user.is_authenticated else "web:login")


@method_decorator([never_cache, csrf_protect], name="dispatch")
class LoginView(View):
    template = "web/login.html"

    def get(self, request):
        if request.user.is_authenticated and request.user.role in WEB_ROLES:
            return redirect("web:home")
        return render(request, self.template, {"next": request.GET.get("next", "")})

    def post(self, request):
        identifier = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        nxt = request.POST.get("next", "")
        ctx = {"next": nxt, "username": identifier}
        key = _lock_key(request, identifier)
        if cache.get(key, 0) >= MAX_FAILURES:
            ctx["error"] = "Too many failed attempts. Try again in a few minutes."
            return render(request, self.template, ctx, status=429)
        user = authenticate(request, username=_resolve_username(identifier), password=password) if identifier and password else None
        if user is None:
            cache.set(key, cache.get(key, 0) + 1, LOCK_SECONDS)
            logger.warning("Failed web login identifier=%r reason=%s ip=%s",
                           identifier[:150], _failure_reason(identifier, password), _client_ip(request))
            ctx["error"] = "Incorrect username/email or password, or the account is not active."
            return render(request, self.template, ctx, status=400)
        if user.role not in WEB_ROLES:
            # Correct password, wrong channel: say so, but never create a session.
            ctx["error"] = MOBILE_ONLY
            return render(request, self.template, ctx, status=403)
        cache.delete(key)
        login(request, user)  # rotates the session key, records last_login
        request.session.set_expiry(SESSION_SECONDS)
        if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(nxt)
        return redirect("web:home")


@never_cache
def logout_view(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("web:login")


@never_cache
def home(request):
    if not request.user.is_authenticated:
        return redirect(f"{settings.LOGIN_URL}?next={request.path}")
    area = AREA_OF_ROLE.get(request.user.role)
    if area is None:
        logout(request)
        return redirect("web:login")
    return redirect("web:dashboard", area=area)


@never_cache
def page(request, area, module):
    if not request.user.is_authenticated:
        return redirect(f"{settings.LOGIN_URL}?next={request.path}")
    if request.user.role not in WEB_ROLES:
        logout(request)
        return redirect("web:login")
    if area not in AREAS:
        raise Http404
    if ROLE_OF_AREA[area] != request.user.role:
        return render(request, "web/forbidden.html", {"own_area": AREA_OF_ROLE[request.user.role]}, status=403)
    modules = build_modules(area)
    if module != "dashboard" and module not in modules:
        raise Http404
    current = modules.get(module)
    return render(request, "web/module.html", {
        "area": area, "area_title": AREAS[area], "module_key": module, "module": current,
        "menu": [m for m in modules.values()], "is_dashboard": module == "dashboard",
        "role": request.user.role,
    })
