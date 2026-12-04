// Barra lateral del gestor clasico: los contadores «N Protocolos / N Pruebas / N Evidencias» salen de los datos reales (el observador de
// index.html leia window.tests, que no existe, y pisaba con 0 el numero correcto que escribe renderTests), no cuentan los marcadores
// vacios (isEmpty), y el indicador de almacenamiento dice que son copias de este navegador. Ademas, audit-trail.js lee los datos del gestor
// por el acceso correcto (no window.tests). Servidor aislado con base temporal; un solo navegador.
// Uso: node SMART_Validation/tests/ui/sidebar-contadores.e2e.cjs
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('sidebar-contadores');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const id = await B.crearProyecto(S.base, { name: 'Proyecto contadores', system_name: 'SIS-1', cliente: 'X', gamp_category: '4' }, []);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);
    const errores = [];
    pg.on('pageerror', e => errores.push(e.message));

    const r = await pg.evaluate(async () => {
      const PX = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
      protocols.push({ id: 'pA', code: 'POQ-1', name: 'OQ', type: 'POQ', finalized: false }, { id: 'pB', code: 'PIQ-1', name: 'IQ', type: 'PIQ', finalized: false });
      groups.push({ id: 'gA', name: 'Carpeta A', protocolId: 'pA', finalized: false }, { id: 'gB', name: 'Carpeta B', protocolId: 'pB', finalized: false });
      tests.push({ id: 't1', tcId: 'TC-OQ-001', name: 'Uno', groupId: 'gA', finalized: false, evidences: [
        { step: 1, uid: 'a', image: PX, hasImage: true, resultado: 'PASA' }, { step: 2, uid: 'b', image: PX, hasImage: true, resultado: 'PASA' }, { step: 3, uid: 'c', isEmpty: true }] });
      tests.push({ id: 't2', tcId: 'TC-IQ-001', name: 'Dos', groupId: 'gB', finalized: false, evidences: [
        { step: 1, uid: 'd', image: PX, hasImage: true, resultado: 'PASA' }, { step: 2, uid: 'e', isEmpty: true }, { step: 3, uid: 'f', isEmpty: true }] });
      renderTests();
      await new Promise(r => setTimeout(r, 400));          // el observador corre despues de renderTests
      const txt = (i) => (document.getElementById(i) || {}).textContent || '';
      const out = { protocolos: txt('statProtocols'), pruebas: txt('statTests'), evidencias: txt('statEvidences') };
      out.windowTests = typeof window.tests;
      out.gx = typeof _gx !== 'undefined' ? { tests: _gx.tests.length, groups: _gx.groups.length, protocols: _gx.protocols.length } : null;
      try { await updateStorageIndicator(); } catch (e) { out.errInd = String(e); }
      const ind = document.getElementById('storageIndicator');
      out.indicador = ind ? ind.textContent.replace(/\s+/g, ' ').trim() : null;
      out.indicadorTitulo = ind && ind.querySelector('[title]') ? ind.querySelector('[title]').getAttribute('title') : '';
      return out;
    });
    c.ok(/^2 Protocolo/.test(r.protocolos), 'protocolos: ' + r.protocolos);
    c.ok(/^2 Prueba/.test(r.pruebas), 'pruebas: ' + r.pruebas);
    c.ok(/^3 Evidencia/.test(r.evidencias), 'evidencias: 3 con imagen (no cuentan los 3 marcadores vacios) -> ' + r.evidencias);
    c.ok(r.windowTests === 'undefined' && r.gx && r.gx.tests === 2 && r.gx.groups === 2 && r.gx.protocols === 2, 'audit-trail accede a los datos del gestor aunque window.tests no exista: ' + JSON.stringify(r.gx));
    c.ok(r.indicador && /copias en este navegador/i.test(r.indicador), 'el indicador de almacenamiento dice que son copias de este navegador: «' + r.indicador + '»');
    c.ok(/todos los proyectos/i.test(r.indicadorTitulo), 'el indicador explica en su ayuda que cuenta todos los proyectos del navegador');
    c.ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } catch (e) { c.ok(false, 'excepcion: ' + e.message); }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    const bajo = await S.detener(); c.ok(bajo, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})();
