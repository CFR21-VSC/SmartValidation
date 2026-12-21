// El editor visual (vista documento) de Alfa y el de la copia que trae Omega, con un URS y un HLRA armados por los redactores
// (JSON de tests/test_redactor_numeracion_documentos.py). No levanta ningun servidor: carga los scripts de cada copia en una pagina en blanco,
// dibuja el documento, comprueba una caja por seccion sin textos «desconocido»/undefined y que abrir y volcar SIN TOCAR NADA devuelve el
// mismo documento (lo que se guardaria). Un solo navegador, que se cierra siempre.
const fs = require('fs'), os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const { chromium } = require(path.resolve(__dirname, '..', '_playwright.cjs'));
const rutaUrs = process.argv[2] || path.join(os.tmpdir(), 'sv_urs_numeracion.json');
const rutaHlra = process.argv[3] || path.join(os.tmpdir(), 'sv_hlra_numeracion.json');
const URS = JSON.parse(fs.readFileSync(rutaUrs, 'utf8')), HLRA = JSON.parse(fs.readFileSync(rutaHlra, 'utf8'));
const casos = [['URS', URS.gamp4_completo], ['URS (agregar sobre existente)', URS.agregar_sobre_existente], ['HLRA con 3 brechas', HLRA.tres_brechas], ['HLRA sin brechas', HLRA.sin_brechas]];
const ARCHIVOS = ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/_iq-shared.js', 'templates/urs.js', 'templates/hlra.js', 'ui/visual-editor.js'];
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const diferencias = (a, b, ruta, out) => {
  if (out.length >= 5) return;
  if (JSON.stringify(a) === JSON.stringify(b)) return;
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) diferencias(a[k], b[k], ruta + '.' + k, out);
  } else out.push(ruta + ': ' + String(JSON.stringify(a)).slice(0, 60) + ' -> ' + String(JSON.stringify(b)).slice(0, 60));
};

(async () => {
  let browser;
  try {
    browser = await chromium.launch();
    for (const [app, dir] of [['Alfa', N.VSDIR], ['Omega (copia propia)', N.VSDIR_OMEGA]]) {
      const page = await browser.newPage();
      const errores = [];
      page.on('pageerror', (e) => errores.push(String(e)));
      await page.setContent('<!doctype html><html><body><div id="c"></div></body></html>');
      for (const rel of ARCHIVOS) await page.addScriptTag({ path: path.join(dir, rel) });
      for (const [nombre, doc] of casos) {
        const r = await page.evaluate((d) => {
          const c = document.getElementById('c');
          c.textContent = '';
          const VS = window.ValidationSuite;
          VS.visualEditor.render(d, c, { readOnly: false, hideApproval: true });
          const cajas = c.querySelectorAll('.ve-section').length;
          const hallado = ((c.textContent || '').match(/.{0,30}(desconocid|\[object|undefined|NaN(?![a-záéíóú])).{0,30}/i) || [''])[0];
          const salida = VS.visualEditor.serialize(JSON.parse(JSON.stringify(d)), c);
          const antes = JSON.stringify(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(d))));
          const despues = JSON.stringify(VS.armarContenidoDocumento(salida));
          return { cajas, hallado, salida, mismoPdf: antes === despues };
        }, doc);
        ok(r.cajas === doc.secciones.length, `[${app}] ${nombre}: una caja por seccion (${r.cajas} de ${doc.secciones.length})`);
        ok(!r.hallado, `[${app}] ${nombre}: sin «desconocido», [object, undefined ni NaN` + (r.hallado ? ': ' + r.hallado : ''));
        const dif = [];
        diferencias(doc.secciones, r.salida.secciones, 'secciones', dif);
        // lo que se guardaria al abrir y volcar sin tocar nada: en Alfa el JSON es identico; la copia de Omega es anterior y puede agregar
        // campos vacios o pasar `contenido` a `bloques`, que se informan (INFO) pero no cambian el PDF
        if (app === 'Alfa') ok(dif.length === 0, `[${app}] ${nombre}: abrir y volcar sin tocar nada devuelve las mismas secciones` + (dif.length ? ' -> ' + dif.join(' | ') : ''));
        else if (dif.length) console.log(`INFO [${app}] ${nombre}: el volcado difiere del original: ${dif.join(' | ')}`);
        ok(r.mismoPdf, `[${app}] ${nombre}: el PDF del documento volcado sin tocar nada es el mismo`);
      }
      ok(errores.length === 0, `[${app}] sin errores de JavaScript` + (errores.length ? ': ' + errores.join(' | ') : ''));
      await page.close();
    }
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++; }
  finally { if (browser) { try { await browser.close(); } catch (_) {} } }
  console.log(fallos ? `${fallos} fallos` : 'todo ok');
  process.exit(fallos ? 1 : 0);
})();
