import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Clapperboard, House, LayoutTemplate, Library, Plus, Scissors, Settings as Gear, Sparkles } from 'lucide-react'
import './styles.css'
import { connect, desktop, get, saveSettings, set, useStore } from './core'
import { Btn, Icon, Menu, Modal, Seg } from './ui'
import { X } from 'lucide-react'
import Editor from './editor/Editor'
import Home, { NewProject } from './pages/Home'
import AutoEdit from './pages/AutoEdit'
import Factory from './pages/Factory'
import MediaLibrary from './pages/Library'
import Templates from './pages/Templates'
import Settings from './pages/Settings'
import Setup from './pages/Setup'
import ExportDialog from './editor/Export'
import { Jobs } from './editor/Jobs'
import './shortcuts'

const NAV = [['home', 'Home', House], ['new', 'New project', Plus], ['auto', 'AI Auto Edit', Sparkles], ['editor', 'Manual Editor', Scissors], ['factory', 'Content Factory', Clapperboard], ['library', 'Media Library', Library], ['templates', 'Templates', LayoutTemplate], ['settings', 'Settings', Gear]]

function Dialogs() {
  const m = useStore(s => s.modal)
  const [v, setV] = useState('')
  useEffect(() => setV(m?.value ?? ''), [m])
  if (!m) return null
  const done = r => { set({ modal: null }); m.ok?.(r) }
  if (m.type === 'confirm') return <Modal title={m.title} onClose={() => done(false)} foot={<><Btn onClick={() => done(false)}>Cancel</Btn><Btn kind={m.danger ? 'danger' : 'primary'} onClick={() => done(true)}>{m.yes}</Btn></>}><p>{m.text}</p></Modal>
  if (m.type === 'ask') return <Modal title={m.title} onClose={() => done(null)} foot={<><Btn onClick={() => done(null)}>Cancel</Btn><Btn kind="primary" disabled={!v.trim()} onClick={() => done(v.trim())}>{m.yes}</Btn></>}><input className="input" aria-label={m.title} value={v} onChange={e => setV(e.target.value)} onKeyDown={e => e.key === 'Enter' && v.trim() && done(v.trim())} /></Modal>
  if (m.type === 'new') return <NewProject onClose={() => set({ modal: null })} />
  if (m.type === 'export') return <ExportDialog {...m} onClose={() => set({ modal: null })} />
  return null
}

function App() {
  const { page, boot, online, failed, settings, project, toasts } = useStore()
  if (!boot) return <div className="empty" style={{ height: '100%' }}><img src="./icon.svg" width="54" alt="" /><b>Starting CUTIQ</b><p>{failed || 'Preparing the video engine.'}</p></div>
  if (!settings.setup_done) return <main style={{ height: '100%' }}><Setup /><Dialogs /><Toasts list={toasts} /></main>
  const go = id => {
    if (id === 'new') return set({ modal: { type: 'new' } })
    set({ page: id })
  }
  const P = { home: Home, auto: AutoEdit, factory: Factory, library: MediaLibrary, templates: Templates, settings: Settings, editor: Editor }[page]
  return (
    <div className={`app ${page === 'editor' ? 'compact' : ''}`}>
      <nav className="nav" aria-label="Main">
        <div className="brand"><img src="./icon.svg" alt="" /><span>CUTIQ</span></div>
        {NAV.map(([id, label, I]) => <button type="button" key={id} className={page === id ? 'on' : ''} aria-current={page === id ? 'page' : undefined} title={label} aria-label={label} disabled={id === 'editor' && !project} onClick={() => go(id)}><I size={17} strokeWidth={1.8} /><span>{label}</span></button>)}
        <div className="modes push"><Seg label="Interface" value={settings.mode} options={[['beginner', 'Simple'], ['advanced', 'Advanced']]} onChange={mode => saveSettings({ mode })} /></div>
      </nav>
      <main>{!online && <div className="note"><span className="spin" />Reconnecting to the engine. Your project is saved.</div>}<P key={page} /></main>
      {page !== 'editor' && <Jobs floating />}
      <Dialogs /><Toasts list={toasts} />
    </div>
  )
}
const Toasts = ({ list }) => <><Menu /><div className="toasts" role="status" aria-live="polite">{list.map(t => <div key={t.id} className={`toast ${t.kind}`}><span className="grow sel">{t.text}</span>{t.action && <Btn small onClick={t.action.run}>{t.action.label}</Btn>}<Icon icon={X} label="Dismiss" size={14} onClick={() => set(s => ({ toasts: s.toasts.filter(x => x.id !== t.id) }))} /></div>)}</div></>

connect()
if (desktop) desktop.onMenu?.(id => get().boot && set({ page: id }))
addEventListener('dragover', e => e.preventDefault())
addEventListener('drop', e => e.preventDefault())
createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>)
