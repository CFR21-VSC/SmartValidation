// C3 — `json_data` con dos formas: envuelta {type,code,version,title,data:{...contrato...}} cuando llega por snapshot,
// cruda (el contrato) cuando llega por PUT /documents/{type}.
// ESTADO: HOY FALLA. La prueba exige el comportamiento CORRECTO: el mismo documento, llegue por el camino que llegue,
// tiene la misma forma almacenada y TODOS los lectores lo entienden. Hoy el coherence-pack (motor de analitica) y el envio
// a Firmas solo entienden la forma cruda: con la envuelta no encuentran las secciones del documento.
// Cada forma se prueba contra un servidor aislado propio (un solo proyecto, asi la carga automatica de suite-ui es directa).
// El envio a Firmas se observa con un Firmas FALSO local (127.0.0.1, puerto libre) que solo captura lo que el servidor envia.
const http = require('http'), { execFileSync } = require('child_process'), path = require('path');
const H = require('./_helper.cjs');
const { ok, info, esperar, hasta } = H;
const J = { 'Content-Type': 'application/json' };
const COHERENCE_PY = path.resolve(H.SRV, '..', 'analytics-service', 'app', 'coherence_pack.py');

function firmasFalso() {
  return new Promise((res) => {
    const capturas = [];
    const srv = http.createServer((req, rs) => {
      let b = ''; req.on('data', c => b += c); req.on('end', () => {
        let j = null; try { j = JSON.parse(b); } catch (_) {}
        capturas.push({ method: req.method, url: req.url, body: j });
        rs.writeHead(200, { 'Content-Type': 'application/json' }); rs.end('{}');
      });
    });
    srv.listen(0, '127.0.0.1', () => res({ srv, capturas, url: 'http://127.0.0.1:' + srv.address().port }));
  });
}

// Corre el codigo real del motor de coherencia sobre lo que el servidor le pasaria (json.loads(json_data) por tipo).
function coherenciaDesdeBase(s, P) {
  const code = 'import sqlite3,sys,json,importlib.util; ' +
    'sp=importlib.util.spec_from_file_location("cp", sys.argv[3]); m=importlib.util.module_from_spec(sp); sp.loader.exec_module(m); ' +
    'c=sqlite3.connect(sys.argv[1]); docs={r[0]: json.loads(r[1]) for r in c.execute("SELECT doc_type,json_data FROM documents WHERE project_id=?", (sys.argv[2],))}; ' +
    'pk=m.build_coherence_pack(docs, sys.argv[2], "FRS"); print(json.dumps({"allUrs": pk.get("validReferenceIds",{}).get("allUrsIds")}))';
  return JSON.parse(execFileSync(H.PY, ['-I', '-c', code, s.db, P, COHERENCE_PY]).toString());
}

const tieneContrato = (e) => !!(e && e.data && Array.isArray(e.data.secciones) && e.data.secciones.length && e.data.document && e.data.document.code);

