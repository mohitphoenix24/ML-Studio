import React, { useEffect, useState } from 'react'
import { api } from './lib/api.js'
import { Spinner } from './components/ui.jsx'
import PredictPage from './pages/PredictPage.jsx'

export default function App() {
  const [models, setModels] = useState(null)
  const [selected, setSelected] = useState(localStorage.getItem('model') || '')
  const [meta, setMeta] = useState(null)
  const [online, setOnline] = useState(null)
  const [error, setError] = useState('')

  // load model list once
  useEffect(() => {
    api.models()
      .then(({ data }) => {
        setModels(data)
        setOnline(true)
        if (!data.find((m) => m.name === selected)) setSelected(data[0]?.name || '')
      })
      .catch((e) => { setOnline(false); setError(e.message) })
  }, []) // eslint-disable-line

  // load full metadata for the selected model
  useEffect(() => {
    if (!selected) return
    localStorage.setItem('model', selected)
    setMeta(null)
    api.model(selected).then(({ data }) => setMeta(data)).catch((e) => setError(e.message))
  }, [selected])

  // heartbeat
  useEffect(() => {
    const id = setInterval(() => api.health().then(() => setOnline(true)).catch(() => setOnline(false)), 8000)
    return () => clearInterval(id)
  }, [])

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <svg width="16" height="16" viewBox="0 0 32 32"><path d="M9 9l14 14M23 9L9 23" stroke="#fff" strokeWidth="3.6" strokeLinecap="round" /></svg>
          </div>
          MLStudio
          <span
            className={`dot ${online === true ? 'ok' : online === false ? 'bad' : ''}`}
            role="status"
            aria-label={online === true ? 'API online' : online === false ? 'API offline' : 'Connecting to API'}
            title={online === true ? 'API online' : online === false ? 'API offline' : 'Connecting…'}
          />
        </div>
        <div className="spacer" />
        {models && (
          <select className="select" value={selected} onChange={(e) => setSelected(e.target.value)} aria-label="Model">
            {models.map((m) => <option key={m.name} value={m.name}>{m.algorithm ? `${m.title} · ${m.algorithm}` : m.title}</option>)}
          </select>
        )}
      </header>

      {online === false && !models && (
        <div className="card fade-in" style={{ marginTop: 24 }}>
          <h2>Can't reach the API</h2>
          <p className="muted">The backend may be restarting or deploying, which can take a couple of minutes. Reload the page to try again. {error}</p>
        </div>
      )}
      {models && models.length === 0 && (
        <div className="card fade-in" style={{ marginTop: 24 }}>
          <h2>No trained models found</h2>
          <p className="muted">Run <span className="mono">make train</span> to train the models, then restart the API.</p>
        </div>
      )}
      {online === null && <div className="loading"><Spinner /> Connecting to API…</div>}

      {models?.length > 0 && !meta && !error && <div className="loading"><Spinner /> Loading model…</div>}
      {meta && <PredictPage key={meta.name} meta={meta} />}
    </div>
  )
}
