import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AlertTriangle, ChevronFirst, ChevronLast, Columns2, Grid3x3, Maximize, Pause, Play, Repeat, SkipBack, SkipForward } from 'lucide-react'
import { call, clamp, kfValue, live, op, seqLen, set, tc, useSelected, useSeq, useStore } from '../core'
import * as C from '../commands'
import { attach, play } from '../player'
import { Icon, Select, drag } from '../ui'

const ASPECTS = [['1920x1080', '16:9'], ['1080x1920', '9:16'], ['1080x1080', '1:1'], ['1080x1350', '4:5'], ['2560x1080', '21:9']]
export const Timecode = () => { const f = useStore(s => s.playhead), s = useSeq(); const [e, setE] = useState(null)
  const go = v => { const p = v.split(':').map(Number), F = Math.round(s.fps); setE(null); if (p.length && p.every(Number.isFinite)) { const q = [0, 0, 0, 0, ...p].slice(-4); C.seek((q[0] * 3600 + q[1] * 60 + q[2]) * F + q[3]) } }
  return e !== null ? <input className="num" autoFocus style={{ width: 92 }} aria-label="Go to timecode" defaultValue={tc(f, s.fps)} onFocus={x => x.target.select()} onBlur={() => setE(null)} onKeyDown={x => { x.stopPropagation(); if (x.key === 'Enter') go(x.currentTarget.value); if (x.key === 'Escape') setE(null) }} /> : <button type="button" className="tcode" title="Type a timecode to jump there" onClick={() => setE('')}>{tc(f, s.fps)}</button> }

