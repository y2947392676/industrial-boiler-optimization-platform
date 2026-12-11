// Both forecast endpoints expose the same server runtime snapshots. A failed
// request is not evidence that the underlying service has stopped.
export type BackgroundServiceState = 'ready' | 'degraded' | 'unavailable' | 'checking' | 'read_failed' | 'unknown'

export function backgroundServiceState(snapshot: unknown, request: { loading?: boolean; failed?: boolean } = {}): BackgroundServiceState {
  if (request.loading) return 'checking'
  if (request.failed) return 'read_failed'
  const status = snapshot && typeof snapshot === 'object' ? (snapshot as { status?: unknown }).status : undefined
  return status === 'ready' || status === 'degraded' || status === 'unavailable' ? status : 'unknown'
}

export function backgroundServiceLabel(state: BackgroundServiceState, locale: string): string {
  const labels = {
    ready: { zh: '运行中', en: 'Running', ru: 'Работает' },
    degraded: { zh: '处理失败', en: 'Processing failed', ru: 'Сбой обработки' },
    unavailable: { zh: '未就绪', en: 'Not ready', ru: 'Не готов' },
    checking: { zh: '正在读取', en: 'Loading status', ru: 'Загрузка статуса' },
    read_failed: { zh: '状态读取失败', en: 'Status read failed', ru: 'Ошибка чтения статуса' },
    unknown: { zh: '状态未知', en: 'State unknown', ru: 'Статус неизвестен' },
  }
  return labels[state][locale === 'zh' || locale === 'ru' ? locale : 'en']
}

export function backgroundServiceHeartbeat(snapshot: unknown): string | null {
  const value = snapshot && typeof snapshot === 'object' ? (snapshot as { heartbeat_at?: unknown }).heartbeat_at : undefined
  return typeof value === 'string' && value.trim() && Number.isFinite(Date.parse(value)) ? value : null
}
