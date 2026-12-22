// Proyecto cerrado y sincronizacion automatica: si el servidor responde 409 `proyecto_cerrado` al guardado completo o por diferencias,
// la pantalla avisa UNA vez y no vuelve a intentar (sin bucle ni un aviso por cada guardado). Node puro (vm) sobre js/storage-server.js
// con un fetch falso. Datos inventados.   Uso: node tests/ui/proyecto-cerrado-sync.test.cjs
const path = require('path'), vm = require('vm'), assert = require('assert'), fs = require('fs');
const codigo = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'storage-server.js'), 'utf8');

function cargar(fetchFalso) {
  const eventos = [];
  const ctx = { console, setTimeout, clearTimeout, setInterval, clearInterval, AbortController, Blob, Response, Uint8Array, Promise, JSON, Math, Date, Object, Array, String, Number, Error, Map, Set, encodeURIComponent, atob,
    fetch: fetchFalso, CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o && o.detail; } }, FileReader: class {}, document: {}, navigator: {}, location: { pathname: '/' }, SVNav: {},
    localStorage: (() => { const m = {}; return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; } }; })() };
  ctx.window = ctx; ctx.global = ctx; ctx.self = ctx; ctx.addEventListener = () => {}; ctx.dispatchEvent = (e) => { eventos.push(e.type); };
  ctx.ValidationSuite = { projects: { getActiveId: () => 'P1' } };
  vm.createContext(ctx);
  vm.runInContext(codigo, ctx, { filename: 'storage-server.js' });
  return { ctx, eventos };
}
const resp = (status, json) => Promise.resolve({ status, ok: status < 400, headers: { get: () => null }, json: async () => json });
const snap = (n) => ({ tests: [{ id: 't1', name: n }], groups: [], protocols: [], packageDocs: [] });

(async () => {
  const llamadas = [];
  const f = (url, o) => { llamadas.push(o.method + ' ' + url); return resp(409, { ok: false, reason: 'proyecto_cerrado', error: 'cerrado' }); };
  const { ctx, eventos } = cargar(f);
  const St = ctx.VS.Storage;
  const r1 = await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
  assert.strictEqual(r1.status, 409);
  assert.strictEqual(eventos.filter((e) => e === 'vs:proyecto-cerrado').length, 1, 'debe avisar una vez');
  assert.ok(!eventos.includes('vs:snapshot-conflict') && !St.hasConflict('P1'), 'no es un conflicto de copia atrasada');
  const n = llamadas.length;
  const r2 = await St.syncSnapshot('P1', snap('Dos'), 'Proy', 5);
  const r3 = await St.syncProject('P1', snap('Tres'), 'Proy', { force: true });
  assert.strictEqual(r2.status, 409); assert.strictEqual(r3.status, 409);
  assert.strictEqual(llamadas.length, n, 'no debe volver a intentar: ' + llamadas.join(' ; '));
  assert.strictEqual(eventos.filter((e) => e === 'vs:proyecto-cerrado').length, 1, 'no debe repetir el aviso');
  // otro proyecto no queda afectado
  const r4 = await St.syncSnapshot('P2', snap('Otro'), 'Proy2', 5);
  assert.strictEqual(r4.status, 409);
  assert.strictEqual(llamadas.length, n + 1, 'otro proyecto sigue intentando');
  // la pantalla se entera: no ofrece reabrir localmente lo que el servidor rechazaria; al traer la version del servidor (adoptRev) se limpia
  assert.strictEqual(St.estaCerrado('P1'), true, 'debe saber que P1 esta cerrado');
  assert.strictEqual(St.estaCerrado('P2'), true);
  assert.strictEqual(St.estaCerrado('OTRO'), false);
  St.adoptRev('P1', 9, snap('Servidor'));
  assert.strictEqual(St.estaCerrado('P1'), false, 'adoptRev debe limpiar la marca de cerrado');
  assert.strictEqual(St.estaCerrado('P2'), true, 'otro proyecto sigue marcado');
  const antes = llamadas.length;
  await St.syncSnapshot('P1', snap('Otra vez'), 'Proy', 9);
  assert.strictEqual(llamadas.length, antes + 1, 'tras alinear con el servidor se vuelve a intentar (y, si sigue cerrado, se vuelve a marcar)');
  assert.strictEqual(St.estaCerrado('P1'), true);
  // pantalla: las acciones locales de reabrir no se ofrecen si el proyecto ya se sabe cerrado
  const { extraerFuncion } = require('./_extraer-funcion.cjs');
  const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js'), 'utf8');
  const conocido = extraerFuncion(fuente, '_proyectoCerradoConocido');
  assert.ok(conocido, 'no se encontro _proyectoCerradoConocido');
  const hacer = (projectData, cerradoEnStorage, pid) => new Function('projectData', 'window', conocido + '\nreturn _proyectoCerradoConocido();')(
    projectData, { ValidationSuite: { projects: { getActiveId: () => pid } }, VS: { Storage: { estaCerrado: (p) => cerradoEnStorage && p === 'P1' } } });
  assert.strictEqual(hacer({ finalized: true }, false, 'P1'), true, 'finalizado en la copia local');
  assert.strictEqual(hacer({}, true, 'P1'), true, 'rechazado por el servidor como cerrado (estado o VSR)');
  assert.strictEqual(hacer({}, true, 'P2'), false, 'otro proyecto abierto no se ve afectado');
  assert.strictEqual(hacer({}, false, 'P1'), false, 'abierto: se puede reabrir como siempre');
  const reabrir = ['reopenTest', 'reopenFolder', 'reopenProtocol'].map((n) => extraerFuncion(fuente, n));
  assert.ok(reabrir.every((f) => f && /_proyectoCerradoConocido\(\)/.test(f)), 'las tres acciones de reabrir consultan el cierre conocido');
  // 503 sin dato de Omega (firmas_sin_dato / estado_sin_dato) NO es proyecto cerrado: no se marca, no hay aviso de cierre y se vuelve a intentar
  let intentos = 0;
  const f503 = () => { intentos++; return resp(503, { ok: false, reason: 'firmas_sin_dato', error: 'sin dato' }); };
  const c503 = cargar(f503), S5 = c503.ctx.VS.Storage;
  const q1 = await S5.syncSnapshot('P3', snap('A'), 'Proy3', 5);
  assert.strictEqual(q1.status, 503);
  assert.strictEqual(S5.estaCerrado('P3'), false, 'un 503 no marca el proyecto como cerrado');
  assert.ok(!c503.eventos.includes('vs:proyecto-cerrado'), 'ni avisa cierre');
  const previos = intentos;
  await S5.syncSnapshot('P3', snap('B'), 'Proy3', 5);
  assert.ok(intentos > previos, 'el siguiente guardado vuelve a intentar (reintentable)');
  console.log('OK   proyecto cerrado: un aviso, sin reintentos, solo ese proyecto'); process.exit(0);
})().catch((e) => { console.log('FALLA ' + e.message.split('\n')[0]); process.exit(1); });
