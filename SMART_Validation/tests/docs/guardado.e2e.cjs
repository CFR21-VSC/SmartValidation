// Guardado y sincronizacion de documentos en la pagina clasica (Task 9 del plan guardado-documentos).
// Servidor aislado (tests/defectos/_helper.cjs), navegadores reales por Playwright. No toca el puerto 11294.
// Casos: (a) conflicto entre dos navegadores, (b) sin red, (c) traer cambios en <= 20 s, (d) borrar,
// (e) rescate / adopcion / alta de copias locales sin serverRev, (f) "Cargar paquete" HLRA, (g) dos PIQ,
// (h) tipo desconocido, (i) sesion vencida (401) sin perder lo local.
const path = require('path'), fs = require('fs');
const H = require('../defectos/_helper.cjs');
const { ok, info, esperar, hasta } = H;
const FIX = path.join(__dirname, '..', '..', 'js', 'validation-suite', 'fixtures');

const piq = (code, tcs, titulo) => ({ type: 'PIQ', document: { code, version: '1.0', status: 'draft', titleEs: titulo },
  secciones: [{ id: 's1', titulo: 'Casos de prueba', tipo: 'tcs', tcs: tcs.map(t => ({ tcId: t, titulo: 'Caso ' + t })) }],
  controlCambios: [], matrizAprobaciones: [], trazabilidad: { recibeDe: [], alimentaA: [] } });

async function espiar(p) {
  await p.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
}
const avisos = (p) => p.evaluate(() => window.__avisos || []);

