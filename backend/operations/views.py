import ipaddress
import json
import math
import time
from datetime import timedelta
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError, OperationalError, connection
from django.db.models import F
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from .audit import record_event
from .client_address import client_address, is_loopback
from .models import AccountGuard, AuditEvent, LoginAttempt, RegistrationAttempt
from .permissions import role_for, require_roles

User = get_user_model()


def payload(request):
    try:
        value = json.loads(request.body or b"{}")
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeDecodeError):
        raise ValidationError("Invalid JSON object.", code="invalid_json")


def error(reason, status=400):
    return JsonResponse({"error": reason}, status=status)


def form_error(exc):
    """Return validator codes, never rendered messages or submitted values."""
    if hasattr(exc, "error_dict"):
        fields = {field: list(dict.fromkeys(item.code or "invalid" for item in errors))
                  for field, errors in exc.error_dict.items()}
        return JsonResponse({"error": "validation_error", "field_errors": fields}, status=400)
    return error(exc.error_list[0].code or "validation_error")


def normalized_username(value):
    return User.normalize_username(value.strip()).strip()


def snapshot(request):
    role = role_for(request.user)
    return {"user": {"id": request.user.pk, "username": request.user.username, "role": role} if role else None,
            "csrf_token": get_token(request), "setup_required": not User.objects.exists()}


def set_role(user, role):
    if role not in ("admin", "operator", "viewer"):
        raise ValidationError("Invalid role.", code="invalid_role")
    user.is_superuser = role == "admin"
    user.is_staff = role in ("admin", "operator")
    user.save()
    groups = [Group.objects.get_or_create(name=value)[0] for value in ("admin", "operator", "viewer")]
    user.groups.remove(*groups)
    user.groups.add(next(group for group in groups if group.name == role))


def create_user(data, role):
    username, password = data.get("username", ""), data.get("password", "")
    errors = {}
    if not isinstance(username, str):
        errors["username"] = [ValidationError("Invalid username.", code="invalid")]
        username = ""
    else:
        username = normalized_username(username)
        if not username:
            errors["username"] = [ValidationError("Username is required.", code="required")]
    if not isinstance(password, str):
        errors["password"] = [ValidationError("Invalid password.", code="invalid")]
    elif not password:
        errors["password"] = [ValidationError("Password is required.", code="required")]
    elif len(password) > 512:
        errors["password"] = [ValidationError("Password is too long.", code="max_length")]
    user = User(username=username)
    if "username" not in errors:
        try:
            user.full_clean(exclude=["password"], validate_unique=False)
        except ValidationError as exc:
            errors.update(exc.error_dict)
        # SQLite's iexact is ASCII-only. Preserve existing spelling while also
        # preventing Unicode case variants from creating ambiguous new names.
        if "username" not in errors and any(normalized_username(existing).casefold() == username.casefold()
                                             for existing in User.objects.values_list("username", flat=True)):
            errors["username"] = [ValidationError("Username already exists.", code="username_exists")]
    if "password" not in errors:
        try:
            validate_password(password, user)
        except ValidationError as exc:
            errors["password"] = exc.error_list
    if errors:
        raise ValidationError(errors)
    user.set_password(password)
    user.save()
    set_role(user, role)
    return user


def lock_accounts():
    AccountGuard.objects.select_for_update().get_or_create(pk=1)
    AccountGuard.objects.filter(pk=1).update(revision=F("revision")+1)


ADDRESS_FAILURES = 10
ACCOUNT_FAILURES = 20


