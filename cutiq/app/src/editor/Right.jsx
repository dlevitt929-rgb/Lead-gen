import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Eye, EyeOff, Send, Trash2, Undo2, Volume2 } from 'lucide-react'
import { act, bezier, call, cEnd, clamp, clock, cx, get, kfValue, live, nice, op, saveSettings, set, toast, url, useSelected, useSeq, useStore, waitJob } from '../core'
import * as C from '../commands'
import { Btn, Color, Empty, Field, Icon, Num, Section, Seg, Select, Slider, Text, Toggle, ask, drag, menu } from '../ui'
import Colour from './Colour'
import { Angles, retime, run } from './Left'

export default function Right() {
  const { right, settings } = useStore(), g = useSelected(), c = g[0]?.c, adv = settings.mode === 'advanced'
  const pic = c && g[0].t.kind !== 'audio', txt = c?.kind === 'text'
  const tabs = [txt && ['text', 'Text'], ['transform', 'Picture'], ['colour', 'Colour'], ['effects', 'Effects'], ['audio', 'Sound'], ['speed', 'Speed'], ['chat', 'Assistant']].filter(Boolean)
  const tab = tabs.some(t => t[0] === right) ? right : 'transform'
  useEffect(() => { if (txt && right === 'transform') set({ right: 'text' }); if (c?.kind === 'audio' && ['transform', 'text', 'effects', 'colour'].includes(right)) set({ right: 'audio' }); if (!txt && pic && right === 'text') set({ right: 'transform' }) }, [c?.id])
  const B = { text: TextTab, transform: Picture, colour: Colour, effects: Fx, audio: Sound, speed: Speed }[tab]
  return (
    <aside className="pane" aria-label="Properties">
      <div className="tabs" role="tablist">{tabs.map(([k, l]) => <button type="button" role="tab" aria-selected={tab === k} key={k} className={cx(tab === k && 'on')} onClick={() => set({ right: k })}>{l}</button>)}</div>
      {tab === 'chat' ? <Chat /> : !c ? <div className="scroll"><Nothing /></div> : <div className="scroll" key={tab}>{g.length > 1 && <small>{g.length} clips selected. Changes apply to all of them.</small>}<B g={g} c={c} adv={adv} /></div>}
    </aside>
  )
}
function Nothing() {
  const s = useSeq()
  return <><Empty title="Nothing selected"><p>Select a clip on the timeline to change it.</p></Empty>
    <Section title="This timeline"><div className="row"><Num label="Width" value={s.width} min={16} max={8192} onChange={width => op({ op: 'update_sequence', patch: { width } }, 'Change size')} /><span className="dim">×</span><Num label="Height" value={s.height} min={16} max={8192} onChange={height => op({ op: 'update_sequence', patch: { height } }, 'Change size')} /><span className="grow" /><div style={{ width: 96 }}><Select label="Frame rate" value={String(s.fps)} options={[...new Set(['23.976', '24', '25', '29.97', '30', '50', '60', String(s.fps)])].map(v => [v, `${v} fps`])} onChange={v => op({ op: 'update_sequence', patch: { fps: +v } }, 'Change frame rate')} /></div></div><Color label="Background" value={s.bg} onChange={bg => op({ op: 'update_sequence', patch: { bg } }, 'Background colour', true)} /></Section></>
}

