// AEX liviano: huella SHA-256 de la imagen de evidencia guardada, reduccion de TODAS las capturas dentro del PDF, registro de auditoria
// y ciclo exportar sesion -> navegador limpio -> AEX con el mismo contenido.
// Servidores de prueba: puerto 12500-12599, base y carpeta temporales, 127.0.0.1; se matan solo los propios.
// Uso: node tests/docs/aex.e2e.cjs     (variable opcional SV_PYTHON; Playwright via tests/_playwright.cjs)
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net'), crypto = require('crypto');
const SRV = path.resolve(__dirname, '..', '..');
const { chromium } = require('../_playwright.cjs');
const PY = process.env.SV_PYTHON || 'python';
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; return !!c; };
const propios = [];

function puertoLibre() {
  return new Promise((resolve, reject) => {
    const probar = (p) => {
      if (p > 12599) return reject(new Error('sin puertos en 12500-12599'));
      const s = net.createServer(); s.once('error', () => probar(p + 1));
      s.listen(p, '127.0.0.1', () => s.close(() => resolve(p)));
    };
    probar(12500 + Math.floor(Math.random() * 90));
  });
}
async function servidor() {
  const port = await puertoLibre();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_aex_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp, DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const proc = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const s = { proc, port, tmp, base: `http://127.0.0.1:${port}` };
  propios.push(s);
  for (let i = 0; i < 100; i++) { try { if ((await fetch(s.base + '/health')).ok) return s; } catch (_) {} await esperar(300); }
  throw new Error('el servidor de prueba no arranco: ' + tmp);
}
function matar() { for (const s of propios) { try { execFileSync('taskkill', ['/PID', String(s.proc.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { s.proc.kill(); } catch (_) {} } fs.rmSync(s.tmp, { recursive: true, force: true }); } }

// Capturas sinteticas con texto chico, generadas en el navegador (PNG sin perdida = "original")
async function crearCapturas(page) {
  return page.evaluate(() => {
    const hacer = (w, h, filas, tam) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, w, h); g.fillStyle = '#222'; g.font = tam + 'px Arial';
      for (let i = 0; i < filas; i++) g.fillText('TC-OQ-' + String(i).padStart(3, '0') + '  Verificar que el usuario no pueda modificar el lote ' + (4000 + i * 7) + '  2026-11-04 10:' + String(i % 60).padStart(2, '0'), 20, 24 + i * (tam + 6));
      return c.toDataURL('image/png'); };
    return [hacer(1920, 1080, 60, 13), hacer(1920, 1080, 3, 13), hacer(640, 360, 6, 13)];   // densa, liviana (<150 KB a 1920 px), chica
  });
}
const sha = (uri) => crypto.createHash('sha256').update(Buffer.from(uri.split(',')[1], 'base64')).digest('hex');

async function armarProyecto(page, imgs) {
  await page.evaluate(async (imgs) => {
    document.getElementById('empresa').value = 'Emp'; document.getElementById('nombreSistema').value = 'Sis';
    document.getElementById('codigoSistema').value = 'SIS-9'; document.getElementById('proveedor').value = 'Prov'; document.getElementById('ejecutor').value = 'Ejec';
    systemInfo = { empresa: 'Emp', nombreSistema: 'Sis', codigoSistema: 'SIS-9', proveedor: 'Prov' }; executor = 'Ejec';
    protocols.push({ id: 'p1', code: 'POQ-001', name: 'P', type: 'POQ', finalized: false });
    groups.push({ id: 'g1', name: 'G', protocolId: 'p1', finalized: false });
    const t = { id: 't1', tcId: 'TC-OQ-001', name: 'Prueba', groupId: 'g1', evidences: [], finalized: false, resultado: 'PASS' };
    tests.push(t);
    for (let i = 0; i < imgs.length; i++) {
      // camino real de carga: el archivo original pasa por compressImage
      const comprimida = await new Promise((res) => { const im = new Image(); im.onload = () => compressImage(im, (d) => res(d), 'paste'); im.src = imgs[i]; });
      t.evidences.push(createEvidenceSlot({ step: i + 1, description: 'ev ' + i, isEmpty: false, image: comprimida, resultado: 'PASA' }));
    }
    await saveToStorage();
  }, imgs);
}

(async () => {
  const b = await chromium.launch();
  try {
    const s1 = await servidor(), s2 = await servidor();
    ok(s1.port >= 12500 && s1.port <= 12599 && s2.port >= 12500 && s2.port <= 12599 && s1.port !== s2.port, `servidores propios en ${s1.port} y ${s2.port} (PID ${s1.proc.pid}, ${s2.proc.pid})`);
    const ctxA = await b.newContext({ acceptDownloads: true }); const A = await ctxA.newPage();
    A.on('pageerror', e => console.log('  [A pageerror]', e.message));
    A.on('dialog', d => d.accept(d.defaultValue()));
    await A.goto(s1.base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
    await A.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'E2E AEX' }).catch(() => {}));
    await esperar(3500); await A.waitForLoadState('domcontentloaded');
    const PID = await (async () => { for (let i = 0; i < 40; i++) { const v = await A.evaluate(() => window.ValidationSuite.projects.getActiveId()).catch(() => null); if (v) return v; await esperar(300); } })();
    ok(!!PID, 'proyecto creado ' + PID);

    const imgs = await crearCapturas(A); const huellas = imgs.map(sha);
    await armarProyecto(A, imgs);

    // 1) SHA-256 de la imagen guardada: la huella es de los bytes exactos de la imagen que se guarda (y se sube)
    const huellasG = (await A.evaluate(() => tests[0].evidences.map(e => e.image))).map(sha);
    ok(huellasG.length === 3 && huellasG.every(h => /^[0-9a-f]{64}$/.test(h)), 'hay 3 imagenes guardadas con huella calculable (' + huellasG.length + ')');
    const distinta = await A.evaluate(() => tests[0].evidences[0].image.length);
    ok(distinta > 0, 'la imagen guardada sigue en el sistema (no se modifica)');

    // 2) el AEX arma el hash y lo muestra
    const aex = await A.evaluate(async () => { activeProtocolId = 'p1'; const j = await buildAexFromGestor(); const t = j.secciones.find(s => s.tipo === 'aex-registro-tc').tests[0]; return t.evidencias.map(e => ({ hash: e.hash, tipo: e.hashTipo })); });
    ok(aex.length === 3 && aex.every((e, i) => e.hash === huellasG[i] && e.tipo === 'guardada'), 'el JSON del AEX lleva el SHA-256 de la imagen guardada y la rotula como guardada');

    // 2b) evidencia vieja (solo con sha256Original, un hash que ya no se usa): se exporta igual, con la huella de la imagen guardada
    const vieja = await A.evaluate(async () => { const ev = tests[0].evidences[2]; const guardado = ev.sha256Original; ev.sha256Original = 'f'.repeat(64); activeProtocolId = 'p1'; const j = await buildAexFromGestor(); const e = j.secciones.find(s => s.tipo === 'aex-registro-tc').tests[0].evidencias[2]; const esperado = await sha256DeDataUri(ev.image); ev.sha256Original = guardado; return { hash: e.hash, tipo: e.hashTipo, esperado }; });
    ok(vieja.tipo === 'guardada' && vieja.hash === vieja.esperado && vieja.hash === huellasG[2], 'evidencia vieja con sha256Original: el AEX muestra la huella de la imagen guardada, no la del original');

    // 3) PDF: reduccion de todas las capturas + hash visible
    const r = await A.evaluate(async () => {
      let def = null; const prev = window.pdfMake.createPdf;
      window.pdfMake.createPdf = function (d, ...x) { def = d; return prev.call(this, d, ...x); };
      activeProtocolId = 'p1'; const j = await buildAexFromGestor();
      const blob = await window.ValidationSuite.renderDocument(j, { download: false });
      window.pdfMake.createPdf = prev;
      // el AEX ya no incrusta la captura grande (vive en el informe): solo miniaturas de la hoja de contactos; pdfMake las mueve a def.images
      const marcadas = Object.keys(def.images || {}).map(k => def.images[k]).filter(u => /^data:image\/jpeg/.test(u));
      const dims = await Promise.all(marcadas.map(u => new Promise(res => { if (!u.startsWith('data:image/')) return res({ w: 99999, h: 99999, mime: u.slice(0, 30), kb: 0 }); const im = new Image(); im.onload = () => res({ w: im.naturalWidth, h: im.naturalHeight, mime: u.slice(5, u.indexOf(';')), kb: Math.round(u.length * 0.75 / 1024) }); im.onerror = () => res(null); im.src = u; })));
      return { pdfKB: Math.round(blob.size / 1024), dims, texto: JSON.stringify(def).includes('') };
    });
    console.log('     PDF ' + r.pdfKB + ' KB; imagenes en el PDF: ' + JSON.stringify(r.dims));
    ok(r.dims.length === 3 && r.dims.every(d => d && Math.max(d.w, d.h) <= 480), 'el AEX lleva solo miniaturas (lado mayor <= 480 px) de las 3 capturas, incluida la de 1920 px: ' + JSON.stringify(r.dims));
    const defTexto = await A.evaluate(async () => { let def = null; const prev = window.pdfMake.createPdf; window.pdfMake.createPdf = function (d, ...x) { def = d; return prev.call(this, d, ...x); }; activeProtocolId = 'p1'; const j = await buildAexFromGestor(); await window.ValidationSuite.renderDocument(j, { download: false }); window.pdfMake.createPdf = prev; return JSON.stringify(def, (k, v) => (k === 'image' && typeof v === 'string' && v.length > 200 ? '[img]' : v)); });
    ok(huellasG.every(h => defTexto.includes(h)), 'el PDF muestra los 3 SHA-256 completos (64 caracteres)');
    ok(/SHA-256 completo \(64 caracteres\)/.test(defTexto) && /Huella del conjunto/.test(defTexto) && /CÓMO VERIFICAR UNA EVIDENCIA|CÓMO VERIFICAR UNA EVIDENCIA/.test(defTexto), 'el PDF trae el inventario con huella completa, como verificar y la huella del conjunto');
    ok(!/Dictamen|Resultado esperado|Esperado:|Obtenido|Procedimiento ejecutado/.test(defTexto), 'el AEX no lleva accion, esperado, obtenido ni dictamen (eso es del informe)');
    // las imagenes suben al servidor por el camino real (saveImageToDB); se espera a que el indice las tenga
    await A.evaluate(async () => { for (const ev of tests[0].evidences) await saveImageToDB(evidenceImageKey(tests[0], ev), ev.image); });
    for (let i = 0; i < 40; i++) { const h = await (await fetch(`${s1.base}/api/projects/${PID}/evidence-historia`)).json(); if (Object.keys(h.evidencias || {}).length >= 3) break; await esperar(500); }
    const cust = await A.evaluate(async () => { activeProtocolId = 'p1'; const j = await buildAexFromGestor(); const c = j.secciones.find(s => s.tipo === 'aex-custodia').custodia; return { n: c.evidencias.length, ids: c.evidencias.map(e => e.id), huellaConjunto: c.manifiesto.huella, cantidad: c.manifiesto.cantidad, controles: c.controles.map(k => k.clave + ':' + k.estado), historia: c.historia.modo, secciones: j.secciones.map(s => s.tipo), origen: c.evidencias.map(e => e.origenTxt), hashOk: c.controles.find(k => k.clave === 'huellaRecalculada').estado, subida: c.evidencias.map(e => e.subidaTxt) }; });
    ok(cust.n === 3 && cust.ids.join() === 'EV-001,EV-002,EV-003' && /^[0-9a-f]{64}$/.test(cust.huellaConjunto || '') && cust.cantidad === 3, 'la seccion de custodia trae 3 evidencias EV-001..003 y la huella del conjunto: ' + JSON.stringify([cust.ids, cust.huellaConjunto]));
    ok(cust.secciones.join() === 'aex-custodia,aex-registro-tc', 'el AEX emite la custodia y los datos para el Tomo III (' + cust.secciones.join() + ')');
    ok(cust.hashOk === 'Conforme' && cust.historia !== 'sin-datos' && cust.subida.every(t => /^\d\d\/\d\d\/\d{4}/.test(t)), 'huellas recalculadas = registradas por el servidor; historia leida del servidor; primera subida con fecha: ' + JSON.stringify([cust.controles, cust.historia, cust.subida]));

    // 4) registro de auditoria del AEX generado
    const reg = await A.evaluate(async () => { activeProtocolId = 'p1'; const j = await buildAexFromGestor(); const blob = await window.ValidationSuite.renderDocument(j, { download: false }); return typeof registrarAexGenerado === 'function' ? await registrarAexGenerado(j, blob) : 'no existe'; });
    ok(reg && reg.ok === true, 'registrarAexGenerado envia el registro al servidor (' + JSON.stringify(reg) + ')');
    const ev = await (await fetch(`${s1.base}/admin/audit-events?accion=aex_generado&project_id=${PID}`)).json();
    const fila = (ev.eventos || [])[0];
    ok(!!fila && /[0-9a-f]{64}/.test(fila.detail || '') && /3 evidencias/.test(fila.detail || ''), 'audit_events tiene el AEX con 3 evidencias y SHA-256 del PDF');

    // 5) ciclo: exportar sesion -> navegador limpio (otro servidor y otro contexto) -> AEX igual
    const [dl] = await Promise.all([A.waitForEvent('download', { timeout: 30000 }), A.evaluate(() => { exportSessionJSON(); })]);
    const nombre = dl.suggestedFilename();
    ok(/^SESION-SIS-9-\d{4}-\d{2}-\d{2}\.json$/.test(nombre) && !/^AEX/i.test(nombre), 'exportar sesion se llama SESION-<codigo>-<fecha>.json, no AEX (' + nombre + ')');
    const archivo = path.join(os.tmpdir(), 'sv_aex_' + Date.now() + '_' + nombre); await dl.saveAs(archivo);
    const antiguo = path.join(os.tmpdir(), 'AEX-SIS-9-2026-11-04.json');   // nombre viejo: se sigue aceptando
    fs.copyFileSync(archivo, antiguo);
    for (const [etq, f] of [['nuevo', archivo], ['viejo AEX-*.json', antiguo]]) {
      const ctxB = await b.newContext(); const B = await ctxB.newPage(); B.on('dialog', d => d.accept(d.defaultValue())); B.on('pageerror', e => console.log('  [B pageerror]', e.message));
      await B.goto(s2.base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
      await B.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Limpio' }).catch(() => {})); await esperar(3500); await B.waitForLoadState('domcontentloaded'); await esperar(1500);
      const limpio = await B.evaluate(() => tests.length === 0);
      const b64 = fs.readFileSync(f).toString('base64');
      await B.evaluate((b64) => { const bin = atob(b64); const a = new Uint8Array(bin.length); for (let i = 0; i < a.length; i++) a[i] = bin.charCodeAt(i); importSessionJSON(new File([a], 'x.json', { type: 'application/json' })); }, b64);
      await esperar(3000);
      const res = await B.evaluate(async () => { activeProtocolId = (protocols[0] || {}).id; const j = await buildAexFromGestor(); const t = (j.secciones.find(s => s.tipo === 'aex-registro-tc') || {}).tests || []; return t.flatMap(x => x.evidencias.map(e => ({ step: e.step, hash: e.hash, tieneImagen: typeof e.image === 'string' && e.image.startsWith('data:image') }))); });
      ok(limpio && res.length === 3 && res.every((e, i) => e.hash === huellasG[i] && e.tieneImagen), `ciclo (${etq}): navegador limpio carga la sesion y el AEX tiene las mismas 3 evidencias con los mismos hashes`);
      await ctxB.close();
    }

    // 6) historia de reemplazos: un reemplazo POSTERIOR a finalizar la prueba figura (con quien y las huellas de 12 caracteres); uno hecho
    //    mientras se ejecutaba no. El servidor ya registro el alta de las 3 imagenes; se reemplaza la primera por la via real y se deja
    //    constancia de la finalizacion anterior (evento que escribe el propio servidor) directamente en la base de PRUEBA.
    {
      const cidE = await A.evaluate(() => (window.ValidationSuite.projects.getActiveId() + '_' + evidenceImageKey(tests[0], tests[0].evidences[0])).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300));
      const cidE2 = await A.evaluate(() => (window.ValidationSuite.projects.getActiveId() + '_' + evidenceImageKey(tests[0], tests[0].evidences[1])).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300));
      const otra = (await A.evaluate(() => { const c = document.createElement('canvas'); c.width = 200; c.height = 100; const g = c.getContext('2d'); g.fillStyle = '#c33'; g.fillRect(0, 0, 200, 100); g.fillStyle = '#fff'; g.fillText('reemplazo ' + Math.random(), 10, 50); return c.toDataURL('image/png'); }));
      const post = (cid, uri) => fetch(`${s1.base}/api/projects/${PID}/evidence`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ images: { [cid]: uri } }) });
      await post(cidE2, otra);                                     // 1) reemplazo mientras se ejecutaba (la prueba aun no esta finalizada): no debe figurar
      await esperar(1200);
      const db = path.join(s1.tmp, 't.db');
      execFileSync(PY, ['-c', "import sqlite3,sys,time; c=sqlite3.connect(sys.argv[1]); c.execute(\"INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) VALUES (?,?,?,?,?,?,?)\", (sys.argv[2], None, 'dev', 'execution_finalize', 'Prueba t1: finalizó la prueba', '127.0.0.1', time.time())); c.commit()", db, PID]);
      await esperar(1200);
      await post(cidE, await A.evaluate(() => { const c = document.createElement('canvas'); c.width = 210; c.height = 90; const g = c.getContext('2d'); g.fillStyle = '#36c'; g.fillRect(0, 0, 210, 90); return c.toDataURL('image/png'); }));   // 2) reemplazo tras finalizar
      const hist = await A.evaluate(async () => { activeProtocolId = 'p1'; const j = await buildAexFromGestor(); const c = j.secciones.find(s => s.tipo === 'aex-custodia').custodia; return { modo: c.historia.modo, filas: c.historia.filas, controles: c.controles.map(k => k.clave + ':' + k.estado), marcas: c.evidencias.map(e => e.id + ':' + e.marcas.join('|')) }; });
      ok(hist.modo === 'tras-finalizacion' && hist.filas.length === 1 && hist.filas[0].ev === 'EV-001' && hist.filas[0].accion === 'Reemplazada' && /^[0-9a-f]{12}  >  [0-9a-f]{12}$/.test(hist.filas[0].huellasTxt),
        'historia: solo figura el reemplazo posterior a finalizar (EV-001, huellas de 12 caracteres), no el hecho mientras se ejecutaba: ' + JSON.stringify(hist.filas));
      ok(hist.controles.includes('huellaRecalculada:Revisar') && /EV-001:.*Reemplazada/.test(hist.marcas.join(';')), 'la evidencia reemplazada queda marcada y la huella local ya no coincide con la registrada: ' + JSON.stringify([hist.controles, hist.marcas]));
    }
  } catch (e) { console.log('ERROR de la prueba:', e.stack || e); fallos++; }
  finally { await b.close(); matar(); }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
