// I6: «Editar proyecto» se precarga con los datos VIVOS (no con la copia de disco, que con el navegador lleno esta vieja).
// SV_FUENTE_PROYECTOS_UI = otra copia de js/projects-ui.js (para ver el "antes"). Node puro (vm).
const path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_PROYECTOS_UI || path.resolve(__dirname, '..', '..', 'js', 'projects-ui.js');
const codigo = extraerDeArchivo(ARCH, ['openEditProject']);

function correr({ vivo, mem, disco }) {
  const campos = {};
  ['epName', 'epCliente', 'epSistemaCode', 'epSistemaName', 'epGampCat', 'epTipoSistema', 'epEmpresa', 'epProveedor', 'epVersion', 'epPartnerLogoFile', 'epPartnerLogoPreview', 'epPartnerLogoImg']
    .forEach((id) => { campos[id] = { value: '', style: {}, src: '' }; });
  const modal = { style: {} };
  const ctx = {
    console, JSON, Promise,
    document: { body: { dataset: {} }, getElementById: (id) => (id === 'modalEditProject' ? modal : campos[id] || null), querySelector: () => null },
    localStorage: { getItem: () => JSON.stringify(disco) },
    VS: { projects: { getActiveId: () => 'P1' } },
    _storage: () => ({ getCopiaMem: () => (mem ? JSON.stringify(mem) : null) }),
    _wirePartnerLogoInput() {}, _updatePartnerNamePreview() {}, _epPartnerLogoBase64: undefined, fetch: async () => ({ json: async () => ({}) }),
  };
  ctx.global = ctx;
  if (vivo) ctx.estadoVivoDelProyecto = () => vivo;
  vm.createContext(ctx); vm.runInContext(codigo, ctx);
  return ctx.openEditProject().then(() => campos);
}
let fallos = 0;
const caso = async (n, fn) => { try { await fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };
(async () => {
  await caso('usa el estado vivo, no la copia vieja de disco', async () => {
    const c = await correr({ vivo: { systemInfo: { cliente: 'CLIENTE-VIVO', nombreSistema: 'VIVO' } }, disco: { systemInfo: { cliente: 'CLIENTE-VIEJO', nombreSistema: 'VIEJO' } } });
    assert.strictEqual(c.epCliente.value, 'CLIENTE-VIVO'); assert.strictEqual(c.epSistemaName.value, 'VIVO');
  });
  await caso('sin estado vivo: copia en memoria antes que el disco', async () => {
    const c = await correr({ mem: { systemInfo: { cliente: 'MEM' } }, disco: { systemInfo: { cliente: 'DISCO' } } });
    assert.strictEqual(c.epCliente.value, 'MEM');
  });
  await caso('sin nada mas: el disco como ultimo recurso', async () => {
    const c = await correr({ disco: { systemInfo: { cliente: 'DISCO' } } });
    assert.strictEqual(c.epCliente.value, 'DISCO');
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