/** Keyframe diamond: click to add or remove a keyframe at the playhead. */
export function KF(p) { return useStore(s => s.settings.mode) === 'advanced' || (p.effect ? p.c.effects.find(x => x.id === p.effect)?.kf : p.c.kf)?.[p.prop] ? <Diamond {...p} /> : null }
function Diamond({ c, prop, value, effect }) {
  const f = useStore(s => Math.floor(s.playhead)), s = useSeq(), e = effect && c.effects.find(x => x.id === effect), k = (e ? e.kf : c.kf)?.[prop], t = (f - c.start) / s.fps, at = k?.find(x => Math.abs(x.t - t) < 0.5 / s.fps), inside = t >= 0 && f < cEnd(c)
  return <button type="button" className={cx('kf', k && 'has', at && 'at')} disabled={!inside} title={at ? 'Remove keyframe (right-click for easing)' : 'Add keyframe here'} aria-label={`Keyframe ${prop}`} onClick={() => op(at ? { op: 'del_kf', id: c.id, prop, t: at.t, effect } : { op: 'set_kf', id: c.id, prop, t, v: value, effect }, 'Keyframe')}
    onContextMenu={ev => k && menu(ev, [...(at ? [['linear', 'Even'], ['in', 'Slow start'], ['out', 'Slow end'], ['inout', 'Smooth'], ['hold', 'Hold']].map(([v, l]) => [`${at.ease === v ? '✓ ' : ''}${l}`, () => op({ op: 'set_kf', id: c.id, prop, t: at.t, v: at.v, ease: v, effect }, 'Easing')]) : []), at && ['Custom curve…', () => set({ curve: { clip: c.id, prop, t: at.t, effect } })], null, ['Remove all keyframes', () => op({ op: 'del_kf', id: c.id, prop, effect }, 'Remove keyframes'), { danger: true }]])} />
}
const useT = c => { const f = useStore(s => s.playhead), s = useSeq(); return clamp((f - c.start) / s.fps, 0, c.dur / s.fps) }
function Curve({ c }) {
  const k = useStore(s => s.curve), ref = useRef()
  if (!k || k.clip !== c.id) return null
  const src = k.effect ? c.effects.find(e => e.id === k.effect)?.kf : c.kf, q = src?.[k.prop]?.find(x => Math.abs(x.t - k.t) < 1e-3)
  if (!q) return null
  const b = q.bez || [0.4, 0, 0.2, 1], put = bez => live('bez', { op: 'set_kf', id: c.id, prop: k.prop, t: q.t, v: q.v, ease: 'bezier', bez, effect: k.effect }, 'Curve')
  const P = (x, y) => `${20 + x * 160},${120 - y * 100}`, grab = i => e => { const r = ref.current.getBoundingClientRect(); drag(e, { move: (_, __, m) => { const n = [...b]; n[i] = +clamp(((m.clientX - r.left) / r.width * 200 - 20) / 160, 0, 1).toFixed(3); n[i + 1] = +clamp((120 - (m.clientY - r.top) / r.height * 140) / 100, -0.2, 1.2).toFixed(3); put(n) } }) }
  return <Section title={`Curve after this ${k.prop} keyframe`} side={<Btn small kind="ghost" onClick={() => set({ curve: null })}>Done</Btn>}><svg ref={ref} viewBox="0 0 200 140" className="curve"><path d={`M${P(0, 0)}L${P(b[0], b[1])}M${P(1, 1)}L${P(b[2], b[3])}`} stroke="var(--dim)" fill="none" /><path d={'M' + Array.from({ length: 41 }, (_, i) => P(i / 40, bezier(b, i / 40))).join('L')} stroke="var(--blue)" strokeWidth="2" fill="none" />{[0, 2].map(i => <circle key={i} cx={20 + b[i] * 160} cy={120 - b[i + 1] * 100} r="5" fill="var(--fg)" onPointerDown={grab(i)} style={{ cursor: 'grab' }} />)}</svg></Section>
}

