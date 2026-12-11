import logging
import time
import uuid
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.cache import patch_vary_headers
from django.urls import resolve, Resolver404

LOG = logging.getLogger("operations.http")
ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"}


class LocalCorsMiddleware:
    """Allow the separate local preview frontend; never use as production policy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = HttpResponse(status=204) if request.method == "OPTIONS" else self.get_response(request)
        origin = request.headers.get("Origin", "")
        if origin in ORIGINS:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Credentials"] = "true"
            patch_vary_headers(response, ["Origin"])
            response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken, Idempotency-Key"
        response["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' http://127.0.0.1:8000 http://localhost:8000; worker-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
        return response


class AccessPolicyMiddleware:
    """Anonymous reads remain available; expensive or writing APIs need a role."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from operations.permissions import role_for
        started = time.monotonic()
        request.request_id = uuid.uuid4().hex
        unsafe = request.method not in ("GET", "HEAD", "OPTIONS", "TRACE")
        # This single machine endpoint verifies its own source-scoped Bearer
        # token. Session cookies never authorize it; other APIs retain CSRF.
        machine_ingest = False
        if request.method == "POST" and request.path_info.startswith("/api/industrial/ingest/"):
            try:
                machine_ingest = resolve(request.path_info).url_name == "industrial-ingest"
            except Resolver404:
                pass
        auth_paths = {"/api/ops/setup/", "/api/ops/login/", "/api/ops/logout/", "/api/ops/register/", "/api/ops/desktop-login/"}
        # Task 03 grants logged-in viewers this one feedback action. All other
        # writes retain the existing operator/admin boundary and CSRF checks.
        viewer_feedback = False
        if request.method == 'POST' and request.path_info.startswith('/api/assistant/analyses/'):
            try:
                viewer_feedback = resolve(request.path_info).url_name == 'assistant-feedback' and role_for(request.user) == 'viewer'
            except Resolver404:
                pass
        # Every signed-in account, viewers included, may change its own password (2026-11-24); CSRF still applies.
        own_password = request.method == "POST" and request.path_info == "/api/ops/password/" and role_for(request.user) is not None
        protected = request.path.startswith("/api/") and request.path not in auth_paths and unsafe and not machine_ingest and not own_password
        response = None
        if protected:
            role = role_for(request.user)
            if role is None:
                response = JsonResponse({"error": "authentication_required"}, status=401)
            elif role not in ("operator", "admin") and not viewer_feedback:
                response = JsonResponse({"error": "permission_denied"}, status=403)
        if response is None and unsafe and request.path.startswith("/api/") and not machine_ingest:
            # Enforce even if a historical API callback used csrf_exempt.
            response = CsrfViewMiddleware(self.get_response).process_view(request, lambda r: None, (), {})
        if response is None:
            response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        if request.path.startswith("/api/"):
            response["Cache-Control"] = "no-store"
        LOG.info("request", extra={"request_id": request.request_id, "path": request.path, "method": request.method, "status": response.status_code, "duration_ms": round((time.monotonic()-started)*1000, 2)})
        return response
