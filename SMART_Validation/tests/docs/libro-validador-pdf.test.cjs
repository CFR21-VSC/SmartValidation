// Libro del Validador (validator-book.html + templates/libro-validador.js): su exportacion a PDF sale con el motor y el tema comunes
// (documento con portada, pagina 2, encabezado y pie, tablas del tema) y ya no imprime la pagina. Sin servidor: Chromium sin cabeza
// con el motor (tests/docs/_motor-pdf.cjs); datos sinteticos. Con MUESTRA_DIR guarda los PDF de muestra.
// Uso: node tests/docs/libro-validador-pdf.test.cjs
const fs = require('fs');
const os = require('os');
const path = require('path');
const M = require('./_motor-pdf.cjs');
const E = require('./_informe-evidencias-base.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// ---------- estatica: la pagina ----------
const html = fs.readFileSync(path.join(M.SV, 'validator-book.html'), 'utf8');
const tag = (re) => (html.match(re) || []);
ok(!/window\.print\s*\(/.test(html), 'el boton de exportar ya no llama a window.print()');
ok(!/buildPrintView|print-view|@media print/.test(html), 'la pagina ya no arma una vista de impresion propia');
ok(/ValidationSuite\.renderDocument\s*\(/.test(html), 'exportPDF dibuja con ValidationSuite.renderDocument (motor comun)');
{
  const orden = ['lib/pdfmake.min.js', 'lib/vfs_fonts.js', 'js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/template-base.js',
    'js/validation-suite/core/shared-renderers.js', 'js/validation-suite/core/document-renderer.js', 'js/validation-suite/templates/libro-validador.js'];
  const pos = orden.map((s) => html.indexOf('src="' + s + '"'));
  ok(pos.every((x) => x > 0) && pos.every((x, i) => i === 0 || x > pos[i - 1]), 'carga los scripts del motor con las mismas rutas y el mismo orden que index.html (tema antes de template-base)');
}
ok(tag(/\|\|\s*'1\.0'/g).length === 0, 'no inventa una version «1.0» cuando el protocolo no la trae');
ok(!/'IQ \+ OQ \+ PQ'/.test(html) && !/Libro Completo IQ \+ OQ \+ PQ/.test(html), 'el libro completo no afirma «IQ + OQ + PQ» sin saber cuales protocolos se cargaron');
ok(!/tc\.tcId \|\| \(?'TC-'|tc\.tcId \|\| `TC-/.test(html), 'no inventa un codigo «TC-n» para un caso sin codigo');
{
  const sin = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'templates', 'libro-validador.js'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');
  ok((sin.match(/#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b/g) || []).length === 0 && (sin.match(/fontSize:\s*\d/g) || []).length === 0 && (sin.match(/layout:\s*\{/g) || []).length === 0, 'libro-validador.js: sin colores hex, tamanos de letra numericos ni layouts en linea');
}

const tc = (id, extra) => Object.assign({ tcId: id, titulo: 'Caso ' + id, nivel: 'ALTO', tipoTC: 'POSITIVO', objetivo: 'Verificar el comportamiento esperado del caso ' + id + '.',
  precondiciones: ['Usuario de prueba con permisos', 'Datos de prueba cargados'],
  procedimiento: [{ paso: 1, instruccion: 'Abrir la pantalla de prueba', resultadoEsperado: 'La pantalla se muestra' }, { paso: 2, instruccion: 'Completar los campos obligatorios', resultadoEsperado: 'El sistema acepta los datos' }],
  criterioAceptacion: 'Todos los pasos dan el resultado esperado.', evidenciaEsperada: 'Captura de la pantalla final.', grupoFuncional: 'Gestión de registros',
  raVinculado: 'RA-001', ursVinculados: ['URS-001', 'URS-009'], rpn: 12 }, extra || {});
const PIQ = [tc('TC-IQ-001', { nivel: undefined, profundidad: 'MEDIO', criterioAceptacion: undefined, criterios: ['La version instalada coincide', 'No hay errores de arranque'], rpn: undefined, raScore: 6, grupoFuncional: undefined, grupo: 'Instalación' })];
const POQ = [tc('TC-OQ-001'), tc('TC-OQ-002', { tipoTC: 'NEGATIVO', nivel: 'CRÍTICO', raVinculado: '', ursVinculados: [] }), tc(undefined, { titulo: 'Caso sin codigo asignado', objetivo: 'Verificar el caso que no trae codigo.', raVinculado: '', ursVinculados: [] })];
const PPQ = [tc('TC-PQ-001', { nivel: 'BAJO', tipoTC: 'BORDE' })];

async function armar(P, entrada) {
  return P.evaluate(async (e) => {
    try {
      const res = { URS: { 'URS-001': { descripcion: 'El sistema debe registrar los datos', criticidad: 'Alta', docCode: 'URS-DEMO-001' } }, RA: { 'RA-001': { descripcion: 'Riesgo de pérdida de datos', docCode: 'RA-DEMO-001' } } };
      const protoDe = (t) => (t.tcId && e.mapa[t.tcId]) || e.meta;
      const d = window.ValidationSuite.libroValidador.armarDocumento({ tcs: e.tcs, meta: e.meta, protocolos: e.protocolos, multi: e.multi, protoDe, paquete: e.paquete,
        resolverUrs: (id) => res.URS[id] || null, resolverRa: (id) => res.RA[id] || null, generadoPor: e.generadoPor, ahora: new Date(), origenDatos: e.origen });
      const blob = await window.ValidationSuite.renderDocument(d, { download: false });
      return { ok: true, paginas: window.__ultimo.paginas, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())) };
    } catch (x) { return { ok: false, error: String(x && x.message || x) }; }
  }, entrada);
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_lv_'));
  const m = await M.abrir();
  try {
    const P = m.page;
    await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'templates', 'libro-validador.js') }).catch(() => {});
    ok(await P.evaluate(() => !!(window.ValidationSuite.libroValidador && window.ValidationSuite.renderers.LIBRO_VALIDADOR)), 'el template del Libro del Validador esta registrado en el motor');
    const paquete = { code: 'DEMO-001', systemName: 'Sistema de demostración', systemVersion: '2.1', client: 'Organización de demostración', consultant: 'DRP Assurance' };
    const protoPOQ = { type: 'POQ', code: 'POQ-DEMO-001', version: '1.0' };

    // ---- un solo protocolo, con quien exporta ----
    const r1 = await armar(P, { tcs: POQ, meta: protoPOQ, protocolos: [protoPOQ], multi: false, mapa: {}, paquete, generadoPor: 'Persona de Prueba', origen: 'servidor' });
    ok(r1.ok, 'el libro de un protocolo se dibuja con el motor comun' + (r1.ok ? '' : ': ' + r1.error));
    let t1 = '';
    if (r1.ok) {
      const f1 = path.join(tmp, 'poq.pdf'); fs.writeFileSync(f1, Buffer.from(r1.bytes));
      const pags = E.textoPorPagina(f1);
      if (!pags) console.log('INFO: sin pdftotext; no se comprueba el texto del PDF');
      else {
        t1 = pags.join('\n');
        ok(/LIBRO DEL VALIDADOR/i.test(pags[0]) && /Validator Book/.test(pags[0]) && /Sistema de demostraci/.test(pags[0]), 'portada con el titulo «Libro del Validador», el sistema y su banda');
        ok(/CONTROL DE CAMBIOS/.test(pags[1]) && /MATRIZ DE APROBACIONES/.test(pags[1]) && /Persona de Prueba/.test(pags[1]) && /Exportación del Libro del Validador/.test(pags[1]), 'pagina 2: control de cambios y matriz con quien lo exporto y cuando');
        ok(/\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}/.test(pags[1]), 'pagina 2: fecha y hora reales de la exportacion');
        ok(/Pagina|Página 1 de/.test(pags[1]) && /DRP ASSURANCE/.test(pags[1]), 'encabezado y pie del tema (organizacion, Pagina X de N)');
        ['TC-OQ-001', 'TC-OQ-002', 'Caso sin codigo asignado'].forEach((id) => ok(t1.includes(id), 'el libro trae ' + id));
        ok(/Sin c.digo \(caso n/.test(t1) && !/TC-3\b/.test(t1), 'un caso sin codigo dice «Sin código», no un TC-n inventado');
        ['Objetivo', 'Precondiciones', 'Procedimiento', 'Resultado esperado', 'Criterio de aceptaci', 'Evidencia esperada', 'Trazabilidad cruzada', 'Grupo func', 'RPN'].forEach((x) => ok(t1.includes(x), 'seccion «' + x + '»'));
        ok(/El sistema debe registrar los datos/.test(t1) && /URS-DEMO-001/.test(t1) && /Riesgo de p.rdida de datos/.test(t1) && /RA-DEMO-001/.test(t1), 'la trazabilidad trae la descripcion del URS y del RA con su documento de origen');
        ok(/URS-009/.test(t1) && /no se encontr. en el documento cargado/.test(t1), 'un URS que no esta en el documento cargado lo dice, sin descripcion inventada');
        ok(/POQ POQ-DEMO-001 v1\.0/.test(t1), 'cada caso cita su protocolo y su version');
        ok(/servidor/.test(pags[0]), 'la portada dice de donde salieron los datos');
        ok(!/undefined|NaN|Invalid Date|\[object/.test(t1), 'sin «undefined», «NaN», «Invalid Date» ni «[object»');
        ok(pags.length >= 5, 'un caso por pagina despues de la portada y de la pagina 2 (' + pags.length + ' paginas)');
        if (process.env.MUESTRA_DIR) { fs.mkdirSync(process.env.MUESTRA_DIR, { recursive: true }); fs.copyFileSync(f1, path.join(process.env.MUESTRA_DIR, 'Libro_Validador_POQ.pdf')); }
      }
    }

    // ---- sin version, sin quien exporta ----
    const r2 = await armar(P, { tcs: POQ.slice(0, 1), meta: { type: 'POQ', code: 'POQ-DEMO-001', version: '' }, protocolos: [], multi: false, mapa: {}, paquete: {}, generadoPor: null, origen: null });
    ok(r2.ok, 'se dibuja un libro sin version, sin paquete y sin quien lo exporta' + (r2.ok ? '' : ': ' + r2.error));
    if (r2.ok) {
      const f2 = path.join(tmp, 'sin.pdf'); fs.writeFileSync(f2, Buffer.from(r2.bytes));
      const pags = E.textoPorPagina(f2);
      if (pags) {
        const t = pags.join('\n');
        ok(/No informado/.test(pags[1]) && /versi.n no informada/.test(t) && !/v1\.0/.test(t), 'sin datos: «No informado» y «versión no informada», sin un «v1.0» inventado');
        ok(!/undefined|NaN|Invalid Date/.test(t), 'sin datos: sin «undefined», «NaN» ni «Invalid Date»');
      }
    }

    // ---- libro completo: solo los protocolos cargados (aqui IQ y PQ; falta OQ) ----
    const pIQ = { type: 'PIQ', code: 'PIQ-DEMO-001', version: '1.0' }, pPQ = { type: 'PPQ', code: 'PPQ-DEMO-001', version: '2.0' };
    const mapa = { 'TC-IQ-001': pIQ, 'TC-PQ-001': pPQ };
    const r3 = await armar(P, { tcs: PIQ.concat(PPQ), meta: { type: 'COMPLETO', code: 'IQ + PQ', version: '' }, protocolos: [pIQ, pPQ], multi: true, mapa, paquete, generadoPor: 'Persona de Prueba', origen: 'sesión abierta del gestor' });
    ok(r3.ok, 'el libro completo se dibuja' + (r3.ok ? '' : ': ' + r3.error));
    if (r3.ok) {
      const f3 = path.join(tmp, 'multi.pdf'); fs.writeFileSync(f3, Buffer.from(r3.bytes));
      const pags = E.textoPorPagina(f3);
      if (pags) {
        const t = pags.join('\n');
        ok(/IQ . Instalaci/.test(t) && /PQ . Desempe/.test(t) && !/OQ . Operativa/.test(t), 'el libro completo abre una seccion por protocolo cargado (IQ y PQ) y no inventa la de OQ');
        ok(/PIQ-DEMO-001 v1\.0/.test(t) && /PPQ-DEMO-001 v2\.0/.test(t) && /LV-IQ-PQ/.test(t) && !/IQ-OQ-PQ/.test(t), 'cada protocolo con su codigo y su version; el codigo del libro nombra solo IQ-PQ');
        ok(/RA Score/.test(t) && /Criterios de aceptaci/.test(t) && /Nivel:\s*MEDIO/.test(t), 'los alias de PIQ (profundidad, criterios, raScore) se muestran como en la pantalla');
        ok(!/undefined|NaN|Invalid Date/.test(t), 'libro completo: sin «undefined», «NaN» ni «Invalid Date»');
        if (process.env.MUESTRA_DIR) fs.copyFileSync(f3, path.join(process.env.MUESTRA_DIR, 'Libro_Validador_IQ_PQ.pdf'));
      }
    }
    ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores.join(' | ') : ''));
  } finally { await m.cerrar(); fs.rmSync(tmp, { recursive: true, force: true }); }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(2); });
