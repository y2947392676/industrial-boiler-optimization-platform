/**
 * New-alarm reminders on this screen: a short tone, a flashing tab title and (if the operator allows it)
 * a desktop notification. Preferences are per browser only; nothing is sent outside this browser.
 * The first poll after loading or after a sign-in change only records the alarms already present,
 * so opening the page never replays old alarms.
 */
import { reactive } from 'vue'

export type ReminderAlarm = { key: string; priority: string; name?: string | null; kind?: string; point?: { name?: string }; asset?: { name?: string } }
type Labels = { title: (count: number) => string; body: (alarm: ReminderAlarm) => string }

const PREF_KEY = 'boiler-v2-alarm-reminders'
const supported = typeof window !== 'undefined' && 'Notification' in window

export const reminder = reactive({
  sound: true,
  desktop: false,
  permission: (supported ? Notification.permission : 'unsupported') as NotificationPermission | 'unsupported',
  lastCount: 0,
  lastAt: null as Date | null,
})

try {
  const saved = JSON.parse(localStorage.getItem(PREF_KEY) || '{}')
  if (typeof saved.sound === 'boolean') reminder.sound = saved.sound
  if (typeof saved.desktop === 'boolean') reminder.desktop = saved.desktop
} catch { /* defaults apply when storage is unavailable */ }

function save() {
  try { localStorage.setItem(PREF_KEY, JSON.stringify({ sound: reminder.sound, desktop: reminder.desktop })) } catch { /* convenience only */ }
}

export function setSound(on: boolean) { reminder.sound = on; save(); if (on) unlockAudio() }

export async function setDesktop(on: boolean) {
  if (on && supported && Notification.permission === 'default') {
    try { reminder.permission = await Notification.requestPermission() } catch { reminder.permission = Notification.permission }
  }
  reminder.desktop = on && reminder.permission === 'granted'
  save()
}

let audio: AudioContext | null = null
export function unlockAudio() {
  try {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Ctor) return
    audio ??= new Ctor()
    if (audio.state === 'suspended') void audio.resume()
  } catch { audio = null }
}
// Browsers only allow sound after a user gesture; the first click or key press anywhere unlocks it.
if (typeof document !== 'undefined') {
  const unlock = () => { unlockAudio(); document.removeEventListener('pointerdown', unlock); document.removeEventListener('keydown', unlock) }
  document.addEventListener('pointerdown', unlock)
  document.addEventListener('keydown', unlock)
}

/** Two beeps for a high-priority alarm, one for the others. Returns false when the browser blocks sound. */
export function playTone(high = false) {
  if (!audio || audio.state !== 'running') return false
  const start = audio.currentTime + 0.02
  for (let i = 0; i < (high ? 2 : 1); i++) {
    const osc = audio.createOscillator(), gain = audio.createGain()
    osc.type = 'sine'
    osc.frequency.value = high ? 880 : 660
    const t0 = start + i * 0.3
    gain.gain.setValueAtTime(0.0001, t0)
    gain.gain.exponentialRampToValueAtTime(0.25, t0 + 0.02)
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.22)
    osc.connect(gain).connect(audio.destination)
    osc.start(t0)
    osc.stop(t0 + 0.25)
  }
  return true
}

let flashTimer: ReturnType<typeof setInterval> | undefined
let baseTitle = ''
/** Page title in the current language; a running title flash returns to it when it stops. */
export function setBaseTitle(text: string) {
  baseTitle = text
  if (!flashTimer) document.title = text
}
function stopFlash() {
  if (flashTimer) { clearInterval(flashTimer); flashTimer = undefined; document.title = baseTitle }
}
function startFlash(text: string) {
  if (flashTimer) clearInterval(flashTimer)
  else baseTitle = document.title
  let on = false, ticks = 0
  flashTimer = setInterval(() => {
    on = !on
    ticks++
    document.title = on ? text : baseTitle
    // Stop once the operator is looking at the page (after a short visible flash) or after ten minutes.
    if ((document.visibilityState === 'visible' && document.hasFocus() && ticks >= 10) || ticks >= 600) stopFlash()
  }, 1000)
}
if (typeof window !== 'undefined') window.addEventListener('focus', () => { if (flashTimer) setTimeout(stopFlash, 3000) })

let seen: Set<string> | null = null

/** Forget the current alarms so the next poll is treated as a fresh baseline (sign-in changes what is visible). */
export function resetAlarmBaseline() { seen = null }

/** Compare the active unacknowledged alarms with the previous poll and remind about new ones. */
export function noteAlarms(alarms: ReminderAlarm[], labels: Labels) {
  const keys = alarms.map(alarm => alarm.key)
  if (seen === null) { seen = new Set(keys); return [] as ReminderAlarm[] }
  const fresh = alarms.filter(alarm => !seen!.has(alarm.key) && alarm.priority !== 'low')
  seen = new Set(keys)
  if (!fresh.length) return fresh
  reminder.lastCount = fresh.length
  reminder.lastAt = new Date()
  if (reminder.sound) playTone(fresh.some(alarm => alarm.priority === 'high'))
  startFlash(labels.title(fresh.length))
  if (reminder.desktop && supported && Notification.permission === 'granted') {
    try {
      const note = new Notification(labels.title(fresh.length), { body: labels.body(fresh[0]), tag: 'boiler-new-alarm' })
      note.onclick = () => { window.focus(); location.hash = '#/alarms?state=active_unacknowledged'; note.close() }
    } catch { /* some browsers only allow notifications from a service worker */ }
  }
  return fresh
}
