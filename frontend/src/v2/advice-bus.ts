// Tells the "today's advice" summary that the advice log changed (saved, decided, implemented, assessed), so it
// refreshes without a page reload (stage 3.4, 2026-11-23). The commitment panel bumps it after it reloads the log.
import { reactive } from 'vue'

export const adviceBus = reactive({ version: 0 })

export function adviceChanged() {
  adviceBus.version += 1
}