function Picture({ g, c, adv }) {
  const { project } = useStore(), t = useT(c), ids = g.filter(x => x.t.kind !== 'audio').map(x => x.c.id), T = c.transform
  if (!ids.length) return <Empty title="This is a sound clip"><p>Its settings are under Sound.</p></Empty>
  const v = k => kfValue(c.kf[k], t, T[k])
  const up = (patch, l) => live('up', { op: 'update', ids, patch }, l)
  const set1 = (k, val, l) => (c.kf[k] ? live('kf' + k, { op: 'set_kf', id: c.id, prop: k, t, v: val }, l) : up({ transform: { [k]: val } }, l))
  const S = (k, l, min, max, step, def, mul = 1, unit = '') => <Slider label={l} value={+(v(k) * mul).toFixed(3)} min={min} max={max} step={step} def={def} unit={unit} onChange={x => set1(k, x / mul, l)}><KF c={c} prop={k} value={v(k)} /></Slider>
  const crop = i => <Slider key={i} label={['Left', 'Top', 'Right', 'Bottom'][i]} value={Math.round(T.crop[i] * 100)} min={0} max={95} unit="%" onChange={x => up({ transform: { crop: T.crop.map((q, k) => (k === i ? x / 100 : q)) } }, 'Crop')} />
  return <>
    {c.kind === 'multicam' && <Section title="Camera"><Angles c={c} /></Section>}
    {c.kind === 'solid' && <Color label="Colour" value={c.fill} onChange={fill => up({ fill }, 'Colour')} />}
    {c.ai && <div className="strip" style={{ display: 'block' }}><b>Chosen by AI, score {Math.round(c.ai.score)}</b><p>{c.ai.reason}</p></div>}
    <Section title="Position and size" side={<Btn small kind="ghost" onClick={() => op([{ op: 'update', ids, patch: { transform: { x: 0, y: 0, scale: 1, sx: 1, sy: 1, rot: 0, opacity: 1, crop: [0, 0, 0, 0], persp: Array(8).fill(0) } } }, ...ids.flatMap(id => ['x', 'y', 'scale', 'rot', 'opacity', 'sx', 'sy'].map(prop => ({ op: 'del_kf', id, prop })))], 'Reset picture')}>Reset</Btn>}>
      {S('x', 'Left / right', -100, 100, 0.5, 0, 100, '%')}{S('y', 'Up / down', -100, 100, 0.5, 0, 100, '%')}{S('scale', 'Size', 1, 400, 1, 100, 100, '%')}{adv && <>{S('sx', 'Width', 1, 300, 1, 100, 100, '%')}{S('sy', 'Height', 1, 300, 1, 100, 100, '%')}</>}{S('rot', 'Rotation', -180, 180, 0.5, 0, 1, '°')}{S('opacity', 'Opacity', 0, 100, 1, 100, 100, '%')}
      {['video', 'image', 'multicam', 'sequence'].includes(c.kind) && <div className="row wrap"><Seg label="Fit" value={T.fit} onChange={fit => up({ transform: { fit } }, 'Fit')} options={[['contain', 'Fit'], ['cover', 'Fill']]} /><Btn small onClick={() => up({ transform: { flip_h: !T.flip_h } }, 'Flip')}>Flip ↔</Btn><Btn small onClick={() => up({ transform: { flip_v: !T.flip_v } }, 'Flip')}>Flip ↕</Btn></div>}
    </Section>
    <Curve c={c} />
    <Section title="Blending" open={adv}><Field row label="Blend mode"><Select value={c.blend} onChange={blend => op({ op: 'update', ids, patch: { blend } }, 'Blend mode')} options={get().boot.blends.map(b => [b, nice(b)])} /></Field></Section>
    {c.kind !== 'text' && <Section title="Crop" open={false}>{[0, 1, 2, 3].map(crop)}</Section>}
    {adv && <Section title="Perspective" open={false}>{['Top left', 'Top right', 'Bottom right', 'Bottom left'].flatMap((l, i) => [0, 1].map(k => <Slider key={l + k} label={`${l} ${'↔↕'[k]}`} value={Math.round(T.persp[i * 2 + k] * 100)} min={-50} max={50} unit="%" onChange={x => up({ transform: { persp: T.persp.map((q, n) => (n === i * 2 + k ? x / 100 : q)) } }, 'Perspective')} />))}</Section>}
    <Masks c={c} />
  </>
}
function Masks({ c }) {
  const up = masks => live('mask', { op: 'update', ids: [c.id], patch: { masks } }, 'Mask')
  const add = type => up([...c.masks, { id: Math.random().toString(36).slice(2, 9), type, enabled: true, x: 0.5, y: 0.5, w: 0.5, h: 0.5, rot: 0, feather: 0.05, invert: false, opacity: 1, kf: {} }])
  return <Section title="Masks" open={c.masks.length > 0} side={<Btn small kind="ghost" onClick={e => menu(e, [['Oval', () => add('ellipse')], ['Rectangle', () => add('rect')], ['Straight edge', () => add('linear')]])}>Add</Btn>}>{!c.masks.length && <small>Show only part of the picture.</small>}{c.masks.map((m, i) => { const p = q => up(c.masks.map((x, k) => (k === i ? { ...x, ...q, ...(Object.keys(q).some(z => x.kf?.[z]) ? { kf: Object.fromEntries(Object.entries(x.kf).filter(([z]) => !(z in q))) } : {}) } : x))); return <div className="col" style={{ gap: 5 }} key={m.id || i}><div className="row"><b className="grow">{{ ellipse: 'Oval', rect: 'Rectangle', linear: 'Straight edge', poly: 'Shape' }[m.type]}{Object.keys(m.kf || {}).length ? ' (tracked)' : ''}</b><Icon size={14} icon={m.enabled ? Eye : EyeOff} label="Switch mask on or off" onClick={() => p({ enabled: !m.enabled })} /><Icon size={14} icon={Trash2} label="Delete mask" onClick={() => up(c.masks.filter((_, k) => k !== i))} /></div>{[['x', 'Left / right', 0.5], ['y', 'Up / down', 0.5], ...(m.type === 'linear' ? [] : [['w', 'Width', 0.5], ['h', 'Height', 0.5]]), ['feather', 'Soft edge', 0.05]].map(([k, l, d]) => <Slider key={k} label={l} value={Math.round(m[k] * 100)} min={0} max={k === 'w' || k === 'h' ? 200 : 100} def={d * 100} unit="%" onChange={x => p({ [k]: x / 100 })} />)}<Slider label="Rotation" value={m.rot} min={-180} max={180} unit="°" onChange={rot => p({ rot })} /><Toggle label="Invert" on={m.invert} onChange={invert => p({ invert })} /></div> })}</Section>
}

