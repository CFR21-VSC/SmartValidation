// Escala de riesgo unica (v1/v2) en JavaScript: VS.riskScale (templates/ra.js) y el validador de RA
// (core/document-validator.js). Node puro: vm con un VS minimo. No usa servidor.
// Equivalente de analytics-service/tests/test_riesgo.py: misma tabla de casos.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');
const FIX = path.join(__dirname, '..', 'fixtures');

function cargar() {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ['core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/ra.js', 'core/document-validator.js']) {
    vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
  }
  return sb.ValidationSuite;
}
const VS = cargar();
const R = VS.riskScale;
const tests = [];
const t = (n, f) => tests.push([n, f]);

const CASOS = [
  // [S, P, D, escala, indice, nivel]
  [1, 1, 1, 'v1', 1, 'BAJO'], [3, 2, 1, 'v1', 6, 'BAJO'], [2, 2, 2, 'v1', 8, 'MEDIO'], [3, 2, 2, 'v1', 12, 'MEDIO'],
  [3, 3, 2, 'v1', 18, 'ALTO'], [3, 3, 3, 'v1', 27, 'ALTO'],
  [1, 1, 1, 'v2', 1, 'BAJO'], [2, 2, 2, 'v2', 8, 'BAJO'], [3, 3, 1, 'v2', 9, 'MEDIO'], [3, 3, 2, 'v2', 18, 'MEDIO'],
  [5, 2, 2, 'v2', 20, 'ALTO'], [4, 3, 3, 'v2', 36, 'ALTO'], [5, 3, 3, 'v2', 45, 'ALTO'],
  [5, 1, 1, 'v2', 5, 'MEDIO'], [5, 1, 2, 'v2', 10, 'MEDIO'], [4, 1, 2, 'v2', 8, 'BAJO'],
];
CASOS.forEach(([s, p, d, esc, ind, niv]) => t(`clasificar ${s}x${p}x${d} ${esc} = ${ind} ${niv}`, () => {
  const r = R.clasificarRiesgo(s, p, d, esc);
  assert.strictEqual(r.indice, ind); assert.strictEqual(r.nivel, niv); assert.strictEqual(r.fueraDeRango.length, 0);
}));
t('sin escala = v1', () => assert.strictEqual(R.clasificarRiesgo(3, 2, 2).nivel, 'MEDIO'));
t('fuera de rango', () => {
  [[4, 1, 1, 'v1'], [6, 1, 1, 'v2'], [0, 1, 1, 'v2'], [1, 4, 1, 'v2'], ['Alta', 1, 1, 'v2'], [null, 1, 1, 'v1'], [2.5, 1, 1, 'v2']].forEach(([s, p, d, e]) => {
    const r = R.clasificarRiesgo(s, p, d, e);
    assert.strictEqual(r.nivel, null, JSON.stringify([s, p, d, e])); assert.ok(r.fueraDeRango.length);
  });
});
t('texto numerico se acepta', () => assert.strictEqual(R.clasificarRiesgo('5', '1', '1', 'v2').nivel, 'MEDIO'));
t('nivelDeIndice para RR con la regla de S=5', () => {
  assert.strictEqual(R.nivelDeIndice(5, 'v2', 5), 'MEDIO');
  assert.strictEqual(R.nivelDeIndice(5, 'v2', 3), 'BAJO');
  assert.strictEqual(R.nivelDeIndice(4, 'v1'), 'BAJO');
  assert.strictEqual(R.nivelDeIndice(0, 'v1'), null);
});
t('escala declarada en el documento', () => {
  assert.strictEqual(R.escalaDeDocumento({}), 'v1');
  assert.strictEqual(R.escalaDeDocumento({ document: { escalaRiesgo: 'v2' } }), 'v2');
  assert.strictEqual(R.escalaDeDocumento({ document: { escalaRiesgo: ' V2 ' } }), 'v2');
  assert.strictEqual(R.escalaDeDocumento({ document: { escalaRiesgo: 'v3' } }), 'v1');
});

const ra = (escala, filas) => ({ type: 'RA', document: escala ? { escalaRiesgo: escala } : {}, secciones: [{ tipo: 'tabla-fmea', filas }] });
const fila = (id, S, P, D, RR) => ({ id, urs: 'URS-001', peligro: 'x', S, P, D, control: 'y', RR });

