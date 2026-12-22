// Colour workspace. Values go to the engine, which bakes them into one lookup table for preview and export.
import { useEffect, useRef, useState } from 'react'
import { act, call, clamp, live, nice, op, pickPath, toast, useSeq, useStore } from '../core'
import { Btn, Empty, Section, Seg, Slider, drag, menu } from '../ui'
import * as C from '../commands'

const Z = [0, 0, 0, 0]
export default function Colour({ g, c, adv }) {
  const { boot, before } = useStore(), s = useSeq()
  const L = g.filter(x => ['video', 'image', 'multicam', 'sequence', 'adjustment', 'solid'].includes(x.c.kind)), ids = L.map(x => x.c.id)
  const [ch, setCh] = useState('m'), [hue, setHue] = useState('red')
  if (!ids.length) return <Empty title="Select a video clip or photo"><p>To colour the whole film at once, add an adjustment layer.</p></Empty>
  const G = { ...boot.grade, ...L[0].c.color }, up = (color, l = 'Colour') => live('col', { op: 'update', ids, patch: { color } }, l)
  const S = (k, l, min = -100, max = 100, step = 1, unit = '') => <Slider key={k} label={l} value={G[k]} min={min} max={max} step={step} unit={unit} onChange={v => up({ [k]: v }, l)} />
  const pic = L.filter(x => x.c.kind !== 'adjustment').map(x => x.c.id)
  const lut = async () => { const p = await pickPath(['cube']); if (!p) return; if (typeof p !== 'string') return toast('LUT files can be loaded in the desktop app.', 'error'); const r = await act('lut.check', { path: p }); if (r) up({ lut: r.path, lut_intensity: 1 }, 'LUT') }
  const refs = s.tracks.filter(t => t.kind === 'video').flatMap(t => t.clips).filter(x => ['video', 'image'].includes(x.kind) && !ids.includes(x.id))
  return <>
    {adv && <Scopes />}
    <div className="row wrap"><Btn small kind="primary" disabled={!pic.length} onClick={() => act('colour.auto', { ids: pic }, 'Colour corrected')}>Auto correct</Btn><Btn small disabled={!pic.length} onClick={() => act('colour.auto', { ids: pic, only: 'wb' }, 'White balance set')}>Auto white balance</Btn><Btn small disabled={!pic.length || !refs.length} title="Make this clip look like another" onClick={e => menu(e, refs.slice(0, 40).map(r => [`Match ${r.name || 'clip'} at ${(r.start / s.fps).toFixed(1)} s`, () => act('colour.match', { reference: r.id, ids: pic }, 'Colours matched')]))}>Match…</Btn><Btn small kind={before ? 'primary' : ''} onClick={C.before}>Before</Btn><Btn small kind="ghost" onClick={() => op({ op: 'update', ids, patch: { color: {} } }, 'Reset colour')}>Reset</Btn></div>
    <Section title="Looks"><div className="tiles">{Object.entries(boot.looks).map(([n, l]) => <button type="button" className="tile" key={n} onClick={() => op([{ op: 'update', ids, patch: { color: {} } }, { op: 'update', ids, patch: { color: l } }], `Look: ${n}`)}>{n}</button>)}</div></Section>
    <Section title="Light">{S('exposure', 'Exposure', -4, 4, 0.05)}{S('brightness', 'Brightness')}{S('contrast', 'Contrast')}{S('highlights', 'Highlights')}{S('shadows', 'Shadows')}{adv && <>{S('whites', 'Whites')}{S('blacks', 'Blacks')}{S('gamma', 'Gamma')}</>}</Section>
    <Section title="Colour">{S('temperature', 'Warmth')}{S('tint', 'Tint')}{S('saturation', 'Saturation')}{S('vibrance', 'Vibrance')}</Section>
    {adv && <>
      <Section title="Colour wheels"><div className="wheels">{[['lift', 'Shadows'], ['mid', 'Midtones'], ['gain', 'Highlights']].map(([k, l]) => <Wheel key={k} label={l} v={G[k] || Z} onChange={v => up({ [k]: v }, l)} />)}</div></Section>
      <Section title="Curves" side={<Btn small kind="ghost" onClick={() => up({ curves: { ...G.curves, [ch]: [] } }, 'Reset curve')}>Reset</Btn>}><Seg label="Channel" value={ch} onChange={setCh} options={[['m', 'All'], ['r', 'Red'], ['g', 'Green'], ['b', 'Blue']]} /><Curves pts={G.curves?.[ch] || []} color={{ m: 'var(--fg)', r: '#f0686b', g: '#46c58a', b: '#5b9dff' }[ch]} onChange={p => up({ curves: { ...boot.grade.curves, ...G.curves, [ch]: p } }, 'Curve')} /><small>Click to add a point. Double-click a point to remove it.</small></Section>
      <Section title="Single colours" open={false}><div className="row" style={{ gap: 5 }}>{Object.entries(boot.hues).map(([h, d]) => <button type="button" key={h} aria-label={nice(h)} aria-pressed={hue === h} title={nice(h)} onClick={() => setHue(h)} style={{ width: 22, height: 22, borderRadius: '50%', background: `hsl(${d} 75% 52%)`, boxShadow: hue === h ? '0 0 0 2px var(--c2), 0 0 0 4px var(--fg)' : 'none' }} />)}</div>{['Hue', 'Saturation', 'Lightness'].map((l, i) => { const v = G.hsl?.[hue] || [0, 0, 0]; return <Slider key={l} label={l} value={v[i]} min={i ? -100 : -60} max={i ? 100 : 60} onChange={x => up({ hsl: { ...G.hsl, [hue]: v.map((q, k) => (k === i ? x : q)) } }, `${nice(hue)} ${l.toLowerCase()}`)} /> })}</Section>
      <Section title="Saturation per hue" open={false}><HueCurve pts={G.hue_sat || []} onChange={p => up({ hue_sat: p }, 'Saturation curve')} /></Section>
      <Section title="LUT" open={!!G.lut}><div className="row"><Btn small onClick={lut}>Load .cube file</Btn>{G.lut && <><span className="grow ell">{G.lut.split(/[\\/]/).pop()}</span><Btn small kind="ghost" onClick={() => up({ lut: null }, 'Remove LUT')}>Remove</Btn></>}</div>{G.lut && <Slider label="Strength" value={Math.round(G.lut_intensity * 100)} def={100} unit="%" onChange={v => up({ lut_intensity: v / 100 }, 'LUT strength')} />}</Section>
      {G.match && <Section title="Shot match"><Slider label="Strength" value={Math.round(G.match.strength * 100)} def={80} unit="%" onChange={v => up({ match: { ...G.match, strength: v / 100 } }, 'Match strength')} /><Btn small onClick={() => up({ match: null }, 'Remove match')}>Remove match</Btn></Section>}
    </>}
  </>
}

