import { useEffect, useState } from 'react'
import { AlertTriangle, AudioLines, EyeOff, FolderPlus, ImagePlus, Image as Pic, Play, Plus, Search, ShieldCheck, Square, Star } from 'lucide-react'
import { act, bytes, call, clock, get, importFiles, importMedia, op, pickPath, set, toast, url, useStore, waitJob, desktop, ensureProject } from '../core'
import { listen, stopSource } from '../player'
import { Btn, Empty, Field, Icon, Seg, Select, Text, Toggle, confirm } from '../ui'
import Candidates from './Candidates'

export default function MediaLibrary() {
  const { project, status, toastMissing } = useStore()
  const [tab, setTab] = useState('clips'), [q, setQ] = useState(''), [f, setF] = useState('all'), [sel, setSel] = useState(null), [hits, setHits] = useState(null)
  const ms = Object.values(project?.media || {}), missing = ms.filter(m => status[m.id]?.missing)
  useEffect(() => { const t = setTimeout(() => (q.trim() && project ? call('media.search', { query: q }).then(setHits, () => {}) : setHits(null)), 250); return () => clearTimeout(t) }, [q, project?.id])
  if (!project) return <div className="page"><header><h1>Media Library</h1></header><div className="panel"><Empty icon={FolderPlus} title="Open a project first"><p>Each project has its own library. Import footage to start a new one.</p><Btn onClick={() => importMedia()}>Import footage</Btn></Empty></div></div>
  const L = ms.filter(m => (f === 'all' || (f === 'fav' ? m.favourite : f === 'private' ? m.private || ['pending', 'denied'].includes(m.consent) : m.kind === f)) && (!q || m.name.toLowerCase().includes(q.toLowerCase()) || hits?.some(h => h.media === m.id)))
  const relink = async () => {
    const folder = desktop ? (await desktop.pick({ folder: true }))[0] : await new Promise(ok => set({ modal: { type: 'ask', title: 'Folder that contains the moved files', value: '', yes: 'Search', ok } }))
    if (!folder) return
    const r = await act('media.relink', { folder })
    if (r) { toast(r.found ? `Found ${r.found} file${r.found > 1 ? 's' : ''}.${r.still_missing ? ` ${r.still_missing} still missing.` : ''}` : 'None of the missing files are in that folder.', r.found ? 'good' : 'error'); set({ status: await call('media.status') }) }
  }
  return (
    <div className="page" style={{ maxWidth: 1360 }} onDragOver={e => e.preventDefault()} onDrop={async e => { e.preventDefault(); if (e.dataTransfer.files.length && await ensureProject()) importFiles([...e.dataTransfer.files]) }}>
      <header><div><h1>Media Library</h1><p>{project.name}. {ms.length} item{ms.length === 1 ? '' : 's'}.</p></div><div className="row"><Seg label="View" value={tab} onChange={setTab} options={[['clips', 'Clips'], ['scores', 'Scored moments'], ['documentary', 'Documentary']]} /><Btn icon={ImagePlus} onClick={() => importMedia()}>Import files</Btn><Btn icon={FolderPlus} onClick={() => importMedia(true)}>Import folder</Btn></div></header>
      {missing.length > 0 && <div className="strip warn"><AlertTriangle size={18} /><span className="grow">{missing.length} file{missing.length > 1 ? 's have' : ' has'} been moved or renamed. Point CUTIQ at the folder and it recognises them by content.</span><Btn small onClick={relink}>Find missing files</Btn></div>}
      {tab === 'scores' && <Candidates brief={project.brief?.styles ? project.brief : {}} />}
      {tab === 'documentary' && <Documentary />}
      {tab === 'clips' && <>
        <div className="row wrap"><label className="row grow" style={{ maxWidth: 380 }}><Search size={15} className="dim" /><input className="input" value={q} onChange={e => setQ(e.target.value)} placeholder="Search names and spoken words" aria-label="Search media" /></label><Seg label="Filter" value={f} onChange={setF} options={[['all', 'All'], ['video', 'Video'], ['audio', 'Sound'], ['image', 'Photos'], ['fav', 'Favourites'], ['private', 'Consent']]} /></div>
        {hits?.length > 0 && <section className="panel"><h2>Spoken words</h2><div className="col" style={{ gap: 6, maxHeight: 220, overflow: 'auto' }}>{hits.map((h, i) => <div className="row" key={i}><Listen m={h.media} a={h.s} b={h.e} /><span className="grow sel">“{h.text}”</span><small>{h.name}, {clock(h.s)}</small><Icon icon={Plus} label="Add to timeline" onClick={() => op({ op: 'add_media', media: h.media, start: Math.floor(get().playhead), in_: Math.max(0, h.s - 0.15), dur: h.e - h.s + 0.3, insert: true }, 'Insert clip').then(() => toast('Added to the timeline'))} /></div>)}</div></section>}
        <div className={sel && project.media[sel] ? 'two' : ''}>
          {L.length ? <div className="cards" style={{ gridTemplateColumns: 'repeat(auto-fill,minmax(168px,1fr))' }}>{L.map(m => <Card key={m.id} m={m} st={status[m.id]} on={sel === m.id} onClick={() => setSel(sel === m.id ? null : m.id)} />)}</div> : <div className="panel"><Empty icon={Pic} title={ms.length ? 'Nothing matches' : 'No media yet'}><p>{ms.length ? 'Try another search or filter.' : 'Drop files or folders here.'}</p></Empty></div>}
          {sel && project.media[sel] && <Details key={sel} m={project.media[sel]} />}
        </div>
      </>}
    </div>
  )
}
const Card = ({ m, st, on, onClick }) => (
  <article className={`card ${on ? 'on' : ''}`}><button type="button" className="pic" onClick={onClick} aria-pressed={on} aria-label={m.name}>{m.kind === 'audio' ? <AudioLines size={26} strokeWidth={1.3} /> : <img src={url('thumb', { m: m.id, t: Math.min(1, m.duration / 2 || 0), h: 180 })} alt="" loading="lazy" />}{m.kind !== 'image' && <span className="tag br">{clock(m.duration)}</span>}{st?.missing && <span className="tag tl bad">Missing</span>}{(m.private || m.consent === 'denied') && <span className="tag tl warn"><EyeOff size={11} /> {m.private ? 'Private' : 'No consent'}</span>}{m.favourite && <span className="tag bl warn"><Star size={11} fill="currentColor" /></span>}</button>
    <div className="txt"><b className="ell" title={m.name} style={{ fontSize: 12.5 }}>{m.name}</b><small className="ell">{m.kind === 'audio' ? 'Sound' : `${m.width} × ${m.height}`}{st?.transcript ? ', transcribed' : st?.visual ? ', analysed' : ''}</small></div></article>
)
export const Listen = ({ m, a, b }) => { const on = useStore(s => s.listening) === `${m}:${a}`; return <Icon size={14} icon={on ? Square : Play} label={on ? 'Stop' : 'Listen'} onClick={() => (on ? stopSource() : listen(m, a, b - a))} /> }

