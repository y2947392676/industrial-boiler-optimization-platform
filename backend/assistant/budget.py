"""Common daily admission counter; callers create their own ledger in the same transaction."""
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .models import AssistantDay


def reserve_daily_call(limit):
    with transaction.atomic():
        day=timezone.localdate()
        row,_=AssistantDay.objects.get_or_create(day=day)
        changed=AssistantDay.objects.filter(pk=row.pk,calls__lt=limit).update(calls=F('calls')+1)
        return day if changed else None
