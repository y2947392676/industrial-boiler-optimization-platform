"""Fixed offline troubleshooting route. Evidence is real; routing is scripted."""
import re
from .fake_client import tool_message


def reply(request, records, lang, index):
    question = request['question']
    errors_only = bool(re.search(r'近期.*错误|错误摘要|recent.*error|error summary|недавн.*ошиб|сводк.*ошиб', question, re.I))
    diagnose = bool(re.search(r'为什么.*预测.*(没|不).*更新|当前系统状态|后台服务状态|why.*forecast.*not.*updat|current system status|background service status|почему.*прогноз.*не обнов|текущее состояние систем|состояние фоновых служб', question, re.I))
    if not (errors_only or diagnose):
        return None
    status = next((r for r in records if 'services' in r['data']), None)
    errors = next((r for r in records if 'records' in r['data'] and 'empty_means' in r['data']), None)
    if errors_only and not errors:
        return tool_message('get_error_summary', {'hours': 24, 'limit': 5}, index)
    if diagnose:
        event = next((r for r in records if 'event' in r['data']), None)
        if not status:
            if request.get('event') and not event:
                return tool_message('get_event_evidence', {'event': request['event'], 'language': lang}, index)
            return tool_message('get_system_status', {'point_id': event['data']['point']['id']} if event else {}, index)
        points = status['data']['points']
        point = points[0] if points else None
        if point and point['forecast_tasks'] and not any('tasks' in r['data'] for r in records):
            return tool_message('get_forecast_status', {'task_id': point['forecast_tasks'][0]['task_id']}, index)
        if point and point['latest']['sample_index'] is not None and not any('observations' in r['data'] for r in records):
            return tool_message('get_measurements', {'point_id': point['point']['id'],
                'start_index': max(0, point['latest']['sample_index'] - 4), 'count': 5}, index)
        if not errors:
            return tool_message('get_error_summary', {'point_id': point['point']['id'], 'hours': 24, 'limit': 5} if point else {'hours': 24, 'limit': 5}, index)
    def p(zh, en, ru):
        return {'zh': zh, 'en': en, 'ru': ru}[lang]
    answer = {'summary': p('以下是本次查询到的运行记录。', 'These are the runtime records returned by this query.',
                          'Ниже приведены записи состояния из текущего запроса.'),
              'observations': [], 'possible_causes': [], 'checks': [],
              'limitations': [p('离线路由脚本读取实际隔离记录；只覆盖返回范围，服务心跳不代表设备健康，错误记录不证明当前原因。',
                  'An offline routing script reads actual isolated records. Coverage is limited; heartbeats do not establish equipment health and error records do not prove a current cause.',
                  'Автономный сценарий читает реальные изолированные записи. Охват ограничен; сигналы служб не доказывают исправность оборудования, а ошибки не устанавливают текущую причину.'),
                  p('公开历史回放或仿真可能包含人工合成故障，仍需人工核查。',
                    'Public historical replay or simulation may contain artificial faults and requires human review.',
                    'Историческое воспроизведение или моделирование может содержать искусственные неисправности; нужна проверка человеком.')], 'pending_actions': []}
    def observe(text, record, path):
        answer['observations'].append({'text': text, 'citations': [{'step': record['evidence_step'], 'path': 'data.' + path}]})
    if status:
        labels = {'monitor': p('预测监测', 'Forecast monitor', 'Мониторинг прогноза'),
                  'trainer': p('模型训练', 'Model trainer', 'Обучение моделей'),
                  'calculation': p('计算服务', 'Calculation service', 'Расчётная служба')}
        for name, label in labels.items():
            state = status['data']['services'][name]['status']
            text = p('近期心跳可用。', 'A recent heartbeat is available.', 'Доступен свежий сигнал службы.') if state == 'ready' else p(
                '近期心跳报告异常。', 'A recent heartbeat reports degradation.', 'Свежий сигнал сообщает о проблеме.') if state == 'degraded' else p(
                '无法确认有效心跳，尚不能断定进程已停止。', 'A valid heartbeat could not be established; the process is not proven stopped.', 'Свежесть сигнала не установлена; остановка процесса не доказана.')
            observe(label + ': ' + text, status, f'services.{name}.status')
        service_observations=answer['observations']
        answer['observations']=[]
        if status['data']['points']:
            point = status['data']['points'][0]
            fresh = point['latest']['freshness']
            fresh_text={
                'no_data':p('尚无数据','no data','данных нет'),
                'paused':p('来源已暂停','source paused','источник приостановлен'),
                'historical':p('公开历史记录','public historical records','открытые исторические записи'),
                'simulated':p('仿真记录','simulation records','записи моделирования'),
                'replay_finished':p('历史回放已结束','historical replay finished','историческое воспроизведение завершено'),
                'replaying':p('历史回放正在接收数据','historical replay receiving data','принимаются данные воспроизведения'),
                'replay_paused':p('历史回放暂无新接收数据','no recent replay receipts','новых данных воспроизведения нет'),
                'unknown_time':p('采集时间不明确','observation time unknown','время измерения неизвестно'),
                'clock_skew':p('采集时钟需要核对','observation clock needs review','нужна проверка часов измерения'),
                'fresh':p('采集时间在本次检查窗口内','observation time within the query window','время измерения в окне проверки'),
                'stale':p('采集时间超过本次检查窗口','observation time outside the query window','время измерения вне окна проверки'),
            }.get(fresh,p('状态未知','unknown','неизвестно'))
            observe(p('所查测点的数据状态：','Data status for the queried point: ','Состояние данных выбранной точки: ') + fresh_text + '.', status, 'points[0].latest.freshness')
            if point['forecast_tasks']:
                task = point['forecast_tasks'][0]
                observe(p('该预测任务已开启。', 'The forecast task is enabled.', 'Задача прогноза включена.') if task['enabled'] else p(
                    '该预测任务处于暂停状态。', 'The forecast task is paused.', 'Задача прогноза приостановлена.'), status, 'points[0].forecast_tasks[0].enabled')
                observe(p('记录中存在模型关联，仍需核对配置。', 'A model link is recorded; its configuration still needs review.', 'Связь с моделью записана; настройку ещё нужно проверить.') if task['model_id'] else p(
                    '该任务暂无模型关联。', 'This task has no model link.', 'У задачи нет связанной модели.'), status, 'points[0].forecast_tasks[0].model_id')
            else:
                observe(p('该测点尚无预测任务。', 'The point has no forecast task.', 'У точки нет задачи прогнозирования.'), status, 'points[0].forecast_task_count')
        answer['observations'].append({'text': ' '.join(item['text'] for item in service_observations),
            'citations': [citation for item in service_observations for citation in item['citations']]})
    if errors:
        rows = errors['data']['records']
        if not rows:
            observe(p('所查范围暂无匹配错误记录，不代表服务正常。', 'No matching error records were returned; this does not establish healthy services.', 'В выбранном диапазоне нет записей ошибок; это не доказывает нормальную работу служб.'), errors, 'empty_means')
        else:
            description = rows[0]['description']
            observe(p('近期记录中的错误类别为 ', 'A recent recorded error category is ', 'Категория недавней записи ошибки: ') + description + '.', errors, 'records[0].description')
    if diagnose and status and not status['data']['points']:
        answer['checks'] = [p('没有可定位的测点，请提供测点或关联事件。', 'No point was located; provide a point or related event.', 'Точка не найдена; укажите точку или связанное событие.')]
    return tool_message('finish', answer, index)
