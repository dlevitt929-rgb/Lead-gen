import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeftRight, AudioWaveform, Eye, EyeOff, Film, Headphones, Lock, LockOpen, Magnet, MapPin, Maximize2, Mic, MousePointer2, MoveHorizontal, Plus, Scissors, SlidersHorizontal, SplitSquareHorizontal, Square, StretchHorizontal, Trash2, Volume2, VolumeX, ZoomIn, ZoomOut } from 'lucide-react'
import { act, cEnd, clamp, clipMedia, clock, cx, get, op, seqLen, set, span, toast, url, useSeq, useStore, importFiles } from '../core'
import * as C from '../commands'
import { keyFor } from '../shortcuts'
import { Btn, Icon, ask, drag, menu } from '../ui'

const HEAD = 132, TOP = 24, STORY = 16
/** Top layer first, like a stack of paper; sound below. */
export const rowsOf = s => { const v = s.tracks.filter(t => t.kind !== 'audio'); return [...v].reverse().concat(s.tracks.filter(t => t.kind === 'audio')) }
const H = t => (t.kind === 'text' ? 30 : t.kind === 'audio' ? 48 : 62)
const TOOLS = [['select', 'Select', MousePointer2, 'tsel'], ['razor', 'Razor', Scissors, 'trazor'], ['ripple', 'Ripple trim', StretchHorizontal, 'tripple'], ['roll', 'Rolling trim', SplitSquareHorizontal, 'troll'], ['slip', 'Slip', AudioWaveform, 'tslip'], ['slide', 'Slide', MoveHorizontal, 'tslide']]

