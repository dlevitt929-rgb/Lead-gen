// Connection to the local engine, shared state and small helpers.
import { create } from 'zustand'

const q = new URLSearchParams(location.hash.slice(1))
const dev = q.get('port') ? `http://127.0.0.1:${q.get('port')}` : ''
export const KEY = q.get('k') || sessionStorage.getItem('k') || ''
if (KEY) sessionStorage.setItem('k', KEY)
export const url = (path, args = {}) => `${dev}/api/${path}?${new URLSearchParams({ ...args, k: KEY })}`
export const desktop = window.cutiq || null // set by the Electron preload script

export const useStore = create(() => ({
  boot: null, project: null, info: {}, jobs: {}, online: false, failed: '', page: 'home', settings: {},
  sel: [], playhead: 0, playing: false, rate: 1, zoom: 4, tool: 'select', snap: true, loop: false, left: 'media', right: 'transform', bottom: 'timeline',
  toasts: [], modal: null, menu: null, status: {}, cached: [], mediaSel: [], before: false, draw: null, clipboard: null, attrs: null, chat: [], guides: false, frameWarn: '', lastExport: null, focus: null,
}))
export const get = useStore.getState
export const set = useStore.setState

export async function call(name, args = {}) {
  let r
  try {
    r = await fetch(`${dev}/api/${name}`, { method: 'POST', headers: { 'X-Cutiq': KEY, 'Content-Type': 'application/json' }, body: JSON.stringify(args) })
  } catch {
    throw new Error('The CUTIQ engine is not responding.')
  }
  const j = await r.json().catch(() => ({ error: 'The engine sent an unreadable answer.' }))
  if (!r.ok || j.error) throw new Error(j.error || 'Something went wrong.')
  return j.ok
}

let tid = 0
export function toast(text, kind = 'info', action) {
  const id = ++tid
  set(s => ({ toasts: [...s.toasts.slice(-3), { id, text, kind, action }] }))
  setTimeout(() => set(s => ({ toasts: s.toasts.filter(t => t.id !== id) })), kind === 'error' ? 9000 : 5000)
}
/** Call the engine and show any problem to the user. Resolves to undefined on failure. */
export async function act(name, args, done) {
  try {
    const r = await call(name, args)
    if (done) toast(typeof done === 'function' ? done(r) : done)
    return r
  } catch (e) {
    toast(e.message, 'error')
  }
}

let opq = Promise.resolve()
/** Timeline edits run strictly in order. */
export function op(ops, label = 'Edit', merge = false) {
  const run = opq.then(() => call('op', { ops: Array.isArray(ops) ? ops : [ops], label, merge })).then(r => r.results, e => { toast(e.message, 'error') })
  opq = run
  return run
}
const slots = {}
/** For sliders: only the newest value is sent while one request is under way. Several drags become one undo step. */
export function live(key, ops, label) {
  const s = (slots[key] ||= { busy: false, next: null })
  s.next = [ops, label]
  if (s.busy) return
  s.busy = true
  ;(async () => {
    while (s.next) {
      const [o, l] = s.next
      s.next = null
      await op(o, l, true)
    }
    s.busy = false
  })()
}

// ------------------------------------------------------------ jobs
const waiting = {}
export function waitJob(id, onProgress) {
  return new Promise((ok, no) => {
    waiting[id] = { ok, no, onProgress }
    settle(get().jobs[id])
  })
}
const ended = j => ['done', 'failed', 'cancelled'].includes(j?.state)
function settle(j) {
  const w = j && waiting[j.id]
  if (!w) return
  w.onProgress?.(j)
  if (!ended(j)) return
  delete waiting[j.id]
  j.state === 'done' ? w.ok(j.result) : w.no(Object.assign(new Error(j.error || 'Cancelled'), { cancelled: j.state === 'cancelled' }))
}
function onJob(j) {
  const old = get().jobs[j.id]
  set(s => ({ jobs: { ...s.jobs, [j.id]: { ...j, at: old?.at || Date.now() } } }))
  if (ended(j) && !ended(old)) {
    if (j.state === 'failed' && !waiting[j.id]) toast(`${j.label}: ${j.error}`, 'error')
    if (j.state === 'done' && j.kind === 'export') {
      set({ lastExport: j.result })
      toast(`Exported ${j.result.path.split(/[\\/]/).pop()}`, 'good', desktop && { label: 'Show file', run: () => desktop.reveal(j.result.path) })
      j.result.warnings?.forEach(w => toast(w, 'error'))
    }
    if (['analyse', 'proxy', 'faces', 'plates', 'import', 'prepare', 'auto'].includes(j.kind)) refreshStatus()
    if (j.kind === 'model') reloadBoot()
  }
  settle(j)
}
let st
export function refreshStatus() {
  clearTimeout(st)
  st = setTimeout(async () => { if (get().project) set({ status: await call('media.status').catch(() => ({})) }) }, 150)
}
export async function reloadBoot() {
  const b = await call('boot')
  const jobs = {}
  b.jobs.forEach(j => { jobs[j.id] = { ...j, at: get().jobs[j.id]?.at || Date.now() } })
  set({ boot: b, settings: b.settings, jobs })
  return b
}

