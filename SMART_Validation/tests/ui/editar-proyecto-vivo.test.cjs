// I6: «Editar proyecto» se precarga con los datos VIVOS (no con la copia de disco, que con el navegador lleno esta vieja).
// SV_FUENTE_PROYECTOS_UI = otra copia de js/projects-ui.js (para ver el "antes"). Node puro (vm).
const path = require('path'), vm = require('vm'), assert = require('assert');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_PROYECTOS_UI || path.resolve(__dirname, '..', '..', 'js', 'projects-ui.js');
const codigo = extraerDeArchivo(ARCH, ['openEditProject', 'saveEditProject', 'closeEditProject', '_mostrarCategoriaAnteriorEnModal', '_quitarCategoriaAnteriorDelModal', '_aplicarCategoriaDecididaEnModal']);

// Desplegable de categoria de mentira: como el real, un value que no es opcion queda vacio.
function desplegableCategoria() {
  const mk = (value) => { const o = { value, textContent: '', attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, remove() { const i = sel.options.indexOf(o); if (i >= 0) sel.options.splice(i, 1); } }; return o; };
  const sel = {
    options: ['', 'GAMP 1', 'GAMP 3', 'GAMP 4', 'GAMP 5'].map(mk), _v: '', disabled: false, style: {},
    get value() { return this._v; },
    set value(v) { this._v = this.options.some((o) => o.value === v) ? v : ''; },
    appendChild(o) { this.options.push(o); }, querySelectorAll(q) { return q === 'option[data-valor-anterior]' ? this.options.filter((o) => 'data-valor-anterior' in o.attrs) : []; },
  };
  sel.crear = mk;
  return sel;
}

function correr({ vivo, mem, disco, proyectoServidor, categoriaPrevia, guardar }) {
  const campos = {};
  ['epName', 'epCliente', 'epSistemaCode', 'epSistemaName', 'epGampCat', 'epTipoSistema', 'epEmpresa', 'epProveedor', 'epVersion', 'epPartnerLogoFile', 'epPartnerLogoPreview', 'epPartnerLogoImg', 'epMarcaBlanca', 'epMarcaBlancaNombre', 'epMarcaBlancaAviso', 'epPartnerLogoQuitar']
    .forEach((id) => { campos[id] = { value: '', style: {}, src: '' }; });
  // Campos nuevos del cuadro: descripcion del sistema (area + contador) y leyenda de categoria decidida.
  campos.epDescripcion = { value: '', disabled: false, dataset: {}, addEventListener() {}, focus() {} };
  campos.epDescripcionContador = { textContent: '', classList: { toggle() {} } };
  campos.epGampCat = desplegableCategoria();
  if (categoriaPrevia) campos.epGampCat.appendChild(Object.assign(campos.epGampCat.crear('Vieja'), { attrs: { 'data-valor-anterior': '1' } }));   // sobrante de una apertura anterior
  campos.epGampCatLeyenda = { textContent: '', hidden: false };
  const modal = { style: {} };
  const ctx = {
    console, JSON, Promise,
    document: { createElement: () => campos.epGampCat.crear(''), body: { dataset: {} }, getElementById: (id) => (id === 'modalEditProject' ? modal : campos[id] || null), querySelector: () => null },
    localStorage: { getItem: () => JSON.stringify(disco), setItem: (k, v) => { campos._escrito = JSON.parse(v); } },   // lo que el guardado escribe, para mirarlo
    VS: { projects: { getActiveId: () => 'P1', saveCurrentToActive: async () => {}, get: async () => null } },
    contarDescripcion: (t) => String(t).length, DESCRIPCION_MAX: 8000, showNotification() {}, setTimeout() {}, closeEditProject: undefined,
    _storage: () => ({ getCopiaMem: () => (mem ? JSON.stringify(mem) : null) }),
    // variables y ayudantes del cierre de projects-ui.js que openEditProject usa
    _epDescripcionInicial: '', _epDescripcionLeida: false, _epCategoriaDecidida: false,
    _fraseVaciaDescripcion() { return ''; }, enlazarContadorDescripcion() {}, actualizarContadorDescripcion() {},
    _wirePartnerLogoInput() {}, _updatePartnerNamePreview() {}, _aplicarMarcaBlancaEnModal() {}, _epMarcaBlancaInicial: null, _epPartnerLogoBase64: undefined, fetch: async () => ({ json: async () => (proyectoServidor ? { ok: true, project: proyectoServidor } : {}) }),
  };
  ctx.global = ctx;
  if (vivo) ctx.estadoVivoDelProyecto = () => vivo;
  vm.createContext(ctx); vm.runInContext(codigo, ctx);
  return ctx.openEditProject().then(async () => { if (guardar) await ctx.saveEditProject(); campos._ctx = ctx; return campos; });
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
  await caso('categoria heredada que no es opcion: queda como opcion «(valor anterior)», elegida', async () => {
    const c = await correr({ disco: { systemInfo: { categoriaGamp: ' Cat. 4 configurado ' } } });
    assert.strictEqual(c.epGampCat.value, 'Cat. 4 configurado');   // el guardado la conserva: lee este mismo value
    const op = c.epGampCat.options.filter((o) => 'data-valor-anterior' in o.attrs);
    assert.strictEqual(op.length, 1); assert.strictEqual(op[0].textContent, 'Cat. 4 configurado (valor anterior)');
  });
  await caso('categoria que si es opcion: no se agrega nada; y se limpia el sobrante de una apertura anterior', async () => {
    const c = await correr({ disco: { systemInfo: { categoriaGamp: 'GAMP 4' } }, categoriaPrevia: true });
    assert.strictEqual(c.epGampCat.value, 'GAMP 4'); assert.strictEqual(c.epGampCat.options.length, 5);
  });
  await caso('sin categoria guardada: el desplegable queda vacio y sin opcion extra', async () => {
    const c = await correr({ disco: { systemInfo: {} } });
    assert.strictEqual(c.epGampCat.value, ''); assert.strictEqual(c.epGampCat.options.length, 5);
  });
  await caso('categoria de texto libre con decision del agente: sin «(valor anterior)», bloqueada con su leyenda y el guardado no la escribe', async () => {
    const LIBRE = 'Cat. 4 configurado';
    const c = await correr({ disco: { systemInfo: { categoriaGamp: LIBRE, cliente: 'DISCO' } }, guardar: true,
      proyectoServidor: { gamp_origen: 'agente', gamp_category: LIBRE, gamp_decidida_en: '2026-12-01T10:00:00Z' } });
    assert.strictEqual(c.epGampCat.options.filter((o) => 'data-valor-anterior' in o.attrs).length, 0);   // sin «(valor anterior)»
    assert.strictEqual(c.epGampCat.options.length, 5);
    assert.strictEqual(c.epGampCat.disabled, true);
    assert.strictEqual(c.epGampCatLeyenda.hidden, false);
    assert.strictEqual(c.epGampCatLeyenda.textContent, 'Categoría registrada en el servidor: ' + LIBRE);
    assert.strictEqual(c._ctx._epCategoriaDecidida, true);
    assert.ok(c._escrito, 'el guardado escribio la copia local');
    assert.strictEqual(c._escrito.systemInfo.categoriaGamp, LIBRE);   // el desplegable estaba vacio: si se escribiera, quedaria ''
    assert.strictEqual(c._escrito.systemInfo.cliente, 'DISCO');       // el resto de los campos si se guarda
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