export default function Timeline() {
  const s = useSeq(), { tool, snap, zoom, project, recording, settings, cached } = useStore()
  const body = useRef(), [view, setView] = useState([0, 1200]), [line, setLine] = useState(null), [dr, setDr] = useState(null), [box, setBox] = useState(null), [over, setOver] = useState(null)
  const rows = rowsOf(s), topOf = i => rows.slice(0, i).reduce((q, x) => q + H(x), 0)
  const adv = settings.mode === 'advanced', ppf = zoom / s.fps, L = seqLen(s)
  const sections = s.info?.sections || [], story = sections.length ? STORY : 0
  const W = Math.max(view[1] - HEAD, L * ppf + 400)
  const scroll = useCallback(() => { const b = body.current; if (b) setView(v => (Math.abs(v[0] - b.scrollLeft) > 60 || v[1] !== b.clientWidth ? [b.scrollLeft, b.clientWidth] : v)) }, [])
  useLayoutEffect(() => { const o = new ResizeObserver(scroll); o.observe(body.current); return () => o.disconnect() }, [])
  const oldZ = useRef(zoom)
  useLayoutEffect(() => { // keep the playhead still while zooming
    const b = body.current, p = get().playhead / s.fps, x = p * oldZ.current - b.scrollLeft
    if (oldZ.current !== zoom) { b.scrollLeft = p * zoom - (x > 0 && x < b.clientWidth - HEAD ? x : (b.clientWidth - HEAD) / 2); oldZ.current = zoom; scroll() }
  }, [zoom])
  useEffect(() => useStore.subscribe((n, o) => { // follow the playhead
    if (n.playhead === o.playhead) return
    const b = body.current, x = n.playhead * ppf
    if (b && (x < b.scrollLeft || x > b.scrollLeft + b.clientWidth - HEAD - 20)) b.scrollLeft = Math.max(0, x - (n.playing ? 60 : (b.clientWidth - HEAD) / 2))
  }), [ppf])
  useEffect(() => { const b = body.current, w = e => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); C.zoomBy(Math.exp(-e.deltaY / 300)) } else if (e.shiftKey && !e.deltaX) { e.preventDefault(); b.scrollLeft += e.deltaY } }; b.addEventListener('wheel', w, { passive: false }); return () => b.removeEventListener('wheel', w) }, [])

  const snapTo = (frames, skip) => { // -> [offset to add, frame of the guide line]
    if (!get().snap) return [0, null]
    const pts = [0, Math.floor(get().playhead), ...s.markers.map(m => m.f), ...[s.mark_in, s.mark_out].filter(x => x != null), ...s.tracks.flatMap(t => t.clips.filter(c => !skip.has(c.id)).flatMap(c => [c.start, cEnd(c)]))]
    let best = [8 / ppf, 0, null]
    for (const f of frames) for (const p of pts) if (Math.abs(p - f) < best[0]) best = [Math.abs(p - f), p - f, p]
    return [best[1], best[2]]
  }
  const linked = ids => { const k = new Set(ids), l = new Set(s.tracks.flatMap(t => t.clips).filter(c => k.has(c.id) && c.link).map(c => c.link)); return new Set(s.tracks.flatMap(t => t.clips).filter(c => k.has(c.id) || l.has(c.link)).map(c => c.id)) }
  const frameAt = e => { const b = body.current.getBoundingClientRect(); return (e.clientX - b.left - HEAD + body.current.scrollLeft) / ppf }
  const laneAt = y => document.elementsFromPoint(body.current.getBoundingClientRect().left + HEAD + 4, y).find(n => n.dataset?.lane)?.dataset.lane

  const press = (e, t, c, edge) => {
    e.stopPropagation()
    if (e.button) return
    C.pause()
    let sel = get().sel
    if (tool === 'razor') { const f = Math.round(frameAt(e)), [o] = snapTo([f], new Set()); return op({ op: 'split', frame: f + Math.round(o), ids: [c.id] }, 'Split') }
    if (e.ctrlKey || e.metaKey || e.shiftKey) sel = sel.includes(c.id) ? sel.filter(i => i !== c.id) : [...sel, c.id]
    else if (!sel.includes(c.id)) sel = [c.id]
    set({ sel, selMarker: null })
    if (t.locked || !sel.includes(c.id)) return
    const solo = e.altKey, set_ = solo ? new Set(sel) : linked(sel), end = l => { setDr(null); setLine(null); l && l() }
    if (edge) {
      const mode = ['ripple', 'roll'].includes(tool) ? tool : 'normal', at = edge === 'l' ? c.start : cEnd(c), ids = linked([c.id])
      let d = 0
      return drag(e, { move: dx => { d = Math.round(dx / ppf); const [o, p] = snapTo([at + d], ids); d += Math.round(o); d = edge === 'l' ? Math.min(d, c.dur - 1) : Math.max(d, 1 - c.dur); setLine(p); setDr({ kind: 'trim', ids, edge, d, text: `${d > 0 ? '+' : ''}${(d / s.fps).toFixed(2)} s` }) }, end: m => end(() => m && d && op({ op: 'trim', id: c.id, edge, delta: d, mode, linked: !solo }, mode === 'normal' ? 'Trim' : `${mode === 'roll' ? 'Rolling' : 'Ripple'} trim`)) })
    }
    let d = 0, tr = 0
    if (tool === 'slip') return drag(e, { move: dx => { d = -dx / ppf / s.fps * c.speed; setDr({ kind: 'slip', ids: set_, text: `${d > 0 ? '+' : ''}${d.toFixed(2)} s` }) }, end: m => end(() => m && op({ op: 'slip', id: c.id, secs: d }, 'Slip')) })
    if (tool === 'slide') return drag(e, { move: dx => { d = Math.round(dx / ppf); setDr({ kind: 'move', ids: linked([c.id]), d, tr: 0 }) }, end: m => end(() => m && d && op({ op: 'slide', id: c.id, delta: d }, 'Slide')) })
    const all = s.tracks.flatMap(x => x.clips).filter(x => set_.has(x.id)), min = Math.min(...all.map(x => x.start)), fam = s.tracks.filter(x => (x.kind === 'audio') === (t.kind === 'audio')), y0 = fam.indexOf(t)
    drag(e, {
      move: (dx, _, q) => {
        d = Math.max(-min, Math.round(dx / ppf))
        const [o, p] = snapTo([c.start + d, cEnd(c) + d], set_)
        d = Math.max(-min, d + Math.round(o))
        const i = fam.findIndex(x => x.id === laneAt(q.clientY))
        tr = i >= 0 && !fam[i].locked ? i - y0 : 0
        setLine(p)
        setDr({ kind: 'move', ids: set_, d, tr, of: t.kind, main: new Set(sel), ripple: q.ctrlKey || q.metaKey })
      },
      end: (m, q) => end(() => { if (m && (d || tr)) op(tr ? [...(d ? [{ op: 'move', ids: sel, delta: d, linked: !solo }] : []), { op: 'move', ids: sel.filter(i => t.kind === 'audio' || s.tracks.find(x => x.clips.some(z => z.id === i))?.kind !== 'audio'), track_delta: tr, linked: false }] : { op: 'move', ids: sel, delta: d, linked: !solo, ripple: !!(q?.ctrlKey || q?.metaKey) }, 'Move'); else if (!m && !e.shiftKey && !e.ctrlKey && !e.metaKey) set({ sel: [c.id] }) }),
    })
  }
  const scrub = e => { if (e.button) return; C.pause(); const go = q => { const f = Math.max(0, Math.round(frameAt(q))), [o] = q.shiftKey ? snapTo([f], new Set()) : [0]; C.seek(f + Math.round(o)) }; go(e); drag(e, { move: (_, __, q) => go(q) }) }
  const empty = e => {
    if (e.button) return
    const r = body.current.getBoundingClientRect(), x0 = e.clientX - r.left + body.current.scrollLeft, y0 = e.clientY - r.top + body.current.scrollTop
    if (!e.shiftKey) set({ sel: [], selMarker: null })
    drag(e, {
      move: (dx, dy, q) => { const X = Math.min(x0, x0 + dx), Y = Math.min(y0, y0 + dy), w = Math.abs(dx), h = Math.abs(dy); setBox([X, Y, w, h]); const a = (X - HEAD) / ppf, b = (X + w - HEAD) / ppf; let y = TOP + story; const hit = []; for (const t of rows) { if (y + H(t) > Y && y < Y + h && !t.locked) t.clips.forEach(c => c.start < b && cEnd(c) > a && hit.push(c.id)); y += H(t) } set({ sel: hit }) },
      end: m => { setBox(null); if (!m) C.seek(frameAt(e)) },
    })
  }
  const dropOn = async (e, t) => {
    e.preventDefault(); setOver(null)
    const f0 = Math.max(0, Math.round(frameAt(e))), [o] = snapTo([f0], new Set()), f = f0 + Math.round(o), d = e.dataTransfer.getData('cutiq')
    if (e.dataTransfer.files.length) { const ids = await importFiles([...e.dataTransfer.files]); return addMedia(ids, f, t) }
    if (!d) return
    const x = JSON.parse(d)
    if (x.media) addMedia(x.media, f, t)
    else if (x.clip) op({ op: 'add_clip', track: t.kind === 'audio' ? undefined : t.id, clip: { ...x.clip, start: f, dur: Math.round(4 * s.fps) } }, 'Add clip')
    else { const c = t.clips.find(c => c.start <= f0 && cEnd(c) > f0); if (!c) return toast('Drop this on a clip.'); x.effect ? op({ op: 'add_effect', ids: [c.id], type: x.effect }, 'Add effect') : op({ op: 'set_transition', id: c.id, transition: { type: x.transition, dur: Math.round(s.fps / 2) } }, 'Add transition') ; set({ sel: [c.id] }) }
  }
  const [vis0, vis1] = [(view[0] - 600) / ppf, (view[0] + view[1] + 600) / ppf]
  return (
    <section className="tl" aria-label="Timeline">
      <div className="tlbar" role="toolbar" aria-label="Timeline tools">
        {TOOLS.filter(t => adv || ['select', 'razor'].includes(t[0])).map(([id, l, I, k]) => <Icon key={id} icon={I} label={`${l} (${keyFor(k)})`} on={tool === id} onClick={() => C.tool(id)} />)}
        <span className="vsep" />
        <Btn small kind="ghost" icon={Scissors} title={`Split (${keyFor('split')})`} onClick={C.split}>Split</Btn>
        <Btn small kind="ghost" icon={Trash2} title={`Delete (${keyFor('del')})`} onClick={() => C.remove(false)}>Delete</Btn>
        <Btn small kind="ghost" icon={ArrowLeftRight} title={`Delete and close the gap (${keyFor('ripple')})`} onClick={() => C.remove(true)}>Close gap</Btn>
        <span className="vsep" />
        <Icon icon={Magnet} label={`Snapping (${keyFor('snap')})`} on={snap} onClick={() => set({ snap: !snap })} />
        <Icon icon={MapPin} label={`Add marker (${keyFor('marker')})`} onClick={C.marker} />
        <Btn small kind={recording ? 'danger' : 'ghost'} icon={recording ? Square : Mic} onClick={C.voiceOver}>{recording ? <Elapsed at={recording} /> : 'Voice-over'}</Btn>
        <Btn small kind="ghost" icon={Plus} onClick={e => menu(e, [['Video track', () => op({ op: 'add_track', kind: 'video' }, 'Add track')], ['Text track', () => op({ op: 'add_track', kind: 'text' }, 'Add track')], ['Audio track', () => op({ op: 'add_track', kind: 'audio' }, 'Add track')], null, ['Adjustment layer', () => C.addClip({ kind: 'adjustment', name: 'Adjustment' }, 'Add adjustment layer', 5)], ['Colour background', () => C.addClip({ kind: 'solid', name: 'Colour', fill: '#1b2430' }, 'Add background', 5)]])}>Add</Btn>
        <span className="grow" />
        <Btn small kind="ghost" icon={SlidersHorizontal} onClick={() => set({ bottom: 'mixer' })}>Mixer</Btn>
        <span className="vsep" />
        <Icon icon={ZoomOut} label="Zoom out" onClick={() => C.zoomBy(1 / 1.4)} />
        <input type="range" aria-label="Timeline zoom" min={0} max={100} value={(Math.log(zoom) / Math.log(1200)) * 100} style={{ '--b': `${(Math.log(zoom) / Math.log(1200)) * 100}%` }} onChange={e => set({ zoom: 1200 ** (e.target.value / 100) })} />
        <Icon icon={ZoomIn} label="Zoom in" onClick={() => C.zoomBy(1.4)} /><Icon icon={Maximize2} label={`Fit (${keyFor('zfit')})`} onClick={C.fit} />
      </div>
      <div className={cx('tlbody', `t-${tool}`)} ref={body} onScroll={scroll}>
        <div className="tlin" style={{ width: HEAD + W }}>
          <div className="heads" style={{ width: HEAD }}><div className="corner">{s.tracks.length} tracks</div>{story > 0 && <div className="corner story">Story</div>}{rows.map((t, i) => <Head key={t.id} t={t} up={i > 0 && (rows[i - 1].kind === 'audio') === (t.kind === 'audio')} down={i < rows.length - 1 && (rows[i + 1].kind === 'audio') === (t.kind === 'audio')} />)}</div>
          <div className="lanes" onPointerDown={empty}>
            <Ruler s={s} ppf={ppf} width={view[1] - HEAD} left={view[0]} onPointerDown={e => { e.stopPropagation(); scrub(e) }} cached={cached} />
            {story > 0 && <div className="story" onPointerDown={e => e.stopPropagation()}>{sections.map((x, i) => <button type="button" key={i} className={x.name} title={`${x.name}: options`} style={{ left: x.a * ppf, width: Math.max(3, (x.b - x.a) * ppf - 2) }} onClick={e => menu(e, [['Go to this section', () => C.seek(x.a)], ['Select its clips', () => set({ sel: s.tracks.flatMap(t => t.clips.filter(c => c.start < x.b && cEnd(c) > x.a).map(c => c.id)) })], ['Find a better version', () => act('auto.regenerate', { a: x.a, b: x.b }, 'Looking for a better section')], null, ['Remove this section', () => op({ op: 'remove_range', a: x.a, b: x.b, ripple: true }, 'Remove section'), { danger: true }]])}>{x.name}</button>)}</div>}
            {rows.map((t, i) => <div key={t.id} data-lane={t.id} className={cx('lane', t.locked && 'locked', over === t.id && 'drop')} style={{ height: H(t) }} onDragOver={e => { e.preventDefault(); setOver(t.id) }} onDragLeave={() => setOver(null)} onDrop={e => dropOn(e, t)}
              onContextMenu={e => menu(e, [['Paste here', async () => { C.seek(frameAt(e)); C.paste() }, { disabled: !get().clipboard, key: keyFor('paste') }], ['Close this gap', () => { const f = frameAt(e), a = Math.max(0, ...t.clips.filter(c => cEnd(c) <= f).map(cEnd)), n = t.clips.filter(c => c.start > f).map(c => c.start); n.length ? op({ op: 'remove_range', a, b: Math.min(...n), ripple: true }, 'Close gap') : toast('There is no clip after this gap.') }], ['Add track', () => op({ op: 'add_track', kind: t.kind }, 'Add track')]])}>
              {t.clips.map(c => {
                const m = dr && dr.ids.has(c.id), mv = m && dr.kind === 'move', a = c.start + (mv ? dr.d : m && dr.kind === 'trim' && dr.edge === 'l' ? dr.d : 0), n = c.dur + (m && dr.kind === 'trim' ? (dr.edge === 'l' ? -dr.d : dr.d) : 0)
                if ((a > vis1 || a + n < vis0) && !m) return null
                const oy = mv && dr.tr && dr.main.has(c.id) && (t.kind === 'audio') === (dr.of === 'audio') ? topOf(clamp(i + (t.kind === 'audio' ? dr.tr : -dr.tr), 0, rows.length - 1)) - topOf(i) : 0
                return <Clip key={c.id} c={c} t={t} x={a * ppf} w={Math.max(2, n * ppf)} oy={oy} h={H(t)} fps={s.fps} p={project} press={press} tip={m && dr.text} music={t.role === 'music'} />
              })}
            </div>)}
            {!L && <div className="empty" style={{ pointerEvents: 'none', position: 'absolute', inset: `${TOP}px 0 0`, width: view[1] - HEAD }}><Film size={24} strokeWidth={1.4} /><b>Drag clips here</b><p>Or select media on the left and choose Add to timeline.</p></div>}
            {line != null && <div className="snapl" style={{ left: line * ppf }} />}
            <Playhead ppf={ppf} />
          </div>
          {box && <div className="marquee" style={{ left: box[0], top: box[1], width: box[2], height: box[3] }} />}
        </div>
      </div>
    </section>
  )
}
export async function addMedia(ids, f = Math.floor(get().playhead), t) {
  const { project } = get(), ops = []
  const main = project.sequences[project.active].tracks.find(x => x.kind === 'video'), clash = !t && main?.clips.some(c => cEnd(c) > f)
  let at = clash && ids.some(i => project.media[i]?.kind !== 'audio') ? Math.max(...main.clips.map(cEnd)) : f // never write over existing work unless something is dropped there
  const fps = project.sequences[project.active].fps
  for (const i of ids) { const m = get().project.media[i]; if (!m) continue; const ok = t && !t.locked && (m.kind === 'audio') === (t.kind === 'audio') && t.kind !== 'text'; ops.push({ op: 'add_media', media: i, start: at, ...(ok ? { track: t.id } : {}) }); at += Math.round((m.kind === 'image' ? 4 : m.duration) * fps) }
  if (ops.length) { const r = await op(ops, ops.length > 1 ? 'Add clips' : 'Add clip'); if (r) C.fit(); return r }
}
const Elapsed = ({ at }) => { const [, r] = useState(0); useEffect(() => { const i = setInterval(() => r(x => x + 1), 250); return () => clearInterval(i) }, []); return `Stop ${clock((Date.now() - at) / 1000)}` }
const Playhead = ({ ppf }) => { const f = useStore(s => s.playhead); return <div className="phead" style={{ transform: `translateX(${f * ppf}px)` }} /> }

