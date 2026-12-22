import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, X } from 'lucide-react'
import { clamp, cx, set, useStore } from './core'

export const Btn = ({ icon: I, children, kind = '', small, busy, className, ...p }) => (
  <button type="button" className={cx('btn', kind, small && 'small', !children && 'icononly', className)} {...p} disabled={p.disabled || busy}>
    {busy ? <span className="spin" /> : I && <I size={small ? 14 : 16} strokeWidth={1.9} />}
    {children && <span>{children}</span>}
  </button>
)
export const Icon = ({ icon: I, label, on, size = 16, className, ...p }) => (
  <button type="button" className={cx('ico', on && 'on', className)} aria-label={label} title={label} aria-pressed={on === undefined ? undefined : !!on} {...p}><I size={size} strokeWidth={1.9} /></button>
)
export const Field = ({ label, hint, children, row }) => <label className={cx('field', row && 'row')}><span className="lbl">{label}</span>{children}{hint && <span className="hint">{hint}</span>}</label>
export const Select = ({ value, options, onChange, label, ...p }) => (
  <span className="select"><select value={value ?? ''} aria-label={label} onChange={e => onChange(e.target.value)} {...p}>
    {options.map(o => (Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o}>{o}</option>))}
  </select><ChevronDown size={13} /></span>
)
export const Toggle = ({ on, onChange, label, hint, disabled }) => (
  <label className={cx('toggle', disabled && 'off')}><input type="checkbox" role="switch" checked={!!on} disabled={disabled} onChange={e => onChange(e.target.checked)} /><i /><span>{label}{hint && <small>{hint}</small>}</span></label>
)
export const Seg = ({ value, options, onChange, label }) => (
  <div className="seg" role="group" aria-label={label}>{options.map(o => { const [v, t, I] = Array.isArray(o) ? o : [o, o]; return <button type="button" key={v} aria-pressed={v === value} className={cx(v === value && 'on')} onClick={() => onChange(v)} title={I ? t : undefined}>{I ? <I size={14} /> : t}</button> })}</div>
)
export const Chip = ({ on, children, ...p }) => <button type="button" className={cx('chip', on && 'on')} aria-pressed={!!on} {...p}>{on && <Check size={12} />}{children}</button>
export const Empty = ({ icon: I, title, children }) => <div className="empty">{I && <I size={26} strokeWidth={1.4} />}<b>{title}</b>{children}</div>
export const Bar = ({ v }) => <span className="bar"><i style={{ width: `${clamp(v, 0, 1) * 100}%` }} /></span>

/** Text box that commits on Enter or blur and lets go of the keyboard. */
export function Text({ value, onCommit, area, label, ...p }) {
  const [v, setV] = useState(value ?? ''), dirty = useRef(false)
  useEffect(() => { if (!dirty.current) setV(value ?? '') }, [value])
  const T = area ? 'textarea' : 'input'
  const done = () => { if (dirty.current) { dirty.current = false; onCommit(v) } }
  return <T className="input" aria-label={label} value={v} onChange={e => { dirty.current = true; setV(e.target.value) }} onBlur={done} onKeyDown={e => { if (e.key === 'Enter' && !area) e.currentTarget.blur(); if (e.key === 'Escape') { dirty.current = false; setV(value ?? ''); e.currentTarget.blur() } e.stopPropagation() }} {...p} />
}

