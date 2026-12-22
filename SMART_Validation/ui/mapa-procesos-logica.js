// Textos y reglas de presentacion de la lista de procesos del mapa. Modulo puro (sin DOM): solo ayuda; el servidor decide.
// Ningun texto interpola datos del servidor: las funciones devuelven strings fijos o numeros ya contados, y el DOM los pone con textContent.

export const ETIQUETA_ESTADO_MAPA = {
  sin_mapa: 'Sin mapa',
  en_conversacion: 'En conversación',
  listo_para_cerrar: 'Listo para cerrar',
  cerrado: 'Cerrado'
};

export const NOMBRE_MAX = 80;
export const MASIVAS_MAX = 60;
const RE_CODIGO = /^PR[1-9][0-9]{0,2}$/;
const RE_AREA = /^AR[1-9][0-9]{0,2}$/;

const AVISOS = {
  proceso_sin_mapa_confirmado: (n) => (n === 1 ? '1 proceso todavía no tiene el mapa cerrado.' : n + ' procesos todavía no tienen el mapa cerrado.'),
  nombre_provisorio: (n) => (n === 1 ? '1 proceso tiene un nombre provisorio: renombralo.' : n + ' procesos tienen un nombre provisorio: renombralos.'),
  redactores_usan_solo_pr1: () => 'Por ahora los documentos usan solo el proceso PR1.',
  funcion_sin_proceso: (n) => (n === 1 ? '1 función en uso no está en ningún proceso.' : n + ' funciones en uso no están en ningún proceso.'),
  proceso_sin_funciones: (n) => (n === 1 ? '1 proceso no tiene funciones asignadas (se puede mapear igual).' : n + ' procesos no tienen funciones asignadas (se pueden mapear igual).'),
  funcion_huerfana: (n) => (n === 1 ? '1 función asignada ya no figura entre las que se usan en el manual.' : n + ' funciones asignadas ya no figuran entre las que se usan en el manual.')
};

export function textoAviso(a) {
  const f = a && typeof a.codigo === 'string' && Object.prototype.hasOwnProperty.call(AVISOS, a.codigo) ? AVISOS[a.codigo] : null;
  if (!f) return 'Hay algo para revisar en la lista de procesos.';
  const lista = Array.isArray(a.ids) ? a.ids : Array.isArray(a.procesos) ? a.procesos : [];
  return f(lista.length);
}

export function resumenLista(r) {
  const res = (r && r.resumen) || {};
  const cerrados = Number(res.cerrados) || 0;
  const activos = Number(res.activos) || 0;
  return cerrados + ' de ' + activos + (activos === 1 ? ' proceso' : ' procesos') + ' con mapa cerrado';
}

// Misma regla que el servidor: 1 a 80 caracteres, sin caracteres de control ni de formato. Es solo una ayuda: decide el servidor.
export function validarNombre(t) {
  if (typeof t !== 'string') return { ok: false, motivo: 'Escribí un nombre.' };
  if (/[\p{C}]/u.test(t.replace(/[\n\t]/g, ' '))) return { ok: false, motivo: 'El nombre no puede llevar caracteres de control.' };
  const v = t.normalize('NFKC').split(/\s+/).filter(Boolean).join(' ');
  if (!v) return { ok: false, motivo: 'Escribí un nombre.' };
  if (v.length > NOMBRE_MAX) return { ok: false, motivo: 'El nombre puede tener hasta ' + NOMBRE_MAX + ' caracteres.' };
  return { ok: true, valor: v };
}

