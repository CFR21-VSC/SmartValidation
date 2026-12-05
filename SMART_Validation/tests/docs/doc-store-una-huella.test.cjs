// Optimizacion B6: doc-store calcula UNA huella por documento y corrida (antes isDirty y hash(e.data) repetian la cuenta),
// y el valor de la huella es el mismo de siempre (se compara con el del servidor).
// Uso: node tests/docs/doc-store-una-huella.test.cjs [ruta-de-doc-store.js-a-comparar]
const fs = require('fs'), path = require('path'), vm = require('vm');
const SRC = process.argv[2] || path.join(__dirname, '..', '..', 'js', 'doc-store.js');
let fallos = 0;
const ok = (c, t) => { console.log((c ? 'OK    ' : 'FALLA ') + t); if (!c) fallos++; };

function cargar() {
  const sb = {
    console, setTimeout, Promise, JSON, Date, encodeURIComponent,
    CustomEvent: function (n, i) { this.type = n; this.detail = i && i.detail; },
    fetch: async (url, opts) => ({ status: 200, headers: { get: () => null }, json: async () => ({ ok: true, id: 1, code: 'URS-1', doc_type: 'URS', rev: 2, changed: true }) }),
  };
  sb.window = sb; sb.window.dispatchEvent = () => {};
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(SRC, 'utf8'), sb);
  return sb.VS.Docs;
}
(async () => {
  const D2 = cargar();
  const valorEsperado = D2.hash({ type: 'URS', a: 1, b: 'x' });
  ok(typeof valorEsperado === 'string' && valorEsperado.length > 3, 'la huella conserva su formato');

  // Corrida con un documento modificado respecto del servidor. Antes de salir el pedido, el documento se lee una vez por
  // huella y una vez al serializar el cuerpo del PUT.
  let previas = null;
  const dataM = { type: 'URS', a: 1 }; let n = 0;
  Object.defineProperty(dataM, 'b', { enumerable: true, get() { n++; return 'x'; } });
  const sbx = {
    console, setTimeout, Promise, JSON, Date, encodeURIComponent,
    CustomEvent: function () {},
    fetch: async () => { previas = n; return { status: 200, headers: { get: () => null }, json: async () => ({ ok: true, id: 1, code: 'URS-1', doc_type: 'URS', rev: 2, changed: true }) }; },
  };
  sbx.window = sbx; sbx.window.dispatchEvent = () => {};
  vm.createContext(sbx); vm.runInContext(fs.readFileSync(SRC, 'utf8'), sbx);
  const entrada = { type: 'URS', code: 'URS-1', data: dataM, serverRev: 1, serverCode: 'URS-1', serverHash: 'otra' };
  await sbx.VS.Docs.syncPackage('P', [entrada]);
  ok(previas - 1 === 1, 'hasta enviar, la huella del documento se calcula UNA vez (se calculo ' + (previas - 1) + ')');
  ok(entrada.serverHash === valorEsperado, 'la huella guardada tras subir es la de siempre');

  // Documento limpio: una sola huella y no se envia nada
  const dataL = { type: 'URS', a: 1 }; let nl = 0; let envios = 0;
  Object.defineProperty(dataL, 'b', { enumerable: true, get() { nl++; return 'x'; } });
  const sby = {
    console, setTimeout, Promise, JSON, Date, encodeURIComponent, CustomEvent: function () {},
    fetch: async () => { envios++; return { status: 200, headers: { get: () => null }, json: async () => ({ ok: true }) }; },
  };
  sby.window = sby; sby.window.dispatchEvent = () => {};
  vm.createContext(sby); vm.runInContext(fs.readFileSync(SRC, 'utf8'), sby);
  const limpia = { type: 'URS', code: 'URS-1', data: dataL, serverRev: 1, serverCode: 'URS-1', serverHash: valorEsperado, blocked: { hash: 'z' } };
  await sby.VS.Docs.syncPackage('P', [limpia]);
  ok(nl === 1 && envios === 0, 'documento sin cambios: una huella y ningun envio (huellas: ' + nl + ')');
  ok(!limpia.blocked, 'documento sin cambios: se limpia el bloqueo como antes');
  process.exit(fallos ? 1 : 0);
})();
