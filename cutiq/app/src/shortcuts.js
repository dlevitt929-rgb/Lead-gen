import { get, set } from './core'
import * as C from './commands'
import { openExport } from './editor/open'

export const ACTIONS = [
  ['play', 'Play or pause', 'Space', C.toggle], ['back', 'Play backwards', 'J', () => C.shuttle(-1)], ['stop', 'Stop', 'K', C.pause], ['fwd', 'Play forwards (again for faster)', 'L', () => C.shuttle(1)],
  ['prev', 'One frame back', 'Left', () => C.step(-1)], ['next', 'One frame forward', 'Right', () => C.step(1)], ['prev10', 'Ten frames back', 'Shift+Left', () => C.step(-10)], ['next10', 'Ten frames forward', 'Shift+Right', () => C.step(10)],
  ['jprev', 'Previous cut or marker', 'Up', () => C.jump(-1)], ['jnext', 'Next cut or marker', 'Down', () => C.jump(1)], ['home', 'Go to start', 'Home', () => C.seek(0)], ['end', 'Go to end', 'End', () => C.seek(1e9)],
  ['undo', 'Undo', 'Ctrl+Z', C.undo], ['redo', 'Redo', 'Ctrl+Shift+Z', C.redo], ['cut', 'Cut', 'Ctrl+X', C.cut], ['copy', 'Copy', 'Ctrl+C', C.copy], ['paste', 'Paste', 'Ctrl+V', C.paste], ['pastelook', 'Paste settings only', 'Ctrl+Alt+V', C.pasteLook], ['dup', 'Duplicate', 'Ctrl+D', C.duplicate], ['all', 'Select all', 'Ctrl+A', C.selectAll], ['none', 'Clear selection', 'Escape', () => set({ sel: [], tool: 'select', draw: null })],
  ['split', 'Split at playhead', 'S', C.split], ['splitall', 'Split all tracks', 'Shift+S', C.splitAll], ['del', 'Delete', 'Delete', () => C.remove(false)], ['ripple', 'Delete and close gap', 'Shift+Delete', () => C.remove(true)], ['tl', 'Trim start to playhead', 'Q', () => C.trimTo('l')], ['tr', 'Trim end to playhead', 'W', () => C.trimTo('r')], ['join', 'Join pieces', 'Ctrl+J', C.join],
  ['nl', 'Move clip one frame left', 'Alt+Left', () => C.nudge(-1)], ['nr', 'Move clip one frame right', 'Alt+Right', () => C.nudge(1)], ['up', 'Move clip up a track', 'Alt+Up', () => C.lift(-1)], ['down', 'Move clip down a track', 'Alt+Down', () => C.lift(1)],
  ['tsel', 'Selection tool', 'V', () => C.tool('select')], ['trazor', 'Razor tool', 'B', () => C.tool('razor')], ['tripple', 'Ripple trim tool', 'R', () => C.tool('ripple')], ['troll', 'Rolling trim tool', 'N', () => C.tool('roll')], ['tslip', 'Slip tool', 'Y', () => C.tool('slip')], ['tslide', 'Slide tool', 'U', () => C.tool('slide')],
  ['snap', 'Snapping on or off', 'P', () => set(s => ({ snap: !s.snap }))], ['marker', 'Add marker', 'M', C.marker], ['in', 'Set in point', 'I', () => C.mark('mark_in')], ['out', 'Set out point', 'O', () => C.mark('mark_out')], ['loop', 'Loop playback', 'Shift+L', () => set(s => ({ loop: !s.loop }))],
  ['link', 'Link clips', 'Ctrl+L', () => C.link(true)], ['unlink', 'Unlink clips', 'Ctrl+Shift+L', () => C.link(false)], ['comp', 'Make compound clip', 'Ctrl+G', C.compound], ['enable', 'Switch clip on or off', 'D', C.enable], ['before', 'Compare with original colour', 'Shift+B', C.before],
  ['zin', 'Zoom in', '=', () => C.zoomBy(1.4)], ['zout', 'Zoom out', '-', () => C.zoomBy(1 / 1.4)], ['zfit', 'Fit timeline', 'Shift+Z', C.fit], ['full', 'Full screen', 'F', C.full], ['save', 'Save', 'Ctrl+S', C.save], ['export', 'Export', 'Ctrl+E', openExport],
]
const NAME = { ' ': 'Space', ArrowLeft: 'Left', ArrowRight: 'Right', ArrowUp: 'Up', ArrowDown: 'Down', '+': '=', _: '-' }
export function keyOf(e) {
  if (['Shift', 'Control', 'Alt', 'Meta', 'Dead', 'Process'].includes(e.key)) return ''
  let k = NAME[e.key] || (/^(Key|Digit)/.test(e.code) ? e.code.replace(/Key|Digit/, '') : e.key.length === 1 ? e.key.toUpperCase() : e.key)
  if (k === 'Backspace') k = 'Delete'
  return [(e.ctrlKey || e.metaKey) && 'Ctrl', e.altKey && 'Alt', e.shiftKey && k !== '=' && 'Shift', k].filter(Boolean).join('+')
}
addEventListener('keydown', e => {
  const s = get(), t = e.target
  if (s.page !== 'editor' || !s.project || s.modal || s.menu || t.isContentEditable || /^(TEXTAREA|SELECT)$/.test(t.tagName) || (t.tagName === 'INPUT' && !['checkbox', 'button'].includes(t.type) && !(t.type === 'range' && !/^(Arrow|Home|End|Page)/.test(e.key)))) return
  const k = keyOf(e)
  if (k === 'Space' && t.tagName === 'BUTTON' && t.matches(':focus-visible')) return
  const a = ACTIONS.find(x => (s.settings.shortcuts[x[0]] || x[2]) === k)
  if (!a) return
  e.preventDefault()
  a[3]()
})
export const keyFor = id => get().settings.shortcuts?.[id] || ACTIONS.find(a => a[0] === id)?.[2]
