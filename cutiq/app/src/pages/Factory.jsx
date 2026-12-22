import { useEffect, useMemo, useState } from 'react'
import { Clapperboard, Copy, Download, ImageDown, Trash2, X } from 'lucide-react'
import { act, call, clock, desktop, get, op, set, toast, url, useStore, waitJob } from '../core'
import { Bar, Btn, Empty, Field, Icon, Num, Seg, Select, Slider, Text, Toggle } from '../ui'
import { BriefForm, Footage } from './Brief'

const keep = {}
export default function Factory() {
  const { boot, project, jobs } = useStore()
  const [b, setB] = useState(() => keep.b || { ...boot.brief, styles: ['reels'], platform: 'reels', aspect: '9:16', caption_style: 'Bold highlight' })
  const [ids, setIds] = useState(keep.ids ?? null), [n, setN] = useState(keep.n || 5), [len, setLen] = useState(keep.len || '30'), [layout, setLayout] = useState(!!keep.layout), [job, setJob] = useState(null), [notes, setNotes] = useState([])
  Object.assign(keep, { b, ids, n, len, layout })
  const j = job && jobs[job], has = Object.values(project?.media || {}).some(m => !m.generated)
  const shorts = (project?.order || []).map(i => project.sequences[i]).filter(s => s?.info?.meta)
  const go = async () => {
    const id = await act('auto.shorts', { brief: { ...b, media: ids || [] }, count: n, durations: len === 'mix' ? [15, 30, 45, 60] : [+len], aspect: b.aspect, layout })
    if (!id) return
    setJob(id)
    try { setNotes((await waitJob(id)).notes) } catch (e) { if (!e.cancelled) toast(e.message, 'error') }
    setJob(null)
  }
  return (
    <div className="page">
      <header><div><h1>Content Factory</h1><p>Turn long recordings into several different short videos. Each one uses its own passage, so nothing repeats.</p></div></header>
      <div className="two">
        <div className="col" style={{ gap: 20 }}>
          <Footage ids={ids} setIds={setIds} />
          <section className="panel">
            <div className="grid2">
              <Field label="How many videos"><Num label="How many videos" value={n} min={1} max={30} onChange={v => setN(Math.round(v))} /></Field>
              <Field label="Length"><Select value={len} onChange={setLen} options={[['15', 'About 15 seconds'], ['30', 'About 30 seconds'], ['45', 'About 45 seconds'], ['60', 'About 60 seconds'], ['90', 'About 90 seconds'], ['mix', 'A mix of lengths']]} /></Field>
            </div>
            <Field label="Topic (optional)"><input className="input" value={b.topic} placeholder="For example: advice for young people" onChange={e => setB({ ...b, topic: e.target.value })} /></Field>
            <Toggle label="Stack two speakers" hint="When two people sit apart in one shot, show both, one above the other" on={layout} onChange={setLayout} />
            {j ? <div className="col"><div className="row"><span className="spin" /><span className="grow ell">{j.message || 'Starting'}</span><Btn small icon={X} onClick={() => call('jobs.cancel', { id: job })}>Cancel</Btn></div><Bar v={j.progress} /></div> : <div className="row"><Btn kind="primary" className="big" icon={Clapperboard} disabled={!has || !b.styles.length} onClick={go}>Make {n} video{n > 1 ? 's' : ''}</Btn>{!has && <span className="dim">Add footage first.</span>}</div>}
            {notes.map(x => <p key={x}>{x}</p>)}
          </section>
        </div>
        <section className="panel"><h2>Settings</h2><BriefForm b={b} put={p => setB(v => ({ ...v, ...p }))} shorts /></section>
      </div>
      <section className="col">
        <div className="row"><h2 className="grow">Your shorts</h2>{shorts.length > 0 && <Btn icon={Download} onClick={() => set({ modal: { type: 'export', seqs: shorts.map(s => s.id), preset: 'Instagram Reels' } })}>Export all {shorts.length}</Btn>}</div>
        {shorts.length ? shorts.map(s => <Short key={s.id} s={s} />) : <div className="panel"><Empty icon={Clapperboard} title="Nothing here yet"><p>Finished shorts appear here with suggested titles, descriptions, hashtags and thumbnails.</p></Empty></div>}
      </section>
    </div>
  )
}

