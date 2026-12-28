// Ayudante de las pruebas de PDF: carga el motor de documentos (los mismos scripts, en el mismo orden que usa la
// aplicacion clasica) en un Chromium sin cabeza, SIN servidor, y dibuja un documento con ValidationSuite.renderDocument.
// Captura la definicion que recibe pdfMake (con sus funciones de layout) y mide cada tabla.
const fs = require('fs');
const path = require('path');
const { chromium } = require('../_playwright.cjs');

const SV = path.resolve(__dirname, '..', '..');
const SCRIPTS = [
  'lib/pdfmake.min.js', 'lib/vfs_fonts.js',
  'js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/nombres-documentos.js', 'js/validation-suite/core/template-base.js', 'js/validation-suite/core/shared-renderers.js',
  'js/validation-suite/core/document-renderer.js',
  'js/validation-suite/templates/hlra.js', 'js/validation-suite/templates/vp.js', 'js/validation-suite/templates/urs.js',
  'js/validation-suite/templates/frs.js', 'js/validation-suite/templates/ds.js', 'js/validation-suite/templates/ra.js',
  'js/validation-suite/templates/ira.js', 'js/validation-suite/templates/rrm.js', 'js/validation-suite/templates/mtr.js',
  'js/validation-suite/templates/_iq-shared.js', 'js/validation-suite/templates/piq.js', 'js/validation-suite/templates/iiq.js',
  'js/validation-suite/templates/poq.js', 'js/validation-suite/templates/ioq.js', 'js/validation-suite/templates/ppq.js',
  'js/validation-suite/templates/ipq.js', 'js/validation-suite/templates/ncr.js', 'js/validation-suite/templates/release-report.js',
  'js/validation-suite/templates/vsr.js', 'js/validation-suite/templates/aex.js', 'js/validation-suite/templates/evra.js',
  'js/validation-suite/templates/evprot.js', 'js/validation-suite/templates/evir.js',
].map(p => path.join(SV, p));

const DIR_FIXTURES = path.join(SV, 'tests', 'fixtures');
// En la carpeta conviven listas auxiliares de las pruebas del gestor clasico (no son documentos): se dejan afuera por nombre.
const NO_SON_DOCUMENTOS = /^(gestor-|superficie-)/;
const listarFixtures = () => fs.readdirSync(DIR_FIXTURES).filter(f => f.endsWith('.json') && !NO_SON_DOCUMENTOS.test(f)).sort().map(f => f.replace(/\.json$/, ''));
const leerFixture = (n) => JSON.parse(fs.readFileSync(path.join(DIR_FIXTURES, n + '.json'), 'utf8'));

// Se ejecuta DENTRO de la pagina: recorre el docDefinition y mide cada tabla.
function medirDefinicion(dd, anchoUtil) {
  const tablas = [];
  const esFn = (v) => typeof v === 'function';
  const LAYOUT_BASE = { hLineWidth: 1, vLineWidth: 1, paddingLeft: 4, paddingRight: 4 };   // valores por defecto de pdfMake
  const valorLayout = (layout, clave, i, nodo) => {
    // un layout por nombre se resuelve con docDefinition.tableLayouts (como hace pdfMake)
    if (typeof layout === 'string') layout = dd.tableLayouts && dd.tableLayouts[layout];
    if (layout && typeof layout === 'object' && esFn(layout[clave])) { try { return layout[clave](i, nodo, 0) || 0; } catch (_) { return 0; } }
    return LAYOUT_BASE[clave];
  };
  const margenH = (m) => {
    if (m == null) return 0;
    if (typeof m === 'number') return m * 2;
    if (m.length === 2) return m[0] * 2;
    if (m.length === 4) return m[0] + m[2];
    return 0;
  };
  function medirTabla(nodo, avail, ruta) {
    const t = nodo.table;
    const layout = nodo.layout;
    const info = { ruta, columnas: (t.widths || []).length, filas: (t.body || []).length };
    if (layout === undefined) info.layout = 'ninguno';
    else if (typeof layout === 'string') info.layout = (dd.tableLayouts && dd.tableLayouts[layout]) ? 'nombre:' + layout : 'NOMBRE-SIN-REGISTRAR:' + layout;
    else if (layout && typeof layout === 'object') {
      const claves = Object.keys(layout);
      info.layout = claves.length === 0 ? 'VACIO' : (claves.some(k => esFn(layout[k])) ? 'funciones' : 'datos');
    } else info.layout = 'otro';
    info.layoutPerdido = info.layout === 'VACIO';
    const w = t.widths;
    info.anchos = Array.isArray(w) ? w.slice() : w;
    const celda0 = t.body && t.body[0] && t.body[0][0];
    info.muestra = String(celda0 && typeof celda0 === 'object' ? (typeof celda0.text === 'string' ? celda0.text : JSON.stringify(celda0.text || '').slice(0, 40)) : celda0 || '').slice(0, 40);
    if (Array.isArray(w) && w.length) {
      const num = w.filter(x => typeof x === 'number');
      const otros = w.filter(x => typeof x !== 'number');
      const n = w.length;
      let pad = 0, lineas = 0;
      for (let i = 0; i < n; i++) pad += valorLayout(layout, 'paddingLeft', i, nodo) + valorLayout(layout, 'paddingRight', i, nodo);
      for (let i = 0; i <= n; i++) lineas += valorLayout(layout, 'vLineWidth', i, nodo);
      info.sumaNumericos = Math.round(num.reduce((a, b) => a + b, 0) * 100) / 100;
      info.relleno = pad; info.lineas = Math.round(lineas * 100) / 100;
      info.otrosAnchos = otros.length;
      info.total = Math.round((info.sumaNumericos + pad + lineas) * 100) / 100;
      info.soloNumericos = otros.length === 0;
      info.disponible = avail == null ? null : Math.round(avail * 100) / 100;
      // columnas numericas que no alcanzan para su identificador mas largo en una sola linea (se mide con la fuente real)
      info.exceso = (avail != null && otros.length === 0) ? Math.round((info.total - avail) * 100) / 100 : null;
      info.desborda = info.exceso != null && info.exceso > 1;
    }
    // Identificadores (TC-OQ-029, URS-001, RA-007...) que no entran en una sola linea de su columna (solo anchos numericos)
    info.idsPartidos = [];
    if (Array.isArray(w) && window.__medirTexto) {
      (t.body || []).forEach(fila => (fila || []).forEach((celda, c) => {
        if (typeof w[c] !== 'number' || celda == null) return;
        const texto = typeof celda === 'string' ? celda : (celda && typeof celda.text === 'string' ? celda.text : null);
        const esId = texto && texto.trim().length <= 12 && /^[A-Z]{2,5}(-[A-Z0-9]{1,5}){0,3}-\d{2,4}$/.test(texto.trim());
        const esPalabraEncabezado = texto && fila === t.body[0] && /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9.]{3,14}$/.test(texto.trim());
        if (!texto || celda.colSpan > 1 || !(esId || esPalabraEncabezado)) return;
        const m = (celda && celda.margin) || 0;
        const mh = typeof m === 'number' ? m * 2 : (m.length === 4 ? m[0] + m[2] : (m.length === 2 ? m[0] * 2 : 0));
        const necesita = window.__medirTexto(texto.trim(), (celda && celda.fontSize) || 10, !!(celda && celda.bold));
        const disponible = w[c] - mh;
        if (necesita > disponible + 0.2) info.idsPartidos.push({ texto: texto.trim(), necesita: Math.round(necesita * 10) / 10, disponible: Math.round(disponible * 10) / 10 });
      }));
    }
    tablas.push(info);
  }
  function recorrer(nodo, avail, ruta) {
    if (nodo == null || typeof nodo !== 'object') return;
    if (Array.isArray(nodo)) { nodo.forEach((n, i) => recorrer(n, avail, ruta + '/' + i)); return; }
    const mh = margenH(nodo.margin);
    const aqui = avail == null ? null : avail - mh;
    if (nodo.table && nodo.table.body) {
      medirTabla(nodo, aqui, ruta);
      // tablas anidadas en celdas: se cuentan (layout), no se miden en ancho
      nodo.table.body.forEach((fila, r) => (fila || []).forEach((celda, c) => recorrer(celda, null, ruta + `/t${r}.${c}`)));
    }
    if (Array.isArray(nodo.stack)) recorrer(nodo.stack, aqui, ruta + '/stack');
    if (Array.isArray(nodo.columns)) recorrer(nodo.columns, null, ruta + '/col');
    ['ul', 'ol'].forEach(k => { if (Array.isArray(nodo[k])) recorrer(nodo[k], null, ruta + '/' + k); });
  }
  recorrer(dd.content, anchoUtil, 'c');
  return tablas;
}

