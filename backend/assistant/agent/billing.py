from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from assistant.budget import reserve_daily_call
from assistant.models import AgentCall, AiCall
from assistant.service import cost
from .policy import AgentError


def reserve(run,configuration,policy,messages):
    from .snapshots import encoded
    estimate=Decimal(0)
    prices=configuration.get('price_per_million',{})
    with transaction.atomic():
        day=timezone.localdate()
        if run.mode=='live' and reserve_daily_call(configuration['daily_call_cap']) is None:
            raise AgentError('daily_call_cap')
        if run.mode=='live':
            # Shared day-row update above serializes live reservations before checking budgets.
            estimate=(Decimal(configuration.get('budget_input_bytes',len(encoded(messages)))+2048)*Decimal(str(prices['input_cache_miss']))+
                      Decimal(policy['max_output_tokens'])*Decimal(str(prices['output'])))/1000000
            old_calls=list(AiCall.objects.filter(day=day))
            if any(c.estimated_cost_usd is None for c in old_calls):raise AgentError('existing_cost_unknown')
            run_spent=sum((c.estimated_cost_usd if c.estimated_cost_usd is not None else c.reserved_cost_usd) for c in run.calls.all())
            daily_spent=sum((c.estimated_cost_usd if c.estimated_cost_usd is not None else c.reserved_cost_usd) for c in AgentCall.objects.filter(day=day,mode='live'))
            daily_spent+=sum(c.estimated_cost_usd for c in old_calls)
            if run_spent+estimate>Decimal(str(policy['run_cost_cap_usd'])) or daily_spent+estimate>Decimal(str(policy['daily_cost_cap_usd'])):
                raise AgentError('cost_cap')
        return AgentCall.objects.create(run=run,index=run.model_requests+1,mode=run.mode,day=day,
                    model_name=configuration.get('model','OFFLINE_FIXTURE'),reserved_cost_usd=estimate,prices=prices)


def finish(call,result,elapsed,error=''):
    from assistant.client import usage_fields
    call.usage=usage_fields(result.get('usage')) if result else {}
    call.estimated_cost_usd=cost(call.usage,call.prices) if call.mode=='live' else None
    call.latency_ms=elapsed;call.error_code=error
    call.status='failed' if error else 'succeeded'
    call.finished_at=timezone.now();call.save()