def reserve_login_attempt(address, username, recent):
    # Concurrent first use can deadlock while creating the singleton. Retry the
    # whole rolled-back reservation, never an authentication/password attempt.
    # Two budgets per 15 minutes (2026-11-24): 10 failures per computer, and 20 failures per account from
    # other computers together, so guessing one account from many addresses is limited too. Attempts made on
    # this computer itself (loopback) neither count towards nor are blocked by the account budget, so the
    # administrator at the platform PC can always sign in while someone elsewhere is locking the account.
    for retry in range(4):
        try:
            with transaction.atomic():
                lock_accounts()
                if LoginAttempt.objects.filter(address=address, success=False, created_at__gte=recent).count() >= ADDRESS_FAILURES:
                    return None
                if not is_loopback(address):
                    remote = LoginAttempt.objects.filter(username__iexact=username, success=False, created_at__gte=recent)
                    if sum(1 for value in remote.values_list("address", flat=True) if not is_loopback(value)) >= ACCOUNT_FAILURES:
                        return None
                return LoginAttempt.objects.create(address=address, username=username, success=False)
        except OperationalError as exc:
            transient=exc.args and exc.args[0] in (1205,1213) or 'locked' in str(exc).lower()
            if not transient or retry==3:raise
            time.sleep(.01*(retry+1))


@require_http_methods(["GET"])
def session(request):
    return JsonResponse(snapshot(request))


@require_http_methods(["POST"])
def setup(request):
    try:
        # Through a trusted reverse proxy REMOTE_ADDR is the proxy; the real client must be this computer.
        if not ipaddress.ip_address(client_address(request)).is_loopback:
            return error("setup_loopback_only", 403)
    except ValueError:
        return error("setup_loopback_only", 403)
    try:
        with transaction.atomic():
            lock_accounts()
            if User.objects.exists():
                return error("setup_already_completed", 409)
            user = create_user(payload(request), "admin")
            record_event(user, "account.bootstrap", str(user.pk))
        login(request, user)
        return JsonResponse(snapshot(request), status=201)
    except ValidationError as exc:
        return form_error(exc)
    except IntegrityError:
        return form_error(ValidationError({"username": ValidationError("Username already exists.", code="username_exists")}))


@require_http_methods(["POST"])
def register(request):
    if request.user.is_authenticated:
        return error("already_authenticated", 409)
    address = client_address(request)
    with transaction.atomic():
        # All account creation paths acquire this database write lock before
        # checking names. The rate-limit check and attempt reservation use the
        # same transaction, including across separate WSGI processes.
        lock_accounts()
        if not User.objects.exists():
            return error("setup_required", 409)
        cutoff = timezone.now() - timedelta(minutes=15)
        attempts = RegistrationAttempt.objects.filter(address=address, created_at__gte=cutoff)
        if attempts.count() >= 5:
            oldest = attempts.order_by("created_at", "id").first()
            seconds = max(1, math.ceil((oldest.created_at + timedelta(minutes=15) - timezone.now()).total_seconds()))
            response = JsonResponse({"error": "registration_throttled", "retry_after_seconds": seconds}, status=429)
            response["Retry-After"] = str(seconds)
            return response
        attempt = RegistrationAttempt.objects.create(address=address)
        try:
            # The nested savepoint rolls back partial account/group/audit
            # writes without erasing the failed registration's attempt budget.
            with transaction.atomic():
                data = payload(request)
                if set(data) - {"username", "password"}:
                    return error("unknown_fields")
                user = create_user(data, "viewer")
                record_event(user, "account.register", str(user.pk), {"username": user.username, "role": "viewer"})
        except ValidationError as exc:
            return form_error(exc)
        except IntegrityError:
            return form_error(ValidationError({"username": ValidationError("Username already exists.", code="username_exists")}))
        attempt.success = True
        attempt.save(update_fields=["success"])
    login(request, user)
    return JsonResponse(snapshot(request), status=201)


@require_http_methods(["POST"])
def sign_in(request):
    try:
        data = payload(request)
    except ValidationError:
        return error("invalid_json")
    username, password = data.get("username"), data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return error("invalid_credentials", 401)
    username = normalized_username(username)
    if not username or len(username) > 150 or len(password) > 512:
        return error("invalid_credentials", 401)
    address = client_address(request)
    recent = timezone.now()-timedelta(minutes=15)
    # Reserve before password hashing; pending attempts count toward the budget.
    try:
        attempt = reserve_login_attempt(address, username, recent)
    except OperationalError:
        response=error('database_busy',503)
        response['Retry-After']='1'
        return response
    if attempt is None:
        return error('login_throttled',429)
    user = authenticate(request, username=username, password=password)
    if user is not None:
        LoginAttempt.objects.filter(pk=attempt.pk).update(success=True)
    if user is None:
        record_event(None, "auth.login_failed", details={"username": username, "address": address})
        return error("invalid_credentials", 401)
    login(request, user)
    record_event(user, "auth.login")
    return JsonResponse(snapshot(request))


