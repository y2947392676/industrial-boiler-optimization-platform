import { siteDateTime } from '../workbench'

export { siteDateTime }

export function value(number: unknown, locale: string, digits = 2) {
  return typeof number === 'number' && Number.isFinite(number)
    ? new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : locale, { maximumFractionDigits: digits }).format(number)
    : '—'
}

/** Duration between two ISO times (or until now), as minutes/hours/days. */
export function duration(from: string | null, to: string | null, t: (key: string, values?: Record<string, unknown>) => string) {
  const start = from ? Date.parse(from) : NaN
  const end = to ? Date.parse(to) : Date.now()
  if (!Number.isFinite(start) || !Number.isFinite(end)) return '—'
  const minutes = Math.max(0, Math.round((end - start) / 60000))
  if (minutes < 1) return t('common.lessMinute')
  if (minutes < 120) return t('common.minutes', { n: minutes })
  const hours = Math.round(minutes / 60)
  return hours < 48 ? t('common.hours', { n: hours }) : t('common.days', { n: Math.round(hours / 24) })
}

// Source clock text such as "2022-03-27 14:28:54". It is shown as recorded; no time zone is assumed or converted.
const SOURCE_TIME = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/

/**
 * Time labels for a chart whose x coordinate is the source sample index. The zone is named only when
 * the source declares it (UTC); otherwise it is unknown. Forecast steps ahead are labelled by adding their
 * offset to the last source clock, still without any zone conversion. Null when any measured row lacks a
 * readable source time, so the chart keeps plain sample indices.
 */
export function sourceTimeAxis(rows: { sample_index?: number | null; raw_time?: string | null }[], semantics?: string | null,
                               ahead: { sample_index: number | null; offset_seconds: number | null }[] = []) {
  const parts = rows.map(row => SOURCE_TIME.exec(row.raw_time ?? ''))
  if (!rows.length || parts.some(match => !match) || rows.some(row => typeof row.sample_index !== 'number')) return null
  const fields = (parts as RegExpExecArray[]).map(m => [m[1]!, m[2]!, m[3]!, m[4]!, m[5]!, m[6] ?? '00'])
  const last = fields[fields.length - 1]!.map(Number)
  const base = Date.UTC(last[0]!, last[1]! - 1, last[2]!, last[3]!, last[4]!, last[5]!)
  const two = (n: number) => String(n).padStart(2, '0')
  const later = ahead.map(step => {
    if (typeof step.offset_seconds !== 'number') return null
    const d = new Date(base + step.offset_seconds * 1000)
    return [String(d.getUTCFullYear()), two(d.getUTCMonth() + 1), two(d.getUTCDate()), two(d.getUTCHours()), two(d.getUTCMinutes()), two(d.getUTCSeconds())]
  })
  const all = [...fields, ...later.filter((f): f is string[] => f !== null)]
  const multiDay = all[0]!.slice(0, 3).join() !== all[all.length - 1]!.slice(0, 3).join()
  const seconds = all.some(f => f[5] !== '00')
  const short = (f: string[]) => (multiDay ? `${f[1]}-${f[2]} ` : '') + `${f[3]}:${f[4]}` + (seconds ? `:${f[5]}` : '')
  const full = (f: string[]) => `${f[0]}-${f[1]}-${f[2]} ${f[3]}:${f[4]}:${f[5]}`
  const byIndex = new Map(rows.map((row, i) => [row.sample_index as number, short(fields[i]!)]))
  ahead.forEach((step, i) => { if (typeof step.sample_index === 'number' && later[i]) byIndex.set(step.sample_index, short(later[i]!)) })
  return {
    labels: [...rows.map((row, i) => `${full(fields[i]!)} · #${row.sample_index}`),
             ...ahead.map((step, i) => later[i] ? `${full(later[i]!)} · #${step.sample_index}` : `#${step.sample_index}`)],
    format: (value: number) => byIndex.get(Math.round(value)) ?? '',
    utc: semantics === 'utc_published',
  }
}

/** Units recorded as unknown stay unknown instead of being guessed. */
/** Display form of a stored unit code; the stored code itself is never changed. */
const UNIT_DISPLAY: Record<string, string> = { degC: '°C', 'kgf/cm2': 'kgf/cm²', m3: 'm³', 'm3/h': 'm³/h' }
export function unit(raw: string | null | undefined) {
  return !raw || raw === 'unknown' ? '' : UNIT_DISPLAY[raw] ?? raw
}