function TextTab({ g, c, adv }) {
  const { boot } = useStore(), ids = g.filter(x => x.c.kind === 'text').map(x => x.c.id), S = c.text?.style
  if (!S) return null
  const up = (style, l = 'Text style') => live('txt', { op: 'update', ids, patch: { text: { style } } }, l)
  const cap = g[0].t.role === 'captions'
  return <>
    <Field label="Text"><Text area rows={3} label="Text" key={c.id} value={c.text.content} onCommit={content => op({ op: 'update', ids: [c.id], patch: { text: { content, words: retime(c, content) } } }, 'Edit text')} /></Field>
    {cap && <Btn small onClick={() => op({ op: 'style_captions', style: S, y: c.transform.y }, 'Style all captions')}>Use this style for all captions</Btn>}
    <Section title="Style"><Field row label="Font"><Select value={S.font} onChange={font => up({ font })} options={boot.fonts} /></Field><Slider label="Size" value={S.size} min={12} max={400} def={64} onChange={size => up({ size })} /><Color label="Colour" value={S.color} onChange={color => up({ color })} /><Field row label="Align"><Seg value={S.align} onChange={align => up({ align })} options={[['left', 'Left'], ['center', 'Centre'], ['right', 'Right']]} /></Field><Toggle label="Capital letters" on={S.uppercase} onChange={uppercase => up({ uppercase })} />{adv && <><Slider label="Letter gap" value={S.spacing} min={-5} max={60} onChange={spacing => up({ spacing })} /><Slider label="Line height" value={S.line} min={0.7} max={2.5} step={0.05} def={1.15} onChange={line => up({ line })} /><Slider label="Max width" value={Math.round(S.max_width * 100)} min={10} max={100} def={82} unit="%" onChange={x => up({ max_width: x / 100 })} /></>}</Section>
    <Section title="Outline, shadow and box"><Slider label="Outline" value={S.outline} min={0} max={30} onChange={outline => up({ outline })} />{S.outline > 0 && <Color label="Outline" value={S.outline_color} onChange={outline_color => up({ outline_color })} />}<Slider label="Shadow" value={Math.round(S.shadow * 100)} def={50} unit="%" onChange={x => up({ shadow: x / 100 })} /><Toggle label="Box behind text" on={!!S.bg} onChange={v => up({ bg: v ? '#000000' : '' })} />{S.bg && <><Color label="Box" value={S.bg} onChange={bg => up({ bg })} /><Slider label="Box opacity" value={Math.round(S.bg_opacity * 100)} def={70} unit="%" onChange={x => up({ bg_opacity: x / 100 })} /></>}</Section>
    <Section title="Movement"><Field row label="Entrance"><Select value={S.anim} onChange={anim => up({ anim })} options={boot.anims.map(a => [a, nice(a)])} /></Field>{S.anim !== 'none' && <Slider label="Length" value={S.anim_dur} min={0.05} max={3} step={0.05} def={0.35} unit=" s" onChange={anim_dur => up({ anim_dur })} />}{c.text.words?.length > 0 && <><Field row label="Word by word"><Select value={S.karaoke} onChange={karaoke => up({ karaoke, ...(!S.highlight && karaoke !== 'none' ? { highlight: '#ffd60a' } : {}) })} options={boot.karaoke.map(a => [a, nice(a)])} /></Field>{S.karaoke !== 'none' && <Color label="Highlight" value={S.highlight} onChange={highlight => up({ highlight })} />}</>}</Section>
    <Picture g={g} c={c} adv={adv} />
  </>
}

