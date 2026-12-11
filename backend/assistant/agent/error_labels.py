"""Reviewed operator descriptions; never translate arbitrary stored error text."""
ERROR_TEXT = {
    'insufficient_data': ('可用训练数据不足', 'Not enough training data', 'Недостаточно данных для обучения'),
    'insufficient_contiguous_data': ('连续有效训练数据不足', 'Not enough consecutive valid training data', 'Недостаточно последовательных корректных данных для обучения'),
    'configuration_changed': ('训练期间配置已变更', 'Configuration changed during training', 'Настройки изменились во время обучения'),
    'nonfinite_prediction': ('预测结果包含无效数值', 'Prediction contains invalid numeric values', 'Прогноз содержит недопустимые числовые значения'),
    'training_failed': ('模型训练失败', 'Model training failed', 'Ошибка обучения модели'),
    'trainer_restarted': ('训练服务重启导致任务中断', 'Training was interrupted by a service restart', 'Обучение прервано перезапуском службы'),
    'calculation_failed': ('本地计算失败', 'Local calculation failed', 'Ошибка локального расчёта'),
    'worker_error': ('计算服务发生错误', 'Calculation service reported an error', 'Служба расчётов сообщила об ошибке'),
    'worker_restarted': ('计算服务重启导致任务中断', 'Calculation was interrupted by a service restart', 'Расчёт прерван перезапуском службы'),
    'worker_stopped': ('计算服务停止导致任务中断', 'Calculation was interrupted when the service stopped', 'Расчёт прерван остановкой службы'),
    'hard_timeout': ('计算超过允许时限', 'Calculation exceeded its time limit', 'Расчёт превысил допустимое время'),
    'inference_error': ('预测计算失败', 'Forecast calculation failed', 'Ошибка вычисления прогноза'),
    'data_gap': ('预测所需数据存在缺口', 'Forecast input contains gaps', 'В исходных данных прогноза есть пропуски'),
    'data_stale': ('预测数据尚未及时更新', 'Forecast data has not been updated recently', 'Данные прогноза давно не обновлялись'),
    'clock_skew': ('数据时间与系统时钟不一致', 'Data timestamps disagree with the system clock', 'Время данных не согласуется с системными часами'),
    'no_data': ('尚无可用预测数据', 'No forecast data is available', 'Нет доступных данных для прогноза'),
    'awaiting_model': ('正在等待可用模型', 'Waiting for an available model', 'Ожидание доступной модели'),
    'evaluation_failed': ('预测监测检查失败', 'Forecast monitoring check failed', 'Ошибка проверки мониторинга прогноза'),
    'training_cycle_failed': ('后台训练检查失败', 'Background training check failed', 'Ошибка фоновой проверки обучения'),
    'unspecified_error': ('记录了错误，具体类别尚未确定', 'An error was recorded; its category is unknown', 'Ошибка зарегистрирована; её категория неизвестна'),
}


def describe(code, language='en'):
    index = {'zh': 0, 'en': 1, 'ru': 2}.get(language, 1)
    return ERROR_TEXT.get(code, ERROR_TEXT['unspecified_error'])[index]