const copy = t => navigator.clipboard.writeText(t).then(() => toast('Copied'), () => toast('The clipboard is not available.', 'error'))
function Short({ s }) {
  const m = s.info.meta, L = useMemo(() => Math.max(0, ...s.tracks.flatMap(t => t.clips.map(c => c.start + c.dur))), [s])
  const [th, setTh] = useState(null)
  const meta = patch => op({ op: 'update_sequence', seq: s.id, patch: { info: { ...s.info, meta: { ...m, ...patch } } } }, 'Edit details')
  const open = async () => { await op({ op: 'activate', seq: s.id }, 'Open edit'); set({ page: 'editor' }) }
  return (
    <article className="panel vert">
      <div className="col"><button type="button" onClick={open} aria-label={`Open ${s.name}`}><img className="shot" style={{ maxHeight: 300, objectFit: 'contain' }} src={url('frame', { s: s.id, f: Math.round(L * 0.3), h: 320 })} alt="" /></button><small className="num-t">{clock(L / s.fps)}, {s.width} × {s.height}</small></div>
      <div className="col">
        <div className="row"><h3 className="grow ell">{s.name}</h3><Btn small onClick={open}>Open in editor</Btn><Btn small icon={ImageDown} onClick={() => setTh(!th)}>Thumbnail</Btn><Btn small icon={Download} onClick={() => set({ modal: { type: 'export', seqs: [s.id], preset: 'Instagram Reels' } })}>Export</Btn><Icon icon={Trash2} label="Delete this short" onClick={() => op({ op: 'remove_sequence', seq: s.id }, 'Delete short')} /></div>
        <Field label="Title"><div className="row"><Text label="Title" value={m.titles[0] || ''} onCommit={v => meta({ titles: [v, ...m.titles.slice(1)] })} /><Icon icon={Copy} label="Copy title" onClick={() => copy(m.titles[0] || '')} /></div></Field>
        {m.titles.length > 1 && <div className="chips">{[...new Set(m.titles)].filter(t => t !== m.titles[0]).slice(0, 4).map((t, i) => <button type="button" className="chip" key={i} title="Use this title" onClick={() => meta({ titles: [t, ...m.titles.filter(x => x !== t)] })}>{t}</button>)}</div>}
        <Field label="Description"><Text area label="Description" value={m.description} onCommit={description => meta({ description })} /></Field>
        <div className="row"><p className="grow sel">{m.hashtags.join(' ')}</p><Btn small icon={Copy} onClick={() => copy(`${m.titles[0]}\n\n${m.description}\n\n${m.hashtags.join(' ')}`)}>Copy all</Btn></div>
        {th && <Thumb s={s} text={m.titles[0] || ''} />}
      </div>
    </article>
  )
}

export function Thumb({ s, text: t0 }) {
  const [fr, setFr] = useState(null), [f, setF] = useState(null), [text, setText] = useState(t0.split(' ').slice(0, 5).join(' ')), [y, setY] = useState(0.25), [size, setSize] = useState(170), [color, setColor] = useState('#ffffff'), [busy, setBusy] = useState(false)
  const { boot } = useStore(), [font, setFont] = useState('Anton-400'), [pv, setPv] = useState('')
  useEffect(() => { if (f == null) return; let on = 1; const t = setTimeout(() => call('thumbs.save', { seq: s.id, frame: f, text, y, style: { size, color, font }, preview: true }).then(r => on && setPv(r), () => {}), 200); return () => { on = 0; clearTimeout(t) } }, [f, text, y, size, color, font, s.id])
  useEffect(() => { call('thumbs.suggest', { seq: s.id }).then(r => { setFr(r); setF(r[0]) }, e => { toast(e.message, 'error'); setFr([]) }) }, [s.id])
  if (!fr) return <div className="row dim"><span className="spin" />Looking for sharp frames with a clear face</div>
  const save = async () => { setBusy(true); const p = await act('thumbs.save', { seq: s.id, frame: f, text, y, style: { size, color, font } }); setBusy(false); if (p) toast(`Saved ${p.split(/[\\/]/).pop()}`, 'good', desktop && { label: 'Show file', run: () => desktop.reveal(p) }) }
  return (
    <div className="col">
      <img className="shot" alt="Thumbnail preview" src={pv || undefined} style={{ height: 280, width: 'auto', alignSelf: 'flex-start', aspectRatio: `${s.width}/${s.height}` }} />
      <div className="row" style={{ overflow: 'auto' }}>{fr.map(x => <button type="button" key={x} aria-label={`Frame ${x}`} aria-pressed={x === f} onClick={() => setF(x)} style={{ flex: 'none', borderRadius: 6, overflow: 'hidden', boxShadow: x === f ? '0 0 0 2px var(--blue)' : 'none' }}><img src={url('frame', { s: s.id, f: x, h: 130 })} height="130" alt="" style={{ display: 'block' }} /></button>)}</div>
      <div className="grid2"><Field label="Text on the picture"><input className="input" value={text} onChange={e => setText(e.target.value)} /></Field><Field label="Font"><Select value={font} onChange={setFont} options={boot.fonts} /></Field></div>
      <div className="grid2"><Slider label="Height" value={y} min={-0.45} max={0.45} step={0.01} def={0.25} onChange={setY} /><Slider label="Text size" value={size} min={40} max={400} def={170} onChange={setSize} /></div>
      <div className="row"><input type="color" aria-label="Text colour" value={color} onChange={e => setColor(e.target.value)} /><Btn small kind="primary" busy={busy} disabled={f == null} onClick={save}>Save thumbnail</Btn></div>
    </div>
  )
}
