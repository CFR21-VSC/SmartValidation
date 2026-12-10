// Un cambio local de una prueba FINALIZADA que el servidor rechaza (409 «finalizado») no se reintenta para siempre:
// un solo pedido rechazado, el contador de «cambios sin enviar» se limpia, un aviso, la copia local pasa a ser la del servidor,
// lo escrito queda guardado aparte y no salen mas pedidos. Ademas, abrir/guardar una prueba finalizada no manda nada.
// Servidor aislado (base temporal, puerto alto libre), un solo Chromium. Datos inventados.
// Uso: node tests/ui/ejecucion-finalizada.e2e.cjs
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 13200; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 250) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_finej_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const base = `http://127.0.0.1:${port}`;
  const logPath = path.join(tmp, 'server.log');
  const log = fs.openSync(logPath, 'a');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  let browser;
  const post = (u, cuerpo) => fetch(base + u, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: base }, body: JSON.stringify(cuerpo) });
  try {
    await listoOFalla(srv, base, port, logPath, 60000);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const p = await ctx.newPage();
    p.on('dialog', (d) => d.accept().catch(() => {}));
    p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
    const posts = [];
    p.on('response', (r) => { const u = new URL(r.url()); if (r.request().method() === 'POST' && /\/executions\/[^/]+$/.test(u.pathname)) posts.push({ ruta: u.pathname, status: r.status() }); });
    const listo = () => p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await listo(); await esperar(2500);
    await p.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Proyecto finalizado' }).catch(() => {}));
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    const id = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await listo(); await esperar(2000);
    await p.evaluate(() => {
      protocols.length = 0; groups.length = 0; tests.length = 0;
      protocols.push({ id: 'p0', code: 'IQ-001', name: 'Protocolo IQ', type: 'IQ', finalized: true });
      groups.push({ id: 'g0', name: 'Carpeta', protocolId: 'p0', finalized: true });
      for (let t = 0; t < 2; t++) tests.push({ id: 't' + t, tcId: 'TC-' + t, name: 'Prueba ' + t, groupId: 'g0', finalized: true, resultado: 'passed', conclusion: 'del servidor', evidences: [] });
    });
    await p.evaluate(() => saveToStorage());
    await esperar(5000);
    // El servidor tiene la ejecucion finalizada de t0 (la finalizacion se registra por el camino normal)
    const fila = { status: 'passed', notes: 'del servidor', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const r0 = await post(`/api/projects/${id}/executions/t0`, fila);
    ok(r0.status === 200, 'preparacion: el servidor registra la ejecucion finalizada (' + r0.status + ')');

    // 1) Abrir / guardar una prueba finalizada no manda nada
    posts.length = 0;
    await p.evaluate(() => { activeTestId = 't1'; return saveToStorage(); });
    await esperar(3000);
    ok(posts.length === 0, 'una prueba finalizada abierta en pantalla no genera pedidos al guardar (' + posts.length + ')');

    // 2) Un cambio pendiente de una prueba finalizada: un solo pedido rechazado, y se resuelve
    posts.length = 0;
    await p.evaluate((i) => {
      tests[0].conclusion = 'MI CAMBIO LOCAL';
      const cuerpo = JSON.stringify({ status: 'passed', notes: 'MI CAMBIO LOCAL', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) });
      _enqueuePendingSync('execution', 'execution:' + i + ':t0', { projId: i, testId: 't0', body: cuerpo });
      return new Promise((r) => setTimeout(r, 500));
    }, id);
    const insignia = () => p.evaluate(() => { const e = document.getElementById('_pendingSyncIndicator'); return e ? e.textContent : ''; });
    ok(/1 cambio\(s\) sin enviar/.test(await insignia()), 'preparacion: la insignia cuenta 1 cambio sin enviar');
    await p.evaluate(() => _flushPendingSyncQueue(true));
    const aviso = await hasta(() => p.evaluate(() => [...document.querySelectorAll('.notification')].map((n) => n.textContent).find((t) => /no se pudo enviar porque la prueba est/.test(t) || /no se pudieron enviar/.test(t)) || ''), 8000);
    ok(!!aviso && /finalizada/.test(aviso) && /guardado en este navegador/.test(aviso), 'sale el aviso en palabras simples: «' + (aviso || '').slice(0, 120) + '»');
    ok(posts.length === 1 && posts[0].status === 409, 'exactamente un pedido, rechazado con 409 (' + JSON.stringify(posts) + ')');
    const cola = await p.evaluate(() => _pendingSyncAll().then((a) => a.filter((i) => i.kind === 'execution').length));
    ok(cola === 0, 'el cambio salio de la cola de reintentos');
    ok(!(await insignia()) || /Todo enviado/.test(await insignia()), 'la insignia ya no cuenta ese cambio («' + (await insignia()) + '»)');
    const local = await p.evaluate(() => ({ c: tests[0].conclusion, r: tests[0].resultado, f: tests[0].finalized }));
    ok(local.c === 'del servidor' && local.r === 'passed' && local.f === true, 'la copia local es la del servidor');
    const guardado = await p.evaluate((i) => localStorage.getItem('_ejecucionesRechazadas_' + i), id);
    ok(!!guardado && /MI CAMBIO LOCAL/.test(guardado), 'lo que habia escrito queda guardado en este navegador');
    ok((await p.evaluate(() => [...document.querySelectorAll('.notification')].filter((n) => /no se pudo enviar|no se pudieron enviar/.test(n.textContent)).length)) === 1, 'un solo aviso');

    // 3) Mas de lo que dura el reintento (20 s): no salen mas pedidos
    await esperar(26000);
    ok(posts.length === 1, 'pasado el intervalo de reintento no salieron mas pedidos (' + posts.length + ')');
    await ctx.close();
  } catch (err) { console.log('ERROR', err && err.stack || err); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { srv.kill(); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
