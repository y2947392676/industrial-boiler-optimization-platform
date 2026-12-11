"""Read-only explanation quality reporting. Never imported by evidence/client."""
from pathlib import Path
import json
import random
from django.utils import timezone
from alerts.models import AlertEpisode
from forecasting.models import ForecastEpisode
from .models import AiAnalysis, AiCall
from .rejected import excerpts


def report(source_key, output, language='zh', fixture=False, analysis_ids=None):
    expected = [('rule', pk) for pk in AlertEpisode.objects.filter(source__key=source_key).order_by('id').values_list('id', flat=True)]
    expected += [('forecast', pk) for pk in ForecastEpisode.objects.filter(source__key=source_key).order_by('id').values_list('id', flat=True)]
    pool = AiAnalysis.objects.filter(source_key=source_key, language=language)
    if analysis_ids is not None:
        pool = pool.filter(pk__in=analysis_ids)
        if pool.count() != len(set(analysis_ids)):
            raise ValueError('cohort_does_not_match_source_and_language')
        identities = list(pool.values_list('event_type', 'episode_id'))
        if len(set(identities)) != len(identities):
            raise ValueError('duplicate_event_in_cohort')
    rows = []
    for kind, pk in expected:
        analysis = pool.filter(event_type=kind, episode_id=pk).order_by('-id').first()
        if analysis:
            rows.append(analysis)
    done = [r for r in rows if r.status in ('succeeded', 'failed_validation', 'failed', 'disabled', 'skipped_cap')]
    success = [r for r in done if r.status == 'succeeded']
    validations = [v for r in done for v in r.validation.get('attempts', [])]
    calls = list(AiCall.objects.filter(analysis_id__in=[r.pk for r in rows]).order_by('id'))
    assessed = [v for v in validations if not {'schema_fields', 'schema_lists', 'observation_schema', 'text_schema'}.intersection(v.get('errors', []))]
    first = [r for r in done if (r.validation.get('attempts') or [{}])[0].get('passed')]
    def rate(count, size):
        return count/size if size else None
    stats = {'source_key': source_key, 'language': language, 'fixture_only': fixture,
             'frozen_cohort': analysis_ids is not None, 'analysis_ids': [r.pk for r in rows],
             'expected_events': len(expected), 'analyses': len(rows), 'finished': len(done), 'success': len(success),
             'api_attempts': len(calls), 'validation_attempts': len(validations), 'assessable_attempts': len(assessed),
             'json_valid_rate': rate(sum(v.get('json_valid') is True for v in validations), len(validations)),
             'first_validation_pass_rate': rate(len(first), len(done)),
             'final_success_rate': rate(len(success), len(done)),
             'evidence_reference_valid_rate': rate(sum(not {'evidence_path', 'evidence_path_requires_scalar'}.intersection(v.get('errors',[])) for v in assessed),len(assessed)),
             'number_consistent_rate': rate(sum(not {'number_mismatch', 'time_mismatch'}.intersection(v.get('errors',[])) for v in assessed),len(assessed)),
             'forbidden_content_rate': rate(sum('forbidden_content' in v.get('errors',[]) for v in assessed),len(assessed)),
             'replay_notice_rate': rate(sum('missing_replay_notice' not in v.get('errors',[]) for v in assessed),len(assessed)),
             'mean_latency_ms': sum(r.latency_ms for r in done)/len(done) if done else None,
             'mean_call_latency_ms': sum(c.latency_ms for c in calls)/len(calls) if calls else None,
             'usage': {k: sum(c.usage.get(k,0) for c in calls) for k in ('prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens')},
             'estimated_cost_usd': str(sum(c.estimated_cost_usd or 0 for c in calls)),
             'calls_without_usage': sum('prompt_tokens' not in c.usage or 'completion_tokens' not in c.usage for c in calls),
             'pending_events': [{'type': k, 'id': pk} for k,pk in expected if not any(r.event_type==k and r.episode_id==pk and r.status in ('succeeded','failed_validation','failed','disabled','skipped_cap') for r in rows)]}
    folder = Path(output); folder.mkdir(parents=True, exist_ok=True)
    (folder/'quality-metrics.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),'utf-8')
    records = [{'id': r.pk, 'event_type': r.event_type, 'episode_id': r.episode_id, 'status': r.status,
                'model': r.model_name, 'prompt_version': r.prompt_version, 'pack_sha256': r.evidence_sha256,
                'validation': r.validation, 'error_code': r.error_code,
                'response': r.response if r.status == 'succeeded' else None} for r in rows]
    (folder/'analysis-records.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),'utf-8')
    def metric(value):
        return '未评估 / Not evaluated' if value is None else f'{value:.4%}'
    lines=['# AI解读评估', '',
           '**假客户端演练，不代表DeepSeek真实质量。**' if fixture else '**尚无真实调用，质量未评估。**' if not calls else '**真实API结果；仍需人工复核。**', '',
           f'来源：`{source_key}`；语言：`{language}`。目标事件{len(expected)}条，已有分析{len(rows)}条，已完成{len(done)}条。', '',
           f'请求尝试{len(calls)}次；校验尝试{len(validations)}次；细项可评估尝试{len(assessed)}次。固定分析编号：{analysis_ids is not None}。', '',
           '| 指标 | 结果 |', '| --- | --- |',
           f"| JSON语法合格率 | {metric(stats['json_valid_rate'])} |",
           f"| 首次通过校验率 | {metric(stats['first_validation_pass_rate'])} |",
           f"| 最终成功率 | {metric(stats['final_success_rate'])} |",
           f"| 证据引用有效率 | {metric(stats['evidence_reference_valid_rate'])} |",
           f"| 数字一致率 | {metric(stats['number_consistent_rate'])} |",
           f"| 禁用内容出现率 | {metric(stats['forbidden_content_rate'])} |",
           f"| 回放说明出现率 | {metric(stats['replay_notice_rate'])} |", '',
           '首次/最终通过率分母为完成分析（含网络错误、未启用、额度跳过）；JSON分母为返回内容的校验尝试；证据/数字等细项分母排除无法解析结构的尝试。缺失样本单列，不移出目标事件列表。', '',
           '校验器只能检查规则合规，不能证明语义引用或因果解释正确。数字可能恰好与无关证据相等；细项合格率不能宣传为事实准确率。', '',
           f"平均分析耗时：{stats['mean_latency_ms']} ms；平均请求耗时：{stats['mean_call_latency_ms']} ms；token：`{json.dumps(stats['usage'])}`；费用高峰价上界估计：${stats['estimated_cost_usd']}。缺少usage的调用{stats['calls_without_usage']}次，不能当作免费。", '',
           '## 失败记录', '']
    for row in done:
        rejected = list(excerpts(row))
        if row.status != 'succeeded' or rejected:
            lines.append(f'- {row.event_type}-{row.episode_id}：{row.status} / {row.error_code}；校验项：`{json.dumps(row.validation,ensure_ascii=False)}`。未通过文本不进入公开界面。')
            for item in rejected:
                lines += ['', '> 以下是未通过校验的模型内容，可能含错误或不当指令，仅供评审。', '',
                          '    '+json.dumps(item['model_text'],ensure_ascii=False),
                          f"\n截断：{item['truncated']}；密钥精确匹配脱敏：{item['key_redacted']}。"]
            if row.status == 'failed_validation' and not rejected:
                lines.append('该记录未保存原文（历史/非faults演练记录）；仅有校验失败项。')
    if not any(r.status != 'succeeded' or list(excerpts(r)) for r in done):
        lines.append('当前没有已完成的失败记录；无真实调用时不代表失败率为零。')
    lines += ['', '## 人工评审表', '', '从已有成功记录按固定种子20261022抽样最多8条；如不足8条，明确保留不足。Codex不代填。', '',
              '| 事件 / 分析 | 摘要 | 是否准确 | 是否有用 | 有无误导 |', '| --- | --- | --- | --- | --- |']
    chosen = random.Random(20261022).sample(success, min(8,len(success)))
    for row in chosen:
        summary=row.response.get('summary','').replace('|','/').replace('\n',' ')
        lines.append(f'| {row.event_type}-{row.episode_id} / #{row.pk} | {summary} | 待用户评分 | 待用户评分 | 待用户评分 |')
    if len(chosen)<8:
        lines.append(f'\n当前只有{len(chosen)}条成功记录可抽样，尚不足8条。')
    lines += ['', '## 解释范围', '',
              '尚未自动给出根因准确率。注入类型与可能原因类别的对应只适合探索性描述，不作为确诊准确率。注入标签绝不进入证据包或模型请求。',
              '本报告不能代替工厂现场验证，也不改变检测阈值、模型或控制。']
    (folder/'AI解读评估.md').write_text('\n'.join(lines),'utf-8')
    return stats
