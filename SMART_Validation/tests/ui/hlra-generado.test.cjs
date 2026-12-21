// Un HLRA armado por el redactor (JSON que escribe tests/test_redactor_hlra_documento.py) con el validador y el renderer reales.
// Uso: node tests/ui/hlra-generado.test.cjs <ruta-del-json>   (la prueba de Python imprime RUTA_JSON=... al escribirlo; sin argumento,
// el archivo sv_hlra_generado.json de la carpeta temporal). Node puro: vm con un VS minimo; no usa servidor.
const fs = require('fs'), os = require('os'), path = require('path'), vm = require('vm'), assert = require('assert');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');
const ruta = process.argv[2] || path.join(os.tmpdir(), 'sv_hlra_generado.json');

function cargar() {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/ra.js', 'templates/_iq-shared.js', 'templates/ira.js', 'templates/hlra.js', 'templates/evra.js', 'templates/piq.js', 'templates/iiq.js', 'core/document-validator.js']) {
    vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
  }
  return sb.ValidationSuite;
}
const VS = cargar();
const N = require('./_numeracion.cjs');
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const docs = leerGenerado(ruta);
// segundo archivo (opcional): los HLRA de la prueba de numeracion (tests/test_redactor_numeracion_documentos.py), con 0 a 3 brechas y sin alcance excluido
const ruta2 = process.argv[3] || path.join(os.tmpdir(), 'sv_hlra_numeracion.json');
const docsNum = fs.existsSync(ruta2) ? leerGenerado(ruta2) : {};
const tests = [];
const t = (n, f) => tests.push([n, f]);

for (const [nombre, doc] of Object.entries(docs)) {
  t(`${nombre}: el validador lo da por valido y con el nivel declarado`, () => {
    const v = VS.validators.HLRA(doc);
    assert.strictEqual(v.valid, true, JSON.stringify(v.errors));
    assert.strictEqual(v.summary.escala, 'v2');
    const caja = doc.secciones.find((s) => s.tipo === 'box-resultado-rai');
    assert.strictEqual(v.summary.nivel, caja.nivel);
    assert.ok(caja.calculo.endsWith('= ' + v.summary.indice), caja.calculo);
  });
  t(`${nombre}: el renderer no lanza ni deja secciones desconocidas`, () => {
    const out = VS.renderers.HLRA(doc);
    assert.ok(Array.isArray(out) && out.length > 0);
    assert.ok(!JSON.stringify(out).includes('Tipo de seccion desconocido'));
  });
  t(`${nombre}: las tablas con widths suman 455 y la de funciones trae la columna ID`, () => {
    for (const s of doc.secciones.filter((x) => x.tipo === 'tabla' && x.widths)) {
      assert.strictEqual(s.widths.reduce((a, b) => a + b, 0), 455, s.titulo);
      assert.strictEqual(s.widths.length, s.columnas.length, s.titulo);
      s.filas.forEach((f) => assert.strictEqual(f.length, s.columnas.length, s.titulo));
    }
    const fc = doc.secciones.find((s) => s.titulo === 'FUNCIONES CRÍTICAS GxP');
    assert.strictEqual(fc.columnas[0], 'ID');
    fc.filas.forEach((f, i) => assert.strictEqual(f[0], 'FC-' + String(i + 1).padStart(2, '0')));
    assert.ok(JSON.stringify(VS.renderers.HLRA(doc)).includes('FC-01'));
  });
}
const VS_OMEGA = N.cargar(N.VSDIR_OMEGA);
for (const [app, VSx] of [['Alfa', VS], ['Omega', VS_OMEGA]]) for (const [nombre, doc] of Object.entries(Object.assign({}, docs, docsNum))) {
  t(`[${app}] ${nombre}: encabezados 1..K, subsecciones 2.1/2.2 entre el 2 y el 3, sin tipos desconocidos`, () => {
    const ev = N.eventos(VSx.armarContenidoDocumento(doc), VSx);
    const r = N.verificarNumeracion(ev, N.titulados(doc), nombre);
    assert.deepStrictEqual(r.subs.map((x) => x.slice(0, 3)), ['2.1', '2.2']);
    // cada tarjeta de brecha consume un numero (su titulo se imprime como encabezado): las secciones siguientes corren en la misma cantidad
    const brechas = doc.secciones.filter((x) => x.tipo === 'tarjeta-gap').length;
    const est = r.principales.find((x) => /ESTRATEGIA DE VALIDACI/i.test(x));
    assert.strictEqual(parseInt(est, 10), 13 + brechas, nombre + ': ' + est);
  });
}
t('la tabla de documentos aplicables trae las 20 siglas y la fila de anexos de evidencias, y se renderiza', () => {
  for (const doc of Object.values(docs)) {
    const tabla = doc.secciones.find((s) => s.tipo === 'tabla-docs-aplicables');
    assert.strictEqual(tabla.filas.length, 21);
    assert.strictEqual(tabla.filas[20].documento, 'Anexos de evidencias de IQ y OQ');
    assert.ok(JSON.stringify(VS.renderers.HLRA(doc)).includes('Anexos de evidencias de IQ y OQ'));
  }
});
t('el documento trae las secciones del skill (con o sin brechas)', () => {
  assert.strictEqual(docs.gamp4.secciones.length, 17);
  assert.strictEqual(docs.sin_brechas.secciones.length, 16);
});

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`${tests.length - fallos}/${tests.length} ok`);
  process.exit(fallos ? 1 : 0);
})();
