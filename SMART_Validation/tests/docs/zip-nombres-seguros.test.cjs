// Nombres dentro del ZIP: ni el Tomo III (core/tomo-iii.js) ni la carpeta del proyecto (core/project-folder.js) arman una ruta con
// componentes «.» / «..» ni con separadores que vengan de un dato (codigo de AEX, TC, nombre de adjunto). Sin servidor ni navegador.
// Uso: node tests/docs/zip-nombres-seguros.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm');
const RAIZ = path.resolve(__dirname, '..', '..');
const JSZip = require(path.join(RAIZ, 'lib', 'jszip.min.js'));
const C = require(path.join(RAIZ, 'js', 'validation-suite', 'core', 'aex-custodia.js'));
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const BS = String.fromCharCode(92);
const malo = (n) => n.split('/').some((c) => c === '.' || c === '..');

const srcT = fs.readFileSync(path.join(RAIZ, 'js', 'validation-suite', 'core', 'tomo-iii.js'), 'utf8');
const srcP = fs.readFileSync(path.join(RAIZ, 'js', 'validation-suite', 'core', 'project-folder.js'), 'utf8');

(async () => {
  // --- Tomo III: de punta a punta ---
  const win = { crypto: require('crypto').webcrypto, ValidationSuite: { aexCustodia: C } };
  const ctx = { window: win, JSZip, Blob, URL, console: { warn() {}, log() {}, error() {} }, atob: (s) => Buffer.from(s, 'base64').toString('binary'), btoa: (s) => Buffer.from(s, 'binary').toString('base64'), TextEncoder, Uint8Array, Promise, Date, JSON, Math, String, Array, Object, decodeURIComponent, unescape, encodeURIComponent, setTimeout, pdfMake: {}, document: { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } } };
  vm.createContext(ctx); vm.runInContext(srcT, ctx);
  const img = 'data:image/png;base64,' + Buffer.from('contenido-inventado').toString('base64');
  const ev = (extra) => Object.assign({ descripcion: 'Captura', image: img, timestamp: '2026-01-01T10:00:00Z' }, extra || {});
  const aex = (code, tests) => ({ type: 'AEX', data: { package: { code: 'PKG-T', systemName: 'Sistema inventado' }, document: { code }, secciones: [{ tipo: 'aex-registro-tc', tests }] } });
  const r = await win.ValidationSuite.tomoIII.generate([
    aex('..', [{ tcId: '..', titulo: 'A', evidencias: [ev({ originalFileName: '...png' }), ev({ originalFileName: '..' })] }]),
    aex('.', [{ tcId: '.', titulo: 'B', evidencias: [ev()] }]),
    aex('../../x', [{ tcId: ['..', '..', 'y'].join(BS), titulo: 'C', evidencias: [ev({ originalFileName: '../../evil.png' })] }])
  ], { onProgress() {} });
  const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
  const nombres = Object.keys(zip.files);
  ok(nombres.some((n) => /^evidencias\//.test(n)), 'el ZIP del Tomo III trae evidencias (' + nombres.filter((n) => /^evidencias\//.test(n)).length + ')');
  const archivos = nombres.filter((n) => !zip.files[n].dir && n !== 'MANIFEST.json' && n !== 'LEEME.txt');
  ok(archivos.length === 4 && archivos.every((n) => /^evidencias\/[^/]+\/[^/]+\/[^/]+$/.test(n) && !/^\.+$/.test(n.split('/')[1]) && !/^\.+$/.test(n.split('/')[2])),
    'las 4 evidencias quedan en evidencias/<AEX>/<TC>/<archivo> (sin subir de nivel): ' + archivos.join(' | '));
  ok(!nombres.some(malo), 'ninguna entrada del Tomo III tiene un componente «.» o «..»' + (nombres.filter(malo).length ? ': ' + nombres.filter(malo).join(', ') : ''));

  // --- project-folder: safeName y saneo del nombre de adjunto, extraidos del codigo real ---
  const a = srcP.indexOf('function safeName'), b = srcP.indexOf('/** Adjunta un Blob');
  const g = {};
  vm.runInNewContext(srcP.slice(a, b) + '\nthis.safeName = safeName; this.safeFileName = typeof safeFileName === "function" ? safeFileName : null;', g);
  ok(g.safeName('..') === '_' && g.safeName('.') === '_' && g.safeName('...') === '_', 'project-folder safeName: solo puntos -> «_»');
  ok(g.safeName('') === '_', 'project-folder safeName: vacio -> «_»');
  ok(g.safeName('URS 1.0') === 'URS_1.0', 'project-folder safeName: nombre normal intacto');
  ok(typeof g.safeFileName === 'function', 'project-folder tiene safeFileName');
  if (g.safeFileName) {
    const f = g.safeFileName;
    ok(f('Libro.pdf') === 'Libro.pdf', 'adjunto normal intacto');
    ok(f('../../evil.pdf') === 'evil.pdf', 'adjunto con ../ conserva solo el nombre y la extension: ' + f('../../evil.pdf'));
    const conBarras = ['a', 'b', 'c.zip'].join(BS);
    ok(f(conBarras) === 'c.zip', 'adjunto con barras invertidas: ' + f(conBarras));
    ['..', '.', '...', '', null, undefined, '../..', 'x/..'].forEach((v) => ok(!malo(f(v)) && f(v) !== '' && f(v).indexOf('/') < 0, 'adjunto ' + JSON.stringify(v) + ' -> ' + JSON.stringify(f(v)) + ' no es ruta ni vacio'));
    ok(/\.pdf$/.test(f('x'.repeat(300) + '.pdf')) && f('x'.repeat(300) + '.pdf').length <= 120, 'nombre largo se acorta conservando la extension');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
