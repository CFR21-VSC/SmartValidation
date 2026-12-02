// C1 — El delta no incluye packageDocs.
// ESTADO: HOY FALLA (defecto confirmado si fallan las aserciones marcadas [CORRECTO]).
// Por que: con base de delta vigente, el guardado envia POST /snapshot/delta, y computeDelta (js/storage-server.js)
// solo mira tests/groups/protocols/meta; el servidor tampoco escribe `documents` en la ruta delta. Un documento del
// paquete agregado o editado por A nunca llega a la tabla `documents` ni al snapshot que baja B.
// Esta prueba describe el comportamiento CORRECTO: pasara cuando el delta (o el guardado) lleve los documentos.
const H = require('./_helper.cjs');
const { ok, info, esperar, hasta } = H;

(async () => {
  const s = await H.iniciarServidor('c1');
  const b = await H.chromium.launch();
  try {
    // ---------- Escenario 1: A AGREGA un documento ----------
    const A = await (await b.newContext()).newPage();
    A.on('pageerror', e => info('[A pageerror] ' + e.message));
    const reqs = [];
    A.on('request', r => { if (r.method() === 'POST' && /\/snapshot(\/delta)?$/.test(r.url())) reqs.push(r.url().replace(s.base, '')); });
    const P1 = await H.crearProyectoEnApp(A, s.base, 'C1 agregar');
    ok(!!P1, 'A tiene proyecto activo ' + P1);
    const base1 = await A.evaluate((p) => window.VS.Storage.hasDeltaBase(p), P1);
    ok(base1, 'precondicion: A tiene base de delta vigente');
    reqs.length = 0;
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS.json' }); return saveToStorage(); }, H.docUrs('URS-DOC', ['URS-001', 'URS-002'], 'URS version 1'));
    await esperar(4000);
    info('envios de A tras agregar el documento: ' + JSON.stringify(reqs));
    const ruta = reqs.length ? reqs[reqs.length - 1] : '(ninguno)';
    info('ultima ruta usada: ' + ruta);

    const d1 = await hasta(async () => (await H.getJson(`${s.base}/api/projects/${P1}/documents/URS`)).status === 200, 6000);
    ok(!!d1, '[CORRECTO] el URS agregado por A esta en la tabla documents del servidor (GET /documents/URS = 200)');
    const sn1 = (await H.getJson(`${s.base}/api/projects/${P1}/snapshot`)).json.snapshot;
    const enSnap = (sn1.packageDocs || []).some(d => d.code === 'URS-DOC');
    ok(enSnap, '[CORRECTO] el snapshot del servidor lista el documento (packageDocs)');
    const B = await (await b.newContext()).newPage();
    await H.abrirEnNavegadorLimpio(B, s.base, P1);
    const bTiene = await B.evaluate(() => (window.packageDocs || []).some(d => d.code === 'URS-DOC' && d.data && d.data.secciones));
    ok(bTiene, '[CORRECTO] B (navegador limpio) recibe el documento con su contenido');

    // Control: un guardado COMPLETO (sin base de delta) si lleva el documento. No es parte del comportamiento correcto
    // a exigir; demuestra que la causa es la ruta delta.
    const rc = await A.evaluate(async (p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3'));
      const r = await window.VS.Storage.syncSnapshot(p, snap, 'C1 agregar'); return r && r.status; }, P1);
    const d1c = await hasta(async () => (await H.getJson(`${s.base}/api/projects/${P1}/documents/URS`)).status === 200, 5000);
    info(`CONTROL guardado completo -> HTTP ${rc}; documents/URS presente: ${!!d1c}`);

    // ---------- Escenario 2: A EDITA un documento que ya estaba sincronizado ----------
    const A2 = await (await b.newContext()).newPage();
    const reqs2 = [];
    A2.on('request', r => { if (r.method() === 'POST' && /\/snapshot(\/delta)?$/.test(r.url())) reqs2.push(r.url().replace(s.base, '')); });
    const P2 = await H.crearProyectoEnApp(A2, s.base, 'C1 editar');
    await A2.evaluate((d) => { addPackageDoc(d, { fileName: 'URS.json' }); return saveToStorage(); }, H.docUrs('URS-DOC', ['URS-001'], 'TITULO V1'));
    await esperar(3000);
    await A2.evaluate(async (p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3'));
      return window.VS.Storage.syncSnapshot(p, snap, 'C1 editar'); }, P2);   // guardado completo: deja v1 en el servidor
    const v1 = await hasta(async () => { const r = await H.getJson(`${s.base}/api/projects/${P2}/documents/URS`); return r.status === 200 ? r.json.document.json_data : null; }, 6000);
    ok(!!v1 && v1.includes('TITULO V1'), 'precondicion: el servidor tiene la v1 del documento');
    ok(await A2.evaluate((p) => window.VS.Storage.hasDeltaBase(p), P2), 'precondicion: A tiene base de delta vigente');
    reqs2.length = 0;
    await A2.evaluate(() => { const e = packageDocs.find(d => d.code === 'URS-DOC'); e.data.document.titleEs = 'TITULO V2 EDITADO'; e.data.secciones[0].filas.push(['URS-002', 'Requisito nuevo']); return saveToStorage(); });
    await esperar(4000);
    info('envios de A tras editar: ' + JSON.stringify(reqs2));
    const v2 = await hasta(async () => { const r = await H.getJson(`${s.base}/api/projects/${P2}/documents/URS`); return r.status === 200 && r.json.document.json_data.includes('TITULO V2') ? 1 : 0; }, 5000);
    ok(!!v2, '[CORRECTO] la edicion de A llega a documents (GET /documents/URS trae TITULO V2)');
    const B2 = await (await b.newContext()).newPage();
    await H.abrirEnNavegadorLimpio(B2, s.base, P2);
    const bTit = await B2.evaluate(() => { const e = (window.packageDocs || []).find(d => d.code === 'URS-DOC'); return e && e.data && e.data.document && e.data.document.titleEs; });
    info('B ve el titulo: ' + bTit);
    ok(bTit === 'TITULO V2 EDITADO', '[CORRECTO] B ve la edicion de A');
  } catch (e) { console.log('ERROR', e.stack || e.message); H.resumen(); process.exitCode = 1; }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); console.log(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  process.exit(H.resumen() ? 1 : 0);
})();
