from django.conf import settings
from django.db import models


class AiAnalysis(models.Model):
    event_type = models.CharField(max_length=12)
    episode_id = models.PositiveBigIntegerField(default=0)
    source_key = models.CharField(max_length=80, blank=True)
    language = models.CharField(max_length=2, default='zh')
    trigger = models.CharField(max_length=12, default='manual')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=24, default='queued', db_index=True)
    # Nullable unique key also works on MySQL, where conditional constraints do not.
    auto_key = models.CharField(max_length=128, null=True, blank=True, unique=True)
    model_name = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=40, default='event-explain-v1')
    pack_version = models.PositiveSmallIntegerField(default=1)
    evidence_pack = models.JSONField(default=dict)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    response = models.JSONField(default=dict)
    validation = models.JSONField(default=dict)
    attempts = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    usage = models.JSONField(default=dict)
    estimated_cost_usd = models.DecimalField(max_digits=16, decimal_places=10, null=True)
    error_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=['event_type', 'episode_id', 'language'], name='ai_event_language')]


class AiFeedback(models.Model):
    analysis = models.ForeignKey(AiAnalysis, on_delete=models.PROTECT, related_name='feedback')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    rating = models.CharField(max_length=12)
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AssistantCursor(models.Model):
    last_rule_episode_id = models.PositiveBigIntegerField(default=0)
    last_forecast_episode_id = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class AssistantDay(models.Model):
    day = models.DateField(unique=True)
    calls = models.PositiveIntegerField(default=0)


class AiCall(models.Model):
    analysis = models.ForeignKey(AiAnalysis, on_delete=models.PROTECT, related_name='calls')
    day = models.DateField(db_index=True)
    model_name = models.CharField(max_length=100)
    status = models.CharField(max_length=24, default='reserved')
    error_code = models.CharField(max_length=40, blank=True)
    usage = models.JSONField(default=dict)
    estimated_cost_usd = models.DecimalField(max_digits=16, decimal_places=10, null=True)
    prices = models.JSONField(default=dict)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)


class AgentConversation(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    language = models.CharField(max_length=2, default='zh')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class AgentRun(models.Model):
    conversation = models.ForeignKey(AgentConversation, on_delete=models.PROTECT, related_name='runs')
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    parent_run = models.ForeignKey('self', null=True, on_delete=models.PROTECT)
    request_key = models.CharField(max_length=100)
    payload_sha256 = models.CharField(max_length=64)
    language = models.CharField(max_length=2, default='zh')
    message = models.TextField()
    event_context = models.CharField(max_length=24, blank=True)
    mode = models.CharField(max_length=8, default='live')
    status = models.CharField(max_length=24, default='queued', db_index=True)
    cancel_requested = models.BooleanField(default=False)
    messages = models.JSONField(default=list)
    final_answer = models.JSONField(default=dict)
    validation = models.JSONField(default=dict)
    model_requests = models.PositiveIntegerField(default=0)
    tool_calls = models.PositiveIntegerField(default=0)
    invalid_answers = models.PositiveIntegerField(default=0)
    repeat_count = models.PositiveIntegerField(default=0)
    last_tool_sha256 = models.CharField(max_length=64, blank=True)
    usage = models.JSONField(default=dict)
    estimated_cost_usd = models.DecimalField(max_digits=16, decimal_places=10, null=True)
    error_code = models.CharField(max_length=64, blank=True)
    prompt_version = models.CharField(max_length=40, default='operator-agent-v1')
    toolset_version = models.CharField(max_length=40, default='operator-tools-v1')
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner','request_key'], name='agent_owner_request_unique')]


class AgentStep(models.Model):
    run = models.ForeignKey(AgentRun, on_delete=models.PROTECT, related_name='steps')
    index = models.PositiveIntegerField()
    kind = models.CharField(max_length=12)
    tool_call_id = models.CharField(max_length=100, blank=True)
    tool_name = models.CharField(max_length=80, blank=True)
    arguments = models.JSONField(default=dict)
    status = models.CharField(max_length=24, default='succeeded')
    error_code = models.CharField(max_length=64, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['run','index'], name='agent_step_index_unique')]
        ordering = ['index']


class AgentEvidence(models.Model):
    step = models.OneToOneField(AgentStep, on_delete=models.PROTECT, related_name='evidence')
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class AgentCall(models.Model):
    run = models.ForeignKey(AgentRun, on_delete=models.PROTECT, related_name='calls')
    index = models.PositiveIntegerField()
    mode = models.CharField(max_length=8)
    day = models.DateField(db_index=True)
    model_name = models.CharField(max_length=100)
    status = models.CharField(max_length=24, default='reserved')
    usage = models.JSONField(default=dict)
    reserved_cost_usd = models.DecimalField(max_digits=16, decimal_places=10, default=0)
    estimated_cost_usd = models.DecimalField(max_digits=16, decimal_places=10, null=True)
    prices = models.JSONField(default=dict)
    error_code = models.CharField(max_length=64, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['run','index'], name='agent_call_index_unique')]


class AgentAction(models.Model):
    run = models.ForeignKey(AgentRun, on_delete=models.PROTECT, related_name='actions')
    tool = models.CharField(max_length=80)
    arguments = models.JSONField()
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, default='pending')
    expires_at = models.DateTimeField()
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    decided_at = models.DateTimeField(null=True)
    job = models.OneToOneField('jobs.Job', null=True, on_delete=models.PROTECT)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
