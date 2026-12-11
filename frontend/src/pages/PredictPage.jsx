import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../lib/api.js'
import { fmtFeature, fmtMs, fmtPct, fmtSec, fmtTarget, stepFor } from '../lib/format.js'
import { ChartTooltip, ErrorBox, Spinner } from '../components/ui.jsx'

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
// Plain-language one-liners (the backend's own description is terse); fall back to it for any other model.
const PLAIN = {
  breast_cancer: (n) => `Estimates whether a breast mass is malignant or benign from ${n} measurements of cell-nucleus size, shape and texture, taken from digitised images.`,
  diabetes: (n) => `Estimates how far a patient's diabetes will have progressed after one year, from ${n} routine measurements such as age, BMI, blood pressure and blood-serum values.`,
  bike_sharing: (n) => `Estimates how many bikes a city bike-share system will rent in a given hour, from ${n} inputs such as the hour, day, weather and temperature.`,
  california_housing: (n) => `Estimates the median house value of a California neighbourhood from ${n} local statistics such as income, house age and location.`,
}
// One colour per algorithm (see [data-algo] in styles.css), so the user can tell at a glance which model they are looking at.
const ALGO = {
  'XGBoost': { id: 'xgboost', blurb: 'Boosted trees: each new tree corrects the mistakes of the ones before it.' },
  'Linear Regression': { id: 'linear', blurb: 'A straight-line formula: every input adds or subtracts a fixed amount.' },
  'Random Forest': { id: 'forest', blurb: 'Many decision trees, each seeing different data; the answer is their average.' },
}
// Slider range = 1st to 99th percentile of the training data; whole-number inputs (hour, season...) snap to whole numbers.
const rangeOf = (f) => (f.integer ? [Math.ceil(f.p01), Math.max(Math.ceil(f.p01), Math.floor(f.p99))] : [f.p01, f.p99])
// Categorical inputs (season, weather...) carry their choices in the metadata: [{ value: <code the model uses>, label: <what people see> }].
// The form keeps the label; the API accepts the label and converts it to the code.
const nearestLabel = (f, code) => f.categories.reduce((best, c) => (Math.abs(c.value - code) < Math.abs(best.value - code) ? c : best)).label
const GROUP_COLORS = ['var(--accent)', 'var(--series-3)', 'var(--series-2)', '#e08a1e']
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s)

