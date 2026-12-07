// El informe PDF, el dictamen propuesto y la confirmacion del dictamen se arman con el estado VIVO de la pantalla, no con la copia
// de disco (vscTestsData_v3), que puede estar vieja (navegador sin lugar) o tener un guardado pendiente. Ademas: aviso previo si hay
// pruebas sin carpeta (no salen en el informe ni en el AEX).
//  V1. Navegador lleno: se cambia el resultado de una prueba, la copia de disco NO se actualiza; el informe PDF sale con el cambio
//      y el dictamen propuesto es coherente.
//  V2. Mismo escenario: lo que se envia al servidor al confirmar el dictamen corresponde a los datos vivos.
//  V3. Guardado pendiente (campo del panel de sistema en espera): se vacia antes de abrir el dictamen.
//  V4. Pruebas sin carpeta: aviso con los codigos (escapados) antes de exportar el informe y el AEX; Cancelar no genera nada.
// Servidor aislado y temporal, un solo navegador. Uso: node SMART_Validation/tests/docs/informe-estado-vivo.e2e.cjs
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('informe-estado-vivo');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const id = await B.crearProyecto(S.base, { name: 'Proyecto Vivo', system_name: 'VIVO-1', cliente: 'X', gamp_category: '4' }, []);
    const test = (n, resultado) => ({ id: 'test_' + n + '_x', name: 'Prueba ' + n, groupId: 'group_1_a', tcId: 'TC-OQ-00' + n, evidences: [], finalized: n !== 2, finalizedDate: '2026-03-0' + n + 'T15:00:00.000Z', resultado, executor: 'Analista 1', protocolGuidance: {} });
    // El informe toma sus datos del proyecto (HLRA, VP, ficha y cierre del protocolo): se inventan los que hacen falta.
    const docsInforme = [
      { type: 'HLRA', code: 'HLRA-X', data: { type: 'HLRA', document: { code: 'HLRA-X', gampCategory: 'GAMP 4 - Software configurado' }, secciones: [{ tipo: 'box-resultado-rai', nivel: 'MEDIO', calculo: '2 x 3 = 6' }] } },
      { type: 'VP', code: 'VP-X', data: { type: 'VP', document: { code: 'VP-X', normativeFramework: 'Marco normativo de prueba' }, secciones: [{ tipo: 'lista-incluido-excluido', titulo: 'ALCANCE', incluido: ['Alcance de prueba'], excluido: [] }] } }
    ];
    const estado = (r2) => ({ version: '3.0', systemInfo: { nombreSistema: 'Sistema de prueba' }, executor: 'Analista 1',
      protocols: [{ id: 'protocol_1_a', code: 'POQ-1', name: 'Protocolo operativo', type: 'POQ', finalized: true, conclusion: 'Cierre de prueba', resultado: 'PASA', finalizedDate: '2026-03-09T12:00:00.000Z' }],
      groups: [{ id: 'group_1_a', protocolId: 'protocol_1_a', name: 'Carpeta A' }],
      tests: [test(1, 'PASA'), test(2, r2)], projectData: {}, packageDocs: docsInforme });
    const rev = (await (await fetch(S.base + '/api/projects/' + id + '/rev')).json()).rev;
    const sn = await fetch(S.base + '/api/projects/' + id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ snapshot: estado('PASA'), projectName: 'Proyecto Vivo', baseRev: rev }) });
    c.ok(sn.ok, 'el proyecto de prueba queda con su protocolo en el servidor (' + sn.status + ')');

    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);
    const errores = [];
    pg.on('pageerror', (e) => errores.push(String(e.message || e)));
    const pedidos = [];
    pg.on('request', (rq) => { if (rq.method() === 'POST' && rq.url().includes('/dictamenes/')) pedidos.push({ url: new URL(rq.url()).pathname, body: rq.postData() }); });

    // pantalla viva con el estado dado (sin pasar por el disco) y captura del documento que arma pdfMake
    const ponerVivo = (st) => pg.evaluate((s) => {
      protocols.length = 0; groups.length = 0; tests.length = 0;
      s.protocols.forEach((x) => protocols.push(x)); s.groups.forEach((x) => groups.push(x)); s.tests.forEach((x) => tests.push(x));
      activeProtocolId = s.protocols[0] && s.protocols[0].id;
      packageDocs.length = 0; (s.packageDocs || []).forEach((x) => packageDocs.push(x));
      const ponerCampo = (i, v) => { const e = document.getElementById(i); if (e) e.value = v; };
      ponerCampo('empresa', 'Empresa de prueba'); ponerCampo('nombreSistema', 'Sistema de prueba'); ponerCampo('versionSistema', '1.0'); ponerCampo('ejecutor', 'Analista 1');
      window.pdfMake = window.pdfMake || {};
      window.pdfMake.createPdf = (d) => { window.__def = d; return { download() {}, open() {}, getBuffer(cb) { cb(new Uint8Array()); } }; };
    }, st);
    const llenarNavegador = () => pg.evaluate(() => {
      Object.keys(localStorage).filter((k) => /^(vscBackup_|_baseSnap_|_localBackup_)/.test(k)).forEach((k) => localStorage.removeItem(k));
      const trozo = 'x'.repeat(2000); let n = 0;
      try { for (;;) { localStorage.setItem('_relleno_' + n, trozo); n++; } } catch (_) {}
      localStorage.removeItem('_relleno_' + (n - 1));
    });
    const disco = () => pg.evaluate(() => localStorage.getItem('vscTestsData_v3') || '');

    // ---- V1: informe con el navegador lleno ----
    await ponerVivo(estado('PASA'));
    await pg.evaluate(() => saveToStorage());
    await pg.waitForTimeout(1500);
    c.ok(/"resultado":"PASA"/.test(await disco()) && !/NO PASA/.test(await disco()), 'V1: la copia de disco tiene el estado inicial (todo PASA)');
    await llenarNavegador();
    await pg.evaluate(() => { tests[1].resultado = 'NO PASA'; tests[1].conclusion = 'z'.repeat(30000); return saveToStorage(); });
    await pg.waitForTimeout(1500);
    c.ok(!/NO PASA/.test(await disco()), 'V1: navegador lleno: el cambio NO entro en la copia de disco (el escenario es valido)');

    const exportarInforme = async () => {
      await pg.evaluate(() => { window.__def = null; window.__fin = null; exportProject().then((r) => { window.__fin = r === undefined ? 'undef' : String(r); }); });
      await pg.waitForSelector('button[data-val="none"]', { timeout: 30000 });
      await pg.click('button[data-val="none"]');
      await pg.waitForFunction(() => window.__fin !== null, null, { timeout: 30000 });
    };
    await exportarInforme();
    const def = await pg.evaluate(() => window.__def ? JSON.stringify(window.__def) : null);
    c.ok(!!def, 'V1: se generó el informe PDF');
    c.ok(def && /NO PASA/.test(def), 'V1: el informe muestra el resultado nuevo (NO PASA) aunque la copia de disco este vieja');
    c.ok(def && /No cumple/i.test(def) && !/Cumple con/i.test(def.replace(/No cumple/gi, '')), 'V1: el dictamen propuesto del informe es coherente con el cambio (No cumple)');

    // ---- V2: confirmacion del dictamen ----
    await pg.evaluate(() => showModal('modalExportSummary'));
    await pg.evaluate(() => window.vsDictamenAbrir());
    const propuesto = await pg.evaluate(() => document.getElementById('dictValor').value);
    c.ok(propuesto === 'NO_CUMPLE', 'V2: el dictamen propuesto en pantalla sale de los datos vivos (NO_CUMPLE): ' + propuesto);
    await pg.click('#btnConfirmarDictamen');
    await pg.waitForFunction(() => /Dictamen confirmado\./.test(document.getElementById('dictMensaje').textContent), null, { timeout: 15000 });
    const cuerpo = pedidos.length ? JSON.parse(pedidos[pedidos.length - 1].body) : {};
    c.ok(pedidos.length === 1 && cuerpo.valor === 'NO_CUMPLE' && cuerpo.propuesto === 'NO_CUMPLE', 'V2: lo enviado al confirmar corresponde a los datos vivos: ' + JSON.stringify(cuerpo));
    // la marca enviada es la de los resultados vivos: coincide con la que calcula el sistema sobre el estado vivo
    const marcaViva = await pg.evaluate(() => { const v = JSON.parse(JSON.stringify(estadoVivoDelProyecto())); return _pdfInfoProtocolos(v, v.tests, {})[0].marca; });
    c.ok(cuerpo.base === marcaViva, 'V2: la marca de resultados enviada es la de los datos vivos');
    // cambia el resultado con el bloque ya abierto: confirmar no envia lo viejo
    await pg.evaluate(() => { tests[1].resultado = 'PASA'; });
    await pg.click('#btnConfirmarDictamen');
    await pg.waitForFunction(() => /cambiaron/.test(document.getElementById('dictMensaje').textContent), null, { timeout: 15000 });
    c.ok(pedidos.length === 1, 'V2: si los resultados cambiaron con el bloque abierto, no se envia la confirmacion vieja (se avisa)');
    c.ok((await pg.evaluate(() => document.getElementById('dictValor').value)) === 'CUMPLE', 'V2: el bloque pasa a proponer el resultado vivo (CUMPLE)');

    // ---- V3: guardado pendiente ----
    await pg.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('_relleno_')) localStorage.removeItem(k); });
    await pg.evaluate(() => { const e = document.getElementById('notasProyecto'); e.value = 'NOTA-PENDIENTE'; e.dispatchEvent(new Event('input', { bubbles: true })); });
    c.ok(!/NOTA-PENDIENTE/.test(await disco()), 'V3: con el guardado en espera la copia de disco todavia no tiene la nota');
    await pg.evaluate(() => window.vsDictamenAbrir());
    await pg.waitForTimeout(500);
    c.ok(/NOTA-PENDIENTE/.test(await disco()), 'V3: al abrir el dictamen se vacia el guardado pendiente');

    // ---- V4: pruebas sin carpeta ----
    await ponerVivo(estado('PASA'));
    await pg.evaluate(() => { tests.push({ id: 'huerfana1', name: 'Huérfana <b>1</b>', tcId: 'TC-X<img src=x onerror="window.__xss=1">', groupId: null, evidences: [] }); for (let i = 2; i <= 7; i++) tests.push({ id: 'h' + i, name: 'H' + i, tcId: 'TC-H-' + i, groupId: 'no-existe', evidences: [] }); });
    await pg.evaluate(() => { window.__def = null; window.__fin = null; exportProject().then((r) => { window.__fin = String(r); }); });
    await pg.waitForSelector('.drp-dialog-overlay', { timeout: 20000 });
    const dlg = await pg.evaluate(() => ({ msg: document.querySelector('.drp-dialog-message').textContent, ok: document.getElementById('drpDialogOk').textContent, cancel: document.getElementById('drpDialogCancel').textContent, imgs: document.querySelectorAll('.drp-dialog-message img, .drp-dialog-message b').length, xss: window.__xss || 0 }));
    c.ok(/Hay 7 pruebas sin carpeta que no van a salir en el informe: /.test(dlg.msg) && /y 2 más/.test(dlg.msg) && /TC-H-5/.test(dlg.msg) && !/TC-H-6/.test(dlg.msg), 'V4: el aviso dice cuántas y muestra máximo 5 códigos: ' + dlg.msg);
    c.ok(dlg.ok === 'Exportar igual' && dlg.cancel === 'Cancelar', 'V4: botones Exportar igual / Cancelar');
    c.ok(dlg.imgs === 0 && !dlg.xss, 'V4: los códigos se muestran como texto (escapados)');
    await pg.click('#drpDialogCancel');
    await pg.waitForFunction(() => window.__fin !== null, null, { timeout: 15000 });
    c.ok(!(await pg.evaluate(() => window.__def)), 'V4: Cancelar no genera nada');
    // Exportar igual: sigue al formulario
    await pg.evaluate(() => { window.__fin = null; exportProject().then((r) => { window.__fin = String(r); }); });
    await pg.waitForSelector('.drp-dialog-overlay', { timeout: 20000 });
    await pg.click('#drpDialogOk');
    await pg.waitForSelector('button[data-val="none"]', { timeout: 30000 });
    await pg.click('button[data-val="none"]');
    await pg.waitForFunction(() => window.__fin !== null, null, { timeout: 30000 });
    c.ok(!!(await pg.evaluate(() => window.__def)), 'V4: Exportar igual continúa con la exportación del informe (sin formulario)');
    // AEX (necesita los datos basicos del sistema cargados)
    await pg.evaluate(() => { ['empresa', 'codigoSistema', 'proveedor', 'nombreSistema'].forEach((i) => { const e = document.getElementById(i); if (e && !e.value.trim()) e.value = 'Valor ' + i; }); });
    await pg.evaluate(() => { window.__aex = null; window.exportarAex().then(() => { window.__aex = 'fin'; }); });
    await pg.waitForSelector('.drp-dialog-overlay', { timeout: 20000 }).catch(() => {});
    const dlgAex = await pg.evaluate(() => { const m = document.querySelector('.drp-dialog-message'); return m ? m.textContent : ''; });
    c.ok(/Hay 7 pruebas sin carpeta/.test(dlgAex), 'V4: el AEX avisa lo mismo antes de armarse: ' + dlgAex.slice(0, 100));
    await pg.click('#drpDialogCancel').catch(() => {});

    c.ok(errores.length === 0, 'sin errores de página' + (errores.length ? ': ' + errores[0] : ''));
    await pg.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    const muerto = await S.detener();
    c.ok(muerto, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})().catch((e) => { console.error(e); process.exit(2); });
