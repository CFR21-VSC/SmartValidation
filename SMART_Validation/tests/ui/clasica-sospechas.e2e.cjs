// Tres sospechas del diagnostico (03-H2, 03-H5, 04-A4), cada una con una prueba de pantalla que expresa el
// comportamiento CORRECTO (si la sospecha es real, la prueba falla antes del arreglo):
//  A. La subida masiva de imagenes de un proyecto nuevo no sube las imagenes de OTRO proyecto bajo su id (04-A4).
//  B. Dos pestanas con proyectos distintos: la pestana que quedo con el proyecto viejo no guarda sus datos bajo el
//     id del proyecto nuevo (03-H2).
//  C. La imagen cargada por el modal de descripcion (confirmEvidence) llega al servidor (03-H5).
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
const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_sosp_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    ctx.on('page', (p) => p.on('dialog', (d) => d.accept().catch(() => {})));

    const abrir = async () => {
      const p = await ctx.newPage();
      p.on('dialog', (d) => d.accept().catch(() => {}));
      await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      await esperar(2500);
      return p;
    };
    const crear = async (p, nombre) => {
      await p.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await p.waitForLoadState('domcontentloaded');
      const id = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
      await esperar(2000);
      return id;
    };
    const sembrar = (p, tid, uid) => p.evaluate(async ([tid, uid, img]) => {
      if (!protocols.length) protocols.push({ id: 'p_' + tid, code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      if (!groups.length) groups.push({ id: 'g_' + tid, name: 'Carpeta', protocolId: protocols[0].id, finalized: false });
      const t = { id: tid, tcId: 'TC-001', name: 'Prueba ' + tid, groupId: groups[0].id, finalized: false, evidences: [] };
      tests.push(t);
      const ev = createEvidenceSlot({ step: 1, uid, image: img, description: 'Paso 1', operacion: 'Op', resultado: 'ok', isEmpty: false, timestamp: new Date().toISOString() });
      t.evidences.push(ev);
      await saveImageToDB(evidenceImageKey(t, ev), img);   // sube al servidor, bajo el proyecto abierto
      await saveToStorage();
      return evidenceImageKey(t, ev);
    }, [tid, uid, PNG]);

    // ================= A. Mezcla de imagenes entre proyectos (04-A4) =================
    const pa = await abrir();
    const A = await crear(pa, 'Proyecto A');
    ok(!!A, 'proyecto A creado (' + A + ')');
    const claveA = await sembrar(pa, 'tA1', 'ua1');
    const idxA = await hasta(async () => { const j = await J(`/api/projects/${A}/evidence?index=1`); return Object.keys(j.index || {}).some(k => k.includes('tA1')) ? j.index : null; }, 12000);
    ok(!!idxA, 'la imagen de A llegó al servidor bajo A');
    const B = await crear(pa, 'Proyecto B');
    ok(!!B && B !== A, 'proyecto B creado (' + B + ')');
    // Una prueba propia de B con una imagen solo local (aun sin subir)
    await pa.evaluate(async ([img]) => {
      protocols.push({ id: 'p_B', code: 'PIQ-002', name: 'Protocolo B', type: 'IQ', finalized: false });
      groups.push({ id: 'g_B', name: 'Carpeta B', protocolId: 'p_B', finalized: false });
      const t = { id: 'tB1', tcId: 'TC-002', name: 'Prueba B', groupId: 'g_B', finalized: false, evidences: [] };
      tests.push(t);
      const ev = createEvidenceSlot({ step: 1, uid: 'ub1', image: img, description: 'Paso B', operacion: 'Op', resultado: 'ok', isEmpty: false, timestamp: new Date().toISOString() });
      t.evidences.push(ev);
      await saveImageToDB(evidenceImageKey(t, ev), img, { upload: false });
      await saveToStorage();
    }, [PNG]);
    await esperar(3000);   // que el guardado en el servidor termine antes de recargar
    await pa.evaluate((b) => localStorage.removeItem('_imgSynced_' + b), B);
    await pa.reload({ waitUntil: 'domcontentloaded' });
    await esperar(11000);   // la subida masiva sale a los ~3 s de abrir
    const idxB = (await J(`/api/projects/${B}/evidence?index=1`)).index || {};
    const clavesB = Object.keys(idxB);
    ok(!clavesB.some(k => k.includes('tA1')), 'A. B no recibe las imagenes de A (claves en B: ' + clavesB.map(k => k.slice(-24)).join(', ') + ')');
    ok(clavesB.some(k => k.includes('tB1')), 'A. B sí recibe la imagen de su propia prueba');
    await pa.close();

    // ================= C. Imagen del modal de descripcion (03-H5) =================
    const pc = await abrir();
    const C = await crear(pc, 'Proyecto C');
    await pc.evaluate(async () => {
      protocols.push({ id: 'p_C', code: 'PIQ-003', name: 'Protocolo C', type: 'IQ', finalized: false });
      groups.push({ id: 'g_C', name: 'Carpeta C', protocolId: 'p_C', finalized: false });
      tests.push({ id: 'tC1', tcId: 'TC-003', name: 'Prueba C', groupId: 'g_C', finalized: false, evidences: [] });
      await saveToStorage();
    });
    await pc.evaluate((img) => {
      activeTestId = 'tC1';
      pendingImage = { data: img, size: '1 KB', dimensions: '1x1', captureTimestamp: new Date().toISOString() };
      document.getElementById('evidenceDescription').value = 'Cargada por el modal';
      document.getElementById('evidenceOperacion').value = 'Operacion';
      document.getElementById('evidenceResultado').value = 'PASA';   // el resultado ya no viene elegido: hay que elegirlo
      return confirmEvidence();
    }, PNG);
    await esperar(1500);
    const claveC = await pc.evaluate(() => { const t = tests.find(x => x.id === 'tC1'); return t.evidences.length ? evidenceImageKey(t, t.evidences[0]) : null; });
    ok(!!claveC, 'C. la evidencia quedó cargada en la prueba (' + claveC + ')');
    const llegoC = await hasta(async () => { const j = await J(`/api/projects/${C}/evidence?index=1`); return Object.keys(j.index || {}).some(k => k.includes('tC1_evidence_')); }, 12000);
    ok(!!llegoC, 'C. la imagen cargada por el modal de descripción llega al servidor');
    await pc.close();

    // ================= B. Dos pestanas, proyectos distintos (03-H2) =================
    const p1 = await abrir();
    const D = await crear(p1, 'Proyecto D');
    await p1.evaluate(async () => {
      protocols.push({ id: 'p_D', code: 'PIQ-004', name: 'Protocolo D', type: 'IQ', finalized: false });
      groups.push({ id: 'g_D', name: 'Carpeta D', protocolId: 'p_D', finalized: false });
      tests.push({ id: 'tD1', tcId: 'TC-004', name: 'Prueba D', groupId: 'g_D', finalized: false, evidences: [] });
      await saveToStorage();
    });
    await esperar(2500);
    const p2 = await abrir();      // segunda pestana: abre D y crea E (cambia el proyecto activo compartido)
    const E = await crear(p2, 'Proyecto E');
    ok(!!E && E !== D, 'B. segunda pestaña crea el proyecto E (' + E + ')');
    await esperar(2500);
    // La primera pestaña (todavía con D en pantalla) edita y guarda
    await p1.evaluate(async () => {
      tests.push({ id: 'tD2', tcId: 'TC-005', name: 'Otra prueba de D', groupId: 'g_D', finalized: false, evidences: [] });
      await saveToStorage();
    });
    await esperar(6000);
    const snapE = (await J(`/api/projects/${E}/snapshot`));
    const txtE = JSON.stringify(snapE);
    ok(!/tD1|tD2/.test(txtE), 'B. el proyecto E no recibe datos de D desde la pestaña vieja');
    const snapD = (await J(`/api/projects/${D}/snapshot`));
    ok(/tD1/.test(JSON.stringify(snapD)), 'B. el proyecto D conserva sus pruebas');
    await p1.close(); await p2.close();
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { require('child_process').execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
