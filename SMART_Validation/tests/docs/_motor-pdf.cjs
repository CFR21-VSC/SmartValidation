// Ayudante de las pruebas de PDF: carga el motor de documentos (los mismos scripts, en el mismo orden que usa la
// aplicacion clasica) en un Chromium sin cabeza, SIN servidor, y dibuja un documento con ValidationSuite.renderDocument.
// Captura la definicion que recibe pdfMake (con sus funciones de layout) y mide cada tabla.
const fs = require('fs');
const path = require('path');
const { chromium } = require('../_playwright.cjs');

const SV = path.resolve(__dirname, '..', '..');
const SCRIPTS = [
  'lib/pdfmake.min.js', 'lib/vfs_fonts.js',
  'js/validation-suite/core/template-base.js', 'js/validation-suite/core/shared-renderers.js',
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
const listarFixtures = () => fs.readdirSync(DIR_FIXTURES).filter(f => f.endsWith('.json')).sort().map(f => f.replace(/\.json$/, ''));
const leerFixture = (n) => JSON.parse(fs.readFileSync(path.join(DIR_FIXTURES, n + '.json'), 'utf8'));

// Se ejecuta DENTRO de la pagina: recorre el docDefinition y mide cada tabla.
function medirDefinicion(dd, anchoUtil) {
  const tablas = [];
  const esFn = (v) => typeof v === 'function';
  const LAYOUT_BASE = { hLineWidth: 1, vLineWidth: 1, paddingLeft: 4, paddingRight: 4 };   // valores por defecto de pdfMake
  const valorLayout = (layout, clave, i, nodo) => {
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
    else if (typeof layout === 'string') info.layout = 'nombre:' + layout;
    else if (layout && typeof layout === 'object') {
      const claves = Object.keys(layout);
      info.layout = claves.length === 0 ? 'VACIO' : (claves.some(k => esFn(layout[k])) ? 'funciones' : 'datos');
    } else info.layout = 'otro';
    info.layoutPerdido = info.layout === 'VACIO';
    const w = t.widths;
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