function Head({ t, up: canUp, down: canDown }) {
  const on = useStore(x => x.sel.some(id => t.clips.some(c => c.id === id)))
  const up = (patch, l) => op({ op: 'update_track', id: t.id, patch }, l)
  const more = e => menu(e, [['Rename…', async () => { const name = await ask('Rename track', t.name); if (name) up({ name }, 'Rename track') }], ['Select all clips', () => set({ sel: t.clips.map(c => c.id) })], t.kind === 'audio' && [t.duck ? 'Stop lowering under speech' : 'Lower under speech', () => up({ duck: !t.duck }, 'Ducking')], null, ['Move up', () => op({ op: 'move_track', id: t.id, delta: t.kind === 'audio' ? -1 : 1 }, 'Move track'), { disabled: !canUp }], ['Move down', () => op({ op: 'move_track', id: t.id, delta: t.kind === 'audio' ? 1 : -1 }, 'Move track'), { disabled: !canDown }], ['Add track of this kind', () => op({ op: 'add_track', kind: t.kind }, 'Add track')], ['Delete track', () => op({ op: 'remove_track', id: t.id }, 'Delete track'), { danger: true }]])
  return <div className={cx('head', on && 'sel')} style={{ height: H(t) }} onContextMenu={more}>
    <button type="button" className="n ell" title={`${t.name}: options`} onClick={more}>{t.name}</button>
    {t.kind === 'audio' ? <><Icon size={13} icon={Headphones} label={`Solo ${t.name}`} on={t.solo} className={t.solo && 'alert'} onClick={() => up({ solo: !t.solo }, 'Solo')} /><Icon size={13} icon={t.muted ? VolumeX : Volume2} label={`${t.muted ? 'Unmute' : 'Mute'} ${t.name}`} className={t.muted && 'on alert'} onClick={() => up({ muted: !t.muted }, 'Mute')} /></> : <Icon size={13} icon={t.hidden ? EyeOff : Eye} label={`${t.hidden ? 'Show' : 'Hide'} ${t.name}`} className={t.hidden && 'on alert'} onClick={() => up({ hidden: !t.hidden }, 'Hide track')} />}
    <Icon size={13} icon={t.locked ? Lock : LockOpen} label={`${t.locked ? 'Unlock' : 'Lock'} ${t.name}`} className={t.locked && 'on alert'} onClick={() => up({ locked: !t.locked }, 'Lock track')} />
  </div>
}

