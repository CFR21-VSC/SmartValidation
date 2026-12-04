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
  for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/ra.js', 'templates/_iq-shared.js', 'templates/ira.js', 'templates/hlra.js', 'templates/evra.js', 'templates/piq.js', 'templates/iiq.js', 'core/document-validator.js']) {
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

// ── IRA con la escala unica ──────────────────────────────────────────────────────────────────
const BORDES = [[2, 2, 2, 8, 'BAJO'], [3, 3, 1, 9, 'MEDIO'], [3, 3, 2, 18, 'MEDIO'], [5, 2, 2, 20, 'ALTO'], [5, 1, 1, 5, 'MEDIO'], [5, 1, 2, 10, 'MEDIO'], [4, 1, 2, 8, 'BAJO'], [5, 3, 3, 45, 'ALTO'], [1, 1, 1, 1, 'BAJO']];
const niveles = (doc, tipoRenderer) => (JSON.stringify(VS.renderers[tipoRenderer](doc)).match(/"text":"(BAJO|MEDIO|ALTO)","fontSize":[0-9.]+/g) || []).map((x) => x.slice(8, x.indexOf('","fontSize')));
const iraDoc = (esc, filas, extra) => ({ type: 'IRA', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'tabla-componentes-ira', titulo: 'M', filas }].concat(extra || []) });
const comp = (id, o) => Object.assign({ id, tipo: 'Software', componente: 'C', descripcion: 'd', tcIq: 'TC-IQ-001' }, o);