function Details({ m }) {
  const { status, jobs, boot } = useStore(), st = status[m.id] || {}
  const [tr, setTr] = useState(null), [lang, setLang] = useState('auto')
  const up = (patch, l = 'Edit media') => op({ op: 'update_media', id: m.id, patch }, l)
  const load = () => m.has_audio && call('media.transcript', { id: m.id }).then(setTr, () => {})
  useEffect(() => { load() }, [m.id, st.transcript, jobs])
  const busy = k => Object.values(jobs).some(j => ['queued', 'running'].includes(j.state) && j.kind === k && j.label.includes(m.name))
  const job = async (name, args) => { const r = await act(name, args); for (const i of [].concat(r || [])) waitJob(i).then(load, e => !e.cancelled && toast(e.message, 'error')) }
  return (
    <aside className="panel">
      {m.kind !== 'audio' && <img className="shot" src={url('thumb', { m: m.id, t: m.duration / 3 || 0, h: 360 })} alt="" />}
      <Text label="Name" value={m.name} onCommit={name => up({ name }, 'Rename')} />
      <p className="sel">{m.kind !== 'audio' && `${m.width} × ${m.height}, `}{m.kind === 'video' && `${+m.fps.toFixed(2)} fps${m.vfr ? ' (variable)' : ''}, `}{m.codec || m.audio_codec}{m.space && m.space !== 'rec709' ? `, ${{ hlg: 'HDR (HLG)', pq: 'HDR (PQ)', applelog: 'Apple Log', slog3: 'S-Log3' }[m.space] || m.space}` : ''}, {bytes(m.size)}</p>
      <div className="row wrap"><Btn small icon={Star} kind={m.favourite ? 'primary' : ''} onClick={() => up({ favourite: !m.favourite })}>Favourite</Btn><Btn small busy={busy('analyse')} onClick={() => job('analyse', { ids: [m.id] })}>{st.visual || st.transcript ? 'Analyse again' : 'Analyse'}</Btn>{m.kind === 'video' && <Btn small disabled={st.proxy} busy={busy('proxy')} onClick={() => job('media.proxy', { ids: [m.id] })}>{st.proxy ? 'Preview copy ready' : 'Make preview copy'}</Btn>}{desktop && <Btn small onClick={() => desktop.reveal(m.path)}>Show file</Btn>}</div>
      {m.kind === 'video' && <Field label="Camera colour"><Select value={m.space || 'rec709'} onChange={space => up({ space }, 'Set camera colour')} options={[['rec709', 'Standard'], ['hlg', 'HDR (HLG, iPhone Dolby Vision)'], ['pq', 'HDR (PQ)'], ['applelog', 'Apple Log'], ['slog3', 'Sony S-Log3']]} /></Field>}
      <Field label="Used as"><Select value={m.role || ''} onChange={role => up({ role })} options={[['', 'Decide automatically'], ['broll', 'B-roll'], ['music', 'Music']]} /></Field>
      <Field label="Consent to appear"><Select value={m.consent || ''} onChange={consent => up({ consent }, 'Set consent')} options={[['', 'Not recorded'], ['approved', 'Approved'], ['pending', 'Pending'], ['denied', 'Refused: never use']]} /></Field>
      <Toggle label="Private footage" hint="Left out of automatic edits, with a warning before export" on={m.private} onChange={v => up({ private: v }, 'Set private')} />
      <div className="grid2"><Field label="Interviewee"><Text label="Interviewee" value={m.interviewee || ''} onCommit={interviewee => up({ interviewee })} /></Field><Field label="Notes"><Text label="Notes" value={m.notes || ''} onCommit={notes => up({ notes })} /></Field></div>
      {m.has_audio && m.role !== 'music' && <section className="col">
        <div className="row"><h3 className="grow">Transcript</h3>{tr?.transcript?.language && <small>{tr.transcript.language.toUpperCase()}</small>}</div>
        <div className="row wrap"><span style={{ width: 128 }}><Select label="Language" value={lang} onChange={setLang} options={[['auto', 'Detect language'], ['en', 'English'], ['af', 'Afrikaans'], ['zu', 'isiZulu'], ['xh', 'isiXhosa'], ['fr', 'French'], ['de', 'German'], ['es', 'Spanish'], ['pt', 'Portuguese']]} /></span>
          <Btn small disabled={!boot.whisper} title={boot.whisper ? '' : 'Install a speech model in Settings first'} onClick={() => job('transcribe', { id: m.id, language: lang })}>{tr?.transcript ? 'Transcribe again' : 'Transcribe'}</Btn>
          <Btn small disabled={!boot.whisper || !tr?.transcript} onClick={() => job('transcribe', { id: m.id, language: lang, translate: true })}>Translate to English</Btn>
          <Btn small kind="ghost" onClick={async () => { const p = desktop ? await pickPath(['srt', 'vtt']) : null; const r = p && await act('media.import_transcript', { id: m.id, path: p }, 'Transcript imported'); if (r) setTr(r) }} disabled={!desktop} title={desktop ? '' : 'Available in the desktop app'}>Import SRT</Btn></div>
        {!boot.whisper && <small>No speech model is installed. <a href="#models" onClick={e => { e.preventDefault(); set({ page: 'settings', settingsTab: 'models' }) }}>Get one</a></small>}
        {tr?.sentences?.length ? <div className="col" style={{ gap: 5, maxHeight: 320, overflow: 'auto' }}>{tr.sentences.map((s, i) => <div className="row" key={`${s.s}`} style={{ alignItems: 'start' }}><Listen m={m.id} a={s.s} b={s.e} /><div className="grow"><small className="num-t">{clock(s.s)}</small><Text area rows={Math.ceil(s.text.length / 38)} label={`Sentence at ${clock(s.s)}`} value={s.text} style={{ minHeight: 0 }} onCommit={async text => { const r = await act('media.edit_sentence', { id: m.id, index: i, text }); if (r) setTr(r) }} /></div></div>)}</div> : <small>No transcript yet.</small>}
      </section>}
      <Btn small kind="danger" onClick={async () => { if (await confirm('Remove from project?', 'Clips on the timeline that use it are removed too. The file on your computer is not touched.', 'Remove', true)) op({ op: 'remove_media', ids: [m.id] }, 'Remove media') }}>Remove from project</Btn>
    </aside>
  )
}

