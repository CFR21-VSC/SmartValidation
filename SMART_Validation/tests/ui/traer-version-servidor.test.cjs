// «Traer la version del servidor»: nunca descarta la copia local sin respaldo ni sin avisar, y devuelve si la version se trajo
// (el aviso de proyecto cerrado solo se va si fue asi). Node puro (vm) sobre la funcion real. Datos inventados.
// Uso: node tests/ui/traer-version-servidor.test.cjs
const path = require('path'), fs = require('fs'), assert = require('assert');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js'), 'utf8');
const codigo = extraerFuncion(fuente, '_vsTraerVersionServidor');
assert.ok(codigo, 'no se encontro _vsTraerVersionServidor');

async function correr({ previo = null, quotaAlGuardar = false, respuestas = [], falloDescarga = false }) {
  const mem = previo ? { _localBackup_P1: previo } : {};
  const avisos = [], preguntas = [], pasos = [];
  const localStorage = {
    getItem: (k) => (k in mem ? mem[k] : null),
    setItem: (k, v) => { if (quotaAlGuardar && k.startsWith('_localBackup_')) { const e = new Error('q'); e.name = 'QuotaExceededError'; throw e; } mem[k] = String(v); },
  };
  const window = { VS: { Storage: { getCopiaMem: () => '{"tests":[]}', liberarBase: () => pasos.push('liberar') } },
    ValidationSuite: { projects: { downloadFromServer: async () => { if (falloDescarga) throw new Error('red'); pasos.push('bajar'); }, switchTo: async () => pasos.push('cambiar') } } };
  const confirm = (t) => { preguntas.push(t); return respuestas.length ? respuestas.shift() : true; };
  const alert = (t) => avisos.push(t);
  const btn = { textContent: '', disabled: false };
  const f = new Function('localStorage', 'window', 'confirm', 'alert', codigo + '\nreturn _vsTraerVersionServidor;')(localStorage, window, confirm, alert);
  const ok = await f('P1', btn, 'Traer');
  return { ok, mem, avisos, preguntas, pasos, btn };
}

(async () => {
  let r = await correr({});
  assert.strictEqual(r.ok, true); assert.ok(r.mem._localBackup_P1, 'respalda'); assert.strictEqual(r.preguntas.length, 0, 'sin avisos si todo anda');
  assert.deepStrictEqual(r.pasos, ['bajar', 'liberar', 'cambiar']);

  r = await correr({ quotaAlGuardar: true, respuestas: [false] });                      // sin lugar para el respaldo y la persona no quiere descartar
  assert.strictEqual(r.ok, false); assert.strictEqual(r.preguntas.length, 1); assert.ok(/SIN respaldo/.test(r.preguntas[0]));
  assert.deepStrictEqual(r.pasos, [], 'no baja ni descarta nada'); assert.strictEqual(r.btn.disabled, false); assert.strictEqual(r.btn.textContent, 'Traer');

  r = await correr({ quotaAlGuardar: true, respuestas: [true] });                       // sin lugar y la persona acepta descartar
  assert.strictEqual(r.ok, true); assert.deepStrictEqual(r.pasos, ['bajar', 'liberar', 'cambiar']);

  r = await correr({ previo: '{"viejo":1}', respuestas: [false] });                     // ya habia un respaldo y no quiere reemplazarlo
  assert.strictEqual(r.ok, false); assert.strictEqual(r.mem._localBackup_P1, '{"viejo":1}', 'el respaldo anterior queda intacto'); assert.deepStrictEqual(r.pasos, []);
  r = await correr({ previo: '{"viejo":1}', respuestas: [true] });
  assert.strictEqual(r.ok, true); assert.notStrictEqual(r.mem._localBackup_P1, '{"viejo":1}');

  r = await correr({ falloDescarga: true });                                            // la descarga falla: false, boton restaurado, aviso
  assert.strictEqual(r.ok, false); assert.strictEqual(r.avisos.length, 1); assert.strictEqual(r.btn.disabled, false);

  assert.ok(/if \(await _vsTraerVersionServidor\(pid, btn, 'Traer la versión del servidor'\)\) \{ _cerradosAvisados\.delete\(pid\); cb\.remove\(\); \}/.test(fuente), 'el aviso solo se quita si se trajo');
  console.log('OK   traer la version del servidor: respaldo, avisos y resultado'); process.exit(0);
})().catch((e) => { console.log('FALLA ' + e.message.split('\n')[0]); process.exit(1); });