// ------------------------------------------------------------ live connection
let ws, retry = 0
const binary = []
export const onFrame = f => binary.push(f)
export const send = m => ws?.readyState === 1 && ws.send(JSON.stringify(m))
export function setProject(project, info) {
  const s = get(), sq = project?.sequences[project.active]
  const ids = new Set(sq ? sq.tracks.flatMap(t => t.clips.map(c => c.id)) : [])
  const other = project?.id !== s.project?.id
  const switched = other || project?.active !== s.project?.active
  set({ project, info, sel: s.sel.filter(i => ids.has(i)), ...(other ? { status: {}, mediaSel: [], chat: [] } : {}), ...(switched ? { playhead: 0, cached: [], playing: false } : {}) })
  if (project && (other || Object.keys(project.media).length !== Object.keys(s.project?.media || {}).length)) refreshStatus()
  call('cached').then(cached => set({ cached }), () => {})
}
export async function connect() {
  try {
    const b = await reloadBoot()
    if (b.project) setProject(b.project, b.info)
  } catch (e) {
    set({ failed: e.message })
    return void setTimeout(connect, 1500)
  }
  ws = new WebSocket(`${(dev || location.origin).replace('http', 'ws')}/ws?k=${encodeURIComponent(KEY)}`)
  ws.binaryType = 'arraybuffer'
  ws.onopen = () => { retry = 0; set({ online: true, failed: '' }) }
  ws.onmessage = m => {
    if (typeof m.data !== 'string') return binary.forEach(f => f(m.data))
    const d = JSON.parse(m.data)
    if (d.type === 'project') setProject(d.project, d.info)
    else if (d.type === 'job') onJob(d.job)
    else if (d.type === 'cached') set({ cached: d.seconds })
    else if (d.type === 'error') toast(d.message, 'error')
  }
  ws.onclose = () => { set({ online: false, playing: false }); setTimeout(connect, Math.min(5000, 400 * 2 ** retry++)) }
}

// ------------------------------------------------------------ project helpers
export const seqOf = p => p?.sequences[p.active]
export const useSeq = () => useStore(s => seqOf(s.project))
export const cEnd = c => c.start + c.dur
export const seqLen = s => Math.max(0, ...(s?.tracks || []).flatMap(t => t.clips.map(cEnd)))
export const allClips = s => (s?.tracks || []).flatMap(t => t.clips.map(c => ({ t, c })))
export const findClip = (s, id) => allClips(s).find(x => x.c.id === id)
export const selected = () => { const s = seqOf(get().project); return get().sel.map(i => findClip(s, i)).filter(Boolean) }
export const useSelected = () => { const s = useSeq(), sel = useStore(x => x.sel); return sel.map(i => findClip(s, i)).filter(Boolean) }
export const clipMedia = (p, c) => (c.kind === 'multicam' ? p.media[c.angles[c.angle].media] : p.media[c.media])
export const span = (c, fps) => { // source seconds used by a clip
  const k = c.kf.speed
  if (c.freeze) return 0
  if (!k) return (c.dur / fps) * c.speed
  let a = 0
  for (let i = 0; i < 200; i++) a += Math.max(0.05, kfValue(k, ((i + 0.5) / 200) * (c.dur / fps), 1))
  return (a / 200) * (c.dur / fps)
}
const EASE = { linear: u => u, hold: () => 0, in: u => u ** 3, out: u => 1 - (1 - u) ** 3, inout: u => (u < 0.5 ? 4 * u ** 3 : 1 - (-2 * u + 2) ** 3 / 2) }
export function bezier([x1, y1, x2, y2], u) {
  let lo = 0, hi = 1
  for (let i = 0; i < 20; i++) { const m = (lo + hi) / 2; 3 * (1 - m) ** 2 * m * x1 + 3 * (1 - m) * m * m * x2 + m ** 3 < u ? (lo = m) : (hi = m) }
  return 3 * (1 - lo) ** 2 * lo * y1 + 3 * (1 - lo) * lo * lo * y2 + lo ** 3
}
export function kfValue(k, t, d) {
  if (!k?.length) return d
  if (t <= k[0].t) return k[0].v
  for (let i = 0; i + 1 < k.length; i++) if (t < k[i + 1].t) {
    const u = (t - k[i].t) / Math.max(1e-6, k[i + 1].t - k[i].t)
    return k[i].v + (k[i + 1].v - k[i].v) * (k[i].bez && k[i].ease === 'bezier' ? bezier(k[i].bez, u) : (EASE[k[i].ease] || EASE.linear)(u))
  }
  return k[k.length - 1].v
}

