// Checks the installed or packaged desktop app: node tests/shell.cjs EXECUTABLE [APP_FOLDER]
const { _electron } = require('playwright'), fs = require('fs'), os = require('os'), path = require('path')
const [exe, appDir] = process.argv.slice(2), VIDEO = path.join(process.env.CUTIQ_TEST_CACHE, 'footage', 'good.mp4')
const say = (t, x = '') => console.log('  ok  ', t, x)
;(async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'cutiq-shell-')), extra = process.platform === 'linux' ? ['--no-sandbox'] : []
  const app = globalThis.app = await _electron.launch({ executablePath: exe, args: [...extra, `--user-data-dir=${path.join(d, 'ud')}`, ...(appDir ? [path.resolve(appDir)] : [])], env: { ...process.env, CUTIQ_DATA: path.join(d, 'data') }, timeout: 60000 })
  const p = await app.firstWindow(), errors = []
  p.on('pageerror', e => errors.push(e.message))
  try { await p.waitForSelector('text=Welcome to CUTIQ', { timeout: 400000 }) } catch (e) { throw new Error('The app did not start: ' + await p.evaluate(() => document.body.innerText)) }
  say('starts and shows the first-launch guide')
  if (await p.evaluate(() => typeof require !== 'undefined' || typeof process !== 'undefined')) throw new Error('The page can reach Node')
  await app.evaluate(({ dialog }, f) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [f] }) }, VIDEO)
  await p.click('text=Continue'); await p.click('text=Not now'); await p.click('text=/^Download \\d+ MB/'); await p.click('text=Start editing', { timeout: 120000 }); say('downloads the basic models')
  await p.click('.nav button[aria-label="New project"]'); await p.click('text=Create project')
  await p.click('.left >> text=Import >> nth=0'); await p.waitForSelector('.mi:has-text("good.mp4")', { timeout: 30000 }); say('imports a video through the system file dialog')
  await p.dblclick('.mi:has-text("good.mp4")'); await p.waitForSelector('.clip')
  await p.waitForFunction(() => { const c = document.querySelector('.screen canvas'), q = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < q.length; i += 400) n += q[i] > 60; return n > 100 }, null, { timeout: 20000 }); say('shows the picture')
  if (process.env.CUTIQ_SHOTS) await p.screenshot({ path: path.join(process.env.CUTIQ_SHOTS, `shell-${process.platform}.png`) })
  await p.waitForTimeout(6500) // one autosave
  const old = await p.evaluate(() => { fetch('/api/quit', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Cutiq': sessionStorage.k || '' }, body: '{}' }).catch(() => {}); return location.origin })
  await p.waitForFunction(o => location.origin.startsWith('http') && location.origin !== o, old, { timeout: 60000 }).catch(() => { throw new Error('The engine was not restarted') })
  await p.waitForSelector('.nav', { timeout: 30000 }); say('restarts the engine when it stops')
  const port = await p.evaluate(() => location.origin)
  if (await p.evaluate(() => fetch('https://example.com', { mode: 'no-cors' }).then(() => true, () => false))) throw new Error('The window can reach the internet'); say('the window cannot reach the internet')
  await app.close(); await new Promise(r => setTimeout(r, 3000))
  if (await fetch(port).then(() => true, () => false)) throw new Error('The engine kept running'); say('closing the window stops the engine')
  if (errors.length) throw new Error(errors.join('\n'))
  fs.rmSync(d, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 })
  process.exit(0)
})().catch(async e => { await globalThis.app?.close().catch(() => {}); console.log('  FAIL ', e.message.slice(0, 3000)); process.exit(1) })
