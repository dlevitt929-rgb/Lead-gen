// Desktop shell: starts the local engine, shows the interface, and offers file dialogs. No remote content is ever loaded.
const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require('electron')
const { spawn } = require('child_process')
const crypto = require('crypto'), fs = require('fs'), path = require('path')

const mac = process.platform === 'darwin', win = process.platform === 'win32'
const root = app.isPackaged ? process.resourcesPath : path.join(__dirname, '..', '..')
const engineDir = path.join(root, 'engine')
const uiDir = app.isPackaged ? path.join(process.resourcesPath, 'ui') : path.join(__dirname, '..', 'dist')
const token = crypto.randomBytes(24).toString('hex')
let win_, engine, origin = '', quitting = false, log = ''

// Nothing may leave this computer: switch off Chromium's own update checks and field trials.
for (const s of ['disable-component-update', 'disable-background-networking', 'disable-domain-reliability', 'no-pings']) app.commandLine.appendSwitch(s)
app.commandLine.appendSwitch('disable-features', 'OptimizationHints,MediaRouter,DialMediaRouteProvider')

if (!app.requestSingleInstanceLock()) app.quit()
app.on('second-instance', () => { if (win_) { if (win_.isMinimized()) win_.restore(); win_.focus() } })

/** The private Python environment: next to the program for script installs, in the user's data folder for packaged ones. */
const envDir = () => process.env.CUTIQ_ENV || (app.isPackaged ? path.join(app.getPath('userData'), 'python') : path.join(root, '.venv'))
const python = () => process.env.CUTIQ_PYTHON || path.join(envDir(), win ? 'Scripts/python.exe' : 'bin/python')
const stamp = () => { const q = crypto.createHash('sha256'); q.update(fs.readFileSync(path.join(engineDir, 'requirements.lock'))); return q.digest('hex') }
const ready = () => !!process.env.CUTIQ_PYTHON || (fs.existsSync(python()) && (() => { try { return fs.readFileSync(path.join(envDir(), '.cutiq-ready'), 'utf8') === stamp() } catch { return false } })())

const esc = s => String(s).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
const page = (title, text, detail = '') => 'data:text/html;charset=utf-8,' + encodeURIComponent(`<!doctype html><meta charset=utf-8><title>CUTIQ</title><style>body{background:#0c0e11;color:#e9edf2;font:14px/1.55 system-ui;display:grid;place-content:center;height:100vh;margin:0;gap:8px;max-width:640px;margin:auto}h1{font-size:21px;margin:0}p{color:#a7b0bd;margin:0}pre{color:#7b8694;font-size:12px;white-space:pre-wrap;max-height:220px;overflow:auto;user-select:text}</style><h1>${esc(title)}</h1><p>${esc(text)}</p><pre id=d>${esc(detail)}</pre>`)
const show = (...a) => win_?.loadURL(page(...a))

/** First start of the packaged app: uv (bundled) fetches Python and the engine's libraries once. */
async function prepare() {
  const uv = path.join(root, 'bin', win ? 'uv.exe' : 'uv')
  if (!fs.existsSync(uv)) throw new Error(app.isPackaged ? 'The installer is incomplete: uv is missing. Please reinstall CUTIQ.' : 'The video engine is missing or needs an update. Open the Install CUTIQ file in the CUTIQ folder.')
  const dir = envDir(), env = { ...process.env, UV_PYTHON_INSTALL_DIR: path.join(app.getPath('userData'), 'python-runtime'), UV_CACHE_DIR: path.join(app.getPath('userData'), 'uv-cache'), ...(mac ? { MACOSX_DEPLOYMENT_TARGET: '15.0' } : {}) }
  await show('Setting up CUTIQ', 'Downloading the video engine (about 450 MB). This happens once and needs internet. After this, CUTIQ works offline.')
  const run = args => new Promise((ok, no) => {
    const p = spawn(uv, args, { env, windowsHide: true })
    let out = ''
    const add = d => { out = (out + d).slice(-4000); const l = String(d).trim().split('\n').pop(); win_?.webContents.executeJavaScript(`{const d=document.getElementById('d');if(d)d.textContent=${JSON.stringify(l)}}`).catch(() => {}) }
    p.stdout.on('data', add); p.stderr.on('data', add)
    p.on('error', no); p.on('exit', c => (c ? no(new Error(out)) : ok()))
  })
  fs.rmSync(path.join(dir, '.cutiq-ready'), { force: true })
  await run(['venv', '--clear', '--python', '3.12', dir])
  await run(['pip', 'install', '--python', python(), '--require-hashes', '--only-binary', ':all:', '-r', path.join(engineDir, 'requirements.lock')])
  fs.writeFileSync(path.join(dir, '.cutiq-ready'), stamp())
  fs.rmSync(env.UV_CACHE_DIR, { recursive: true, force: true }) // only the download cache made by the lines above
}

