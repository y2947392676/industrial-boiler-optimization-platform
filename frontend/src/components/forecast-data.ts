export type ForecastModel = 'persistence' | 'ridge' | 'residual_mlp'
export const forecastModels: ForecastModel[] = ['persistence', 'ridge', 'residual_mlp']
export type ForecastPoint = { index: number; time: string | number; x: number; actual: number | null; persistence: number | null; ridge: number | null; residual_mlp: number | null }
const finite = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null

/** Naive historical timestamps are laid out as wall-clock intervals, not assigned a source timezone. */
export function forecastTime(value: unknown): number | null {
  if (typeof value === 'number') return finite(value)
  if (typeof value !== 'string') return null
  const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/i.exec(value)
  if (!parts) return null
  const year = Number(parts[1]), month = Number(parts[2]), day = Number(parts[3])
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  // Date.parse normalizes impossible dates (e.g. 30 February); they are not valid source observations.
  if (month < 1 || month > 12 || day < 1 || day > days[month - 1]! || Number(parts[4]) > 23 || Number(parts[5]) > 59 || Number(parts[6] ?? 0) > 59) return null
  const hasOffset = !!parts[7]
  const parsed = Date.parse(hasOffset ? value : `${value}Z`)
  return Number.isFinite(parsed) ? parsed : null
}

export function forecastPreview(report: any): { rows: ForecastPoint[]; timed: boolean } {
  const raw = Array.isArray(report?.holdout_preview) ? report.holdout_preview : []
  const times = raw.map((row: any) => forecastTime(row?.time))
  const homogeneous = raw.every((row: any) => typeof row?.time === typeof raw[0]?.time)
  const timed = times.length > 0 && homogeneous && times.every((time: number | null, i: number) => time !== null && (i === 0 || time > times[i - 1]))
  const rows = raw.map((row: any, index: number) => ({
    index, time: typeof row?.time === 'string' || typeof row?.time === 'number' ? row.time : index,
    x: timed ? times[index] as number : index, actual: finite(row?.actual),
    persistence: finite(row?.persistence), ridge: finite(row?.ridge), residual_mlp: finite(row?.residual_mlp),
  }))
  return { rows, timed }
}

export function forecastResidual(actual: unknown, predicted: unknown): number | null {
  const y = finite(actual), yhat = finite(predicted)
  return y === null || yhat === null ? null : yhat - y
}

export function rangeForecastRows(rows: ForecastPoint[], range: [number, number]): ForecastPoint[] {
  if (!rows.length) return []
  const min = rows[0]!.x, span = rows.at(-1)!.x - min
  const a = Math.max(0, Math.min(100, Number.isFinite(range[0]) ? range[0] : 0))
  const b = Math.max(0, Math.min(100, Number.isFinite(range[1]) ? range[1] : 100))
  const low = min + span * Math.min(a, b) / 100, high = min + span * Math.max(a, b) / 100
  return rows.filter(row => row.x >= low && row.x <= high)
}

/** Selection comes from the saved validation decision, never re-ranked by test metrics. */
export function selectedForecastModel(report: any): ForecastModel | null {
  const selected = report?.selection?.selected_for_forecasting
  return forecastModels.includes(selected) && report?.models?.[selected] ? selected : null
}

export function forecastMetrics(report: any, model: ForecastModel, target: string) {
  const entry = report?.models?.[model]
  return { validationMae: finite(entry?.validation?.[target]?.mae), testMae: finite(entry?.test?.[target]?.mae), testRmse: finite(entry?.test?.[target]?.rmse), unit: typeof entry?.test?.[target]?.unit === 'string' ? entry.test[target].unit : '' }
}
