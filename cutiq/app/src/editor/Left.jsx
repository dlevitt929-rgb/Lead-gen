import { useEffect, useMemo, useRef, useState } from 'react'
import { AudioLines, FolderPlus, ImagePlus, Play, Plus, Sparkles, Square, Star, Upload } from 'lucide-react'
import { act, call, cEnd, clamp, clipMedia, clock, cx, desktop, get, importFiles, importMedia, nice, op, pickPath, saveSettings, seqLen, set, toast, url, useSelected, useSeq, useStore, waitJob } from '../core'
import * as C from '../commands'
import { listen, stopSource } from '../player'
import { Btn, Empty, Field, Icon, Section, Select, Slider, Toggle, ask, menu } from '../ui'
import Candidates from '../pages/Candidates'
import { addMedia } from './Timeline'

export default function Left({ tab }) {
  const T = { media: Media, titles: Titles, captions: Captions, effects: Effects, transitions: Transitions, music: Music, ai: Tools }[tab] || Media
  return <div className="pane"><T /></div>
}
const dragData = x => ({ draggable: true, onDragStart: e => { e.dataTransfer.setData('cutiq', JSON.stringify(x)); e.dataTransfer.effectAllowed = 'copy' } })
export const run = async (name, args, done) => { const id = await act(name, args); for (const i of [].concat(id || []).filter(x => typeof x === 'string')) { try { const r = await waitJob(i); done && toast(typeof done === 'function' ? done(r) : done, 'good') } catch (e) { if (!e.cancelled) toast(e.message, 'error') } } }

function Media() {
  const { project, status, mediaSel } = useStore(), [q, setQ] = useState(''), [tab, setTab] = useState('clips'), last = useRef()
  const ms = Object.values(project.media).filter(m => m.name.toLowerCase().includes(q.toLowerCase()))
  const pick = (e, m) => { const s = get().mediaSel; if (e.shiftKey && last.current) { const i = ms.findIndex(x => x.id === last.current), j = ms.indexOf(m); set({ mediaSel: ms.slice(Math.min(i, j), Math.max(i, j) + 1).map(x => x.id) }) } else set({ mediaSel: e.ctrlKey || e.metaKey ? (s.includes(m.id) ? s.filter(x => x !== m.id) : [...s, m.id]) : [m.id] }); last.current = m.id }
  const right = (e, m) => { if (!get().mediaSel.includes(m.id)) set({ mediaSel: [m.id] }); const ids = get().mediaSel.length ? get().mediaSel : [m.id]; menu(e, [['Add to timeline', () => addMedia(ids)], ['Insert at playhead', () => op({ op: 'add_media', media: m.id, start: Math.floor(get().playhead), insert: true }, 'Insert clip')], ['Open in Media Library', () => set({ page: 'library' })], ['Rename…', async () => { const name = await ask('Rename', m.name); if (name) op({ op: 'update_media', id: m.id, patch: { name } }, 'Rename') }], [m.favourite ? 'Remove favourite' : 'Favourite', () => op({ op: 'update_media', id: m.id, patch: { favourite: !m.favourite } }, 'Favourite')], null, ['Analyse', () => run('analyse', { ids })], m.kind === 'video' && ['Make preview copy', () => run('media.proxy', { ids })], ids.length > 1 && ['Synchronise as multicam', () => run('multicam', { ids }, 'Multicam timeline created')], null, ['Remove from project', () => op({ op: 'remove_media', ids }, 'Remove media'), { danger: true }]]) }
  return (
    <div style={{ display: 'contents' }}>
      <div className="tabs">{[['clips', 'Clips'], ['scores', 'Scored moments']].map(([k, l]) => <button type="button" key={k} className={cx(tab === k && 'on')} onClick={() => setTab(k)}>{l}</button>)}</div>
      <div className="scroll" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); e.dataTransfer.files.length && importFiles([...e.dataTransfer.files]) }}>
        {tab === 'scores' ? <Candidates compact brief={project.brief?.styles ? project.brief : {}} /> : <>
          <div className="row"><Btn small icon={ImagePlus} className="grow" onClick={() => importMedia()}>Import</Btn><Btn small icon={FolderPlus} onClick={() => importMedia(true)}>Folder</Btn></div>
          {Object.keys(project.media).length > 5 && <input className="input" placeholder="Search clips" aria-label="Search clips" value={q} onChange={e => setQ(e.target.value)} />}
          {ms.length ? <div className="media">{ms.map(m => (
            <button type="button" key={m.id} className={cx('mi', mediaSel.includes(m.id) && 'on')} aria-pressed={mediaSel.includes(m.id)} title={`${m.name}\nDouble-click to add to the timeline`} onClick={e => pick(e, m)} onDoubleClick={() => addMedia([m.id])} onContextMenu={e => right(e, m)} draggable onDragStart={e => { const ids = mediaSel.includes(m.id) ? mediaSel : [m.id]; e.dataTransfer.setData('cutiq', JSON.stringify({ media: ids })) }}>
              <span className="pic">{m.kind === 'audio' ? <AudioLines size={22} strokeWidth={1.4} /> : <img src={url('thumb', { m: m.id, t: Math.min(1, m.duration / 2 || 0), h: 90 })} alt="" loading="lazy" />}{m.kind !== 'image' && <span className="tag br">{clock(m.duration)}</span>}{m.favourite && <span className="tag tl warn"><Star size={10} fill="currentColor" /></span>}{status[m.id]?.missing && <span className="tag tl bad">Missing</span>}</span><span className="n ell">{m.name}</span></button>))}</div>
            : <Empty icon={Upload} title={q ? 'No match' : 'Drop footage here'}><p>{q ? '' : 'Video, photos and sound. Originals are never changed.'}</p></Empty>}
        </>}
      </div>
      {tab === 'clips' && mediaSel.length > 0 && <div className="composer"><Btn small kind="primary" className="grow" icon={Plus} onClick={() => addMedia(mediaSel)}>Add {mediaSel.length > 1 ? `${mediaSel.length} clips` : ''} to timeline</Btn></div>}
    </div>
  )
}