function Wheel({ label, v, onChange }) { // [r, g, b, luma]; offsets around the wheel sum to zero
  const R = 0.35, a = v[0] - (v[1] + v[2]) / 2, b = (v[1] - v[2]) * 0.866, x = clamp(a / R / 1.5, -1, 1), y = clamp(b / R / 1.5, -1, 1)
  const put = (X, Y) => { const n = Math.hypot(X, Y), k = n > 1 ? 1 / n : 1; X *= k * R; Y *= k * R; onChange([X, -X / 2 + Y * 0.866, -X / 2 - Y * 0.866].map(q => +q.toFixed(4)).concat(v[3])) }
  return <div className="wheel"><span>{label}</span><div className="disc" tabIndex={0} role="slider" aria-label={`${label} colour`} aria-valuetext={`${x.toFixed(2)}, ${y.toFixed(2)}`} aria-valuenow={0} onDoubleClick={() => onChange([0, 0, 0, v[3]])}
    onKeyDown={e => { const d = { ArrowLeft: [-0.03, 0], ArrowRight: [0.03, 0], ArrowUp: [0, 0.03], ArrowDown: [0, -0.03] }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); put(x + d[0], y + d[1]) } }}
    onPointerDown={e => { const x0 = x, y0 = y, w = e.currentTarget.clientWidth / 2; drag(e, { move: (dx, dy, q) => { const f = q.shiftKey ? 1 : 0.4; put(x0 + (dx / w) * f, y0 - (dy / w) * f) } }) }}><i style={{ left: `${50 + x * 46}%`, top: `${50 - y * 46}%` }} /></div>
    <input type="range" aria-label={`${label} brightness`} min={-0.5} max={0.5} step={0.01} value={v[3]} style={{ '--a': `${Math.min(50, 50 + v[3] * 100)}%`, '--b': `${Math.max(50, 50 + v[3] * 100)}%` }} onChange={e => onChange([v[0], v[1], v[2], +e.target.value])} onDoubleClick={() => onChange([v[0], v[1], v[2], 0])} /></div>
}