t('validador: RA v2 minimo valido', () => {
  const r = VS.validators.RA(ra('v2', [fila('RA-001', 5, 1, 1, 5), fila('RA-002', 4, 3, 3, 4)]));
  assert.strictEqual(r.valid, true, JSON.stringify(r.errors)); assert.strictEqual(r.summary.escala, 'v2');
  assert.strictEqual(r.summary.porNivel.MEDIO, 1); assert.strictEqual(r.summary.porNivel.ALTO, 1);
});
t('validador: S=5 en un RA sin escala (v1) es error y sugiere declarar v2', () => {
  const r = VS.validators.RA(ra(null, [fila('RA-001', 5, 1, 1, 5)]));
  assert.strictEqual(r.valid, false);
  assert.ok(/S=5/.test(r.errors[0].msg) && /v2/.test(r.errors[0].msg), r.errors[0].msg);
});
t('validador: RA v1 con S, P, D de 1 a 3 valido', () => {
  assert.strictEqual(VS.validators.RA(ra(null, [fila('RA-001', 3, 2, 2, 3)])).valid, true);
});
t('validador: fuera de rango en v2 (P=4) y escala desconocida', () => {
  assert.strictEqual(VS.validators.RA(ra('v2', [fila('RA-001', 3, 4, 1, 3)])).valid, false);
  assert.strictEqual(VS.validators.RA(ra('v9', [fila('RA-001', 1, 1, 1, 1)])).valid, false);
});
t('validador: RR menor que S es advertencia; ids duplicados son error', () => {
  const r = VS.validators.RA(ra('v2', [fila('RA-001', 4, 2, 2, 2)]));
  assert.strictEqual(r.valid, true); assert.ok(r.warnings.some((w) => /RR/.test(w.msg)));
  assert.strictEqual(VS.validators.RA(ra('v2', [fila('RA-001', 1, 1, 1, 1), fila('RA-001', 1, 1, 1, 1)])).valid, false);
});
t('fixture RA de ejemplo (v1) valida sin errores', () => {
  const doc = JSON.parse(fs.readFileSync(path.join(FIX, 'ra-drp-sis-001.json'), 'utf8'));
  const r = VS.validators.RA(doc);
  assert.strictEqual(r.summary.escala, 'v1'); assert.strictEqual(r.errors.length, 0, JSON.stringify(r.errors));
  assert.strictEqual(r.summary.riesgosTotal, 24);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(r.summary.porNivel)), { BAJO: 14, MEDIO: 10, ALTO: 0 });
});
t('plantilla vacia del RA es v2, con 5 descriptores de severidad y niveles v2', () => {
  const doc = JSON.parse(fs.readFileSync(path.join(VSDIR, 'fixtures', 'ra-template-vacio.json'), 'utf8'));
  assert.strictEqual(doc.document.escalaRiesgo, 'v2');
  const esc = doc.secciones.find((s) => s.tipo === 'escalas-fmea');
  assert.strictEqual(esc.escalaS.length, 5);
  assert.deepStrictEqual(esc.niveles.map((n) => n.rango), ['1-8', '9-18', '20-45']);
  assert.strictEqual(VS.validators.RA(doc).errors.length, 0);
});
t('el renderer del RA pinta el nivel segun la escala declarada (v1 y v2)', () => {
  const mk = (esc, S) => ({ type: 'RA', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'tabla-fmea', titulo: 'M', filas: [fila('RA-001', S, 1, 1, S)] }] });
  const niveles = (doc) => (JSON.stringify(VS.renderers.RA(doc)).match(/"text":"(BAJO|MEDIO|ALTO)"/g) || []).map((x) => x.slice(8, -1));
  assert.deepStrictEqual(niveles(mk(null, 3)), ['BAJO', 'BAJO']);
  assert.deepStrictEqual(niveles(mk('v2', 5)), ['MEDIO', 'MEDIO']);   // S=5 nunca BAJO
  assert.deepStrictEqual(niveles(mk('v2', 3)), ['BAJO', 'BAJO']);
  const alto = (esc) => niveles({ type: 'RA', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'tabla-fmea', titulo: 'M', filas: [fila('RA-001', 3, 3, 2, 3)] }] })[0];
  assert.strictEqual(alto(null), 'ALTO');   // 18 en v1
  assert.strictEqual(alto('v2'), 'MEDIO');  // 18 en v2
});
t('raScore de TC: OQ acepta hasta 45, IQ hasta 27', () => {
  const tc = (id, sc) => ({ tcId: id, titulo: 'x', objetivo: 'x', grupo: 'g', tipoTC: 'POSITIVO', raScore: sc, nivel: 'ALTO', ursVinculados: ['URS-001'], raVinculado: 'RA-001',
    procedimiento: [{ paso: 1, instruccion: 'a', resultadoEsperado: 'b' }, { paso: 2, instruccion: 'a', resultadoEsperado: 'b' }, { paso: 3, instruccion: 'a', resultadoEsperado: 'b' }], criterioAceptacion: 'ok' });
  const doc = (id, sc) => ({ type: 'POQ', secciones: [{ tipo: 'tabla-test-case', tcs: [tc(id, sc)] }] });
  const rangoErr = (r) => r.errors.some((e) => /raScore fuera de rango/.test(e.msg));
  assert.strictEqual(rangoErr(VS.validators.POQ(doc('TC-OQ-001', 45))), false);
  assert.strictEqual(rangoErr(VS.validators.POQ(doc('TC-OQ-001', 46))), true);
});