async function abrir() {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const errores = [];
  page.on('pageerror', e => errores.push(String(e.message || e).slice(0, 300)));
  await page.setContent('<div id="app"></div>');
  for (const s of SCRIPTS) {
    if (!fs.existsSync(s)) throw new Error('falta ' + s);
    await page.addScriptTag({ path: s });
  }
  await page.evaluate(async () => {
    // Tipografia real del PDF (Roboto embebida) para medir textos con canvas
    const fam = (clave, peso) => {
      const f = pdfMake.fonts && pdfMake.fonts.Roboto && pdfMake.fonts.Roboto[clave];
      const b64 = f && pdfMake.vfs && pdfMake.vfs[f];
      if (!b64) return null;
      const bin = atob(b64); const u8 = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      return new FontFace('SVRoboto', u8.buffer, { weight: peso }).load().then(ff => { document.fonts.add(ff); return true; });
    };
    await Promise.all([fam('normal', '400'), fam('bold', '700')]);
    const cv = document.createElement('canvas').getContext('2d');
    window.__medirTexto = (txt, size, bold) => { cv.font = (bold ? '700 ' : '400 ') + size + 'px SVRoboto'; return cv.measureText(txt).width; };
  });
  await page.evaluate((fnMedir) => {
    window.__medir = new Function('return ' + fnMedir)();
    window.__ultimo = null;
    const orig = pdfMake.createPdf.bind(pdfMake);
    pdfMake.createPdf = function (dd) {
      const util = 595.28 - dd.pageMargins[0] - dd.pageMargins[2];
      const reg = { util, tablas: window.__medir(dd, util), paginas: 0, margenes: dd.pageMargins, definicion: dd };
      const f0 = dd.footer;
      dd.footer = function (cur, total) { if (total > reg.paginas) reg.paginas = total; return typeof f0 === 'function' ? f0.apply(this, arguments) : f0; };
      window.__ultimo = reg;
      return orig(dd);
    };
  }, medirDefinicion.toString());
  const dibujar = async (data) => {
    const r = await page.evaluate(async (d) => {
      try {
        const blob = await window.ValidationSuite.renderDocument(d, { download: false });
        const u = window.__ultimo;
        const bytes = Array.from(new Uint8Array(await blob.arrayBuffer()));
        return { ok: true, paginas: u.paginas, util: u.util, tablas: u.tablas, bytes };
      } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    }, data);
    if (r.bytes) { r.buffer = Buffer.from(r.bytes); delete r.bytes; }
    return r;
  };
  return { page, errores, dibujar, cerrar: () => browser.close() };
}

module.exports = { abrir, listarFixtures, leerFixture, SV, SCRIPTS };
