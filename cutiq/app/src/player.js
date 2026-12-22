// Playback. The audio clock is the master; pictures are streamed by the engine and dropped when late, never delayed.
import { call, clamp, get, onFrame, send, seqLen, seqOf, set, toast, url, useStore } from './core'

let canvas, ctx2d, ac, gen = 0, timer = 0, sources = [], frames = [], from = 0, t0 = 0, lastClock = 0, shown = -1
const wall = () => performance.now() / 1000
const awake = () => Promise.race([ac.resume(), new Promise(r => setTimeout(r, 400))]) // without a working sound output this may never answer
const fps = () => seqOf(get().project)?.fps || 30

export function attach(c) {
  canvas = c
  ctx2d = c?.getContext('2d', { alpha: false })
  if (c) still(true)
}
function draw(bmp) {
  if (!canvas) return bmp.close()
  if (canvas.width !== bmp.width || canvas.height !== bmp.height) { canvas.width = bmp.width; canvas.height = bmp.height }
  ctx2d.drawImage(bmp, 0, 0)
  bmp.close()
}

// ------------------------------------------------------------ paused: always show the newest requested frame
let busy = false, want = null
export function still(force) {
  const s = get()
  if (!s.project || !canvas || s.playing) return
  want = { f: Math.floor(s.playhead), before: s.before, force }
  if (!busy) pump()
}
async function pump() {
  busy = true
  while (want) {
    const w = want
    want = null
    try {
      const r = await fetch(url('frame', { f: w.f, ...(w.before ? { before: 1 } : {}) }))
      if (!r.ok) throw 0
      set({ frameWarn: r.headers.get('X-Warnings') || '' })
      const b = await createImageBitmap(await r.blob())
      get().playing ? b.close() : draw(b)
    } catch { /* the engine is restarting or the project closed */ }
  }
  busy = false
}
useStore.subscribe((s, o) => {
  if (s.project !== o.project || s.playhead !== o.playhead || s.before !== o.before || (o.playing && !s.playing)) {
    if (!s.playing) still()
    else if (s.project !== o.project) play(s.rate)
  }
})

// ------------------------------------------------------------ playing
onFrame(async buf => {
  const h = new DataView(buf), g = h.getUint32(0, true), n = h.getUint32(4, true)
  if (g !== gen) return
  const bmp = await createImageBitmap(new Blob([new Uint8Array(buf, 8)], { type: 'image/jpeg' }))
  if (g !== gen) return bmp.close()
  frames.push({ n, bmp })
})

async function feed(g, rate) { // schedule sound in two-second pieces
  const F = fps(), L = seqLen(seqOf(get().project)) / F
  let t = from / F, at = t0
  while (g === gen && t < L) {
    if (at - ac.currentTime > 4) { await new Promise(r => setTimeout(r, 200)); continue }
    const d = Math.min(2, L - t)
    try {
      const b = await ac.decodeAudioData(await fetch(url('audio', { t, d })).then(r => r.arrayBuffer()))
      if (g !== gen) return
      const n = ac.createBufferSource()
      n.buffer = b
      n.playbackRate.value = rate
      n.connect(ac.destination)
      const late = Math.max(0, ac.currentTime - at)
      if (late * rate < d) n.start(Math.max(at, ac.currentTime), late * rate)
      sources.push(n)
    } catch { if (g === gen) toast('The sound could not be played. The picture continues.', 'error'); return }
    t += d
    at += d / rate
  }
}