t('IRA: nivelIra v2 con los bordes 8/9, 18/20 y la regla de S=5', () => {
  assert.strictEqual(R.nivelIra(8, 'v2'), 'BAJO'); assert.strictEqual(R.nivelIra(9, 'v2'), 'MEDIO');
  assert.strictEqual(R.nivelIra(18, 'v2'), 'MEDIO'); assert.strictEqual(R.nivelIra(20, 'v2'), 'ALTO');
  assert.strictEqual(R.nivelIra(5, 'v2', 5), 'MEDIO'); assert.strictEqual(R.nivelIra(5, 'v2', 3), 'BAJO');
});
t('IRA: escala anterior (P x G x I) intacta, toda la tabla', () => {
  for (let p = 1; p <= 3; p++) for (let g = 1; g <= 3; g++) for (let i = 1; i <= 3; i++) {
    const c = R.clasificarComponenteIra({ P: p, G: g, I: i }, 'v1');
    assert.deepStrictEqual([c.indice, c.nivel], ira1(p, g, i), [p, g, i].join('x'));
    assert.strictEqual(R.nivelIra(p * g * i, 'v1'), ira1(p, g, i)[1]);
  }
  assert.deepStrictEqual([4, 5, 8, 9].map((n) => R.nivelIra(n, 'v1')), ['BAJO', 'MEDIO', 'MEDIO', 'ALTO']);
});
BORDES.forEach(([s, p, d, ind, niv]) => t(`IRA v2: componente ${s}x${p}x${d} = ${ind} ${niv}, misma funcion que el RA`, () => {
  const c = R.clasificarComponenteIra({ S: s, P: p, D: d }, 'v2');
  assert.deepStrictEqual([c.indice, c.nivel, c.fueraDeRango.length], [ind, niv, 0]);
  assert.strictEqual(c.nivel, R.clasificarRiesgo(s, p, d, 'v2').nivel);
}));
t('IRA: fuera de rango en v2 y en la escala anterior', () => {
  assert.ok(R.clasificarComponenteIra({ S: 6, P: 1, D: 1 }, 'v2').fueraDeRango.length);
  assert.ok(R.clasificarComponenteIra({ P: 1, G: 4, I: 1 }, 'v1').fueraDeRango.length);
  assert.ok(R.clasificarComponenteIra({ S: 5, P: 1, D: 1 }, 'v1').fueraDeRango.length);   // faltan P, G, I validos
});
t('IRA: fixture de ejemplo (escala anterior) valida sin errores, 16 componentes', () => {
  const r = VS.validators.IRA(leer('ira-drp-sis-001.json'));
  assert.strictEqual(r.summary.escala, 'v1'); assert.strictEqual(r.errors.length, 0, JSON.stringify(r.errors));
  assert.strictEqual(r.summary.componentesTotal, 16);
  const esperado = { BAJO: 0, MEDIO: 0, ALTO: 0 };
  leer('ira-drp-sis-001.json').secciones.filter((x) => x.tipo === 'tabla-componentes-ira').forEach((x) => x.filas.filter((f) => f.id).forEach((f) => { esperado[ira1(f.P, f.G, f.I)[1]]++; }));
  assert.deepStrictEqual(JSON.parse(JSON.stringify(r.summary.porNivel)), esperado);
});
t('IRA: el renderer pinta el nivel segun la escala (v1 de ejemplo igual que antes; v2 con S=5)', () => {
  const ira = leer('ira-drp-sis-001.json');
  const esperado = []; ira.secciones.filter((x) => x.tipo === 'tabla-componentes-ira').forEach((x) => x.filas.filter((f) => f.id).forEach((f) => esperado.push(ira1(f.P, f.G, f.I)[1])));
  const sinAlcance = Object.assign({}, ira, { secciones: ira.secciones.filter((x) => x.tipo === 'tabla-componentes-ira') });
  assert.deepStrictEqual(niveles(sinAlcance, 'IRA'), esperado);
  assert.deepStrictEqual(niveles(iraDoc('v2', [comp('COMP-SW-01', { S: 5, P: 1, D: 1 }), comp('COMP-SW-02', { S: 3, P: 3, D: 2 }), comp('COMP-SW-03', { S: 5, P: 2, D: 2 }), comp('COMP-SW-04', { S: 2, P: 2, D: 2 })]), 'IRA'),
    ['MEDIO', 'MEDIO', 'ALTO', 'BAJO']);
  assert.deepStrictEqual(niveles(iraDoc(null, [comp('COMP-SW-01', { P: 3, G: 2, I: 1 })]), 'IRA'), ['MEDIO']);   // 6 en la escala anterior
});
t('IRA: la tabla de alcance usa el nivel del componente (S=5 con indice bajo) y el indice si no esta', () => {
  const alc = { tipo: 'tabla-alcance-piq', titulo: 'A', filas: [{ compId: 'COMP-SW-01', componente: 'C', ira: 5, verificacion: 'v', criterio: 'c', tcIq: 'TC-IQ-001' }, { compId: 'COMP-SW-99', componente: 'C', ira: 20, verificacion: 'v', criterio: 'c', tcIq: 'TC-IQ-002' }] };
  const doc = iraDoc('v2', [comp('COMP-SW-01', { S: 5, P: 1, D: 1 })], [alc]);
  const n = niveles(doc, 'IRA');
  assert.deepStrictEqual(n, ['MEDIO', 'MEDIO', 'ALTO']);   // matriz, alcance (por componente), alcance (por indice 20)
});
t('IRA: renderer v2 de las escalas usa S, P y D', () => {
  const doc = leer('../../js/validation-suite/fixtures/ira-template-vacio.json');
  const txt = JSON.stringify(VS.renderers.IRA(doc));
  assert.ok(/Severidad del fallo/.test(txt) && /Detectabilidad/.test(txt) && !/Gravedad/.test(txt));
  const v1 = JSON.stringify(VS.renderers.IRA(leer('ira-drp-sis-001.json')));
  assert.ok(/Gravedad de Fallo/.test(v1) && /Integridad de Datos/.test(v1));
});
t('IRA: validador v2 minimo, fuera de rango, escala desconocida y alcance inconsistente', () => {
  const ok = VS.validators.IRA(iraDoc('v2', [comp('COMP-SW-01', { S: 5, P: 1, D: 1 }), comp('COMP-INF-01', { S: 4, P: 3, D: 3 })]));
  assert.strictEqual(ok.valid, true, JSON.stringify(ok.errors)); assert.strictEqual(ok.summary.porNivel.MEDIO, 1); assert.strictEqual(ok.summary.porNivel.ALTO, 1);
  assert.strictEqual(VS.validators.IRA(iraDoc('v2', [comp('COMP-SW-01', { S: 6, P: 1, D: 1 })])).valid, false);
  const sinEscala = VS.validators.IRA(iraDoc(null, [comp('COMP-SW-01', { S: 5, P: 1, D: 1 })]));
  assert.strictEqual(sinEscala.valid, false); assert.ok(/v2/.test(sinEscala.errors[0].msg));
  assert.strictEqual(VS.validators.IRA(iraDoc('v9', [comp('COMP-SW-01', { P: 1, G: 1, I: 1 })])).valid, false);
  assert.strictEqual(VS.validators.IRA(iraDoc('v2', [comp('COMP-SW-01', { S: 1, P: 1, D: 1 }), comp('COMP-SW-01', { S: 1, P: 1, D: 1 })])).valid, false);   // duplicado
  const alc = (ira) => ({ tipo: 'tabla-alcance-piq', filas: [{ compId: 'COMP-SW-01', ira }] });
  assert.strictEqual(VS.validators.IRA(iraDoc('v2', [comp('COMP-SW-01', { S: 5, P: 2, D: 2 })], [alc(20)])).valid, true);
  assert.strictEqual(VS.validators.IRA(iraDoc('v2', [comp('COMP-SW-01', { S: 5, P: 2, D: 2 })], [alc(27)])).valid, false);
  const v1 = VS.validators.IRA(iraDoc(null, [comp('COMP-SW-01', { P: 3, G: 3, I: 3 })], [alc(18)]));
  assert.strictEqual(v1.valid, true); assert.ok(v1.warnings.some((w) => /Alcance PIQ/.test(w.msg)));   // escala anterior: solo advertencia
});
t('IRA: plantilla vacia es v2 con S, P, D y valida sin errores', () => {
  const doc = leer('../../js/validation-suite/fixtures/ira-template-vacio.json');
  assert.strictEqual(doc.document.escalaRiesgo, 'v2');
  const esc = doc.secciones.find((x) => x.tipo === 'escalas-ira');
  assert.deepStrictEqual([esc.escalaS.length, esc.escalaP.length, esc.escalaD.length, !!esc.escalaG], [5, 3, 3, false]);
  assert.deepStrictEqual(esc.niveles.map((n) => n.rango), ['1-8', '9-18', '20-45']);
  assert.strictEqual(VS.validators.IRA(doc).errors.length, 0);
});
t('IQ: el nivel de un TC sin `nivel` sale del raScore con la escala del documento', () => {
  const iq = VS.iqShared;
  iq.setEscala({}); assert.strictEqual(iq.getNivelInfo({ raScore: 9 }).nivel, 'ALTO'); assert.strictEqual(iq.getNivelInfo({ raScore: 8 }).nivel, 'MEDIO');
  assert.strictEqual(iq.getNivelInfo({ raScore: 4 }).nivel, 'BAJO'); assert.strictEqual(iq.getNivelInfo({ raScore: 5 }).nivel, 'MEDIO');
  iq.setEscala({ document: { escalaRiesgo: 'v2' } });
  assert.deepStrictEqual([8, 9, 18, 20].map((n) => iq.getNivelInfo({ raScore: n }).nivel), ['BAJO', 'MEDIO', 'MEDIO', 'ALTO']);
  assert.strictEqual(iq.getNivelInfo({ raScore: 20, nivel: 'MEDIO' }).nivel, 'MEDIO');   // el nivel declarado manda
  iq.setEscala({});
});
t('IQ: el renderer del PIQ fija la escala del documento', () => {
  const tc = (n) => ({ tcId: 'TC-IQ-001', titulo: 'x', componente: 'COMP-SW-01', raScore: n, ursVinculados: [], profundidad: 'Exhaustiva' });
  const piq = (esc, n) => ({ type: 'PIQ', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'matriz-tc', titulo: 'M', tcs: [tc(n)] }] });
  const nivel = (doc) => (JSON.stringify(VS.renderers.PIQ(doc)).match(/"text":"(BAJO|MEDIO|ALTO)"/) || [])[1];
  assert.strictEqual(nivel(piq(null, 12)), 'ALTO'); assert.strictEqual(nivel(piq('v2', 12)), 'MEDIO');
});
t('IQ: raScore hasta 27 con la escala anterior y hasta 45 con v2; TC v2 sin nivel avisa', () => {
  const tc = (sc, nivel) => Object.assign({ tcId: 'TC-IQ-001', titulo: 'x', objetivo: 'x', componente: 'COMP-SW-01', raScore: sc, ursVinculados: ['URS-001'], criterios: [{ texto: 'a' }], profundidad: 'Exhaustiva' }, nivel ? { nivel } : {});
  const doc = (esc, sc, nivel) => ({ type: 'PIQ', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'tabla-test-case', tcs: [tc(sc, nivel)] }] });
  const rangoErr = (r) => r.errors.some((e) => /raScore fuera de rango/.test(e.msg));
  assert.strictEqual(rangoErr(VS.validators.PIQ(doc(null, 27))), false); assert.strictEqual(rangoErr(VS.validators.PIQ(doc(null, 28))), true);
  assert.strictEqual(rangoErr(VS.validators.PIQ(doc('v2', 45))), false); assert.strictEqual(rangoErr(VS.validators.PIQ(doc('v2', 46))), true);
  assert.ok(VS.validators.PIQ(doc('v2', 20)).warnings.some((w) => /sin `nivel`/.test(w.msg)));
  assert.ok(!VS.validators.PIQ(doc('v2', 20, 'ALTO')).warnings.some((w) => /sin `nivel`/.test(w.msg)));
});

