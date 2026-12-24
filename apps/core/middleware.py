from django.conf import settings


class ApiNoStoreMiddleware:
    """API responses (JSON and downloaded files) contain private data: forbid browsers and proxies from
    caching them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/"):
            response["Cache-Control"] = "no-store"
            response["Pragma"] = "no-cache"
        return response


class ContentSecurityPolicyMiddleware:
    """CSP for the web dashboard. Django admin and the Swagger UI are left alone (they have their own assets)."""

    POLICY = (
        "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; img-src 'self' data: blob:; "
        "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith(("/" + settings.ADMIN_URL.lstrip("/"), "/api/v1/docs/")):
            response.setdefault("Content-Security-Policy", self.POLICY)
        return response
