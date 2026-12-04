// Panel de analisis y bloqueo de coherencia en la pagina clasica, con el motor dentro del servidor.
// Servidor aislado (base y carpeta temporales; puerto SV_PUERTO, por defecto 11361; nunca 11294/11295),
// un solo navegador headless. Casos:
//  (a) el panel habla siempre con /api/analytics (nunca con otro puerto) y no existe el estado "Motor offline";
//  (b) sin documentos analizables: mensaje propio "Todavia no hay documentos para analizar" (no un resultado con problemas);
//  (c) blockingIssues arriba, en lista, con el texto escapado;
//  (d) un error del servidor se muestra como mensaje comun, con el texto del servidor;
//  (f) pestaña "Coherencia del paquete": avisos agrupados por tipo, texto escapado, severidad por lista permitida;
//  (e) crear un documento nuevo con bloqueos: ventana propia con la lista (no el aviso de conflicto de version),
//      el documento queda "sin guardar" y no se reintenta solo.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), path = require('path');
const H = require('../defectos/_helper.cjs');
const { ok, info, esperar, hasta } = H;

async function iniciar() {
  const port = Number(process.env.SV_PUERTO || 11361);
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido ' + port);
  fs.mkdirSync(H.TMP_BASE, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(H.TMP_BASE, 'motor_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp, DATABASE_URL: '',
    FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const proc = spawn(H.PY, ['-u', 'server.py', String(port)], { cwd: H.SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) return { proc, port, base, tmp }; } catch (_) {} await esperar(300); }
  H.detener({ proc, port });
  throw new Error('el servidor no arranco; ver ' + path.join(tmp, 'server.log'));
}

const textoBody = (p) => p.evaluate(() => document.getElementById('anaBody').innerText);

(async () => {
  const s = await iniciar();
  const b = await H.chromium.launch();
  try {
    const ctx = await b.newContext({ acceptDownloads: true });
    const A = await ctx.newPage();
    A.on('pageerror', e => info('[pageerror] ' + e.message));
    const pedidos = [];
    A.on('request', r => pedidos.push(r.url()));
    const P = await H.crearProyectoEnApp(A, s.base, 'Planilla de estabilidad');
    ok(!!P, 'hay proyecto activo ' + P);

    // ---- (a) / (b): proyecto con un documento que el motor no analiza -> NO_DATA ----
    await A.evaluate(() => { addPackageDoc({ type: 'VP', document: { code: 'VP-001', version: '1.0', status: 'draft', titleEs: 'Plan' }, secciones: [] }, { fileName: 'VP-001.json' }); });
    await A.evaluate(() => window.openComparisonMatrix());
    await A.waitForSelector('#anaModal', { state: 'visible' });
    ok(await A.locator('#anaPing').count() === 0, '(a) no hay indicador de motor activo/offline');
    ok(!(await A.evaluate(() => document.getElementById('anaModal').innerText)).match(/offline/i), '(a) el panel no dice "offline"');
    await A.click('#anaBtnAnalyze');
    await hasta(async () => /Todav/.test(await textoBody(A)), 15000);
    const t1 = await textoBody(A);
    ok(/Todavía no hay documentos para analizar/.test(t1), '(b) NO_DATA: "Todavía no hay documentos para analizar" -> ' + t1.slice(0, 120));
    ok(await A.evaluate(() => getComputedStyle(document.getElementById('anaScoreBar')).display === 'none'), '(b) NO_DATA no dibuja el circulo rojo de un resultado con problemas');
    ok(pedidos.some(u => u.endsWith('/api/analytics/analyze')), '(a) llamo a /api/analytics/analyze del mismo servidor');
    ok(!pedidos.some(u => /:8765/.test(u)), '(a) ningun pedido al puerto 8765');

    // ---- (c) blockingIssues arriba, con el texto escapado ----
    const resultado = {
      projectId: P, status: 'GAPS_FOUND', score: 40, summary: 'Resumen de prueba',
      traceability: { ursTotal: 2, ursWithTC: 1, ursCoverage: 50, orphanedURS: ['URS-002'], orphanedTC: [], risksMitigated: 0, risksTotal: 0, unmitigatedRisks: [], tcByPhase: { IQ: 0, OQ: 1, PQ: 0 } },
      matrix: [], gaps: [], coherenceIssues: [], cascadeIssues: [], regMatrix: [], executionGaps: [],
      blockingIssues: [
        { tipo: 'id_mal_formado', documento: 'URS', valor: 'URS-1', sugerencia: 'URS-001' },
        { tipo: 'id_duplicado', documento: 'RA', valor: '<img src=x onerror=window.__xss=1>', sugerencia: null },
      ],
    };
    await A.route('**/api/analytics/analyze', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(resultado) }));
    await A.click('#anaBtnAnalyze');
    await hasta(() => A.locator('#anaBlocking li').count().then(n => n === 2), 8000);
    const cab = await A.evaluate(() => { const e = document.getElementById('anaBlocking'); return e ? e.innerText : ''; });
    ok(/Esto frena la generación del próximo documento/.test(cab), '(c) encabezado "Esto frena la generación del próximo documento": ' + cab.slice(0, 90));
    ok(await A.locator('#anaBlocking li').count() === 2, '(c) una linea por bloqueo');
    ok(/URS-1/.test(cab) && /URS-001/.test(cab), '(c) dice cual esta mal y cual deberia ser');
    ok(await A.evaluate(() => !window.__xss && !document.querySelector('#anaBlocking img')), '(c) el texto va escapado (sin <img> ni script)');
    ok(await A.evaluate(() => { const bl = document.getElementById('anaBlocking'), tb = document.querySelector('#anaModal .ana-toolbar'); return !!(bl.compareDocumentPosition(tb) & Node.DOCUMENT_POSITION_FOLLOWING); }), '(c) la lista esta arriba de las pestañas');
    await A.unroute('**/api/analytics/analyze');

    // ---- (d) error del servidor: mensaje comun ----
    await A.route('**/api/analytics/analyze', route => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ ok: false, error: 'El motor de análisis no pudo procesar los documentos.' }) }));
    await A.click('#anaBtnAnalyze');
    await hasta(async () => /no pudo procesar/.test(await textoBody(A)), 8000);
    const t3 = await textoBody(A);
    ok(/Error al analizar: El motor de análisis no pudo procesar los documentos/.test(t3), '(d) error comun con el texto del servidor: ' + t3.slice(0, 120));
    ok(await A.locator('#anaBlocking:visible').count() === 0, '(d) el error no deja la lista de bloqueos de antes');
    await A.unroute('**/api/analytics/analyze');
    await A.evaluate(() => window.closeComparisonMatrix());

    // ---- (e) crear un documento nuevo con bloqueos previos ----
    const avisos = [];
    await A.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS-001.json' }); return saveToStorage(); }, H.docUrs('URS-001', ['URS-001', 'URS-3'], 'Requisitos de la planilla'));
    const u = await H.getJson(`${s.base}/api/projects/${P}/documents/URS?code=URS-001`);
    ok(u.status === 200, '(e) el primer documento (URS con un id mal escrito, URS-3) se guarda: HTTP ' + u.status);
    await A.evaluate(() => { addPackageDoc({ type: 'RA', document: { code: 'RA-001', version: '1.0', status: 'draft', titleEs: 'Riesgos' }, secciones: [] }, { fileName: 'RA-001.json' }); return saveToStorage(); });
    await A.waitForSelector('#coherenciaBloqueosCerrar', { timeout: 10000 });
    const vent = await A.evaluate(() => document.querySelector('.drp-dialog-docs').innerText);
    ok(/No se creó el documento «RA-001»/.test(vent), '(e) la ventana dice que no se creo RA-001');
    ok(/Esto frena la generación del próximo documento/.test(vent) && /«URS-3» está mal escrito en URS; debería ser «URS-003»/.test(vent), '(e) la ventana lista el problema: ' + vent.replace(/\s+/g, ' ').slice(0, 220));
    const av = await A.evaluate(() => window.__avisos);
    ok(!av.some(m => m.includes('Otra persona guardó')), '(e) NO sale el aviso de conflicto de version: ' + JSON.stringify(av));
    ok(av.some(m => m.includes('No se pudo guardar «RA-001»') && /identificadores mal formados o duplicados/.test(m)), '(e) el aviso comun tiene su propio motivo: ' + JSON.stringify(av));
    await A.click('#coherenciaBloqueosCerrar');
    const ra = await H.getJson(`${s.base}/api/projects/${P}/documents/RA?code=RA-001`);
    ok(ra.status === 404, '(e) el RA no se guardo en el servidor (HTTP ' + ra.status + ')');
    ok(await A.locator('#docsSinGuardarBtn').count() === 1, '(e) queda el boton "documentos sin guardar"');
    let puts = 0; A.on('request', r => { if (r.method() === 'PUT' && /\/documents\//.test(r.url())) puts++; });
    await A.evaluate(() => saveToStorage()); await A.evaluate(() => saveToStorage()); await esperar(600);
    ok(puts === 0, '(e) no se reintenta solo mientras no cambie nada (' + puts + ' PUT)');

    // corregir el URS destraba la creacion del RA
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS-001.json' }); return saveToStorage(); }, H.docUrs('URS-001', ['URS-001', 'URS-002', 'URS-003'], 'Requisitos de la planilla'));
    await A.evaluate(() => { const e = packageDocs.find(d => d.code === 'RA-001'); e.data.document.titleEs = 'Riesgos corregido'; return saveToStorage(); });
    const ra2 = await hasta(async () => (await H.getJson(`${s.base}/api/projects/${P}/documents/RA?code=RA-001`)).status === 200, 8000);
    ok(!!ra2, '(e) corregido el URS, el RA se crea');

    // ---- (f) "Coherencia del paquete": avisos agrupados por tipo, escapados, con severidad por lista permitida ----
    const hostil = '<img src=x onerror=window.__xss2=1>';
    const base = { projectId: P, status: 'OK', score: 90, summary: 'ok',
      traceability: { ursTotal: 1, ursWithTC: 1, ursCoverage: 100, orphanedURS: [], orphanedTC: [], risksMitigated: 0, risksTotal: 0, unmitigatedRisks: [], tcByPhase: { IQ: 0, OQ: 1, PQ: 0 } },
      matrix: [], gaps: [], coherenceIssues: [], cascadeIssues: [], regMatrix: [], executionGaps: [], blockingIssues: [] };
    const hallazgo = (tipo, sev, extra) => Object.assign({ tipo, severidad: sev, documentos: ['IIQ-001'], ubicacion: 'document.extras', encontrado: 'x', esperado: 'y', mensaje: 'Mensaje de prueba' }, extra || {});
    const conAvisos = Object.assign({}, base, { coherenciaPaquete: {
      hallazgos: [
        hallazgo('version-sistema-distinta', 'MAYOR', { mensaje: 'La versión del sistema en URS-001 dice "1.0".' }),
        hallazgo('version-sistema-distinta', 'MAYOR', { documentos: ['RA-001'] }),
        hallazgo('fecha-aprobacion-incompleta', 'INFO'),
        hallazgo('tipo-que-no-conozco-<b>', 'GRAVISIMA" onclick="window.__xss2=1', { mensaje: hostil, ubicacion: hostil, encontrado: hostil, esperado: hostil, documentos: [hostil] }),
      ],
      notas: ['Nota <b>con html</b>'], alcance: { verificado: ['version y categoria GAMP'], noVerificado: ['Parámetros técnicos iguales en todos los documentos.'] }, penalizacion: 5 } });
    let cuerpoPedido = null;
    await A.route('**/api/analytics/analyze', route => { cuerpoPedido = route.request().postData(); route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(conAvisos) }); });
    await A.evaluate(() => { addPackageDoc({ type: 'VP', document: { code: 'VP-002', version: '1.0', status: 'draft', titleEs: 'Segundo plan' }, secciones: [] }, { fileName: 'VP-002.json' }); });
    await A.evaluate(() => window.openComparisonMatrix());
    await A.click('#anaBtnAnalyze');
    await A.waitForSelector('#anaModal .ana-tab[data-tab="paquete"]', { state: 'visible' });
    const claves = Object.keys(JSON.parse(cuerpoPedido).documents);
    ok(claves.includes('vp') && claves.includes('vp-2'), '(g) un segundo documento del mismo tipo viaja como "vp-2" y no pisa al primero: ' + claves.join(','));
    await A.click('#anaModal .ana-tab[data-tab="paquete"]');
    const tp = await textoBody(A);
    ok(/Versión del sistema distinta entre documentos \(2\)/.test(tp), '(f) agrupa por tipo con la cantidad: ' + tp.replace(/\s+/g, ' ').slice(0, 160));
    ok(/Fechas de aprobación incompletas/.test(tp) && /MAYOR/.test(tp) && /INFO/.test(tp), '(f) muestra la severidad de cada aviso');
    ok(/no frenan la generación/.test(tp), '(f) aclara que son avisos que no frenan nada');
    ok(/Lo que esta revisión no verifica/.test(tp) && /Nota <b>con html<\/b>/.test(tp), '(f) muestra alcance y notas como texto');
    ok((await A.evaluate(() => !window.__xss2 && !document.querySelector('#anaBody img'))) && tp.includes('<img src=x onerror'), '(f) el texto del motor va escapado (se ve como texto, sin <img>)');
    const clases = await A.evaluate(() => Array.from(document.querySelectorAll('#anaBody .paq-card')).map(e => e.className));
    ok(clases.length === 4 && clases.every(c => /\b(MAYOR|MENOR|INFO)\b/.test(c) && !/GRAVISIMA|onclick/.test(c)), '(f) la severidad sale de una lista permitida: ' + JSON.stringify(clases));
    ok(await A.evaluate(() => !document.querySelector('#anaBody [onclick]')), '(f) ningun atributo de evento en el DOM');
    await A.route('**/api/analytics/analyze', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(base) }));
    await A.click('#anaBtnAnalyze');
    await hasta(async () => /Sin avisos de coherencia del paquete/.test(await textoBody(A)), 8000);
    ok(/Sin avisos de coherencia del paquete/.test(await textoBody(A)), '(f) sin avisos (respuesta sin el campo) muestra el mensaje de vacio');
    await A.unroute('**/api/analytics/analyze');
    await A.evaluate(() => window.closeComparisonMatrix());
  } catch (e) {
    console.log('FALLA con excepcion: ' + (e && e.stack || e));
    H.ok(false, 'excepcion');
  } finally {
    await b.close().catch(() => {});
    H.detener(s);
  }
  process.exit(H.resumen() ? 1 : 0);
})();