function Fx({ g, c, adv }) {
  const { boot, status, project } = useStore(), t = useT(c), ids = g.map(x => x.c.id)
  if (g[0].t.kind === 'audio') return <Empty title="Effects are for pictures"><p>Sound tools are under Sound.</p></Empty>
  const save = async () => { const n = await ask('Name this preset', '', 'Save'); if (n) saveSettings({ effect_presets: { ...get().settings.effect_presets, [n]: c.effects.map(e => ({ type: e.type, params: e.params })) } }).then(() => toast('Preset saved. Find it at the top of Effects.')) }
  if (!c.effects.length) return <Empty title="No effects on this clip"><p>Choose one from Effects on the left.</p><Btn small onClick={() => set({ left: 'effects' })}>Show effects</Btn></Empty>
  return <>{c.effects.map((e, i) => { const d = boot.effects.find(x => x.id === e.type), up = params => live('fx' + e.id, { op: 'update_effect', id: c.id, effect: e.id, params }, d.label), st = status[c.media] || {}
    return <Section key={e.id} title={d.label} side={<span className="row" style={{ gap: 0 }}><Icon size={13} icon={ArrowUp} label="Apply earlier" disabled={!i} onClick={() => op({ op: 'update_effect', id: c.id, effect: e.id, index: i - 1 }, 'Reorder effects')} /><Icon size={13} icon={ArrowDown} label="Apply later" disabled={i === c.effects.length - 1} onClick={() => op({ op: 'update_effect', id: c.id, effect: e.id, index: i + 1 }, 'Reorder effects')} /><Icon size={13} icon={e.enabled ? Eye : EyeOff} label={`${e.enabled ? 'Switch off' : 'Switch on'} ${d.label}`} on={!e.enabled} onClick={() => op({ op: 'update_effect', id: c.id, effect: e.id, enabled: !e.enabled }, 'Switch effect')} /><Icon size={13} icon={Trash2} label={`Delete ${d.label}`} onClick={() => op({ op: 'remove_effect', id: c.id, effect: e.id }, 'Delete effect')} /></span>}>
      {d.note && <small>{d.note}</small>}
      {Object.entries(d.params).map(([k, p]) => { const v = e.kf?.[k] ? kfValue(e.kf[k], t, e.params[k]) : e.params[k] ?? p.default
        if (p.type === 'hidden') return null
        if (p.type === 'num') return <Slider key={k} label={p.label} value={v} min={p.min} max={p.max} step={p.step} def={p.default} onChange={x => (e.kf?.[k] ? live('fk' + e.id + k, { op: 'set_kf', id: c.id, prop: k, t, v: x, effect: e.id }, d.label) : up({ [k]: x }))}>{adv && <KF c={c} prop={k} value={v} effect={e.id} />}</Slider>
        if (p.type === 'bool') return <Toggle key={k} label={p.label} on={v} onChange={x => up({ [k]: x })} />
        if (p.type === 'color') return <Color key={k} label={p.label} value={v} onChange={x => up({ [k]: x })} />
        return <Field row key={k} label={p.label}><Select value={v} options={p.options.map(o => [o, nice(o)])} onChange={x => up({ [k]: x })} /></Field> })}
      {e.type === 'face_blur' && <FaceReview c={c} e={e} ready={st.faces} />}
      {e.type === 'plate_blur' && !st.plates && <Btn small onClick={() => run('track.plates', { ids: [c.media] }, 'Number plates checked. Watch the result before sharing.')}>Find number plates</Btn>}
    </Section> })}
    <Curve c={c} />
    <div className="row wrap"><Btn small onClick={save}>Save as preset</Btn></div></>
}
function FaceReview({ c, e, ready }) {
  const [d, setD] = useState(null), s = useSeq(), skip = e.params.skip || []
  const busy = useStore(q => Object.values(q.jobs).some(j => j.kind === 'faces' && ['queued', 'running'].includes(j.state)))
  useEffect(() => { ready && call('faces', { clip: c.id }).then(setD, () => {}) }, [ready, c.id, c.in, c.dur])
  if (!ready && busy) return <small>Tracking faces. The list of found faces appears here when it is done.</small>
  if (!ready) return <Btn small onClick={() => run('track.faces', { ids: [c.media] }, 'Faces tracked. Check the result before sharing.')}>Track faces in this clip</Btn>
  if (!d) return null
  return <div className="col"><small>{d.tracks.length} face{d.tracks.length === 1 ? '' : 's'} found. Untick a face to leave it visible.</small>{d.tracks.map(f => <div className="row" key={f.id}><input type="checkbox" aria-label="Blur this face" checked={!skip.includes(f.id)} onChange={x => op({ op: 'update_effect', id: c.id, effect: e.id, params: { skip: x.target.checked ? skip.filter(q => q !== f.id) : [...skip, f.id] } }, 'Choose faces')} /><div style={{ width: 40, height: 40, borderRadius: 6, overflow: 'hidden', background: '#000', position: 'relative' }}><img alt="" src={url('thumb', { m: c.media, t: f.at[0], h: 240 })} style={{ position: 'absolute', width: `${100 / clamp(f.at[3] * 1.5, 0.05, 1)}%`, left: `${-((f.at[1] - f.at[3] * 0.75) / clamp(f.at[3] * 1.5, 0.05, 1)) * 100}%`, top: `${-((f.at[2] - f.at[4] * 0.75) / clamp(f.at[4] * 1.5, 0.05, 1)) * 100}%` }} /></div><button type="button" className="grow num-t dim" onClick={() => C.seek(f.a)}>{clock(f.a / s.fps)} to {clock(f.b / s.fps)}</button></div>)}
    {d.gaps.length > 0 && <div className="col"><b className="warn">Check these moments</b><small>Tracking lost a face here. Watch them, and add “Blur an area” where needed.</small><div className="row wrap">{d.gaps.map(([a, b], i) => <Btn small key={i} onClick={() => C.seek(a)}>{clock(a / s.fps)}</Btn>)}</div></div>}</div>
}

