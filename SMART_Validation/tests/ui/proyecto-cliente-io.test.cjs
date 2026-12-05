// I3: exportar/importar proyecto (JSON del cliente, js/projects-manager.js). Node puro (vm).
// SV_FUENTE_PM = otra copia de projects-manager.js (para ver el "antes").
const path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_PM || path.resolve(__dirname, '..', '..', 'js', 'projects-manager.js');
const codigo = extraerDeArchivo(ARCH, ['_nombreArchivoProyecto', '_contarEvidenciasConImagen', '_marcarImagenesNoIncluidas', 'regenerateTestIds', 'exportProject', 'importProject']);

function entorno(opts) {
  opts = opts || {};
  const orden = [], descargas = [];
  const guardados = {};
  const ctx = {
    console, JSON, Promise, Date, Math, String, Array, Object, Error, RegExp, Blob,
    orden, descargas, guardados,
    getActiveId: () => opts.activo || null,
    saveCurrentToActive: async () => { orden.push('guardarVivo'); },
    dbGet: async (id) => { orden.push('dbGet'); return opts.entrada || null; },
    dbPut: async (e) => { guardados[e.id] = JSON.parse(JSON.stringify(e)); },
    computeStats: () => ({}),
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
    document: { createElement: () => ({ click() { descargas.push(this.download); }, remove() {} }), body: { appendChild() {} } },
    setTimeout: (f) => 0,
    AuditTrail: undefined,
  };
  ctx.global = ctx;
  ctx.VS = { Storage: { syncSnapshot: opts.syncSnapshot || (async () => ({ status: 200, data: { ok: true } })) }, Docs: opts.docs };
  ctx.global.VS = ctx.VS;
  vm.createContext(ctx); vm.runInContext(codigo, ctx);
  return ctx;
}
const snapConImagenes = () => ({ tests: [{ id: 't1', name: 'T', evidences: [
  { step: 1, uid: 'a', hasImage: true, isEmpty: false, description: 'Login' },
  { step: 2, uid: 'b', hasImage: false, isEmpty: true, description: 'Pendiente' }] }], packageDocs: [] });

let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };
(async () => {
  await caso('exportar el proyecto activo guarda primero lo vivo y recien despues lee la copia', async () => {
    const c = entorno({ activo: 'P1', entrada: { id: 'P1', name: 'Proyecto', snapshot: snapConImagenes() } });
    await c.exportProject('P1');
    assert.deepStrictEqual(Array.from(c.orden), ['guardarVivo', 'dbGet']);
  });
  await caso('importar: las evidencias cuya imagen no viaja NO quedan marcadas con imagen', async () => {
    const c = entorno();
    const e = await c.importProject({ type: 'drp-assurance-project', project: { name: 'X', snapshot: snapConImagenes() } });
    const ev = e.snapshot.tests[0].evidences[0];
    assert.strictEqual(!!ev.hasImage, false, 'sigue marcada con imagen');
    assert.strictEqual(ev.isEmpty, true);
    assert(/imagen no incluida/.test(ev.description), ev.description);
  });
  await caso('importar con el servidor caido: avisa que no se subio (no «importado» a secas)', async () => {
    const c = entorno({ syncSnapshot: async () => null });
    const e = await c.importProject({ type: 'drp-assurance-project', project: { name: 'X', snapshot: snapConImagenes() } });
    assert.strictEqual(e._resultadoImportacion.subido, false);
  });
  await caso('importar con el servidor bien: subido = true', async () => {
    const c = entorno();
    const e = await c.importProject({ type: 'drp-assurance-project', project: { name: 'X', snapshot: snapConImagenes() } });
    assert.strictEqual(e._resultadoImportacion.subido, true);
  });
  await caso('nombre de archivo: conserva las letras (sin acentos) y distingue proyectos de nombre parecido', async () => {
    const c = entorno();
    const a = c._nombreArchivoProyecto({ id: 'proj_1_abc123', name: 'Planilla de estabilización' });
    const b = c._nombreArchivoProyecto({ id: 'proj_2_xyz789', name: 'Planilla de estabilización' });
    assert(/estabilizacion/.test(a), a);
    assert.notStrictEqual(a, b);
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