function Ruler({ s, ppf, width, left, cached, ...p }) {
  const ref = useRef(), pps = ppf * s.fps, selM = useStore(x => x.selMarker)
  useLayoutEffect(() => {
    const c = ref.current, d = devicePixelRatio || 1, x = c.getContext('2d')
    const paint = () => {
      const l = c.closest('.tlbody').scrollLeft
      c.width = width * d; c.height = TOP * d
      x.scale(d, d); x.clearRect(0, 0, width, TOP)
      if (s.mark_in != null || s.mark_out != null) { const a = (s.mark_in ?? 0) * ppf - l, b = (s.mark_out ?? seqLen(s)) * ppf - l; x.fillStyle = '#3d8bff30'; x.fillRect(a, 0, b - a, TOP); x.fillStyle = '#3d8bff'; s.mark_in != null && x.fillRect(a, 0, 2, TOP); s.mark_out != null && x.fillRect(b - 2, 0, 2, TOP) }
      const steps = [1 / s.fps, 2 / s.fps, 5 / s.fps, 10 / s.fps, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600], st = steps.find(q => q * pps >= 74) || 7200
      x.font = '10.5px Inter'; x.fillStyle = '#7b8694'; x.strokeStyle = '#353d48'
      for (let i = Math.floor(l / pps / st); i * st * pps < l + width; i++) { const t = i * st, X = Math.round(t * pps - l) + 0.5; if (t < 0) continue; x.beginPath(); x.moveTo(X, 14); x.lineTo(X, TOP); for (let k = 1; k < 5; k++) { const q = X + (k * st * pps) / 5; x.moveTo(q, 20); x.lineTo(q, TOP) } x.stroke(); const fr = Math.round((t - Math.floor(t + 1e-6)) * s.fps); x.fillText(fr ? `${fr}f` : clock(t + 1e-6), X + 4, 12) }
      x.fillStyle = '#46c58a'; for (const q of cached || []) x.fillRect(q * pps - l, TOP - 2, pps + 0.5, 2)
    }
    paint()
    const b = c.closest('.tlbody'); b.addEventListener('scroll', paint); return () => b.removeEventListener('scroll', paint)
  })
  return <div className="ruler" {...p}><canvas ref={ref} style={{ width, height: TOP }} />{s.markers.map(m => <button type="button" key={m.id} title={m.name || 'Marker'} aria-label={`Marker ${m.name || ''}`} onPointerDown={e => { e.stopPropagation(); set({ selMarker: m.id, sel: [] }); C.seek(m.f) }} onDoubleClick={async () => { const n = await ask('Marker name', m.name, 'Save'); if (n) op({ op: 'update_marker', id: m.id, name: n }, 'Rename marker') }} onContextMenu={e => menu(e, [['Rename…', async () => { const n = await ask('Marker name', m.name, 'Save'); if (n) op({ op: 'update_marker', id: m.id, name: n }, 'Rename marker') }], ['Delete marker', () => op({ op: 'update_marker', id: m.id, remove: true }, 'Delete marker'), { danger: true }], ['Delete all markers', () => op(s.markers.map(q => ({ op: 'update_marker', id: q.id, remove: true })), 'Delete markers'), { danger: true }]])} style={{ position: 'absolute', left: m.f * ppf - 5, top: 9, width: 10, height: 13, background: m.color, clipPath: 'polygon(0 0,100% 0,100% 60%,50% 100%,0 60%)', outline: selM === m.id ? '2px solid #fff' : 0 }} />)}</div>
}