function spline(P) { // monotone cubic, the same shape as the engine uses
  const n = P.length
  if (n < 2) return x => x
  const h = [], d = [], m = []
  for (let i = 0; i < n - 1; i++) { h[i] = Math.max(1e-6, P[i + 1][0] - P[i][0]); d[i] = (P[i + 1][1] - P[i][1]) / h[i] }
  m[0] = d[0]; m[n - 1] = d[n - 2]
  for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (3 * (h[i - 1] + h[i])) / ((2 * h[i] + h[i - 1]) / d[i - 1] + (h[i] + 2 * h[i - 1]) / d[i])
  return x => { if (x <= P[0][0]) return P[0][1]; if (x >= P[n - 1][0]) return P[n - 1][1]; let i = 0; while (x > P[i + 1][0]) i++; const t = (x - P[i][0]) / h[i]; return (2 * t ** 3 - 3 * t ** 2 + 1) * P[i][1] + (t ** 3 - 2 * t ** 2 + t) * h[i] * m[i] + (-2 * t ** 3 + 3 * t ** 2) * P[i + 1][1] + (t ** 3 - t ** 2) * h[i] * m[i + 1] }
}
function Curves({ pts, onChange, color }) {
  const P = pts.length >= 2 ? pts : [[0, 0], [1, 1]], ref = useRef(), W = 270, H = 200, f = spline(P)
  const at = e => { const r = ref.current.getBoundingClientRect(); return [clamp((e.clientX - r.left) / r.width, 0, 1), clamp(1 - (e.clientY - r.top) / r.height, 0, 1)] }
  const grab = (e, i, base) => { e.stopPropagation(); drag(e, { move: (_, __, q) => { const [x, y] = at(q), n = base.map(p => [...p]); const lo = i ? n[i - 1][0] + 0.02 : 0, hi = i < n.length - 1 ? n[i + 1][0] - 0.02 : 1; n[i] = [+(i === 0 || i === n.length - 1 ? clamp(x, lo, hi) : clamp(x, lo, hi)).toFixed(3), +y.toFixed(3)]; onChange(n) } }) }
  const add = e => { const [x, y] = at(e), n = [...P, [+x.toFixed(3), +y.toFixed(3)]].sort((a, b) => a[0] - b[0]); if (P.some(p => Math.abs(p[0] - x) < 0.02)) return; onChange(n); grab(e, n.findIndex(p => p[0] === +x.toFixed(3)), n) }
  return <svg ref={ref} className="curve" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" onPointerDown={add}>{[1, 2, 3].map(i => <path key={i} d={`M${(W * i) / 4} 0V${H}M0 ${(H * i) / 4}H${W}`} stroke="var(--line)" />)}<path d={`M0 ${H}L${W} 0`} stroke="var(--line2)" strokeDasharray="3 4" /><path d={'M' + Array.from({ length: 91 }, (_, i) => `${(i / 90) * W} ${(1 - clamp(f(i / 90), 0, 1)) * H}`).join('L')} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />{P.map((p, i) => <circle key={i} cx={p[0] * W} cy={(1 - p[1]) * H} r="5" fill="var(--c1)" stroke={color} strokeWidth="2" style={{ cursor: 'grab' }} onPointerDown={e => grab(e, i, P)} onDoubleClick={e => { e.stopPropagation(); P.length > 2 && i > 0 && i < P.length - 1 && onChange(P.filter((_, k) => k !== i)) }} />)}</svg>
}
const HUES = [0, 30, 60, 120, 180, 230, 275, 320]
function HueCurve({ pts, onChange }) {
  const val = h => pts.find(p => p[0] === h)?.[1] ?? 1
  return <div className="row" style={{ height: 96, alignItems: 'stretch', gap: 4 }}>{HUES.map(h => <label key={h} style={{ flex: 1, display: 'grid', gridTemplateRows: '1fr 4px', gap: 4, justifyItems: 'center' }}><input type="range" className="v" aria-label={`Saturation at hue ${h}`} style={{ writingMode: 'vertical-lr', direction: 'rtl', width: 18, height: '100%' }} min={0} max={2} step={0.02} value={val(h)} onChange={e => onChange(HUES.map(q => [q, q === h ? +e.target.value : val(q)]))} onDoubleClick={() => onChange(HUES.map(q => [q, q === h ? 1 : val(q)]))} /><i style={{ width: '100%', background: `hsl(${h} 75% 52%)`, borderRadius: 2 }} /></label>)}</div>
}