function Titles() {
  const { boot } = useStore()
  return <div className="scroll"><p>Titles are placed at the playhead. Edit the words on the right.</p><div className="tiles">{Object.entries(boot.titles).map(([n, t]) => <button type="button" className="tile" key={n} {...dragData({ clip: { kind: 'text', name: n, text: { content: t.content, style: t.style }, ...(t.pos ? { transform: { x: t.pos[0], y: t.pos[1] } } : {}) } })} onClick={() => C.addText(n, t)}>{n}</button>)}</div></div>
}

function Effects() {
  const { boot, settings } = useStore(), g = useSelected(), [q, setQ] = useState(''), adv = settings.mode === 'advanced'
  const ids = g.filter(x => x.t.kind !== 'audio').map(x => x.c.id), groups = [...new Set(boot.effects.map(e => e.group))], P = settings.effect_presets || {}
  const add = type => op({ op: 'add_effect', ids, type }, 'Add effect').then(r => r && set({ right: 'effects' }))
  return (
    <div className="scroll">
      <input className="input" placeholder="Search effects" aria-label="Search effects" value={q} onChange={e => setQ(e.target.value)} />
      {!ids.length && <p>Select a clip, or drag an effect onto one.</p>}
      {Object.keys(P).length > 0 && <Section title="Your presets"><div className="tiles">{Object.entries(P).map(([n, l]) => <button type="button" className="tile" key={n} disabled={!ids.length} onClick={() => op(l.map(e => ({ op: 'add_effect', ids, type: e.type, params: e.params })), `Preset ${n}`)} onContextMenu={e => menu(e, [['Delete preset', () => { const c = { ...P }; delete c[n]; saveSettings({ effect_presets: c }) }, { danger: true }]])}>{n}</button>)}</div></Section>}
      {groups.map(k => { const L = boot.effects.filter(e => e.group === k && e.label.toLowerCase().includes(q.toLowerCase())); return L.length > 0 && <Section title={k} key={k}><div className="tiles">{L.map(e => <button type="button" className="tile" key={e.id} title={e.note} disabled={false} aria-disabled={!ids.length} {...dragData({ effect: e.id })} onClick={() => (ids.length ? add(e.id) : toast('Select a clip first.'))}>{e.label}</button>)}</div></Section> })}
    </div>
  )
}

