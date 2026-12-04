// Formato DRP de los documentos (paso 2): el PDF se dibuja con UN tema (VS.tema, core/tema-documentos.js) por las piezas compartidas.
// Sin servidor: carga el motor en un Chromium sin cabeza (tests/docs/_motor-pdf.cjs) y mira la definicion que recibe pdfMake y el PDF.
// Comprueba:
//   A. (estatica) ningun archivo migrado conserva colores hex, tamanos de letra numericos, anchos 455 ni layouts en linea escritos a
//      mano (lista blanca explicita y justificada de excepciones);
//   B. margenes de pagina y layouts con nombre del tema;
//   C. color de encabezado de tabla = el del tema (en todos los fixtures);
//   D. portada con sus bloques (logo, organizacion, subtitulo, titulo ES y EN, banda con sistema y version, tabla de datos);
//   E. encabezado (logo, organizacion, nombre del documento, codigo) y pie (c) anio organizacion, codigo + version, Pagina X de N);
//   F. "Pagina X de N" sin contar la portada, en el PDF real;
//   G. marca de agua solo en aprobados (y "EN REVISION" en revision), segun la logica del estado;
//   H. pagina 2: control de cambios + matriz Rol / Nombre / Fecha; con firmas selladas suma la columna Firma y la firma;
//   I. colores de estado del tema.
const fs = require('fs');
const path = require('path');
const M = require('./_motor-pdf.cjs');

