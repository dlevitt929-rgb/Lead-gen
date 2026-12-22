// Editing commands shared by the toolbar, menus and keyboard.
import { act, call, cEnd, findClip, get, op, seqLen, seqOf, selected, set, toast } from './core'
import { pause, play, seek, shuttle, startVoiceOver, step, still, toggle } from './player'
import { ask } from './ui'
import { upload } from './core'

export const seq = () => seqOf(get().project)
const ph = () => Math.floor(get().playhead)
const ids = () => get().sel
const need = n => { if (ids().length >= (n || 1)) return true; toast(n > 1 ? 'Select at least two clips first.' : 'Select a clip first.'); return false }
export const under = () => seq().tracks.filter(t => !t.hidden || t.kind === 'audio').flatMap(t => t.clips).filter(c => c.start <= ph() && cEnd(c) > ph())

export const undo = () => { pause(); act('undo') }
export const redo = () => { pause(); act('redo') }
export const split = () => op({ op: 'split', frame: ph(), ...(ids().length && selected().some(x => x.c.start < ph() && cEnd(x.c) > ph()) ? { ids: ids() } : {}) }, 'Split')
export const splitAll = () => op({ op: 'split', frame: ph() }, 'Split all tracks')
export const remove = (ripple = false) => { if (get().selMarker != null) { const m = get().selMarker; set({ selMarker: null }); return op({ op: 'update_marker', id: m, remove: true }, 'Delete marker') } if (need()) { const i = ids(); set({ sel: [] }); return op({ op: 'delete', ids: i, ripple }, ripple ? 'Delete and close gap' : 'Delete') } }
export const join = () => need(2) && op({ op: 'join', ids: ids() }, 'Join')
export const duplicate = async () => { if (!need()) return; const r = await op({ op: 'duplicate', ids: ids() }, 'Duplicate'); if (r) set({ sel: r[0] }) }
export const copy = () => { if (need()) { const g = selected(), L = new Set(g.map(x => x.c.link).filter(Boolean)); set({ clipboard: seq().tracks.flatMap(t => t.clips.filter(c => ids().includes(c.id) || L.has(c.link)).map(c => ({ track: t.id, clip: structuredClone(c) }))), attrs: g[0].c.id }); toast('Copied') } }
export const cut = () => { if (need()) { copy(); remove() } }
export const paste = async () => { const c = get().clipboard; if (!c) return toast('Nothing has been copied.'); const r = await op({ op: 'paste', items: c, at: ph() }, 'Paste'); if (r) set({ sel: r[0] }) }
export const pasteLook = () => { const a = get().attrs; if (!a || !findClip(seq(), a)) return toast('Copy a clip first, then select the clips that should look the same.'); if (need()) op({ op: 'paste_attributes', source: a, ids: ids().filter(i => i !== a) }, 'Paste settings') }
export const selectAll = () => set({ sel: seq().tracks.filter(t => !t.locked).flatMap(t => t.clips.map(c => c.id)) })
export const nudge = n => need() && op({ op: 'move', ids: ids(), delta: n }, 'Nudge', true)
export const lift = d => need() && op({ op: 'move', ids: ids(), track_delta: selected()[0].t.kind === 'audio' ? d : -d, linked: false }, 'Move to other track')
export const link = on => need(on ? 2 : 1) && op({ op: 'link', ids: ids(), on }, on ? 'Link' : 'Unlink')
export const compound = async () => { if (!need()) return; const r = await op({ op: 'compound', ids: ids() }, 'Make compound clip'); if (r) set({ sel: [r[0]] }) }
export const enable = () => need() && op({ op: 'update', ids: ids(), patch: { enabled: !selected()[0].c.enabled } }, 'Switch clip on or off')
export const marker = () => op({ op: 'add_marker', f: ph(), name: '' }, 'Add marker')
export const mark = k => op({ op: 'update_sequence', patch: { [k]: seq()[k] === ph() ? null : ph() } }, k === 'mark_in' ? 'Set in point' : 'Set out point')
export const clearMarks = () => op({ op: 'update_sequence', patch: { mark_in: null, mark_out: null } }, 'Clear range')
export const cutRange = ripple => { const s = seq(); if (s.mark_in == null || s.mark_out == null) return toast('Set an in point and an out point first.'); op([{ op: 'remove_range', a: s.mark_in, b: s.mark_out, ripple }, { op: 'update_sequence', patch: { mark_in: null, mark_out: null } }], 'Remove range') }
/** Trim the clips under the playhead so that they start or end here. */
export const trimTo = edge => { const c = (selected().length ? selected().map(x => x.c) : under()).filter(c => c.start < ph() && cEnd(c) > ph()); if (!c.length) return toast('Move the playhead over a clip first.'); const one = c.find(x => ids().includes(x.id)) || c.find(x => x.kind !== 'text' && x.kind !== 'audio') || c[0]; op({ op: 'trim', id: one.id, edge, delta: ph() - (edge === 'l' ? one.start : cEnd(one)), mode: 'ripple' }, 'Trim to playhead') }
const edges = () => [...new Set(seq().tracks.flatMap(t => t.clips.flatMap(c => [c.start, cEnd(c)])).concat(seq().markers.map(m => m.f), 0))].sort((a, b) => a - b)
export const jump = d => { const e = edges(), p = ph(), n = d > 0 ? e.find(x => x > p) : e.findLast(x => x < p); if (n !== undefined) { pause(); seek(n) } }
export const freeze = () => { const c = selected().find(x => ['video', 'multicam'].includes(x.c.kind))?.c || under().find(c => c.kind === 'video'); c ? op({ op: 'freeze_frame', id: c.id, frame: ph() }, 'Freeze frame') : toast('Move the playhead over a video clip.') }
export const addClip = async (clip, label, dur) => { const s = seq(), n = { kind: clip.kind, start: ph(), dur: Math.round((dur || 4) * s.fps), ...clip }; const r = await op({ op: 'add_clip', clip: n }, label); if (r) set({ sel: [r[0]?.id || r[0]], ...(clip.kind === 'text' ? { right: 'text' } : clip.kind === 'adjustment' ? { right: 'colour' } : {}) }) }
export const addText = (name, t) => addClip({ kind: 'text', name, text: { content: t.content, style: t.style }, ...(t.pos ? { transform: { x: t.pos[0], y: t.pos[1] } } : {}) }, 'Add title', 4)
export const zoomBy = k => set(s => ({ zoom: Math.min(1200, Math.max(1, s.zoom * k)) }))
export const fit = () => { const w = document.querySelector('.tlbody')?.clientWidth || 900, s = seq(); if (s) set({ zoom: Math.min(300, Math.max(1, (w - 190) / Math.max(4, seqLen(s) / s.fps))) }) }
export const full = () => (document.fullscreenElement ? document.exitFullscreen() : document.querySelector('.viewer')?.requestFullscreen())
export const save = () => act('project.save', {}, 'Saved')
export const beats = c => act('beat_markers', { clip: c }, n => `Added ${n} beat markers. Clips snap to them.`)
export const tool = t => set({ tool: t })
export const before = () => set(s => ({ before: !s.before }))
export const newSequence = async () => { const s = seq(), name = await ask('New timeline', `Timeline ${get().project.order.length + 1}`, 'Create'); if (name) op({ op: 'add_sequence', name, width: s.width, height: s.height, fps: s.fps }, 'New timeline') }

let vo
export async function voiceOver() {
  if (vo) { vo.stop(); return }
  try {
    vo = await startVoiceOver()
    set({ recording: Date.now() })
    if (seqLen(seq()) > ph() + 5) play(1)
    const { at, blob } = await vo.done
    vo = null
    set({ recording: null })
    pause()
    const r = await upload([new File([blob], `Voice-over ${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.webm`)])
    if (r.errors.length) throw new Error(r.errors[0])
    await op({ op: 'add_media', media: r.ids[0], start: at }, 'Record voice-over')
    seek(at)
  } catch (e) { vo = null; set({ recording: null }); toast(e.message, 'error') }
}
export { play, pause, toggle, seek, step, shuttle, still }