function Transitions() {
  const { boot } = useStore(), s = useSeq(), g = useSelected().filter(x => x.t.kind !== 'audio'), cur = g[0]?.c.transition
  const put = type => op(g.map(x => ({ op: 'set_transition', id: x.c.id, transition: { ...(x.c.transition || { dur: Math.round(s.fps / 2) }), type } })), 'Add transition')
  const all = () => { const t = cur?.type || 'dissolve', L = s.tracks.filter(x => x.kind === 'video' && !x.locked).flatMap(x => x.clips.filter(c => x.clips.some(d => cEnd(d) === c.start))); L.length ? op(L.map(c => ({ op: 'set_transition', id: c.id, transition: cur || { type: t, dur: Math.round(s.fps / 2) } })), 'Add transitions') : toast('There are no cuts between clips yet.') }
  const up = p => op(g.filter(x => x.c.transition).map(x => ({ op: 'set_transition', id: x.c.id, transition: { ...x.c.transition, ...p } })), 'Change transition', true)
  return (
    <div className="scroll">
      <p>{g.length ? 'Added at the start of the selected clip.' : 'Select the clip that comes after the cut, or drag a transition onto it.'}</p>
      {cur && <div className="col"><Slider label="Length" value={+(cur.dur / s.fps).toFixed(2)} min={0.1} max={3} step={0.05} def={0.5} unit=" s" onChange={v => up({ dur: Math.round(v * s.fps) })} />{boot.transitions.find(t => t.id === cur.type)?.directional && <Field row label="Direction"><Select value={cur.dir} onChange={dir => up({ dir })} options={['left', 'right', 'up', 'down']} /></Field>}<Slider label="Strength" value={Math.round(cur.intensity * 100)} def={60} unit="%" onChange={v => up({ intensity: v / 100 })} /><Field row label="Speed"><Select value={cur.ease} onChange={ease => up({ ease })} options={[['linear', 'Even'], ['in', 'Slow start'], ['out', 'Slow end'], ['inout', 'Smooth']]} /></Field><div className="row"><Btn small onClick={() => op(g.map(x => ({ op: 'set_transition', id: x.c.id, transition: null })), 'Remove transition')}>Remove</Btn><Btn small onClick={all}>Use on every cut</Btn></div></div>}
      <div className="tiles">{boot.transitions.map(t => <button type="button" key={t.id} className="tile" style={cur?.type === t.id ? { borderColor: 'var(--blue)' } : null} {...dragData({ transition: t.id })} onClick={() => (g.length ? put(t.id) : toast('Select the clip after the cut first.'))}>{t.label}</button>)}</div>
    </div>
  )
}