const ERRORES = {
  conflicto_lista: 'La lista de procesos cambió desde que la abriste. Se muestra la versión actual; revisá y volvé a intentar.',
  nombre_invalido: 'El nombre debe tener entre 1 y 80 caracteres y no puede llevar caracteres de control.',
  nombre_repetido: 'Ya hay otro proceso con ese nombre.',
  limite_procesos: 'Se alcanzó el máximo de procesos activos del proyecto. Archivá o marcá como fuera de alcance alguno para agregar más.',
  limite_areas: 'Se alcanzó el máximo de áreas del proyecto.',
  area_inexistente: 'Esa área ya no existe.',
  area_repetida: 'Ya hay otra área con ese nombre.',
  turno_en_curso: 'Mapi está procesando una respuesta de ese proceso. Esperá a que termine.',
  proyecto_cerrado: 'El proyecto está cerrado: la lista se puede ver, pero ya no se modifica.',
  proceso_archivado: 'Ese proceso está archivado.',
  proceso_fuera_alcance: 'Ese proceso está fuera del alcance de la validación.',
  proceso_inexistente: 'Ese proceso no existe.',
  proceso_requerido: 'Este proyecto tiene varios procesos: elegí uno.',
  procesos_no_habilitados: 'Los procesos del proyecto no están habilitados en este servidor.',
  ya_activo: 'Ese proceso ya está activo.',
  orden_invalido: 'El orden no incluye exactamente los procesos vigentes.',
  operacion_invalida: 'El pedido no tiene el formato esperado.',
  funcion_inexistente: 'Esa función ya no figura entre las que se usan en el manual.',
  limite_funciones: 'Se alcanzó el máximo de funciones de un proceso.',
  funcion_en_uso_en_paso: 'Un paso de este proceso todavía usa esa función. Desvinculala primero en el mapa.',
  proceso_no_activo: 'Ese proceso todavía no está activo.',
  limite: 'Hiciste muchas consultas seguidas. Esperá un minuto y probá de nuevo.',
  estado_sin_dato: 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.',
  firmas_sin_dato: 'No se pudo confirmar el estado del proyecto con Omega. Probá de nuevo en unos minutos.'
};

// `e`: el error de api.js ({datos: {reason}, message}). Un `reason` desconocido no se muestra: texto generico.
export function mensajeDeErrorProcesos(e) {
  const razon = e && e.datos && typeof e.datos.reason === 'string' ? e.datos.reason : null;
  if (razon && Object.prototype.hasOwnProperty.call(ERRORES, razon)) return ERRORES[razon];
  return 'No se pudo completar la acción.';
}

// Nuevo orden de `codigos` al mover el elemento de la posicion `de` a la posicion `a`. No modifica el original.
export function ordenSinMover(codigos, de, a) {
  const lista = Array.isArray(codigos) ? codigos.slice() : [];
  if (!Number.isInteger(de) || !Number.isInteger(a) || de < 0 || de >= lista.length || a < 0 || a >= lista.length || de === a) return lista;
  const [x] = lista.splice(de, 1);
  lista.splice(a, 0, x);
  return lista;
}

function cerradosDe(ps) { return ps.filter((p) => p.estado_mapa === 'cerrado').length; }

// [{area: {codigo, nombre}|null, procesos, resumen: '5 de 9 cerrados'}]: en el orden de las areas y de los procesos; sin area, al final.
// Sin ninguna area la lista es un solo grupo sin area (la lista plana).
export function agruparPorArea(procesos, areas) {
  const ps = (Array.isArray(procesos) ? procesos : []).slice().sort((x, y) => (x.orden - y.orden) || String(x.codigo).localeCompare(String(y.codigo), 'es', { numeric: true }));
  const as = (Array.isArray(areas) ? areas : []).slice().sort((x, y) => (x.orden - y.orden) || String(x.codigo).localeCompare(String(y.codigo), 'es', { numeric: true }));
  const conocidas = new Set(as.map((a) => a.codigo));
  const grupos = as.map((a) => ({ area: a, procesos: ps.filter((p) => p.area === a.codigo) }));
  const sueltos = ps.filter((p) => !p.area || !conocidas.has(p.area));
  if (sueltos.length || !grupos.length) grupos.push({ area: null, procesos: sueltos });
  return grupos.map((g) => ({ ...g, resumen: cerradosDe(g.procesos) + ' de ' + g.procesos.length + ' cerrados' }));
}

