// Prueba e2e del modo incrustado de la pagina clasica (?embed=1).
// Levanta server.py con base aislada en un puerto libre y lo detiene siempre al terminar.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/node_modules/@playwright/test');

const SRV = path.resolve(__dirname, '..', '..');
const PY = process.env.SV_PYTHON || 'C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/SMART_Validation/.venv/Scripts/python.exe';
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

(async () => {
  const port = await libre();
  if (port === 11294) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || os.tmpdir();
  fs.mkdirSync(base0, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_embed_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    for (let i = 0; i < 80; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext();

    // (a) incrustado
    const p = await ctx.newPage();
    await p.goto(base + '/index.html?embed=1', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.SVLegacy && window.SVLegacy.listActions().length > 0, null, { timeout: 20000 }).catch(() => {});
    await esperar(1500);
    ok(await p.locator('.app-header').isHidden(), '(a) .app-header oculto');
    ok(await p.locator('.app-toolbar').isHidden(), '(a) .app-toolbar oculto');
    ok(await p.locator('#splashScreen').isHidden(), '(a) #splashScreen oculto');
    ok(await p.evaluate(() => document.documentElement.classList.contains('sv-embed')), '(a) clase sv-embed en html');
    const acc = await p.evaluate(() => window.SVLegacy ? window.SVLegacy.listActions() : []);
    ok(acc.length >= 60, '(a) listActions >= 60 (hay ' + acc.length + ')');
    ok(new Set(acc.map(a => a.key)).size === acc.length, '(a) keys unicas');
    ok(acc.every(a => a.key && a.menu && typeof a.label === 'string'), '(a) cada accion con key/menu/label');
    ok(['dropSuiteDoc', 'dropSuiteVal', 'dropSuitePlan', 'dropSuiteAdmin'].every(m => acc.some(a => a.menu === m)), '(a) los 4 menus presentes');
    ok(typeof await p.evaluate(() => window.SVLegacy.activeProjectId()) !== 'undefined', '(a) activeProjectId definido');
    // (c)
    ok(await p.evaluate(() => window.SVLegacy.runAction('btnSuiteProyectos')) === true, '(c) runAction devuelve true');
    await p.waitForSelector('#modalProyectos', { state: 'visible', timeout: 8000 }).catch(() => {});
    ok(await p.locator('#modalProyectos').isVisible(), '(c) #modalProyectos visible');
    // (d)
    ok(await p.evaluate(() => window.SVLegacy.runAction('no-existe')) === false, '(d) runAction inexistente = false');
    // (j) runAction sobre un label con input file hace click en el label (abre el selector de archivos)
    const [selector] = await Promise.all([
      p.waitForEvent('filechooser', { timeout: 5000 }).catch(() => null),
      p.evaluate(() => window.SVLegacy.runAction('btnImportarFotos'))
    ]);
    ok(!!selector, '(j) runAction("btnImportarFotos") (label) abre el selector de archivos');
    ok(acc.filter(a => a.key === 'btnImportarFotos').length === 1, '(j) btnImportarFotos aparece una sola vez (sin duplicar label/boton)');
    // aviso al padre: pagina anfitriona abajo
    // (b) sin embed
    const q = await ctx.newPage();
    await q.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await esperar(1500);
    ok(await q.locator('.app-header').isVisible(), '(b) .app-header visible sin embed');
    ok(await q.evaluate(() => window.SVLegacy === undefined), '(b) SVLegacy indefinido sin embed');
    ok(await q.evaluate(() => typeof window.SVNav === 'object' && typeof window.SVNav.toTop === 'function'), '(b) SVNav definido sin embed');

    // (e) iframe en pagina anfitriona del mismo origen
    const h = await ctx.newPage();
    await h.route('**/__host.html', r => r.fulfill({ contentType: 'text/html', body: '<!doctype html><title>host</title><iframe id="f" src="/index.html?embed=1" width="900" height="600"></iframe>' }));
    const mensajes = [];
    await h.exposeFunction('__rec', m => mensajes.push(m));
    await h.addInitScript(() => window.addEventListener('message', e => window.__rec({ origin: e.origin, data: e.data })));
    await h.goto(base + '/__host.html', { waitUntil: 'domcontentloaded' });
    const fr = h.frameLocator('#f');
    await fr.locator('#dropSuiteDoc').waitFor({ state: 'attached', timeout: 20000 });
    await h.waitForFunction(() => { const f = document.getElementById('f').contentWindow; return f.SVLegacy && f.SVLegacy.listActions().length > 0; }, null, { timeout: 20000 });
    await esperar(1500);
    ok(mensajes.some(m => m.data && m.data.sv === 'legacy-ready' && m.origin === base), '(e) legacy-ready recibido en el padre');
    // (k) actividad: iframe -> padre (limitada a 1 cada 5 s) y padre -> iframe (evento que escucha el temporizador clasico)
    const hostBox = await h.locator('#f').boundingBox();
    const antesAct = mensajes.filter(m => m.data && m.data.sv === 'actividad').length;
    for (let i = 0; i < 6; i++) { await h.mouse.move(hostBox.x + 100 + i * 20, hostBox.y + 100 + i * 10); await esperar(50); }
    await esperar(300);
    const nAct = mensajes.filter(m => m.data && m.data.sv === 'actividad').length - antesAct;
    ok(nAct === 1, '(k) 6 movimientos seguidos en el iframe generan 1 solo mensaje "actividad" (hubo ' + nAct + ')');
    ok(mensajes.filter(m => m.data && m.data.sv === 'actividad').every(m => m.origin === base), '(k) el mensaje "actividad" llega con el origin correcto');
    await h.evaluate(() => { const w = document.getElementById('f').contentWindow; w.__mm = 0; w.document.addEventListener('mousemove', () => { w.__mm++; }); });
    await h.evaluate(() => document.getElementById('f').contentWindow.postMessage({ sv: 'actividad' }, location.origin));
    await esperar(200);
    ok(await h.evaluate(() => document.getElementById('f').contentWindow.__mm) === 1, '(k) {sv:"actividad"} del padre dispara un evento mousemove en la clasica');
    // (l) el aviso clasico de inactividad queda oculto en modo embed (el del marco manda)
    ok(await h.evaluate(() => { const w = document.getElementById('f').contentWindow; const t = w.document.createElement('div'); t.id = '_idleWarnToast'; t.style.display = 'block'; w.document.body.appendChild(t); return w.getComputedStyle(t).display; }) === 'none', '(l) #_idleWarnToast oculto en modo embed');
    await h.evaluate(() => document.getElementById('f').contentWindow.SVNav.toTop('/login.html'));
    await h.waitForURL('**/login.html', { timeout: 8000 }).catch(() => {});
    ok(/\/login\.html$/.test(new URL(h.url()).pathname), '(e) SVNav.toTop cambia la URL de la ventana de arriba (' + h.url() + ')');
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    ok(!sigue, 'servidor detenido (puerto ' + port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
