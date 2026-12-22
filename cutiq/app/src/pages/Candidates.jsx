// Scored clips with reasons; the user's marks steer the next automatic edit.
import { useEffect, useState } from 'react'
import { ArrowUp, Ban, Lock, Play, Plus, Star, Square } from 'lucide-react'
import { act, call, clock, op, set, toast, url, useStore, waitJob } from '../core'
import { listen, stopSource } from '../player'
import { Btn, Empty, Icon, Score, Seg } from '../ui'

const MARK = { favourite: Star, priority: ArrowUp, lock: Lock, reject: Ban }
export default function Candidates({ brief, compact }) {
  const { project, status, boot, listening, jobs } = useStore()
  const [list, setList] = useState(null), [f, setF] = useState('all'), [open, setOpen] = useState(null), [busy, setBusy] = useState(false)
  const ms = Object.values(project?.media || {}).filter(m => !m.generated && m.role !== 'music')
  const todo = ms.filter(m => (m.kind !== 'audio' && !status[m.id]?.visual) || (m.has_audio && m.kind === 'audio' && !status[m.id]?.transcript))
  const key = JSON.stringify([brief?.styles, brief?.topic, brief?.media, project?.clip_marks, Object.values(status).filter(s => s.visual).length])
  useEffect(() => { let on = 1; if (ms.length) call('auto.candidates', { brief }).then(r => on && setList(r), e => toast(e.message, 'error')); return () => { on = 0 } }, [key])
  const analyse = async () => { setBusy(true); const j = await act('analyse', { ids: todo.map(m => m.id) }); for (const i of j || []) await waitJob(i).catch(() => {}); setBusy(false) }
  if (!ms.length) return <section className="panel"><Empty title="No footage yet"><p>Import clips first. They are then scored for your chosen style.</p></Empty></section>
  const marks = project.clip_marks
  const L = (list || []).filter(c => (f === 'all' ? true : f === 'marked' ? marks[c.key] : c.kind === f))
  const run = Object.values(jobs).filter(j => j.kind === 'analyse' && ['queued', 'running'].includes(j.state))
  return (
    <section className={compact ? 'col' : 'panel'}>
      <div className="row wrap"><Seg label="Show" value={f} onChange={setF} options={[['all', 'All'], ['dialogue', 'Speech'], ['visual', 'Pictures'], ['marked', 'Marked']]} /><span className="grow" />{todo.length > 0 && <Btn small busy={busy || run.length > 0} onClick={analyse}>Analyse {todo.length} clip{todo.length > 1 ? 's' : ''}</Btn>}</div>
      {list === null ? <Empty title="Scoring clips" /> : !L.length ? <Empty title={todo.length ? 'Nothing analysed yet' : 'Nothing here'}><p>{todo.length ? 'Analyse your clips to see scores, reasons and transcripts.' : 'No clips match this filter.'}</p></Empty> :
        <div className="col" style={{ gap: 4 }}>{L.slice(0, 120).map(c => {
          const m = project.media[c.media], mk = marks[c.key], id = `${c.media}:${c.start}`
          return <article key={c.key} className={`cand ${mk || ''}`}>
            <div className="pic">{m.kind !== 'audio' && <img src={url('thumb', { m: c.media, t: (c.start + c.end) / 2, h: 90 })} alt="" loading="lazy" />}<span className="tag tl" style={{ padding: 0 }}><Score v={c.score} /></span><span className="tag br">{(c.end - c.start).toFixed(1)} s</span></div>
            <div style={{ minWidth: 0 }}>
              <div className="row"><b className="ell grow" style={{ fontSize: 12 }}>{c.use}</b><small className="ell">{m.name} {clock(c.start)}–{clock(c.end)}</small></div>
              {c.text && <p className="sel">“{c.text}”</p>}
              <small className="sel">{c.reason}</small>
              <div className="acts">
                {m.has_audio && <Icon size={14} icon={listening === id ? Square : Play} label={listening === id ? 'Stop' : 'Listen'} onClick={() => (listening === id ? stopSource() : listen(c.media, c.start, c.end - c.start))} />}
                {Object.entries(MARK).map(([k, I]) => <Icon key={k} size={14} icon={I} on={mk === k} label={{ favourite: 'Favourite', priority: 'Prefer this clip', lock: 'Always include', reject: 'Never use' }[k]} onClick={() => op({ op: 'mark_clip', key: c.key, mark: mk === k ? null : k }, 'Mark clip')} />)}
                <Icon size={14} icon={Plus} label="Add to timeline at the playhead" onClick={async () => { const s = useStore.getState(); await op({ op: 'add_media', media: c.media, start: Math.floor(s.playhead), in_: c.start, dur: c.end - c.start, insert: true }, 'Insert clip'); toast('Added to the timeline') }} />
                <button type="button" className="dim" style={{ marginLeft: 6, fontSize: 12 }} aria-expanded={open === c.key} onClick={() => setOpen(open === c.key ? null : c.key)}>{open === c.key ? 'Hide scores' : 'Why this score?'}</button>
              </div>
              {open === c.key && <div className="scorebars">{Object.entries(c.scores).filter(([k]) => boot.score_cats[k]).map(([k, v]) => <div key={k}><span className="ell">{boot.score_cats[k]}</span><Score v={v} /></div>)}</div>}
            </div>
          </article>
        })}</div>}
      {L.length > 120 && <small>Showing the best 120 of {L.length}.</small>}
    </section>
  )
}
