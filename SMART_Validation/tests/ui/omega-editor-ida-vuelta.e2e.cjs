// Abrir un documento en el editor visual y volcarlo sin tocar nada devuelve un JSON IDENTICO (igualdad profunda), con el editor de Alfa y con el de
// la copia de Omega, para cada fixture de tests/fixtures/ y los URS y HLRA armados por los redactores (carpeta temporal; los genera
// tests/test_redactor_numeracion_documentos.py). Aplica ademas el filtro que review.html de Omega usa al guardar (quita document/package/
// controlCambios/matrizAprobaciones si el original no los traia). Sin servidor: scripts en una pagina en blanco. Un solo Chromium, se cierra siempre.
// Uso: node tests/ui/omega-editor-ida-vuelta.e2e.cjs [urs.json] [hlra.json] [frs.json]
const fs = require('fs'), os = require('os'), path = require('path');
const N = require('./_numeracion.cjs');
const { chromium } = require(path.resolve(__dirname, '..', '_playwright.cjs'));
const FIX = path.join(__dirname, '..', 'fixtures');
const casos = [];
for (const f of fs.readdirSync(FIX).filter((x) => x.endsWith('.json')).sort()) {
  const d = JSON.parse(fs.readFileSync(path.join(FIX, f), 'utf8'));
  if (d && d.type && Array.isArray(d.secciones)) casos.push([f, d]);
}
for (const [arg, def, pre] of [[2, 'sv_urs_numeracion.json', 'urs:'], [3, 'sv_hlra_numeracion.json', 'hlra:'], [4, 'sv_frs_numeracion.json', 'frs:']]) {
  const ruta = process.argv[arg] || path.join(os.tmpdir(), def);
  if (!fs.existsSync(ruta)) { console.log('AVISO: no esta ' + ruta); continue; }
  for (const [n, d] of Object.entries(JSON.parse(fs.readFileSync(ruta, 'utf8')))) casos.push([pre + n, d]);
}
const SCRIPTS = ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/document-validator.js',
  'templates/_iq-shared.js', 'templates/hlra.js', 'templates/vp.js', 'templates/urs.js', 'templates/frs.js', 'templates/ds.js', 'templates/ra.js', 'templates/ira.js',
  'templates/rrm.js', 'templates/mtr.js', 'templates/piq.js', 'templates/iiq.js', 'templates/poq.js', 'templates/ioq.js', 'templates/ppq.js', 'templates/ipq.js',
  'templates/ncr.js', 'templates/vsr.js', 'templates/aex.js', 'templates/evra.js', 'templates/evprot.js', 'templates/evir.js', 'templates/release-report.js', 'ui/visual-editor.js'];
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const dif = (a, b, ruta, out) => {
  if (out.length >= 4 || JSON.stringify(a) === JSON.stringify(b)) return;
  if (a && b && typeof a === 'object' && typeof b === 'object') { for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) dif(a[k], b[k], ruta + '.' + k, out); }
  else out.push(ruta + ': ' + String(JSON.stringify(a)).slice(0, 50) + ' -> ' + String(JSON.stringify(b)).slice(0, 50));
};
(async () => {
  let browser;
  try {
    browser = await chromium.launch();
    for (const [app, dir] of [['Alfa', N.VSDIR], ['Omega', N.VSDIR_OMEGA]]) {
      const page = await browser.newPage();
      const errores = [];
      page.on('pageerror', (e) => errores.push(String(e)));
      await page.setContent('<!doctype html><html><body><div id="c"></div></body></html>');
      for (const rel of SCRIPTS) await page.addScriptTag({ path: path.join(dir, rel) });
      for (const [nombre, doc] of casos) {
        const r = await page.evaluate((d) => {
          const c = document.getElementById('c'); c.textContent = '';
          const VS = window.ValidationSuite;
          VS.visualEditor.render(JSON.parse(JSON.stringify(d)), c, { readOnly: false, hideApproval: true });
          const orig = JSON.parse(JSON.stringify(d));
          const s = VS.visualEditor.serialize(orig, c);
          ['document', 'package', 'controlCambios', 'matrizAprobaciones'].forEach((k) => { if (!Object.prototype.hasOwnProperty.call(d, k)) delete s[k]; });
          return { s, cajas: c.querySelectorAll('.ve-section').length };
        }, doc);
        const out = []; dif(doc, r.s, '', out);
        ok(out.length === 0, `[${app}] ${nombre}: abrir y volcar sin tocar nada devuelve el mismo JSON` + (out.length ? ' -> ' + out.join(' | ') : ''));
      }
      ok(errores.length === 0, `[${app}] sin errores de JavaScript` + (errores.length ? ': ' + errores.join(' | ') : ''));
      await page.close();
    }
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++; }
  finally { if (browser) { try { await browser.close(); } catch (_) {} } }
  console.log(fallos ? `${fallos} fallos` : 'todo ok');
  process.exit(fallos ? 1 : 0);
})();
