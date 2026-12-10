// I4: incorporar una foto del celular no inventa ni pisa datos. Node puro (vm): corre processMobilePhoto de la pantalla clasica
// con el navegador simulado. SV_FUENTE_LOGICA permite apuntar a otra copia del archivo (para ver el "antes").
const path = require('path'), vm = require('vm'), assert = require('assert'), crypto = require('crypto');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_LOGICA || path.resolve(__dirname, '..', '..', 'js', 'logica-modular.js');
const codigo = extraerDeArchivo(ARCH, ['_mobileAplicarFoto', 'processMobilePhoto', '_motivoBloqueoPrueba']);

const JPG = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.from('contenido-de-prueba')]);
const hex = (b) => crypto.createHash('sha256').update(b).digest('hex');

function entorno(bytesBajados) {
  const test = { id: 'T1', name: 'Prueba 1', finalized: false, evidences: [{ step: 'x', uid: 'a', isEmpty: false, image: 'd' }, { step: 2, uid: 'b', isEmpty: false, image: 'd' }] };
  const ctx = {
    tests: [test], groups: [], projectData: { finalized: false }, getProtocolOfGroup: () => null, executor: 'EJECUTOR-DE-PANTALLA', activeTestId: null, console, Math, Number, isFinite, String, Date, Promise, Object, Array, Error,
    _mobileProjectId: () => 'P1',
    fetch: async () => ({ ok: true, status: 200, blob: async () => ({ arrayBuffer: async () => new Uint8Array(bytesBajados).buffer }) }),
    createEvidenceSlot: (o) => Object.assign({ uid: 'nuevo' }, o),
    evidenceImageKey: (t, e) => t.id + '_evidence_' + e.uid,
    saveImageToDB: async () => {}, saveToStorage: async () => {}, _syncTestExecution: async () => {}, showNotification: () => {}, renderWorkArea: () => {},
    encodeURIComponent, document: { getElementById: () => null, querySelector: () => null },
    _mobileBlobADataUri: async (b) => 'data:image/jpeg;base64,' + Buffer.from(await b.arrayBuffer()).toString('base64'),   // solo lo usa el codigo viejo
    window: { VS: { Storage: { prepararEvidencia: async (blob) => {
      const u8 = new Uint8Array(await blob.arrayBuffer());
      return { bytes: u8, mime: u8[0] === 0xff ? 'image/jpeg' : 'application/octet-stream', sha256: hex(Buffer.from(u8)), dataUri: 'data:image/jpeg;base64,' + Buffer.from(u8).toString('base64'), original: u8.length };
    } } } },
  };
  vm.createContext(ctx); vm.runInContext(codigo, ctx);
  return { ctx, test };
}
const foto = (extra) => Object.assign({ id: 'mp1', uid: 'mov_1', testId: 'T1', compound_id: 'P1_T1_evidence_mov_1', sha256: hex(JPG), step: undefined }, extra || {});

let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

(async () => {
  await caso('huella distinta: NO se incorpora y avisa', async () => {
    const { ctx, test } = entorno(Buffer.concat([JPG, Buffer.from('X')]));
    let err = null; try { await ctx.processMobilePhoto(foto()); } catch (e) { err = e; }
    assert(err && /huella/i.test(err.message), 'debia rechazar por huella; error=' + (err && err.message));
    assert.strictEqual(test.evidences.length, 2, 'no debia agregar evidencia');
  });
  await caso('huella igual: se incorpora y guarda su huella propia', async () => {
    const { ctx, test } = entorno(JPG);
    await ctx.processMobilePhoto(foto());
    const ev = test.evidences[2];
    assert.strictEqual(ev.sha256Original, hex(JPG));
  });
  await caso('paso no numerico se ignora (no NaN)', async () => {
    const { ctx, test } = entorno(JPG);
    await ctx.processMobilePhoto(foto());
    assert.strictEqual(test.evidences[2].step, 3);
  });
  await caso('sin datos del celular: nada inventado (resultado, camara, archivo, fecha)', async () => {
    const { ctx, test } = entorno(JPG);
    await ctx.processMobilePhoto(foto());
    const ev = test.evidences[2];
    assert.strictEqual(ev.resultado || '', '');
    assert.strictEqual(ev.exif.cameraMake || '', ''); assert.strictEqual(ev.exif.cameraModel || '', '');
    assert.strictEqual(ev.exif.originalFileName || '', ''); assert.strictEqual(ev.exif.captureDate || '', '');
    assert.strictEqual(ev.captureTimestamp || '', '');
    assert.strictEqual(ev.exif.mimeType, 'image/jpeg');
  });
  await caso('autor y momento = los del servidor; lo declarado queda aparte', async () => {
    const { ctx, test } = entorno(JPG);
    await ctx.processMobilePhoto(foto({ created_by: 'maria', created_at: 1700000000, executor: 'Otro Nombre', timestamp: '2020-01-01T00:00:00.000Z' }));
    const ev = test.evidences[2];
    assert.strictEqual(ev.executor, 'maria');
    assert.strictEqual(ev.timestamp, new Date(1700000000 * 1000).toISOString());
    assert.strictEqual(ev.declaradoPorCelular.executor, 'Otro Nombre');
    assert.strictEqual(ev.declaradoPorCelular.timestamp, '2020-01-01T00:00:00.000Z');
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
