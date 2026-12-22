import { useEffect, useState } from 'react'
import { ArrowLeft, Headphones, Volume2, VolumeX } from 'lucide-react'
import { act, op, set, useSeq, useStore } from '../core'
import { levels } from '../player'
import { Btn, Icon, Num } from '../ui'

// These stay outside the component: a control that is rebuilt during a drag loses the mouse.
const Meter = ({ v }) => <div className="meter" role="img" aria-label={`Level ${v ? Math.max(...v) : -100} dB`}><i style={{ height: `${v ? Math.min(100, Math.max(0, (-Math.max(...v) / 60) * 100)) : 100}%` }} /></div>
const Fader = ({ label, v, onChange }) => <input type="range" className="v" aria-label={label} min={-60} max={12} step={0.5} value={v} onChange={e => onChange(+e.target.value)} onDoubleClick={() => onChange(0)} />

export default function Mixer() {
  const s = useSeq(), { playing, playhead, project } = useStore(), [lv, setLv] = useState(null)
  useEffect(() => { let on = 1; const go = () => levels().then(r => { if (on) { setLv(r); if (playing) setTimeout(go, 70) } }, () => {}); go(); return () => { on = 0 } }, [playing, playing ? 0 : playhead, project])
  const up = (t, patch, l) => op({ op: 'update_track', id: t.id, patch }, l, true)
  return (
    <section className="tl" aria-label="Mixer">
      <div className="tlbar"><Btn small kind="ghost" icon={ArrowLeft} onClick={() => set({ bottom: 'timeline' })}>Timeline</Btn><span className="grow" /><Btn small kind="ghost" onClick={() => act('audio.loudness', {}, r => `The timeline is ${r.lufs.toFixed(1)} LUFS`)}>Measure loudness</Btn><Btn small kind="ghost" onClick={() => act('audio.loudness', { normalise: -14 }, r => `The timeline is now ${r.lufs.toFixed(1)} LUFS`)}>Set loudness for web</Btn></div>
      <div className="mixer">
        {s.tracks.filter(t => t.kind === 'audio').map(t => <div className="strip-m" key={t.id}><b className="ell" style={{ maxWidth: '100%' }} title={t.name}>{t.name}</b>
          <input type="range" aria-label={`${t.name} balance`} min={-1} max={1} step={0.05} value={t.pan} style={{ '--a': `${Math.min(50, 50 + t.pan * 50)}%`, '--b': `${Math.max(50, 50 + t.pan * 50)}%` }} onChange={e => up(t, { pan: +e.target.value }, 'Balance')} onDoubleClick={() => up(t, { pan: 0 }, 'Balance')} />
          <div className="fad"><Fader label={`${t.name} volume`} v={t.volume} onChange={volume => up(t, { volume }, 'Track volume')} /><Meter v={lv?.tracks[t.id]} /></div>
          <Num label={`${t.name} volume in dB`} value={t.volume} min={-60} max={12} step={0.5} unit=" dB" onChange={volume => up(t, { volume }, 'Track volume')} />
          <div className="row" style={{ gap: 0 }}><Icon size={14} icon={t.muted ? VolumeX : Volume2} label={`${t.muted ? 'Unmute' : 'Mute'} ${t.name}`} on={t.muted} onClick={() => op({ op: 'update_track', id: t.id, patch: { muted: !t.muted } }, 'Mute')} /><Icon size={14} icon={Headphones} label={`Solo ${t.name}`} on={t.solo} onClick={() => op({ op: 'update_track', id: t.id, patch: { solo: !t.solo } }, 'Solo')} /></div></div>)}
        <div className="strip-m" style={{ borderColor: 'var(--line2)' }}><b>Master</b><span style={{ height: 18 }} /><div className="fad"><Fader label="Master volume" v={s.master} onChange={master => op({ op: 'update_sequence', patch: { master } }, 'Master volume', true)} /><Meter v={lv?.master} /></div><Num label="Master volume in dB" value={+(+s.master).toFixed(1)} min={-60} max={12} step={0.5} unit=" dB" onChange={master => op({ op: 'update_sequence', patch: { master } }, 'Master volume')} /><span style={{ height: 28 }} /></div>
      </div>
    </section>
  )
}