const un64 = b => Uint8Array.from(atob(b), c => c.charCodeAt(0))
function Scopes() {
  const { playhead, project, playing } = useStore(), [kind, setKind] = useState('wave'), [d, setD] = useState(null), ref = useRef(), f = Math.floor(playhead)
  useEffect(() => { if (playing) return; let on = 1; const t = setTimeout(() => call('scopes', { frame: f }).then(r => on && setD(r), () => {}), 120); return () => { on = 0; clearTimeout(t) } }, [f, project, playing])
  useEffect(() => {
    const c = ref.current; if (!c || !d) return
    const x = c.getContext('2d'), img = (a, w, h, tint) => { const o = document.createElement('canvas'); o.width = w; o.height = h; const I = new ImageData(w, h); for (let i = 0; i < a.length; i++) { const v = Math.min(255, a[i] * 1.5); I.data[i * 4] = v * tint[0]; I.data[i * 4 + 1] = v * tint[1]; I.data[i * 4 + 2] = v * tint[2]; I.data[i * 4 + 3] = 255 } o.getContext('2d').putImageData(I, 0, 0); return o }
    const lines = () => { x.strokeStyle = '#ffffff1c'; for (let i = 1; i < 4; i++) { x.beginPath(); x.moveTo(0, (c.height * i) / 4); x.lineTo(c.width, (c.height * i) / 4); x.stroke() } }
    c.width = 512; c.height = kind === 'vector' ? 300 : 220
    x.fillStyle = '#07090b'; x.fillRect(0, 0, c.width, c.height)
    if (kind === 'wave') { x.drawImage(img(un64(d.wave), 256, 128, [0.75, 1, 0.85]), 0, 0, 512, 220); lines() }
    if (kind === 'parade') { d.parade.forEach((p, i) => x.drawImage(img(un64(p), 256, 128, [[1, 0.35, 0.35], [0.35, 1, 0.45], [0.4, 0.6, 1]][i]), i * 171, 0, 168, 220)); lines() }
    if (kind === 'hist') { x.globalCompositeOperation = 'lighter'; ['#d04a4a', '#3fae62', '#4a78e0'].forEach((k, i) => { const h = d.hist[i], m = Math.max(...h.slice(2, 254), 1); x.fillStyle = k; x.beginPath(); x.moveTo(0, 220); h.forEach((v, n) => x.lineTo(n * 2, 220 - Math.min(1, Math.sqrt(v / m)) * 210)); x.lineTo(512, 220); x.fill() }); x.globalCompositeOperation = 'source-over' }
    if (kind === 'vector') { x.drawImage(img(un64(d.vector), 128, 128, [1, 1, 1]), 106, 0, 300, 300); x.strokeStyle = '#ffffff2a'; x.beginPath(); x.arc(256, 150, 148, 0, 7); x.moveTo(256, 0); x.lineTo(256, 300); x.moveTo(106, 150); x.lineTo(406, 150); x.stroke(); x.strokeStyle = '#e8b04a90'; x.beginPath(); x.moveTo(256, 150); x.lineTo(256 - 80, 150 - 124); x.stroke() }
  }, [d, kind])
  return <div className="col" style={{ gap: 6 }}><Seg label="Scope" value={kind} onChange={setKind} options={[['wave', 'Waveform'], ['parade', 'RGB parade'], ['hist', 'Histogram'], ['vector', 'Vectorscope']]} /><canvas ref={ref} className="scope" aria-label={`${kind} scope`} /></div>
}
