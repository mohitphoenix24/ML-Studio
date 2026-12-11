// In dev, Vite proxies /api to FastAPI (BASE is empty). In production set VITE_API_URL to the backend's public https URL.
const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

// Thin fetch wrapper. Returns { data, rtt } where rtt is the browser-measured round-trip in ms.
async function request(path, options = {}) {
  const t0 = performance.now()
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  const rtt = performance.now() - t0
  let body = null
  try { body = await res.json() } catch { /* empty body */ }
  if (!res.ok) {
    const detail = body?.detail
    const msg = typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : `HTTP ${res.status}`
    const err = new Error(msg)
    err.status = res.status
    throw err
  }
  return { data: body, rtt }
}

export const api = {
  health: () => request('/api/health'),
  models: () => request('/api/models'),
  model: (name) => request(`/api/models/${name}`),
  predict: (name, features, explain = true) =>
    request(`/api/models/${name}/predict`, { method: 'POST', body: JSON.stringify({ features, explain }) }),
}