async function corrida(forma, b) {
  const f = await firmasFalso();
  process.env.SV_FIRMAS_URL = f.url;
  const s = await H.iniciarServidor('c3' + forma);
  const R = { forma };
  try {
    const A = await (await b.newContext()).newPage();
    A.on('pageerror', e => info('[A pageerror] ' + e.message));
    const P = await H.crearProyectoEnApp(A, s.base, 'C3 ' + forma);
    // Documento real del cliente -> snapshot completo (forma envuelta)
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS.json' }); return saveToStorage(); }, H.docUrs('URS-DOC', ['URS-001', 'URS-002'], 'URS caso real'));
    await esperar(3000);
    await A.evaluate(async (p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3')); return window.VS.Storage.syncSnapshot(p, snap, 'C3'); }, P);
    await hasta(async () => (await H.getJson(`${s.base}/api/projects/${P}/documents/URS`)).status === 200, 6000);
    if (forma === 'put') {   // lo pisa el camino del editor / PUT: contenido crudo (el snapshot sigue listando el documento)
      const r = await H.getJson(`${s.base}/api/projects/${P}/documents/URS`, { method: 'PUT', headers: J, body: JSON.stringify(H.docUrs('URS-DOC', ['URS-001', 'URS-002'], 'URS caso real')) });
      if (r.status !== 200) throw new Error('PUT fallo ' + r.status);
    }
    const g = (await H.getJson(`${s.base}/api/projects/${P}/documents/URS`)).json.document;
    R.claves = Object.keys(g.content).sort().join(',');
    info(`[${forma}] claves de primer nivel de json_data: ${R.claves}`);

    // (1) GET /documents/{type} + carga de proyecto de suite-ui.js
    const C = await (await b.newContext()).newPage(); C.on('dialog', d => d.dismiss().catch(() => {}));
    await C.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
    await C.evaluate(() => window.vsAutoLoadProjectDocs()); await esperar(1500);
    R.suiteUi = await C.evaluate((fn) => { const e = (window.packageDocs || []).find(d => d.type === 'URS'); return eval('(' + fn + ')')(e); }, tieneContrato.toString());
    // (2) rehidratacion de projects-manager (navegador limpio, via switchTo)
    const D = await (await b.newContext()).newPage();
    await H.abrirEnNavegadorLimpio(D, s.base, P);
    R.rehidrata = await D.evaluate((fn) => { const e = (window.packageDocs || []).find(d => d.type === 'URS'); return eval('(' + fn + ')')(e); }, tieneContrato.toString());
    // (3) coherence-pack. Analitica fuera de linea (puerto 8765 vedado): se corre el codigo real del motor sobre las filas
    const cp = await H.getJson(`${s.base}/api/projects/${P}/coherence-pack?for=FRS`);
    info(`[${forma}] GET coherence-pack del servidor -> HTTP ${cp.status} (503 esperado: analitica no levantada)`);
    const coh = coherenciaDesdeBase(s, P);
    R.coherencia = Array.isArray(coh.allUrs) && coh.allUrs.includes('URS-001') && coh.allUrs.includes('URS-002');
    info(`[${forma}] el motor de coherencia ve los URS: ${JSON.stringify(coh.allUrs)}`);
    // (4) envio a Firmas: el servidor reenvia json_data tal cual; se captura con el Firmas falso
    f.capturas.length = 0;
    const sf = await H.getJson(`${s.base}/api/projects/${P}/documents/URS/send-to-firmas`, { method: 'POST', headers: J, body: '{}' });
    const cap = f.capturas.find(c => /\/documents\/URS$/.test(c.url) && c.method === 'PUT');
    const jd = cap && cap.body && cap.body.json_data;
    R.firmas = !!(jd && Array.isArray(jd.secciones) && jd.secciones.length && jd.document && jd.document.code);
    info(`[${forma}] send-to-firmas HTTP ${sf.status}; Firmas recibe json_data con claves: ${jd ? Object.keys(jd).sort().join(',') : '(nada)'}`);
    // (5) doc_status del listado de proyectos (lee la columna status, no el contenido)
    const pl = (await H.getJson(`${s.base}/api/projects`)).json;
    const pr = (pl.projects || []).find(x => x.id === P);
    R.docStatus = !!(pr && pr.doc_status && pr.doc_status.URS);
    info(`[${forma}] doc_status: ${JSON.stringify(pr && pr.doc_status)}`);
  } finally {
    H.detener(s); f.srv.close(); delete process.env.SV_FIRMAS_URL;
    info('servidor ' + forma + ' detenido: ' + (await H.verificarMuerto(s)));
  }
  return R;
}

(async () => {
  const b = await H.chromium.launch();
  let W, Rw;
  try {
    W = await corrida('snapshot', b);
    Rw = await corrida('put', b);
  } catch (e) { console.log('ERROR', e.stack || e.message); process.exitCode = 1; }
  finally { await b.close(); }
  if (W && Rw) {
    console.log('\nTABLA  lector | envuelta (snapshot) | cruda (PUT)');
    for (const [k, n] of [['suiteUi', 'GET documents + suite-ui (carga de proyecto)'], ['rehidrata', 'projects-manager _rehydratePackageDocs'], ['coherencia', 'coherence-pack (motor de analitica)'], ['firmas', 'envio a Firmas (_bridge_push_document)'], ['docStatus', 'doc_status (listado)']])
      console.log(`  ${n}: ${W[k] ? 'tolera' : 'FALLA'} | ${Rw[k] ? 'tolera' : 'FALLA'}`);
    console.log('');
    ok(W.claves === Rw.claves, '[CORRECTO] la forma almacenada es la misma por ambos caminos (' + W.claves + ' vs ' + Rw.claves + ')');
    ok(W.suiteUi && Rw.suiteUi, '[CORRECTO] suite-ui carga ambas formas');
    ok(W.rehidrata && Rw.rehidrata, '[CORRECTO] _rehydratePackageDocs lee ambas formas');
    ok(W.coherencia && Rw.coherencia, '[CORRECTO] el coherence-pack ve los IDs con ambas formas');
    ok(W.firmas && Rw.firmas, '[CORRECTO] Firmas recibe el contrato (secciones/document) con ambas formas');
    ok(W.docStatus && Rw.docStatus, '[CORRECTO] doc_status funciona con ambas formas');
  }
  process.exit(H.resumen() ? 1 : 0);
})();
