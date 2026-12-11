"""Shared bounded list contract. Dates describe local calendar days, inclusively."""
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from django.utils import timezone

SCENARIOS = {"steady", "surge", "derating"}
JOB_STATUSES = {"queued", "running", "succeeded", "failed", "cancelled", "interrupted", "timed_out", "active"}


@dataclass(frozen=True)
class ListOptions:
    page: int
    page_size: int
    date_from: date | None
    date_to: date | None
    scenario: str | None
    status: str | None = None
    kind: str | None = None


def parse_options(params, *, jobs=False):
    allowed = {"page", "page_size", "date_from", "date_to", "scenario"}
    if jobs:
        allowed |= {"status", "kind"}
    if set(params) - allowed:
        raise ValueError("unknown list query parameters")
    if any(len(params.getlist(key)) != 1 for key in params):
        raise ValueError("list query parameters must not be repeated")

    def integer(key, default, maximum=None):
        raw = params.get(key, str(default))
        if not re.fullmatch(r"[1-9][0-9]{0,11}", raw):
            raise ValueError(f"{key} must be a positive integer")
        value = int(raw)
        if maximum is not None and value > maximum:
            raise ValueError(f"{key} must be at most {maximum}")
        return value

    def calendar(key):
        raw = params.get(key)
        if raw in (None, ""):
            return None
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
            raise ValueError(f"{key} must use YYYY-MM-DD")
        try:
            value = date.fromisoformat(raw)
            if value in (date.min, date.max):
                raise ValueError()
            return value
        except ValueError:
            raise ValueError(f"{key} is not a supported calendar date")

    def choice(key, choices):
        value = params.get(key) or None
        if value is not None and value not in choices:
            raise ValueError(f"invalid {key}")
        return value

    start, end = calendar("date_from"), calendar("date_to")
    if start and end and start > end:
        raise ValueError("date_from must not be after date_to")
    return ListOptions(integer("page", 1), integer("page_size", 20, 100), start, end,
                       choice("scenario", SCENARIOS), choice("status", JOB_STATUSES) if jobs else None,
                       choice("kind", {"simulation", "optimization"}) if jobs else None)


def filtered(queryset, options):
    zone = timezone.get_default_timezone()
    if options.date_from:
        queryset = queryset.filter(created_at__gte=timezone.make_aware(datetime.combine(options.date_from, time.min), zone))
    if options.date_to:
        after = options.date_to + timedelta(days=1)
        queryset = queryset.filter(created_at__lt=timezone.make_aware(datetime.combine(after, time.min), zone))
    if options.scenario:
        queryset = queryset.filter(configuration__scenario=options.scenario)
    if options.status == "active":
        queryset = queryset.filter(status__in=["queued", "running"])
    elif options.status:
        queryset = queryset.filter(status=options.status)
    if options.kind:
        queryset = queryset.filter(kind=options.kind)
    return queryset


def paginate(queryset, options):
    total = queryset.count()
    total_pages = max(1, (total + options.page_size - 1) // options.page_size)
    page = min(options.page, total_pages)
    start = (page - 1) * options.page_size
    rows = queryset.order_by("-created_at", "-id")[start:start + options.page_size]
    return rows, {"page": page, "page_size": options.page_size, "total": total, "total_pages": total_pages,
                  "has_next": page < total_pages, "has_previous": page > 1}
