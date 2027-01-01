// Un RA armado por el redactor (con residual, prioridad y exclusiones) con el renderer y el validador reales de Alfa y de Omega.
// Uso: node tests/ui/ra-generado.test.cjs <ruta-del-json>   (sin argumento, sv_ra_generado.json de la carpeta temporal; lo escribe
// tests/test_redactor_ra_documento.py). Corre en la bateria desde tests/test_omega_copia.py. Node puro: vm, sin servidor ni navegador.
const os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const NOMBRES = require('../../js/validation-suite/core/nombres-documentos.json').documentos;
const docs = leerGenerado(process.argv[2] || path.join(os.tmpdir(), 'sv_ra_generado.json'));
const VSS = { Alfa: N.cargar(), Omega: N.cargar(N.VSDIR_OMEGA) };
const tests = [];
const t = (n, f) => tests.push([n, f]);

for (const [app, VS] of Object.entries(VSS)) for (const [nombre, doc] of Object.entries(docs)) {
  const dibujar = () => VS.armarContenidoDocumento(JSON.parse(JSON.stringify(doc)));
  t(`[${app}] ${nombre}: se dibuja sin error, con el titulo de portada de la lista`, () => {
    const titulo = NOMBRES.RA.es.toUpperCase();
    assert.strictEqual(doc.document.titleEs, titulo);
    const textos = N.textos(dibujar());
    assert.ok(textos.includes(titulo), 'la portada no trae ' + titulo);
    assert.ok(!textos.some((x) => /Tipo de seccion desconocido|undefined|\[object/.test(x)), textos.find((x) => /desconocido|undefined|\[object/.test(x)));
  });
  t(`[${app}] ${nombre}: secciones 1..K sin huecos ni repetidos, subsecciones en su lugar`, () => {
    const r = N.verificarNumeracion(N.eventos(dibujar(), VS), N.titulados(doc), nombre);
    assert.deepStrictEqual(r.principales.map((x) => x.replace(/^\d+\.\s*/, '')), doc.secciones.filter((s) => s.titulo && s.tipo !== 'subseccion' && s.numero !== null).map((s) => s.titulo));
  });
  t(`[${app}] ${nombre}: ninguna seccion vacia`, () => N.verificarSinVacias(doc, VS.renderers.RA(JSON.parse(JSON.stringify(doc))), VS, nombre));
}

for (const [app, VS] of Object.entries(VSS)) {
  t(`[${app}] el validador lo acepta sin avisos`, () => {
    const v = VS.validators.RA(docs.ra);
    assert.strictEqual(v.valid, true, JSON.stringify(v.errors));
    assert.strictEqual(v.warnings.length, 0, JSON.stringify(v.warnings));
  });
  t(`[${app}] cada fila se dibuja con su residual y su prioridad`, () => {
    const s = N.textos(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(docs.ra)))).join('\n');
    const filas = docs.ra.secciones.find((x) => x.tipo === 'tabla-fmea').filas.filter((f) => f.id);
    assert.ok(filas.length >= 3 && filas.every((f) => f.prioridad && f.prioridadResidual && f.Pres && f.Dres));
    for (const f of filas) assert.ok(s.includes(f.id) && s.includes(`P res. ${f.Pres} · D res. ${f.Dres}`), f.id);
    assert.ok(s.includes('Prio.'), 'no se dibujo la prioridad');
    assert.ok(s.includes('REQUISITOS SIN RIESGO FUNCIONAL'), 'faltan las exclusiones');
  });
}

for (const [app, VS] of Object.entries(VSS)) {
  t(`[${app}] una mitigación que no baja el residual se rotula como pendiente y no como control`, () => {
    const doc = JSON.parse(JSON.stringify(docs.ra));
    const filas = doc.secciones.find((x) => x.tipo === 'tabla-fmea').filas.filter((f) => f.id);
    Object.assign(filas[0], { control: '', mitigacion: 'Revisar cada semana', mitigacionPendiente: true });
    Object.assign(filas[1], { mitigacion: 'Doble carga' });
    delete filas[1].mitigacionPendiente;
    const s = N.textos(VS.armarContenidoDocumento(doc)).join('\n');
    assert.ok(s.includes('Mitigación propuesta, pendiente de implementar y verificar: Revisar cada semana'), 'falta el rótulo');
    assert.ok(s.includes('Mitigación adicional: Doble carga'), 'la que sí baja cambió de rótulo');
    assert.ok(!s.includes('Mitigación adicional: Revisar cada semana'));
  });
}

for (const [app, VS] of Object.entries(VSS)) {
  t(`[${app}] el residual esperado se dibuja en cada fila que lo trae, y el criterio y los grupos en el documento`, () => {
    const s = N.textos(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(docs.ra_grupos)))).join('\n');
    const filas = docs.ra_grupos.secciones.find((x) => x.tipo === 'tabla-fmea').filas.filter((f) => f.RREsperado);
    assert.strictEqual(filas.length, 2);
    for (const f of filas) assert.ok(s.includes(`RR esperado con la mitigación: ${f.RREsperado} (${f.nivelEsperado}) — P ${f.PresEsperado} · D ${f.DresEsperado}`), f.id);
    assert.ok(s.includes('un riesgo ALTO no se acepta') && s.includes('Índice de riesgo esperado con la mitigación propuesta'));
  });
}

let fallos = 0;
for (const [n, f] of tests) { try { f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + String(e.message).slice(0, 600)); } }
console.log(`${tests.length - fallos}/${tests.length} ok`);
process.exit(fallos ? 1 : 0);
