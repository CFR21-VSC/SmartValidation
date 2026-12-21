// URS armados por el redactor (JSON que escribe tests/test_redactor_numeracion_documentos.py) con el validador y el renderer reales.
// Uso: node tests/ui/urs-generado.test.cjs <ruta-del-json>   (la prueba de Python imprime RUTA_JSON=... ; sin argumento, sv_urs_numeracion.json de la
// carpeta temporal). Node puro: vm con un VS minimo; no usa servidor ni navegador.
const fs = require('fs'), os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const ruta = process.argv[2] || path.join(os.tmpdir(), 'sv_urs_numeracion.json');
const VS = N.cargar();
const docs = JSON.parse(fs.readFileSync(ruta, 'utf8'));
const tests = [];
const t = (n, f) => tests.push([n, f]);

for (const [nombre, doc] of Object.entries(docs)) {
  t(`${nombre}: encabezados 1..K, subsecciones N.M entre su encabezado N y el N+1, sin tipos desconocidos`, () => {
    const ev = N.eventos(VS.armarContenidoDocumento(doc), VS);
    const r = N.verificarNumeracion(ev, N.titulados(doc), nombre);
    assert.ok(r.subs.some((s) => /^5\.1\b/.test(s)) && r.subs.some((s) => /^2\.1\b/.test(s)), nombre + ': faltan subsecciones 2.x o 5.x');
    // el renderer no arma indice (TOC) por documento: lo que se lista es lo mismo que sale en el cuerpo
    assert.ok(r.principales.length >= 10);
  });
  t(`${nombre}: los subencabezados de las tablas de requisitos cuelgan del encabezado de su tabla`, () => {
    const ev = N.eventos(VS.armarContenidoDocumento(doc), VS);
    let actual = null;
    ev.forEach((e) => {
      if (e.k === 'h1' && /^\d+\.\s/.test(e.texto)) actual = parseInt(e.texto, 10);
      if (e.k === 'sub') assert.strictEqual(parseInt(e.texto, 10), actual, nombre + ': «' + e.texto + '» bajo la seccion ' + actual);
    });
  });
}
t('el URS nuevo trae los subencabezados de requisitos como 7.n y 8.n', () => {
  const ev = N.eventos(VS.armarContenidoDocumento(docs.gamp4_completo), VS);
  assert.ok(ev.some((e) => e.k === 'sub' && /^7\.1\s/.test(e.texto)) && ev.some((e) => e.k === 'sub' && /^8\.1\s/.test(e.texto)));
});

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`${tests.length - fallos}/${tests.length} ok`);
  process.exit(fallos ? 1 : 0);
})();
