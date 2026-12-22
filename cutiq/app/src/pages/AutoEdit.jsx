import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Download, ListChecks, Sparkles, X } from 'lucide-react'
import { act, call, clock, get, nice, op, set, toast, url, useStore, waitJob } from '../core'
import { Bar, Btn, Empty, Seg } from '../ui'
import { BriefForm, Footage } from './Brief'
import Candidates from './Candidates'

const IDEAS = ['Create a powerful three-minute cinematic documentary using the most meaningful moments', 'Make a 45 second travel montage with uplifting music', 'Create a 60 second emotional reel about loneliness with subtitles']
const keep = { b: null, ids: null, prompt: '', res: null, job: null, touched: {} } // survives leaving the page

export default function AutoEdit() {
  const { boot, project, jobs, draftBrief } = useStore()
  const [b, setB] = useState(() => keep.b || { ...boot.brief, variants: 3 }), [ids, setIds] = useState(keep.ids), [prompt, setPrompt] = useState(keep.prompt), [res, setRes] = useState(keep.res), [job, setJob] = useState(keep.job), [tab, setTab] = useState('make'), [heard, setHeard] = useState([])
  Object.assign(keep, { b, ids, prompt, res, job })
  useEffect(() => { if (keep.pid && keep.pid !== project?.id) { setIds(null); setRes(null) } keep.pid = project?.id }, [project?.id])
  useEffect(() => { if (draftBrief) { setB({ ...boot.brief, ...draftBrief }); setPrompt(draftBrief.prompt || ''); keep.touched = Object.fromEntries(Object.keys(draftBrief).map(k => [k, 1])); set({ draftBrief: null }) } }, [draftBrief])
  const put = p => { Object.keys(p).forEach(k => { keep.touched[k] = 1 }); setB(v => ({ ...v, ...p })) }
  const base = useRef()
  useEffect(() => { // the sentence fills in the settings that were not set by hand
    const t = setTimeout(async () => {
      if (!prompt.trim()) return setHeard([])
      const r = await call('brief.parse', { prompt }).catch(() => ({}))
      const fresh = Object.fromEntries(Object.entries(r).filter(([k]) => !keep.touched[k]))
      base.current = fresh
      setB(v => ({ ...v, ...fresh }))
      setHeard([r.duration && clock(r.duration), ...(r.styles || []).map(nice), r.topic && `about “${r.topic}”`, r.aspect, r.music && (r.music === 'none' ? 'no music' : `${boot.moods[r.music] || 'suitable'} music`), r.captions && 'subtitles', r.shorts && `${r.shorts} extra short${r.shorts > 1 ? 's' : ''}`].filter(Boolean))
    }, 350)
    return () => clearTimeout(t)
  }, [prompt])
  const has = Object.values(project?.media || {}).some(m => !m.generated)
  const j = job && jobs[job]
  const full = () => ({ ...b, prompt, media: ids || [] })
  const go = async () => {
    const id = await act('auto.create', { brief: full() })
    if (!id) return
    setJob(id); setRes(null)
    try { const r = await waitJob(id); keep.res = r; setRes(r) } catch (e) { if (!e.cancelled) toast(e.message, 'error') }
    keep.job = null; setJob(null)
  }
  useEffect(() => { if (keep.job && !jobs[keep.job]) { keep.job = null; setJob(null) } else if (keep.job && !['queued', 'running'].includes(jobs[keep.job].state)) { setJob(null); if (jobs[keep.job]?.result) setRes(jobs[keep.job].result) } }, [])
  return (
    <div className="page">
      <header><div><h1>AI Auto Edit</h1><p>Describe the video you want. You get a normal timeline back, so every choice can be changed.</p></div><Seg label="View" value={tab} onChange={setTab} options={[['make', 'Create'], ['review', 'Review scored clips']]} /></header>
      {tab === 'review' ? <Candidates brief={full()} /> : <div className="two">
        <div className="col" style={{ gap: 20 }}>
          <Footage ids={ids} setIds={setIds} />
          <section className="panel">
            <h2>What should it be?</h2>
            <textarea className="input prompt" aria-label="Describe your video" value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Create a powerful three-minute cinematic documentary using the most meaningful moments, clean up the audio and add subtitles." />
            {heard.length ? <p>Understood: {heard.join(', ')}</p> : <div className="chips">{IDEAS.map(i => <button type="button" className="chip" key={i} onClick={() => setPrompt(i)}>{i}</button>)}</div>}
            {j ? <div className="col"><div className="row"><span className="spin" /><span className="grow ell">{j.message || 'Starting'}</span><span className="num-t dim">{Math.round(j.progress * 100)}%</span><Btn small icon={X} onClick={() => call('jobs.cancel', { id: job })}>Cancel</Btn></div><Bar v={j.progress} /><small>Analysis is saved clip by clip, so stopping now does not lose finished work.</small></div>
              : <div className="row"><Btn kind="primary" className="big" icon={Sparkles} disabled={!has || !b.styles.length} onClick={go}>Generate edit</Btn>{!has && <span className="dim">Add footage first.</span>}{has && !b.styles.length && <span className="dim">Choose at least one style.</span>}</div>}
          </section>
          {res && <Results r={res} />}
        </div>
        <section className="panel"><h2>Settings</h2><BriefForm b={b} put={put} /></section>
      </div>}
    </div>
  )
}

export function Results({ r, title = 'Your edits' }) {
  const { project } = useStore()
  const have = r.sequences.filter(s => project?.sequences[s.id])
  const open = async id => { await op({ op: 'activate', seq: id }, 'Open edit'); set({ page: 'editor' }) }
  if (!have.length) return <section className="panel"><Empty title="These edits were undone" /></section>
  return (
    <section className="panel">
      <header><h2>{title}</h2><Btn small icon={Download} onClick={() => set({ modal: { type: 'export', seqs: have.map(s => s.id) } })}>Export all</Btn></header>
      {r.notes.map(n => <div className="strip warn" key={n}><ListChecks size={16} /><span>{n}</span></div>)}
      <div className="cards" style={{ gridTemplateColumns: 'repeat(auto-fill,minmax(180px,1fr))' }}>{have.map(s => {
        const q = project.sequences[s.id]
        return <article className="card" key={s.id}><button type="button" className="pic" onClick={() => open(s.id)} aria-label={`Open ${s.name}`}><img src={url('frame', { s: s.id, f: Math.round(s.seconds * q.fps * 0.3), h: 200 })} alt="" style={{ objectFit: 'contain' }} /><span className="tag br">{clock(s.seconds)}</span></button><div className="txt"><b className="ell" title={s.name}>{s.name}</b><small>{q.width} × {q.height}</small><Btn small icon={ArrowRight} onClick={() => open(s.id)}>Open in editor</Btn></div></article>
      })}</div>
    </section>
  )
}
