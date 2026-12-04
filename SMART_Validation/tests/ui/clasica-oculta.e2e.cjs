// La pagina clasica no consulta al servidor mientras no esta a la vista (diagnostico 03, H-7 / parte de actualizacion
// automatica): con la pestana en segundo plano, o con la clasica oculta dentro del marco (iframe sin mostrar), los
// sondeos periodicos (/rev, ejecuciones, sesion) y el autoguardado ciego se pausan; al volver a mostrarla sale una
// consulta enseguida. Con la clasica visible las frecuencias no cambian (cada 5 s ejecuciones, cada 15 s /rev).
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12930; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 300) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

// Pedidos de sondeo (periodicos) que interesan: no cuentan las subidas por una accion del usuario.
const tipo = (r) => {
  const u = new URL(r.url()).pathname;
  if (/\/api\/projects\/[^/]+\/rev$/.test(u)) return 'rev';
  if (/\/api\/projects\/[^/]+\/executions$/.test(u) && r.method() === 'GET') return 'ejecuciones';
  if (u === '/auth/session' && r.method() === 'GET') return 'sesion';
  if (/\/api\/projects\/[^/]+\/snapshot(\/delta)?$/.test(u) && r.method() === 'POST') return 'guardado';
  return null;
};
const cuenta = (lista) => lista.reduce((a, t) => { a[t] = (a[t] || 0) + 1; return a; }, {});

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_ocu_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });

    // Siembra: un proyecto con una prueba (sin pruebas el sondeo de ejecuciones ni sale).
    const sem = await ctx.newPage();
    await sem.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await sem.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de estabilidad' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado (' + PID + ')');
    await sem.evaluate(async () => {
      protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      groups.push({ id: 'g1', name: 'Carpeta', protocolId: 'p1', finalized: false });
      tests.push({ id: 't1', tcId: 'TC-001', name: 'Prueba de ejemplo', groupId: 'g1', finalized: false, evidences: [] });
      await saveToStorage();
    });
    await esperar(2000);
    await sem.close();

    // ---- Escenario 1: la clasica dentro del marco (iframe) que se oculta y se vuelve a mostrar ----
    const pag = await ctx.newPage();
    await pag.route('**/__marco.html', r => r.fulfill({ status: 200, contentType: 'text/html', body:
      '<!doctype html><html><body style="margin:0"><iframe id="f" src="/index.html?embed=1" style="width:1200px;height:760px;border:0"></iframe></body></html>' }));
    const pedidos = [];
    ctx.on('request', r => { const t = tipo(r); if (t) pedidos.push({ t, ms: Date.now() }); });
    await pag.goto(base + '/__marco.html', { waitUntil: 'domcontentloaded' });
    await hasta(() => pag.evaluate(() => { const w = document.getElementById('f').contentWindow; return w && w.SVLegacy && w.ValidationSuite && w.ValidationSuite.projects && w.ValidationSuite.projects.getActiveId(); }), 40000);
    await esperar(4000);

    // 1a. Visible: las frecuencias no cambian (ejecuciones cada 5 s, /rev cada 15 s).
    const d0 = pedidos.length; const t0 = Date.now();
    await esperar(32000);
    const vis = cuenta(pedidos.slice(d0).map(p => p.t));
    ok((vis.ejecuciones || 0) >= 5 && (vis.ejecuciones || 0) <= 8, 'visible: ejecuciones cada ~5 s (' + (vis.ejecuciones || 0) + ' pedidos en 32 s)');
    ok((vis.rev || 0) >= 2 && (vis.rev || 0) <= 3, 'visible: un solo /rev por ciclo de 15 s, no dos (' + (vis.rev || 0) + ' en 32 s)');

    // 1b. Oculta: durante 20 s no sale ningun pedido de sondeo.
    await pag.evaluate(() => { document.getElementById('f').style.display = 'none'; });
    await esperar(2500);
    const o0 = pedidos.length;
    await esperar(20000);
    const oculto = cuenta(pedidos.slice(o0).map(p => p.t));
    ok(Object.keys(oculto).length === 0, 'oculta (iframe sin mostrar): 0 pedidos de sondeo en 20 s ' + JSON.stringify(oculto));

    // 1c. Al mostrarla, sale una consulta enseguida (sin esperar al proximo ciclo).
    const m0 = pedidos.length; const tm = Date.now();
    await pag.evaluate(() => { document.getElementById('f').style.display = 'block'; });
    const volvio = await hasta(() => pedidos.slice(m0).some(p => p.t === 'rev') && pedidos.slice(m0).some(p => p.t === 'ejecuciones'), 3000, 100);
    ok(!!volvio, 'al mostrarla vuelven /rev y ejecuciones en seguida (' + (Date.now() - tm) + ' ms)');
    await pag.close();

    // ---- Escenario 2: pestana en segundo plano (visibilityState = hidden) ----
    const pest = await ctx.newPage();
    await pest.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await pest.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId(), null, { timeout: 40000 });
    await esperar(4000);
    await pest.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => window.__vis || 'visible' });
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => (window.__vis || 'visible') === 'hidden' });
      window.__vis = 'hidden'; document.dispatchEvent(new Event('visibilitychange'));
    });
    await esperar(2500);
    const p0 = pedidos.length;
    await esperar(20000);
    const seg = cuenta(pedidos.slice(p0).map(p => p.t));
    ok(Object.keys(seg).length === 0, 'pestana en segundo plano: 0 pedidos de sondeo en 20 s ' + JSON.stringify(seg));
    const q0 = pedidos.length; const tq = Date.now();
    await pest.evaluate(() => { window.__vis = 'visible'; document.dispatchEvent(new Event('visibilitychange')); });
    const volvio2 = await hasta(() => pedidos.slice(q0).some(p => p.t === 'rev') && pedidos.slice(q0).some(p => p.t === 'ejecuciones'), 3000, 100);
    ok(!!volvio2, 'al volver a la pestana salen /rev y ejecuciones en seguida (' + (Date.now() - tq) + ' ms)');
    await pest.close();
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { require('child_process').execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