const VSDIR = path.join(M.SV, 'js', 'validation-suite');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// ---------- A. estatica ----------
// Archivos que todavia NO se migraron al tema (con su motivo). Quitar de la lista cuando se migren.
const SIN_MIGRAR = {
  'templates/aex.js': 'anexo de evidencias: tiene su propio paso despues de este',
  'core/tomo-iii.js': 'Tomo III (anexo de evidencias): mismo paso del AEX'
};
// Layouts en linea que se dejan a proposito (forma que no cubre un layout con nombre): archivo -> cantidad.
const LAYOUTS_EN_LINEA = {
  'templates/evir.js': 1,      // tarjeta con borde de 4 pt a izquierda y 2 pt a derecha, color por estado
  'core/book-builder.js': 1,   // lista de firmantes de la portada: linea horizontal mas gruesa arriba y abajo
  'core/tema-documentos.js': 99
};
function archivosMigrados() {
  const out = [];
  for (const dir of ['core', 'templates']) {
    for (const f of fs.readdirSync(path.join(VSDIR, dir))) {
      if (!f.endsWith('.js')) continue;
      out.push(dir + '/' + f);
    }
  }
  return out.sort();
}
for (const rel of archivosMigrados()) {
  if (rel === 'core/tema-documentos.js') continue;        // el tema ES el lugar de los literales
  if (SIN_MIGRAR[rel]) continue;
  const src = fs.readFileSync(path.join(VSDIR, rel), 'utf8');
  const sinComentarios = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');
  const hex = (sinComentarios.match(/#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b/g) || []);
  ok(hex.length === 0, `${rel}: sin colores hex escritos a mano` + (hex.length ? ` (${hex.slice(0, 4).join(', ')})` : ''));
  const fsz = (sinComentarios.match(/fontSize:\s*\d/g) || []);
  ok(fsz.length === 0, `${rel}: sin tamanos de letra numericos escritos a mano` + (fsz.length ? ` (${fsz.length})` : ''));
  const w455 = (sinComentarios.match(/\b455\b/g) || []);
  ok(w455.length === 0, `${rel}: sin anchos 455 escritos a mano`);
  const lay = (sinComentarios.match(/layout:\s*\{/g) || []).length;
  ok(lay <= (LAYOUTS_EN_LINEA[rel] || 0), `${rel}: layouts en linea ${lay} (permitidos ${LAYOUTS_EN_LINEA[rel] || 0})`);
}
for (const rel of Object.keys(SIN_MIGRAR)) ok(fs.existsSync(path.join(VSDIR, rel)), `lista de pendientes: ${rel} existe`);

(async () => {
  const m = await M.abrir();
  try {
    const P = m.page;
    // logo ficticio (cuadrado de color generado aqui): el producto lo toma de la configuracion de la organizacion
    await P.evaluate(() => {
      const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40;
      const c = cv.getContext('2d'); c.fillStyle = '#1e3a5f'; c.fillRect(0, 0, 40, 40); c.fillStyle = '#fff'; c.fillRect(10, 10, 20, 20);
      window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
    });
    const T = await P.evaluate(() => JSON.parse(JSON.stringify({ c: window.ValidationSuite.tema.color, m: window.ValidationSuite.tema.pagina.margenes, v: window.ValidationSuite.tema.version })));

    // ---------- B + C. todos los fixtures ----------
    let tablasConEncabezado = 0;
    for (const nombre of M.listarFixtures()) {
      const r = await P.evaluate(async (d) => {
        await window.ValidationSuite.renderDocument(d, { download: false });
        const dd = window.__ultimo.definicion, tema = window.ValidationSuite.tema;
        const res = { margenes: dd.pageMargins, nombres: Object.keys(dd.tableLayouts || {}), sinRegistrar: [], malEncabezado: [], conEncabezado: 0 };
        (function rec(n, ruta) {
          if (n == null || typeof n !== 'object') return;
          if (Array.isArray(n)) { n.forEach((x, i) => rec(x, ruta + '/' + i)); return; }
          if (n.table && Array.isArray(n.table.body)) {
            if (typeof n.layout === 'string' && !(dd.tableLayouts && dd.tableLayouts[n.layout]) && !['noBorders', 'headerLineOnly', 'lightHorizontalLines'].includes(n.layout)) res.sinRegistrar.push(ruta);   // los tres nombres de pdfMake se admiten
            const h = n.table.headerRows === 1 && n.table.body[0] && n.table.body[0][0];
            if (h && h.color === tema.color.blanco && h.bold && h.fillColor) {
              res.conEncabezado++;
              if (h.fillColor !== tema.color.primario) res.malEncabezado.push(ruta + ' ' + h.fillColor);
            }
            n.table.body.forEach((f, ri) => Array.isArray(f) && f.forEach((c, ci) => rec(c, ruta + '/t' + ri + '.' + ci)));
          }
          ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (Array.isArray(n[k])) rec(n[k], ruta + '/' + k); });
        })(dd.content, 'c');
        return res;
      }, M.leerFixture(nombre));
      ok(JSON.stringify(r.margenes) === JSON.stringify(T.m), `${nombre}: margenes de pagina = los del tema ${JSON.stringify(T.m)}`);
      ok(['estandar', 'media', 'densa', 'portadaDatos', 'banda', 'caja'].every(n => r.nombres.includes(n)), `${nombre}: layouts con nombre del tema registrados en tableLayouts`);
      ok(r.sinRegistrar.length === 0, `${nombre}: ningun layout por nombre sin registrar`);
      ok(r.malEncabezado.length === 0, `${nombre}: encabezados de tabla (${r.conEncabezado}) con el azul del tema ${T.c.primario}` + (r.malEncabezado.length ? ': ' + r.malEncabezado.slice(0, 3).join(', ') : ''));
      tablasConEncabezado += r.conEncabezado;
    }
    ok(tablasConEncabezado > 100, `se revisaron ${tablasConEncabezado} tablas con encabezado en los ${M.listarFixtures().length} fixtures`);

    // ---------- D, E, F, G, H. un documento completo ----------
    const ra = M.leerFixture('ra-drp-sis-001');
    const info = await P.evaluate(async (d) => {
      await window.ValidationSuite.renderDocument(d, { download: false });
      const dd = window.__ultimo.definicion;
      const idxCorte = dd.content.findIndex(n => n && n.pageBreak === 'after' && n.text === '');
      const portada = dd.content.slice(0, idxCorte + 1);
      const textos = [];
      (function rec(n) {
        if (n == null) return;
        if (typeof n === 'string') { textos.push(n); return; }
        if (Array.isArray(n)) { n.forEach(rec); return; }
        if (typeof n.text === 'string') textos.push(n.text);
        else if (n.text) rec(n.text);
        ['stack', 'columns'].forEach(k => n[k] && rec(n[k]));
        if (n.table) n.table.body.forEach(f => f.forEach(rec));
      })(portada);
      const tablaBanda = portada.find(n => n.table && n.table.widths && n.table.widths.length === 1);
      const tablaDatos = portada.find(n => n.table && n.table.widths && n.table.widths.length === 2);
      const wm = dd.watermark || null;
      return {
        hayLogo: portada.some(n => !!n.image),   // pdfMake cambia el data URL por una clave interna
        textos, bandaFill: tablaBanda && tablaBanda.table.body[0][0].fillColor,
        datosFilas: tablaDatos ? tablaDatos.table.body.length : 0,
        datosLayout: tablaDatos && Object.keys(tablaDatos.layout).length > 0,
        h1: JSON.stringify(dd.header(1, 6)), h2: JSON.stringify(dd.header(2, 6)),
        f1: JSON.stringify(dd.footer(1, 6)), f3: JSON.stringify(dd.footer(3, 6)), f6: JSON.stringify(dd.footer(6, 6)),
        wm: wm && wm.text, wmColor: wm && wm.color
      };
    }, ra);
    const pk = ra.package, doc = ra.document;
    ok(info.hayLogo, 'portada: logo');
    ok(info.textos.includes((pk.consultant || 'DRP Assurance').toUpperCase()), 'portada: organizacion emisora (dato del paquete: ' + (pk.consultant || 'DRP Assurance') + ')');
    ok(info.textos.includes('Sistema de Gestión de Calidad GxP'), 'portada: subtitulo');
    ok(info.textos.includes(String(doc.titleEs).toUpperCase()), 'portada: titulo en castellano');
    ok(info.textos.includes(doc.titleEn), 'portada: titulo en ingles');
    ok(info.textos.includes(pk.systemName) && info.textos.some(t => /Versión/.test(t)), 'portada: banda con el sistema y la version');
    ok(info.bandaFill === T.c.primario, 'portada: banda en el azul del tema');
    ok(info.datosFilas >= 5 && info.datosLayout, `portada: tabla de datos (${info.datosFilas} filas)`);
    ok(!info.textos.some(t => /DOCUMENTO DE DEMOSTRACI/i.test(t)), 'portada: sin banda de documento de demostracion');
    const code = doc.code || (ra.type + '-' + pk.code);
    ok(info.h1 === 'null' && info.f1 === 'null', 'la portada no lleva encabezado ni pie de pagina');
    ok(info.h2.includes('data:image') && info.h2.includes((pk.consultant || 'DRP Assurance').toUpperCase()) && info.h2.includes(code) && (doc.headerTitle ? info.h2.includes(doc.headerTitle) : true),
      'encabezado: logo, organizacion, nombre del documento y codigo');
    ok(info.f3.includes('© ') && info.f3.includes(pk.consultant || 'DRP Assurance') && info.f3.includes(code + ' v' + doc.version) && info.f3.includes('Página 2 de 5'),
      'pie: (c) anio organizacion, codigo + version y "Pagina 2 de 5" (pagina 3 de 6 sin contar la portada)');
    ok(info.f6.includes('Página 5 de 5'), 'pie: la ultima pagina dice "Pagina N de N"');
    ok(info.wm === 'APROBADO' && info.wmColor === T.c.marcaAprobado, 'marca de agua APROBADO en un documento aprobado, con el color del tema');

    // F. el PDF real: pagina 2 = "Pagina 1 de N-1"; la portada sin numero
    await P.addScriptTag({ path: path.join(M.SV, 'lib', 'pdf.min.js') });
    const worker = fs.readFileSync(path.join(M.SV, 'lib', 'pdf.worker.min.js'), 'utf8');
    await P.evaluate((w) => { pdfjsLib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(new Blob([w], { type: 'text/javascript' })); }, worker);
    const pdfTxt = await P.evaluate(async (d) => {
      const blob = await window.ValidationSuite.renderDocument(d, { download: false });
      const doc = await pdfjsLib.getDocument({ data: new Uint8Array(await blob.arrayBuffer()) }).promise;
      const txt = async (n) => (await (await doc.getPage(n)).getTextContent()).items.map(i => i.str).join(' ').replace(/\s+/g, ' ');
      return { n: doc.numPages, p1: await txt(1), p2: await txt(2), pn: await txt(doc.numPages) };
    }, ra).catch(e => ({ error: String(e && e.message || e) }));
    if (pdfTxt.error) {
      ok(false, 'PDF real: no se pudo leer con pdf.js (' + pdfTxt.error.slice(0, 120) + ')');
    } else {
      ok(!/Página \d+ de \d+/.test(pdfTxt.p1), 'PDF real: la portada no lleva "Pagina X de N"');
      ok(pdfTxt.p2.includes('Página 1 de ' + (pdfTxt.n - 1)), `PDF real: la pagina 2 dice "Pagina 1 de ${pdfTxt.n - 1}" (la portada no cuenta)`);
      ok(pdfTxt.pn.includes(`Página ${pdfTxt.n - 1} de ${pdfTxt.n - 1}`), `PDF real: la ultima pagina dice "Pagina ${pdfTxt.n - 1} de ${pdfTxt.n - 1}"`);
      ok(/CONTROL DE CAMBIOS/.test(pdfTxt.p2) && /MATRIZ DE APROBACIONES/.test(pdfTxt.p2), 'PDF real: la pagina 2 tiene el control de cambios y la matriz de aprobaciones');
    }

    // G. marca de agua segun el estado
    const marca = async (estado) => P.evaluate(async ([d, e]) => {
      d.document.status = e; delete d.document.estado;
      await window.ValidationSuite.renderDocument(d, { download: false });
      const w = window.__ultimo.definicion.watermark; return w ? w.text : null;
    }, [JSON.parse(JSON.stringify(ra)), estado]);
    ok(await marca('Aprobado') === 'APROBADO', 'marca de agua: Aprobado -> APROBADO');
    ok(await marca('Borrador') === null, 'marca de agua: Borrador -> sin marca');
    ok(await marca('en_revision') === 'EN REVISIÓN', 'marca de agua: en_revision -> EN REVISION (el estado se interpreta como hasta ahora)');

    // H. pagina 2: matriz de aprobaciones
    const matriz = async (signers) => P.evaluate(async ([d, s]) => {
      if (s) d._sealedSigners = s;
      await window.ValidationSuite.renderDocument(d, { download: false });
      const dd = window.__ultimo.definicion;
      const tablas = []; (function rec(n) { if (n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; } if (n.table) tablas.push(n); if (Array.isArray(n.stack)) rec(n.stack); })(dd.content);
      const t = tablas.find(n => (n.table.body[0] || []).some(c => c && c.text === 'Rol'));
      const celdas = (f) => f.map(c => (c && typeof c.text === 'string') ? c.text : '');
      const textos = []; (function rec(n) { if (n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; } if (typeof n.text === 'string') textos.push(n.text); if (Array.isArray(n.stack)) rec(n.stack); })(dd.content);
      return { cab: celdas(t.table.body[0]), filas: t.table.body.slice(1).map(celdas), fuentes: JSON.stringify(t).includes('DancingScript'), fillCab: t.table.body[0][0].fillColor, titulo: textos.includes('MATRIZ DE APROBACIONES') };
    }, [JSON.parse(JSON.stringify(ra)), signers]);
    const sin = await matriz(null);
    ok(JSON.stringify(sin.cab) === JSON.stringify(['Rol', 'Nombre', 'Fecha']) && sin.titulo, 'pagina 2: matriz Rol / Nombre / Fecha, sin columna de firma, cuando no hay firmas selladas');
    ok(sin.fillCab === T.c.primario, 'pagina 2: encabezado de la matriz en el azul del tema');
    const quien = ra.matrizAprobaciones[0] ? ra.matrizAprobaciones[0].nombre : 'Persona de prueba';
    const con = await matriz([
      { role_label: 'Revisor', display_name: quien, signature_name: 'Firma Uno', signed_at: 1780000000, username: 'u1', audit_hash: 'AB'.repeat(32) },
      { role_label: 'Aprobador', display_name: 'Otra Persona de Prueba', signed_at: 1780000100, username: 'u2' }
    ]);
    ok(con.cab.join('|') === 'Rol|Nombre|Fecha|Firma', 'pagina 2: con firmas selladas la matriz suma la columna Firma');
    ok(con.fuentes && con.filas.some(f => f.includes('Firma Uno')), 'pagina 2: la firma del firmante aparece en cursiva junto a su nombre');
    ok(con.filas.some(f => f[1] === 'Otra Persona de Prueba' && f[0] === 'Aprobador'), 'pagina 2: quien firmo y no figuraba en la matriz se agrega con su rol, nombre y fecha');
    ok(con.filas.length === sin.filas.length + 1, 'pagina 2: las filas de la matriz del documento se conservan');

    // I. estados
    const est = await P.evaluate(() => { const t = window.ValidationSuite.tema; return { p: t.estado('PASS'), f: t.estado('fail'), n: t.estado('N/A'), c: t.estado('CUMPLE'), pa: t.estado('PARCIAL'), a: t.estado('ALTO'), me: t.estado('MEDIO'), b: t.estado('BAJO'), ap: t.estado('Aprobado'), x: t.estado('Texto comun') }; });
    ok(est.p.color === T.c.ok && est.c.color === T.c.ok && est.b.color === T.c.ok && est.ap.color === T.c.ok, 'estados: PASS / CUMPLE / BAJO / Aprobado en verde del tema');
    ok(est.f.color === T.c.error && est.a.color === T.c.error, 'estados: FAIL / ALTO en rojo del tema');
    ok(est.n.color === T.c.aviso && est.pa.color === T.c.aviso && est.me.color === T.c.aviso, 'estados: N/A / PARCIAL / MEDIO en ambar del tema');
    ok(est.x === null, 'estados: un texto comun no se colorea');
    ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } finally { await m.cerrar(); }
  console.log(fallos ? 'pdf-formato-drp: FALLARON ' + fallos : 'pdf-formato-drp: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
