import React from 'react'

export const Card = ({ title, sub, children, className = '', action }) => (
  <section className={`card ${className}`}>
    {(title || action) && (
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'nowrap' }}>
        {title && <h2>{title}</h2>}
        {action}
      </div>
    )}
    {sub && <p className="sub">{sub}</p>}
    {children}
  </section>
)

export const Stat = ({ label, value, hint, color }) => (
  <div className="stat">
    <div className="k">{label}</div>
    <div className="v" style={color ? { color } : undefined}>{value}</div>
    {hint && <div className="h">{hint}</div>}
  </div>
)

export const Spinner = () => <span className="spinner" aria-hidden />

export const Legend = ({ items }) => (
  <div className="legend">
    {items.map((i) => (
      <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>
    ))}
  </div>
)

// Shared crosshair tooltip. `rows` maps a recharts payload entry to {label, value, color}.
export const ChartTooltip = ({ active, payload, label, titleFmt, valueFmt }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="tt">
      <div className="t">{titleFmt ? titleFmt(label) : label}</div>
      {payload.filter((p) => p.value != null).map((p) => (
        <div className="r" key={p.dataKey ?? p.name}>
          <span><i style={{ background: p.color || p.stroke || p.fill }} />{p.name}</span>
          <b>{valueFmt ? valueFmt(p.value, p) : p.value}</b>
        </div>
      ))}
    </div>
  )
}

// Status = icon + label, never colour alone.
export const StatusBadge = ({ status }) => {
  const map = {
    ok: ['good', '✓', 'Healthy'],
    warning: ['warn', '!', 'Watch'],
    drift: ['crit', '▲', 'Drifting'],
    insufficient_data: ['warn', '…', 'Collecting data'],
  }
  const [cls, icon, text] = map[status] || map.insufficient_data
  return <span className={`badge ${cls}`}><span aria-hidden>{icon}</span>{text}</span>
}

export const ErrorBox = ({ children }) => <div className="errbox" role="alert">{children}</div>
