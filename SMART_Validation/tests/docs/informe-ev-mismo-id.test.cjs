// El identificador EV-### de una evidencia es el mismo en el AEX (core/aex-custodia.js, armado como buildAexFromGestor) y en el
// informe de pruebas ejecutadas (js/pdf-exportacion.js), aunque el informe sea de una prueba, de una carpeta o del proyecto.
// Node puro: vm con el codigo real; proyecto sintetico, sin navegador ni servidor.
const fs = require('fs'), path = require('path'), vm = require('vm');
const SV = path.resolve(__dirname, '..', '..');
const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout, clearTimeout, TextEncoder, atob, btoa };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/aex-custodia.js', 'js/pdf-exportacion.js']) vm.runInContext(fs.readFileSync(path.join(SV, rel), 'utf8'), sb, { filename: rel });
const AC = sb.ValidationSuite.aexCustodia;
const ident = vm.runInContext('_pdfIdentificadoresEv', sb), armar = vm.runInContext('_pdfArmarCasos', sb);

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

// ---- proyecto sintetico: dos protocolos; el OQ con casos fuera de orden, TC-OQ-2 y TC-OQ-10, pasos desordenados y sin paso ----
let n = 0;
const ev = (paso, extra) => Object.assign({ uid: 'u' + (++n), step: ++n, description: 'd', criterioRef: paso == null ? '' : 'Paso ' + paso, resultado: 'PASA', image: 'data:image/png;base64,AAAA' }, extra || {});
const test = (id, groupId, tcId, evs) => ({ id, groupId, tcId, name: 'Prueba ' + id, evidences: evs, finalized: true, resultado: 'PASA' });
const groups = [{ id: 'g_iq', protocolId: 'p_iq', name: 'IQ' }, { id: 'g_a', protocolId: 'p_oq', name: 'A' }, { id: 'g_b', protocolId: 'p_oq', name: 'B' }];
const tests = [
  test('t_iq', 'g_iq', 'TC-IQ-001', [ev(1), ev(2)]),
  test('t10', 'g_a', 'TC-OQ-10', [ev(2), ev(1), ev(null)]),
  test('t2', 'g_a', 'TC-OQ-2', [ev(3), ev(1), { isEmpty: true, step: 9 }, ev(1)]),   // dos con el mismo paso: manda el orden de carga
  test('t1', 'g_b', 'TC-OQ-1', [ev(1), ev(2, { type: 'table' })]),
  test('tsin', 'g_b', '', [ev(1)])                                                    // sin tcId: TEST-xxxx
];
const oq = tests.filter(t => t.groupId !== 'g_iq');

// ---- el AEX del protocolo OQ, armado igual que buildAexFromGestor ----
const cid = (t, e) => t.id + '_' + e.uid;
const codigosOq = AC.codigosDeCasos(oq);                       // codigo de cada prueba: su tcId o el de reserva, como buildAexFromGestor
const custodia = AC.construir({
  pruebas: oq.map(t => ({ testId: t.id, tcId: codigosOq.get(t), pasos: [],
    evidencias: t.evidences.filter(e => !e.isEmpty).map(e => ({ cid: cid(t, e), criterioRef: e.criterioRef || '', image: e.image })) })),
  indice: null, historia: null, informeCodigo: 'IOQ'
});
const aexPorCid = {}; custodia.evidenciasConId.forEach(x => { aexPorCid[x.cid] = x.id; });
const total = oq.reduce((s, t) => s + t.evidences.filter(e => !e.isEmpty).length, 0);
ok(Object.keys(aexPorCid).length === total && total === 9, 'el AEX numera las 9 evidencias del protocolo OQ');
ok(aexPorCid[cid(oq[2], oq[2].evidences[0])] === 'EV-001', 'el AEX empieza por el caso TC-OQ-1 (orden natural: 1, 2, 10)');

// ---- el informe: por proyecto, por carpeta y por prueba ----
const pasos = (casos) => [].concat(...casos.map(c => c.pasos));
const comparar = (nombre, ts) => {
  const idsEv = ident(sb.__t = tests, groups);                  // siempre sobre TODAS las pruebas del gestor, como hacen las exportaciones
  const { casos } = armar(ts, { idsEv, huellas: new Map(), packageDocs: [], executorGlobal: 'x' });
  const ps = pasos(casos);
  const malos = ps.filter(p => { const t = ts.find(x => x.evidences.includes(p.ev)); return aexPorCid[cid(t, p.ev)] !== p.id; });
  ok(ps.length > 0 && malos.length === 0, nombre + ': ' + ps.length + ' evidencias con el mismo EV que el AEX' + (malos.length ? ' (distintas: ' + malos.map(p => p.id).join(',') + ')' : ''));
  return ps;
};
const psProyecto = comparar('informe del proyecto (OQ)', oq);
comparar('informe de la carpeta A', tests.filter(t => t.groupId === 'g_a'));
comparar('informe de la carpeta B', tests.filter(t => t.groupId === 'g_b'));
tests.filter(t => t.groupId !== 'g_iq').forEach(t => comparar('informe de la prueba ' + t.id, [t]));
ok(psProyecto.every(p => /^EV-\d{3}$/.test(p.id)) && new Set(psProyecto.map(p => p.id)).size === psProyecto.length, 'los identificadores son EV-### y no se repiten');

// ---- la estabilidad: una prueba suelta NO empieza en EV-001 (la de TC-OQ-10 es la 4ta o mas en el AEX) ----
const solo = armar([tests[1]], { idsEv: ident(tests, groups), huellas: new Map(), packageDocs: [] }).casos[0].pasos.map(p => p.id);
ok(solo.every(i => i !== 'EV-001') && solo.join() === 'EV-007,EV-006,EV-008', 'el informe de una sola prueba conserva el numero del AEX completo (' + solo.join(', ') + '), no reinicia en EV-001');
ok(ident([tests[0]], groups).get(tests[0].evidences[0]) === 'EV-001', 'las evidencias de otro protocolo (IQ) se numeran aparte: su AEX es otro documento');

// ---- ficha y contexto: EV-### mas la referencia caso · paso por separado ----
const p0 = psProyecto.find(p => p.id === 'EV-001'), num = '#' + String(p0.ev.step).padStart(3, '0');
ok(p0.referencia === 'TC-OQ-1 ' + num && p0.numero === num, 'el paso lleva id EV-###, la referencia "caso #paso" aparte y el numero de paso');
const ficha = JSON.stringify(vm.runInContext('_pdfFichaPaso', sb)(p0, 8));
ok(ficha.includes('EV-001') && ficha.includes('TC-OQ-1 ' + num), 'la ficha muestra EV-### y la referencia caso · paso');
const items = vm.runInContext('_pdfItemsContexto', sb)({}, p0);
ok(items.find(i => i.l === 'Evidencia').v === 'EV-001' && items.find(i => i.l === 'Caso · paso').v === 'TC-OQ-1 ' + num, 'la tabla de contexto muestra EV-### y, aparte, Caso · paso');

console.log(fallos ? 'informe-ev-mismo-id: FALLARON ' + fallos : 'informe-ev-mismo-id: TODO OK');
process.exit(fallos ? 1 : 0);