function normalizar(t) {
  return String(t || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().split(/\s+/).filter(Boolean).join(' ');
}

// Busqueda en memoria (nada se guarda): por nombre normalizado (sin tildes ni mayusculas) y por estado del mapa.
export function filtrar(procesos, { texto = '', estado = '' } = {}) {
  const q = normalizar(texto);
  return (Array.isArray(procesos) ? procesos : []).filter((p) =>
    (!estado || estado === 'todos' || p.estado_mapa === estado) && (!q || normalizar(p.nombre).includes(q) || String(p.codigo).toLowerCase() === q));
}

// Operaciones de `procesos/editar` para una seleccion multiple. accion: 'asignar_area' (area: codigo o null), 'fuera_alcance', 'archivar'.
export function operacionesMasivas(accion, codigos, area) {
  const lista = [...new Set(Array.isArray(codigos) ? codigos : [])];
  if (!lista.length || lista.some((c) => typeof c !== 'string' || !RE_CODIGO.test(c))) throw new RangeError('seleccion invalida');
  if (lista.length > MASIVAS_MAX) throw new RangeError('demasiados procesos');
  if (accion === 'asignar_area') {
    if (area !== null && (typeof area !== 'string' || !RE_AREA.test(area))) throw new RangeError('area invalida');
    return lista.map((codigo) => ({ op: 'proceso_area', codigo, area }));
  }
  if (accion === 'fuera_alcance') return lista.map((codigo) => ({ op: 'fuera_alcance', codigo }));
  if (accion === 'archivar') return lista.map((codigo) => ({ op: 'archivar', codigo }));
  throw new RangeError('accion invalida');
}

// ── funciones de cada proceso (E2) ──────────────────────────────────────────────────────────────────────────
const RE_FUNCION = /^[A-Za-z0-9._:-]{1,40}$/;
export const LOTE_FUNCIONES = 10;

// «también en PR3, PR4»: los otros procesos que ya tienen la funcion. Solo se muestran codigos validos.
export function marcaOtrosProcesos(fn, codigoActual) {
  const otros = (fn && Array.isArray(fn.procesos) ? fn.procesos : []).filter((c) => typeof c === 'string' && RE_CODIGO.test(c) && c !== codigoActual);
  return otros.length ? 'también en ' + otros.join(', ') : '';
}

// Lo que hay que asignar y quitar para pasar de las funciones actuales a las elegidas (ordenado, sin repetir).
export function diferenciaDeSeleccion(actuales, elegidas) {
  const a = new Set(Array.isArray(actuales) ? actuales : []);
  const e = new Set(Array.isArray(elegidas) ? elegidas : []);
  return { asignar: [...e].filter((x) => !a.has(x)).sort(), quitar: [...a].filter((x) => !e.has(x)).sort() };
}

// Operaciones de `procesos/editar` para esa diferencia: primero las que se quitan. El servidor vuelve a validar todo.
export function operacionesDeSeleccion(codigo, dif) {
  if (typeof codigo !== 'string' || !RE_CODIGO.test(codigo)) throw new RangeError('proceso invalido');
  const ids = [...(dif.quitar || []), ...(dif.asignar || [])];
  if (ids.some((i) => typeof i !== 'string' || !RE_FUNCION.test(i))) throw new RangeError('funcion invalida');
  return [...(dif.quitar || []).map((funcion_id) => ({ op: 'quitar_funcion', codigo, funcion_id })),
    ...(dif.asignar || []).map((funcion_id) => ({ op: 'asignar_funcion', codigo, funcion_id }))];
}

export function enLotes(ops, n) {
  const salida = [];
  for (let i = 0; i < ops.length; i += n) salida.push(ops.slice(i, i + n));
  return salida;
}

// Busqueda local (en memoria, nada se guarda) por nombre sin tildes ni mayusculas, o por id.
export function filtrarFunciones(funciones, texto) {
  const q = normalizar(texto);
  return (Array.isArray(funciones) ? funciones : []).filter((f) => !q || normalizar(f.nombre).includes(q) || String(f.id).toLowerCase() === q);
}

export function textoFunciones(p) {
  const n = p && Array.isArray(p.funciones) ? p.funciones.length : 0;
  if (!n) return 'Sin funciones';
  return n + (n === 1 ? ' función' : ' funciones') + ' · ' + (p.funciones_confirmadas ? 'confirmadas' : 'sin confirmar');
}

export const TEXTO_FUNCIONES_SIN_LECTURA = 'No se pudieron leer las funciones del sistema; los avisos de cobertura no están disponibles.';

// Procesos cuyo mapa guardado no se pudo leer (solo codigos validos): el contrato del proyecto no los incluye.
export function textoMapasIlegibles(procesos) {
  const cods = (Array.isArray(procesos) ? procesos : []).filter((p) => p && p.mapa_ilegible && typeof p.codigo === 'string' && RE_CODIGO.test(p.codigo)).map((p) => p.codigo);
  if (!cods.length) return '';
  return 'No se pudo leer el mapa de ' + cods.join(', ') + '; el contrato del proyecto no lo incluye.';
}