export default function PredictPage({ meta }) {
  const features = meta.features
  const isReg = meta.task === 'regression'
  const algorithm = meta.model?.algorithm || 'XGBoost'
  const algo = ALGO[algorithm] || { id: 'other', blurb: '' }
  const initial = useMemo(() => Object.fromEntries(features.map((f) => [f.name, f.categories?.length ? nearestLabel(f, f.median) : String(Number(f.median.toPrecision(5)))])), [features])
  const [values, setValues] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [out, setOut] = useState(null) // { data, rtt }
  const [stale, setStale] = useState(false) // inputs changed since the shown result
  const [actual, setActual] = useState(null)
  const [heroVisible, setHeroVisible] = useState(true)
  const heroRef = useRef(null)
  const reqId = useRef(0)

  const groups = useMemo(() => {
    const m = new Map()
    features.forEach((f) => { const g = f.group || 'Features'; if (!m.has(g)) m.set(g, []); m.get(g).push(f) })
    return [...m.entries()]
  }, [features])

  const invalid = features.some((f) => (f.categories?.length
    ? !f.categories.some((c) => c.label === values[f.name])
    : values[f.name] === '' || !Number.isFinite(Number(values[f.name]))))

  const edit = (name, v) => { setValues((s) => ({ ...s, [name]: v })); setStale(true); setActual(null) }

  // Fill every input with random in-range values and run the model straight away.
  const randomize = () => {
    const vals = Object.fromEntries(features.map((f) => {
      if (f.categories?.length) return [f.name, f.categories[Math.floor(Math.random() * f.categories.length)].label]
      const [lo, hi] = rangeOf(f)
      const v = lo + Math.random() * (hi - lo)
      return [f.name, String(f.integer ? Math.round(v) : Number(v.toPrecision(4)))]
    }))
    setValues(vals)
    setActual(null)
    run(vals)
  }

  const run = async (vals) => {
    const id = ++reqId.current
    setBusy(true); setError('')
    try {
      const payload = Object.fromEntries(features.map((f) => [f.name, f.categories?.length ? vals[f.name] : Number(vals[f.name])]))
      const r = await api.predict(meta.name, payload, true)
      if (id !== reqId.current) return // a newer request superseded this one
      setOut(r); setStale(false)
    } catch (err) {
      if (id !== reqId.current) return
      setError(err.message); setOut(null)
    } finally {
      if (id === reqId.current) setBusy(false)
    }
  }

  const submit = (e) => {
    e?.preventDefault()
    if (!invalid) run(values)
  }

  // Show the floating Run bar whenever the real Run button is off-screen (above or below the viewport).
  useEffect(() => {
    const el = heroRef.current
    if (!el || !('IntersectionObserver' in window)) return undefined
    const io = new IntersectionObserver(([en]) => setHeroVisible(en.isIntersecting), { rootMargin: '-72px 0px 0px 0px' })
    io.observe(el)
    return () => io.disconnect()
  }, [])

  const res = out?.data?.result
  const contribs = res?.explanation?.contributions?.slice(0, 8).map((c) => ({ ...c, label: c.feature })) || []
  const names = meta.target.class_names
  const summary = res
    ? isReg ? fmtTarget(res.prediction, meta.target) : `${cap(res.prediction)} · ${fmtPct(res.probability)}`
    : null
  const toTop = () => window.scrollTo({ top: 0, behavior: 'smooth' })

  const runButton = (big) => (
    <button className={`btn primary ${big ? 'big' : ''}`} type="submit" disabled={invalid || busy}>
      {busy ? <><Spinner />Predicting…</> : stale && res ? 'Run again' : 'Run prediction'}
    </button>
  )

  return (
    <form className="fade-in predict" onSubmit={submit} noValidate>
      <div className="page-head" data-algo={algo.id}>
        <h1>{meta.title}</h1>
        <p className="lead">{PLAIN[meta.dataset ?? meta.name] ? PLAIN[meta.dataset ?? meta.name](features.length) : meta.description}</p>
        <div className="algo">
          <span className="algo-badge"><span className="algo-k">Trained with</span><b>{algorithm}</b></span>
          {algo.blurb && <span className="algo-blurb">{algo.blurb}</span>}
          {!isReg && meta.metrics?.test?.accuracy != null && <span>{fmtPct(meta.metrics.test.accuracy)} test accuracy</span>}
          {isReg && meta.metrics?.test?.r2 != null && <span>R² {meta.metrics.test.r2.toFixed(2)} on test data</span>}
        </div>
      </div>

      {/* ---------- result first, then the Run bar, directly under the title ---------- */}
      <section className="card hero" aria-live="polite">
        {(res || error) && (
        <div className={`hero-body ${res?.explanation ? 'two' : ''}`}>
          <div className={`result ${stale ? 'is-stale' : ''}`}>
            {error && <ErrorBox>{error}</ErrorBox>}
            {res && (
              <div className="fade-in" key={out.data.inference_ms}>
                <div className="result-label">
                  {meta.target.name}
                  {stale && <span className="stale-badge">Inputs changed. Run again to update.</span>}
                </div>
                {isReg ? (
                  <>
                    <div className="result-value grad">{fmtTarget(res.prediction, meta.target)}</div>
                    <div className="result-sub">
                      Typical error ± {fmtTarget(meta.metrics.test.rmse, meta.target)} (test RMSE)
                      {actual != null && <> · actual value <b>{fmtTarget(actual, meta.target)}</b></>}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="result-value" style={{ color: res.class_index === 1 ? 'var(--series-3)' : 'var(--series-2)' }}>{cap(res.prediction)}</div>
                    <div className="result-sub">
                      {fmtPct(res.probability)} confidence
                      {actual != null && <> · actual <b>{cap(names[actual])}</b></>}
                    </div>
                    <div className="probbar" role="img" aria-label="class probabilities">
                      <div style={{ width: `${res.probabilities[names[0]] * 100}%`, background: 'var(--series-2)' }} />
                      <div style={{ width: `${res.probabilities[names[1]] * 100}%`, background: 'var(--series-3)' }} />
                    </div>
                    <div className="row small" style={{ justifyContent: 'space-between' }}>
                      <span><b style={{ color: 'var(--series-2)' }}>■</b> {cap(names[0])} {fmtPct(res.probabilities[names[0]])}</span>
                      <span><b style={{ color: 'var(--series-3)' }}>■</b> {cap(names[1])} {fmtPct(res.probabilities[names[1]])}</span>
                    </div>
                  </>
                )}
                <div className="chips">
                  <span className="chip">Model time <b>{fmtMs(out.data.inference_ms)}</b></span>
                  <span className="chip">Round trip <b>{fmtSec(out.rtt)}</b></span>
                </div>
                {out.data.warnings?.length > 0 && (
                  <div className="warnbox" role="status">
                    <b>⚠ Some inputs are outside the training range.</b> Predictions this far from the data the model learned from are unreliable.
                    <ul>{out.data.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                  </div>
                )}
              </div>
            )}
          </div>

          {res?.explanation && (
            <div className={`why ${stale ? 'is-stale' : ''}`}>
              <h2>What drove this result</h2>
              <p className="sub">
                Top feature contributions ({isReg ? (meta.target.unit === '$100k' ? 'in $100k' : meta.target.unit || '') : 'log-odds toward ' + names[1]}).
                Blue pushes the result up, red pushes it down.
                {res.explanation.exact === false && ' Estimated by swapping each input for a typical value and measuring how much the result moves.'}
              </p>
              <div className="chart" style={{ height: 36 + contribs.length * 30 }}>
                <ResponsiveContainer>
                  <BarChart data={contribs} layout="vertical" margin={{ left: 8, right: 16, top: 0, bottom: 0 }}>
                    <XAxis type="number" hide />
                    <YAxis type="category" dataKey="label" width={130} axisLine={false} tickLine={false} tick={{ fill: 'var(--text-secondary)', fontSize: 12.5 }} />
                    <Tooltip cursor={{ fill: 'var(--accent-soft)' }}
                      content={<ChartTooltip titleFmt={(l) => l} valueFmt={(v, p) => `${v > 0 ? '+' : ''}${v.toFixed(3)} (value ${fmtFeature(p.payload.value)})`} />} />
                    <Bar dataKey="contribution" name="Contribution" radius={4} barSize={14}>
                      {contribs.map((c) => <Cell key={c.feature} fill={c.contribution >= 0 ? 'var(--pos)' : 'var(--neg)'} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="muted mono small">{res.explanation.exact === false
                ? `typical value ${res.explanation.base_value.toFixed(3)}; contributions are estimates and need not add up exactly`
                : `baseline ${res.explanation.base_value.toFixed(3)} + contributions = model output`}</div>
            </div>
          )}
        </div>
        )}

        <div className="hero-bar" ref={heroRef}>
          <div className="row">
            {runButton(true)}
            {invalid && <span className="hint-warn">Every field needs a valid number.</span>}
          </div>
        </div>
      </section>

      {/* ---------- inputs ---------- */}
      <section className="inputs">
        <div className="section-head">
          <h2>Inputs</h2>
          <button type="button" className="btn random" onClick={randomize} disabled={busy}>Randomize features</button>
        </div>
        {groups.map(([g, fs], gi) => (
          <div className="fieldset" key={g} style={{ '--g': GROUP_COLORS[gi % GROUP_COLORS.length] }}>
            {groups.length > 1 && <div className="fieldset-title">{g} <span>{fs.length}</span></div>}
            <div className="fields">
              {fs.map((f) => {
                const raw = values[f.name]
                if (f.categories?.length) {
                  // a choice, not a quantity: pills when there are few options, a dropdown when there are many
                  const many = f.categories.length > 4
                  return (
                    <div className="field cat" key={f.name}>
                      <div className="field-top">
                        <label htmlFor={many ? `f-${f.name}` : undefined} id={`l-${f.name}`}>{f.name}</label>
                        {many && (
                          <select id={`f-${f.name}`} className="select field-select" value={raw} onChange={(e) => edit(f.name, e.target.value)}>
                            {f.categories.map((c) => <option key={c.value} value={c.label}>{c.label}</option>)}
                          </select>
                        )}
                      </div>
                      {f.description && <div className="desc">{f.description}</div>}
                      {!many && (
                        <div className="seg" role="radiogroup" aria-labelledby={`l-${f.name}`}>
                          {f.categories.map((c) => (
                            <label key={c.value} className="seg-opt">
                              <input type="radio" name={`f-${f.name}`} value={c.label} checked={raw === c.label} onChange={() => edit(f.name, c.label)} />
                              <span>{c.label}</span>
                            </label>
                          ))}
                        </div>
                      )}
                    </div>
                  )
                }
                const num = Number(raw)
                const outside = raw !== '' && Number.isFinite(num) && (num < f.min || num > f.max)
                const [lo, hi] = rangeOf(f)
                return (
                  <div className={`field ${outside ? 'out' : ''}`} key={f.name}>
                    <div className="field-top">
                      <label htmlFor={`f-${f.name}`}>{f.name}{f.unit && <span className="unit"> ({f.unit})</span>}</label>
                      <input id={`f-${f.name}`} className="input" type="number" inputMode={f.integer ? 'numeric' : 'decimal'} step={f.integer ? 1 : 'any'}
                        value={raw} onChange={(e) => edit(f.name, e.target.value)} />
                    </div>
                    {f.description && <div className="desc">{f.description}</div>}
                    <input type="range" aria-label={`${f.name} slider`} min={lo} max={hi} step={f.integer ? 1 : stepFor(lo, hi)}
                      style={{ '--pct': `${hi > lo ? ((clamp(Number.isFinite(num) ? num : f.median, lo, hi) - lo) / (hi - lo)) * 100 : 0}%` }}
                      value={Number.isFinite(num) ? clamp(num, lo, hi) : f.median}
                      onChange={(e) => edit(f.name, String(Number(Number(e.target.value).toPrecision(5))))} />
                    <div className="range-ends mono"><span>{fmtFeature(lo)}</span><span>{fmtFeature(hi)}</span></div>
                    {outside && <div className="out-note">Outside the training range</div>}
                  </div>
                )
              })}
            </div>
          </div>
        ))}
      </section>

      {/* ---------- floating run bar, shown when the top panel is off-screen ---------- */}
      {!heroVisible && (
        <div className="floatbar" role="region" aria-label="Run prediction">
          {runButton(false)}
          <button type="button" className={`float-result ${stale ? 'is-stale' : ''}`} onClick={toTop} title="Back to the full result">
            {summary && <><b>{summary}</b>{stale && <span> · outdated</span>}</>}
          </button>
        </div>
      )}
    </form>
  )
}