// ── HLRA con la escala unica ─────────────────────────────────────────────────────────────────
const spd = (s, p, d) => [{ var: 'S', factor: 'Severidad', escala: '1-5', valor: s, descripcion: 'j' }, { var: 'P', factor: 'Probabilidad', escala: '1-3', valor: p, descripcion: 'j' }, { var: 'D', factor: 'Detectabilidad', escala: '1-3', valor: d, descripcion: 'j' }];
const hlraDoc = (esc, factores, nivel, extra) => ({ type: 'HLRA', document: esc ? { escalaRiesgo: esc } : {}, secciones: [Object.assign({ tipo: 'formula-rai', titulo: 'A', formula: 'IRO', factores }, extra || {}), { tipo: 'box-resultado-rai', titulo: 'R', labelCalculo: 'IRO CALCULADO', calculo: 'x', nivel: nivel || '', rangos: 'r' }] });
const textos = (doc) => JSON.stringify(VS.renderers.HLRA(doc));

BORDES.forEach(([s, p, d, ind, niv]) => t(`HLRA v2: ${s}x${p}x${d} = ${ind} ${niv}, misma funcion que el RA`, () => {
  const h = R.clasificarHlra(hlraDoc('v2', spd(s, p, d)));
  assert.deepStrictEqual([h.indice, h.nivel, h.fueraDeRango.length], [ind, niv, 0]);
  assert.strictEqual(h.nivel, R.clasificarRiesgo(s, p, d, 'v2').nivel);
}));
t('HLRA: IRO anterior (producto de seis factores) intacto', () => {
  const casos = [[[1, 1, 1, 1, 1, 1], 1, 'BAJO'], [[2, 1, 2, 2, 2, 2], 32, 'BAJO'], [[2, 2, 2, 2, 3, 1], 48, 'BAJO'], [[3, 3, 3, 2, 1, 1], 54, 'MEDIO'], [[2, 2, 2, 2, 2, 2], 64, 'MEDIO'],
    [[3, 3, 3, 3, 1, 2], 162, 'MEDIO'], [[3, 3, 3, 2, 2, 2], 216, 'ALTO'], [[3, 3, 3, 3, 3, 3], 729, 'ALTO']];
  casos.forEach(([vals, iro, niv]) => {
    const h = R.clasificarHlra(hlraDoc(null, vals.map((v) => ({ var: 'x', valor: v }))));
    assert.deepStrictEqual([h.indice, h.nivel], [iro, niv], vals.join('x'));
    assert.deepStrictEqual(iro1(vals), [iro, niv]);
  });
});
t('HLRA: fuera de rango en v2 y en la escala anterior', () => {
  [spd(6, 1, 1), spd(1, 4, 1), spd(1, 1, 0), spd(null, 1, 1)].forEach((f) => assert.ok(R.clasificarHlra(hlraDoc('v2', f)).fueraDeRango.length));
  assert.ok(R.clasificarHlra(hlraDoc(null, [{ valor: 4 }, { valor: 1 }, { valor: 1 }, { valor: 1 }, { valor: 1 }, { valor: 1 }])).fueraDeRango.length);
  assert.ok(R.clasificarHlra(hlraDoc('v2', [{ var: 'S', valor: 3 }, { var: 'P', valor: 2 }])).fueraDeRango.length);   // falta D
});
t('HLRA: nivelDeclarado lee Bajo-Medio como MEDIO', () => {
  assert.deepStrictEqual(['Bajo', 'BAJO-MEDIO', 'Bajo-Medio', 'medio', 'Alto', 'x', ''].map((x) => R.nivelDeclarado(x)), ['BAJO', 'MEDIO', 'MEDIO', 'MEDIO', 'ALTO', null, null]);
});
t('HLRA: el renderer v2 calcula el nivel desde S, P, D (no del texto del JSON)', () => {
  const n = (doc) => { const x = textos(doc); return [(x.match(/"text":"(\d × \d × \d = \d+)"/) || [])[1], (x.match(/"text":"(BAJO|MEDIO|ALTO)","fontSize":16/) || [])[1]]; };
  assert.deepStrictEqual(n(hlraDoc('v2', spd(3, 3, 2), 'ALTO')), ['3 × 3 × 2 = 18', 'MEDIO']);        // 18: MEDIO aunque el texto diga ALTO
  assert.deepStrictEqual(n(hlraDoc('v2', spd(5, 1, 1), 'BAJO')), ['5 × 1 × 1 = 5', 'MEDIO']);         // S = 5 nunca BAJO
  assert.deepStrictEqual(n(hlraDoc('v2', spd(5, 2, 2), '')), ['5 × 2 × 2 = 20', 'ALTO']);
  assert.ok(/Rango: 1-8 = Bajo \| 9-18 = Medio \| 20-45 = Alto/.test(textos(hlraDoc('v2', spd(1, 1, 1)))));
});
t('HLRA: el renderer anterior muestra lo escrito en el JSON, igual que antes (ejemplo IRO 32)', () => {
  const h = leer('hlra-drp-sis-001.json');
  const x = textos(h);
  const caja = h.secciones.find((q) => q.tipo === 'box-resultado-rai');
  assert.ok(x.includes(JSON.stringify(caja.calculo).slice(1, -1)) && x.includes('"text":"' + caja.nivel + '","fontSize":16'));
  assert.ok(!/Factores de contexto/.test(x));
});
t('HLRA: el renderer v2 muestra los factores de contexto y la puntuacion', () => {
  const doc = hlraDoc('v2', spd(3, 2, 2), 'MEDIO', { entradas: [{ factor: 'GAMP', informaA: 'P', nivel: 'Medio', descripcion: 'x' }] });
  const x = textos(doc);
  assert.ok(/Factores de contexto/.test(x) && /Puntuación del IRO/.test(x));
});
t('HLRA: validador. Ejemplo anterior sin errores; v2 valido; nivel escrito distinto es error; falta un factor', () => {
  const ej = VS.validators.HLRA(leer('hlra-drp-sis-001.json'));
  assert.strictEqual(ej.summary.escala, 'v1'); assert.strictEqual(ej.errors.length, 0, JSON.stringify(ej.errors));
  assert.deepStrictEqual([ej.summary.indice, ej.summary.nivel], [32, 'BAJO']);
  assert.strictEqual(VS.validators.HLRA(hlraDoc('v2', spd(3, 2, 2), 'Medio')).valid, true);
  const mal = VS.validators.HLRA(hlraDoc('v2', spd(3, 3, 2), 'ALTO'));
  assert.strictEqual(mal.valid, false); assert.ok(/no coincide/.test(mal.errors[0].msg));
  assert.strictEqual(VS.validators.HLRA(hlraDoc('v2', [{ var: 'S', valor: 3 }, { var: 'P', valor: 2 }], 'MEDIO')).valid, false);
  assert.strictEqual(VS.validators.HLRA(hlraDoc('v2', spd(6, 2, 2), 'ALTO')).valid, false);
  assert.strictEqual(VS.validators.HLRA(hlraDoc('v7', spd(1, 1, 1))).valid, false);
  const sinEscala = VS.validators.HLRA(hlraDoc(null, spd(5, 1, 1)));
  assert.strictEqual(sinEscala.valid, false);   // 5 no es un valor de la escala anterior
});
t('HLRA: plantilla vacia es v2 con S, P, D y seis factores de contexto; valida sin errores', () => {
  const doc = leer('../../js/validation-suite/fixtures/hlra-template-vacio.json');
  assert.strictEqual(doc.document.escalaRiesgo, 'v2');
  const f = doc.secciones.find((x) => x.tipo === 'formula-rai');
  assert.deepStrictEqual([f.formula, f.factores.map((q) => q.var).join(''), f.entradas.length], ['IRO = S × P × D', 'SPD', 6]);
  assert.strictEqual(VS.validators.HLRA(doc).errors.length, 0);
  assert.ok(textos(doc).length > 0);
});

