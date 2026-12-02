// C4 — El servidor indexa por tipo y el cliente por codigo (PIQ-MOD01 y PIQ-MOD02 son dos documentos del mismo tipo PIQ).
// ESTADO: HOY FALLA. La prueba exige el comportamiento CORRECTO: dos documentos del mismo tipo con distinto code sobreviven
// los dos en el servidor y un navegador limpio recupera CADA UNO con su propio contenido.
// Por que falla: `documents` tiene UNIQUE(project_id, doc_type) y el guardado completo hace upsert por id "<proyecto>_<tipo>":
// el ultimo documento pisa al anterior. El snapshot conserva la lista de los dos (sin contenido) y la rehidratacion pide
// el contenido por tipo, asi que el navegador limpio muestra los dos titulos pero con el contenido del que gano.
// Nota: el guardado completo se fuerza a mano porque la via delta no envia documentos (ver C1).
const H = require('./_helper.cjs');
const { ok, info, esperar, hasta } = H;

const piq = (code, tcs, titulo) => ({ type: 'PIQ', document: { code, version: '1.0', status: 'draft', titleEs: titulo },
  secciones: [{ id: 's1', titulo: 'Casos de prueba', tipo: 'tcs', tcs: tcs.map(t => ({ tcId: t, titulo: 'Caso ' + t })) }],
  controlCambios: [], matrizAprobaciones: [], trazabilidad: { recibeDe: [], alimentaA: [] } });

(async () => {
  const s = await H.iniciarServidor('c4');
  const b = await H.chromium.launch();
  try {
    const A = await (await b.newContext()).newPage();
    A.on('pageerror', e => info('[A pageerror] ' + e.message));
    const P = await H.crearProyectoEnApp(A, s.base, 'C4 colision');
    ok(!!P, 'A tiene proyecto activo ' + P);
    await A.evaluate(([d1, d2]) => { addPackageDoc(d1, { fileName: 'PIQ-MOD01.json' }); addPackageDoc(d2, { fileName: 'PIQ-MOD02.json' }); return saveToStorage(); },
      [piq('PIQ-MOD01', ['TC-IQ-001', 'TC-IQ-002'], 'Protocolo IQ modulo 1'), piq('PIQ-MOD02', ['TC-IQ-003', 'TC-IQ-004'], 'Protocolo IQ modulo 2')]);
    ok(await A.evaluate(() => packageDocs.filter(d => d.type === 'PIQ').length === 2), 'A tiene los dos PIQ en packageDocs (PIQ-MOD01 y PIQ-MOD02)');
    await esperar(3000);
    // guardado completo (primera sincronizacion / reintento): es el unico camino que escribe `documents`
    const rc = await A.evaluate(async (p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3')); const r = await window.VS.Storage.syncSnapshot(p, snap, 'C4'); return r && r.status; }, P);
    info('guardado completo -> HTTP ' + rc);
    await hasta(async () => (await H.getJson(`${s.base}/api/projects/${P}/documents/PIQ`)).status === 200, 6000);

    // ---- lo que quedo en el servidor ----
    const filas = H.sql(s, 'SELECT doc_type, json_data FROM documents WHERE project_id=?', [P]);
    info('filas en documents: ' + filas.map(f => f.doc_type).join(', ') + ' (' + filas.length + ')');
    const gana = filas.map(f => JSON.parse(f.json_data)).filter(j => j.type === 'PIQ').map(j => j.code);
    info('codigo del PIQ que quedo en documents: ' + JSON.stringify(gana));
    const todo = filas.map(f => f.json_data).join('\n');
    ok(todo.includes('TC-IQ-001') && todo.includes('TC-IQ-002'), '[CORRECTO] los casos de prueba de PIQ-MOD01 (TC-IQ-001/002) estan en el servidor');
    ok(todo.includes('TC-IQ-003') && todo.includes('TC-IQ-004'), '[CORRECTO] los casos de prueba de PIQ-MOD02 (TC-IQ-003/004) estan en el servidor');
    const sn = (await H.getJson(`${s.base}/api/projects/${P}/snapshot`)).json.snapshot;
    const lista = (sn.packageDocs || []).filter(d => d.type === 'PIQ').map(d => d.code);
    info('el snapshot del servidor lista (sin contenido): ' + JSON.stringify(lista));

    // ---- navegador limpio ----
    const B = await (await b.newContext()).newPage();
    await H.abrirEnNavegadorLimpio(B, s.base, P);
    const vistos = await B.evaluate(() => (window.packageDocs || []).filter(d => d.type === 'PIQ').map(d => ({
      code: d.code, dataCode: d.data && d.data.document && d.data.document.code,
      tcs: d.data && d.data.secciones ? d.data.secciones.flatMap(x => (x.tcs || []).map(t => t.tcId)) : [] })));
    info('B (navegador limpio) ve: ' + JSON.stringify(vistos));
    ok(vistos.length === 2, '[CORRECTO] B recupera los dos documentos PIQ (' + vistos.length + ')');
    ok(vistos.length > 0 && vistos.every(v => v.dataCode === v.code), '[CORRECTO] cada documento de B trae su PROPIO contenido (el codigo del contenido coincide con el de la entrada)');
    const m1 = vistos.find(v => v.code === 'PIQ-MOD01');
    ok(!!m1 && m1.tcs.includes('TC-IQ-001'), '[CORRECTO] B ve los casos TC-IQ-001/002 dentro de PIQ-MOD01');
  } catch (e) { console.log('ERROR', e.stack || e.message); process.exitCode = 1; }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); console.log(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  process.exit(H.resumen() ? 1 : 0);
})();