@require_http_methods(["POST"])
def sign_out(request):
    if request.user.is_authenticated:
        record_event(request.user, "auth.logout")
    logout(request)
    return JsonResponse(snapshot(request))


@require_http_methods(["GET", "POST"])
@require_roles("admin")
def accounts(request):
    if request.method == "GET":
        return JsonResponse({"users": [{"id": u.pk, "username": u.username, "role": "admin" if u.is_superuser else "operator" if u.is_staff else "viewer", "is_active": u.is_active} for u in User.objects.order_by("id")]})
    try:
        with transaction.atomic():
            lock_accounts()
            data = payload(request)
            user = create_user(data, data.get("role", "viewer"))
            record_event(request.user, "account.create", str(user.pk), {"username": user.username, "role": role_for(user)})
        return JsonResponse({"id": user.pk, "username": user.username, "role": role_for(user)}, status=201)
    except ValidationError as exc:
        return form_error(exc)
    except IntegrityError:
        return form_error(ValidationError({"username": ValidationError("Username already exists.", code="username_exists")}))


@require_http_methods(["POST"])
@require_roles("admin")
def account_update(request, user_id):
    try:
        data = payload(request)
        with transaction.atomic():
            lock_accounts()
            try:
                user = User.objects.get(pk=user_id)
            except User.DoesNotExist:
                return error("account_not_found", 404)
            old_role = "admin" if user.is_superuser else "operator" if user.is_staff else "viewer"
            role, active = data.get("role", old_role), data.get("is_active", user.is_active)
            if type(active) is not bool or role not in ("viewer", "operator", "admin"):
                return error("invalid_account_update")
            if user.is_active and user.is_superuser and (not active or role != "admin") and User.objects.filter(is_active=True, is_superuser=True).count() <= 1:
                return error("last_admin_required", 409)
            user.is_active = active
            set_role(user, role)
            record_event(request.user, "account.update", str(user.pk), {"username": user.username, "role": role, "is_active": active})
        return JsonResponse({"id": user.pk, "username": user.username, "role": role, "is_active": active})
    except ValidationError:
        return error("invalid_json")


@require_http_methods(["GET"])
@require_roles("admin")
def audit(request):
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        return error("invalid_page")
    rows = AuditEvent.objects.all()
    total = rows.count()
    return JsonResponse({"page": page, "page_size": 50, "total": total, "has_next": page*50 < total, "events": [{"id": row.pk, "created_at": row.created_at.isoformat(), "actor": row.username, "username": row.username, "action": row.action, "target": row.target, "details": row.details} for row in rows[(page-1)*50:page*50]]})


@require_http_methods(["GET"])
def health(request):
    from .backup import last_backup_status
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        database = {"status": "ready", "engine": connection.vendor}
    except Exception:
        database = {"status": "unavailable", "engine": connection.vendor}
    try:
        from jobs.runtime import health_snapshot
        worker = health_snapshot()
    except Exception:
        worker = {"status": "unavailable", "heartbeat_at": None, "worker_pid": None, "queue": {}}
    from alerts.runtime import monitor_snapshot
    monitor = monitor_snapshot()
    from forecasting.runtime import trainer_snapshot
    trainer = trainer_snapshot()
    from assistant.runtime import assistant_snapshot
    assistant = assistant_snapshot()
    state = "ready" if database["status"] == "ready" and worker.get("status") in ("ready", "running", "healthy", "idle") and monitor["status"] == "ready" and trainer["status"] in ("ready", "running") else "degraded"
    if assistant['status'] not in ('ready', 'disabled'):
        state = 'degraded'
    return JsonResponse({"application": "boiler-intelligence", "status": state, "web": {"status": "ready", "server": "local-wsgi"}, "database": database, "worker": worker, "alerts": monitor, "trainer": trainer, "assistant": assistant, "queue": worker.get("queue", {}), "last_backup": last_backup_status()})


