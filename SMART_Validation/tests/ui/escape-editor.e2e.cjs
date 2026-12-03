// Textos de documento sin escapar en el editor visual y la vista previa de la Suite de Validacion (hallazgo H-1, area
// editor / vista previa). Carga un documento con cargas de ataque (etiqueta con onerror, comillas simples y dobles) en
// pasos de procedimiento, nombres de campo y bloques de texto, lo abre en la vista documento y en el esquema lateral,
// y comprueba que window.__xss queda sin definir y que el texto se ve literal. Servidor aislado (base temporal).
const A = require('./_ayuda-pantallas.cjs');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const marca = (c) => "(window.__xss=window.__xss||[]).push('" + c + "')";
const ph = (c) => '"><img src=x onerror="' + marca(c) + '">\'' + '<script>' + marca(c + '-script') + '</script>';

const DOC = {
  package: { client: 'Cliente de prueba', systemName: 'Sistema de prueba' },
  document: { titleEs: 'Documento ' + ph('doc-titulo'), code: 'URS-001', version: '1.0' },
  secciones: [
    { tipo: 'tabla-test-case', titulo: ph('sec-titulo'), schemaModo: 'procedimiento', tcs: [
      { tcId: 'TC-OQ-001', titulo: ph('tc-titulo'), nivel: 'ALTO', procedimiento: [{ paso: 1, instruccion: ph('paso-instruccion'), resultadoEsperado: ph('paso-esperado') }], criterioAceptacion: ph('tc-criterio') }] },
    { tipo: 'seccion-sin-vista-propia', titulo: 'Seccion generica', [ph('clave-generica')]: [1, 2, 3] },
    { tipo: 'texto', titulo: 'Texto', bloques: [{ subtitulo: ph('bloque-sub'), texto: ph('bloque-texto'), bullets: [ph('bloque-vineta')] }] }
  ]
};

(async () => {
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { if (d.type() === 'beforeunload') { d.accept().catch(() => {}); return; } errores.push('dialogo: ' + d.message()); d.dismiss().catch(() => {}); });
    await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.visualEditor && window.vsSwitchEditMode, null, { timeout: 30000 });
    await esperar(2000);

    // 1. El editor visual sobre un contenedor propio
    await p.evaluate((doc) => { const d = document.createElement('div'); d.id = 'cajaEditor'; document.body.appendChild(d); window.ValidationSuite.visualEditor.render(doc, d); }, DOC);
    await p.evaluate(() => document.querySelectorAll('#cajaEditor details').forEach(d => { d.open = true; }));
    const t1 = await p.evaluate(() => document.getElementById('cajaEditor').textContent);
    ok(/<img src=x onerror=/.test(t1), 'se ve literal: el texto del documento en el editor visual (pasos, bloques)');
    ok(/clave-generica/.test(t1), 'se ve literal: un nombre de campo en la seccion generica');
    const x1 = await p.evaluate(() => window.__xss);
    ok(x1 === undefined, 'ninguna carga se ejecuto en el editor visual' + (x1 === undefined ? '' : ' (DEFINIDO por: ' + JSON.stringify([...new Set(x1)]) + ')'));

    // 2. La Suite completa: vista documento + esquema lateral + selector de documentos del proyecto
    await p.evaluate(() => { document.getElementById('cajaEditor').remove(); });
    await p.evaluate(() => { if (typeof openValidationSuite === 'function') openValidationSuite(); });
    await esperar(1200);
    await p.evaluate((doc) => {
      const ed = document.getElementById('vsJsonEditor');
      ed.value = JSON.stringify(doc); ed.dispatchEvent(new Event('input', { bubbles: true }));
      window.vsSwitchEditMode('visual');
    }, DOC);
    await esperar(1200);
    const t2 = await p.evaluate(() => (document.getElementById('vsVisualEditor') || {}).textContent || '');
    ok(/<img src=x onerror=/.test(t2), 'se ve literal: el texto del documento en la vista documento de la Suite');
    const t3 = await p.evaluate(() => (document.getElementById('vsSidebarTree') || {}).textContent || '');
    ok(/<img src=x onerror=/.test(t3), 'se ve literal: los titulos en el esquema lateral');
    await p.evaluate(() => { packageDocs.length = 0; packageDocs.push({ id: 'pd1', type: 'URS', code: 'URS-' + '"><img src=x onerror="' + "(window.__xss=window.__xss||[]).push('doc-codigo')" + '">', title: 'x', version: '1"', status: 'draft', data: {} }); if (window.vsPopulateProjectDocs) window.vsPopulateProjectDocs(); });
    await esperar(600);
    const x2 = await p.evaluate(() => window.__xss);
    ok(x2 === undefined, 'ninguna carga se ejecuto en la Suite (vista documento, esquema, selector)' + (x2 === undefined ? '' : ' (DEFINIDO por: ' + JSON.stringify([...new Set(x2)]) + ')'));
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
