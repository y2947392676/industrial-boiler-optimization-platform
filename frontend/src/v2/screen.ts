/** Source-scoped snapshot from /api/forecasting/screen/, shared by overview, equipment and trends pages. */
import { onMounted, onUnmounted, ref } from 'vue'
import { request } from '../workbench'
import { state } from './state'

export type Observation = { value: number | null; quality: string; sample_index: number | null; observed_at: string | null }
export type PointCard = { id: number; key: string; name: string; unit: string; asset_key: string; asset_name: string; latest_observation: Observation | null; freshness: { status: string } }
export type ModelInfo = { id: number; revision: number; algorithm: string; threshold: number | null
  report?: { test_metrics?: { mae: number; samples: number }; persistence_test_metrics?: { mae: number }
    calibration?: { quantile?: number; test_coverage?: { mean: number } }
    exogenous?: { points: string[] } | null; calibration_guard?: { candidate: string; passed: boolean } | null
    // Every candidate's error on the validation block (selection data); mlp also records convergence (2026-11-25).
    candidate_metrics?: Record<string, { mae: number; samples: number; converged?: boolean; iterations?: number; max_iterations?: number }>
    best_validation_candidate?: string } }
export type Task = { id: number; name: string; point_key: string; enabled: boolean; train_status: string; latest_model: ModelInfo | null
  latest_training: { status: string; error_code: string | null } | null; last_checked_at: string | null }
export type Prediction = { sample_index: number | null; actual: number | null; predicted: number | null; residual: number | null; threshold: number | null; anomalous: boolean }
export type ForecastStep = { step: number; predicted: number; lower: number; upper: number; sample_index: number | null; offset_seconds: number | null }
export type Screen = {
  generated_at: string; source: { key: string; name: string; nature: string; metadata: Record<string, unknown>; time_semantics?: string | null } | null
  assets: { key: string; name: string; kind: string }[]; points: PointCard[]; points_truncated?: boolean
  selected_point: { key: string; name: string; unit: string } | null; series: Observation[]; tasks: Task[]; prediction_history: Prediction[]
  forecast: { predicted: number | null; actual: number | null; residual: number | null; threshold: number | null; anomalous: boolean
    is_current_model?: boolean; forecast?: ForecastStep[] } | null
  freshness: { status: string }; monitor: { status: string }; trainer: { status: string }
}

export function useScreen(intervalMs = 10000) {
  const screen = ref<Screen | null>(null), failed = ref(false), point = ref('')
  let timer: ReturnType<typeof setInterval> | undefined
  async function load() {
    if (!state.source) return
    try {
      const query = new URLSearchParams({ source: state.source, ...(point.value ? { point: point.value } : {}) })
      const data = await request<Screen>('forecasting/screen/?' + query)
      screen.value = data
      if (!point.value && data.selected_point) point.value = data.selected_point.key
      failed.value = false
    } catch { failed.value = true }
  }
  function select(key: string) { point.value = key; void load() }
  onMounted(() => { void load(); timer = setInterval(() => { if (!document.hidden) void load() }, intervalMs) })
  onUnmounted(() => clearInterval(timer))
  return { screen, failed, point, load, select }
}
