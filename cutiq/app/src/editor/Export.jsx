import { useEffect, useState } from 'react'
import { AlertTriangle, FolderOpen, Info } from 'lucide-react'
import { act, bytes, call, clock, cx, desktop, seqLen, set, toast, useStore } from '../core'
import { Bar, Btn, Field, Modal, Num, Seg, Select, Slider, Toggle } from '../ui'

export default function Export({ seqs, preset: p0, onClose }) {
  const { boot, project, jobs, settings } = useStore(), P = boot.export_presets
  const [ids, setIds] = useState(seqs.filter(i => project?.sequences[i])), many = ids.length > 1, s = project.sequences[ids[0]] || project.sequences[project.active]
  const mk = n => { const p = P[n]; return { format: p.format, short: p.short || 0, quality: p.quality, loudness: p.loudness ?? null, fps: p.fps || 0, bitrate: 0, hw: settings.hw_encode && p.format !== 'mov', captions: true, subtitles: 'none', name: '', range: null, w: s.width, h: s.height } }
  const [preset, setPreset] = useState(p0 || 'YouTube 1080p'), [o, setO] = useState(() => mk(p0 || 'YouTube 1080p')), [est, setEst] = useState({}), [ok, setOk] = useState(false), [run, setRun] = useState(null), [busy, setBusy] = useState(false)
  const put = q => { setO(v => ({ ...v, ...q })); setPreset('Custom') }
  const opts = q => { const k = o.short > 0 ? o.short / Math.min(q.width, q.height) : 1, cu = o.short < 0; return { format: o.format, width: cu ? o.w : Math.round((q.width * k) / 2) * 2, height: cu ? o.h : Math.round((q.height * k) / 2) * 2, fps: o.fps || q.fps, quality: o.quality, bitrate: o.bitrate, hw: o.hw, captions: o.captions, subtitles: o.subtitles, loudness: o.loudness, range: many ? null : o.range, name: many ? q.name : o.name || `${project.name}${project.order.length > 1 ? ` - ${q.name}` : ''}` } }
  useEffect(() => { let on = 1; const t = setTimeout(async () => { const r = {}; for (const i of ids) { try { r[i] = await call('export.estimate', { seq: i, options: opts(project.sequences[i]) }) } catch (e) { r[i] = { error: e.message } } } on && setEst(r) }, 200); return () => { on = 0; clearTimeout(t) } }, [JSON.stringify(o), ids.join()])
  const E = ids.map(i => est[i]).filter(Boolean), rev = E.flatMap(e => e.review || []), warn = [...new Map(rev.filter(r => r.level === 'warn').map(r => [r.text, r])).values()], err = [...new Set([...E.filter(e => e.error).map(e => e.error), ...rev.filter(r => r.level === 'error').map(r => r.text)])], info = [...new Set(rev.filter(r => r.level === 'info').map(r => r.text))]
  const size = E.reduce((a, e) => a + (e.bytes || 0), 0), secs = E.reduce((a, e) => a + (e.seconds || 0), 0), low = E[0] && size > E[0].free_gb * 1e9 * 0.95
  const F = boot.formats[o.format], v = F.video
  const go = async () => { setBusy(true); const j = await act('export.start', { items: ids.map(i => ({ seq: i, options: opts(project.sequences[i]) })), acknowledged: ok }); setBusy(false); if (j) setRun(j) }
  const inter = async kind => { const p = await act('export.interchange', { kind, seq: s.id }); if (p) toast(`Saved ${p}`, 'good', desktop && { label: 'Show file', run: () => desktop.reveal(p) }) }
  if (run) {
    const L = run.map(i => jobs[i]).filter(Boolean), live = L.filter(j => ['queued', 'running'].includes(j.state))
    return <Modal title={live.length ? 'Exporting' : L.every(j => j.state === 'done') ? 'Export finished' : 'Export ended'} sub={live.length ? 'You can close this window and keep editing.' : ''} onClose={onClose} foot={<>{live.length > 0 && <Btn onClick={() => live.forEach(j => call('jobs.cancel', { id: j.id }))}>Cancel export</Btn>}{!live.length && L.some(j => j.state !== 'done') && <Btn onClick={() => setRun(null)}>Change settings</Btn>}{desktop && !live.length && <Btn icon={FolderOpen} onClick={() => desktop.open(boot.dirs.export_dir)}>Open folder</Btn>}<Btn kind="primary" onClick={onClose}>{live.length ? 'Keep editing' : 'Done'}</Btn></>}>
      {L.map(j => <div className="job" key={j.id}><div className="row"><b className="grow ell">{j.label.replace('Exporting ', '')}</b><span className="num-t dim">{Math.round(j.progress * 100)}%</span></div><Bar v={j.progress} /><small className={cx('sel', j.state === 'failed' && 'bad', j.state === 'done' && 'good')}>{{ queued: 'Waiting for the export before it', done: j.result && `${j.result.path} (${bytes(j.result.bytes ?? j.result.size)})`, cancelled: 'Cancelled. No file was kept.', failed: j.error }[j.state] || [j.message, j.extra?.eta != null && `${clock(j.extra.eta)} left`, j.extra?.fps && `${Math.round(j.extra.fps)} frames per second`, j.extra?.size && bytes(j.extra.size)].filter(Boolean).join(', ')}</small></div>)}
    </Modal>
  }
  return (
    <Modal wide title="Export" sub={many ? `${ids.length} videos` : `${s.name}, ${clock(seqLen(s) / s.fps)}`} onClose={onClose} foot={<><span className="grow dim num-t">{E.length === ids.length && !err.length && <>{clock(secs)}, about {bytes(size)}. {E[0].free_gb} GB free.</>}</span><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" busy={busy} disabled={!ids.length || err.length > 0 || (warn.length > 0 && !ok) || E.length < ids.length} onClick={go}>Export{many ? ` ${ids.length} videos` : ''}</Btn></>}>
      {err.map(t => <div className="strip warn" key={t}><AlertTriangle size={16} /><span>{t}</span></div>)}
      {warn.length > 0 && <div className="strip warn" style={{ alignItems: 'start' }}><AlertTriangle size={16} /><div className="col grow" style={{ gap: 5 }}><b>Check before you share this</b>{warn.map(w => <span key={w.text}>{w.text}</span>)}<Toggle label="I have checked this and want to export" on={ok} onChange={setOk} /></div></div>}
      {info.map(t => <div className="row dim" key={t}><Info size={14} />{t}</div>)}
      {low && <p className="bad">There may not be enough free space for this export.</p>}
      <div className="chips">{Object.keys(P).map(n => <button type="button" key={n} aria-pressed={preset === n} className={cx('chip', preset === n && 'on')} onClick={() => { setPreset(n); setO({ ...mk(n), name: o.name, range: o.range, captions: o.captions, subtitles: o.subtitles }) }}>{n}</button>)}</div>
      <div className="grid2">
        {!many && <Field label="File name"><input className="input" value={o.name} placeholder={opts(s).name} onChange={e => setO({ ...o, name: e.target.value })} /></Field>}
        <Field label="Format"><Select value={o.format} onChange={format => put({ format, hw: ['mp4', 'hevc'].includes(format) && o.hw })} options={Object.entries(boot.formats).map(([k, f]) => [k, f.label])} /></Field>
        {v && <Field label="Size"><Select value={String(o.short)} onChange={x => put({ short: +x })} options={[['0', `Same as timeline (${s.width}×${s.height})`], ['720', '720p'], ['1080', '1080p'], ['1440', '1440p'], ['2160', '4K'], ['4320', '8K'], ['-1', 'Custom']]} /></Field>}
        {v && o.short < 0 && <Field label="Custom size"><div className="row"><Num label="Width" value={o.w} min={16} max={8192} onChange={w => put({ w })} />×<Num label="Height" value={o.h} min={16} max={8192} onChange={h => put({ h })} /></div></Field>}
        {v && <Field label="Frame rate"><Select value={String(o.fps)} onChange={x => put({ fps: +x })} options={[['0', `Same as timeline (${s.fps})`], '23.976', '24', '25', '29.97', '30', '50', '60', '120']} /></Field>}
        <Field label="Loudness"><Select value={String(o.loudness)} onChange={x => put({ loudness: x === 'null' ? null : +x })} options={[['null', 'Leave as mixed'], ['-14', 'Web and social (-14 LUFS)'], ['-16', 'Phones and podcasts (-16 LUFS)'], ['-23', 'Broadcast (-23 LUFS)']]} /></Field>
        {v && <Field label="Subtitles"><Select value={o.captions ? (o.subtitles === 'none' ? 'burn' : 'both') : o.subtitles} onChange={x => put(x === 'burn' ? { captions: true, subtitles: 'none' } : x === 'both' ? { captions: true, subtitles: 'srt' } : { captions: false, subtitles: x })} options={[['burn', 'In the picture'], ['both', 'In the picture and as an SRT file'], ['srt', 'Only as an SRT file'], ['vtt', 'Only as a VTT file'], ['none', 'None']]} /></Field>}
        {!many && <Field label="Part"><Select value={o.range ? 'range' : 'all'} onChange={x => setO({ ...o, range: x === 'range' ? [s.mark_in ?? 0, s.mark_out ?? seqLen(s)] : null })} options={[['all', 'Whole timeline'], ...(s.mark_in != null || s.mark_out != null ? [['range', 'Between in and out points']] : [])]} /></Field>}
      </div>
      {v && !['mov', 'mov_alpha', 'gif'].includes(o.format) && <><div className="row"><Seg label="Rate control" value={o.bitrate ? 'rate' : 'quality'} onChange={x => put({ bitrate: x === 'rate' ? 16 : 0 })} options={[['quality', 'By quality'], ['rate', 'By bitrate']]} /><div className="grow">{o.bitrate ? <Slider label="Bitrate" value={o.bitrate} min={1} max={150} def={16} unit=" M" onChange={bitrate => put({ bitrate })} /> : <Slider label="Quality" value={o.quality} min={20} max={100} def={78} onChange={quality => put({ quality })} />}</div></div>
        {['mp4', 'hevc'].includes(o.format) && <Toggle label="Use the graphics chip" hint="Faster, slightly larger files. The processor is used if no hardware encoder works." on={o.hw} onChange={hw => put({ hw })} />}</>}
      {!many && <div className="row wrap dim"><span>Other files:</span><Btn small onClick={() => inter('xml')}>Premiere / Resolve XML</Btn><Btn small onClick={() => inter('edl')}>EDL</Btn><Btn small onClick={() => inter('srt')}>SRT</Btn></div>}
    </Modal>
  )
}
