import { useEffect, useState } from 'react'
import { AlertTriangle, Clapperboard, Ellipsis, Film, FolderPlus, Plus, Scissors, Sparkles } from 'lucide-react'
import { act, call, clock, get, importMedia, reloadBoot, set, url, useStore } from '../core'
import { Btn, Empty, Field, Icon, Modal, Select, ask, confirm, menu } from '../ui'

const ago = t => { const d = Date.now() / 1000 - t; return d < 90 ? 'just now' : d < 5400 ? `${Math.round(d / 60)} min ago` : d < 129600 ? `${Math.round(d / 3600)} h ago` : new Date(t * 1000).toLocaleDateString() }

export async function openProject(id, page = 'editor') {
  const r = await act('project.open', { id })
  if (!r) return
  set({ page })
  if (r.missing.length) set({ page: 'library', toastMissing: r.missing.length })
}

export default function Home() {
  const { boot, project } = useStore()
  const [list, setList] = useState(boot.projects), [crash, setCrash] = useState(boot.crashed)
  const load = () => call('project.list').then(setList, () => {})
  useEffect(() => { load() }, [project?.id])
  const speech = boot.models.some(m => m.group === 'speech' && m.installed), core = boot.models.filter(m => m.group === 'core').every(m => m.installed)
  const more = (e, p) => menu(e, [
    ['Open', () => openProject(p.id), { disabled: p.damaged }],
    ['Rename', async () => { const n = await ask('Rename project', p.name); if (!n) return; if (get().project?.id !== p.id) await act('project.open', { id: p.id }); await act('op', { ops: [{ op: 'set_project', name: n }], label: 'Rename' }); await act('project.save'); load() }, { disabled: p.damaged }],
    ['Duplicate', async () => { await act('project.duplicate', { id: p.id }); load() }, { disabled: p.damaged }],
    ['Restore a backup…', async () => {
      const b = await act('project.backups', { id: p.id })
      if (!b?.length) return set({ modal: { type: 'confirm', title: 'No backups yet', text: 'CUTIQ keeps a backup every five minutes while you work.', yes: 'OK' } })
      menu({ preventDefault() {}, stopPropagation() {}, clientX: e.clientX, clientY: e.clientY, currentTarget: {} }, b.map(x => [new Date(x.time * 1000).toLocaleString(), async () => { await act('project.restore', { id: p.id, file: x.file }, 'Backup restored'); set({ page: 'editor' }) }]))
    }],
    null,
    ['Move to trash', async () => { if (await confirm('Move project to trash?', `“${p.name}” moves to the trash folder inside your CUTIQ projects folder. Your footage is not touched.`, 'Move to trash', true)) { if (get().project?.id === p.id) await act('project.close'); await act('project.delete', { id: p.id }); load() } }, { danger: true }],
  ])
  return (
    <div className="page">
      <header><div><h1>What are you making?</h1><p>Drop in your raw footage and CUTIQ builds an edit you can change completely. Everything stays on this computer.</p></div></header>
      {crash && <div className="strip warn"><AlertTriangle size={18} /><span className="grow">CUTIQ closed unexpectedly{crash.name ? ` while “${crash.name}” was open` : ''}. Your work was saved automatically.</span>{crash.project && list.some(p => p.id === crash.project) && <Btn small kind="primary" onClick={() => { setCrash(null); openProject(crash.project) }}>Reopen it</Btn>}<Btn small kind="ghost" onClick={() => setCrash(null)}>Dismiss</Btn></div>}
      {(!speech || !core) && <div className="strip"><Sparkles size={18} /><span className="grow">{core ? 'No speech model is installed, so interviews cannot be transcribed or edited by meaning yet.' : 'The basic AI models are not installed yet.'}</span><Btn small onClick={() => set({ page: 'settings', settingsTab: 'models' })}>Get models</Btn></div>}
      <div className="starts">
        <button type="button" className="start main" onClick={() => set({ page: 'auto' })}><Sparkles size={24} strokeWidth={1.6} /><b>AI Auto Edit</b><p>Footage and one sentence in, finished edit out.</p></button>
        <button type="button" className="start" onClick={() => set({ modal: { type: 'new' } })}><Scissors size={22} strokeWidth={1.6} /><b>Edit by hand</b><p>Start with an empty timeline.</p></button>
        <button type="button" className="start" onClick={() => set({ page: 'factory' })}><Clapperboard size={22} strokeWidth={1.6} /><b>Make shorts</b><p>Several vertical videos from one recording.</p></button>
      </div>
      <section className="col">
        <div className="row"><h2 className="grow">Your projects</h2><Btn small icon={Plus} onClick={() => set({ modal: { type: 'new' } })}>New project</Btn></div>
        {list.length ? <div className="cards">{list.map(p => (
          <article key={p.id} className={`card ${project?.id === p.id ? 'on' : ''}`}>
            <button type="button" className="pic" aria-label={`Open ${p.name}`} disabled={p.damaged} onClick={() => openProject(p.id)}>{p.poster ? <img src={url('poster', { p: p.id, m: p.poster })} alt="" loading="lazy" onError={e => { e.currentTarget.style.display = 'none' }} /> : <Film size={26} strokeWidth={1.3} />}{p.seconds > 0 && <span className="tag br">{clock(p.seconds)}</span>}</button>
            <div className="txt"><b className="ell">{p.name}</b><small>{p.damaged ? `Damaged file. ${p.backups} backup${p.backups === 1 ? '' : 's'} available.` : `${p.media} clip${p.media === 1 ? '' : 's'}, ${ago(p.modified)}`}</small></div>
            <Icon className="more" icon={Ellipsis} label={`More for ${p.name}`} onClick={e => more(e, p)} />
          </article>))}</div> : <div className="panel"><Empty icon={FolderPlus} title="No projects yet"><p>Import some footage and your first project appears here.</p><Btn icon={FolderPlus} onClick={async () => { const i = await importMedia(); if (i.length) { set({ page: 'auto' }); reloadBoot() } }}>Import footage</Btn></Empty></div>}
      </section>
    </div>
  )
}