// ── IRA, HLRA y EVRA: lo que declaran HOY los documentos de ejemplo (v1) ─────────────────────
// Reglas v1 reescritas aca de forma independiente: fijan el comportamiento actual.
const leer = (n) => JSON.parse(fs.readFileSync(path.join(FIX, n), 'utf8'));
const ira1 = (p, g, i) => { const n = p * g * i; return [n, n <= 4 ? 'BAJO' : n <= 8 ? 'MEDIO' : 'ALTO']; };
const iro1 = (vals) => { const n = vals.reduce((a, b) => a * b, 1); return [n, n <= 50 ? 'BAJO' : n <= 200 ? 'MEDIO' : 'ALTO']; };
const MATRIZ_EVRA1 = { 'Alta|Baja': 'Medio', 'Alta|Media': 'Alto', 'Alta|Alta': 'Alto', 'Media|Baja': 'Bajo', 'Media|Media': 'Medio', 'Media|Alta': 'Alto', 'Baja|Baja': 'Bajo', 'Baja|Media': 'Bajo', 'Baja|Alta': 'Medio' };

t('v1 fixture IRA: indices del alcance y profundidad de los TC del PIQ', () => {
  const ira = leer('ira-drp-sis-001.json'), piq = leer('piq-drp-sis-001.json');
  const comps = {};
  ira.secciones.filter((s) => s.tipo === 'tabla-componentes-ira').forEach((s) => s.filas.filter((f) => f.id).forEach((f) => { comps[f.id] = ira1(f.P, f.G, f.I); }));
  ira.secciones.filter((s) => s.tipo === 'tabla-alcance-piq').forEach((s) => s.filas.forEach((f) => assert.strictEqual(comps[f.compId][0], f.ira, f.compId)));
  const prof = { BAJO: 'Básica', MEDIO: 'Estándar', ALTO: 'Exhaustiva' };
  piq.secciones.forEach((s) => (s.tcs || []).filter((tc) => tc.raScore != null).forEach((tc) => {
    assert.strictEqual(comps[tc.componente][0], tc.raScore, tc.tcId);
    assert.strictEqual(prof[comps[tc.componente][1]], tc.profundidad, tc.tcId);
  }));
});
t('v1 fixture HLRA: IRO 32, nivel BAJO', () => {
  const h = leer('hlra-drp-sis-001.json');
  const fac = h.secciones.find((s) => s.tipo === 'formula-rai').factores;
  const caja = h.secciones.find((s) => s.tipo === 'box-resultado-rai');
  assert.deepStrictEqual(iro1(fac.map((f) => f.valor)), [32, 'BAJO']);
  assert.strictEqual(caja.nivel.toUpperCase(), 'BAJO');
});
t('v1 fixture EVRA: matriz Probabilidad x Severidad', () => {
  const e = leer('evra-planilla-estabilidad.json');
  const rs = e.secciones.find((s) => s.tipo === 'tabla-riesgos').riesgos;
  assert.strictEqual(rs.length, 8);
  rs.forEach((r) => assert.strictEqual(MATRIZ_EVRA1[r.probabilidad + '|' + r.severidad], r.riesgoInherente, r.id));
});

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`${tests.length - fallos}/${tests.length} ok`);
  process.exit(fallos ? 1 : 0);
})();
