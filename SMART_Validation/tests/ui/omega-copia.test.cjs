// Guarda contra la deriva de la copia que Omega (la Suite de Firmas) trae de js/validation-suite/ de Alfa.
// 1) Todo archivo que esta en las dos copias tiene que ser byte a byte igual, salvo los de EXCEPCIONES (cada una con su razon).
// 2) Todo archivo que solo esta en Omega tiene que figurar en SOLO_OMEGA.
// 3) El renderer de Omega arma el mismo contenido pdfMake que el de Alfa para cada fixture de tests/fixtures/ y para los URS y HLRA
//    armados por los redactores (si estan en la carpeta temporal; los genera tests/test_redactor_numeracion_documentos.py).
// Node puro (vm): sin navegador ni servidor. Uso: node tests/ui/omega-copia.test.cjs [urs.json] [hlra.json]
const fs = require('fs'), os = require('os'), path = require('path'), vm = require('vm'), assert = require('assert');
const A = path.join(__dirname, '..', '..', 'js', 'validation-suite');
const O = path.join(__dirname, '..', '..', 'suite-revision-firmas', 'static', 'js', 'validation-suite');
const FIXTURES = path.join(__dirname, '..', 'fixtures');

// Diferencias que NO son «Omega esta viejo»: se explican aca; si una deja de diferir, la prueba pide sacarla de la lista.
const EXCEPCIONES = {
  'core/shared-renderers.js': 'Omega agrega la nota de la huella del PDF sellado (pdfHashEnRegistro): solo se activa con ese campo, que Alfa no manda',
  'core/template-base.js': 'Omega agrega el caso LIBRO_FIRMAS (sin historial ni matriz vacios): solo se activa con type LIBRO_FIRMAS',
  'templates/libro-firmas.js': 'el Libro de Firmas lo arma solo Omega: codigo legible del proyecto y portada propia',
  'ui/book-preview.js': 'version recortada para Omega (solo el nucleo de carga y vista previa del Libro de Firmas, sin el menu del Libro de Validacion)',
  'core/book-builder.js': 'Omega conserva la version anterior del Libro: la de Alfa asume el preparador de imagenes de logica-modular.js, que Omega no trae; sincronizarla agrandaria el Libro de Firmas. Solo arma el Libro, no los documentos de las rondas',
};
const SOLO_OMEGA = {
  'templates/_test.js': 'renderer de prueba TEST que las tres paginas de Omega cargan en su lista de scripts (candidato a retirar aparte)',
};

function listar(dir, base = dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) listar(p, base, out); else out.push(path.relative(base, p).split(path.sep).join('/'));
  }
  return out;
}
const leer = (d, r) => fs.readFileSync(path.join(d, r));

const tests = [];
const t = (n, f) => tests.push([n, f]);

t('los archivos compartidos son iguales en las dos copias, salvo las excepciones justificadas', () => {
  const fa = new Set(listar(A)), fo = listar(O);
  const distintos = fo.filter((r) => fa.has(r) && !leer(A, r).equals(leer(O, r)) && !(r in EXCEPCIONES));
  assert.deepStrictEqual(distintos, [], 'la copia de Omega difiere de la de Alfa (sincronizar o justificar en EXCEPCIONES): ' + distintos.join(', '));
});
t('cada excepcion sigue siendo una diferencia real y existe en las dos copias', () => {
  for (const r of Object.keys(EXCEPCIONES)) {
    assert.ok(fs.existsSync(path.join(A, r)) && fs.existsSync(path.join(O, r)), r + ': falta en alguna copia');
    assert.ok(!leer(A, r).equals(leer(O, r)), r + ': ya es igual, sacarlo de EXCEPCIONES');
  }
});
t('lo que solo esta en Omega esta declarado', () => {
  const fa = new Set(listar(A));
  const extra = listar(O).filter((r) => !fa.has(r) && !(r in SOLO_OMEGA));
  assert.deepStrictEqual(extra, [], 'archivos solo en Omega sin declarar: ' + extra.join(', '));
  for (const r of Object.keys(SOLO_OMEGA)) assert.ok(fs.existsSync(path.join(O, r)), r + ': ya no existe, sacarlo de SOLO_OMEGA');
});

// ── el render ──
// Misma lista que cargan review.html / approval.html de Omega (menos las librerias de pdfMake).
const SCRIPTS = ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/document-validator.js',
  'templates/_iq-shared.js', 'templates/hlra.js', 'templates/vp.js', 'templates/urs.js', 'templates/frs.js', 'templates/ds.js', 'templates/ra.js',
  'templates/ira.js', 'templates/rrm.js', 'templates/mtr.js', 'templates/piq.js', 'templates/iiq.js', 'templates/poq.js', 'templates/ioq.js',
  'templates/ppq.js', 'templates/ipq.js', 'templates/ncr.js', 'templates/vsr.js', 'templates/aex.js', 'templates/evra.js', 'templates/evprot.js',
  'templates/evir.js', 'templates/release-report.js'];
function cargar(dir) {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, WeakSet, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of SCRIPTS) vm.runInContext(fs.readFileSync(path.join(dir, rel), 'utf8'), sb, { filename: rel });
  return sb.ValidationSuite;
}
const casos = [];
for (const f of fs.readdirSync(FIXTURES).filter((x) => x.endsWith('.json')).sort()) {
  const d = JSON.parse(fs.readFileSync(path.join(FIXTURES, f), 'utf8'));
  if (d && d.type && Array.isArray(d.secciones)) casos.push([f, d]);
}
for (const [arg, def] of [[2, 'sv_urs_numeracion.json'], [3, 'sv_hlra_numeracion.json'], [4, 'sv_frs_numeracion.json']]) {
  const ruta = process.argv[arg] || path.join(os.tmpdir(), def);
  if (!fs.existsSync(ruta)) { console.log('AVISO: no esta ' + ruta + ' (lo genera tests/test_redactor_numeracion_documentos.py): se omiten esos documentos'); continue; }
  for (const [n, d] of Object.entries(JSON.parse(fs.readFileSync(ruta, 'utf8')))) casos.push([def.replace('sv_', '').replace('_numeracion.json', '') + ':' + n, d]);
}
t('hay fixtures para probar', () => assert.ok(casos.length >= 20, 'casos: ' + casos.length));
let VSA, VSO;
const render = (VS, d) => JSON.stringify(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(d))));
for (const [nombre, doc] of casos) {
  t(`render de Omega igual al de Alfa: ${nombre}`, () => {
    VSA = VSA || cargar(A); VSO = VSO || cargar(O);
    const ra = render(VSA, doc), ro = render(VSO, doc);
    assert.ok(ra.length > 500, 'el render de Alfa salio vacio');
    assert.strictEqual(ro, ra, 'el contenido pdfMake de Omega difiere del de Alfa');
  });
}

let fallos = 0;
for (const [n, f] of tests) { try { f(); console.log('OK   ' + n); } catch (e) { fallos++; console.log('FALLA ' + n + '\n     ' + String(e.message).slice(0, 400)); } }
console.log(fallos ? fallos + ' fallos de ' + tests.length : 'todo ok (' + tests.length + ' pruebas)');
process.exit(fallos ? 1 : 0);
