"""Read-only site mode for the System page (2026-11-08). The mode itself comes from .local/site.json."""
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods


@require_http_methods(["GET"])
def site_mode(request):
    site = getattr(settings, "SITE", {})
    return JsonResponse({"factory_mode": bool(site.get("factory_mode")), "https": bool(site.get("https")),
                         "lan_access": bool(site.get("lan_hosts")), "public_link_allowed": not site.get("factory_mode")})
