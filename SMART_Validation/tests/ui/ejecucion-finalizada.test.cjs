// Un cambio de ejecucion que el servidor rechaza por «finalizado» no se reintenta para siempre: sale de la cola, avisa una
// vez, deja la version del servidor y guarda aparte lo escrito si difiere. Node puro (vm) sobre js/logica-modular.js.
// Datos inventados.   Uso: node tests/ui/ejecucion-finalizada.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js'), 'utf8');
const nombres = ['_clasificarEnvioEjecucion', '_ejecucionRechazadaDifiere', '_enviarEjecucion', '_ejecucionesDelServidor',
  '_avisarRechazosFinalizada', '_resolverEjecucionFinalizada', '_retryExecutionSync', '_aplicarEjecucionServidor', '_syncTestExecution',
  '_guardarEjecucionRechazada', '_idsEvidenciaServidor', '_evidenciasLocalesSinServidor', '_pruebaCongelada', 'evidenceImageKey', '_motivoBloqueoPrueba'];
const codigoFunciones = nombres.map((n) => { const f = extraerFuncion(fuente, n); assert(f, 'falta ' + n); return f; }).join('\n');
const declaraciones = 'let _ejecucionesServidorCache = null;\nlet _topeConsultaEjecucionesMs = 10000;\nlet _avisoSinResguardoDado = false;\nconst _TOPE_COPIAS_RECHAZADAS = 20;\nconst _rechazosFinalizada = { total: 0, conCopia: 0, alFinalizar: 0, timer: null };\n';
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
const resp = (status, json) => Promise.resolve({ status, ok: status >= 200 && status < 300, json: async () => json });

function entorno(servidor) {
  const avisos = [], llamadas = [], almacen = {};
  const ctx = {
    console, setTimeout, clearTimeout, JSON, Date, Promise, Array, Object, String, Number, Set, Error, encodeURIComponent,
    llamadas, avisos, almacen, queue: [],
    fetch: (url, opts) => { llamadas.push((opts && opts.method) || 'GET'); return servidor(url, opts); },
    showNotification: (m) => avisos.push(m),
    localStorage: { getItem: (k) => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } },
    renderTests: () => {}, renderWorkArea: () => {}, saveToStorage: () => Promise.resolve(), deleteImageFromDB: () => Promise.resolve(),
    evidenceImageKey: () => 'k', _generateEvidenceUid: () => 'u-nuevo',
    _enqueuePendingSync: (k, key, p) => ctx.queue.push({ k, key, p }),
    activeTestId: null, tests: [], guardadas: [], AbortController, groups: [], projectData: { finalized: false }, getProtocolOfGroup: () => null,
    saveImageToDB: (k, d) => { ctx.guardadas.push(k); return Promise.resolve(); },
  };
  ctx.window = ctx;
  ctx.ValidationSuite = { projects: { getActiveId: () => 'P1' } };
  vm.createContext(ctx);
  vm.runInContext(declaraciones + codigoFunciones, ctx);
  return ctx;
}
const cuerpo = (extra) => JSON.stringify(Object.assign({ status: 'passed', notes: 'texto', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) }, extra));
const rechazo = () => resp(409, { ok: false, reason: 'finalizado', error: 'finalizada' });
let n = 0;
const prueba = async (nombre, fn) => { try { await fn(); n++; console.log('OK   ' + nombre); } catch (e) { console.log('FALLA ' + nombre + '\n  ' + (e && e.message)); process.exitCode = 1; } };