// ── EVRA con la escala unica ─────────────────────────────────────────────────────────────────
const evraRiesgo = (id, S, P, D, ri, Pr, Dr, rr) => ({ id, categoria: 'c', descripcion: 'd', causa: 'x', efectoGxP: 'e', severidad: S, probabilidad: P, detectabilidad: D, riesgoInherente: ri, control: 'k', probabilidadResidual: Pr, detectabilidadResidual: Dr, riesgoResidual: rr });
const evraDoc = (esc, riesgos) => ({ type: 'EVRA', document: esc ? { escalaRiesgo: esc } : {}, secciones: [{ tipo: 'tabla-riesgos', titulo: 'R', riesgos }] });
const textosEvra = (doc) => JSON.stringify(VS.renderers.EVRA(doc));
BORDES.forEach(([s, p, d, ind, niv]) => t(`EVRA v2: ${s}x${p}x${d} = ${ind} ${niv}, misma funcion que el RA`, () => {
  const c = R.clasificarRiesgoEvra({ severidad: s, probabilidad: p, detectabilidad: d }, 'v2');
  assert.strictEqual(c.inherente.indice, ind); assert.strictEqual(c.inherente.nivel, niv); assert.strictEqual(c.residual, null);
}));
t('EVRA v2: el residual conserva la severidad', () => {
  const c = R.clasificarRiesgoEvra({ severidad: 5, probabilidad: 3, detectabilidad: 3, probabilidadResidual: 1, detectabilidadResidual: 1 }, 'v2');
  assert.deepStrictEqual([c.inherente.nivel, c.residual.indice, c.residual.nivel], ['ALTO', 5, 'MEDIO']);   // S=5 nunca BAJO
});
t('EVRA: matriz anterior intacta y fuera de rango', () => {
  Object.keys(MATRIZ_EVRA1).forEach((k) => {
    const [p, sv] = k.split('|');
    assert.strictEqual(R.clasificarRiesgoEvra({ probabilidad: p, severidad: sv }, 'v1').inherente.nivel, MATRIZ_EVRA1[k].toUpperCase());
  });
  assert.ok(R.clasificarRiesgoEvra({ probabilidad: 'Alta', severidad: 4 }, 'v1').fueraDeRango.length);
  assert.ok(R.clasificarRiesgoEvra({ severidad: 6, probabilidad: 1, detectabilidad: 1 }, 'v2').fueraDeRango.length);
  assert.ok(R.clasificarRiesgoEvra({ severidad: 2, probabilidad: 1 }, 'v2').fueraDeRango.length);   // falta D
});
t('EVRA: el renderer v2 calcula el nivel y agrega la columna D', () => {
  const x = textosEvra(evraDoc('v2', [evraRiesgo('R-001', 4, 2, 3, 'Bajo', 1, 1, 'Alto')]));   // texto del JSON mal a proposito
  assert.ok(x.includes('Detectabilidad') && x.includes('Alto\\n(24)') && x.includes('Bajo\\n(4)'), x.slice(0, 400));
});
t('EVRA: el renderer anterior sigue mostrando P, S y el texto del JSON', () => {
  const x = textosEvra(evraDoc(null, [{ id: 'R-001', categoria: 'c', probabilidad: 'Media', severidad: 'Alta', riesgoInherente: 'Alto', control: 'k', riesgoResidual: 'Bajo' }]));
  assert.ok(!x.includes('Detectabilidad') && /"text":"Media"/.test(x) && /"text":"Alto"/.test(x));
});
t('EVRA: validador. Ejemplo anterior sin errores; v2 valido; discrepancias y rangos', () => {
  const ej = VS.validators.EVRA(leer('evra-planilla-estabilidad.json'));
  assert.strictEqual(ej.summary.escala, 'v1'); assert.strictEqual(ej.errors.length, 0, JSON.stringify(ej.errors));
  assert.strictEqual(VS.validators.EVRA(evraDoc('v2', [evraRiesgo('R-001', 4, 2, 3, 'Alto', 1, 1, 'Bajo')])).valid, true);
  const mal = VS.validators.EVRA(evraDoc('v2', [evraRiesgo('R-001', 4, 2, 3, 'Medio', 1, 1, 'Bajo')]));
  assert.strictEqual(mal.valid, false); assert.ok(/no coincide/.test(mal.errors[0].msg));
  assert.strictEqual(VS.validators.EVRA(evraDoc('v2', [evraRiesgo('R-001', 6, 2, 3, 'Alto', 1, 1, 'Bajo')])).valid, false);
  assert.strictEqual(VS.validators.EVRA(evraDoc('v7', [])).valid, false);
  const alto = VS.validators.EVRA(evraDoc('v2', [evraRiesgo('R-001', 5, 3, 3, 'Alto', 2, 3, 'Alto')]));
  assert.ok(alto.warnings.some((w) => /residual ALTO/.test(w.msg)));
  assert.strictEqual(VS.validators.EVRA(evraDoc(null, [{ id: 'R', probabilidad: 'Media', severidad: 4 }])).valid, false);   // 4 no es de la escala anterior
});
t('EVRA: plantilla vacia es v2, valida sin errores y renderiza', () => {
  const doc = leer('../../js/validation-suite/fixtures/evra-template-vacio.json');
  assert.strictEqual(doc.document.escalaRiesgo, 'v2');
  const v = VS.validators.EVRA(doc);
  assert.strictEqual(v.errors.length, 0, JSON.stringify(v.errors));
  assert.ok(textosEvra(doc).length > 0);
});

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`${tests.length - fallos}/${tests.length} ok`);
  process.exit(fallos ? 1 : 0);
})();
