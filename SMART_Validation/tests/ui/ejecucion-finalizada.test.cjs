// Un cambio de ejecucion que el servidor rechaza por «finalizado» no se reintenta para siempre: sale de la cola, avisa una
// vez, deja la version del servidor y guarda aparte lo escrito si difiere. Node puro (vm) sobre js/logica-modular.js.
// Datos inventados.   Uso: node tests/ui/ejecucion-finalizada.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js'), 'utf8');
const nombres = ['_clasificarEnvioEjecucion', '_ejecucionRechazadaDifiere', '_enviarEjecucion', '_ejecucionesDelServidor',
  '_avisarRechazosFinalizada', '_resolverEjecucionFinalizada', '_retryExecutionSync', '_aplicarEjecucionServidor', '_syncTestExecution'];
const codigoFunciones = nombres.map((n) => { const f = extraerFuncion(fuente, n); assert(f, 'falta ' + n); return f; }).join('\n');
const declaraciones = 'let _ejecucionesServidorCache = null;\nconst _rechazosFinalizada = { total: 0, conCopia: 0, timer: null };\n';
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
    activeTestId: null, tests: [],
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
    assert(guardado.t0 && /ESCRITO LOCAL/.test(guardado.t0.cuerpo), 'la copia rechazada queda recuperable');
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

  console.log(process.exitCode ? '\nHAY FALLAS' : '\nTODO OK (' + n + ')');
})();