function Music() {
  const { boot, project, listening, jobs, settings } = useStore(), s = useSeq()
  const [mood, setMood] = useState('ambient'), busy = Object.values(jobs).some(j => j.kind === 'music' && ['queued', 'running'].includes(j.state))
  const own = Object.values(project.media).filter(m => m.kind === 'audio'), track = s.tracks.find(t => t.role === 'music')
  return (
    <div className="scroll">
      <Section title="Original music"><p>Composed on this computer to the length of your timeline. Free to use anywhere.</p>
        <Field row label="Mood"><Select value={mood} onChange={setMood} options={Object.entries(boot.moods)} /></Field>
        <Btn icon={Sparkles} busy={busy} onClick={() => run('music.compose', { mood }, 'Music added')}>{track?.clips.length ? 'Replace music' : 'Compose and add'}</Btn>
        {track && <><Toggle label="Lower under speech" on={track.duck} onChange={duck => op({ op: 'update_track', id: track.id, patch: { duck } }, 'Ducking')} />{track.duck && <Slider label="Lower by" value={Math.abs(s.duck_db ?? -10)} min={2} max={30} def={10} unit=" dB" onChange={v => op({ op: 'update_sequence', patch: { duck_db: -v } }, 'Ducking amount', true)} />}<Slider label="Volume" value={track.volume} min={-40} max={6} step={0.5} unit=" dB" onChange={volume => op({ op: 'update_track', id: track.id, patch: { volume } }, 'Music volume', true)} />{track.clips[0] && <div className="row"><Btn small onClick={() => C.beats(track.clips[0].id)}>Mark the beats</Btn></div>}</>}</Section>
      <Section title="Sound effects"><div className="tiles">{Object.entries(boot.sfx).map(([k, l]) => <button type="button" className="tile" key={k} onClick={() => act('sfx.add', { name: k, frame: Math.floor(get().playhead) }, `${l} added at the playhead`)}>{l}</button>)}</div></Section>
      <Section title="Your sound files" side={<Icon icon={Plus} label="Import sound" onClick={() => importMedia()} />}>{own.length ? own.map(m => <div className="row" key={m.id}><Icon size={14} icon={listening === `${m.id}:0` ? Square : Play} label={listening === `${m.id}:0` ? 'Stop' : `Listen to ${m.name}`} onClick={() => (listening === `${m.id}:0` ? stopSource() : listen(m.id, 0, 20))} /><span className="grow ell">{m.name}</span><small>{clock(m.duration)}</small><Icon icon={Plus} size={14} label={`Add ${m.name}`} onClick={() => addMedia([m.id])} /></div>) : <p>Import an MP3 or WAV to use your own music.</p>}</Section>
    </div>
  )
}

