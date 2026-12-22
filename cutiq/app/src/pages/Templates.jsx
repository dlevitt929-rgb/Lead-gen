import { useState } from 'react'
import { ArrowRight, Pencil, Plus, Trash2 } from 'lucide-react'
import { clock, nice, saveSettings, set, toast, useStore } from '../core'
import { Btn, Empty, Icon, Modal, ask } from '../ui'
import { BriefForm } from './Brief'

export const BUILT_IN = [
  ['Interview documentary', 'Hook, introduction, story, peak and ending, with B-roll and quiet music.', { styles: ['documentary', 'emotional'], duration: 180, platform: 'youtube', aspect: '16:9', music: 'reflective', caption_style: 'Documentary' }],
  ['Cinematic travel film', 'Your best-looking shots in a calm rhythm.', { styles: ['cinematic', 'travel'], duration: 90, platform: 'film', aspect: '21:9', music: 'uplifting', captions: false }],
  ['Instagram Reel', 'Strong first line, quick cuts, bold captions.', { styles: ['reels'], duration: 30, platform: 'reels', aspect: '9:16', music: 'upbeat', caption_style: 'Bold highlight' }],
  ['Street interviews', 'Short answers from many people, reactions included.', { styles: ['street_interview'], duration: 60, platform: 'tiktok', aspect: '9:16', music: 'lofi', caption_style: 'Word box' }],
  ['Podcast highlights', 'Complete thoughts, clean sound, no rush.', { styles: ['podcast'], duration: 90, platform: 'shorts', aspect: '9:16', music: 'none', caption_style: 'Karaoke' }],
  ['Fitness montage', 'Movement and energy on the beat.', { styles: ['fitness', 'high_energy'], duration: 30, platform: 'reels', aspect: '9:16', music: 'energetic', captions: false }],
  ['Business introduction', 'Clear message, tidy pictures, light music.', { styles: ['business', 'minimalist'], duration: 60, platform: 'web', aspect: '16:9', music: 'uplifting', caption_style: 'Clean' }],
  ['Tutorial', 'Keeps the recording order and every complete explanation.', { styles: ['educational'], duration: 240, platform: 'youtube', aspect: '16:9', music: 'ambient', order: 'chronological', caption_style: 'Boxed' }],
  ['Funny moments', 'Laughter and reactions first.', { styles: ['funny'], duration: 45, platform: 'tiktok', aspect: '9:16', music: 'funky', caption_style: 'Bold highlight' }],
  ['Night out', 'Movement and neon colour; low light is welcome.', { styles: ['nightlife'], duration: 30, platform: 'reels', aspect: '9:16', music: 'energetic', captions: false }],
]
export default function Templates() {
  const { settings, boot } = useStore(), mine = settings.user_templates
  const [ed, setEd] = useState(null)
  const use = brief => { set({ draftBrief: brief, page: 'auto' }); toast('Template loaded. Add footage and generate.') }
  const save = async () => { const n = [...mine]; ed.i == null ? n.push({ name: ed.name, brief: ed.brief }) : (n[ed.i] = { name: ed.name, brief: ed.brief }); if (await saveSettings({ user_templates: n })) setEd(null) }
  const Card = ({ name, text, b, side }) => <article className="panel" style={{ gap: 8 }}><header><h3>{name}</h3>{side}</header><p>{text || b.styles.map(nice).join(', ')}</p><small>{clock(b.duration)}, {b.aspect}, {b.music === 'none' ? 'no music' : (boot.moods[b.music] || 'matching').toLowerCase() + ' music'}</small><div><Btn small icon={ArrowRight} onClick={() => use(b)}>Use template</Btn></div></article>
  return (
    <div className="page">
      <header><div><h1>Templates</h1><p>A template fills in the settings for AI Auto Edit. Save your own to keep a series consistent.</p></div><Btn icon={Plus} onClick={async () => { const name = await ask('Name your template', '', 'Next'); if (name) setEd({ name, brief: { ...boot.brief } }) }}>New template</Btn></header>
      <section className="col"><h2>Yours</h2>{mine.length ? <div className="cards">{mine.map((t, i) => <Card key={i} name={t.name} b={t.brief} side={<span className="row" style={{ gap: 0 }}><Icon icon={Pencil} label={`Edit ${t.name}`} onClick={() => setEd({ i, name: t.name, brief: t.brief })} /><Icon icon={Trash2} label={`Delete ${t.name}`} onClick={() => saveSettings({ user_templates: mine.filter((_, k) => k !== i) })} /></span>} />)}</div> : <p>None yet.</p>}</section>
      <section className="col"><h2>Built in</h2><div className="cards">{BUILT_IN.map(([n, t, b]) => <Card key={n} name={n} text={t} b={{ ...boot.brief, ...b }} />)}</div></section>
      {ed && <Modal wide title={ed.name} onClose={() => setEd(null)} foot={<><Btn onClick={() => setEd(null)}>Cancel</Btn><Btn kind="primary" disabled={!ed.brief.styles.length} onClick={save}>Save template</Btn></>}><BriefForm b={ed.brief} put={p => setEd({ ...ed, brief: { ...ed.brief, ...p } })} /></Modal>}
    </div>
  )
}
