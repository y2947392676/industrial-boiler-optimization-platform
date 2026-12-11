// Presentation guards only. Values remain those of the saved model/run report.
type Metric = { mae?: unknown; samples?: unknown; per_horizon_mae?: unknown }
type TestReport = {
  unit?: unknown
  time_ordered?: unknown
  selection_metric?: unknown
  test_metrics?: Metric
  persistence_test_metrics?: Metric
  splits?: { test?: { start?: unknown; end?: unknown; usable_windows?: unknown } }
}

export const isFiniteMeasurement = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)

export function compareForecastTest(report: TestReport, horizon: unknown, unit: unknown) {
  const model = report?.test_metrics, baseline = report?.persistence_test_metrics, split = report?.splits?.test
  const modelMae = isFiniteMeasurement(model?.mae) && model.mae >= 0 ? model.mae : null
  const baselineMae = isFiniteMeasurement(baseline?.mae) && baseline.mae >= 0 ? baseline.mae : null
  const expected = typeof horizon === 'number' && Number.isInteger(horizon) && horizon > 0 ? horizon : null
  const validHorizons = (metric: Metric | undefined) => Array.isArray(metric?.per_horizon_mae)
    && metric.per_horizon_mae.length === expected
    && metric.per_horizon_mae.every(value => isFiniteMeasurement(value) && value >= 0)
  // training.py computes both metrics on the shared test_x/test_y block.
  // Older/incomplete reports without that block evidence are displayed but not ranked.
  const comparable = modelMae !== null && baselineMae !== null
    && report.time_ordered === true && report.selection_metric === 'validation_mae'
    && typeof report.unit === 'string' && report.unit === unit
    && isFiniteMeasurement(model?.samples) && Number.isInteger(model.samples) && model.samples > 0
    && model.samples === baseline?.samples && model.samples === split?.usable_windows
    && !!split?.start && !!split?.end && expected !== null && validHorizons(model) && validHorizons(baseline)
  if (!comparable) return { modelMae, baselineMae, state: 'unconfirmed' as const, samples: null, changePercent: null }
  const difference = modelMae - baselineMae
  const tolerance = 1e-9 * Math.max(1, modelMae, baselineMae)
  const state = Math.abs(difference) <= tolerance ? 'same' as const : difference < 0 ? 'better' as const : 'worse' as const
  return { modelMae, baselineMae, state, samples: model!.samples as number,
    changePercent: baselineMae > 0 ? Math.abs(difference / baselineMae) * 100 : null }
}

export function forecastTaskTitle(item: { name?: unknown; point_name?: unknown }, localizedPoint: string, forecastLabel: string): string {
  const name = typeof item?.name === 'string' ? item.name : ''
  // Only the exact seeded default is translated; custom task names are retained.
  return typeof item?.point_name === 'string' && name === `${item.point_name} forecast`
    ? `${localizedPoint} · ${forecastLabel}` : name || '—'
}

type Run = { id?: number; status?: unknown; model_id?: unknown; model_revision?: unknown; scope?: unknown;
  data_position?: Record<string, unknown>; actual?: unknown; predicted?: unknown; residual?: unknown;
  anomalous?: unknown; checked_at?: unknown; evidence?: { reason?: unknown; task_revision?: unknown; forecast_origin_run_id?: unknown } }

export function groupUnchangedRuns(runs: Run[]) {
  const rows: { latest: Run; oldest: Run; items: Run[] }[] = []
  const unchanged = (run: Run) => ['data_unchanged', 'no_new_data'].includes(String(run.status))
    && run.evidence?.reason === 'no_new_source_position' && run.anomalous === false
    && run.actual == null && run.predicted == null && run.residual == null
  const samePosition = (left: Run, right: Run) => !!left.data_position && !!right.data_position
    && ['observation_id', 'sample_index', 'observed_at', 'raw_time'].some(key => left.data_position![key] != null)
    && ['observation_id', 'sample_index', 'observed_at', 'raw_time', 'order_field']
      .every(key => left.data_position![key] === right.data_position![key])
  for (const run of runs) {
    const previous = rows[rows.length - 1]
    const latest = previous?.latest
    if (latest && unchanged(latest) && unchanged(run) && samePosition(latest, run)
      && latest.model_id === run.model_id && latest.model_revision === run.model_revision && latest.scope === run.scope
      && latest.evidence?.task_revision === run.evidence?.task_revision
      && latest.evidence?.forecast_origin_run_id === run.evidence?.forecast_origin_run_id) {
      previous.items.push(run); previous.oldest = run
    } else rows.push({ latest: run, oldest: run, items: [run] })
  }
  return rows
}
