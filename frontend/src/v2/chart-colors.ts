// Chart and 3D colours read from the design tokens in styles.css (2026-12-09).
// ECharts and three.js need resolved colour strings, so they cannot use CSS var() directly.
const FALLBACK: Record<string, string> = {
  '--series-main': '#e6e8eb', '--series-model': '#7fa8de', '--series-ref': '#94979c', '--series-band': '#5d7493',
  '--series-alt': '#e3a64a', '--series-faded': '#7d8187', '--series-actual': '#9aa3ad', '--series-event': '#ee8a35', '--tour': '#e9ae65',
  '--stage-bg': '#2a2c30', '--stage-ground': '#2e3034', '--line': '#36383c', '--wall-blue': '#3aa0ff'
}
export function token(name: string): string {
  const v = typeof document === 'undefined' ? '' : getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || FALLBACK[name] || '#888888'
}
export const chartColor = {
  get main() { return token('--series-main') },
  get model() { return token('--series-model') },
  get ref() { return token('--series-ref') },
  get band() { return token('--series-band') },
  get alt() { return token('--series-alt') },
  get faded() { return token('--series-faded') },
  get actual() { return token('--series-actual') },
  get event() { return token('--series-event') },
  get tour() { return token('--tour') }
}