export function NewProject({ onClose }) {
  const { boot } = useStore()
  const [name, setName] = useState(''), [aspect, setAspect] = useState('16:9'), [res, setRes] = useState('1080'), [fps, setFps] = useState('30')
  const go = async () => {
    const [w, h] = boot.sizes[aspect], k = +res / 1080
    const r = await act('project.new', { name: name.trim() || 'Untitled project', width: Math.round(w * k / 2) * 2, height: Math.round(h * k / 2) * 2, fps: +fps })
    if (r) { onClose(); set({ page: 'editor', left: 'media' }) }
  }
  return (
    <Modal title="New project" sub="All of this can be changed later." onClose={onClose} foot={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" onClick={go}>Create project</Btn></>}>
      <Field label="Name"><input className="input" value={name} placeholder="Untitled project" onChange={e => setName(e.target.value)} onKeyDown={e => e.key === 'Enter' && go()} /></Field>
      <div className="grid2">
        <Field label="Shape"><Select value={aspect} onChange={setAspect} options={[['16:9', 'Widescreen 16:9'], ['9:16', 'Vertical 9:16'], ['1:1', 'Square 1:1'], ['4:5', 'Portrait 4:5'], ['21:9', 'Cinema 21:9']]} /></Field>
        <Field label="Size"><Select value={res} onChange={setRes} options={[['720', '720p'], ['1080', '1080p'], ['1440', '1440p'], ['2160', '4K']]} /></Field>
        <Field label="Frame rate"><Select value={fps} onChange={setFps} options={['23.976', '24', '25', '29.97', '30', '50', '60']} /></Field>
      </div>
    </Modal>
  )
}
