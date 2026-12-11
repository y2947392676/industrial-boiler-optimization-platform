/** Match recorded instants, never array positions or interpolated measurements. */
export function alignRowsByMinute<T>(targetRows: unknown[], sourceRows: T[]): (T | null)[] {
  const minute = (row: unknown): number | null => {
    const value = row && typeof row === 'object' ? (row as { minute?: unknown }).minute : null
    return typeof value === 'number' && Number.isFinite(value) ? value : null
  }
  const targetCounts = new Map<number, number>()
  for (const row of targetRows) {
    const key = minute(row)
    if (key !== null) targetCounts.set(key, (targetCounts.get(key) ?? 0) + 1)
  }
  const source = new Map<number, T | null>()
  for (const row of sourceRows) {
    const key = minute(row)
    if (key !== null) source.set(key, source.has(key) ? null : row)
  }
  return targetRows.map(row => {
    const key = minute(row)
    return key !== null && targetCounts.get(key) === 1 ? source.get(key) ?? null : null
  })
}
