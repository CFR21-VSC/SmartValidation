// Un IRA armado por codigo (JSON que escribe tests/test_redactor_ira_documento.py) con el renderer y el validador reales de Alfa y de Omega:
// residual visible, motivo de la severidad junto a S, sin errores ni avisos, tablas dentro de la pagina y el IRA anterior (sin residual) igual
// que antes. Uso: node tests/ui/ira-generado.test.cjs <ruta-del-json>   (sin argumento, sv_ira_generado.json de la carpeta temporal).
// Corre en la bateria desde tests/test_omega_copia.py. Node puro: vm, sin servidor ni navegador.
const fs = require('fs'), os = require('os'), path = require('path'), vm = require('vm'), assert = require('assert');
const N = require('./_numeracion.cjs');
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const NOMBRES = require('../../js/validation-suite/core/nombres-documentos.json').documentos;
const docs = leerGenerado(process.argv[2] || path.join(os.tmpdir(), 'sv_ira_generado.json'));
const VIEJO = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'ira-drp-sis-001.json'), 'utf8'));

function cargar(dir) {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, WeakSet, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/ra.js', 'templates/ira.js', 'core/document-validator.js']) {
    vm.runInContext(fs.readFileSync(path.join(dir, rel), 'utf8'), sb, { filename: rel });
  }
  return sb.ValidationSuite;
}
const VSS = { Alfa: cargar(N.VSDIR), Omega: cargar(N.VSDIR_OMEGA) };
const copia = (d) => JSON.parse(JSON.stringify(d));
const tests = [];
const t = (n, f) => tests.push([n, f]);

// todas las tablas del contenido, incluidas las anidadas (franjas de grupo fundidas con su primera fila)
function tablas(nodos) {
  const out = [];
  (function ir(n) {
    if (n == null || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(ir); return; }
    if (n.table && Array.isArray(n.table.body)) { out.push(n); n.table.body.forEach(ir); }
    ['stack', 'columns'].forEach((c) => ir(n[c]));
  })(nodos);
  return out;
}
const junta = (celda) => N.textos(celda).join('');
const filasDe = (nodos) => tablas(nodos).flatMap((x) => x.table.body);
const encabezados = (nodos) => tablas(nodos).map((x) => (Array.isArray(x.table.body[0]) ? x.table.body[0].map(junta) : []));
const NUEVO = ['ID', 'Componente', 'S', 'P', 'D', 'Riesgo', 'P res', 'D res', 'RR', 'Verif. IQ'];
const VIEJO_CAB = ['COMP-ID', 'Tipo', 'Componente', 'Descripción', 'S', 'P', 'D', 'Riesgo', 'Verif. IQ', 'TC-IQ'];
const matriz = (doc) => doc.secciones.find((s) => s.tipo === 'tabla-componentes-ira').filas.filter((f) => f.id);
const PROF = { BAJO: 'Básica', MEDIO: 'Estándar', ALTO: 'Exhaustiva' };