(async () => {
  await prueba('clasificacion de respuestas', () => {
    const c = entorno(() => resp(200, {}));
    const k = c._clasificarEnvioEjecucion;
    assert.strictEqual(k(200, { ok: true }), 'ok');
    assert.strictEqual(k(409, { ok: false, reason: 'finalizado' }), 'finalizado');
    assert.strictEqual(k(409, { ok: false, reason: 'otra' }), 'reintentar');
    assert.strictEqual(k(409, null), 'reintentar');
    for (const s of [0, 401, 403, 429, 500, 502, 503]) assert.strictEqual(k(s, {}), 'reintentar', 'status ' + s);
  });

  await prueba('diferencia de contenido: ignora fechas y normalizacion, detecta lo escrito', () => {
    const c = entorno(() => resp(200, {}));
    const d = c._ejecucionRechazadaDifiere;
    const meta = (x) => JSON.stringify({ evidences: [Object.assign({ uid: 'a', step: 1, description: 'Paso', resultado: 'passed', timestamp: '1', size: 5 }, x)] });
    const srv = { status: 'passed', notes: 'texto', evidence_ids: ['P1_x'], observations: meta({}) };
    assert.strictEqual(d(cuerpo({ evidence_ids: ['P1_x'], observations: meta({ timestamp: '2', size: 9 }) }), srv), false);
    assert.strictEqual(d(cuerpo({ evidence_ids: ['P1_x'], notes: ' texto ', observations: meta({ description: 'Evidencia pendiente' }) }), Object.assign({}, srv, { observations: meta({ description: '' }) })), false);
    assert.strictEqual(d(cuerpo({ evidence_ids: ['P1_x'], notes: 'otro', observations: meta({}) }), srv), true);
    assert.strictEqual(d(cuerpo({ evidence_ids: ['P1_x'], observations: meta({ observacion: 'escrito nuevo' }) }), srv), true);
    assert.strictEqual(d(cuerpo({ evidence_ids: [] }), srv), true);
    assert.strictEqual(d('no es json', srv), true);
  });

  await prueba('cola: 409 finalizado sale de la cola con UN aviso y sin mas pedidos; el servidor manda', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'del servidor', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const local = { id: 't0', resultado: 'passed', conclusion: 'ESCRITO LOCAL', finalized: true, evidences: [] };
    c.tests.push(local);
    for (const id of ['t0', 't1', 't2']) {
      const ok = await c._retryExecutionSync({ projId: 'P1', testId: id, body: cuerpo({ notes: 'ESCRITO LOCAL' }) });
      assert.strictEqual(ok, true, 'debe salir de la cola');
    }
    await esperar(1800);
    assert.strictEqual(c.avisos.length, 1, 'un solo aviso');
    assert(/3 cambios no se pudieron enviar/.test(c.avisos[0]) && /finalizadas/.test(c.avisos[0]) && /guardado en este navegador/.test(c.avisos[0]), c.avisos[0]);
    assert.strictEqual(local.conclusion, 'del servidor', 'la copia local pasa a ser la del servidor');
    const guardado = JSON.parse(c.almacen['_ejecucionesRechazadas_P1']);
    assert(guardado.t0 && /ESCRITO LOCAL/.test(guardado.t0[0].cuerpo), 'la copia rechazada queda recuperable');
    assert.strictEqual(c.llamadas.filter((m) => m === 'GET').length, 1, 'una sola consulta al servidor para la tanda');
  });

  await prueba('cola: si lo rechazado es igual al servidor no se guarda copia aparte', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'texto', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), true);
    await esperar(1800);
    assert.strictEqual(c.almacen['_ejecucionesRechazadas_P1'], undefined);
    assert(/Un cambio no se pudo enviar/.test(c.avisos[0]) && !/guardado en este navegador/.test(c.avisos[0]), c.avisos[0]);
  });

  await prueba('cola: fallas pasajeras siguen reintentandose (red, 5xx, 401, 409 de otro motivo)', async () => {
    for (const r of [() => Promise.reject(new TypeError('Failed to fetch')), () => resp(500, {}), () => resp(401, { ok: false }), () => resp(409, { ok: false, reason: 'otra' })]) {
      const c = entorno(() => r());
      assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), false);
      await esperar(10);
      assert.strictEqual(c.avisos.length, 0);
    }
  });

  await prueba('cola: si no se puede consultar al servidor, el cambio se conserva para reintentar', async () => {
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(500, {}));
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), false);
    assert.strictEqual(c.avisos.length, 0);
  });

  await prueba('cola: lo que llego bien sale de la cola', async () => {
    const c = entorno(() => resp(200, { ok: true }));
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), true);
  });

  await prueba('envio directo: 409 finalizado no reintenta ni encola; una prueba finalizada no se manda sola', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const t = { id: 't0', resultado: 'passed', conclusion: 'x', finalized: true, evidences: [] };
    c.tests.push(t);
    await c._syncTestExecution('P1', t);                       // autoguardado: no manda nada
    assert.strictEqual(c.llamadas.length, 0);
    await c._syncTestExecution('P1', t, { alFinalizar: true }); // la finalizacion si se manda; si el servidor la rechaza, 1 pedido
    assert.strictEqual(c.llamadas.filter((m) => m === 'POST').length, 1, 'un solo POST (sin los 3 intentos)');
    assert.strictEqual(c.queue.length, 0, 'no se encola');
    await esperar(1800);
    assert.strictEqual(c.avisos.length, 1);
    // una prueba sin finalizar se manda normalmente
    const c2 = entorno(() => resp(200, { ok: true }));
    await c2._syncTestExecution('P1', { id: 't9', resultado: 'passed', conclusion: '', finalized: false, evidences: [] });
    assert.strictEqual(c2.llamadas.length, 1);
  });

  await prueba('1: si lo escrito difiere y no se pudo resguardar, NO sale de la cola y se avisa una vez', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    c.localStorage.setItem = () => { throw new Error('QuotaExceededError'); };
    const local = { id: 't0', resultado: 'passed', conclusion: 'ESCRITO', finalized: true, evidences: [] };
    c.tests.push(local);
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({ notes: 'ESCRITO' }) }), false);
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({ notes: 'ESCRITO' }) }), false);
    await esperar(1800);
    assert.strictEqual(c.avisos.length, 1, 'un solo aviso aunque se reintente');
    assert(/No se pudo resguardar/.test(c.avisos[0]), c.avisos[0]);
    assert.strictEqual(local.conclusion, 'ESCRITO', 'la copia local no se toca si no hay resguardo');
  });

  await prueba('1b: si no hay diferencia de contenido no hace falta resguardo aunque el almacenamiento falle', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'texto', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    c.localStorage.setItem = () => { throw new Error('QuotaExceededError'); };
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), true);
  });

  await prueba('2: fila del servidor sin finalizar + 409: la prueba local no se desmarca ni pierde su resultado', async () => {
    const srvExec = { test_id: 't0', status: '', notes: '', finalized: 0, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const local = { id: 't0', resultado: 'passed', conclusion: 'CONCLUSION LOCAL', finalized: true, evidences: [] };
    c.tests.push(local);
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({ status: 'passed', notes: 'CONCLUSION LOCAL' }) }), true);
    assert.strictEqual(local.finalized, true);
    assert.strictEqual(local.resultado, 'passed');
    assert.strictEqual(local.conclusion, 'CONCLUSION LOCAL');
    const g = JSON.parse(c.almacen['_ejecucionesRechazadas_P1']);
    assert(g.t0.length === 1 && /CONCLUSION LOCAL/.test(g.t0[0].cuerpo), 'lo local distinto queda en la copia rechazada');
    // y directo: forzar nunca baja finalized
    const t2 = { id: 't0', resultado: 'passed', conclusion: 'x', finalized: true, evidences: [] };
    c._aplicarEjecucionServidor(t2, srvExec, 'P1', true);
    assert.strictEqual(t2.finalized, true); assert.strictEqual(t2.resultado, 'passed'); assert.strictEqual(t2.conclusion, 'x');
  });

  await prueba('3: evidencias que solo existen en este navegador no quedan huerfanas: sus claves van a la copia rechazada', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: ['P1_t0_evidence_a'], observations: JSON.stringify({ evidences: [{ uid: 'a', step: 1 }] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const local = { id: 't0', resultado: 'passed', conclusion: 'srv', finalized: true,
      evidences: [{ uid: 'a', step: 1, hasImage: true }, { uid: 'b', step: 2, image: 'data:image/png;base64,AAAA' }, { uid: 'c', step: 3, isEmpty: true }] };
    c.tests.push(local);
    const cu = JSON.stringify({ status: 'passed', notes: 'srv', finalized: 1, evidence_ids: ['P1_t0_evidence_a', 'P1_t0_evidence_b'], observations: JSON.stringify({ evidences: [{ uid: 'a', step: 1 }, { uid: 'b', step: 2 }] }) });
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cu }), true);
    assert.deepStrictEqual(local.evidences.filter((e) => !e.isEmpty).map((e) => e.uid), ['a']);
    const g = JSON.parse(c.almacen['_ejecucionesRechazadas_P1']);
    assert.deepStrictEqual(g.t0[0].imagenesLocales, ['t0_evidence_b']);
    assert(c.guardadas.includes('t0_evidence_b'), 'la imagen que estaba solo en memoria se asegura en el almacenamiento local');
  });

  await prueba('4: la copia rechazada es una lista por prueba, no pisa la anterior y tiene tope de 20 por proyecto', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    for (let i = 0; i < 3; i++) { c._guardarEjecucionRechazada('P1', 't0', 'c' + i, []); await esperar(3); }
    let g = JSON.parse(c.almacen['_ejecucionesRechazadas_P1']);
    assert.deepStrictEqual(g.t0.map((e) => e.cuerpo), ['c0', 'c1', 'c2']);
    assert(g.t0.every((e) => e.at));
    for (let i = 3; i < 25; i++) { c._guardarEjecucionRechazada('P1', i % 2 ? 't0' : 't1', 'c' + i, []); await esperar(3); }
    g = JSON.parse(c.almacen['_ejecucionesRechazadas_P1']);
    const todos = [].concat(g.t0 || [], g.t1 || []).map((e) => e.cuerpo);
    assert.strictEqual(todos.length, 20);
    assert(!todos.includes('c0') && !todos.includes('c1') && !todos.includes('c4') && todos.includes('c24'), 'se descartan las mas viejas');
    // forma vieja (un objeto por prueba) se respeta
    const c2 = entorno(() => resp(200, {}));
    c2.almacen['_ejecucionesRechazadas_P1'] = JSON.stringify({ t0: { at: '2026-01-01T00:00:00.000Z', cuerpo: 'viejo' } });
    c2._guardarEjecucionRechazada('P1', 't0', 'nuevo', []);
    assert.deepStrictEqual(JSON.parse(c2.almacen['_ejecucionesRechazadas_P1']).t0.map((e) => e.cuerpo), ['viejo', 'nuevo']);
  });

  await prueba('5a: una consulta colgada vence y cuenta como no consultable (el cambio sigue en cola)', async () => {
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo()
      : new Promise((_, rech) => o.signal.addEventListener('abort', () => rech(Object.assign(new Error('x'), { name: 'AbortError' })))));
    vm.runInContext('_topeConsultaEjecucionesMs = 60;', c);
    const t0 = Date.now();
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cuerpo({}) }), false);
    assert(Date.now() - t0 < 1500, 'no se queda esperando');
  });

  await prueba('5b: un solo helper dice si una prueba no admite evidencias (los cuatro niveles)', () => {
    const c = entorno(() => resp(200, {}));
    const t = { id: 't0', groupId: 'g0', finalized: false };
    assert.strictEqual(c._motivoBloqueoPrueba(t), null);
    assert(/Prueba finalizada/.test(c._motivoBloqueoPrueba({ id: 't0', finalized: true })));
    c.projectData.finalized = true;
    assert(/proyecto finalizado/.test(c._motivoBloqueoPrueba(t)));
    c.projectData.finalized = false;
    c.groups.push({ id: 'g0', finalized: true });
    assert(/carpeta finalizado/.test(c._motivoBloqueoPrueba(t)));
    c.groups[0].finalized = false;
    c.getProtocolOfGroup = () => ({ finalized: true });
    assert(/protocolo finalizado/.test(c._motivoBloqueoPrueba(t)));
  });

  await prueba('5c: si lo rechazado era la finalizacion, el aviso lo dice', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: [], observations: JSON.stringify({ evidences: [] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const t = { id: 't0', resultado: 'passed', conclusion: 'srv', finalized: true, evidences: [] };
    c.tests.push(t);
    await c._syncTestExecution('P1', t, { alFinalizar: true });
    await esperar(1800);
    assert(/finalización que intentaste no se registró/.test(c.avisos[0]), c.avisos[0]);
  });

  await prueba('4b: la copia rechazada sobrevive al cierre de sesion', () => {
    const almacen = { '_ejecucionesRechazadas_P1': 'x', 'otra': 'z', 'vscActiveSession': '{}' };
    const ls = { getItem: (k) => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = v; }, removeItem: (k) => { delete almacen[k]; }, key: (i) => Object.keys(almacen)[i], get length() { return Object.keys(almacen).length; } };
    const g = { console, localStorage: ls, setTimeout, clearTimeout, indexedDB: {}, crypto: {}, TextEncoder, Promise, JSON, Date, Math, Object, Array, String, Number, Error, Map, Set };
    g.window = g; g.global = g; g.self = g;
    vm.createContext(g);
    vm.runInContext(fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'auth-manager.js'), 'utf8'), g);
    g.ValidationSuite.auth.logout();
    assert.strictEqual(almacen['_ejecucionesRechazadas_P1'], 'x');
    assert.strictEqual(almacen['vscActiveSession'], undefined, 'la sesion si se cierra');
  });

  await prueba('1c: si una imagen solo en memoria no se pudo escribir, no se suelta la evidencia ni sale de la cola; el aviso se repite tras recuperarse', async () => {
    const srvExec = { test_id: 't0', status: 'passed', notes: 'srv', finalized: 1, evidence_ids: ['P1_t0_evidence_a'], observations: JSON.stringify({ evidences: [{ uid: 'a', step: 1 }] }) };
    const c = entorno((url, o) => (o && o.method === 'POST') ? rechazo() : resp(200, { ok: true, executions: [srvExec] }));
    const local = { id: 't0', resultado: 'passed', conclusion: 'srv', finalized: true, evidences: [{ uid: 'a', step: 1, hasImage: true }, { uid: 'b', step: 2, image: 'data:image/png;base64,AAAA' }] };
    c.tests.push(local);
    const cu = JSON.stringify({ status: 'passed', notes: 'srv', finalized: 1, evidence_ids: ['P1_t0_evidence_a', 'P1_t0_evidence_b'], observations: JSON.stringify({ evidences: [{ uid: 'a', step: 1 }, { uid: 'b', step: 2 }] }) });
    c.saveImageToDB = () => Promise.reject(new Error('sin lugar'));
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cu }), false);
    assert.strictEqual(local.evidences.filter((e) => !e.isEmpty).length, 2, 'no se suelta la evidencia');
    assert.strictEqual(c.almacen['_ejecucionesRechazadas_P1'], undefined, 'sin imagen asegurada no hay copia que sirva');
    assert.strictEqual(c.avisos.length, 1); assert(/No se pudo resguardar/.test(c.avisos[0]));
    await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cu });
    assert.strictEqual(c.avisos.length, 1, 'no repite mientras sigue fallando');
    // se recupera: queda resuelto y el aviso vuelve a estar disponible
    c.saveImageToDB = (k) => { c.guardadas.push(k); return Promise.resolve(); };
    assert.strictEqual(await c._retryExecutionSync({ projId: 'P1', testId: 't0', body: cu }), true);
    assert.strictEqual(vm.runInContext('_avisoSinResguardoDado', c), false);
  });

  console.log(process.exitCode ? '\nHAY FALLAS' : '\nTODO OK (' + n + ')');
})();
