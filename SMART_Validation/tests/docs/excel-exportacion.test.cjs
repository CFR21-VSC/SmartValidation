// Exportaciones a Excel (matrix-builder + conteos de logica-modular). Node puro: vm, sin servidor ni navegador.
// Un archivo exportado nunca muestra un dato que no es cierto: sin dato -> «Sin resultado» / '—'.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const RAIZ = path.join(__dirname, '..', '..');
const VSDIR = path.join(RAIZ, 'js', 'validation-suite');
const LOGICA = fs.readFileSync(path.join(RAIZ, 'js', 'logica-modular.js'), 'utf8').split('\r\n').join('\n');

function cargar() {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, isNaN, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/matrix-builder.js']) {
    vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
  }
  // formatDateTime24h tal cual esta en logica-modular.js
  const m = LOGICA.match(/function formatDateTime24h\(dateInput\) \{[\s\S]*?\n\}\n/);
  assert.ok(m, 'no se encontro formatDateTime24h');
  vm.runInContext(m[0], sb);
  return sb;
}
const sb = cargar();
const MB = sb.ValidationSuite.matrixBuilder;
const tests = [];
const t = (n, f) => tests.push([n, f]);

const tc = (o) => Object.assign({ tcId: 'TC-OQ-001', titulo: 'T', estado: 'PASA', ursVinculados: ['URS-001'] }, o);
const doc = (type, code, tcs, refs) => ({ type, code, derivedRefs: refs, data: { secciones: [{ tipo: 'matriz-tc', tcs }] } });
const ev = (o) => Object.assign({ step: 1, resultado: 'PASA', isEmpty: false }, o);
const hoja = (r, nombre) => r.sheets[nombre];
const fila = (aoa, primera) => aoa.find(f => f[0] === primera);

// E1
t('E1 normalizador unico: NOK, PASS_OBS, NO PASO, Falla, No cumple', () => {
  const n = MB.normalizarEstado;
  ['NOK', 'NO PASO', 'No paso', 'FALLA', 'Falló', 'No cumple', 'FAIL', 'NO PASA'].forEach(x => assert.strictEqual(n(x), 'fail', x));
  ['PASS_OBS', 'Pasa con obs.', 'PASA CON OBSERVACIONES', 'OBS'].forEach(x => assert.strictEqual(n(x), 'obs', x));
  ['Pasó', 'OK', 'PASS'].forEach(x => assert.strictEqual(n(x), 'pass', x));
  ['', null, 'EN CURSO', 'pendiente'].forEach(x => assert.strictEqual(n(x), 'pendiente', String(x)));
  assert.strictEqual(n('N/A'), 'na');
});
t('E1 un informe con NOK da CON FAILS, no EN EJECUCION', () => {
  const r = MB.build({ packageDocs: [doc('IOQ', 'IOQ-1', [tc({ estado: 'PASA' }), tc({ tcId: 'TC-OQ-002', estado: 'NOK' })])] });
  assert.strictEqual(r.kpis.fail, 1);
  assert.strictEqual(r.kpis.estadoGlobal, 'CON FAILS');
});

// E2
const testGestor = (evs, o) => Object.assign({ id: 't1', name: 'Prueba', groupId: 'g', evidences: evs, finalized: true, resultado: 'PASA' }, o);
t('E2 total y contadores omiten casilleros vacios (coincide con el detalle)', () => {
  const evs = [ev({ step: 1 }), ev({ step: 2, resultado: 'NO PASA' }), ev({ step: 3, isEmpty: true, resultado: 'PASA' })];
  const r = MB.build({ tests: [testGestor(evs)], groups: [{ id: 'g', protocolId: 'p', name: 'G' }], protocols: [{ id: 'p', name: 'P' }] });
  const pg = hoja(r, 'Pruebas Gestor').slice(3)[0];
  assert.strictEqual(JSON.stringify(pg.slice(4, 9)), '[2,1,1,0,0]');
  const det = hoja(r, 'Evidencias').slice(3);
  assert.strictEqual(det.length, 2);
});

// E3
t('E3 evidencia sin resultado sale «Sin resultado», no PASA', () => {
  const r = MB.build({ tests: [testGestor([ev({ resultado: '' }), ev({ step: 2, resultado: undefined })])], groups: [], protocols: [] });
  const det = hoja(r, 'Evidencias').slice(3);
  assert.strictEqual(JSON.stringify(det.map(f => f[9])), '["Sin resultado","Sin resultado"]');
});
t('E3 logica-modular: ningun `|| \'PASA\'` en el Excel legacy ni en conteos exportados', () => {
  const m = LOGICA.match(/function exportToExcel[\s\S]*?\n\}\n/);
  assert.ok(m, 'no se encontro exportToExcel');
  assert.ok(!/\|\| 'PASA'/.test(m[0]), 'exportToExcel conserva un || \'PASA\'');
  assert.ok(/evidence\.resultado \|\| 'Sin resultado'/.test(m[0]));
  assert.ok(/filter\(e => !e\.isEmpty\)/.test(m[0]), 'el conteo legacy no omite isEmpty');
});

