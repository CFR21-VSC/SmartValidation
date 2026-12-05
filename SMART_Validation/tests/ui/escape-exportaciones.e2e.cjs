// Textos de usuario sin escapar en las paginas que arman HTML a partir de datos del proyecto (hallazgo H-1, area
// exportaciones): el Libro del Validador (pantalla y vista de impresion), el mapa de procesos (MapeoGxP). Siembra cargas de ataque (etiqueta con onerror, comillas simples y dobles, ids con comillas dentro
// de onclick) y comprueba que window.__xss queda sin definir y que el texto se ve literal. Servidor aislado.
const A = require('./_ayuda-pantallas.cjs');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const marca = (c) => "(window.__xss=window.__xss||[]).push('" + c + "')";
const ph = (c) => '"><img src=x onerror="' + marca(c) + '">\'';

(async () => {
  const PID = 'PRO-ESC-1';
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    const poq = { type: 'POQ', document: { code: 'POQ-' + ph('doc-codigo'), version: ph('doc-version') }, package: { systemName: 'Sistema ' + ph('doc-sistema') },
      secciones: [{ tipo: 'tabla-test-case', titulo: ph('sec-titulo'), tcs: [
        { tcId: 'TC-OQ-' + ph('tc-id'), titulo: ph('tc-titulo'), nivel: 'ALTO', tipoTC: 'POSITIVO', objetivo: ph('tc-objetivo'), rpn: ph('tc-rpn'),
          raScore: 9, grupoFuncional: ph('tc-grupo'), raVinculado: ph('tc-ra'), ursVinculados: [ph('tc-urs')],
          procedimiento: [{ paso: ph('paso-numero'), instruccion: ph('paso-instruccion'), resultadoEsperado: ph('paso-esperado') }],
          criterioAceptacion: ph('tc-criterio'), evidenciaEsperada: ph('tc-evidencia') }] }] };
    A.sembrar(s.dbPath, { projects: [[PID, 'Planilla de estabilidad', 'PLA-001']],
      docs: [{ p: PID, t: 'POQ', code: 'POQ-001', title: 'Protocolo de prueba', json: poq, at: Date.now() / 1000 }] });

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { errores.push('dialogo: ' + d.message()); d.dismiss().catch(() => {}); });
    const xss = async (donde) => {
      const v = await p.evaluate(() => window.__xss);
      ok(v === undefined, 'ninguna carga se ejecuto en ' + donde + (v === undefined ? '' : ' (DEFINIDO por: ' + JSON.stringify([...new Set(v)]) + ')'));
    };

    // ---- Libro del Validador ----
    await p.goto(s.base + `/validator-book.html?project=${encodeURIComponent(PID)}&doc=POQ`, { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('.tc-item', { timeout: 20000 }).catch(() => {});
    await esperar(1200);
    const hayTc = await p.locator('.tc-item').count();
    ok(hayTc === 1, 'el libro cargo el protocolo sembrado (' + hayTc + ' prueba)');
    const t1 = await p.evaluate(() => document.body.textContent);
    ok(/<img src=x onerror=/.test(t1), 'se ve literal: el texto de la prueba en el libro');
    // La exportacion ya no imprime la pagina: arma el documento y lo dibuja el motor comun (texto, nunca marcado)
    const t2 = await p.evaluate(async () => { const d = await armarDocumentoDelLibro(); await ValidationSuite.renderDocument(d, { download: false }); return JSON.stringify(d.secciones[0].datos.tcs); });
    ok(/<img src=x onerror=/.test(t2), 'el texto de la prueba llega literal al documento del PDF (se dibuja como texto)');
    await xss('el Libro del Validador');
    // Pagina de error: el tipo de documento llega por la URL y no debe poder inyectar marcado
    await p.goto(s.base + `/validator-book.html?project=${encodeURIComponent(PID)}&doc=${encodeURIComponent('<img src=x onerror=document.title=1>')}`, { waitUntil: 'domcontentloaded' });
    await esperar(1500);
    const imgs = await p.evaluate(() => document.querySelectorAll('#status-msg img, #content img').length);
    ok(imgs === 0, 'el tipo de documento de la URL no se inserta como marcado en el mensaje de error (' + imgs + ' imagenes)');
    ok((await p.evaluate(() => document.title)) !== '1', 'el titulo de la pagina no fue cambiado por una carga de la URL');

    // ---- Mapa de procesos ----
    const SID = "s1');" + marca('sistema-id') + ";//", UID = "u1');" + marca('perfil-id') + ";//", CID = "c1');" + marca('calculo-id') + ";//";
    const estado = {
      shapes: [
        { id: 'f1', type: 'process', x: 20, y: 20, w: 200, h: 80, text: 'Paso ' + ph('figura-texto'), observaciones: ph('figura-obs') },
        { id: 'f2', type: 'sistema_fig', x: 640, y: 20, w: 200, h: 80, text: 'Sistema', systemId: SID },
        { id: 'f3', type: 'usuarios', x: 360, y: 20, w: 200, h: 80, text: 'Perfil', userId: UID },
        { id: 'f4', type: 'calculo', x: 920, y: 20, w: 200, h: 80, text: 'Calculo', calcId: CID },
        { id: 'f5', type: 'dato_almacenado', x: 1200, y: 20, w: 200, h: 80, text: 'Dato', storage: ph('figura-almacen') }],
      connectors: [{ id: 'k1', from: 'f1', to: 'f2', label: ph('conector-etiqueta'), kind: 'flujo', color: '#123456"><img src=x onerror="' + marca('conector-color') + '">' }],
      sistemas: [{ id: SID, codigo: 'SIS-' + ph('sis-codigo'), nombre: ph('sis-nombre'), descripcion: ph('sis-desc'), alcance: ph('sis-alcance'), gamp: ph('sis-gamp'), impacto: ph('sis-impacto'),
        registro: ph('sis-registro'), estado: ph('sis-estado'), repositorio: ph('sis-repo'), equipo: ph('sis-equipo'), nodos: ['f2', 'f1'] }],
      usuariosInv: [{ id: UID, puesto: ph('perfil-puesto'), rol: ph('perfil-rol'), area: ph('perfil-area'), nodos: ['f3'] }],
      calculosInv: [{ id: CID, idCalculo: 'CAL-' + ph('calc-id'), calculo: ph('calc-calculo'), especificacion: ph('calc-espec'), sistemaId: SID, nodos: ['f4'] }],
      firmantes: [ph('firmante')], canvasHeight: 900 };
    await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
    const guardado = await p.evaluate(async ({ estado }) => {
      const r = await fetch('/api/mapeo/projects/MAP-ESC-1', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Mapa de prueba', state: estado }) });
      return r.status; }, { estado });
    ok(guardado === 200 || guardado === 201, 'mapa de procesos sembrado en el servidor (' + guardado + ')');
    await p.goto(s.base + '/process-map.html?project=MAP-ESC-1', { waitUntil: 'domcontentloaded' });
    await esperar(2500);
    const nInv = await p.evaluate(() => document.querySelectorAll('#invBody tr').length);
    ok(nInv === 1, 'el inventario de sistemas cargo la siembra (' + nInv + ')');
    const tInv = await p.evaluate(() => ['invBody', 'userBody', 'calcBody'].map(i => (document.getElementById(i) || {}).textContent || '').join(' | '));
    ok(/<img src=x onerror=/.test(tInv), 'se ve literal: los inventarios (sistemas, perfiles, calculos)');
    await p.evaluate(() => { showInspectorForShape('f1'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForShape('f2'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForShape('f3'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForShape('f4'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForShape('f5'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForConnector('k1'); }); await esperar(300);
    await p.evaluate(() => { showInspectorForShape('f1'); }); await esperar(300);
    const tPanel = await p.evaluate(() => document.getElementById('sidePanel').textContent + ' ' + (document.getElementById('insObs') || {}).value);
    ok(/<img src=x onerror=/.test(tPanel), 'se ve literal: la ficha de la figura (leyenda, sistemas asociados)');
    // click real en el sistema asociado (id con comillas: debe llegar entero) y en los botones de las filas de inventario
    const clickMini = await p.evaluate(() => { const b = document.querySelector('.sys-mini'); if (b) { b.click(); return true; } return false; });
    ok(clickMini, 'se pudo hacer click en el sistema asociado de la ficha (onclick con id raro)');
    await esperar(300);
    for (const q of ['#invBody button[title=Editar]', '#userBody button[title=Editar]', '#calcBody button[title=Editar]']) {
      const hecho = await p.evaluate((sel) => { const b = document.querySelector(sel); if (b) { b.click(); return true; } return false; }, q);
      ok(hecho, 'click real en ' + q + ' (el id con comillas llega entero)');
      await esperar(400);
      await p.evaluate(() => { document.querySelectorAll('.modal-backdrop.open, .backdrop.open, [id$=ModalBackdrop].open, #modalBackdrop.open').forEach(e => e.classList.remove('open')); });
    }
    await p.evaluate(() => { openAddCalcModal(); }); await esperar(300);
    await p.evaluate(() => { document.getElementById('btnFirmantes') && document.getElementById('btnFirmantes').click(); }); await esperar(300);
    await xss('el mapa de procesos (inventarios, ficha, modales)');

    ok(errores.filter(e => /dialogo/.test(e)).length === 0, 'ninguna carga abrio un dialogo ' + errores.filter(e => /dialogo/.test(e)).join(' | '));
    if (errores.length) console.log('  (avisos no fatales: ' + errores.slice(0, 6).join(' | ') + ')');
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    await s.detener();
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