(async () => {
  const s = await H.iniciarServidor('guardado');
  const b = await H.chromium.launch();
  const api = (u, init) => H.getJson(s.base + u, init);
  try {
    // ---- preparacion: A crea el proyecto y guarda URS-001 ----
    const ctxA = await b.newContext({ acceptDownloads: true });
    const A = await ctxA.newPage();
    A.on('pageerror', e => info('[A pageerror] ' + e.message));
    const P = await H.crearProyectoEnApp(A, s.base, 'Guardado docs');
    ok(!!P, 'A tiene proyecto activo ' + P);
    await espiar(A);
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS-001.json' }); return saveToStorage(); }, H.docUrs('URS-001', ['URS-001'], 'Titulo original'));
    const g0 = await api(`/api/projects/${P}/documents/URS?code=URS-001`);
    ok(g0.status === 200, 'URS-001 llego al servidor por saveToStorage (HTTP ' + g0.status + ')');
    const marcas = await A.evaluate(() => { const e = packageDocs.find(d => d.code === 'URS-001'); return { r: e.serverRev, c: e.serverCode, h: !!e.serverHash }; });
    ok(marcas.r >= 1 && marcas.c === 'URS-001' && marcas.h, 'la entrada local quedo con serverRev/serverCode/serverHash ' + JSON.stringify(marcas));
    const enLS = await A.evaluate(() => JSON.parse(localStorage.getItem('vscTestsData_v3')).packageDocs.find(d => d.code === 'URS-001').serverRev);
    ok(enLS >= 1, 'las marcas tambien quedaron en vscTestsData_v3 (' + enLS + ')');

    // snapshot completo: packageDocs solo como indice {type, code}
    let cuerpoSnap = null;
    A.on('request', r => { if (/\/snapshot(\/delta)?$/.test(r.url()) && r.method() === 'POST') cuerpoSnap = r.postData(); });
    await A.evaluate((p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3')); return window.VS.Storage.syncSnapshot(p, snap, 'Guardado docs'); }, P);
    await esperar(500);
    let idx = null;
    try { idx = JSON.parse(cuerpoSnap).snapshot.packageDocs; } catch (_) {}
    ok(Array.isArray(idx) && idx.length >= 1 && idx.every(e => Object.keys(e).sort().join() === 'code,type'), 'el snapshot lleva packageDocs solo como indice {type, code}: ' + JSON.stringify(idx));

    // ---- (a) conflicto ----
    const ctxB = await b.newContext({ acceptDownloads: true });
    const B = await ctxB.newPage();
    B.on('pageerror', e => info('[B pageerror] ' + e.message));
    await H.abrirEnNavegadorLimpio(B, s.base, P);
    const bVe = await B.evaluate(() => (window.packageDocs || []).map(d => d.code + '@' + d.serverRev));
    ok(bVe.some(x => x.startsWith('URS-001@')), '(navegador limpio) B baja URS-001 por la API de documentos: ' + JSON.stringify(bVe));
    await espiar(B);
    let putsB = 0;
    B.on('request', r => { if (r.method() === 'PUT' && /\/documents\//.test(r.url())) putsB++; });
    await A.evaluate(() => { packageDocs.find(d => d.code === 'URS-001').data.document.titleEs = 'Titulo de A'; return saveToStorage(); });
    await B.evaluate(() => { packageDocs.find(d => d.code === 'URS-001').data.document.titleEs = 'Titulo de B'; return saveToStorage(); });
    const tituloSrv = async () => ((await api(`/api/projects/${P}/documents/URS?code=URS-001`)).json.document.content || {}).document.titleEs;
    ok(await tituloSrv() === 'Titulo de A', '(a) el servidor conserva lo de A: ' + await tituloSrv());
    const avB = await avisos(B);
    ok(avB.some(m => m.includes('Otra persona guardó')), '(a) B ve el aviso "Otra persona guardó": ' + JSON.stringify(avB));
    const antes = putsB;
    await B.evaluate(() => saveToStorage()); await B.evaluate(() => saveToStorage());
    ok(putsB === antes, '(a) dos saveToStorage mas de B no generan ningun PUT (' + (putsB - antes) + ')');
    const avB2 = (await avisos(B)).filter(m => m.includes('Otra persona guardó'));
    ok(avB2.length === 1, '(a) el aviso aparece una sola vez por documento (' + avB2.length + ')');
    ok(await B.evaluate(() => packageDocs.find(d => d.code === 'URS-001').data.document.titleEs) === 'Titulo de B', '(a) lo de B sigue en su copia local (no se pierde)');

    // ---- (b) sin red ----
    await A.route(/\/api\/projects\/[^/]+\/documents\//, route => (route.request().method() === 'PUT' ? route.abort() : route.continue()));
    await A.evaluate(() => { packageDocs.find(d => d.code === 'URS-001').data.document.titleEs = 'Titulo sin red'; return saveToStorage(); });
    const avA = await avisos(A);
    ok(avA.some(m => m.includes('No se pudo guardar')), '(b) aviso "No se pudo guardar": ' + JSON.stringify(avA.slice(-2)));
    ok(await tituloSrv() === 'Titulo de A', '(b) el servidor no cambio');
    await A.unroute(/\/api\/projects\/[^/]+\/documents\//);
    let putOk = null;
    A.on('response', r => { if (r.request().method() === 'PUT' && /\/documents\//.test(r.url())) putOk = r.status(); });
    // Con espera creciente, otro autoguardado enseguida NO repite el pedido; "Reintentar ahora" de la lista si.
    await A.evaluate(() => saveToStorage());
    await esperar(500);
    ok(putOk === null, '(b) otro autoguardado enseguida no repite el PUT (espera creciente)');
    await A.locator('#docsSinGuardarBtn').dispatchEvent('click');
    await A.waitForSelector('.drp-dialog-docs');
    await A.getByRole('button', { name: 'Reintentar ahora' }).dispatchEvent('click');
    await hasta(async () => (await tituloSrv()) === 'Titulo sin red', 6000);
    await A.getByRole('button', { name: 'Cerrar' }).dispatchEvent('click');
    ok(putOk === 200 && await tituloSrv() === 'Titulo sin red', '(b) al volver la red, "Reintentar ahora" hace PUT 200 y el servidor tiene el cambio (PUT ' + putOk + ')');

    // ---- (c) traer cambios sin recargar (<= 20 s) ----
    const ctxD = await b.newContext({ acceptDownloads: true });
    const D = await ctxD.newPage();
    await H.abrirEnNavegadorLimpio(D, s.base, P);
    const cur = (await api(`/api/projects/${P}/documents/URS?code=URS-001`)).json.document;
    const nuevo = JSON.parse(JSON.stringify(cur.content)); nuevo.document.titleEs = 'Titulo por API directa';
    const put = await api(`/api/projects/${P}/documents/URS?code=URS-001`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: nuevo, expectedRev: cur.rev }) });
    ok(put.status === 200 && put.json.ok, '(c) PUT directo a la API (HTTP ' + put.status + ')');
    const t0 = Date.now();
    const llego = await hasta(() => D.evaluate(() => (packageDocs.find(d => d.code === 'URS-001') || { data: { document: {} } }).data.document.titleEs === 'Titulo por API directa'), 22000, 500);
    ok(!!llego, '(c) D trae el titulo nuevo sin recargar en ' + Math.round((Date.now() - t0) / 1000) + ' s (<= 20)');

    // ---- (g) dos PIQ ----
    await A.evaluate(([d1, d2]) => { addPackageDoc(d1, { fileName: 'PIQ-MOD01.json' }); addPackageDoc(d2, { fileName: 'PIQ-MOD02.json' }); return saveToStorage(); },
      [piq('PIQ-MOD01', ['TC-IQ-001'], 'IQ modulo 1'), piq('PIQ-MOD02', ['TC-IQ-003'], 'IQ modulo 2')]);
    const lst = await api(`/api/projects/${P}/documents`);
    const codes = (lst.json.documents || []).map(d => d.code);
    ok(codes.includes('PIQ-MOD01') && codes.includes('PIQ-MOD02'), '(g) el listado del servidor tiene los dos PIQ: ' + JSON.stringify(codes));

    // ---- (d) borrar ----
    await A.evaluate((d) => { addPackageDoc(d, { fileName: 'URS-009.json' }); return saveToStorage(); }, H.docUrs('URS-009', ['URS-009'], 'A borrar'));
    ok((await api(`/api/projects/${P}/documents/URS?code=URS-009`)).status === 200, '(d) URS-009 esta en el servidor');
    await A.route(/\/api\/projects\/[^/]+\/documents\//, route => (route.request().method() === 'DELETE' ? route.abort() : route.continue()));
    const rFalla = await A.evaluate(() => removePackageDocAndRefresh('URS-009'));
    ok(rFalla && rFalla.ok === false && !!rFalla.error, '(d) si el servidor no responde, devuelve {ok:false, error}: ' + JSON.stringify(rFalla));
    ok(await A.evaluate(() => !!packageDocs.find(d => d.code === 'URS-009')), '(d) y no se quita de la copia local');
    await A.unroute(/\/api\/projects\/[^/]+\/documents\//);
    const rOk = await A.evaluate(() => removePackageDocAndRefresh('URS-009'));
    ok(rOk && rOk.ok === true, '(d) borrado correcto: {ok:true}');
    ok((await api(`/api/projects/${P}/documents/URS?code=URS-009`)).status === 404, '(d) GET con ese codigo da 404');
    const ctxF = await b.newContext();
    const F = await ctxF.newPage();
    await H.abrirEnNavegadorLimpio(F, s.base, P);
    const fVe = await F.evaluate(() => packageDocs.map(d => d.code));
    ok(!fVe.includes('URS-009') && fVe.includes('URS-001'), '(d) un navegador limpio no ve URS-009 y si URS-001: ' + JSON.stringify(fVe));
    ok(await A.evaluate(() => !packageDocs.find(d => d.code === 'URS-009')), '(d) A tampoco lo tiene localmente');

    // ---- (e) copias locales sin serverRev: rescate / adopcion / alta ----
    const piq1 = (await api(`/api/projects/${P}/documents/PIQ?code=PIQ-MOD01`)).json.document.content;
    const ctxG = await b.newContext({ acceptDownloads: true });
    const G = await ctxG.newPage();
    G.on('dialog', d => d.accept().catch(() => {}));
    await H.abrirEnNavegadorLimpio(G, s.base, P);
    await G.evaluate(async ([propioUrs, local]) => {
      const snap = JSON.parse(localStorage.getItem('vscTestsData_v3'));
      snap.packageDocs.forEach((e) => {
        if (e.code === 'URS-001') e.data = propioUrs;       // contenido distinto
        if (e.code !== 'PIQ-MOD02') { delete e.serverRev; delete e.serverCode; delete e.serverHash; }
        if (e.code === 'PIQ-MOD02') { delete e.serverRev; delete e.serverCode; delete e.serverHash; } // mismo contenido
      });
      snap.packageDocs.push({ type: 'URS', code: 'URS-LOCAL', version: '1.0', title: 'Solo local', data: local, fileName: 'x.json', loadedAt: new Date().toISOString() });
      localStorage.setItem('vscTestsData_v3', JSON.stringify(snap));
      await window.ValidationSuite.projects.saveCurrentToActive();
    }, [H.docUrs('URS-001', ['URS-001', 'URS-777'], 'Mi copia local distinta'), H.docUrs('URS-LOCAL', ['URS-LOCAL'], 'Solo local')]);
    let putsG = [];
    G.on('request', r => { if (r.method() === 'PUT' && /\/documents\//.test(r.url())) putsG.push(decodeURIComponent(r.url().split('code=')[1] || '')); });
    const [descarga] = await Promise.all([G.waitForEvent('download', { timeout: 30000 }).catch(() => null), G.reload({ waitUntil: 'load' })]);
    await esperar(5000);
    ok(!!descarga && descarga.suggestedFilename().startsWith('rescate-URS-001-'), '(e) hubo una descarga de rescate: ' + (descarga && descarga.suggestedFilename()));
    if (descarga) {
      const ruta = await descarga.path();
      const txt = ruta ? fs.readFileSync(ruta, 'utf8') : '';
      ok(txt.includes('Mi copia local distinta'), '(e) el archivo de rescate contiene la copia local');
    }
    const gTit = await G.evaluate(() => packageDocs.find(d => d.code === 'URS-001').data.document.titleEs);
    ok(gTit === 'Titulo por API directa', '(e) gana el servidor: ' + gTit);
    const gm = await G.evaluate(() => packageDocs.filter(d => d.type !== 'PEOPLE').map(d => d.code + ':' + d.serverRev));
    ok(gm.every(x => !x.endsWith(':undefined')), '(e) todas las entradas adoptaron serverRev: ' + JSON.stringify(gm));
    ok(JSON.stringify(putsG) === JSON.stringify(['URS-LOCAL']), '(e) solo se subio el documento que existia solo en local: ' + JSON.stringify(putsG));
    ok((await api(`/api/projects/${P}/documents/URS?code=URS-LOCAL`)).status === 200, '(e) URS-LOCAL esta en el servidor');
    // una segunda apertura con la misma copia distinta no vuelve a descargar
    await G.evaluate(async (propioUrs) => {
      const snap = JSON.parse(localStorage.getItem('vscTestsData_v3'));
      const e = snap.packageDocs.find(x => x.code === 'URS-001');
      e.data = propioUrs; delete e.serverRev; delete e.serverCode; delete e.serverHash;
      localStorage.setItem('vscTestsData_v3', JSON.stringify(snap));
      await window.ValidationSuite.projects.saveCurrentToActive();
    }, H.docUrs('URS-001', ['URS-001', 'URS-777'], 'Mi copia local distinta'));
    const [descarga2] = await Promise.all([G.waitForEvent('download', { timeout: 8000 }).catch(() => null), G.reload({ waitUntil: 'load' })]);
    await esperar(4000);
    ok(!descarga2, '(e) la misma copia distinta no se vuelve a descargar (una sola vez por documento y contenido)');

    // ---- (f) Cargar paquete con HLRA ----
    await A.setInputFiles('#loadPackageInput', path.join(FIX, 'hlra-drp-sis-001.json'));
    const hl = await hasta(async () => (await api(`/api/projects/${P}/documents/HLRA`)).status === 200, 15000);
    ok(!!hl, '(f) "Cargar paquete" con hlra-drp-sis-001.json -> GET /documents/HLRA 200');

    // ---- (h) tipo desconocido ----
    await espiar(A);
    const raro = path.join(s.tmp, 'raro.json');
    fs.writeFileSync(raro, JSON.stringify({ type: 'XYZ', document: { code: 'XYZ-1', version: '1.0' } }));
    await A.setInputFiles('#loadPackageInput', raro);
    await esperar(1500);
    const avH = await avisos(A);
    ok(avH.some(m => m.includes('raro.json') && m.includes('XYZ')), '(h) tipo desconocido: aviso con archivo y tipo: ' + JSON.stringify(avH));
    ok(await A.evaluate(() => !packageDocs.find(d => d.type === 'XYZ')), '(h) no entra al paquete');

    // ---- (i) sesion vencida (401): nada se pierde ----
    const ctxI = await b.newContext();
    const I = await ctxI.newPage();
    await H.abrirEnNavegadorLimpio(I, s.base, P);
    await I.evaluate(() => { window.__nav = []; window.SVNav = window.SVNav || {}; window.SVNav.toTop = (u) => { window.__nav.push(u); }; });
    await I.route(/\/api\/projects\/[^/]+\/documents\//, route => (route.request().method() === 'PUT'
      ? route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ ok: false, error: 'No autenticado' }) }) : route.continue()));
    await I.evaluate(() => { packageDocs.find(d => d.code === 'URS-001').data.document.titleEs = 'Sin guardar por 401'; return saveToStorage(); });
    ok((await I.evaluate(() => window.__nav)).includes('/login.html'), '(i) con 401 va al ingreso por el mismo mecanismo (SVNav.toTop)');
    const loc = await I.evaluate(() => JSON.parse(localStorage.getItem('vscTestsData_v3')).packageDocs.find(d => d.code === 'URS-001').data.document.titleEs);
    ok(loc === 'Sin guardar por 401', '(i) lo que no se guardo sigue en la copia local: ' + loc);
  } catch (e) { console.log('ERROR', e.stack || e.message); process.exitCode = 1; }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); console.log(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  process.exit(H.resumen() || process.exitCode ? 1 : 0);
})();
