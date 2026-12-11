// Time coordinates are always received sample indices, never the detector's cursor.
export function demoChartData(value: any, point: string, timeline: any[] = []) {
  const measured: [number, number | null][] = (Array.isArray(value?.series) ? value.series : [])
    .filter((row: any) => Number.isInteger(row.sample_index))
    .map((row: any) => [row.sample_index, row.quality === 'good' && Number.isFinite(row.value) ? row.value : null])
    .sort((a: [number, number | null], b: [number, number | null]) => a[0] - b[0])
  const received = measured.at(-1)?.[0]
  const visibleMeasured = measured.filter(row => received !== undefined && row[0] > received - 150)
  const first = visibleMeasured[0]?.[0]
  const rawOrigin = value?.forecast?.data_position?.sample_index
  const origin = value?.forecast?.point_key === point && Number.isInteger(rawOrigin) && received !== undefined && rawOrigin <= received ? rawOrigin as number : undefined
  const rows: any[] = origin !== undefined && Array.isArray(value?.forecast?.forecast) ? value.forecast.forecast
    .filter((row: any) => Number.isInteger(row.sample_index) && row.sample_index > origin && row.sample_index >= (first ?? 0) && Number.isFinite(row.predicted)) : []
  const future = rows.filter(row => row.sample_index > received!)
  const historical = rows.filter(row => row.sample_index <= received!)
  const last = Math.max(received ?? 0, ...rows.map(row => row.sample_index))
  const windows = timeline.filter(row => row.point_key === point && row.stage !== 'scheduled' && received !== undefined
    && row.start_index <= received && row.end_index >= (first ?? 0))
  return { measured: visibleMeasured, received, first, last, origin, rows, future, historical, windows,
    lag: origin !== undefined && received !== undefined ? received - origin : null }
}