@require_http_methods(["POST"])
@require_roles("admin")
def backup(request):
    from .backup import create_backup
    try:
        result = create_backup()
    except (ValueError, OSError) as exc:
        # MySQL tool failures are controlled codes; no stderr/SQL/credentials.
        return error(str(exc) if isinstance(exc, ValueError) else "backup_io_failed", 503)
    record_event(request.user, "backup.create", result["filename"], {"sha256": result["sha256"]})
    return JsonResponse(result, status=201)


@require_http_methods(["POST"])
@require_roles("admin")
def verify_backup(request):
    from .backup import verify_selected_backup
    try:
        data = payload(request)
        if set(data) - {"filename"}:
            return error("unknown_backup_verification_fields")
        result = verify_selected_backup(data.get("filename"))
        record_event(request.user, "backup.verify", result["filename"], {"sha256": result["sha256"], "checked_at": result["checked_at"]})
        return JsonResponse(result)
    except (ValidationError, ValueError) as exc:
        return error(str(exc), 400)
    except (OSError, KeyError):
        return error("backup_not_found_or_unreadable", 400)


@require_http_methods(["POST"])
def change_password(request):
    """Any signed-in account changes its own password (2026-11-24). The current password is checked under the
    same sign-in budgets, so a left-open session cannot be used to guess it; other sessions of the account end."""
    user = request.user
    if role_for(user) is None:
        return error("authentication_required", 401)
    try:
        data = payload(request)
    except ValidationError:
        return error("invalid_json")
    if set(data) - {"current_password", "new_password"}:
        return error("unknown_fields")
    current, new = data.get("current_password"), data.get("new_password")
    if not isinstance(current, str) or not isinstance(new, str) or not current or len(current) > 512:
        return form_error(ValidationError({"current_password": ValidationError("Required.", code="required")}))
    address = client_address(request)
    try:
        attempt = reserve_login_attempt(address, user.username, timezone.now() - timedelta(minutes=15))
    except OperationalError:
        response = error("database_busy", 503)
        response["Retry-After"] = "1"
        return response
    if attempt is None:
        return error("login_throttled", 429)
    if not user.check_password(current):
        record_event(user, "account.password_change_failed", str(user.pk), {"address": address})
        return form_error(ValidationError({"current_password": ValidationError("Incorrect.", code="invalid_current_password")}))
    LoginAttempt.objects.filter(pk=attempt.pk).update(success=True)
    try:
        _set_new_password(user, new)
    except ValidationError as exc:
        return form_error(ValidationError({"new_password": exc.error_list}))
    update_session_auth_hash(request, user)
    record_event(user, "account.password_change", str(user.pk))
    return JsonResponse(snapshot(request))


def _set_new_password(user, new):
    if not new:
        raise ValidationError("Password is required.", code="required")
    if len(new) > 512:
        raise ValidationError("Password is too long.", code="max_length")
    validate_password(new, user)
    user.set_password(new)
    user.save(update_fields=["password"])


@require_http_methods(["POST"])
@require_roles("admin")
def reset_password(request, user_id):
    """An administrator sets a new password for an account (2026-11-24); that account's sessions end."""
    try:
        data = payload(request)
    except ValidationError:
        return error("invalid_json")
    if set(data) != {"password"} or not isinstance(data["password"], str):
        return error("unknown_fields")
    with transaction.atomic():
        lock_accounts()
        user = User.objects.filter(pk=user_id).first()
        if user is None:
            return error("account_not_found", 404)
        try:
            _set_new_password(user, data["password"])
        except ValidationError as exc:
            return form_error(ValidationError({"password": exc.error_list}))
        record_event(request.user, "account.password_reset", str(user.pk), {"username": user.username})
    if user.pk == request.user.pk:
        update_session_auth_hash(request, user)
    return JsonResponse({"id": user.pk, "username": user.username})


def csrf_failure(request, reason=""):
    return error("csrf_failed", 403)