/** Captions and editing the video by editing its words. */
function Captions() {
  const { boot, project, status, playhead } = useStore(), s = useSeq(), [tab, setTab] = useState('text'), [words, setWords] = useState([]), [sel, setSel] = useState(null), box = useRef()
  const cap = s.tracks.find(t => t.role === 'captions' && t.clips.length), [style, setStyle] = useState('Clean')
  const n = Object.values(status).filter(x => x.transcript).length
  useEffect(() => { call('words').then(setWords, () => {}) }, [project, n])
  const paras = useMemo(() => { const o = []; words.forEach((w, i) => { if (!o.length || w.a - words[i - 1].b > s.fps * 1.1 || (w.clip && w.clip !== words[i - 1].clip && /[.!?]$/.test(words[i - 1].w)) || (w.speaker && w.speaker !== words[i - 1].speaker)) o.push([]); o.at(-1).push([w, i]) }); return o }, [words])
  const [a, b] = sel ? [Math.min(...sel), Math.max(...sel)] : [-1, -1], now = tab === 'text' ? words.findIndex(w => playhead >= w.a && playhead < w.b) : -1
  const del = async () => { if (!sel) return; const L = words.length, x = a > 0 ? Math.max(words[a - 1].b, words[a].a - 3) : words[a].a, y = b + 1 < L ? Math.min(words[b + 1].a, words[b].b + 3) : words[b].b; setSel(null); await op({ op: 'remove_range', a: x, b: y, ripple: true }, 'Delete words') }
  const keepOnly = () => { if (!sel) return; const e = seqLen(s); op({ op: 'remove_ranges', ranges: [[0, Math.max(0, words[a].a - 4)], [Math.min(e, words[b].b + 6), e]].filter(r => r[1] > r[0]) }, 'Keep selection'); setSel(null) }
  const chat = async text => { const p = await act('chat.plan', { text, selection: [], playhead: 0 }); if (p?.ops.length) { await act('chat.apply', { plan: p }); toast(p.reply) } else if (p) toast(p.reply) }
  const imp = async () => { const f = await pickPath(['srt', 'vtt']); if (f) act('captions.import', { ...(typeof f === 'string' ? { path: f } : { text: f.text }), style }, k => `${k} subtitles imported`) }
  const restyle = v => { setStyle(v); if (cap) op({ op: 'style_captions', style: boot.caption_styles[v] }, 'Caption style') }
  return (
    <div style={{ display: 'contents' }}>
      <div className="tabs">{[['text', 'Edit by text'], ['caps', 'Captions']].map(([k, l]) => <button type="button" key={k} className={cx(tab === k && 'on')} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tab === 'text' ? <>
        <div className="scroll" ref={box}>{words.length ? <><p>Click a word to go there. Drag across words, then delete them to cut the video.</p><div className="words">{paras.map((p, k) => <p key={k}><time>{clock(p[0][0].a / s.fps)}</time>{p[0][0].speaker && <small>Speaker {p[0][0].speaker} </small>}{p.map(([w, i]) => <span key={i} data-i={i} className={cx(i >= a && i <= b && 'sel', i === now && 'now', /^(um+|uh+|erm*|hmm+|ah+)[.,]?$/i.test(w.w.trim()) && 'fil')} onPointerDown={e => { if (e.button) return; e.preventDefault(); const from = e.shiftKey && sel ? sel[0] : i; if (e.shiftKey) setSel([from, i]); else { setSel(null); C.pause(); C.seek(w.a) } const mv = q => { const t = document.elementFromPoint(q.clientX, q.clientY)?.dataset?.i; if (t !== undefined) setSel([from, +t]) }, up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up) }; addEventListener('pointermove', mv); addEventListener('pointerup', up) }}>{w.w.trim()} </span>)}</p>)}</div></>
          : <Empty icon={AudioLines} title="No words yet"><p>{boot.whisper ? 'Transcribe the clips on this timeline to edit them like a document.' : 'Install a speech model first, then transcribe.'}</p>{boot.whisper ? <Btn onClick={() => { const ids = [...new Set(s.tracks.flatMap(t => t.clips).map(c => clipMedia(project, c)).filter(m => m?.has_audio && !m.generated).map(m => m.id))]; ids.length ? run('analyse', { ids }) : toast('Add clips with speech to the timeline first.') }}>Transcribe timeline</Btn> : <Btn onClick={() => set({ page: 'settings', settingsTab: 'models' })}>Get a speech model</Btn>}</Empty>}</div>
        {words.length > 0 && <div className="composer" style={{ flexWrap: 'wrap' }}>{sel ? <><Btn small kind="primary" onClick={del}>Delete {b - a + 1} word{b > a ? 's' : ''}</Btn><Btn small onClick={keepOnly}>Keep only these</Btn><Btn small kind="ghost" onClick={() => setSel(null)}>Clear</Btn></> : <><Btn small onClick={() => chat('Remove filler words')}>Remove fillers</Btn><Btn small onClick={() => chat('Remove awkward silences')}>Remove silences</Btn></>}</div>}
      </> : <div className="scroll">
        <Field label="Style"><Select value={style} onChange={restyle} options={Object.keys(boot.caption_styles)} /></Field>
        <div className="row wrap"><Btn icon={Sparkles} kind={cap ? '' : 'primary'} onClick={() => act('captions.generate', { style }, k => `${k} captions created`)}>{cap ? 'Create again' : 'Create captions'}</Btn><Btn icon={Upload} onClick={imp}>Import SRT or VTT</Btn></div>
        {cap && <><Slider label="Height" value={cap.clips[0].transform.y} min={-0.48} max={0.48} step={0.01} def={s.height > s.width ? 0.2 : 0.36} onChange={y => op({ op: 'style_captions', style: cap.clips[0].text.style, y }, 'Caption height', true)} />
          <div className="row wrap"><Btn small onClick={async () => { const p = await act('export.interchange', { kind: 'srt' }); if (p) toast(`Saved ${p}`, 'good', desktop && { label: 'Show file', run: () => desktop.reveal(p) }) }}>Export SRT</Btn><Btn small onClick={async () => { const p = await act('export.interchange', { kind: 'vtt' }); if (p) toast(`Saved ${p}`, 'good') }}>Export VTT</Btn><Btn small onClick={() => act('translate_captions', {}, 'Captions translated')}>Use English translation</Btn></div>
          <div className="col" style={{ gap: 4 }}>{cap.clips.map(c => <CapRow key={c.id} c={c} fps={s.fps} />)}</div></>}
      </div>}
    </div>
  )
}
function CapRow({ c, fps }) {
  const [v, setV] = useState(c.text.content)
  useEffect(() => setV(c.text.content), [c.text.content])
  return <div className="row" style={{ alignItems: 'start' }}><button type="button" className="dim num-t" style={{ fontSize: 11, paddingTop: 7, width: 34 }} onClick={() => { C.seek(c.start + 1); set({ sel: [c.id] }) }}>{clock(c.start / fps)}</button><textarea className="input" rows={1} style={{ minHeight: 30, fieldSizing: 'content' }} aria-label="Caption text" value={v} onChange={e => setV(e.target.value)} onKeyDown={e => e.stopPropagation()} onBlur={() => v !== c.text.content && op({ op: 'update', ids: [c.id], patch: { text: { content: v, words: retime(c, v) } } }, 'Edit caption')} /></div>
}
/** Keep word timing when a caption is corrected. */
export function retime(c, text) {
  const w = c.text.words || [], n = text.split(/\s+/).filter(Boolean)
  if (!w.length) return []
  if (n.length === w.length) return w.map((x, i) => ({ ...x, w: n[i] }))
  const a = w[0].s, b = w.at(-1).e, T = n.reduce((q, x) => q + x.length + 1, 0)
  let at = a
  return n.map(x => { const s = at; at += ((b - a) * (x.length + 1)) / T; return { w: x, s: +s.toFixed(3), e: +at.toFixed(3) } })
}

