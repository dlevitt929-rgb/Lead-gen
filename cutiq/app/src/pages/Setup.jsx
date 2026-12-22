import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check } from 'lucide-react'
import { act, call, saveSettings, useStore } from '../core'
import { Bar, Btn, Seg } from '../ui'
import { Perf } from './Settings'

const SPEECH = { light: 'whisper-tiny', balanced: 'whisper-small', max: 'whisper-medium' }
export default function Setup() {
  const { boot, settings, jobs } = useStore()
  const [step, setStep] = useState(0), [hw, setHw] = useState(null), [speech, setSpeech] = useState(null), [started, setStarted] = useState(false), [mode, setMode] = useState(settings.mode)
  const chosen = useRef(false)
  useEffect(() => { call('hardware').then(h => { setHw(h); if (!chosen.current) saveSettings({ performance: h.recommended }) }, () => {}) }, [])
  const perf = settings.performance, pick = speech ?? SPEECH[perf]
  const core = boot.models.filter(m => m.group === 'core'), sm = boot.models.filter(m => m.group === 'speech')
  const need = [...core, ...sm.filter(m => m.id === pick)].filter(m => !m.installed), mb = need.reduce((a, m) => a + m.mb, 0)
  const run = Object.values(jobs).filter(j => j.kind === 'model'), live = run.filter(j => ['queued', 'running'].includes(j.state)), bad = run.filter(j => j.state === 'failed')
  const done = () => saveSettings({ setup_done: true, mode, whisper_model: pick ? pick.replace('whisper-', '') : '' })
  return (
    <div className="page setup">
      <header><div className="row" style={{ gap: 16 }}><img src="./icon.svg" width="46" alt="" /><div><h1>{['Welcome to CUTIQ', 'Choose your AI models', 'Ready'][step]}</h1><p>{['A few choices, then you can start. All of them can be changed in Settings.', 'They are downloaded once and then work without internet.', ''][step]}</p></div></div><span className="dim">Step {step + 1} of 2</span></header>
      {step === 0 && <>
        <section className="panel"><h2>How strong is your computer?</h2><p>{hw ? `${hw.cores} cores, ${hw.ram_gb} GB memory${hw.gpus.length ? `, ${hw.gpus[0]}` : ''}, ${hw.free_gb} GB free disk space.` : 'Checking your computer.'}</p><Perf value={perf} rec={hw?.recommended} onChange={performance => { chosen.current = true; setSpeech(null); saveSettings({ performance }) }} /></section>
        <section className="panel"><div className="row"><div className="grow"><h2>How much do you want to see?</h2><p>Simple hides professional controls such as curves, scopes and keyframes.</p></div><Seg value={mode} onChange={setMode} options={[['beginner', 'Simple'], ['advanced', 'Advanced']]} /></div></section>
        <div><Btn className="big" kind="primary" icon={ArrowRight} onClick={() => setStep(1)}>Continue</Btn></div></>}
      {step === 1 && <>
        <section className="panel"><header><div><h2>Basic analysis</h2><p>Faces, framing, objects, sounds and similar shots.</p></div><span className="dim">{core.every(m => m.installed) ? <span className="good row"><Check size={14} />Installed</span> : `${Math.round(core.reduce((a, m) => a + m.mb, 0))} MB`}</span></header></section>
        <section className="panel"><h2>Speech recognition</h2><p>Needed for subtitles, text editing and story-driven edits.</p><div className="col">{[...sm, null].map(m => <button type="button" key={m?.id || 'none'} className={`pick ${pick === (m?.id ?? '') ? 'on' : ''}`} aria-pressed={pick === (m?.id ?? '')} onClick={() => setSpeech(m?.id ?? '')}><span className="row"><b className="grow">{m ? m.label : 'Not now'}</b><small>{m ? (m.installed ? 'Installed' : m.mb > 1000 ? `${(m.mb / 1000).toFixed(1)} GB` : `${m.mb} MB`) : ''}</small></span><p>{m ? m.use : 'Clips are then chosen by picture and sound only.'}{m && SPEECH[perf] === m.id ? ' Fits your performance choice.' : ''}</p></button>)}</div></section>
        {live.length > 0 && <section className="panel">{live.map(j => <div className="job" key={j.id}><div className="row"><span className="grow">{j.label}</span><span className="num-t dim">{Math.round(j.progress * 100)}%</span></div><Bar v={j.progress} /></div>)}</section>}
        {!live.length && bad.map(j => <p key={j.id} className="bad sel">{j.label} failed: {j.error}</p>)}
        <div className="row"><Btn onClick={() => setStep(0)}>Back</Btn><span className="grow" />{need.length > 0 && <Btn className="big" kind="primary" busy={live.length > 0} onClick={() => { setStarted(true); act('models.download', { ids: need.map(m => m.id) }) }}>{bad.length ? 'Try again' : `Download ${mb > 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.round(mb)} MB`}`}</Btn>}<Btn className="big" kind={need.length ? '' : 'primary'} onClick={done}>{need.length ? (live.length ? 'Continue while downloading' : 'Skip for now') : 'Start editing'}</Btn></div></>}
    </div>
  )
}
