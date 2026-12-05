// I2: importSessionJSON repuebla TODOS los datos del sistema (los ausentes quedan vacios), valida la forma, pide confirmacion si
// el archivo es de otro sistema y limpia serverRev/serverHash de los documentos. Node puro (vm). SV_FUENTE_LOGICA = otra copia (antes).
const path = require('path'), vm = require('vm'), assert = require('assert'), fs = require('fs');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_LOGICA || path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js');
const fuente = fs.readFileSync(ARCH, 'utf8');
const mConst = /const _SESION_CAMPOS_SISTEMA = \[[^\]]*\];/.exec(fuente);
const codigo = (mConst ? mConst[0] : '') + '\n' + extraerDeArchivo(ARCH, ['_sesionValidarForma', '_sesionLimpiarMarcasServidor', 'importSessionJSON']);
const CAMPOS = ['empresa', 'cliente', 'nombreSistema', 'codigoSistema', 'versionSistema', 'categoriaGamp', 'tipoSistema', 'proveedor', 'revisor', 'aprobador', 'auditor', 'fechaInicio', 'fechaCierre', 'notasProyecto', 'ejecutor'];

function entorno(valoresAbiertos) {
  const dom = {}; CAMPOS.forEach((c) => { dom[c] = { value: (valoresAbiertos || {})[c] || '' }; });
  const avisos = [], confirmaciones = [];
  const ctx = {
    console, JSON, Array, Object, String, Error, Promise, Date,
    document: { getElementById: (id) => dom[id] || null },
    FileReader: class { readAsText(f) { setTimeout(() => this.onload({ target: { result: f.texto } }), 0); } },
    systemInfo: {}, executor: '', protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [], activeProtocolId: 1, activeTestId: 1,
    localStorage: { setItem() {} }, saveToStorage: () => {}, renderTests: () => {}, renderWorkArea: () => {},
    showNotification: (m, t) => avisos.push([m, t || 'ok']), escUsuario: (x) => String(x).replace(/</g, '&lt;'),
    drpConfirm: async (msg) => { confirmaciones.push(msg); return ctx._respuesta !== false; }, _respuesta: true,
    importProtocolJSON: async () => {},
  };
  vm.createContext(ctx); vm.runInContext(codigo, ctx);
  return { ctx, dom, avisos, confirmaciones };
}
const importar = async (ctx, obj) => { ctx.importSessionJSON({ texto: typeof obj === 'string' ? obj : JSON.stringify(obj) }); await new Promise((r) => setTimeout(r, 30)); };
const valido = (extra) => Object.assign({ version: '3.0', tests: [{ id: 't1', name: 'T', evidences: [] }], systemInfo: { empresa: 'ACME', codigoSistema: 'SIS-1' }, executor: 'Ana' }, extra || {});

let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

(async () => {
  await caso('repuebla todos los campos: los ausentes del archivo quedan vacios (no heredan del proyecto abierto)', async () => {
    const abierto = { cliente: 'CLIENTE-VIEJO', versionSistema: '9.9', categoriaGamp: '5', tipoSistema: 'LIMS', auditor: 'AUD-VIEJO', fechaInicio: '2020-01-01', fechaCierre: '2020-02-02', notasProyecto: 'NOTA-VIEJA', codigoSistema: 'SIS-1' };
    const { ctx, dom } = entorno(abierto);
    await importar(ctx, valido());
    assert.strictEqual(dom.empresa.value, 'ACME');
    for (const c of ['cliente', 'versionSistema', 'categoriaGamp', 'tipoSistema', 'auditor', 'fechaInicio', 'fechaCierre', 'notasProyecto']) assert.strictEqual(dom[c].value, '', c + ' heredado: ' + dom[c].value);
  });
  await caso('repuebla los campos que el archivo SI trae (cliente, version, fechas...)', async () => {
    const { ctx, dom } = entorno({});
    await importar(ctx, valido({ systemInfo: { codigoSistema: 'X', cliente: 'C1', versionSistema: '2.0', auditor: 'Z', fechaInicio: '2024-05-01', notasProyecto: 'nota' } }));
    assert.strictEqual(dom.cliente.value, 'C1'); assert.strictEqual(dom.versionSistema.value, '2.0'); assert.strictEqual(dom.auditor.value, 'Z');
    assert.strictEqual(dom.fechaInicio.value, '2024-05-01'); assert.strictEqual(dom.notasProyecto.value, 'nota');
  });
  await caso('tests que no es arreglo: se rechaza con mensaje claro y no toca nada', async () => {
    const { ctx, dom, avisos } = entorno({ empresa: 'ABIERTO' });
    await importar(ctx, valido({ tests: { a: 1 } }));
    assert(avisos.some(([m, t]) => t === 'error' && /tests/.test(m)), JSON.stringify(avisos));
    assert.strictEqual(dom.empresa.value, 'ABIERTO');
  });
  await caso('evidencias que no son lista: se rechaza', async () => {
    const { ctx, avisos } = entorno({});
    await importar(ctx, valido({ tests: [{ id: 'a', evidences: 'x' }] }));
    assert(avisos.some(([m, t]) => t === 'error' && /evidencias/.test(m)), JSON.stringify(avisos));
  });
  await caso('otro codigo de sistema: pide confirmacion con los dos codigos; si dice que no, no importa', async () => {
    const { ctx, dom, confirmaciones } = entorno({ codigoSistema: 'ABIERTO-7', empresa: 'MIA' });
    ctx._respuesta = false;
    await importar(ctx, valido({ systemInfo: { codigoSistema: 'OTRO-9', empresa: 'AJENA' } }));
    assert.strictEqual(confirmaciones.length, 1);
    assert(/OTRO-9/.test(confirmaciones[0]) && /ABIERTO-7/.test(confirmaciones[0]), confirmaciones[0]);
    assert.strictEqual(dom.empresa.value, 'MIA');
  });
  await caso('mismo codigo: no pregunta por el sistema', async () => {
    const { ctx, confirmaciones } = entorno({ codigoSistema: 'SIS-1' });
    await importar(ctx, valido());
    assert.strictEqual(confirmaciones.filter((m) => /otro sistema|sistema <strong>/.test(m)).length, 0);
  });
  await caso('documentos importados sin serverRev/serverHash/serverCode', async () => {
    const { ctx } = entorno({});
    await importar(ctx, valido({ packageDocs: [{ docType: 'URS', serverRev: 7, serverHash: 'abc', serverCode: 'X' }] }));
    assert.strictEqual(ctx.packageDocs.length, 1);
    assert.strictEqual(ctx.packageDocs[0].serverRev, undefined); assert.strictEqual(ctx.packageDocs[0].serverHash, undefined);
    assert.strictEqual(ctx.packageDocs[0].docType, 'URS');
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
