// The settings of an automatic edit. Shared by AI Auto Edit, Content Factory and Templates.
import { useState } from 'react'
import { FolderPlus, ImagePlus, Trash2, X } from 'lucide-react'
import { act, clock, get, importFiles, importMedia, ensureProject, nice, set, url, useStore } from '../core'
import { Btn, Chip, Empty, Field, Icon, Num, Select, Slider, Toggle } from '../ui'

export function Styles({ value, onChange }) {
  const { boot } = useStore()
  return <div className="chips">{boot.styles.map(s => <Chip key={s} on={value.includes(s)} onClick={() => onChange(value.includes(s) ? value.filter(x => x !== s) : [...value, s])}>{nice(s)}</Chip>)}</div>
}

export function BriefForm({ b, put, shorts }) {
  const { boot, project, settings } = useStore()
  const adv = settings.mode === 'advanced'
  const own = Object.values(project?.media || {}).filter(m => m.kind === 'audio')
  return (
    <div className="col">
      <Field label="Styles (combine as many as you like)"><Styles value={b.styles} onChange={styles => put({ styles })} /></Field>
      <div className="grid2">
        {!shorts && <Field label="Length in seconds"><div className="row"><Num label="Length in seconds" value={Math.round(b.duration)} min={5} max={7200} step={5} onChange={duration => put({ duration })} /><span className="dim">{clock(b.duration)}</span></div></Field>}
        <Field label="Made for"><Select value={b.platform} onChange={platform => put({ platform, aspect: boot.platforms[platform][0] })} options={[['youtube', 'YouTube'], ['reels', 'Instagram Reels'], ['tiktok', 'TikTok'], ['shorts', 'YouTube Shorts'], ['square', 'Square feed post'], ['film', 'Film or festival'], ['web', 'Website']]} /></Field>
        <Field label="Shape"><Select value={b.aspect} onChange={aspect => put({ aspect })} options={Object.keys(boot.sizes)} /></Field>
        <Field label="Music"><Select value={b.music_media ? 'm:' + b.music_media : b.music} onChange={v => put(v.startsWith('m:') ? { music: 'own', music_media: v.slice(2) } : { music: v, music_media: null })} options={[['auto', 'Choose to suit the style'], ['none', 'No music'], ...Object.entries(boot.moods).map(([k, v]) => [k, v]), ...own.map(m => ['m:' + m.id, `My file: ${m.name}`])]} /></Field>
        {b.captions && <Field label="Caption style"><Select value={b.caption_style} onChange={caption_style => put({ caption_style })} options={[['', 'Choose to suit the style'], ...Object.keys(boot.caption_styles).map(k => [k, k])]} /></Field>}
      </div>
      <div className="col" style={{ gap: 2 }}>
        <Toggle label="Captions" on={b.captions} onChange={captions => put({ captions })} />
        <Toggle label="Clean up speech" on={b.clean_audio} onChange={clean_audio => put({ clean_audio })} />
        <Toggle label="Colour correct and match" on={b.colour} onChange={colour => put({ colour })} />
        <Toggle label="B-roll over speech" on={b.broll} onChange={broll => put({ broll })} />
        <Toggle label="Transitions" on={b.transitions} onChange={transitions => put({ transitions })} />
        {!shorts && <Toggle label="Three alternative versions" hint="Best overall, most engaging, most cinematic" on={b.variants >= 3} onChange={v => put({ variants: v ? 3 : 1 })} />}
      </div>
      {!shorts && <div className="grid2">
        <Field label="Extra vertical shorts"><Num label="Extra shorts" value={b.shorts} min={0} max={20} onChange={shorts => put({ shorts: Math.round(shorts) })} /></Field>
        <Field label="Order"><Select value={b.order} onChange={order => put({ order })} options={[['story', 'Build a story'], ['chronological', 'Keep recording order']]} /></Field>
      </div>}
      {adv && <><Slider label="Music level" value={b.music_level} min={-40} max={0} def={-16} unit=" dB" onChange={music_level => put({ music_level })} /><Slider label="Minimum score" value={b.min_score} min={0} max={80} def={34} onChange={min_score => put({ min_score })} /></>}
    </div>
  )
}

/** Choose which imported clips take part. */
export function Footage({ ids, setIds }) {
  const { project, status } = useStore()
  const [over, setOver] = useState(false)
  const ms = Object.values(project?.media || {}).filter(m => !m.generated && m.role !== 'music')
  const add = n => n?.length && setIds(v => (v === null ? null : [...new Set([...v, ...n])]))
  const on = m => (ids === null ? !m.private && m.consent !== 'denied' : ids.includes(m.id))
  const use = ms.filter(on), T = use.reduce((a, m) => a + (m.duration || 0), 0)
  const drop = async e => { e.preventDefault(); setOver(false); if (e.dataTransfer.files.length && await ensureProject()) add(await importFiles([...e.dataTransfer.files])) }
  return (
    <section className="panel" onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop} style={over ? { borderColor: 'var(--blue)' } : null}>
      <header><h2>Footage</h2><div className="row"><Btn small icon={ImagePlus} onClick={async () => add(await importMedia())}>Add files</Btn><Btn small icon={FolderPlus} onClick={async () => add(await importMedia(true))}>Add folder</Btn></div></header>
      {ms.length ? <>
        <div className="media" style={{ maxHeight: 250, overflow: 'auto', gridTemplateColumns: 'repeat(auto-fill,minmax(112px,1fr))' }}>{ms.map(m => (
          <button type="button" className={`mi ${on(m) ? 'on' : ''}`} style={{ cursor: 'pointer', opacity: on(m) ? 1 : 0.5 }} aria-pressed={on(m)} key={m.id} title={m.private ? 'Marked private' : m.name}
            onClick={() => setIds(on(m) ? use.filter(x => x.id !== m.id).map(x => x.id) : [...use.map(x => x.id), m.id])}>
            <span className="pic">{m.kind === 'audio' ? 'Sound' : <img src={url('thumb', { m: m.id, t: Math.min(1, m.duration / 2 || 0), h: 90 })} alt="" loading="lazy" />}{m.kind !== 'image' && <span className="tag br">{clock(m.duration)}</span>}</span><span className="n ell">{m.name}</span></button>))}</div>
        <div className="row dim"><span className="grow">{use.length} of {ms.length} clips, {clock(T)} of footage{use.some(m => !status[m.id]?.visual && m.kind !== 'audio') ? '. New clips are analysed when you generate.' : '.'}</span>{ids !== null && <Btn small kind="ghost" onClick={() => setIds(null)}>Use all</Btn>}</div>
      </> : <Empty icon={FolderPlus} title="Drop your raw clips here"><p>Videos, photos and sound recordings. Your originals are only read, never changed.</p></Empty>}
    </section>
  )
}