/** Slider with an editable number. Double-click the label to reset. */
export function Slider({ label, value, min = 0, max = 100, step = 1, def = 0, unit = '', onChange, children, disabled }) {
  const v = value ?? def, dig = step >= 1 ? 0 : step >= 0.1 ? 1 : 2, mid = min < 0 && max > 0
  const pct = x => ((clamp(x, min, max) - min) / (max - min)) * 100
  const a = pct(mid ? 0 : min), b = pct(v)
  return (
    <div className={cx('slider', disabled && 'off')}>
      <button type="button" className="lbl" title="Double-click to reset" tabIndex={-1} onDoubleClick={() => onChange(def)}>{label}</button>
      <input type="range" aria-label={label} min={min} max={max} step={step} value={v} disabled={disabled} style={{ '--a': `${Math.min(a, b)}%`, '--b': `${Math.max(a, b)}%` }} onChange={e => onChange(+e.target.value)} />
      <Num label={`${label} value`} value={+(+v).toFixed(dig)} min={min} max={max} step={step} unit={unit} onChange={onChange} disabled={disabled} />
      {children}
    </div>
  )
}
export function Num({ value, onChange, min = -1e9, max = 1e9, step = 1, unit = '', label, disabled }) {
  const [v, setV] = useState(null)
  const done = () => { if (v !== null) { const n = parseFloat(v.replace(',', '.')); if (Number.isFinite(n)) onChange(clamp(n, min, max)); setV(null) } }
  return <input className="num" aria-label={label} disabled={disabled} value={v ?? `${value}${unit}`} onFocus={e => { setV(String(value)); requestAnimationFrame(() => e.target.select?.()) }} onChange={e => setV(e.target.value)} onBlur={done}
    onKeyDown={e => { e.stopPropagation(); if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') { setV(null); e.currentTarget.blur() } if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); const n = clamp(+(+value + (e.key === 'ArrowUp' ? step : -step)).toFixed(4), min, max); setV(String(n)); onChange(n) } }} />
}
export const Color = ({ label, value, onChange }) => <label className="color"><span className="lbl">{label}</span><input type="color" value={value || '#000000'} onChange={e => onChange(e.target.value)} aria-label={label} /><code>{value || 'none'}</code></label>

export function Modal({ title, onClose, children, wide, foot, sub }) {
  const ref = useRef()
  useEffect(() => {
    const was = document.activeElement
    ref.current?.querySelector('input:not([type=range]),textarea,select,button.primary')?.focus()
    const k = e => {
      if (e.key === 'Escape') { e.stopPropagation(); onClose?.() }
      if (e.key === 'Tab') {
        const f = [...ref.current.querySelectorAll('button,input,select,textarea,a[href]')].filter(x => !x.disabled && x.offsetParent)
        if (!f.length) return
        const i = f.indexOf(document.activeElement)
        if (e.shiftKey && i <= 0) { e.preventDefault(); f.at(-1).focus() } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus() }
      }
    }
    addEventListener('keydown', k, true)
    return () => { removeEventListener('keydown', k, true); was?.focus?.() }
  }, [])
  return createPortal(
    <div className="veil" onPointerDown={e => e.target === e.currentTarget && onClose?.()}>
      <section ref={ref} className={cx('modal', wide && 'wide')} role="dialog" aria-modal="true" aria-label={title}>
        <header><div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>{onClose && <Icon icon={X} label="Close" onClick={onClose} />}</header>
        <div className="body">{children}</div>
        {foot && <footer>{foot}</footer>}
      </section>
    </div>, document.body)
}
export const confirm = (title, text, yes = 'Continue', danger) => new Promise(ok => set({ modal: { type: 'confirm', title, text, yes, danger, ok } }))
export const ask = (title, value = '', yes = 'Save') => new Promise(ok => set({ modal: { type: 'ask', title, value, yes, ok } }))

/** items: [label, action, {disabled, key, danger}] or null for a line */
export const menu = (e, items) => { e.preventDefault(); e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect?.(); set({ menu: { x: e.clientX || r.left, y: e.clientY || r.bottom, items: items.filter(x => x !== undefined && x !== false) } }) }
export function Menu() {
  const m = useStore(s => s.menu), ref = useRef()
  useLayoutEffect(() => {
    if (!m) return
    const b = ref.current.getBoundingClientRect()
    ref.current.style.left = `${Math.max(4, Math.min(m.x, innerWidth - b.width - 6))}px`
    ref.current.style.top = `${Math.max(4, Math.min(m.y, innerHeight - b.height - 6))}px`
    ref.current.querySelector('button:not(:disabled)')?.focus()
    const off = e => { if (!ref.current?.contains(e.target)) set({ menu: null }) }
    const k = e => {
      e.stopPropagation()
      const f = [...ref.current.querySelectorAll('button:not(:disabled)')], i = f.indexOf(document.activeElement)
      if (e.key === 'Escape') set({ menu: null })
      if (e.key === 'ArrowDown') { e.preventDefault(); f[(i + 1) % f.length]?.focus() }
      if (e.key === 'ArrowUp') { e.preventDefault(); f[(i - 1 + f.length) % f.length]?.focus() }
    }
    addEventListener('pointerdown', off, true)
    addEventListener('keydown', k, true)
    return () => { removeEventListener('pointerdown', off, true); removeEventListener('keydown', k, true) }
  }, [m])
  if (!m) return null
  return createPortal(<div className="menu" ref={ref} role="menu">{m.items.map((i, n) => (i ? <button type="button" role="menuitem" key={n} disabled={i[2]?.disabled} className={cx(i[2]?.danger && 'danger')} onClick={() => { set({ menu: null }); i[1]() }}><span>{i[0]}</span>{i[2]?.key && <kbd>{i[2].key}</kbd>}</button> : <hr key={n} />))}</div>, document.body)
}

/** Drag handle between panels; the size is remembered. */
export function useSize(name, def, min, max) {
  const [v, setV] = useState(() => clamp(+(localStorage.getItem('size.' + name) || def), min, max))
  const put = x => { x = clamp(x, min, max); setV(x); localStorage.setItem('size.' + name, x) }
  const grip = (axis, dir) => ({
    role: 'separator', tabIndex: 0, 'aria-label': `Resize ${name} panel`, 'aria-orientation': axis === 'x' ? 'vertical' : 'horizontal', className: `grip ${axis}`,
    onKeyDown: e => { const d = { ArrowLeft: -20, ArrowUp: -20, ArrowRight: 20, ArrowDown: 20 }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); put(v + d * dir) } },
    onDoubleClick: () => put(def),
    onPointerDown: e => drag(e, { move: (dx, dy) => put(v + (axis === 'x' ? dx : dy) * dir) }),
  })
  return [v, grip]
}
/** Pointer drag helper: move(dx, dy, event), end(moved, event). */
export function drag(e, { move, end, start }) {
  if (e.button) return
  e.preventDefault()
  document.activeElement?.blur?.()
  const x = e.clientX, y = e.clientY
  let moved = false
  const mv = q => { if (!moved && Math.hypot(q.clientX - x, q.clientY - y) < 3) return; if (!moved) { moved = true; start?.() } move?.(q.clientX - x, q.clientY - y, q) }
  const up = q => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up); end?.(moved, q) }
  addEventListener('pointermove', mv)
  addEventListener('pointerup', up)
  addEventListener('pointercancel', up)
}
export const Section = ({ title, children, open = true, side }) => { const [o, setO] = useState(open); return <section className={cx('sect', o && 'open')}><header><button type="button" aria-expanded={o} onClick={() => setO(!o)}><ChevronDown size={14} />{title}</button>{side}</header>{o && <div className="in">{children}</div>}</section> }
export const Score = ({ v }) => <span className={cx('score', v >= 70 ? 'hi' : v >= 45 ? 'mid' : 'lo')} title="Score out of 100">{Math.round(v)}</span>
