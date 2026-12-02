// DEFECTO D — "Los chips por tipo abren una plantilla vacia, no el documento del proyecto".
// HOY FALLA (comprobacion 1): los chips del menu "Editor GxP" (index.html) llaman openValidationSuite('<tipo>-template-vacio'), que carga
// js/validation-suite/fixtures/<tipo>-template-vacio.json en el editor aunque el proyecto ya tenga ese documento cargado.
// Comprobaciones 2 y 3 describen el riesgo de perdida de datos y HOY PASAN o FALLAN segun se indica:
//  2) (pasa hoy) la plantilla queda en contexto "template": el boton "Guardar al proyecto" esta deshabilitado y no se hace ningun PUT, asi
//     que el URS del proyecto NO se pisa con la plantilla vacia.
//  3) (falla hoy) si habia cambios sin guardar en el documento del proyecto, el chip los descarta en silencio, sin aviso.
// La prueba esta escrita como el comportamiento CORRECTO.
const B = require('./_base_defectos.cjs');
const c = B.contadores('D chips plantilla');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Proyecto D', system_name: 'D-1', cliente: 'X', gamp_category: '4' }, [urs]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await B.abrirClasica(ctx, S.base, id);
    const pedidos = [], dialogos = [];
    p.on('request', rq => { if (rq.method() !== 'GET' && rq.url().includes('/api/projects/' + id + '/documents')) pedidos.push(rq.method() + ' ' + new URL(rq.url()).pathname); });
    p.on('dialog', d => { dialogos.push(d.message().slice(0, 100)); d.accept().catch(() => {}); });
    const estado = () => p.evaluate(() => {
      let d = null; try { d = JSON.parse(document.getElementById('vsJsonEditor').value); } catch (_) {}
      return { code: d && d.document && d.document.code, titulo: d && d.document && d.document.titleEs, tieneRequisitos: JSON.stringify(d || {}).includes('URS-001'),
        badge: (document.getElementById('vsContextBadge').textContent || '').replace(/\s+/g, ' ').trim(), guardarHabilitado: !document.getElementById('vsBtnSaveToProject').disabled };
    });
    const clicChip = () => p.evaluate(() => { [...document.querySelectorAll('.sp-doc-chip')].find(x => x.textContent.trim() === 'URS').click(); });

    // 1) con un URS ya cargado en el proyecto, el chip URS
    c.ok(await p.evaluate(() => window.packageDocs.some(d => d.type === 'URS')), 'el proyecto ya tiene un URS cargado');
    await clicChip();
    await p.waitForFunction(() => { const e = document.getElementById('vsJsonEditor'); return e && /"type":\s*"URS"/.test(e.value); }, null, { timeout: 15000 });
    await B.esperar(500);
    const e1 = await estado();
    c.info('editor tras el chip URS: ' + JSON.stringify(e1));
    c.ok(e1.code === urs.document.code, '1) el chip URS abre el URS del proyecto (' + urs.document.code + ') y no una plantilla vacia; codigo en el editor: ' + JSON.stringify(e1.code));

    // 2) el URS del proyecto no se pisa
    await p.evaluate(() => { const b = document.getElementById('vsBtnSaveToProject'); b.disabled = false; });
    c.info('(se fuerza el boton habilitado solo para ver que pasa si el usuario logra guardar desde la plantilla)');
    await p.evaluate(() => document.getElementById('vsBtnSaveToProject').click());
    await B.esperar(1500);
    const alerta = dialogos.slice();
    const srv = await B.docServidor(S.base, id, 'URS');
    c.ok(srv && srv.document && srv.document.code === urs.document.code, '2) el URS del servidor sigue siendo el del proyecto (no fue pisado por la plantilla)');
    c.ok(!pedidos.some(r => r.startsWith('PUT')), '2) no se hizo ningun PUT de documento (pedidos: ' + (pedidos.join(', ') || 'ninguno') + ')');
    c.info('al forzar el guardado desde la plantilla el usuario ve (dialogos nativos): ' + (alerta.join(' | ') || '(ninguno)'));
    dialogos.length = 0;

    // 3) cambios sin guardar del documento del proyecto + chip
    await p.evaluate(() => window.openProjectDocEditor(window.packageDocs.find(d => d.type === 'URS').code));
    await p.waitForFunction((cod) => { const e = document.getElementById('vsJsonEditor'); return e && e.value.includes(cod); }, urs.document.code, { timeout: 15000 });
    await p.evaluate(() => window.vsSwitchEditMode('json'));
    await p.evaluate(() => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = 'CAMBIO-SIN-GUARDAR'; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); });
    dialogos.length = 0;
    await clicChip();
    await B.esperar(2000);
    const e3 = await estado();
    const conservaOAvisa = e3.titulo === 'CAMBIO-SIN-GUARDAR' || dialogos.length > 0;
    c.info('tras el chip con cambios sin guardar: titulo en el editor = ' + JSON.stringify(e3.titulo) + '; avisos/confirmaciones: ' + (dialogos.join(' | ') || 'ninguno'));
    c.ok(conservaOAvisa, '3) los cambios sin guardar no se descartan en silencio al tocar un chip (se conservan o se avisa)');
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await S.detener();
    c.ok(parado, 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