export default function Viewer() {
  const s = useSeq(), { playing, rate, loop, before, guides, frameWarn, draw, settings } = useStore()
  const box = useRef(), cv = useRef(), [size, setSize] = useState([100, 100])
  const L = seqLen(s)
  useEffect(() => { attach(cv.current); return () => { C.pause(); attach(null) } }, [])
  useLayoutEffect(() => {
    const fit = () => { const b = box.current.getBoundingClientRect(), k = Math.min((b.width - 24) / s.width, (b.height - 24) / s.height); setSize([Math.max(20, s.width * k), Math.max(20, s.height * k)]) }
    const o = new ResizeObserver(fit)
    o.observe(box.current)
    return () => o.disconnect()
  }, [s.width, s.height])
  const a = `${s.width}x${s.height}`, known = ASPECTS.find(([v]) => { const [w, h] = v.split('x'); return Math.abs(w / h - s.width / s.height) < 0.01 })
  return (
    <section className="viewer" aria-label="Preview">
      <div className="stage" ref={box} onPointerDown={e => e.target === e.currentTarget && set({ sel: [] })}>
        {frameWarn && !playing && <div className="note warn"><AlertTriangle size={14} />{frameWarn}</div>}
        {draw && <div className="note">{draw.text}<button type="button" onClick={() => set({ draw: null })}><b>Cancel</b></button></div>}
        {before && <div className="note" style={{ top: 'auto', bottom: 10 }}>Original colour</div>}
        <div className="screen" style={{ width: size[0], height: size[1] }}>
          <canvas ref={cv} aria-label="Video preview" />
          {guides && <div className="guide" />}
          {!playing && L > 0 && <Handles w={size[0]} h={size[1]} />}
        </div>
      </div>
      <div className="transport">
        <div className="row" style={{ gap: 4 }}><Timecode /><span className="dim num-t" style={{ marginRight: 6 }}>/ {tc(L, s.fps)}</span>
          <Select label="Aspect ratio" value={known?.[0] || a} options={[...(known ? [] : [[a, `${s.width}×${s.height}`]]), ...ASPECTS.map(([v, t]) => [v, t])]} onChange={v => { const [w, h] = v.split('x').map(Number), k = Math.min(s.width, s.height) / 1080; op({ op: 'update_sequence', patch: { width: Math.round(w * k / 2) * 2, height: Math.round(h * k / 2) * 2 } }, 'Change shape') }} /></div>
        <div className="row" style={{ gap: 2 }}>
          <Icon icon={ChevronFirst} label="Go to start" onClick={() => C.seek(0)} /><Icon icon={SkipBack} label="One frame back" onClick={() => C.step(-1)} />
          <button type="button" className="play" disabled={!L} aria-label={playing ? 'Pause' : 'Play'} title={playing ? 'Pause' : 'Play'} onClick={C.toggle}>{playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" style={{ marginLeft: 2 }} />}</button>
          <Icon icon={SkipForward} label="One frame forward" onClick={() => C.step(1)} /><Icon icon={ChevronLast} label="Go to end" onClick={() => C.seek(1e9)} />
        </div>
        <div className="row" style={{ gap: 2 }}>
          <Select label="Playback speed" value={String(playing ? rate : 1)} options={[...new Set(['0.25', '0.5', '1', '1.5', '2', '4', String(playing ? rate : 1)])].map(v => [v, `${v}×`])} onChange={v => play(+v)} />
          <Icon icon={Repeat} label="Loop (uses in and out points)" on={loop} onClick={() => set({ loop: !loop })} />
          <Icon icon={Grid3x3} label="Safe areas" on={guides} onClick={() => set({ guides: !guides })} />
          <Icon icon={Columns2} label="Compare with original colour" on={before} onClick={C.before} />
          <Icon icon={Maximize} label="Full screen" onClick={C.full} />
        </div>
      </div>
    </section>
  )
}

/** Move, scale and rotate directly on the picture; also draws boxes for tracking. */
function Handles({ w, h }) {
  const { playhead, project, draw } = useStore(), s = useSeq(), g = useSelected()
  const x = g.find(q => q.t.kind !== 'audio'), c = x?.c, f = Math.floor(playhead)
  const [P, setP] = useState(null), [r, setR] = useState(null), hold = useRef(false)
  const on = c && c.kind !== 'adjustment' && c.start <= f && c.start + c.dur > f && !x.t.locked
  useEffect(() => { let ok = 1; on ? call('geometry', { clip: c.id, frame: f }).then(p => ok && setP(p), () => {}) : setP(null); return () => { ok = 0 } }, [on, c, f, s.width, s.height, project])
  if (draw) {
    const pt = e => { const b = e.currentTarget.getBoundingClientRect?.() || {}; return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height] }
    return <svg className="over" viewBox={`0 0 ${w} ${h}`} style={{ cursor: 'crosshair' }} onPointerDown={e => {
      const [a, b] = pt(e)
      drag(e, { move: (dx, dy) => setR([Math.min(a, a + dx / w), Math.min(b, b + dy / h), Math.abs(dx / w), Math.abs(dy / h)]), end: moved => { setR(q => { if (moved && q && q[2] > 0.01 && q[3] > 0.01) queueMicrotask(() => { draw.done(q); set({ draw: null }) }); return null }) } })
    }}><rect width={w} height={h} fill="#0004" />{r && <rect className="box" x={r[0] * w} y={r[1] * h} width={r[2] * w} height={r[3] * h} />}</svg>
  }
  if (!on || !P) return null
  const p = P.map(([a, b]) => [a * w, b * h]), t = (f - c.start) / s.fps, T = c.transform, v = k => kfValue(c.kf[k], t, T[k])
  const mid = [(p[0][0] + p[2][0]) / 2, (p[0][1] + p[2][1]) / 2], top = [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2]
  const n = Math.hypot(top[0] - mid[0], top[1] - mid[1]) || 1, rh = [top[0] + ((top[0] - mid[0]) / n) * 22, top[1] + ((top[1] - mid[1]) / n) * 22]
  const put = (o, l) => live('xf', [...Object.entries(o).filter(([k]) => c.kf[k]).map(([k, q]) => ({ op: 'set_kf', id: c.id, prop: k, t, v: q })), ...(Object.keys(o).some(k => !c.kf[k]) ? [{ op: 'update', ids: [c.id], patch: { transform: Object.fromEntries(Object.entries(o).filter(([k]) => !c.kf[k])) } }] : [])], l)
  const move = e => { const x0 = v('x'), y0 = v('y'); drag(e, { move: (dx, dy, q) => { let X = x0 + dx / w, Y = y0 + dy / h; if (!q.altKey) { if (Math.abs(X) < 0.012) X = 0; if (Math.abs(Y) < 0.012) Y = 0 } put({ x: +X.toFixed(4), y: +Y.toFixed(4) }, 'Move picture') } }) }
  const scale = e => { const b = e.currentTarget.ownerSVGElement.getBoundingClientRect(), d0 = Math.hypot(e.clientX - b.left - mid[0], e.clientY - b.top - mid[1]) || 1, s0 = v('scale'); drag(e, { move: (a, d, q) => put({ scale: +clamp(s0 * Math.hypot(q.clientX - b.left - mid[0], q.clientY - b.top - mid[1]) / d0, 0.02, 20).toFixed(4) }, 'Scale') }) }
  const turn = e => { const b = e.currentTarget.ownerSVGElement.getBoundingClientRect(), ang = q => (Math.atan2(q.clientY - b.top - mid[1], q.clientX - b.left - mid[0]) * 180) / Math.PI, a0 = ang(e), r0 = v('rot'); drag(e, { move: (_, __, q) => { let a = r0 + ang(q) - a0; const k = Math.round(a / 45) * 45; if (Math.abs(a - k) < 2.5) a = k; put({ rot: +a.toFixed(1) }, 'Rotate') } }) }
  return (
    <svg className="over" viewBox={`0 0 ${w} ${h}`}>
      <polygon className="box" points={p.map(q => q.join()).join(' ')} onPointerDown={move} onDoubleClick={() => set({ right: c.kind === 'text' ? 'text' : 'transform' })} />
      <line x1={top[0]} y1={top[1]} x2={rh[0]} y2={rh[1]} stroke="var(--blue)" />
      {p.map((q, i) => <rect key={i} className="h" x={q[0] - 5} y={q[1] - 5} width="10" height="10" rx="2" style={{ cursor: i % 2 ? 'nesw-resize' : 'nwse-resize' }} onPointerDown={scale} />)}
      <circle className="h" cx={rh[0]} cy={rh[1]} r="5.5" style={{ cursor: 'grab' }} onPointerDown={turn} />
    </svg>
  )
}