const waves = new Map()
function wave(id) { if (!waves.has(id)) waves.set(id, fetch(url('wave', { m: id })).then(r => (r.ok ? r.arrayBuffer() : new ArrayBuffer(0))).then(b => new Uint8Array(b), () => { waves.delete(id); return new Uint8Array() })); return waves.get(id) }
const Wave = memo(function Wave({ c, media, w, h, fps }) {
  const ref = useRef(), full = Math.min(w, 8000)
  useEffect(() => {
    let on = 1
    wave(media).then(a => {
      const x = ref.current?.getContext('2d')
      if (!on || !x) return
      const n = Math.max(1, Math.floor(full)), sp = span(c, fps)
      ref.current.width = n; ref.current.height = h
      x.fillStyle = '#ffffff9c'
      const g = 10 ** ((c.audio.gain || 0) / 20)
      for (let i = 0; i < n; i++) { const u = c.reverse ? 1 - i / n : i / n, p = Math.floor((c.in + u * sp) * 100), q = Math.max(p + 1, Math.floor((c.in + (u + (c.reverse ? -1 : 1) / n) * sp) * 100)); let m = 0; for (let k = p; k < q; k++) m = Math.max(m, a[k] || 0); const v = Math.max(1, Math.min(1, (m / 255) * g) * h * 0.94); x.fillRect(i, (h - v) / 2, 1, v) }
    })
    return () => { on = 0 }
  }, [media, c.in, c.dur, c.speed, c.reverse, c.kf.speed, c.audio.gain, full, h, fps])
  return <canvas ref={ref} style={{ width: w, height: h }} />
})
const Clip = memo(function Clip({ c, t, x, w, oy, h, fps, p, press, tip, music }) {
  const on = useStore(s => s.sel.includes(c.id)), mate = useStore(s => !s.sel.includes(c.id) && c.link && s.sel.some(i => t.clips.every(q => q.id !== i) && s.project.sequences[s.project.active].tracks.some(q => q.clips.some(z => z.id === i && z.link === c.link))))
  const missing = useStore(s => s.status[c.media]?.missing), m = clipMedia(p, c)
  const name = c.kind === 'text' ? c.text.content.replace(/\n/g, ' ') : c.name || m?.name || { adjustment: 'Adjustment', solid: 'Colour' }[c.kind] || c.kind
  const pics = useMemo(() => {
    if (!m || m.kind === 'audio' || c.kind === 'audio' || w < 24) return []
    const tw = Math.max(20, (h - 17) * clamp((m.width || 16) / (m.height || 9), 0.5, 2)), n = Math.min(60, Math.ceil(w / tw)), sp = span(c, fps)
    return Array.from({ length: n }, (_, i) => { const u = (i + 0.5) / n; return [i * (w / n), w / n, +((c.in || c.angles?.[c.angle]?.offset || 0) + (c.reverse ? 1 - u : u) * sp).toFixed(1)] })
  }, [m, c, Math.round(w / 40), h, fps])
  const ks = useMemo(() => [...new Set([...Object.entries(c.kf).filter(([k]) => k !== 'speed'), ...c.effects.flatMap(e => Object.entries(e.kf || {}))].flatMap(([, v]) => v.map(k => k.t)))].slice(0, 80), [c])
  const right = e => { if (!get().sel.includes(c.id)) set({ sel: [c.id] }); ctx(e, c, t) }
  return (
    <div className={cx('clip', c.kind, music && 'music', t.role === 'broll' && 'broll', on && 'sel', !c.enabled && 'off', missing && 'missing')} data-clip={c.id} title={c.ai ? `${name}\nScore ${Math.round(c.ai.score)}. ${c.ai.reason || ''}` : name} style={{ left: x, width: w, transform: oy ? `translateY(${oy}px)` : undefined, zIndex: oy ? 5 : undefined, ...(mate ? { boxShadow: 'inset 0 0 0 1.5px var(--blue2)' } : {}) }} onPointerDown={e => press(e, t, c)} onContextMenu={right}
      onDoubleClick={() => { if (c.kind === 'sequence') op({ op: 'activate', seq: c.seq }, 'Open compound clip'); else set({ right: c.kind === 'text' ? 'text' : c.kind === 'audio' ? 'audio' : 'transform' }) }}>
      {pics.length > 0 && <div className="thumbs">{pics.map(([l, pw, at], i) => <img key={i} src={url('thumb', { m: m.id, t: at, h: 60 })} alt="" loading="lazy" draggable="false" style={{ left: l, width: pw + 0.5 }} />)}</div>}
      {c.kind === 'audio' && m && <Wave c={c} media={m.id} w={w} h={h - 6} fps={fps} />}
      <div className="t">{c.ai?.score != null && w > 60 && c.kind !== 'audio' && <span style={{ color: c.ai.score >= 70 ? 'var(--good)' : 'var(--warn)' }}>{Math.round(c.ai.score)}</span>}<span className="ell">{tip || name}</span>{(c.speed !== 1 || c.kf.speed) && <span>{c.kf.speed ? 'Ramp' : `${+c.speed.toFixed(2)}×`}</span>}{c.reverse && <span>Reversed</span>}</div>
      {c.transition && <span className="tr" style={{ width: Math.min(w, (c.transition.dur / c.dur) * w) }} />}
      {c.audio.fade_in > 0 && c.kind === 'audio' && <span className="fade" style={{ left: 0, width: ((c.audio.fade_in * fps) / c.dur) * w, clipPath: 'polygon(0 0,100% 0,0 100%)' }} />}
      {c.audio.fade_out > 0 && c.kind === 'audio' && <span className="fade" style={{ right: 0, width: ((c.audio.fade_out * fps) / c.dur) * w, clipPath: 'polygon(0 0,100% 0,100% 100%)' }} />}
      {on && w > 30 && ks.map(k => <span key={k} className="k" style={{ left: ((k * fps) / c.dur) * w }} onPointerDown={e => { e.stopPropagation(); C.seek(c.start + k * fps) }} />)}
      {w > 14 && !t.locked && <><span className="edge l" onPointerDown={e => press(e, t, c, 'l')} /><span className="edge r" onPointerDown={e => press(e, t, c, 'r')} /></>}
    </div>
  )
}, (a, b) => a.c === b.c && a.x === b.x && a.w === b.w && a.oy === b.oy && a.h === b.h && a.tip === b.tip && a.p.media === b.p.media && a.press === b.press && a.t.locked === b.t.locked)