for (const [app, VS] of Object.entries(VSS)) for (const [nombre, doc] of Object.entries(docs)) {
  const dibujar = () => VS.armarContenidoDocumento(copia(doc));
  t(`[${app}] ${nombre}: se dibuja sin error, con el titulo de portada y las secciones numeradas`, () => {
    const textos = N.textos(dibujar());
    assert.ok(textos.includes(NOMBRES.IRA.es.toUpperCase()));
    assert.ok(!textos.some((x) => /Tipo de seccion desconocido|undefined|\[object|NaN/.test(x)), textos.find((x) => /desconocido|undefined|\[object|NaN/.test(x)));
    const r = N.verificarNumeracion(N.eventos(dibujar(), VS), N.titulados(doc), nombre);
    assert.deepStrictEqual(r.subs.map((x) => x.replace(/^\d+\.\d+\s*/, '')), ['Software', 'Infraestructura', 'Seguridad']);
  });
  t(`[${app}] ${nombre}: el validador lo acepta sin errores ni avisos`, () => {
    const v = VS.validators.IRA(copia(doc));
    assert.strictEqual(v.valid, true, JSON.stringify(v.errors));
    assert.strictEqual(v.warnings.length, 0, JSON.stringify(v.warnings));
  });
  t(`[${app}] ${nombre}: cada fila muestra inicial, residual, profundidad y el motivo de S junto a S`, () => {
    const salida = dibujar(), filas = filasDe(salida);
    assert.ok(encabezados(salida).some((c) => JSON.stringify(c) === JSON.stringify(NUEVO)), 'no esta la matriz nueva: ' + JSON.stringify(encabezados(salida)));
    for (const f of matriz(doc)) {
      const fila = filas.find((x) => Array.isArray(x) && x.length === 10 && junta(x[0]).startsWith(f.id));
      assert.ok(fila, f.id + ': sin fila');
      assert.ok(junta(fila[0]).includes(f.tipo), f.id + ': el tipo va debajo del id');
      const comp = junta(fila[1]);
      assert.ok(comp.includes(f.componente) && comp.includes('Modo de falla:') && comp.includes('Efecto:'), f.id + ': ' + comp);
      assert.ok(comp.includes(`S = ${f.S}: ${f.motivoS}`), f.id + ': falta el motivo de la severidad');
      assert.deepStrictEqual([2, 3, 4].map((i) => junta(fila[i])), [String(f.S), String(f.P), String(f.D)], f.id);
      assert.deepStrictEqual([6, 7].map((i) => junta(fila[i])), [String(f.Pres), String(f.Dres)], f.id);
      const ini = VS.riskScale.clasificarRiesgo(f.S, f.P, f.D, 'v2'), res = VS.riskScale.clasificarRiesgo(f.S, f.Pres, f.Dres, 'v2');
      assert.strictEqual(junta(fila[5]), ini.indice + ini.nivel, f.id);
      assert.strictEqual(junta(fila[8]), res.indice + res.nivel, f.id);
      assert.strictEqual(junta(fila[9]), PROF[ini.nivel], f.id);
    }
  });
  t(`[${app}] ${nombre}: el alcance del IQ lista la evidencia de cada componente, sin columna de casos de prueba`, () => {
    const salida = dibujar();
    const alc = tablas(salida).find((x) => (x.table.body[0] || []).map(junta).includes('Evidencia a entregar'));
    assert.ok(alc, 'no esta la tabla de alcance');
    assert.strictEqual(alc.table.body[0].map(junta).join('|'), 'ID|Componente|Riesgo inicial|Evidencia a entregar|Criterio de aceptación');
    for (const f of doc.secciones.find((s) => s.tipo === 'tabla-alcance-piq').filas) {
      const fila = alc.table.body.find((x) => junta(x[0]) === f.compId);
      assert.ok(fila, f.compId);
      const ev = junta(fila[3]);
      f.verificacion.split('\n').forEach((l) => assert.ok(ev.includes(l), f.compId + ': falta ' + l));
      assert.strictEqual(junta(fila[4]), f.criterio);
    }
  });
  t(`[${app}] ${nombre}: la conclusion trae el criterio y los grupos de aceptacion`, () => {
    const s = N.textos(dibujar()).join('\n');
    const p = doc.secciones.find((x) => x.tipo === 'caja-conclusion').parrafos;
    assert.ok(p.length >= 3);
    p.forEach((x) => assert.ok(s.includes(x), x));
  });
  t(`[${app}] ${nombre}: las tablas con anchos fijos no superan el ancho util y las franjas quedan pegadas`, () => {
    const salida = dibujar(), util = VS.tema.pagina.anchoUtil;
    for (const n of tablas(salida)) {
      const w = n.table.widths;
      if (!Array.isArray(w) || !w.every((x) => typeof x === 'number') || !n.layout || typeof n.layout.paddingLeft !== 'function') continue;
      let total = w.reduce((a, b) => a + b, 0);
      for (let i = 0; i < w.length; i++) total += n.layout.paddingLeft(i, n) + n.layout.paddingRight(i, n);
      for (let i = 0; i <= w.length; i++) total += n.layout.vLineWidth(i, n);
      assert.ok(total <= util + 1, 'tabla de ' + w.length + ' columnas: ' + total + ' > ' + util);
    }
    const m = tablas(salida).find((x) => (x.table.body[0] || []).map(junta).join() === NUEVO.join());
    assert.strictEqual(m.pegarSubencabezados, true, 'una palabra no entra en su columna');
  });
}

for (const [app, VS] of Object.entries(VSS)) {
  t(`[${app}] el IRA anterior (escala P x G x I) conserva su disposicion`, () => {
    const cab = encabezados(VS.armarContenidoDocumento(copia(VIEJO)));
    assert.ok(cab.some((c) => JSON.stringify(c) === JSON.stringify(['COMP-ID', 'Tipo', 'Componente', 'Descripción', 'P', 'G', 'I', 'IRA', 'Verif. IQ', 'TC-IQ'])));
    assert.ok(cab.some((c) => JSON.stringify(c) === JSON.stringify(['COMP-ID', 'Componente', 'IRA', 'Verificación requerida IQ', 'Criterio de aceptación', 'TC-IQ'])));
    assert.ok(!cab.some((c) => c.includes('RR')));
  });
  t(`[${app}] un IRA v2 sin valores residuales usa la disposicion anterior`, () => {
    const doc = copia(docs.ira);
    matriz(doc).forEach((f) => { delete f.Pres; delete f.Dres; });
    const cab = encabezados(VS.armarContenidoDocumento(doc));
    assert.ok(cab.some((c) => JSON.stringify(c) === JSON.stringify(VIEJO_CAB)), JSON.stringify(cab));
    assert.ok(!cab.some((c) => c.includes('RR') || c.includes('Evidencia a entregar')));
  });
  t(`[${app}] el validador acepta los tres prefijos de componente con 2 a 4 digitos`, () => {
    const filas = ['COMP-SW-01', 'COMP-INF-100', 'COMP-SEC-1000'].map((id) => ({ id, componente: 'x', S: 3, P: 2, D: 3 }));
    const v = VS.validators.IRA({ type: 'IRA', document: { escalaRiesgo: 'v2' }, secciones: [{ tipo: 'tabla-componentes-ira', filas }] });
    assert.strictEqual(v.valid, true, JSON.stringify(v.errors));
  });
}

let fallos = 0;
for (const [n, f] of tests) { try { f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + String(e.message).slice(0, 600)); } }
console.log(`${tests.length - fallos}/${tests.length} ok`);
process.exit(fallos ? 1 : 0);
