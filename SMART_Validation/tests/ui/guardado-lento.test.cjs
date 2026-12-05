// Un guardado que tarda no es «sin conexion» ni conflicto: si el POST del snapshot se corta por tiempo y el reintento (con la
// revision vieja) recibe 409, se relee el servidor y SOLO se da por guardado si ya tiene exactamente lo que se intentaba guardar.
// Node puro (vm) sobre js/storage-server.js con un fetch falso. Datos inventados.   Uso: node tests/ui/guardado-lento.test.cjs
const path = require('path'), vm = require('vm'), assert = require('assert'), fs = require('fs');
const codigo = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'storage-server.js'), 'utf8');
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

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
const snap = (nombre) => ({ tests: [{ id: 't1', name: nombre }], groups: [], protocols: [], packageDocs: [] });

// Servidor falso: el 1.er POST no responde (se corta por tiempo) pero el servidor SÍ lo aplica; luego 409 por la rev vieja.
function servidor({ guardado, getFalla, tiempo }) {
  const llamadas = [];
  let posts = 0;
  const f = (url, opts) => {
    llamadas.push(opts.method + ' ' + url);
    if (opts.method === 'POST') {
      posts++;
      if (posts === 1 && tiempo !== false) return new Promise((_, rech) => opts.signal.addEventListener('abort', () => rech(Object.assign(new Error('x'), { name: 'AbortError' }))));
      if (posts === 1) return Promise.reject(new TypeError('Failed to fetch'));   // corte de red, no de tiempo
      return resp(409, { ok: false, conflict: true });
    }
    if (getFalla) return Promise.reject(new TypeError('Failed to fetch'));
    return resp(200, { ok: true, rev: 7, updated_at: 123, snapshot: guardado });
  };
  return { f, llamadas };
}

let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

(async () => {
  await caso('cortado por tiempo + 409 + el servidor ya tiene lo mismo: guardado, sin conflicto', async () => {
    const s = servidor({ guardado: Object.assign(snap('Uno'), { tests: [{ id: 't1', name: 'Uno', _srev: 3 }] }) });
    const { ctx, eventos } = cargar(s.f); const St = ctx.VS.Storage; St._topes.grande = 40;
    assert.strictEqual(await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5), null, 'el primer intento debe dar null (tiempo)');
    const r = await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    assert.ok(r && r.data && r.data.ok && r.data.verificado, 'debe darse por guardado verificado: ' + JSON.stringify(r));
    assert.ok(!eventos.includes('vs:snapshot-conflict') && !St.hasConflict('P1'), 'no debe haber conflicto');
    assert.ok(eventos.includes('vs:guardado-verificando'), 'debe avisar que esta verificando');
    assert.ok(s.llamadas.some((l) => /^GET .*\/snapshot$/.test(l)), 'debe haber releido el servidor');
  });
  await caso('cortado por tiempo + 409 + el servidor tiene otra cosa: conflicto como hoy', async () => {
    const s = servidor({ guardado: snap('Otro') });
    const { ctx, eventos } = cargar(s.f); const St = ctx.VS.Storage; St._topes.grande = 40;
    await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    const r = await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    assert.strictEqual(r.status, 409);
    assert.ok(eventos.includes('vs:snapshot-conflict') && St.hasConflict('P1'), 'debe haber conflicto');
  });
  await caso('cortado por tiempo + 409 + no se puede releer: ni exito ni conflicto (se reintenta)', async () => {
    const s = servidor({ guardado: snap('Uno'), getFalla: true });
    const { ctx, eventos } = cargar(s.f); const St = ctx.VS.Storage; St._topes.grande = 40;
    await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    const r = await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    assert.strictEqual(r, null);
    assert.ok(!eventos.includes('vs:snapshot-conflict') && !St.hasConflict('P1'));
  });
  await caso('corte de red (no de tiempo) + 409: conflicto como hoy, sin releer el servidor', async () => {
    const s = servidor({ guardado: snap('Uno'), tiempo: false });
    const { ctx, eventos } = cargar(s.f); const St = ctx.VS.Storage;
    await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    const r = await St.syncSnapshot('P1', snap('Uno'), 'Proy', 5);
    assert.strictEqual(r.status, 409);
    assert.ok(eventos.includes('vs:snapshot-conflict'));
    assert.ok(!s.llamadas.some((l) => /^GET .*snapshot$/.test(l)), 'no debe releer el servidor: ' + s.llamadas.join(' ; '));
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
