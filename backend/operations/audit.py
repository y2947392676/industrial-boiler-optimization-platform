from .models import AuditEvent

REDACT = ("password", "secret", "token", "cookie", "authorization")


def sanitized(value, depth=0):
    if depth > 6:
        return "[truncated]"
    if isinstance(value, dict):
        return {str(k)[:100]: "[redacted]" if any(x in str(k).lower() for x in REDACT) else sanitized(v, depth+1) for k, v in list(value.items())[:80]}
    if isinstance(value, (list, tuple)):
        return [sanitized(v, depth+1) for v in value[:80]]
    if isinstance(value, str):
        return value[:2000]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)[:2000]


def record_event(user, action, target="", details=None):
    actor = user if user is not None and getattr(user, "is_authenticated", False) else None
    return AuditEvent.objects.create(user=actor, username=actor.username if actor else "", action=str(action)[:100], target=str(target)[:200], details=sanitized(details or {}))
