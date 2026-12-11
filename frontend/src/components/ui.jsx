import React from 'react'

export const Spinner = () => <span className="spinner" aria-hidden />

// Tooltip for the Recharts bar chart.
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

export const ErrorBox = ({ children }) => <div className="errbox" role="alert">{children}</div>