function Tools() {
  const { project, settings } = useStore(), s = useSeq(), g = useSelected(), vid = g.filter(x => ['video', 'image', 'multicam'].includes(x.c.kind)), v = vid.find(x => x.c.kind === 'video')?.c, ids = vid.map(x => x.c.id)
  const [st, setSt] = useState(60), txt = g.find(x => x.c.kind === 'text')?.c, sound = g.find(x => x.c.kind === 'audio' || x.c.link)
  const chat = async text => { const p = await act('chat.plan', { text, selection: get().sel, playhead: Math.floor(get().playhead) }); if (!p) return; if (p.ops.length) { await act('chat.apply', { plan: p }); toast(p.reply, 'good') } else toast(p.reply) }
  const track = target => set({ draw: { text: 'Draw a box around what to follow', done: async box => { const f = Math.floor(get().playhead), P = await act('geometry', { clip: v.id, frame: f }); if (!P) return; const [o, x, , y] = P, D = (x[0] - o[0]) * (y[1] - o[1]) - (x[1] - o[1]) * (y[0] - o[0]), inv = (a, b) => [((a - o[0]) * (y[1] - o[1]) - (b - o[1]) * (y[0] - o[0])) / D, ((x[0] - o[0]) * (b - o[1]) - (x[1] - o[1]) * (a - o[0])) / D]; const p1 = inv(box[0], box[1]), p2 = inv(box[0] + box[2], box[1] + box[3]), X = clamp(Math.min(p1[0], p2[0]), 0, 1), Y = clamp(Math.min(p1[1], p2[1]), 0, 1); run('track.object', { clip: v.id, box: [X, Y, clamp(Math.max(p1[0], p2[0]), 0, 1) - X, clamp(Math.max(p1[1], p2[1]), 0, 1) - Y], frame: f, target, text_clip: txt?.id }, r => (r.lost_at != null ? `Followed until ${r.lost_at.toFixed(1)} s, then lost it. Continue by hand from there.` : 'Tracking finished')) } } })
  const here = v && v.start <= get().playhead && cEnd(v) > get().playhead
  const Need = ({ ok, children }) => (ok ? null : <small>{children}</small>)
  return (
    <div className="scroll">
      <Section title="Whole timeline"><div className="tiles">{[['Remove silences', 'Remove awkward silences'], ['Remove filler words', 'Remove filler words'], ['Match colours', 'Match the colours'], ['Clean the sound', 'Clean up the audio'], ['Cut to the beat', 'Make the cuts match the beat'], ['Remove repeats', 'Remove repeated clips']].map(([l, t]) => <button type="button" className="tile" key={l} onClick={() => chat(t)}>{l}</button>)}</div></Section>
      <Section title="Framing"><Need ok={ids.length}>Select a video clip first.</Need><div className="tiles"><button type="button" className="tile" disabled={!ids.length} onClick={() => act('reframe', { ids }, 'Framing follows the subject')}>Follow the subject</button><button type="button" className="tile" disabled={!v} onClick={() => run('speaker_layout', { clip: v.id }, 'Speakers stacked')}>Stack two speakers</button></div>
        {v && <><Slider label="Steadiness" value={st} min={10} max={100} def={60} onChange={setSt} /><Btn small onClick={() => run('stabilise', { clip: v.id, strength: st / 100 }, 'Clip stabilised')}>Stabilise shaky footage</Btn></>}
        <div className="tiles">{['side by side', 'stacked', 'picture in picture', 'grid of four'].map(k => <button type="button" className="tile" key={k} disabled={ids.length < (k === 'grid of four' ? 4 : 2)} title={ids.length < 2 ? 'Select two or more clips on different tracks' : ''} onClick={() => act('layout', { ids, kind: k }, 'Layout applied')}>{nice(k)}</button>)}</div></Section>
      <Section title="Follow an object"><Need ok={here}>Select a video clip and move the playhead over it.</Need><div className="tiles">{[['blur', 'Blur it'], ['centre', 'Keep it centred'], ['mask', 'Mask it'], ['text', 'Attach a title']].map(([k, l]) => <button type="button" className="tile" key={k} disabled={!here || (k === 'text' && !txt)} title={k === 'text' && !txt ? 'Also select a title (Ctrl+click)' : ''} onClick={() => track(k)}>{l}</button>)}</div></Section>
      <Section title="Privacy"><Need ok={v}>Select a video clip first.</Need><div className="tiles">{[['face_blur', 'Blur faces', 'track.faces'], ['plate_blur', 'Blur number plates', 'track.plates']].map(([e, l, a]) => <button type="button" className="tile" key={e} disabled={!v} onClick={async () => { await op({ op: 'add_effect', ids, type: e }, l); set({ right: 'effects' }); run(a, { ids: [...new Set(vid.map(x => x.c.media).filter(Boolean))] }, 'Tracking finished. Check the result before sharing.') }}>{l}</button>)}<button type="button" className="tile" disabled={!v} onClick={async () => { await op({ op: 'add_effect', ids, type: 'region_blur' }, 'Blur an area'); set({ right: 'effects' }) }}>Blur an area</button></div></Section>
      <Section title="Several cameras"><p>Select recordings of the same moment in Media, then choose Synchronise as multicam from the right-click menu.</p>{g[0]?.c.kind === 'multicam' && <Angles c={g[0].c} />}
        {v && <Btn small onClick={e => { const L = Object.values(project.media).filter(m => m.has_audio && m.id !== v.media && !m.generated); L.length ? menu(e, L.map(m => [m.name, () => run('audio.sync', { clip: v.id, media: m.id }, 'Separate sound synchronised')])) : toast('Import the separate sound recording first.') }}>Use sound from a separate recorder</Btn>}</Section>
    </div>
  )
}
export function Angles({ c }) {
  const p = useStore(s => s.project)
  return <div className="col"><small>Choose a camera. During the clip, this cuts to it at the playhead.</small><div className="media">{c.angles.map((a, i) => { const m = p.media[a.media]; return m.kind === 'video' && <button type="button" key={i} className={cx('mi', c.angle === i && 'on')} onClick={async () => { const r = await op({ op: 'switch_angle', id: c.id, angle: i, frame: Math.floor(get().playhead) }, 'Switch camera'); if (r) set({ sel: [r[0]] }) }}><span className="pic"><img src={url('thumb', { m: m.id, t: a.offset + 1, h: 90 })} alt="" /></span><span className="n ell">{m.name}</span></button> })}</div></div>
}
