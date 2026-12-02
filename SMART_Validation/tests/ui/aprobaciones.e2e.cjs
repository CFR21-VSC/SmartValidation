// Prueba e2e de la carga diferida del estado de aprobacion en Proyectos: concurrencia maxima 4, la tabla no espera a Firmas,
// se cancelan los pedidos pendientes al salir de la pantalla y Firmas caido no rompe la tabla.
// Servidor real en puerto libre con base aislada + Firmas simulado (servidor HTTP minimo dentro de esta prueba).
const { spawn, execFileSync } = require('child_process');
const http = require('http');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/node_modules/@playwright/test');

const SRV = path.resolve(__dirname, '..', '..');
const PY = process.env.SV_PYTHON || 'C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/SMART_Validation/.venv/Scripts/python.exe';
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const sellado = (t) => ({ doc_type: t, status: 'locked', locked: true, review_closed: true, approval_round: 'sealed', sealed_at: '2026-12-02T15:04:05+00:00', json_hash: 'a'.repeat(64), signers_total: 2, signers_signed: 2 });

(async () => {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || os.tmpdir();
  fs.mkdirSync(base0, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_aprob_'));
  const CLAVE = 'clave-puente-' + Math.random().toString(16).slice(2);
  let modoFirmas = 'ok';
  const firmasSrv = http.createServer((req, res) => {
    if (req.headers['x-bridge-key'] !== CLAVE || !/^\/bridge\/projects\/[^/]+\/documents-status$/.test(req.url)) { res.writeHead(401); return res.end('{}'); }
    if (modoFirmas === 'caido') { res.writeHead(503, { 'Content-Type': 'application/json' }); return res.end('{}'); }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, documents: [sellado('HLRA')] }));
  });
  await new Promise((r) => firmasSrv.listen(0, '127.0.0.1', r));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp, DATABASE_URL: '',
    FIRMAS_BASE_URL: 'http://127.0.0.1:' + firmasSrv.address().port, BRIDGE_API_KEY: CLAVE, FIRMA_STATUS_TTL_S: '1', FIRMA_STATUS_TTL_FALLO_S: '1',
    RESEND_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    for (let i = 0; i < 80; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado arriba en ' + port);
    for (let i = 1; i <= 7; i++) {
      const r = await (await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Proyecto ' + i }) })).json();
      if (!r.ok) throw new Error('no se pudo crear el proyecto ' + i);
      const d = await fetch(base + '/api/projects/' + r.id + '/documents/HLRA', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: 'draft', content: { type: 'HLRA' } }) });
      if (!d.ok) throw new Error('PUT HLRA ' + d.status);
    }
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });

    // Mide, desde el navegador, cuantos pedidos a firma-status hay en vuelo a la vez (cada uno se demora en la ruta).
    const medir = async (page, demoraMs) => {
      const m = { iniciados: 0, enVuelo: 0, max: 0 };
      await page.route('**/firma-status', async (route) => {
        m.iniciados++; m.enVuelo++; m.max = Math.max(m.max, m.enVuelo);
        try {
          await esperar(demoraMs);
          const resp = await route.fetch();
          await route.fulfill({ response: resp });
        } catch (_) { /* pedido cancelado por la pagina */ } finally { m.enVuelo--; }
      });
      return m;
    };

    // (1) concurrencia maxima 4 y la tabla no espera a Firmas
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    const m1 = await medir(p, 400);
    await p.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(await p.locator('table.sv-tabla tbody tr').count() === 7, '(1) la tabla lista 7 proyectos');
    ok(m1.enVuelo > 0, '(1) la tabla ya esta pintada mientras los pedidos a Firmas siguen en vuelo (' + m1.enVuelo + ')');
    ok(!/aprobados/.test(await p.locator('table.sv-tabla').innerText()), '(1) antes de que Firmas responda no se afirma ninguna aprobacion');
    ok((await p.locator('.sv-etapas__texto').first().innerText()).trim() === '1 documento generado', '(1) mientras tanto: "1 documento generado"');
    await p.fill('input[type=search]', 'Proyecto 3');
    ok(await p.locator('table.sv-tabla tbody tr').count() === 1, '(1) la tabla es usable (filtro) sin esperar a Firmas');
    await p.fill('input[type=search]', '');
    await p.waitForFunction(() => document.querySelectorAll('.sv-etapas__texto').length === 7 && [...document.querySelectorAll('.sv-etapas__texto')].every(e => e.innerText.trim() === '1 de 1 documentos aprobados'), null, { timeout: 15000 });
    ok(true, '(1) las 7 filas terminan con "1 de 1 documentos aprobados"');
    ok(m1.iniciados === 7, '(1) un pedido por proyecto (' + m1.iniciados + ')');
    ok(m1.max === 4, '(1) concurrencia maxima 4 (medido: ' + m1.max + ')');
    ok(errores.length === 0, '(1) sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));

    // (2) cancelar al salir de la pantalla: los pedidos que faltaban no se hacen
    await esperar(1200);   // vence el cache
    const q = await ctx.newPage();
    const m2 = await medir(q, 1500);
    await q.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await q.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    await q.waitForFunction(() => true);
    const ini = Date.now();
    while (m2.iniciados < 4 && Date.now() - ini < 5000) await esperar(50);
    ok(m2.iniciados === 4, '(2) arrancan 4 pedidos y los demas esperan (' + m2.iniciados + ')');
    await q.evaluate(() => { location.hash = '#admin/usuarios'; });
    await q.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').innerText !== 'Proyectos', null, { timeout: 8000 });
    await esperar(3500);
    ok(m2.iniciados === 4, '(2) al salir de Proyectos no se piden los 3 restantes (iniciados: ' + m2.iniciados + ')');

    // (3) Firmas caido: la tabla sigue y dice "Sin dato de Firmas" en cada fila
    modoFirmas = 'caido';
    await esperar(1200);
    const c = await ctx.newPage();
    await c.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await c.waitForFunction(() => document.querySelectorAll('.sv-etapas__sin-dato').length === 7, null, { timeout: 15000 });
    ok(await c.locator('table.sv-tabla tbody tr').count() === 7, '(3) con Firmas caido la tabla sigue con sus 7 filas');
    ok(!/aprobados/.test(await c.locator('table.sv-tabla').innerText()), '(3) con Firmas caido no se muestra "aprobados"');
    ok((await c.locator('.sv-etapas__sin-dato').first().innerText()).trim() === 'Sin dato de Firmas', '(3) "Sin dato de Firmas" en cada fila');
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { firmasSrv.close(); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    ok(!sigue, 'servidor detenido (puerto ' + port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