function ctx(e, c, t) {
  const vid = ['video', 'image', 'multicam', 'sequence'].includes(c.kind), many = get().sel.length > 1
  menu(e, [
    ['Split at playhead', C.split, { key: keyFor('split') }], ['Duplicate', C.duplicate, { key: keyFor('dup') }], ['Copy', C.copy, { key: keyFor('copy') }], ['Paste settings', C.pasteLook, { key: keyFor('pastelook'), disabled: !get().attrs }], null,
    many && ['Join pieces', C.join, { key: keyFor('join') }], many && ['Link', () => C.link(true), { key: keyFor('link') }], c.link && ['Unlink picture and sound', () => C.link(false), { key: keyFor('unlink') }],
    c.kind === 'sequence' ? ['Take compound clip apart', () => op({ op: 'uncompound', id: c.id }, 'Take apart')] : ['Make compound clip', C.compound, { key: keyFor('comp') }],
    [c.enabled ? 'Switch off' : 'Switch on', C.enable, { key: keyFor('enable') }], c.kind === 'video' && ['Freeze frame here', C.freeze], c.kind === 'video' && [c.reverse ? 'Play forwards' : 'Reverse', () => op({ op: 'update', ids: [c.id], patch: { reverse: !c.reverse } }, 'Reverse')], vid && ['Follow the subject', () => act('reframe', { ids: get().sel }, 'Framing follows the subject')], c.kind === 'audio' && ['Add markers on the beat', () => C.beats(c.id)], null,
    ['Delete', () => C.remove(false), { key: keyFor('del'), danger: true }], ['Delete and close gap', () => C.remove(true), { key: keyFor('ripple'), danger: true }],
  ])
}