/** Interview themes, consent overview and privacy tools. */
function Documentary() {
  const { project, status, jobs } = useStore()
  const [T, setT] = useState(null), [open, setOpen] = useState(null)
  const ms = Object.values(project.media).filter(m => !m.generated && m.role !== 'music'), vids = ms.filter(m => m.kind !== 'audio')
  const n = Object.values(status).filter(s => s.transcript).length
  useEffect(() => { call('themes').then(setT, () => setT([])) }, [n, project.media])
  const run = Object.values(jobs).some(j => ['faces', 'plates'].includes(j.kind) && ['queued', 'running'].includes(j.state))
  const tally = k => ms.filter(m => (m.consent || '') === k).length
  const make = t => { set({ draftBrief: { prompt: `A documentary about ${t.theme}`, topic: t.theme, styles: ['documentary'], duration: 120, documentary: true, media: [...new Set(t.quotes.map(q => q.media))] }, page: 'auto' }) }
  return (
    <div className="two">
      <section className="panel">
        <div><h2>What people talk about</h2><p>Grouped from the words people actually said. CUTIQ does not judge anyone's health or state of mind.</p></div>
        {!T ? <Empty title="Reading transcripts" /> : !T.length ? <Empty title="No themes yet"><p>Transcribe your interviews first. Themes appear once at least two statements share a subject.</p></Empty> : T.map(t => <div key={t.theme} className="col" style={{ gap: 6, borderTop: '1px solid var(--line)', paddingTop: 12 }}>
          <div className="row"><button type="button" className="grow" aria-expanded={open === t.theme} onClick={() => setOpen(open === t.theme ? null : t.theme)}><b style={{ textTransform: 'capitalize' }}>{t.theme}</b> <small>{t.count} statements from {t.people} recording{t.people > 1 ? 's' : ''}</small></button><Btn small onClick={() => make(t)}>Make a film about this</Btn></div>
          {(open === t.theme ? t.quotes : t.quotes.slice(0, 2)).map((q, i) => <div className="row" key={i}><Listen m={q.media} a={q.s} b={q.e} /><span className="grow sel">“{q.text}”</span><small className="ell" style={{ maxWidth: 130 }}>{q.interviewee || q.name}</small></div>)}
        </div>)}
      </section>
      <div className="col" style={{ gap: 20 }}>
        <section className="panel"><h2>Consent</h2><table className="table"><tbody>{[['approved', 'Approved', 'good'], ['pending', 'Pending', 'warn'], ['denied', 'Refused', 'bad'], ['', 'Not recorded', '']].map(([k, l, c]) => <tr key={k}><td><span className={`dot ${c}`} /> {l}</td><td className="num-t" style={{ textAlign: 'right' }}>{tally(k)}</td></tr>)}<tr><td><EyeOff size={12} /> Private</td><td className="num-t" style={{ textAlign: 'right' }}>{ms.filter(m => m.private).length}</td></tr></tbody></table><small>Refused and private footage never enters an automatic edit. You are warned before exporting anything that is private, pending or refused.</small></section>
        <section className="panel"><h2>Privacy</h2><p>Find faces and number plates once; then blur them per clip in the editor under Effects.</p>
          <Btn icon={ShieldCheck} busy={run} disabled={!vids.length} onClick={() => act('track.faces', { ids: vids.filter(m => !status[m.id]?.faces).map(m => m.id) }, r => (r.length ? `Tracking faces in ${r.length} clips` : 'Faces are already tracked in every clip'))}>Track faces</Btn>
          <Btn busy={run} disabled={!vids.length} onClick={() => act('track.plates', { ids: vids.filter(m => !status[m.id]?.plates).map(m => m.id) }, r => (r.length ? `Looking for number plates in ${r.length} clips` : 'Every clip has been checked'))}>Find number plates</Btn>
          <small>Automatic detection can miss things. Always watch the result before sharing.</small></section>
      </div>
    </div>
  )
}
