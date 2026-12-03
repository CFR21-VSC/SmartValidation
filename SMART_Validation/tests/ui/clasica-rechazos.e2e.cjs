// Rechazos del servidor visibles en la clasica (segunda tanda, punto 1) y bandera de subida masiva (punto 2).
//  1a. Subida rechazada (409 finalizado): sale de la cola, un solo aviso, sin reintentos eternos.
//      Errores de red / 5xx: reintento con espera creciente y tope; al tope un aviso y la imagen local sigue.
//  1b. Borrado rechazado: la imagen NO se borra del navegador ni de la pantalla y se muestra el mensaje del servidor.
//  1c. Reemplazo desde el editor de imagen rechazado: se conserva la imagen anterior y se avisa.
//  2.  La bandera _imgSynced_<proyecto> solo se marca si el servidor confirmo todo; si falla, se reintenta al abrir
//      y no se vuelven a subir las ya confirmadas.
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba.
const { spawn } = require('child_process');
const zlib = require('zlib');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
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
// Cuerpo de un pedido (el cliente comprime con gzip lo grande)
const cuerpo = (req) => { try { const b = req.postDataBuffer(); if (!b) return ''; return (b[0] === 0x1f && b[1] === 0x8b ? zlib.gunzipSync(b) : b).toString('utf8'); } catch (_) { return ''; } };
const PNG1 = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
const PNG2 = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==';

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_rech_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    let arriba = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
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
      await p.waitForFunction(() => typeof saveToStorage === 'function', null, { timeout: 30000 });
      await esperar(2000);
      return id;
    };
    // Prueba con una evidencia con imagen; sube la imagen al servidor.
    const sembrar = (p, tid, uid, img, subir = true) => p.evaluate(async ([tid, uid, img, subir]) => {
      if (!protocols.length) protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      if (!groups.length) groups.push({ id: 'g1', name: 'Carpeta', protocolId: 'p1', finalized: false });
      const t = { id: tid, tcId: 'TC-' + tid, name: 'Prueba ' + tid, groupId: 'g1', finalized: false, evidences: [] };
      tests.push(t);
      const ev = createEvidenceSlot({ step: 1, uid, image: img, description: 'Paso 1', operacion: 'Op', resultado: 'ok', isEmpty: false, hasImage: true, timestamp: new Date().toISOString() });
      t.evidences.push(ev);
      await saveImageToDB(evidenceImageKey(t, ev), img, { upload: subir });
      await saveToStorage();
      return evidenceImageKey(t, ev);
    }, [tid, uid, img, subir]);
    const indice = async (id) => (await J(`/api/projects/${id}/evidence?index=1`)).index || {};
    const avisos = (p) => p.evaluate(() => [...document.querySelectorAll('.notification')].map(n => n.textContent));
    const colaEv = (p) => p.evaluate(async () => (await _pendingSyncAll()).filter(i => i.kind === 'evidence').map(i => ({ key: i.key, attempts: i.attempts || 0, nextAt: i.nextAt || 0, agotado: !!i.agotado })));
    const MSG_FIN = 'No se pudo cambiar la evidencia porque la prueba está finalizada. Reabrila para modificarla.';

    const p = await abrir();
    const A = await crear(p, 'Rechazos A');
    const posts = [];
    ctx.on('request', (r) => { if (r.method() === 'POST' && /\/evidence\/[^/?]+$/.test(new URL(r.url()).pathname)) posts.push(new URL(r.url()).pathname); });

    // ===== 1a. 409 finalizado =====
    const k1 = await sembrar(p, 'tF', 'uf1', PNG1);
    ok(!!(await hasta(async () => Object.keys(await indice(A)).some(k => k.includes('tF_evidence_uf1')), 12000)), '1a. la imagen llegó al servidor antes de finalizar');
    await p.evaluate(async () => { tests.find(t => t.id === 'tF').finalized = true; await saveToStorage(); });
    const fin = await hasta(async () => /"finalized":\s*true/.test(JSON.stringify(await J(`/api/projects/${A}/snapshot`))), 15000);
    ok(!!fin, '1a. el servidor tiene la prueba finalizada');
    const n0 = posts.length;
    await p.evaluate(([k, img]) => saveImageToDB(k, img), [k1, PNG2]);
    await esperar(2500);
    const av1 = await avisos(p);
    ok(av1.filter(t => t === MSG_FIN).length === 1, '1a. aviso claro de prueba finalizada, una sola vez (' + JSON.stringify(av1) + ')');
    ok((await colaEv(p)).length === 0, '1a. el rechazo no queda en la cola de reintentos');
    await p.evaluate(([k, img]) => saveImageToDB(k, img), [k1, PNG2]);
    await esperar(1500);
    ok((await avisos(p)).filter(t => t === MSG_FIN).length === 1, '1a. el mismo aviso no se repite');
    await esperar(26000);   // pasa al menos un turno de 20 s de la cola
    ok(posts.length - n0 === 2, '1a. sin reintentos: solo los 2 envios del usuario (' + (posts.length - n0) + ')');

    // ===== 1a. errores de red / 5xx: espera creciente y tope =====
    await p.evaluate(async () => { const t = tests.find(x => x.id === 'tF'); t.finalized = false; });
    const k2 = await sembrar(p, 'tR', 'ur1', PNG1, false);
    await ctx.route(/\/evidence\/[^/?]*tR_evidence_ur1$/, (r) => r.request().method() === 'POST' ? r.fulfill({ status: 503, contentType: 'application/json', body: '{"ok":false}' }) : r.continue());
    const nr0 = posts.length;
    await p.evaluate(([k, img]) => saveImageToDB(k, img), [k2, PNG1]);
    await esperar(1500);
    let cola = await colaEv(p);
    ok(cola.length === 1 && cola[0].attempts === 0, '1a. un 503 deja la imagen en la cola de reintentos');
    await p.evaluate(() => _flushPendingSyncQueue(true));
    cola = await colaEv(p);
    const espera1 = cola[0] ? cola[0].nextAt - Date.now() : 0;
    ok(cola.length === 1 && cola[0].attempts === 1 && espera1 > 30000, '1a. tras un fallo hay espera antes del siguiente intento (' + Math.round(espera1 / 1000) + ' s)');
    await p.evaluate(() => _flushPendingSyncQueue());   // sin forzar: todavia no toca
    ok((await colaEv(p))[0].attempts === 1, '1a. sin forzar, no se reintenta antes de tiempo');
    for (let i = 0; i < 9; i++) await p.evaluate(() => _flushPendingSyncQueue(true));
    cola = await colaEv(p);
    ok(cola.length === 1 && cola[0].agotado, '1a. al tope de intentos queda marcada como agotada, sin perder la imagen');
    const nPost = posts.length - nr0;
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(posts.length - nr0 === nPost, '1a. agotada: ya no se reintenta (' + nPost + ' envios en total)');
    const av2 = await avisos(p);
    ok(av2.filter(t => /no se pudieron subir/i.test(t)).length === 1, '1a. un aviso de evidencias sin subir (' + JSON.stringify(av2.filter(t => /subir/i.test(t))) + ')');
    const sigueLocal = await p.evaluate(async (k) => !!(await getImageFromDB(k)), k2);
    ok(sigueLocal, '1a. la imagen sigue guardada en el navegador');
    await ctx.unroute(/\/evidence\/[^/?]*tR_evidence_ur1$/);

    // ===== 1b. Borrado rechazado =====
    const kG = await sembrar(p, 'tG', 'ug1', PNG1);
    ok(!!(await hasta(async () => Object.keys(await indice(A)).some(k => k.includes('tG_evidence_ug1')), 12000)), '1b. la imagen de tG llegó al servidor');
    await p.evaluate(async () => { tests.find(t => t.id === 'tG').finalized = true; await saveToStorage(); });
    ok(!!(await hasta(async () => /"id":\s*"tG"[^}]*"finalized":\s*true|"finalized":\s*true[^}]*"id":\s*"tG"/.test(JSON.stringify(await J(`/api/projects/${A}/snapshot`))), 15000)), '1b. el servidor tiene tG finalizada');
    await p.evaluate(() => { window.drpConfirm = async () => true; activeTestId = 'tG'; });
    await p.evaluate(() => deleteEvidence(0));
    await esperar(1500);
    const estado1 = await p.evaluate(async (k) => ({ enPantalla: tests.find(t => t.id === 'tG').evidences.length, local: !!(await getImageFromDB(k, { serverFallback: false })) }), kG);
    ok(estado1.enPantalla === 1 && estado1.local, '1b. rechazado: la evidencia sigue en pantalla y la imagen en el navegador');
    ok((await avisos(p)).some(t => /finalizad/i.test(t)), '1b. se muestra el mensaje del servidor (' + JSON.stringify(await avisos(p)) + ')');
    ok(Object.keys(await indice(A)).some(k => k.includes('tG_evidence_ug1')), '1b. el servidor conserva la imagen');
    // Borrado masivo rechazado (hay pruebas finalizadas)
    await p.evaluate(() => clearEvidenceImagesOnly());
    await esperar(1500);
    const estado2 = await p.evaluate(async (k) => ({ hasImage: tests.find(t => t.id === 'tG').evidences[0].hasImage, local: !!(await getImageFromDB(k, { serverFallback: false })) }), kG);
    ok(estado2.hasImage && estado2.local, '1b. borrado masivo rechazado: no se vacía nada en el navegador');
    ok(Object.keys(await indice(A)).some(k => k.includes('tG_evidence_ug1')), '1b. borrado masivo rechazado: el servidor conserva las imágenes');
    // Control: una prueba sin finalizar sí se borra (servidor y navegador)
    await p.evaluate(async () => { tests.find(t => t.id === 'tG').finalized = false; tests.find(t => t.id === 'tF').finalized = false; tests.find(t => t.id === 'tR').finalized = false; await saveToStorage(); });
    ok(!!(await hasta(async () => !/"finalized":\s*true/.test(JSON.stringify(await J(`/api/projects/${A}/snapshot`))), 15000)), '1b. control: el servidor ya no tiene pruebas finalizadas');
    await p.evaluate(() => { activeTestId = 'tG'; return deleteEvidence(0); });
    await esperar(1500);
    const estado3 = await p.evaluate(async (k) => ({ n: tests.find(t => t.id === 'tG').evidences.filter(e => !e.isEmpty).length, local: !!(await getImageFromDB(k, { serverFallback: false })) }), kG);
    ok(estado3.n === 0 && !estado3.local, '1b. control: sin rechazo se borra del navegador y de la pantalla');
    ok(!Object.keys(await indice(A)).some(k => k.includes('tG_evidence_ug1')), '1b. control: y del servidor');

    // ===== 1c. Reemplazo desde el editor de imagen rechazado =====
    const kH = await sembrar(p, 'tH', 'uh1', PNG1);
    ok(!!(await hasta(async () => Object.keys(await indice(A)).some(k => k.includes('tH_evidence_uh1')), 12000)), '1c. la imagen de tH llegó al servidor');
    await p.evaluate(async () => { tests.find(t => t.id === 'tH').finalized = true; await saveToStorage(); });
    ok(!!(await hasta(async () => /"id":\s*"tH"[^}]*"finalized":\s*true|"finalized":\s*true[^}]*"id":\s*"tH"/.test(JSON.stringify(await J(`/api/projects/${A}/snapshot`))), 15000)), '1c. el servidor tiene tH finalizada');
    await p.evaluate(async ([img2]) => {
      window.__antes = tests.find(t => t.id === 'tH').evidences[0].image;
      activeTestId = 'tH'; currentEditingIndex = 0;
      fabricCanvas = { toDataURL: () => img2, dispose() {} };
      await confirmImageEditor();
    }, [PNG2]);
    await esperar(1500);
    const e1 = await p.evaluate(async (k) => ({ igual: tests.find(t => t.id === 'tH').evidences[0].image === window.__antes, local: await getImageFromDB(k, { serverFallback: false }) }), kH);
    ok(e1.igual && e1.local === PNG1, '1c. editor rechazado: se conserva la imagen anterior en pantalla y en el navegador');
    ok((await avisos(p)).some(t => /finalizad/i.test(t)), '1c. editor rechazado: se avisa con el mensaje del servidor');
    const srv1 = await (await fetch(`${base}/api/projects/${A}/evidence/${encodeURIComponent(Object.keys(await indice(A)).find(k => k.includes('tH_evidence_uh1')))}`)).json();
    ok(srv1.data === PNG1, '1c. el servidor conserva la imagen anterior');
    // Rotar (otro reemplazo de imagen) tambien respeta el rechazo
    await p.evaluate(() => { activeTestId = 'tH'; rotateEvidence(0); });
    await esperar(2500);
    const e2 = await p.evaluate(() => tests.find(t => t.id === 'tH').evidences[0].image === window.__antes);
    ok(e2, '1c. rotar rechazado: tambien se conserva la imagen anterior');
    // Control: sin finalizar, el editor reemplaza (pantalla, navegador y servidor)
    await p.evaluate(async () => { tests.find(t => t.id === 'tH').finalized = false; await saveToStorage(); });
    ok(!!(await hasta(async () => !/"id":\s*"tH"[^}]*"finalized":\s*true/.test(JSON.stringify(await J(`/api/projects/${A}/snapshot`))), 15000)), '1c. control: tH ya no finalizada en el servidor');
    await p.evaluate(async ([img2]) => { activeTestId = 'tH'; currentEditingIndex = 0; fabricCanvas = { toDataURL: () => img2, dispose() {} }; await confirmImageEditor(); }, [PNG2]);
    await esperar(1500);
    const e3 = await p.evaluate((k) => tests.find(t => t.id === 'tH').evidences[0].image, kH);
    const srv2 = await (await fetch(`${base}/api/projects/${A}/evidence/${encodeURIComponent(Object.keys(await indice(A)).find(k => k.includes('tH_evidence_uh1')))}`)).json();
    ok(e3 === PNG2 && srv2.data && srv2.data.startsWith('data:image/') && srv2.data !== PNG1, '1c. control: sin rechazo el editor cambia la imagen y el servidor la recibe');

    // ===== 2. Bandera de subida masiva (A3) =====
    const B = await crear(p, 'Bulk');
    const GRANDE = 'data:image/png;base64,' + 'A'.repeat(3 * 1024 * 1024);   // 3 MB: cada una va en su propio lote
    await p.evaluate(async ([img]) => {
      protocols.push({ id: 'pB', code: 'PIQ-009', name: 'Protocolo B', type: 'IQ', finalized: false });
      groups.push({ id: 'gB', name: 'Carpeta B', protocolId: 'pB', finalized: false });
      for (const n of [1, 2, 3]) {
        const t = { id: 'tI' + n, tcId: 'TC-I' + n, name: 'Prueba I' + n, groupId: 'gB', finalized: false, evidences: [] };
        tests.push(t);
        const ev = createEvidenceSlot({ step: 1, uid: 'ui' + n, image: img, description: 'Paso', operacion: 'Op', resultado: 'ok', isEmpty: false, hasImage: true, timestamp: new Date().toISOString() });
        t.evidences.push(ev);
        await saveImageToDB(evidenceImageKey(t, ev), img, { upload: false });
      }
      await saveToStorage();
    }, [GRANDE]);
    await esperar(3500);
    const bulks = [];
    const recoger = (r) => { const u = new URL(r.url()); if (r.method() === 'POST' && u.pathname === `/api/projects/${B}/evidence`) { try { bulks.push(Object.keys(JSON.parse(cuerpo(r) || '{}').images || {})); } catch (_) { bulks.push(['?']); } } };
    const reabrir = async () => {
      await p.evaluate((b) => { localStorage.removeItem('_imgSynced_' + b); }, B);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await esperar(10000);
    };
    const flag = () => p.evaluate((b) => localStorage.getItem('_imgSynced_' + b), B);
    const hechas = () => p.evaluate((b) => JSON.parse(localStorage.getItem('_imgSyncedIds_' + b) || '[]').length, B);
    const hayEn = async (n) => Object.keys(await indice(B)).some(k => k.includes('tI' + n + '_evidence_'));
    // 2a. El servidor falla del todo: no se marca la bandera
    await ctx.route(new RegExp(`/api/projects/${B}/evidence$`), (r) => r.request().method() === 'POST' ? r.fulfill({ status: 503, contentType: 'application/json', body: '{"ok":false}' }) : r.continue());
    await reabrir();
    ok(!(await flag()), '2. servidor caído: la bandera de subida masiva NO se marca');
    ok(!(await hayEn(1)) && !(await hayEn(2)) && !(await hayEn(3)), '2. y nada llegó al servidor');
    await ctx.unroute(new RegExp(`/api/projects/${B}/evidence$`));
    // 2b. Falla solo la tercera imagen
    await ctx.route(new RegExp(`/api/projects/${B}/evidence$`), (r) => {
      if (r.request().method() !== 'POST') return r.continue();
      const pd = cuerpo(r.request());
      if (/tI3_evidence_ui3/.test(pd)) return r.fulfill({ status: 503, contentType: 'application/json', body: '{"ok":false}' });
      return r.continue();
    });
    await reabrir();
    ok(!(await flag()), '2. falla una imagen: la bandera NO se marca');
    ok((await hayEn(1)) && (await hayEn(2)) && !(await hayEn(3)), '2. llegaron las dos confirmadas y falta la que falló');
    ok((await hechas()) === 2, '2. se recuerdan las 2 confirmadas (' + (await hechas()) + ')');
    await ctx.unroute(new RegExp(`/api/projects/${B}/evidence$`));
    // 2c. Vuelve el servidor: solo se sube la que falta
    ctx.on('request', recoger);
    await reabrir();
    ok(!!(await flag()), '2. con todo confirmado, la bandera se marca');
    ok(await hayEn(3), '2. la imagen que faltaba llegó');
    const subidas = bulks.flat();
    ok(subidas.length === 1 && /tI3_evidence_ui3/.test(subidas[0]), '2. no se volvieron a subir las ya confirmadas (' + JSON.stringify(subidas.map(k => k.slice(-22))) + ')');

    await p.close();
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { require('child_process').execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