function Sound({ g, c, adv }) {
  const { boot, project } = useStore(), s = useSeq(), t = useT(c)
  const links = new Set(g.map(x => x.c.link).filter(Boolean)), A = s.tracks.flatMap(q => q.clips.filter(x => (x.kind === 'audio' || x.kind === 'sequence') && (g.some(y => y.c.id === x.id) || links.has(x.link))))
  const a = A[0]
  if (!a) return <Empty icon={Volume2} title="This clip has no sound" />
  const ids = A.map(x => x.id), u = a.audio, fx = u.fx || {}, up = (audio, l = 'Sound') => live('aud', { op: 'update', ids, patch: { audio } }, l), f = (o, l) => up({ fx: o }, l)
  const P = (k, l, d = 60) => <Slider label={l} value={Math.round((fx[k] || 0) * 100)} def={0} unit="%" onChange={v => f({ [k]: v / 100 }, l)} />
  const eq = fx.eq || [], BANDS = [80, 200, 500, 1200, 3000, 6000, 12000], gain = kfValue(a.kf.gain, t, u.gain)
  return <>
    <Section title="Volume"><Slider label="Volume" value={+gain.toFixed(1)} min={-60} max={24} step={0.5} unit=" dB" onChange={v => (a.kf.gain ? live('kg', { op: 'set_kf', id: a.id, prop: 'gain', t, v }, 'Volume') : up({ gain: v }, 'Volume'))}><KF c={a} prop="gain" value={gain} /></Slider><Slider label="Left / right" value={Math.round(u.pan * 100)} min={-100} max={100} onChange={v => up({ pan: v / 100 }, 'Balance')} /><Slider label="Fade in" value={u.fade_in} min={0} max={10} step={0.05} unit=" s" onChange={v => up({ fade_in: v }, 'Fade')} /><Slider label="Fade out" value={u.fade_out} min={0} max={10} step={0.05} unit=" s" onChange={v => up({ fade_out: v }, 'Fade')} /><Toggle label="Mute" on={u.mute} onChange={mute => up({ mute }, 'Mute')} /></Section>
    <Section title="Clean up speech"><div className="row wrap"><Btn small kind="primary" onClick={() => f(boot.outdoor, 'Outdoor speech')}>Improve outdoor speech</Btn><Btn small onClick={() => f(Object.fromEntries(Object.keys(fx).map(k => [k, k === 'eq' ? [] : ['comp', 'gate', 'normalize'].includes(k) ? null : k === 'separate' ? '' : 0])), 'Reset sound')}>Reset</Btn></div>{P('isolate', 'Isolate voice')}{P('denoise', 'Reduce noise')}{P('wind', 'Reduce wind')}{P('echo', 'Reduce echo')}{P('deess', 'Soften S')}<Toggle label="Clearer voice" on={fx.enhance} onChange={v => f({ enhance: v }, 'Clearer voice')} /><Toggle label="Even loudness" hint="Brings every clip to the same level" on={fx.normalize != null} onChange={v => f({ normalize: v ? -18 : null }, 'Even loudness')} /></Section>
    <Section title="Equaliser" open={adv}><Field row label="Preset"><Select value="" onChange={v => v && f({ eq: boot.eq_presets[v] }, 'Equaliser')} options={[['', 'Choose'], ...Object.keys(boot.eq_presets).map(k => [k, k])]} /></Field>{adv && BANDS.map(b => { const i = eq.findIndex(q => Math.abs(Math.log2(q.f / b)) < 0.55); return <Slider key={b} label={b >= 1000 ? `${b / 1000} kHz` : `${b} Hz`} value={i < 0 ? 0 : eq[i].g} min={-18} max={18} step={0.5} unit=" dB" onChange={v => f({ eq: i < 0 ? [...eq, { f: b, g: v, q: 1 }] : eq.map((q, k) => (k === i ? { ...q, g: v } : q)) }, 'Equaliser')} /> })}</Section>
    {adv && <Section title="Dynamics" open={false}><Toggle label="Compressor" on={!!fx.comp} onChange={v => f({ comp: v ? { threshold: -20, ratio: 3, attack: 15, release: 200, makeup: 4 } : null }, 'Compressor')} />{fx.comp && [['threshold', 'Threshold', -60, 0, ' dB'], ['ratio', 'Ratio', 1, 20, ''], ['attack', 'Attack', 1, 200, ' ms'], ['release', 'Release', 10, 1500, ' ms'], ['makeup', 'Make-up', 0, 24, ' dB']].map(([k, l, mi, ma, un]) => <Slider key={k} label={l} value={fx.comp[k]} min={mi} max={ma} step={k === 'ratio' ? 0.1 : 1} def={{ threshold: -20, ratio: 3, attack: 15, release: 200, makeup: 4 }[k]} unit={un} onChange={v => f({ comp: { ...fx.comp, [k]: v } }, 'Compressor')} />)}<Toggle label="Silence quiet parts (gate)" on={!!fx.gate} onChange={v => f({ gate: v ? { threshold: -45 } : null }, 'Gate')} />{fx.gate && <Slider label="Threshold" value={fx.gate.threshold} min={-80} max={-10} def={-45} unit=" dB" onChange={threshold => f({ gate: { threshold } }, 'Gate')} />}<Toggle label="Limiter" on={fx.limiter} onChange={limiter => f({ limiter }, 'Limiter')} /></Section>}
    <Section title="Voice and effects" open={false}><Slider label="Pitch" value={u.pitch} min={-12} max={12} step={0.5} onChange={pitch => up({ pitch }, 'Pitch')} />{P('reverb', 'Reverb')}<Slider label="Disguise voice" value={Math.round((fx.anonymise || 0) * 100)} unit="%" onChange={v => f({ anonymise: v / 100 }, 'Disguise voice')} />{fx.anonymise > 0 && <small className="warn">This changes how a voice sounds, but software may partly undo it, and people may still be recognised by their words. For serious risk, use subtitles instead of the voice.</small>}<Field row label="Separate"><Select value={fx.separate || ''} onChange={v => f({ separate: v }, 'Separate')} options={[['', 'Off'], ['vocals', 'Keep voice'], ['music', 'Keep music']]} /></Field></Section>
    <div className="row wrap"><Btn small onClick={() => act('audio.loudness', {}, r => `The timeline is ${r.lufs.toFixed(1)} LUFS`)}>Measure loudness</Btn><Btn small onClick={() => act('audio.loudness', { normalise: -14 }, r => `The timeline is now ${r.lufs.toFixed(1)} LUFS`)}>Set loudness for web</Btn>{a.kind === 'audio' && <Btn small onClick={() => cutSilence(a)}>Cut silences in this clip</Btn>}</div>
  </>
}
async function cutSilence(c) {
  const r = await act('audio.silences', { clip: c.id }), s = C.seq()
  if (!r) return
  const L = r.map(([a, b]) => [Math.max(a + 0.12, c.in), b - 0.12]).map(([a, b]) => [c.start + ((a - c.in) / c.speed) * s.fps, c.start + ((b - c.in) / c.speed) * s.fps].map(Math.round)).map(([a, b]) => [Math.max(a, c.start), Math.min(b, cEnd(c))]).filter(([a, b]) => b - a > 5)
  L.length ? op({ op: 'remove_ranges', ranges: L }, 'Cut silences').then(x => x && toast(`Removed ${L.length} silence${L.length > 1 ? 's' : ''}`, 'good')) : toast('No long silences were found in this clip.')
}

