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

    // ===== P5. Cola de reintentos y avisos segun la respuesta del servidor =====
    if (quiere('p5')) {
      console.log('\n=== P5: cola de reintentos segun la respuesta del servidor ===');
      const { ctx, p, id } = await abrirProyecto('Proyecto P5', false);
      let modo = null;   // {status, cuerpo}
      await p.route(/\/api\/projects\/[^/]+\/snapshot(?:\/delta)?$/, (ruta) => {
        if (ruta.request().method() !== 'POST' || !modo) return ruta.continue();
        return ruta.fulfill({ status: modo.status, contentType: 'application/json', body: JSON.stringify(modo.cuerpo) });
      });
      const avisos = (re) => p.evaluate((s) => [...document.querySelectorAll('.notification')].filter((n) => new RegExp(s, 'i').test(n.textContent)).length, re);
      const cola = () => p.evaluate(() => _pendingSyncAll().then((a) => a.filter((i) => i.kind === 'snapshot').map((i) => ({ attempts: i.attempts || 0, nextAt: i.nextAt || 0 }))));
      const encolar = () => p.evaluate((i) => { _enqueuePendingSync('snapshot', 'snapshot:' + i, { projectId: i, snapshot: JSON.parse(localStorage.getItem('vscTestsData_v3')), projectName: 'P5', baseRev: window.VS.Storage.getBaseRev(i) }); return new Promise((r) => setTimeout(r, 400)); }, id);
      const vaciar = (rapido) => p.evaluate((r) => _flushPendingSyncQueue(r), !!rapido);

      // 400 por diferencias (sin cola): avisa una sola vez con el motivo del servidor
      modo = { status: 400, cuerpo: { ok: false, error: 'MOTIVO-DE-PRUEBA' } };
      await p.evaluate(() => { tests[0].name = 'cambio 1'; return saveToStorage(); }); await esperar(2500);
      await p.evaluate(() => { tests[0].name = 'cambio 2'; return saveToStorage(); }); await esperar(2500);
      ok((await avisos('no aceptó el guardado: MOTIVO-DE-PRUEBA')) === 1, 'P5: el guardado por diferencias rechazado (400) avisa UNA vez con el motivo del servidor');
      // 400 en la cola: sale de la cola y avisa
      modo = { status: 413, cuerpo: { ok: false, error: 'DEMASIADO-GRANDE' } };
      await encolar(); ok((await cola()).length === 1, 'P5: (preparacion) hay un guardado en la cola');
      await vaciar(true); await esperar(500);
      ok((await cola()).length === 0, 'P5: 413 saca el guardado de la cola (reintentar no sirve)');
      ok((await avisos('DEMASIADO-GRANDE')) === 1, 'P5: 413 avisa con el motivo del servidor');
      // 403: se conserva y avisa que hay que iniciar sesion
      modo = { status: 403, cuerpo: { ok: false, error: 'sin permiso' } };
      await encolar(); await vaciar(true); await esperar(500); await vaciar(true); await esperar(500);
      ok((await cola()).length === 1, 'P5: 403 conserva el guardado en la cola');
      ok((await avisos('no autoriz')) === 1, 'P5: 403 avisa UNA vez que hay que iniciar sesion de nuevo');
      // 500: se conserva con espera creciente (tope 5 min) y no se reintenta antes de tiempo
      modo = { status: 500, cuerpo: { ok: false, error: 'fallo' } };
      await vaciar(true); await esperar(500);
      const c1 = (await cola())[0];
      ok(c1 && c1.nextAt > Date.now(), 'P5: 5xx deja el guardado en la cola con una espera para el proximo intento');
      await vaciar(false); await esperar(300);
      const c2 = (await cola())[0];
      ok(c2 && c2.attempts === c1.attempts, 'P5: dentro de la espera no se reintenta');
      for (let k = 0; k < 6; k++) { await vaciar(true); await esperar(200); }
      const c3 = (await cola())[0];
      ok(c3 && c3.attempts > c1.attempts && c3.nextAt - Date.now() <= 5 * 60 * 1000 + 2000, 'P5: la espera crece con los intentos y no pasa de 5 minutos');
      // vuelve el servidor: se envia
      modo = null;
      await vaciar(true); await esperar(1500);
      ok((await cola()).length === 0, 'P5: al volver el servidor la cola se vacia');
      await ctx.close();
    }

    // ===== P1. Dos pestanas del mismo proyecto =====
    if (quiere('p1')) {
      console.log('\n=== P1: dos pestanas del mismo proyecto ===');
      const { ctx, p: A, id, posts } = await abrirProyecto('Proyecto P1', false);
      const hayAviso = (pg) => pg.evaluate(() => { const d = document.getElementById('avisoProyectoCambiado'); return d ? d.textContent : ''; });
      // Sin otra pestana: guardar no marca a la propia pestana
      await A.evaluate(() => { tests[0].name = 'Edicion propia A'; return saveToStorage(); });
      await esperar(3000);
      ok(!(await hayAviso(A)), 'P1: la pestana no se marca a si misma al guardar');
      const antes = posts.length;
      // Cambiar de proyecto en la misma pestana tampoco la marca
      await A.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Otro proyecto P1' }).catch(() => {}));
      await esperar(4000);
      const idOtro = await hasta(() => A.evaluate(() => window.ValidationSuite.projects.getActiveId()), 10000);
      ok(idOtro && idOtro !== id, 'P1: se pudo abrir otro proyecto desde la misma pestana');
      ok(!(await hayAviso(A)), 'P1: abrir otro proyecto desde la misma pestana no marca la pestana');
      await A.evaluate((i) => window.ValidationSuite.projects.switchTo(i).catch(() => {}), id);
      await esperar(4000);
      await A.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
      ok((await A.evaluate(() => window.ValidationSuite.projects.getActiveId())) === id, 'P1: se volvio al proyecto original');
      ok(!(await hayAviso(A)), 'P1: volver al proyecto original tampoco marca la pestana');
      // Pestana B: mismo proyecto, edita y sube
      const B = await ctx.newPage();
      B.on('dialog', (d) => d.accept().catch(() => {}));
      await B.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
      await B.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
      await esperar(3000);
      ok((await B.evaluate(() => window.ValidationSuite.projects.getActiveId())) === id, 'P1: la pestana B abrio el mismo proyecto');
      await B.evaluate(() => { tests[1].name = 'EDICION DE B'; return saveToStorage(); });
      const subioB = await hasta(async () => ((await J(`/api/projects/${id}/snapshot`)).snapshot.tests || []).some((t) => t.name === 'EDICION DE B'), 20000);
      ok(!!subioB, 'P1: la edicion de B llego al servidor');
      // A queda atrasada: avisa y no sube
      const avisoA = await hasta(() => hayAviso(A), 8000);
      ok(avisoA && /modific. en otra pesta/.test(avisoA) && /Recarg/.test(avisoA), 'P1: A muestra «Este proyecto se modifico en otra pestana. Recarga esta pestana para seguir trabajando.»');
      ok(await A.evaluate(() => !![...document.querySelectorAll('#avisoProyectoCambiado button')].find((x) => /Recargar/.test(x.textContent))), 'P1: el aviso trae el boton Recargar');
      const n0 = posts.length;
      await A.evaluate(() => { tests[0].name = 'EDICION DE A (no debe subir)'; return saveToStorage(); });
      await A.evaluate((i) => window.VS.Storage.syncProject(i, JSON.parse(localStorage.getItem('vscTestsData_v3') || '{}'), undefined, { force: true }), id).catch(() => {});
      await esperar(6000);
      const nuevos = posts.slice(n0).filter((x) => x.status === 200);
      ok(nuevos.length === 0, 'P1: A no hizo ningun POST 200 estando atrasada (' + nuevos.length + ')');
      const fin = await J(`/api/projects/${id}/snapshot`);
      ok((fin.snapshot.tests || []).some((t) => t.name === 'EDICION DE B') && !(fin.snapshot.tests || []).some((t) => /no debe subir/.test(t.name)), 'P1: el servidor conserva lo de B y no recibio lo de A');
      // La revision base de A no tomo la que persistio B
      const rev = await A.evaluate((i) => window.VS.Storage.getBaseRev(i), id);
      ok(rev < fin.rev, 'P1: la revision base de A (' + rev + ') no es la que persistio B (' + fin.rev + ')');
      await ctx.close();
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
    // ===== P3. systemInfo de otra sesion =====
    if (quiere('p3')) {
      console.log('\n=== P3: datos del sistema cambiados por otra sesion ===');
      const { ctx, p, id } = await abrirProyecto('Proyecto P3', false);
      const sv = await J(`/api/projects/${id}/snapshot`);
      const si = Object.assign({}, sv.snapshot.systemInfo, { notasProyecto: 'NOTA DE OTRA SESION', proveedor: 'Proveedor otra sesion' });
      const r = await post(`/api/projects/${id}/snapshot/delta`, { baseRev: sv.rev, changes: { meta: { systemInfo: si } } });
      ok(r.status === 200, 'P3: otra sesion cambio los datos del sistema (' + r.status + ')');
      // Sondeo de la pantalla: sincroniza por diferencias y trae lo de la otra sesion
      await p.evaluate((i) => window.VS.Storage.syncProject(i, JSON.parse(localStorage.getItem('vscTestsData_v3')), undefined, { force: true }), id);
      const ve = await hasta(() => p.evaluate(() => document.getElementById('notasProyecto').value === 'NOTA DE OTRA SESION' && document.getElementById('proveedor').value === 'Proveedor otra sesion'), 15000);
      ok(!!ve, 'P3: la pantalla muestra los datos del sistema de la otra sesion');
      // Un guardado posterior (otra edicion) no los revierte en el servidor
      await p.evaluate(() => { tests[0].name = 'Prueba 0 editada'; return saveToStorage(); });
      await esperar(2500);
      await p.evaluate((i) => window.VS.Storage.syncProject(i, JSON.parse(localStorage.getItem('vscTestsData_v3')), undefined, { force: true }), id);
      await esperar(3000);
      const fin = await J(`/api/projects/${id}/snapshot`);
      ok(fin.snapshot.tests[0].name === 'Prueba 0 editada', 'P3: la edicion propia llego al servidor');
      ok((fin.snapshot.systemInfo || {}).notasProyecto === 'NOTA DE OTRA SESION' && (fin.snapshot.systemInfo || {}).proveedor === 'Proveedor otra sesion', 'P3: el servidor conserva los datos del sistema de la otra sesion (no se revirtieron)');
      await ctx.close();
    }

    // ===== P4. Editar datos del proyecto con el navegador lleno =====
    if (quiere('p4')) {
      console.log('\n=== P4: editar datos del proyecto con el navegador lleno ===');
      const { ctx, p, id } = await abrirProyecto('Proyecto P4', false);
      await p.evaluate((i) => {
        Object.keys(localStorage).filter((k) => k.startsWith('vscBackup_') || (k.startsWith('_baseSnap_') && k !== '_baseSnap_' + i)).forEach((k) => localStorage.removeItem(k));
        const trozo = 'x'.repeat(2000); let n = 0;
        try { for (;;) { localStorage.setItem('_relleno_' + n, trozo); n++; } } catch (_) {}
        localStorage.removeItem('_relleno_' + (n - 1));
      }, id);
      // el modal tiene que existir; se completan los campos y se guarda con un texto que no entra en lo que queda libre
      await p.evaluate(() => {
        const set = (i, v) => { const e = document.getElementById(i); if (e) e.value = v; };
        set('epName', 'Proyecto P4'); set('epCliente', 'Cliente editado'); set('epSistemaCode', 'COD-P4');
        set('epSistemaName', 'SISTEMA-P4 ' + 'z'.repeat(60000)); set('epEmpresa', 'Empresa editada'); set('epProveedor', 'Prov'); set('epVersion', '1.0');
        return saveEditProject();
      });
      const llego = await hasta(async () => /^SISTEMA-P4/.test(((await J(`/api/projects/${id}/snapshot`)).snapshot.systemInfo || {}).nombreSistema || ''), 20000);
      ok(!!llego, 'P4: con el navegador lleno la edicion del proyecto LLEGA al servidor');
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
