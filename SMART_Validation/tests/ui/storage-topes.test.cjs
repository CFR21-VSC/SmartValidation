// I7: ningun pedido al servidor espera para siempre. Node puro (vm) sobre js/storage-server.js con un fetch que no responde.
// SV_FUENTE_STORAGE = otra copia del archivo (para ver el "antes").
const path = require('path'), vm = require('vm'), assert = require('assert'), fs = require('fs');
const ARCH = process.env.SV_FUENTE_STORAGE || path.resolve(__dirname, '..', '..', 'js', 'storage-server.js');
const codigo = fs.readFileSync(ARCH, 'utf8');
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
const conLimite = (p, ms) => Promise.race([p, esperar(ms).then(() => 'COLGADO')]);

function cargar(fetchFalso) {
  const ctx = { console, setTimeout, clearTimeout, setInterval, clearInterval, AbortController, Blob, Response, Uint8Array, Promise, JSON, Math, Date, Object, Array, String, Number, Error, encodeURIComponent, atob,
    fetch: fetchFalso, CustomEvent: class {}, FileReader: class {}, document: {}, navigator: {}, location: { pathname: '/' }, SVNav: {} };
  ctx.window = ctx; ctx.global = ctx; ctx.self = ctx; ctx.addEventListener = () => {}; ctx.dispatchEvent = () => {};
  ctx.ValidationSuite = { projects: { getActiveId: () => 'P1' } };
  vm.createContext(ctx);
  vm.runInContext(codigo, ctx, { filename: 'storage-server.js' });
  return ctx;
}
// fetch que no responde nunca; si le pasan signal, se corta con AbortError como el real
const colgado = () => (url, opts) => new Promise((_, rechazar) => {
  if (opts && opts.signal) opts.signal.addEventListener('abort', () => rechazar(Object.assign(new Error('abortado'), { name: 'AbortError' })));
});

let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

(async () => {
  await caso('un pedido que no responde vence y da el mismo resultado que un error de red (null)', async () => {
    const ctx = cargar(colgado());
    const St = ctx.VS && ctx.VS.Storage;
    if (St._topes) St._topes.normal = 60;   // (sin topes, el pedido queda esperando y la prueba lo marca)
    const r = await conLimite(St.listProjects(), 1500);
    assert.notStrictEqual(r, 'COLGADO', 'listProjects quedo colgado');
    assert.strictEqual(JSON.stringify(r), '[]');
  });
  await caso('tres imagenes colgadas no bloquean la cuarta (la cola se libera)', async () => {
    let n = 0;
    const fetchF = (url, opts) => {
      n++;
      if (n <= 3) return new Promise(() => {});   // las tres primeras no responden NUNCA (ni siquiera atienden la señal)
      return Promise.resolve({ status: 200, ok: true, headers: { get: () => null }, json: async () => ({ ok: true, data: 'data:image/png;base64,AAAA' }) });
    };
    const ctx = cargar(fetchF);
    const St = ctx.VS.Storage;
    if (St._topes) { St._topes.imagenSlot = 80; St._topes.grande = 80; }
    const colgadas = [St.fetchEvidence('a'), St.fetchEvidence('b'), St.fetchEvidence('c')];
    const cuarta = St.fetchEvidence('d');
    const r = await conLimite(cuarta, 3000);
    assert.notStrictEqual(r, 'COLGADO', 'la cuarta imagen quedo esperando para siempre');
    const todas = await conLimite(Promise.all(colgadas), 8000);
    assert.notStrictEqual(todas, 'COLGADO', 'las colgadas nunca terminaron');
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