export async function play(rate = 1) {
  const s = get(), sq = seqOf(s.project)
  const L = seqLen(sq)
  if (!L) return
  halt()
  ac ||= new AudioContext({ sampleRate: 48000, latencyHint: 'playback' })
  const g = ++gen
  await awake()
  if (g !== gen) return
  let f = s.playhead
  const a = s.loop && sq.mark_in != null ? sq.mark_in : 0, b = s.loop && sq.mark_out != null ? sq.mark_out : L
  if (rate > 0 && (f >= b - 1 || (s.loop && f < a))) f = a
  if (rate < 0 && f <= 0) f = L - 1
  from = f
  t0 = ac.currentTime + 0.18
  shown = -1
  set({ playing: true, rate, playhead: f, before: false })
  send({ type: 'play', frame: f, rate, gen: g })
  if (rate > 0) feed(g, rate)
  // If the sound output stands still (none connected, or slow to wake up) the picture goes on by the computer's clock, and joins the sound once it runs.
  let seen = ac.currentTime, seenAt = wall(), silent = 0
  const clock = () => {
    const c = ac.currentTime, w = wall()
    if (c !== seen) { seen = c; seenAt = w; if (silent) return null }
    else if (!silent && w - seenAt > 0.4) silent = w - c
    return silent ? w - silent : c
  }
  const tick = () => {
    if (g !== gen) return
    const time = clock()
    if (time === null) return play(rate)
    const now = from + Math.max(0, time - t0) * fps() * rate
    const past = x => (rate > 0 ? x.n <= now + 0.5 : x.n >= now - 0.5)
    let best
    while (frames.length && past(frames[0])) { best?.bmp.close(); best = frames.shift() }
    if (best) { shown = best.n; draw(best.bmp) }
    if (time - lastClock > 0.05) { lastClock = time; send({ type: 'clock', frame: now }); set({ playhead: clamp(now, 0, L - 1) }) }
    if ((rate > 0 && now >= b) || (rate < 0 && now <= 0)) {
      if (get().loop && rate > 0) { set({ playhead: a }); return play(rate) }
      set({ playhead: rate > 0 ? L - 1 : 0 })
      return pause()
    }
    timer = requestAnimationFrame(tick)
  }
  lastClock = 0
  timer = requestAnimationFrame(tick)
}
function halt() {
  gen++
  cancelAnimationFrame(timer)
  sources.forEach(n => { try { n.stop() } catch { /* never started */ } })
  sources = []
  frames.forEach(f => f.bmp.close())
  frames = []
}
export function pause() {
  if (!get().playing) return
  halt()
  send({ type: 'stop' })
  set(s => ({ playing: false, playhead: Math.floor(s.playhead) }))
}
export const toggle = () => (get().playing ? pause() : play(1))
export function seek(f) {
  const L = seqLen(seqOf(get().project)), was = get().playing, r = get().rate
  set({ playhead: clamp(Math.round(f), 0, Math.max(0, L)) })
  if (was) play(r)
}
export const step = n => { pause(); seek(Math.floor(get().playhead) + n) }
/** J / L: pressing again goes faster. */
export function shuttle(d) {
  const s = get()
  play(s.playing && Math.sign(s.rate) === d ? clamp(s.rate * 2, -8, 8) : d)
}
export const shownFrame = () => shown

// ------------------------------------------------------------ listening to one source
let src, srcGen = 0
export function stopSource() { srcGen++; try { src?.stop() } catch { /* idle */ } src = null; set({ listening: null }) }
export async function listen(m, a, d) {
  pause()
  stopSource()
  const g = srcGen
  ac ||= new AudioContext({ sampleRate: 48000, latencyHint: 'playback' })
  await awake()
  set({ listening: `${m}:${a}` })
  try {
    const b = await ac.decodeAudioData(await fetch(url('source', { m, t: a, d: Math.min(20, d) })).then(r => r.arrayBuffer()))
    if (g !== srcGen) return
    src = ac.createBufferSource()
    src.buffer = b
    src.connect(ac.destination)
    src.onended = () => g === srcGen && set({ listening: null })
    src.start()
  } catch { toast('This sound could not be played.', 'error'); set({ listening: null }) }
}

// ------------------------------------------------------------ voice-over
let rec
export async function startVoiceOver() {
  let stream
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } }) } catch { throw new Error('CUTIQ cannot use the microphone. Allow microphone access in your system settings.') }
  const chunks = [], at = Math.floor(get().playhead)
  rec = new MediaRecorder(stream)
  rec.ondataavailable = e => chunks.push(e.data)
  const done = new Promise(ok => { rec.onstop = () => { stream.getTracks().forEach(t => t.stop()); ok({ at, blob: new Blob(chunks, { type: rec.mimeType }) }) } })
  rec.start(250)
  return { done, stop: () => rec.state !== 'inactive' && rec.stop() }
}
export const levels = () => call('audio.levels', { t: get().playhead / fps() })
