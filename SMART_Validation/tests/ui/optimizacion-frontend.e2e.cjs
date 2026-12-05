// Optimizaciones de bajo riesgo del frontend (B2, B4, B7). Servidor aislado (base temporal, puerto alto libre), un solo Chromium.
//  B4. Dos guardados seguidos sin cambios: el segundo no escribe imagenes; si cambia una, escribe solo esa; si el put falla, reescribe.
//  B2. La cola de salida no trae el contenido (getAll) para chequear existencia o contar, y se envia en el mismo orden.
//  B7. Tras armar el AEX no quedan en memoria las imagenes que cargo la precarga; las que ya estaban cargadas se conservan.
// Uso: node tests/ui/optimizacion-frontend.e2e.cjs [b2] [b4] [b7]   (sin argumentos: todas)
// Para ver que FALLAN con el codigo anterior: SV_ANTES=<ruta de un logica-modular.js anterior> node tests/ui/optimizacion-frontend.e2e.cjs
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
const quiere = (n) => { const a = process.argv.slice(2); return !a.length || a.includes(n); };
// PNG de 1x1 distintos (un byte de color cambia): data URI valido y distinto por nombre
const png = (n) => 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42' + (['mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'P8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=='][n % 3]);

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_opt_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const base = `http://127.0.0.1:${port}`;
  const logPath = path.join(tmp, 'server.log');
  const log = fs.openSync(logPath, 'a');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  let browser;
  try {
    await listoOFalla(srv, base, port, logPath, 60000);
    browser = await chromium.launch();
    const antes = process.env.SV_ANTES ? fs.readFileSync(process.env.SV_ANTES, 'utf8') : null;
    if (antes) console.log('(usando logica-modular.js anterior: ' + process.env.SV_ANTES + ')');
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const p = await ctx.newPage();
    p.on('dialog', (d) => d.accept().catch(() => {}));
    p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
    if (antes) await p.route(/\/js\/logica-modular\.js/, (r) => r.fulfill({ status: 200, contentType: 'application/javascript', body: antes }));
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    const listo = () => p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
    await listo(); await esperar(2500);
    await p.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Proyecto OPT' }).catch(() => {}));
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await listo(); await esperar(2000);
    // Sin intromision del temporizador de 30 s ni de otras subidas: se frena la subida de imagenes del servidor
    await p.route(/\/api\/projects\/[^/]+\/evidence/, (r) => r.abort('connectionrefused'));

    // Instrumentos: cuenta put sobre 'images', getAll sobre 'pendingSync'
    await p.evaluate(() => {
      window.__c = { putImg: 0, getAllPend: 0, falla: false, ids: [] };
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (v, k) {
        if (this.name === 'images') { window.__c.putImg++; window.__c.ids.push(v && v.id); if (window.__c.falla) throw new Error('put simulado fallido'); }
        return put.call(this, v, k);
      };
      const getAll = IDBObjectStore.prototype.getAll;
      IDBObjectStore.prototype.getAll = function (...a) { if (this.name === 'pendingSync') window.__c.getAllPend++; return getAll.apply(this, a); };
    });

    const sembrar = (imgs) => p.evaluate((imgs) => {
      protocols.length = 0; groups.length = 0; tests.length = 0;
      protocols.push({ id: 'p0', code: 'IQ-001', name: 'Protocolo IQ', type: 'IQ', finalized: false });
      groups.push({ id: 'g0', name: 'Carpeta', protocolId: 'p0', finalized: false });
      tests.push({ id: 't0', tcId: 'TC-0', name: 'Prueba 0', groupId: 'g0', finalized: false, status: '', evidences: imgs.map((im, i) => ({ uid: 'u' + i, step: i + 1, description: 'E' + i, image: im, hasImage: !!im, isEmpty: false })) });
    }, imgs);

    if (quiere('b4')) {
      console.log('\n=== B4: saveToStorage escribe solo imagenes nuevas o cambiadas ===');
      await sembrar([png(0), png(1), png(2)]);
      await p.evaluate(() => saveToStorage());
      let c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 3, 'B4: primer guardado escribe las 3 imagenes (' + c.putImg + ')');
      await p.evaluate(() => { window.__c.putImg = 0; window.__c.ids = []; return saveToStorage(); });
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 0, 'B4: segundo guardado sin cambios hace 0 escrituras de imagen (' + c.putImg + ')');
      await p.evaluate(() => { window.__c.putImg = 0; window.__c.ids = []; tests[0].evidences[1].image = 'data:image/png;base64,CAMBIADA' + 'A'.repeat(40); return saveToStorage(); });
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 1 && c.ids[0] === 't0_evidence_u1', 'B4: tras cambiar una imagen escribe solo esa (' + c.putImg + ' ' + c.ids.join(',') + ')');
      await p.evaluate(() => { window.__c.putImg = 0; window.__c.ids = []; window.__c.falla = true; tests[0].evidences[2].image = 'data:image/png;base64,OTRACAMBIO' + 'B'.repeat(40); return saveToStorage(); });
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 1, 'B4: (preparacion) el put de la imagen cambiada se intento y fallo');
      await p.evaluate(() => { window.__c.putImg = 0; window.__c.ids = []; window.__c.falla = false; return saveToStorage(); });
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 1 && c.ids[0] === 't0_evidence_u2', 'B4: si el put fallo, el guardado siguiente la reescribe (' + c.putImg + ' ' + c.ids.join(',') + ')');
      const guardada = await p.evaluate(() => getImageFromDB('t0_evidence_u1', { serverFallback: false }));
      ok(guardada && guardada.indexOf('CAMBIADA') > 0, 'B4: lo que quedo en IndexedDB es la imagen cambiada');
      await p.evaluate(() => { window.__c.putImg = 0; return deleteImageFromDB('t0_evidence_u0').then(() => saveToStorage()); });
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.putImg === 1, 'B4: una imagen borrada de IndexedDB se vuelve a escribir (' + c.putImg + ')');
    }

    if (quiere('b2')) {
      console.log('\n=== B2: la cola de salida no trae el contenido para chequeos ===');
      await p.evaluate(() => { tests.length = 0; return saveToStorage(); });
      const N = 5;
      await p.evaluate(async (args) => {
        const pid = window.ValidationSuite.projects.getActiveId();
        for (let i = 0; i < args.n; i++) {
          await _pendingSyncPut({ key: 'evidence:cola_' + i, kind: 'evidence', createdAt: 1000 + (args.n - i), motivo: 'sin conexión', payload: { rawImageId: 'cola_' + i, imageData: args.img, projId: pid, sha: null } });
        }
        await _pendingSyncPut({ key: 'execution:' + pid + ':tX', kind: 'execution', createdAt: 5, payload: { projId: pid, testId: 'tX', body: '{}' } });
        window.__c.getAllPend = 0;
      }, { n: N, img: png(0) });
      await p.evaluate(() => _refreshPendingSyncIndicator());
      let c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.getAllPend === 0, 'B2: el indicador no hace getAll sobre la cola (' + c.getAllPend + ')');
      const ids = await p.evaluate(async () => [..._idsEvidenciaEnCola].sort());
      ok(ids.length === N && ids[0] === 'cola_0', 'B2: el indicador sigue contando las ' + N + ' imagenes en cola (' + ids.length + ')');
      // vaciado: orden de envio por createdAt (cola_4 primero) y sin getAll
      const orden = [];
      p.on('request', (r) => { const m = /evidence[^?]*?(cola_\d)/.exec(decodeURIComponent(r.url())); if (m) orden.push(m[1]); });
      await p.evaluate(() => { window.__c.getAllPend = 0; return _flushPendingSyncQueue(true); });
      await esperar(500);
      c = await p.evaluate(() => ({ ...window.__c }));
      ok(c.getAllPend === 0, 'B2: vaciar la cola de ' + (N + 1) + ' elementos no hace getAll (' + c.getAllPend + ')');
      const vistos = [...new Set(orden)];
      ok(vistos.length >= 1 && vistos[0] === 'cola_4' && vistos.join() === [...vistos].sort((a, b) => b.localeCompare(a)).join(), 'B2: se envia en el orden de createdAt (' + vistos.join(',') + ')');
      const cola = await p.evaluate(async () => (await _pendingSyncAll()).filter(i => i.kind === 'evidence').map(i => ({ k: i.key, a: i.attempts || 0, big: !!(i.payload && i.payload.imageData) })));
      const c4 = cola.find(i => i.k === 'evidence:cola_4');
      ok(cola.length === N && cola.every(i => i.big) && c4 && c4.a === 1 && cola.filter(i => i !== c4).every(i => i.a === 0), 'B2: las ' + N + ' siguen en la cola con su imagen intacta; solo la mas vieja cuenta 1 intento y sin conexion no se prueba el resto (' + JSON.stringify(cola.map(i => i.a)) + ')');
    }

    if (quiere('b7')) {
      console.log('\n=== B7: las imagenes que cargo la precarga se sueltan al terminar ===');
      await p.evaluate(async (a) => {
        protocols.length = 0; groups.length = 0; tests.length = 0;
        protocols.push({ id: 'p0', code: 'IQ-001', name: 'Protocolo IQ', type: 'IQ', finalized: false });
        groups.push({ id: 'g0', name: 'Carpeta', protocolId: 'p0', finalized: false });
        tests.push({ id: 't7', tcId: 'TC-7', name: 'Prueba 7', groupId: 'g0', finalized: false, status: 'passed', evidences: [
          { uid: 'a1', step: 1, description: 'sin cargar', image: null, hasImage: true, isEmpty: false },
          { uid: 'a2', step: 2, description: 'ya cargada por el usuario', image: a[1], hasImage: true, isEmpty: false } ] });
        await saveImageToDB('t7_evidence_a1', a[0], { upload: false });
        await saveImageToDB('t7_evidence_a2', a[1], { upload: false });
      }, [png(0), png(1)]);
      // Precarga directa con registro
      const r1 = await p.evaluate(async () => {
        const reg = [];
        await precargarImagenesEvidenciaFaltantes(tests, reg);
        const cargada = !!tests[0].evidences[0].image;
        const n = typeof liberarImagenesPrecargadas === 'function' ? liberarImagenesPrecargadas(reg) : -1;
        return { cargada, reg: reg.length, n, a1: tests[0].evidences[0].image, a2: !!tests[0].evidences[1].image };
      });
      ok(r1.cargada && r1.n === 1 && r1.a1 === null && r1.a2, 'B7: la precarga carga la que faltaba, la libera y conserva la que ya estaba (' + JSON.stringify(r1) + ')');
      // Camino real: armar el AEX
      const r2 = await p.evaluate(async () => {
        let err = null, aex = null;
        try { aex = await buildAexFromGestor(); } catch (e) { err = String(e && e.message || e); }
        const reg = (aex && aex.secciones.find(s => s.tipo === 'aex-registro-tc') || {}).tests || [];
        const conImagen = reg.reduce((n, t) => n + (t.evidencias || []).filter(e => e.image).length, 0);
        return { err, a1: tests[0].evidences[0].image, a2: !!tests[0].evidences[1].image, conImagen };
      });
      ok(!r2.err, 'B7: el AEX se arma sin error (' + (r2.err || '') + ')');
      ok(r2.conImagen === 2, 'B7: el AEX lleva las 2 imagenes (' + r2.conImagen + ')');
      ok(r2.a1 === null || r2.a1 === undefined, 'B7: tras armar el AEX no queda en memoria la imagen que cargo la precarga');
      ok(r2.a2, 'B7: la imagen que el usuario ya tenia cargada sigue en memoria');
      // Si falla, tambien se suelta
      const r3 = await p.evaluate(async () => {
        const vs = window.ValidationSuite;
        const orig = vs.aexCustodia.codigosDeCasos;
        vs.aexCustodia.codigosDeCasos = () => { throw new Error('falla simulada'); };
        let err = null;
        try { await buildAexFromGestor(); } catch (e) { err = String(e.message); }
        vs.aexCustodia.codigosDeCasos = orig;
        return { err, a1: tests[0].evidences[0].image };
      });
      ok(r3.err === 'falla simulada' && !r3.a1, 'B7: aunque el armado falle, la imagen precargada se suelta (' + JSON.stringify({ e: r3.err, a1: !!r3.a1 }) + ')');
    }
  } catch (e) {
    console.log('FALLA error inesperado: ' + (e && e.stack || e));
    fallos++;
  } finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { srv.kill(); } catch (_) {}
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