function startEngine() {
  return new Promise((ok, no) => {
    log = ''
    engine = spawn(python(), ['-m', 'cutiq_engine', '--ui', uiDir, '--parent', String(process.pid)], { cwd: engineDir, windowsHide: true, env: { ...process.env, CUTIQ_TOKEN: token, PYTHONUNBUFFERED: '1', PYTHONUTF8: '1', ...(app.isPackaged ? { PYTHONDONTWRITEBYTECODE: '1' } : {}) } })
    let out = ''
    engine.stdout.on('data', d => { out += d; const m = /CUTIQ_READY (\d+)/.exec(out); if (m) { origin = `http://127.0.0.1:${m[1]}`; ok() } })
    engine.stderr.on('data', d => { log = (log + d).slice(-8000) })
    engine.on('error', no)
    engine.on('exit', code => { no(new Error(log || `The engine stopped with code ${code}.`)); if (!quitting && origin) crashed() })
  })
}
let restarts = []
async function crashed() { // the engine autosaves, so restarting it loses at most a few seconds
  origin = ''
  restarts = restarts.filter(t => Date.now() - t < 120000)
  if (restarts.push(Date.now()) > 3) return show('The video engine keeps stopping', 'Your project is saved. Restart CUTIQ. If this happens again, see the troubleshooting guide.', log)
  try {
    await startEngine()
    const lost = (await api('boot')).crashed?.project
    if (lost) await api('project.open', { id: lost }).catch(() => {})
    win_?.webContents.once('did-finish-load', () => lost && setTimeout(() => win_?.webContents.send('page', 'editor'), 700))
    load()
  } catch (e) { show('The video engine could not restart', 'Your project is saved.', e.message) }
}
const api = async (name, args = {}) => { const j = await (await fetch(`${origin}/api/${name}`, { method: 'POST', headers: { 'X-Cutiq': token, 'Content-Type': 'application/json' }, body: JSON.stringify(args) })).json(); if (j.error) throw new Error(j.error); return j.ok }
const load = () => win_?.loadURL(`${origin}/#k=${token}`)

function menu() {
  const send = p => () => win_?.webContents.send('page', p)
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [{ role: 'appMenu' }] : []),
    { label: 'File', submenu: [{ label: 'Home', click: send('home') }, { label: 'Settings', click: send('settings') }, { type: 'separator' }, mac ? { role: 'close' } : { role: 'quit' }] },
    { label: 'Edit', submenu: [{ role: 'cut', registerAccelerator: false }, { role: 'copy', registerAccelerator: false }, { role: 'paste', registerAccelerator: false }] },
    { label: 'View', submenu: [{ role: 'resetZoom' }, { role: 'zoomIn', accelerator: 'CmdOrCtrl+Plus' }, { role: 'zoomOut' }, { type: 'separator' }, { role: 'togglefullscreen' }, { role: 'toggleDevTools' }] },
  ]))
}

const MEDIA = ['mp4', 'mov', 'm4v', 'mkv', 'avi', 'webm', 'mts', 'm2ts', 'mxf', '3gp', 'mpg', 'mpeg', 'wmv', 'flv', 'ogv', 'gif', 'mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'opus', 'aif', 'aiff', 'wma', 'jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp', 'heic', 'heif', 'avif']
const trusted = e => origin && e.senderFrame && new URL(e.senderFrame.url).origin === origin
const handle = (name, f) => ipcMain.handle(name, (e, ...a) => { if (!trusted(e)) throw new Error('Not allowed'); return f(...a) })
handle('pick', async (o = {}) => {
  const r = await dialog.showOpenDialog(win_, { properties: o.folder ? ['openDirectory', ...(o.media ? ['multiSelections'] : ['createDirectory'])] : ['openFile', ...(o.media ? ['multiSelections'] : [])], filters: o.folder ? undefined : o.ext ? [{ name: 'Files', extensions: o.ext.map(String) }] : [{ name: 'Video, photos and sound', extensions: MEDIA }, { name: 'All files', extensions: ['*'] }] })
  return r.canceled ? [] : r.filePaths
})
handle('reveal', p => { if (typeof p === 'string' && path.isAbsolute(p) && fs.existsSync(p)) shell.showItemInFolder(path.normalize(p)) })
handle('open', p => { if (typeof p === 'string' && path.isAbsolute(p) && fs.existsSync(p) && fs.statSync(p).isDirectory()) shell.openPath(path.normalize(p)) }) // folders only, never programs

app.whenReady().then(async () => {
  menu()
  const ses = session.defaultSession
  ses.setSpellCheckerEnabled(false) // its dictionaries would be fetched from the internet
  ses.setSpellCheckerDictionaryDownloadURL('file:///none/')
  ses.webRequest.onBeforeRequest((d, cb) => cb({ cancel: /^(https?|wss?):/.test(d.url) && !(origin && d.url.replace(/^ws/, 'http').startsWith(origin + '/')) }))
  session.defaultSession.setPermissionRequestHandler((wc, perm, cb, d) => cb(!!origin && (d.requestingUrl || '').startsWith(origin) && (perm === 'fullscreen' || perm === 'clipboard-sanitized-write' || (perm === 'media' && !(d.mediaTypes || []).includes('video')))))
  win_ = new BrowserWindow({ width: 1480, height: 940, minWidth: 1000, minHeight: 640, backgroundColor: '#0c0e11', title: 'CUTIQ', icon: path.join(__dirname, 'icon.png'), webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false } })
  win_.on('closed', () => { win_ = null })
  const wc = win_.webContents
  wc.setWindowOpenHandler(() => ({ action: 'deny' }))
  wc.on('will-navigate', (e, u) => { if (!origin || !u.startsWith(origin + '/')) e.preventDefault() })
  show('Starting CUTIQ', '')
  try {
    if (!ready()) await prepare()
    await startEngine()
    load()
  } catch (e) { show('CUTIQ could not start', 'See TROUBLESHOOTING.md, or run the installer again.', e.message) }
})
app.on('window-all-closed', () => app.quit())
app.on('before-quit', e => { // let the engine save and stop by itself
  if (quitting || !engine || engine.exitCode !== null) return
  quitting = true
  e.preventDefault()
  const end = () => app.exit(0)
  engine.once('exit', end)
  setTimeout(() => { engine.kill(); end() }, 8000)
  api('quit').catch(() => engine.kill())
})
