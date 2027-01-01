// Prueba de ui/ficha-logica.js (Node puro, modulo ES sin DOM). El catalogo sale del servidor: ficha/esquema.py.
const path = require('path');
const fs = require('fs');
const assert = require('assert');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

(async () => {
  const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'ficha-logica.js'), 'utf8');
  const L = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  const cat = JSON.parse(execFileSync(A.PY, ['-c', 'import json, ficha.esquema as e; print(json.dumps(e.catalogo()))'],
    { cwd: A.SRV, env: { ...process.env, SV_SIN_DOTENV: '1' } }).toString('utf8'));
  let fallos = 0;
  const caso = (nombre, real, esperado) => {
    try { assert.deepStrictEqual(real, esperado); console.log('OK   ' + nombre); }
    catch (e) { console.log('FALLA ' + nombre + ': ' + JSON.stringify(real) + ' != ' + JSON.stringify(esperado)); fallos++; }
  };

  // Listas cerradas del catalogo (campos y columnas de tablas): cada una con grupo y con etiqueta para todos sus valores.
  const cerradas = [];
  for (const [clave, spec] of Object.entries(cat.campos)) if (spec.tipo === 'lista') cerradas.push([clave, spec.valores]);
  for (const [lista, cols] of Object.entries(cat.listas)) for (const [col, spec] of Object.entries(cols)) if (spec.tipo === 'lista') cerradas.push([lista + '.' + col, spec.valores]);
  const faltantesDeValores = () => {
    const f = [];
    for (const [clave, valores] of cerradas) {
      const grupo = L.GRUPO_DE_CLAVE[clave];
      if (!grupo || !L.ETIQUETAS_VALOR[grupo]) { f.push(clave + ': sin grupo'); continue; }
      for (const v of valores) if (typeof L.ETIQUETAS_VALOR[grupo][v] !== 'string' || !L.ETIQUETAS_VALOR[grupo][v]) f.push(clave + '=' + v);
    }
    return f;
  };
  caso('hay etiqueta para cada clave del catálogo del servidor', Object.keys(cat.campos).filter((k) => !(k in L.ETIQUETAS_CAMPO)), []);
  caso('no sobran etiquetas de campo que el servidor no conoce', Object.keys(L.ETIQUETAS_CAMPO).filter((k) => !(k in cat.campos)), []);
  caso('hay etiqueta de columna para cada columna de las listas', Object.entries(cat.listas).flatMap(([l, cols]) => Object.keys(cols).filter((c) => !(L.ETIQUETAS_COLUMNA[l] && c in L.ETIQUETAS_COLUMNA[l])).map((c) => l + '.' + c)), []);
  caso('hay etiqueta de valor para cada lista cerrada', faltantesDeValores(), []);
  caso('hay etiqueta para cada estado del servidor', cat.estados.filter((e) => typeof L.etiquetaEstado(e) !== 'string' || L.etiquetaEstado(e) === 'Sin dato'), []);
  caso('las áreas con etiqueta son 1 a 15 en orden', Object.values(L.ETIQUETAS_AREA).map((t) => t.split(' ')[0]), Array.from({ length: 15 }, (_, i) => String(i + 1)));
  caso('cada área de campos del catálogo y la de componentes tienen título', [...cat.areas, 'componentes'].filter((a) => !L.ETIQUETAS_AREA[a]), []);

  caso('valor nulo se muestra Pendiente', L.textoValor('instalacion.planta', null), 'Pendiente');
  caso('texto vacío se muestra Pendiente', L.textoValor('instalacion.planta', ''), 'Pendiente');
  caso('lista cerrada con su etiqueta', L.textoValor('instalacion.alojamiento', 'nube_proveedor'), 'Nube del proveedor');
  caso('lista cerrada sí/no', L.textoValor('ia.decide_gxp', 'no_se'), 'No se sabe');
  caso('valor fuera de la lista se muestra tal cual, como texto', L.textoValor('instalacion.alojamiento', 'raro'), 'raro');
  caso('fecha dd/mm/aaaa', L.textoValor('proveedor.evaluacion_fecha', '2026-12-10'), '10/12/2026');
  caso('fecha de la tabla de documentos del cliente', L.textoValor('documentos_cliente.fecha', '2026-01-02'), '02/01/2026');
  caso('número se muestra como texto', L.textoValor('roles_usuarios.cantidad', 12), '12');
  caso('texto con marcado se queda como texto', L.textoValor('instalacion.planta', '<img src=x onerror=alert(1)>'), '<img src=x onerror=alert(1)>');
  caso('el estado de la ficha tiene etiqueta', L.textoValor('mantenimiento.estado_validado', 'en_validacion'), 'En validación');

  caso('origen editado con autor y fecha', L.textoOrigen({ tipo: 'editado', ref: null, por: 'M. Ríos', en: 1761134400 }), 'Editado por M. Ríos el 22/10/2025');
  caso('origen editado con autor y sin fecha', L.textoOrigen({ tipo: 'editado', ref: null, por: 'M. Ríos', en: null }), 'Editado por M. Ríos');
  caso('origen editado sin persona ni referencia: Administración', L.textoOrigen({ tipo: 'editado', ref: null, por: null, en: 1 }), 'Administración');
  caso('origen editado sin persona y con referencia: la referencia', L.textoOrigen({ tipo: 'editado', ref: 'Decidida por M. Ríos el 2026-11-02', por: null, en: null }), 'Decidida por M. Ríos el 2026-11-02');
  caso('origen prueba', L.textoOrigen({ tipo: 'prueba', ref: 'TC-OQ-021', por: null, en: null }), 'Prueba: TC-OQ-021');
  caso('origen documento', L.textoOrigen({ tipo: 'documento', ref: 'Manual, p. 7', por: null, en: null }), 'Documento: Manual, p. 7');
  caso('origen declarado sin persona', L.textoOrigen({ tipo: 'declarado', ref: 'Cliente', por: null, en: null }), 'Declarado: Cliente');
  caso('origen declarado por una persona (carga o elección): suma quién', L.textoOrigen({ tipo: 'declarado', ref: 'Cliente', por: 'M. Ríos', en: 1761134400 }), 'Declarado: Cliente · por M. Ríos el 22/10/2025');
  caso('origen pendiente', L.textoOrigen({ tipo: 'pendiente', ref: null, por: null, en: null }), 'Pendiente');
  caso('origen nulo', L.textoOrigen(null), 'Pendiente');
  caso('origen de tipo desconocido', L.textoOrigen({ tipo: 'inventado', ref: 'x' }), 'Pendiente');

  caso('tono: con fuente', ['prueba', 'documento', 'declarado'].map((t) => L.tonoOrigen({ tipo: t, ref: 'x' })), ['ok', 'ok', 'ok']);
  caso('tono: editado', L.tonoOrigen({ tipo: 'editado', ref: null, por: 'x' }), 'atencion');
  caso('tono: pendiente y nulo', [L.tonoOrigen({ tipo: 'pendiente' }), L.tonoOrigen(null)], ['pendiente', 'pendiente']);

  caso('resumen de origen', L.resumenOrigen({ origen: { con_fuente: 41, total: 46 } }), '41 de 46 datos con fuente');
  caso('resumen de origen sin datos', L.resumenOrigen(null), '0 de 0 datos con fuente');

  caso('avisos conocidos en castellano, sin repetir y sin códigos', L.textosDeAvisos(['sin_firmas', 'varios_vsr', 'sin_firmas', 'varios_hlra', 'varios_urs', 'vsr_ya_no_sellado']).length, 5);
  caso('aviso de Firmas caído', L.textosDeAvisos(['sin_firmas'])[0].startsWith('Sin conexión con Omega'), true);
  caso('un aviso desconocido no se muestra', L.textosDeAvisos(['__proto__', 'constructor', 'raro', 5, null]), []);
  caso('los avisos no traen guiones bajos', L.textosDeAvisos(['sin_firmas', 'varios_vsr', 'varios_hlra', 'varios_urs', 'vsr_ya_no_sellado']).some((t) => /_/.test(t)), false);

  // agruparPorArea: sin mantenimiento (se dibuja aparte), en orden, con etiquetas y origen.
  const ficha = {
    areas: {
      identificacion: { nombre_sistema: { valor: 'LIMS Aurora', origen: { tipo: 'declarado', ref: 'Alta del proyecto' } }, categoria_gamp: { valor: '4', origen: { tipo: 'editado', ref: 'Clasificación GAMP', por: null } } },
      instalacion: { planta: { valor: null, origen: { tipo: 'pendiente', ref: null, por: null, en: null } } },
      mantenimiento: { estado_validado: { valor: 'en_validacion', origen: { tipo: 'documento', ref: 'Estado del ciclo' } } },
      ia: { incluye_ia: { valor: 'si', origen: { tipo: 'documento', ref: 'Manual, p. 48' } } },
      area_inventada: { x: { valor: 'a', origen: null } },
      proveedor: { campo_inventado: { valor: 'a', origen: null } }
    },
    listas: { roles_usuarios: [{ id: 'r1', datos: { rol: 'Analista', cantidad: null }, origen: { tipo: 'documento', ref: 'URS-1' } }, null] }
  };
  const g = L.agruparPorArea(ficha);
  caso('agruparPorArea: áreas en orden y sin mantenimiento ni áreas ajenas', g.map((x) => x.area), ['identificacion', 'instalacion', 'ia']);
  caso('agruparPorArea: título del área', g[0].titulo, '1 Identificación');
  caso('agruparPorArea: fila con etiqueta, valor y origen', g[0].filas[1], { clave: 'identificacion.categoria_gamp', etiqueta: 'Categoría GAMP', valor: '4', origen: { tipo: 'editado', ref: 'Clasificación GAMP', por: null } });
  caso('agruparPorArea: valor pendiente queda en null', g[1].filas[0].valor, null);
  caso('agruparPorArea con entrada rota devuelve vacío', [L.agruparPorArea(null), L.agruparPorArea({}), L.agruparPorArea({ areas: 5 })], [[], [], []]);
  const filas = L.filasDeLista(ficha, 'roles_usuarios');
  caso('filasDeLista: una fila por objeto válido, con celdas en el orden de las columnas', filas.map((f) => f.celdas.map((c) => c.texto)), [['Analista', 'Pendiente']]);
  caso('filasDeLista de una lista inexistente', L.filasDeLista(ficha, 'procesos'), []);

  caso('nombre del autor con nombre', L.nombreAutor('adm', { adm: 'Lucía Ríos' }), 'Lucía Ríos (adm)');
  caso('nombre del autor sin nombre cae al usuario', [L.nombreAutor('adm', {}), L.nombreAutor('adm', null), L.nombreAutor('adm', { adm: '  ' }), L.nombreAutor('adm', { adm: 'adm' }), L.nombreAutor('', {})], ['adm', 'adm', 'adm', 'adm', null]);
  caso('un usuario llamado como una propiedad del objeto no inventa nombre', L.nombreAutor('constructor', {}), 'constructor');
  caso('el origen editado muestra nombre y usuario', L.textoOrigen({ tipo: 'editado', ref: null, por: 'adm', en: 1790000000 }, { adm: 'Lucía Ríos' }).startsWith('Editado por Lucía Ríos (adm)'), true);
  caso('conflicto de un escalar', L.textoDeConflicto('instalacion.alojamiento', 'hibrido'), 'Híbrido');
  caso('conflicto de una lista', L.textoDeConflicto('lista:roles_usuarios', [{ rol: 'Analista' }, { rol: 'Gerente' }]), 'Analista, Gerente');
  caso('etiqueta de un conflicto de lista', L.etiquetaDeConflicto('lista:roles_usuarios'), 'Usuarios por rol');
  caso('etiquetas de Firmas', [L.etiquetaFirma('aprobado'), L.etiquetaFirma('raro')], ['Aprobado', 'Sin dato de Omega']);
  caso('fecha de sellado', [L.fechaSellado('2026-12-02T15:04:05+00:00').length, L.fechaSellado(null), L.fechaSellado('basura')], [10, '—', '—']);
  caso('resumen de pruebas sin pruebas', L.textoResumenPruebas({ total: 0 }), 'Todavía no hay pruebas cargadas en este proyecto.');
  caso('resumen de pruebas', L.textoResumenPruebas({ total: 5, ejecutadas: 4, pasan: 2, no_pasan: 1, con_observaciones: 1, finalizadas: 2 }),
    '4 de 5 pruebas ejecutadas: 2 pasan, 1 no pasan, 1 con observaciones. Finalizadas: 2.');


  // ===== Edicion =====
  const dato = (valor) => ({ valor, origen: { tipo: valor === null ? 'pendiente' : 'editado', ref: null, por: null, en: null } });
  const fichaBase = (extra) => {
    const areas = {};
    for (const clave of Object.keys(cat.campos)) { const [a, k] = clave.split('.'); (areas[a] = areas[a] || {})[k] = dato(null); }
    const f = { esquema: 1, areas, listas: { roles_usuarios: [], procesos: [], interfaces: [], documentos_cliente: [] }, descartes: {} };
    for (const [clave, v] of Object.entries(extra || {})) { const [a, k] = clave.split('.'); f.areas[a][k] = dato(v); }
    return f;
  };
  const M = (extra, listas) => { const m = L.modeloDeFicha(fichaBase(extra), cat); if (listas) Object.assign(m.listas, listas); return m; };
  const con = (m, cambios) => { const c = L.copiarModelo(m); Object.assign(c.campos, cambios.campos || {}); Object.assign(c.listas, cambios.listas || {}); if (cambios.fuentes) c.fuentes = cambios.fuentes; return c; };
  const orig = M();
  caso('el modelo solo trae campos editables', ['identificacion.categoria_gamp', 'mantenimiento.estado_validado'].map((k) => k in orig.campos), [false, false]);
  caso('sin cambios, cambios vacíos', L.hayCambios(L.armarCambios(orig, L.copiarModelo(orig), cat)), false);
  caso('un campo cambiado', L.armarCambios(orig, con(orig, { campos: { 'instalacion.planta': 'Pilar' } }), cat).campos, { 'instalacion.planta': { valor: 'Pilar' } });
  caso('espacios en los bordes no son cambio', L.hayCambios(L.armarCambios(M({ 'instalacion.planta': 'Pilar' }), con(M({ 'instalacion.planta': 'Pilar' }), { campos: { 'instalacion.planta': '  Pilar ' } }), cat)), false);
  caso('vaciar es null', L.armarCambios(M({ 'instalacion.planta': 'Pilar' }), con(M({ 'instalacion.planta': 'Pilar' }), { campos: { 'instalacion.planta': '' } }), cat).campos['instalacion.planta'].valor, null);
  caso('nunca manda origen', JSON.stringify(L.armarCambios(orig, con(orig, { campos: { 'instalacion.planta': 'Pilar' } }), cat)).includes('origen'), false);
  caso('fuente completa viaja con el valor', L.armarCambios(orig, con(orig, { campos: { 'instalacion.planta': 'Pilar' }, fuentes: { 'instalacion.planta': { tipo: 'documento', ref: ' Manual, p. 3 ' } } }), cat).campos,
    { 'instalacion.planta': { valor: 'Pilar', fuente: { tipo: 'documento', ref: 'Manual, p. 3' } } });
  caso('fuente sin referencia no viaja y se detecta', [L.armarCambios(orig, con(orig, { fuentes: { 'instalacion.planta': { tipo: 'prueba', ref: '' } } }), cat).campos, Object.keys(L.erroresLocales(con(orig, { fuentes: { 'instalacion.planta': { tipo: 'prueba', ref: '' } } })))],
    [{}, ['instalacion.planta']]);
  const conProcesos = M({}, { procesos: [{ id: 'r0000aaaa', datos: { nombre: 'Carga', gxp: 'si', criticidad: '', decision: '', justificacion: '' } }] });
  const procesoNuevo = con(conProcesos, { listas: { procesos: [...conProcesos.listas.procesos, { id: null, datos: { nombre: 'Informes', gxp: '', criticidad: '', decision: '', justificacion: '' } }] } });
  caso('lista cambiada se manda entera con ids', L.armarCambios(conProcesos, procesoNuevo, cat).listas.procesos.map((f) => f.id), ['r0000aaaa', null]);
  caso('lista sin cambios no se manda', Object.keys(L.armarCambios(conProcesos, L.copiarModelo(conProcesos), cat).listas), []);
  caso('una fila vacía nueva no cuenta', Object.keys(L.armarCambios(conProcesos, con(conProcesos, { listas: { procesos: [...conProcesos.listas.procesos, L.filaVacia('procesos', cat)] } }), cat).listas), []);
  caso('quitar una fila manda la lista sin ella', L.armarCambios(conProcesos, con(conProcesos, { listas: { procesos: [] } }), cat).listas, { procesos: [] });
  caso('cantidad de usuarios viaja como entero', L.armarCambios(orig, con(orig, { listas: { roles_usuarios: [{ id: null, datos: { rol: 'Analista', cantidad: '12' } }] } }), cat).listas.roles_usuarios[0].datos, { rol: 'Analista', cantidad: 12 });
  caso('motivo válido', [L.motivoValido('corto'), L.motivoValido('x'.repeat(9)), L.motivoValido('x'.repeat(10)), L.motivoValido('x'.repeat(500)), L.motivoValido('x'.repeat(501)), L.motivoValido('   x   ')], [false, false, true, true, false, false]);
  const base = M({ 'instalacion.planta': 'Norte', 'instalacion.area': 'QA' });
  const mia = con(base, { campos: { 'instalacion.planta': 'Pilar', 'ia.detalle': 'texto mío' } });
  const delOtro = M({ 'instalacion.planta': 'Sur', 'instalacion.area': 'QA' });
  const rb = L.rebasar(mia, base, delOtro, cat);
  caso('rebasar conserva lo tecleado y marca lo que cambió el otro', rb.tocadosPorOtro, ['instalacion.planta']);
  caso('rebasar conserva el texto de la persona', [rb.editado.campos['instalacion.planta'], rb.editado.campos['ia.detalle']], ['Pilar', 'texto mío']);
  caso('rebasar no marca lo que solo toqué yo', rb.tocadosPorOtro.includes('ia.detalle'), false);
  const otroArea = M({ 'instalacion.planta': 'Norte', 'instalacion.area': 'Calidad' });
  caso('rebasar toma del servidor lo que la persona no tocó', L.rebasar(mia, base, otroArea, cat).editado.campos['instalacion.area'], 'Calidad');
  caso('rebasar no marca si ambos pusieron lo mismo', L.rebasar(mia, base, M({ 'instalacion.planta': 'Pilar', 'instalacion.area': 'QA' }), cat).tocadosPorOtro, []);
  const listaBase = M({}, { procesos: [{ id: 'r0000aaaa', datos: { nombre: 'Carga', gxp: '', criticidad: '', decision: '', justificacion: '' } }] });
  const listaMia = con(listaBase, { listas: { procesos: [{ id: 'r0000aaaa', datos: { nombre: 'Carga y cálculo', gxp: '', criticidad: '', decision: '', justificacion: '' } }] } });
  const rbl = L.rebasar(listaMia, listaBase, M({}, { procesos: [] }), cat);
  caso('rebasar: la fila editada que el otro sacó pasa a fila nueva y la lista se marca', [rbl.editado.listas.procesos.map((f) => f.id), rbl.tocadosPorOtro], [[null], ['lista:procesos']]);
  const e1 = con(base, { campos: { 'instalacion.planta': 'Pilar' }, fuentes: { 'instalacion.planta': { tipo: 'prueba', ref: 'TC-OQ-001' } } });
  caso('descartar el cambio de una clave que pasa a conflicto', [L.descartarCambioDe(e1, base, 'instalacion.planta'), e1.campos['instalacion.planta'], 'instalacion.planta' in e1.fuentes, L.hayCambios(L.armarCambios(base, e1, cat))], [true, 'Norte', false, false]);
  caso('descartar sin nada tipeado devuelve false', L.descartarCambioDe(L.copiarModelo(base), base, 'instalacion.planta'), false);
  const eL = con(conProcesos, { listas: { procesos: [{ id: 'r0000aaaa', datos: { nombre: 'Otro', gxp: '', criticidad: '', decision: '', justificacion: '' } }] } });
  caso('descartar una lista tipeada la vuelve al original', [L.descartarCambioDe(eL, conProcesos, 'lista:procesos'), Object.keys(L.armarCambios(conProcesos, eL, cat).listas)], [true, []]);
  const cs = (clave) => ({ clave });
  caso('resoluciones que ya no son conflicto se descartan', L.resolucionesVigentes({ 'instalacion.planta': 'mantener', 'lista:roles_usuarios': 'usar_propuesta' }, [cs('lista:roles_usuarios')]), { 'lista:roles_usuarios': 'usar_propuesta' });
  caso('opciones en el orden del servidor, con etiqueta', L.opcionesDe('instalacion.alojamiento', cat).map((o) => o.valor), cat.campos['instalacion.alojamiento'].valores);
  caso('opciones de una columna de lista', L.opcionesDe('procesos.gxp', cat), [{ valor: 'si', etiqueta: 'Sí' }, { valor: 'no', etiqueta: 'No' }]);
  caso('tipos de control', ['instalacion.planta', 'ia.detalle', 'proveedor.evaluacion_fecha', 'instalacion.alojamiento', 'roles_usuarios.cantidad'].map((c) => L.tipoDeControl(c, cat)), ['texto', 'multilinea', 'fecha', 'lista', 'entero']);
  caso('cuerpo de guardado sin motivo en el alta', Object.keys(L.cuerpoDeGuardado({ rev: 0, motivo: null, cambios: { campos: {}, listas: {} }, resoluciones: {}, propuestaHash: 'h' })).sort(), ['base_rev', 'cambios', 'propuesta_hash', 'resoluciones']);
  caso('cuerpo de guardado con motivo recortado', L.cuerpoDeGuardado({ rev: 3, motivo: '  Dato confirmado.  ', cambios: { campos: {}, listas: {} }, resoluciones: {}, propuestaHash: 'h' }).motivo, 'Dato confirmado.');

  // Componentes: el codigo lo pone el servidor; la pantalla lo muestra y nunca lo manda.
  const conComp = { areas: {}, listas: { componentes: [{ id: 'r0000cccc', datos: { codigo: 'COMP-SW-01', categoria: 'software', nombre: 'A' } }] } };
  const mComp = L.modeloDeFicha(conComp, cat);
  caso('el modelo guarda el código aparte de los datos', [mComp.listas.componentes[0].codigo, 'codigo' in mComp.listas.componentes[0].datos], ['COMP-SW-01', false]);
  caso('el código no es una columna que se mande', [L.columnasDe('componentes', cat).includes('codigo'), 'codigo' in L.filaVacia('componentes', cat).datos], [false, false]);
  const editComp = L.copiarModelo(mComp); editComp.listas.componentes[0].datos.version = '2';
  caso('al guardar componentes no viaja el código', JSON.stringify(L.armarCambios(mComp, editComp, cat).listas.componentes).includes('COMP-SW'), false);
  caso('una fila borrada por otro vuelve como nueva y sin código', L.rebasar(editComp, mComp, L.modeloDeFicha({ areas: {}, listas: {} }, cat), cat).editado.listas.componentes.map((f) => [f.id, f.codigo]), [[null, undefined]]);
  caso('el código se muestra en la tabla', L.filasDeLista(conComp, 'componentes')[0].celdas[0], { clave: 'codigo', texto: 'COMP-SW-01' });
  caso('entero de un campo viaja como número', L.armarCambios(orig, con(orig, { campos: { 'acceso.bloqueo_intentos': '5' } }), cat).campos['acceso.bloqueo_intentos'], { valor: 5 });
  caso('fecha de restauración dd/mm/aaaa', L.textoValor('respaldo.restauracion_fecha', '2026-12-10'), '10/12/2026');

  // Alta ampliada: una sola implementacion para el dialogo nativo y el asistente clasico.
  const FA = { tipo: 'declarado', ref: 'Alta del proyecto' };
  caso('alta: sin ningún dato no hay nada que mandar', [L.armarFichaDeAlta({}), L.armarFichaDeAlta(null), L.armarFichaDeAlta({ planta: '   ', ia_incluye: '' })], [null, null, null]);
  caso('alta: solo la planta, con fuente declarada y sin origen', L.armarFichaDeAlta({ planta: 'Pilar', ia_incluye: '' }),
    { base_rev: 0, motivo: 'Alta del proyecto', cambios: { campos: { 'instalacion.planta': { valor: 'Pilar', fuente: FA } } } });
  caso('alta: recorta espacios y mapea todas las claves',
    Object.entries(L.armarFichaDeAlta({ planta: ' P ', area: ' A ', proveedor: ' Pr ', alojamiento: 'nube_proveedor', dueno_proceso: ' DP ', dueno_sistema: ' DS ',
      version: ' 2.1 ', ia_incluye: 'si', ia_decide: 'no', ia_cambia: 'no_se', ia_desactivable: 'si' }).cambios.campos).map(([k, v]) => k + '=' + v.valor),
    ['instalacion.planta=P', 'instalacion.area=A', 'proveedor.razon_social=Pr', 'instalacion.alojamiento=nube_proveedor', 'responsables.dueno_proceso=DP',
      'responsables.dueno_sistema=DS', 'identificacion.version_sistema=2.1', 'ia.incluye_ia=si', 'ia.decide_gxp=no', 'ia.cambia_con_uso=no_se', 'ia.desactivable=si']);
  caso('alta: cada clave generada existe en el catálogo del servidor y es editable',
    Object.keys(L.armarFichaDeAlta({ planta: 'a', area: 'a', proveedor: 'a', alojamiento: 'local', dueno_proceso: 'a', dueno_sistema: 'a', version: 'a', ia_incluye: 'si', ia_decide: 'si', ia_cambia: 'si', ia_desactivable: 'si' }).cambios.campos)
      .filter((k) => !cat.campos[k] || !cat.campos[k].editable), []);
  caso('alta: claves desconocidas y un origen que venga en los valores se ignoran',
    JSON.stringify(L.armarFichaDeAlta({ planta: 'Pilar', origen: { tipo: 'documento' }, por: 'x', otra: 'y' })).includes('documento'), false);
  caso('alta: las opciones de las preguntas de IA y del alojamiento coinciden con las etiquetas', [L.OPCIONES_ALTA.alojamiento.map((o) => o.valor), L.OPCIONES_ALTA.si_no.map((o) => o.valor)],
    [cat.campos['instalacion.alojamiento'].valores, cat.campos['ia.incluye_ia'].valores]);

  if (fallos) { console.log(fallos + ' caso(s) con fallas'); process.exit(1); }
  console.log('TODO OK');
})().catch((e) => { console.log('FALLA ' + e.stack); process.exit(1); });