const RAMPS = { 'Slow in the middle': [[0, 1.6], [0.35, 1.6], [0.5, 0.4], [0.65, 0.4], [1, 1.6]], 'Speed up': [[0, 0.6], [1, 2.4]], 'Slow down': [[0, 2.4], [1, 0.6]], 'Fast in the middle': [[0, 0.7], [0.4, 3], [0.6, 3], [1, 0.7]], Montage: [[0, 3], [0.25, 0.5], [0.5, 3], [0.75, 0.5], [1, 3]] }
function Speed({ g, c, adv }) {
  const s = useSeq(), ids = g.filter(x => x.c.media && x.c.kind !== 'image').map(x => x.c.id)
  if (!ids.length) return <Empty title="Speed is for video and sound" />
  const put = v => op({ op: 'set_speed', ids, speed: v }, 'Speed')
  return <>
    <Section title="Speed"><div className="row"><Num label="Speed" value={+c.speed.toFixed(3)} min={0.05} max={20} step={0.1} unit="×" onChange={put} /><div className="chips">{[0.25, 0.5, 1, 1.5, 2, 4].map(v => <button type="button" className={cx('chip', c.speed === v && !c.kf.speed && 'on')} key={v} onClick={() => put(v)}>{v}×</button>)}</div></div><small>Clip length: {(c.dur / s.fps).toFixed(2)} s. Voices keep their pitch.</small></Section>
    {c.kind === 'video' && <><Section title="Speed ramp"><div className="tiles">{Object.entries(RAMPS).map(([k, l]) => <button type="button" className="tile" key={k} onClick={() => op({ op: 'set_speed', ids, curve: l.map(([t, v]) => ({ t, v, ease: 'inout' })) }, 'Speed ramp')}>{k}</button>)}</div>{c.kf.speed && <Btn small onClick={() => put(1)}>Remove ramp</Btn>}</Section>
      <Section title="Slow motion quality"><Field row label="Between frames"><Select value={c.interp} onChange={interp => op({ op: 'update', ids, patch: { interp } }, 'Slow motion quality')} options={[['none', 'Repeat frames'], ['blend', 'Blend frames'], ['flow', 'Create new frames (slow)']]} /></Field></Section>
      <div className="row wrap"><Btn small onClick={() => op({ op: 'update', ids, patch: { reverse: !c.reverse } }, 'Reverse')}>{c.reverse ? 'Play forwards' : 'Reverse'}</Btn><Btn small onClick={C.freeze}>Freeze frame at playhead</Btn></div></>}
  </>
}

