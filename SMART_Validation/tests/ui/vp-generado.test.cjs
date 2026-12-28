// Planes de Validacion armados por el redactor (GAMP 4 con PQ y GAMP 3 sin PQ) con el renderer real de Alfa y de Omega.
// Uso: node tests/ui/vp-generado.test.cjs <ruta-del-json>   (sin argumento, sv_vp_generado.json de la carpeta temporal; lo escribe
// tests/test_redactor_vp.py). Corre en la bateria desde tests/test_omega_copia.py. Node puro: vm, sin servidor ni navegador.
const os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const NOMBRES = require('../../js/validation-suite/core/nombres-documentos.json').documentos;
const docs = leerGenerado(process.argv[2] || path.join(os.tmpdir(), 'sv_vp_generado.json'));
const VSS = { Alfa: N.cargar(), Omega: N.cargar(N.VSDIR_OMEGA) };
const tests = [];
const t = (n, f) => tests.push([n, f]);

for (const [app, VS] of Object.entries(VSS)) for (const [nombre, doc] of Object.entries(docs)) {
  const dibujar = () => VS.armarContenidoDocumento(JSON.parse(JSON.stringify(doc)));
  t(`[${app}] ${nombre}: se dibuja sin error, con el titulo de portada de la lista`, () => {
    const titulo = NOMBRES.VP.es.toUpperCase();
    assert.strictEqual(doc.document.titleEs, titulo);
    const textos = N.textos(dibujar());
    assert.ok(textos.includes(titulo), 'la portada no trae ' + titulo);
    assert.ok(!textos.some((x) => /Tipo de seccion desconocido|undefined|\[object/.test(x)), textos.find((x) => /desconocido|undefined|\[object/.test(x)));
  });
  t(`[${app}] ${nombre}: secciones 1..K sin huecos ni repetidos, subsecciones en su lugar`, () => {
    const r = N.verificarNumeracion(N.eventos(dibujar(), VS), N.titulados(doc), nombre);
    assert.deepStrictEqual(r.principales.map((x) => x.replace(/^\d+\.\s*/, '')), doc.secciones.filter((s) => s.titulo && s.tipo !== 'subseccion' && s.numero !== null).map((s) => s.titulo));
  });
  t(`[${app}] ${nombre}: ninguna seccion vacia`, () => N.verificarSinVacias(doc, VS.renderers.VP(JSON.parse(JSON.stringify(doc))), VS, nombre));
}

t('estan los dos planes: GAMP 4 con PQ y GAMP 3 sin PQ', () => {
  assert.strictEqual(docs.gamp4.validationScope.pq, true);
  assert.strictEqual(docs.gamp3.validationScope.pq, false);
});
for (const [app, VS] of Object.entries(VSS)) {
  const textos = (d) => N.textos(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(d))));
  t(`[${app}] ningun plan trae porcentajes`, () => {
    for (const d of Object.values(docs)) assert.deepStrictEqual(textos(d).filter((x) => x.includes('%')), []);
  });
  t(`[${app}] GAMP 4 trae la PQ con su criterio`, () => {
    const s = textos(docs.gamp4).join('\n');
    assert.ok(/IQ \/ OQ \/ PQ/i.test(s) && /Criterio de aceptaci.n PQ/i.test(s) && /\bPPQ-/.test(s), 'falta la PQ');
  });
  t(`[${app}] GAMP 3 no trae pruebas, criterios ni documentos de PQ: solo la subseccion que declara por que no aplica`, () => {
    const s = textos(docs.gamp3).join('\n');
    assert.ok(!/IQ \/ OQ \/ PQ|IQ, OQ y PQ|Criterio de aceptaci.n PQ|.rea de verificaci.n PQ|\b(PPQ|IPQ|RPQ)-|\{pq:/i.test(s),
      (s.match(/.{0,80}(IQ \/ OQ \/ PQ|IQ, OQ y PQ|Criterio de aceptaci.n PQ|.rea de verificaci.n PQ|(PPQ|IPQ|RPQ)-|\{pq:).{0,40}/i) || [])[0]);
    const subs = docs.gamp3.secciones.filter((x) => x.tipo === 'subseccion' && /\bPQ\b/.test(x.titulo));
    assert.strictEqual(subs.length, 1);
    assert.ok(/No aplica/i.test(subs[0].titulo), subs[0].titulo);
    assert.strictEqual(docs.gamp3.secciones[docs.gamp3.secciones.indexOf(subs[0]) + 1].tipo, 'caja-justificacion');
  });
}

let fallos = 0;
for (const [n, f] of tests) { try { f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + String(e.message).slice(0, 600)); } }
console.log(`${tests.length - fallos}/${tests.length} ok`);
process.exit(fallos ? 1 : 0);
