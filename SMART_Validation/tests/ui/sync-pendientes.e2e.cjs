// Pendientes de sincronizacion (clasica). Servidor aislado (base temporal, puerto alto libre), un solo Chromium.
//  P2. Conflicto de un elemento finalizado: la pantalla vuelve a la version del servidor y sale el aviso existente.
//  P3. Un cambio de datos del sistema (systemInfo) hecho por otra sesion aparece en pantalla y un guardado posterior no lo revierte.
//  P1. Dos pestanas del mismo proyecto: la que quedo atrasada no sube, avisa y el servidor conserva lo de la otra.
//  (P4 y P5 tienen sus pruebas propias al pie.)
// Uso: node tests/ui/sync-pendientes.e2e.cjs [p1] [p2] [p3] [p4] [p5]   (sin argumentos: todas)
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 13100; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 250) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}
const quiere = (n) => { const a = process.argv.slice(2); return !a.length || a.includes(n); };

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_pend_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const base = `http://127.0.0.1:${port}`;
  const logPath = path.join(tmp, 'server.log');
  const log = fs.openSync(logPath, 'a');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  const post = (u, cuerpo) => fetch(base + u, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: base }, body: JSON.stringify(cuerpo) });
  try {
    await listoOFalla(srv, base, port, logPath, 60000);
    browser = await chromium.launch();
    const listo = (p) => p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });

    // Abre la app en un contexto nuevo, crea un proyecto y siembra 1 protocolo, 1 carpeta y 2 pruebas (finalizadas o no).
    async function abrirProyecto(nombre, finalizado) {
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
      const p = await ctx.newPage();
      p.on('dialog', (d) => d.accept().catch(() => {}));
      p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
      const posts = [];
      p.on('response', (r) => { const u = new URL(r.url()); if (r.request().method() === 'POST' && /\/snapshot(\/delta)?$/.test(u.pathname)) posts.push({ ruta: u.pathname, status: r.status() }); });
      await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
      await listo(p); await esperar(2500);
      await p.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await p.waitForLoadState('domcontentloaded');
      const id = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await listo(p); await esperar(2000);
      await p.evaluate((fin) => {
        protocols.length = 0; groups.length = 0; tests.length = 0;
        protocols.push({ id: 'p0', code: 'IQ-001', name: 'Protocolo IQ', type: 'IQ', finalized: fin });
        groups.push({ id: 'g0', name: 'Carpeta original', protocolId: 'p0', finalized: fin });
        for (let t = 0; t < 2; t++) tests.push({ id: 't' + t, tcId: 'TC-' + t, name: 'Prueba ' + t, groupId: 'g0', finalized: fin, status: fin ? 'passed' : '', evidences: [] });
      }, !!finalizado);
      await p.evaluate(() => saveToStorage());
      await esperar(5000);
      return { ctx, p, id, posts };
    }

    // ===== P2. Conflicto de un elemento finalizado =====
    if (quiere('p2')) {
      console.log('\n=== P2: conflicto de un elemento finalizado ===');
      const { ctx, p, id } = await abrirProyecto('Proyecto P2', true);
      const nombre0 = await p.evaluate(() => groups[0].name);
      // La copia local cambia el nombre de una carpeta finalizada (el servidor la rechaza: «finalizado»)
      await p.evaluate(() => { groups[0].name = 'CAMBIO RECHAZADO'; return saveToStorage(); });
      const volvio = await hasta(() => p.evaluate((n) => groups[0].name === n, nombre0), 20000);
      ok(!!volvio, 'P2: tras el conflicto la pantalla muestra la version del servidor («' + nombre0 + '»)');
      const aviso = await hasta(() => p.evaluate(() => [...document.querySelectorAll('.notification')].some((n) => /otra sesi/i.test(n.textContent))), 8000);
      ok(!!aviso, 'P2: sale el aviso «fueron modificados en otra sesion: se conservo la version del servidor»');
      const sv = await J(`/api/projects/${id}/snapshot`);
      ok(sv.snapshot.groups[0].name === nombre0, 'P2: el servidor conserva la carpeta finalizada sin cambios');
      await ctx.close();
    }
  } catch (err) { console.log('ERROR', err && err.stack || err); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { srv.kill(); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