/** Plain-language editing. Nothing changes until the user approves the plan. */
function Chat() {
  const { chat, boot, project, sel } = useStore(), [v, setV] = useState(''), [busy, setBusy] = useState(false), end = useRef()
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [chat])
  const say = m => set(s => ({ chat: [...s.chat, m] })), patch = (i, p) => set(s => ({ chat: s.chat.map((m, k) => (k === i ? { ...m, ...p } : m)) }))
  const ask_ = async t => { if (!t.trim() || busy) return; setV(''); say({ me: 1, text: t }); setBusy(true); try { const plan = await call('chat.plan', { text: t, selection: get().sel, playhead: Math.floor(get().playhead) }); say({ plan: { ...plan, title: t } }) } catch (e) { say({ plan: { reply: e.message, steps: [], ops: [] } }) } setBusy(false) }
  const go = async (i, m) => { patch(i, { state: 'busy' }); try { const r = await call('chat.apply', { plan: m.plan }); patch(i, { state: 'done', note: r.message }); if (r.job) { try { const x = await waitJob(r.job); say({ plan: { reply: `Finished. ${x.sequences.length} video${x.sequences.length > 1 ? 's are' : ' is'} ready in the timeline list.`, steps: [], ops: [], results: [] } }) } catch (e) { say({ plan: { reply: e.message, steps: [], ops: [] } }) } } } catch (e) { patch(i, { state: '', error: e.message }) } }
  return <>
    <div className="scroll"><div className="chat">
      {!chat.length && <><p>Ask for a change in your own words. You see what will happen before anything is changed.</p><div className="chips">{boot.help.map(h => <button type="button" className="chip" key={h} onClick={() => ask_(h)}>{h}</button>)}</div></>}
      {chat.map((m, i) => (m.me ? <div className="msg me" key={i}>{m.text}</div> : <div className="msg ai" key={i}>
        {m.plan.steps.length > 1 ? <ul>{m.plan.steps.map((s, k) => <li key={k}>{s.text}</li>)}</ul> : <span>{m.plan.reply}</span>}
        {m.plan.results?.length > 0 && <div className="col" style={{ gap: 5 }}>{m.plan.results.slice(0, 12).map((r, k) => <button type="button" key={k} className="row" style={{ alignItems: 'start' }} onClick={() => r.frame != null ? C.seek(r.frame) : r.media && op({ op: 'add_media', media: r.media, start: Math.floor(get().playhead), in_: r.s ?? r.start ?? 0, dur: (r.e ?? r.end ?? 4) - (r.s ?? r.start ?? 0), insert: true }, 'Insert clip')}><small className="num-t">{clock(r.s ?? r.start ?? 0)}</small><span className="grow">{r.text || r.name}<br /><small>{project.media[r.media]?.name}. {r.frame != null ? 'Go there' : 'Add to timeline'}</small></span></button>)}</div>}
        {(m.plan.ops.length > 0 || m.plan.action) && (m.state === 'done' ? <div className="row"><small className="good grow">{m.note || 'Done'}</small>{m.plan.ops.length > 0 && i === chat.length - 1 && <Btn small icon={Undo2} onClick={() => { C.undo(); patch(i, { state: '' }) }}>Undo</Btn>}</div> : <div className="row wrap">{m.plan.before != null && Math.abs(m.plan.before - m.plan.after) > 0.05 && m.plan.ops.length > 0 && <small className="grow">Length {clock(m.plan.before)} → {clock(m.plan.after)}</small>}<Btn small kind="primary" busy={m.state === 'busy'} onClick={() => go(i, m)}>{m.plan.action ? 'Start' : 'Apply'}</Btn></div>)}
        {m.error && <small className="bad">{m.error}</small>}
        {m.plan.suggestions && <div className="chips">{m.plan.suggestions.slice(0, 5).map(h => <button type="button" className="chip" key={h} onClick={() => ask_(h)}>{h}</button>)}</div>}
      </div>))}
      {busy && <div className="msg ai"><span className="spin" /></div>}<span ref={end} />
    </div></div>
    <div className="composer"><textarea className="input" rows={2} style={{ minHeight: 44 }} aria-label="Ask for a change" placeholder={sel.length ? 'Change the selected clips…' : 'Remove awkward silences…'} value={v} onChange={e => setV(e.target.value)} onKeyDown={e => { e.stopPropagation(); if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask_(v) } }} /><Btn kind="primary" icon={Send} aria-label="Send" disabled={!v.trim() || busy} onClick={() => ask_(v)} /></div>
  </>
}
