export const fmtMs = (v) => (v == null ? '–' : v < 10 ? `${v.toFixed(2)} ms` : v < 100 ? `${v.toFixed(1)} ms` : `${Math.round(v)} ms`)
// round-trip time arrives in milliseconds; shown in seconds
export const fmtSec = (ms) => (ms == null ? '–' : `${(ms / 1000).toFixed(3)} s`)
export const fmtPct = (v, d = 1) => `${(v * 100).toFixed(d)}%`
export const fmtNum = (v, d = 3) => (v == null ? '–' : Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : Number(v.toPrecision(d + 1)).toString())
export const fmtTime = (epochS) => new Date(epochS * 1000).toLocaleTimeString([], { hour12: false })
export const fmtDuration = (s) => {
  s = Math.floor(s)
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
  return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`
}

// Targets in the "$100k" unit are shown as real dollars.
export function fmtTarget(value, target, { signed = false } = {}) {
  if (value == null) return '–'
  const sign = signed && value > 0 ? '+' : value < 0 ? '−' : ''
  const abs = Math.abs(value)
  if (target?.unit === '$100k') {
    const d = abs * 100000
    return `${sign}$${d >= 1000 ? Math.round(d).toLocaleString() : d.toFixed(0)}`
  }
  return `${sign}${abs.toPrecision(3)}${target?.unit ? ' ' + target.unit : ''}`
}

export const fmtFeature = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : Number(v.toPrecision(4)).toString())

// step for a slider/input given the feature's range
export function stepFor(min, max) {
  const span = max - min
  if (span <= 0) return 0.01
  const raw = span / 200
  const pow = Math.pow(10, Math.floor(Math.log10(raw)))
  return pow * (raw / pow >= 5 ? 5 : raw / pow >= 2 ? 2 : 1)
}
