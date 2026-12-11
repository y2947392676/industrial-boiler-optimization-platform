/** Mirrors backend/assistant/agent/error_labels.py: reviewed descriptions; raw codes never reach the screen. */
const ERROR_TEXT: Record<string, [string, string, string]> = {
  insufficient_data: ['可用训练数据不足', 'Not enough training data', 'Недостаточно данных для обучения'],
  insufficient_contiguous_data: ['连续有效训练数据不足', 'Not enough consecutive valid training data', 'Недостаточно последовательных корректных данных для обучения'],
  configuration_changed: ['训练期间配置已变更', 'Configuration changed during training', 'Настройки изменились во время обучения'],
  nonfinite_prediction: ['预测结果包含无效数值', 'Prediction contains invalid numeric values', 'Прогноз содержит недопустимые числовые значения'],
  training_failed: ['模型训练失败', 'Model training failed', 'Ошибка обучения модели'],
  trainer_restarted: ['训练服务重启导致任务中断', 'Training was interrupted by a service restart', 'Обучение прервано перезапуском службы'],
  calculation_failed: ['本地计算失败', 'Local calculation failed', 'Ошибка локального расчёта'],
  worker_error: ['计算服务发生错误', 'Calculation service reported an error', 'Служба расчётов сообщила об ошибке'],
  worker_restarted: ['计算服务重启导致任务中断', 'Calculation was interrupted by a service restart', 'Расчёт прерван перезапуском службы'],
  worker_stopped: ['计算服务停止导致任务中断', 'Calculation was interrupted when the service stopped', 'Расчёт прерван остановкой службы'],
  hard_timeout: ['计算超过允许时限', 'Calculation exceeded its time limit', 'Расчёт превысил допустимое время'],
  unspecified_error: ['记录了错误，具体类别尚未确定', 'An error was recorded; its category is unknown', 'Ошибка зарегистрирована; её категория неизвестна'],
}

export function errorText(code: string | null | undefined, locale: string) {
  const index = locale === 'zh' ? 0 : locale === 'ru' ? 2 : 1
  return (ERROR_TEXT[code ?? ''] ?? ERROR_TEXT.unspecified_error)[index]
}
