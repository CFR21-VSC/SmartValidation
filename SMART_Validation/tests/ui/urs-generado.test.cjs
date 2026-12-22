// URS armados por el redactor (JSON que escribe tests/test_redactor_numeracion_documentos.py) con el validador y el renderer reales.
// Uso: node tests/ui/urs-generado.test.cjs <ruta-del-json>   (la prueba de Python imprime RUTA_JSON=... ; sin argumento, sv_urs_numeracion.json de la
// carpeta temporal). Node puro: vm con un VS minimo; no usa servidor ni navegador.
const fs = require('fs'), os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const ruta = process.argv[2] || path.join(os.tmpdir(), 'sv_urs_numeracion.json');
const VSS = { Alfa: N.cargar(), Omega: N.cargar(N.VSDIR_OMEGA) };
const VS = VSS.Alfa;
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const docs = leerGenerado(ruta);
const tests = [];
const t = (n, f) => tests.push([n, f]);

for (const [app, VS] of Object.entries(VSS)) for (const [nombre, doc] of Object.entries(docs)) {
  t(`[${app}] ${nombre}: encabezados 1..K, subsecciones N.M entre su encabezado N y el N+1, sin tipos desconocidos`, () => {
    const ev = N.eventos(VS.armarContenidoDocumento(doc), VS);
    const r = N.verificarNumeracion(ev, N.titulados(doc), nombre);
    assert.ok(r.subs.some((s) => /^5\.1\b/.test(s)) && r.subs.some((s) => /^2\.1\b/.test(s)), nombre + ': faltan subsecciones 2.x o 5.x');
    // el renderer no arma indice (TOC) por documento: lo que se lista es lo mismo que sale en el cuerpo
    assert.ok(r.principales.length >= 10);
  });
  t(`[${app}] ${nombre}: los subencabezados de las tablas de requisitos cuelgan del encabezado de su tabla`, () => {
    const ev = N.eventos(VS.armarContenidoDocumento(doc), VS);
    let actual = null;
    ev.forEach((e) => {
      if (e.k === 'h1' && /^\d+\.\s/.test(e.texto)) actual = parseInt(e.texto, 10);
      if (e.k === 'sub') assert.strictEqual(parseInt(e.texto, 10), actual, nombre + ': «' + e.texto + '» bajo la seccion ' + actual);
    });
  });
}
t('la trazabilidad (VS.tracer) encuentra cada URS del documento por su id, con texto, fuente, tipo y criticidad', () => {
  const doc = docs.gamp4_completo;
  const ids = [];
  doc.secciones.forEach((s) => (s.filas || []).forEach((f) => { if (Array.isArray(f) && /^URS(-NF)?-\d{3}$/.test((f[0] && f[0].text) || '')) ids.push(f[0].text); }));
  assert.ok(ids.length >= 7);
  for (const id of ids) {
    const r = VS.tracer.traceFromUrsId(id, [{ type: 'URS', code: doc.document.code, version: '1.0', data: doc }]);
    assert.ok(r.found && r.urs && r.urs.id === id, id);
    assert.ok(r.urs.descripcion.length > 10 && r.urs.refSop && /^[MD]$/.test(r.urs.modo) && /CR|ALTO|MEDIO/.test(r.urs.prioridad), id + ' ' + JSON.stringify(r.urs));
  }
});
for (const [app, VS] of Object.entries(VSS)) t(`[${app}] el URS nuevo trae los subencabezados de requisitos como 7.n y 8.n`, () => {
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