// E4
t('E4 sin informes pero con ejecucion en el gestor: no afirma «SIN EJECUCION»', () => {
  const r = MB.build({ packageDocs: [doc('POQ', 'POQ-1', [tc({ estado: '' })])], tests: [testGestor([ev({ resultado: 'NO PASA' })], { resultado: 'NO PASA' })], groups: [], protocols: [] });
  assert.notStrictEqual(r.kpis.estadoGlobal, 'SIN EJECUCION');
  assert.ok(/SIN INFORMES/.test(r.kpis.estadoGlobal) && /gestor/.test(r.kpis.estadoGlobal));
  const res = hoja(r, 'Resumen Ejecutivo');
  assert.ok(/informes del paquete/.test(fila(res, 'Fuente de los indicadores')[1]));
  assert.strictEqual(fila(res, 'Pruebas del gestor finalizadas con NO PASA')[1], 1);
});
t('E4 sin informes y sin ejecucion sigue siendo «SIN EJECUCION»', () => {
  assert.strictEqual(MB.build({ packageDocs: [] }).kpis.estadoGlobal, 'SIN EJECUCION');
});

// E5
t('E5 Test Cases: mismo tcId|titulo en dos documentos conserva ambas filas; sin tcId no deduplica', () => {
  const r = MB.build({ packageDocs: [
    doc('IOQ', 'IOQ-A', [tc({ tcId: 'TC-1', titulo: 'X' }), tc({ tcId: '', titulo: 'Y' }), tc({ tcId: '', titulo: 'Y' })]),
    doc('IOQ', 'IOQ-B', [tc({ tcId: 'TC-1', titulo: 'X' })])
  ] });
  const filas = hoja(r, 'Test Cases').slice(3);
  assert.strictEqual(filas.length, 4);
  assert.strictEqual(JSON.stringify(filas.filter(f => f[2] === 'TC-1').map(f => f[0]).sort()), '["IOQ-A","IOQ-B"]');
});
t('E5 el protocolo no duplica al informe de su misma fase', () => {
  const r = MB.build({ packageDocs: [doc('POQ', 'POQ-1', [tc({ estado: '' })]), doc('IOQ', 'IOQ-1', [tc({ estado: 'PASA' })])] });
  const filas = hoja(r, 'Test Cases').slice(3);
  assert.strictEqual(filas.length, 1); assert.strictEqual(filas[0][0], 'IOQ-1');
});

// E6
t('E6 fecha invalida o ausente = «—», nunca NaN ni Invalid Date', () => {
  assert.strictEqual(sb.formatDateTime24h('basura'), '\u2014');
  assert.strictEqual(sb.formatDateTime24h(new Date('x')), '\u2014');
  assert.strictEqual(sb.formatDateTime24h(null), '\u2014');
  assert.ok(/^\d\d\/\d\d\/\d{4} \d\d:\d\d:\d\d$/.test(sb.formatDateTime24h('2026-01-02T03:04:05Z')));
  const r = MB.build({
    tests: [testGestor([ev({ captureTimestamp: 'zzz', timestamp: 'zzz' })], { finalizedDate: 'zzz', conclusion: 'c' })], groups: [], protocols: []
  });
  const celdas = JSON.stringify(r.sheets);
  assert.ok(!/NaN|Invalid Date/.test(celdas), 'quedo NaN/Invalid Date en las hojas');
  assert.strictEqual(hoja(r, 'Pruebas Gestor').slice(3)[0][11], '\u2014');
});

// E7
t('E7 la cobertura no cuenta los N/A; un URS con solo N/A figura «No aplica»', () => {
  const docs = [doc('IOQ', 'IOQ-1', [
    tc({ tcId: 'TC-1', estado: 'PASA', ursVinculados: ['URS-001'] }), tc({ tcId: 'TC-2', estado: 'N/A', ursVinculados: ['URS-001'] }),
    tc({ tcId: 'TC-3', estado: 'N/A', ursVinculados: ['URS-002'] })
  ], { URS: ['URS-001', 'URS-002'] })];
  const r = MB.build({ packageDocs: docs });
  const tr = hoja(r, 'Trazabilidad URS-TC-RA');
  assert.strictEqual(fila(tr, 'URS-001')[2], 'PASS');
  assert.strictEqual(fila(tr, 'URS-002')[2], 'No aplica');
});

let fallos = 0;
for (const [n, f] of tests) {
  try { f(); console.log('OK   ' + n); } catch (e) { fallos++; console.log('FALLA ' + n + '\n      ' + String(e.message).split('\n')[0]); }
}
console.log(fallos ? `\n${fallos} fallo(s)` : `\n${tests.length} pruebas OK`);
process.exit(fallos ? 1 : 0);
