// I6: «Editar proyecto» se precarga con los datos VIVOS (no con la copia de disco, que con el navegador lleno esta vieja).
// SV_FUENTE_PROYECTOS_UI = otra copia de js/projects-ui.js (para ver el "antes"). Node puro (vm).
const path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_PROYECTOS_UI || path.resolve(__dirname, '..', '..', 'js', 'projects-ui.js');
const codigo = extraerDeArchivo(ARCH, ['openEditProject']);

function correr({ vivo, mem, disco, proyectoServidor }) {
  const campos = {};
  ['epName', 'epCliente', 'epSistemaCode', 'epSistemaName', 'epGampCat', 'epTipoSistema', 'epEmpresa', 'epProveedor', 'epVersion', 'epPartnerLogoFile', 'epPartnerLogoPreview', 'epPartnerLogoImg', 'epMarcaBlanca', 'epMarcaBlancaNombre', 'epMarcaBlancaAviso', 'epPartnerLogoQuitar']
    .forEach((id) => { campos[id] = { value: '', style: {}, src: '' }; });
  // Campos nuevos del cuadro: descripcion del sistema (area + contador) y leyenda de categoria decidida.
  campos.epDescripcion = { value: '', disabled: false, dataset: {}, addEventListener() {}, focus() {} };
  campos.epDescripcionContador = { textContent: '', classList: { toggle() {} } };
  campos.epGampCatLeyenda = { textContent: '', hidden: false };
  const modal = { style: {} };
  const ctx = {
    console, JSON, Promise,
    document: { body: { dataset: {} }, getElementById: (id) => (id === 'modalEditProject' ? modal : campos[id] || null), querySelector: () => null },
    localStorage: { getItem: () => JSON.stringify(disco) },
    VS: { projects: { getActiveId: () => 'P1' } },
    _storage: () => ({ getCopiaMem: () => (mem ? JSON.stringify(mem) : null) }),
    // variables y ayudantes del cierre de projects-ui.js que openEditProject usa
    _epDescripcionInicial: '', _epDescripcionLeida: false, _epCategoriaDecidida: false,
    _fraseVaciaDescripcion() { return ''; }, enlazarContadorDescripcion() {}, actualizarContadorDescripcion() {},
    _aplicarCategoriaDecididaEnModal() {}, _wirePartnerLogoInput() {}, _updatePartnerNamePreview() {}, _aplicarMarcaBlancaEnModal() {}, _epMarcaBlancaInicial: null, _epPartnerLogoBase64: undefined, fetch: async () => ({ json: async () => (proyectoServidor ? { ok: true, project: proyectoServidor } : {}) }),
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
  await caso('precarga la marca blanca guardada en el servidor (casilla y nombre) sin tocar el logo', async () => {
    const c = await correr({ disco: { systemInfo: { cliente: 'DISCO' } }, proyectoServidor: { partner_logo: 'data:image/png;base64,AA', marca_blanca: true, marca_blanca_nombre: 'Laboratorio de Muestra' } });
    assert.strictEqual(c.epMarcaBlanca.checked, true); assert.strictEqual(c.epMarcaBlancaNombre.value, 'Laboratorio de Muestra');
    assert.strictEqual(c.epPartnerLogoImg.src, 'data:image/png;base64,AA');
  });
  await caso('sin marca blanca en el servidor: casilla apagada y nombre vacio', async () => {
    const c = await correr({ disco: { systemInfo: { cliente: 'DISCO' } }, proyectoServidor: { partner_logo: null } });
    assert.strictEqual(c.epMarcaBlanca.checked, false); assert.strictEqual(c.epMarcaBlancaNombre.value, '');
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