export const tc = (f, fps) => { const F = Math.round(fps), n = Math.max(0, Math.round(f)), s = Math.floor(n / F), z = v => String(v).padStart(2, '0'); return `${z(Math.floor(s / 3600))}:${z(Math.floor(s / 60) % 60)}:${z(s % 60)}:${z(n % F)}` }
export const clock = s => { s = Math.max(0, s || 0); const m = Math.floor(s / 60), r = Math.floor(s % 60); return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}` }
export const bytes = b => (b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b > 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`)
export const clamp = (v, a, b) => Math.min(b, Math.max(a, v))
export const nice = s => { const t = String(s).replace(/_/g, ' '); return t[0]?.toUpperCase() + t.slice(1) }
export const cx = (...a) => a.filter(Boolean).join(' ')
export const advanced = s => s.settings.mode === 'advanced'
export const saveSettings = async patch => { const r = await act('settings', { patch }); if (r) set({ settings: r }); return r }

// ------------------------------------------------------------ files
const ACCEPT = 'video/*,audio/*,image/*,.mov,.mkv,.mxf,.heic,.heif,.m4v,.webm'
function pickInBrowser(accept, multiple) {
  return new Promise(ok => {
    const i = Object.assign(document.createElement('input'), { type: 'file', accept, multiple })
    i.onchange = () => ok([...i.files])
    i.oncancel = () => ok([])
    i.click()
  })
}
export async function upload(files) {
  const f = new FormData()
  files.forEach(x => f.append('f', x, x.name))
  const r = await fetch(url('upload'), { method: 'POST', body: f }).then(x => x.json())
  if (r.error) throw new Error(r.error)
  return r.ok
}
export async function importPaths(paths) {
  const id = await act('import', { paths })
  if (!id) return []
  try {
    const r = await waitJob(id)
    if (r.errors.length) toast(r.errors[0] + (r.errors.length > 1 ? ` (${r.errors.length - 1} more could not be read)` : ''), 'error')
    return r.ids
  } catch (e) { if (!e.cancelled) toast(e.message, 'error'); return [] }
}
export async function importFiles(files) { // dropped or picked File objects
  if (desktop) return importPaths(files.map(f => desktop.pathOf(f)).filter(Boolean))
  try { const r = await upload(files); r.errors.forEach(e => toast(e, 'error')); return r.ids } catch (e) { toast(e.message, 'error'); return [] }
}
export async function ensureProject(name) {
  if (get().project) return true
  return !!(await act('project.new', { name: name || 'Untitled project', width: 1920, height: 1080, fps: 30 }))
}
export async function importMedia(folder = false) {
  if (!(await ensureProject())) return []
  if (desktop) { const p = await desktop.pick({ folder, media: true }); return p.length ? importPaths(p) : [] }
  const f = await pickInBrowser(ACCEPT, true)
  return f.length ? importFiles(f) : []
}
/** One file of a given type -> its path on this computer (browser mode copies it into the project first). */
export async function pickPath(ext) {
  if (desktop) return (await desktop.pick({ ext }))[0]
  const f = await pickInBrowser(ext.map(e => '.' + e).join(','), false)
  if (!f.length) return
  return { text: await f[0].text(), name: f[0].name }
}
