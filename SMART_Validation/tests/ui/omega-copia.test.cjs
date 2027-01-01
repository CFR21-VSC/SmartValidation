// Guarda contra la deriva de la copia que Omega (la Suite de Firmas) trae de js/validation-suite/ de Alfa.
// 1) Todo archivo que esta en las dos copias tiene que ser byte a byte igual, salvo los de EXCEPCIONES (cada una con su razon).
// 2) Todo archivo que solo esta en Omega tiene que figurar en SOLO_OMEGA.
// 3) El renderer de Omega arma el mismo contenido pdfMake que el de Alfa para cada fixture de tests/fixtures/ y para los URS, HLRA, FRS,
//    VP, RA e IRA armados por los redactores (si estan en la carpeta temporal; URS/HLRA/FRS los genera
//    tests/test_redactor_numeracion_documentos.py, VP tests/test_redactor_vp.py, RA tests/test_redactor_ra_documento.py e IRA
//    tests/test_redactor_ira_documento.py).
// 4) Las piezas base estan en las dos copias y el tema se carga antes que template-base.js.
// Node puro (vm): sin navegador ni servidor. Uso: node tests/ui/omega-copia.test.cjs [urs.json] [hlra.json] [frs.json] [vp.json] [ra.json] [ira.json]
// Corre en la bateria desde tests/test_omega_copia.py.
const fs = require('fs'), os = require('os'), path = require('path'), vm = require('vm'), assert = require('assert'), crypto = require('crypto');
const A = path.join(__dirname, '..', '..', 'js', 'validation-suite');
const O = path.join(__dirname, '..', '..', 'suite-revision-firmas', 'static', 'js', 'validation-suite');
const FIXTURES = path.join(__dirname, '..', 'fixtures');

// UNICA lista de diferencias admitidas (tests/docs/copia-firmas-identica.test.cjs la importa de aca). Cada una con su razon; si una
// deja de diferir, la prueba pide sacarla. La `huella` resume las lineas que difieren: un cambio hecho en las dos copias no la mueve,
// uno hecho en una sola si, y entonces hay que revisarlo antes de actualizarla (la prueba dice el valor nuevo).
const EXCEPCIONES = {
  'core/book-builder.js': { huella: '71933f301647', razon: 'manejo de imágenes a propósito: Omega deduplica todas, también las del contenido, porque no tiene el preparador de js/logica-modular.js que Alfa asume; copiar el de Alfa agrandaría el Libro 1' },
  // Recorte: se compara solo el archivo de Omega; los cambios del menu del Libro de Alfa no le llegan.
  'ui/book-preview.js': { huella: 'b70b339c3c6f', soloOmega: true, razon: 'recorte a propósito: solo carga y vista previa, sin menú del Libro, modal de portada, carpeta de proyecto ni datos vivos' },
};
if (require.main !== module) { module.exports = { EXCEPCIONES }; return; }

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
// sin distinguir fin de linea (CRLF o LF segun la maquina)
const leer = (d, r) => fs.readFileSync(path.join(d, r), 'utf8').replace(/\r\n/g, '\n');

// Lineas quitadas (-) y agregadas (+) de a hacia b, por la subsecuencia comun mas larga.
function diferencias(a, b) {
  const x = a.split('\n'), y = b.split('\n');
  const L = Array.from({ length: x.length + 1 }, () => new Int32Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = [];
  for (let i = 0, j = 0; i < x.length || j < y.length;) {
    if (i < x.length && j < y.length && x[i] === y[j]) { i++; j++; }
    else if (j >= y.length || (i < x.length && L[i + 1][j] >= L[i][j + 1])) out.push('-' + x[i++]);
    else out.push('+' + y[j++]);
  }
  return out.join('\n');
}
const huella = (r, e) => crypto.createHash('sha256').update(e.soloOmega ? leer(O, r) : diferencias(leer(A, r), leer(O, r))).digest('hex').slice(0, 12);

const tests = [];
const t = (n, f) => tests.push([n, f]);

t('los archivos compartidos son iguales en las dos copias, salvo las excepciones justificadas', () => {
  const fa = new Set(listar(A)), fo = listar(O);
  const distintos = fo.filter((r) => fa.has(r) && leer(A, r) !== leer(O, r) && !(r in EXCEPCIONES));
  assert.deepStrictEqual(distintos, [], 'la copia de Omega difiere de la de Alfa (sincronizar o justificar en EXCEPCIONES): ' + distintos.join(', '));
});
t('cada excepcion sigue siendo una diferencia real y existe en las dos copias', () => {
  for (const r of Object.keys(EXCEPCIONES)) {
    assert.ok(fs.existsSync(path.join(A, r)) && fs.existsSync(path.join(O, r)), r + ': falta en alguna copia');
    assert.ok(leer(A, r) !== leer(O, r), r + ': ya es igual, sacarlo de EXCEPCIONES');
  }
});
for (const [r, e] of Object.entries(EXCEPCIONES)) {
  t(`la diferencia admitida no cambio: ${r}`, () => {
    const h = huella(r, e);
    assert.strictEqual(h, e.huella, `${r}: cambio la diferencia entre las copias. Revisarla (llevar el cambio a la otra copia o actualizar la razon) y poner huella '${h}'`);
  });
}
t('las piezas base estan en las dos copias', () => {
  for (const r of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/book-builder.js', 'core/nombres-documentos.js', 'core/nombres-documentos.json']) {
    assert.ok(fs.existsSync(path.join(A, r)) && fs.existsSync(path.join(O, r)), r + ': falta en alguna copia');
  }
});
t('cada pagina carga tema-documentos.js antes de template-base.js', () => {
  const raiz = path.join(__dirname, '..', '..');
  const paginas = ['index.html', ...['approval.html', 'dashboard.html', 'review.html'].map((h) => 'suite-revision-firmas/static/' + h)];
  for (const p of paginas) {
    const s = leer(raiz, p), a = s.indexOf('core/tema-documentos.js');
    assert.ok(a > 0 && s.indexOf('core/template-base.js') > a, p + ': orden de carga');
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
// VP, RA e IRA: con sello, asi un JSON viejo o de otro arbol falla en vez de dibujar un documento que no es el actual.
for (const [arg, def] of [[5, 'sv_vp_generado.json'], [6, 'sv_ra_generado.json'], [7, 'sv_ira_generado.json']]) {
  const ruta = process.argv[arg] || path.join(os.tmpdir(), def);
  if (!fs.existsSync(ruta)) { console.log('AVISO: no esta ' + ruta + ': se omiten esos documentos'); continue; }
  try {
    for (const [n, d] of Object.entries(require('./_sello.cjs').leerGenerado(ruta))) casos.push([def.replace('sv_', '').replace('_generado.json', '') + ':' + n, d]);
  } catch (e) { t('JSON generado vigente: ' + def, () => { throw e; }); }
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
