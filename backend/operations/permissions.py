from functools import wraps
from django.http import JsonResponse


def role_for(user):
    if not user or not user.is_authenticated or not user.is_active:
        return None
    if user.is_superuser:
        return "admin"
    if user.is_staff or user.groups.filter(name="operator").exists():
        return "operator"
    return "viewer"


def require_roles(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            role = role_for(request.user)
            if role is None:
                return JsonResponse({"error": "authentication_required"}, status=401)
            if role not in roles:
                return JsonResponse({"error": "permission_denied"}, status=403)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
