// Textos y reglas puras de la edicion por tramo y de las operaciones manuales del mapa (sin DOM). Solo ayuda a la pantalla:
// el servidor decide siempre. Lo que viene del servidor solo se interpola si pasa por una expresion regular cerrada.
const RE_PASO = /^P[1-9][0-9]{0,2}$/;
const RE_ITEM = /^URS(?:-NF)?-\d{3,4}$/;
const RE_TIPO = /^[A-Z]{2,6}$/;
export const IDS_MAX = 6;
export const TRAMO_MAX = 30;

const ERRORES = {
  sin_camino: 'No hay un camino entre esos dos pasos: elegí otros.',
  tramo_demasiado_grande: 'El tramo tiene más de ' + TRAMO_MAX + ' pasos: quitalo en partes.',
  tramo_vacio: 'El tramo no tiene ningún paso para quitar.',
  paso_inexistente: 'Alguno de los pasos del tramo ya no existe en el mapa.',
  inicio_requerido: 'El tramo incluye el inicio del proceso: elegí con qué paso empieza ahora.',
  fin_requerido: 'El tramo incluye el último final del proceso: elegí un paso que sea el nuevo final (o agregá uno antes).',
  enganche_faltante: 'Falta elegir a dónde sigue cada paso que entraba al tramo.',
  enganche_invalido: 'Alguna de las elecciones no corresponde a este tramo.',
  mapa_incoherente: 'Quitar el tramo dejaría el mapa inconsistente.',
  tramo_obsoleto: 'Después hubo otros cambios; si querés volver igual, usá «Volver a esta revisión».',
  conflicto_rev: 'El mapa cambió desde que lo abriste. Se muestra la versión actual; revisá y volvé a intentar.',
  turno_en_curso: 'Mapi está procesando una respuesta. Esperá a que termine.',
  proyecto_cerrado: 'El proyecto está cerrado: el mapa se puede ver, pero ya no se modifica.',
  proceso_archivado: 'Ese proceso está archivado: el mapa se puede ver pero no modificar.',
  proceso_fuera_alcance: 'Ese proceso está fuera del alcance de la validación.',
  sin_cambios: 'No se pudo aplicar ningún cambio.',
  mapa_cerrado: 'El mapa está cerrado. Reabrilo para editarlo.',
  limite: 'Hiciste muchas consultas seguidas. Esperá un minuto y probá de nuevo.',
  estado_sin_dato: 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.',
  firmas_sin_dato: 'No se pudo confirmar el estado del proyecto con Omega. Probá de nuevo en unos minutos.'
};

// Motivos por los que el servidor descarta una operacion manual: texto fijo por codigo.
export const MOTIVOS_OPERACION = {
  mover_complejo: 'Ese paso o su destino tienen ramas: para moverlo conectá y desconectá a mano.',
  es_decision: 'Una decisión no se puede mover ni recibir un paso así.',
  paso_final: 'Un paso final no se puede mover ni quedar en el medio.',
  mismo_paso: 'Elegí un paso distinto.',
  sin_cambios: 'El paso ya viene justo después de ese.',
  paso_inicio_sin_sucesor: 'Es el único paso del flujo: no hay hacia dónde moverlo.',
  tope_ids: 'Se llegó al máximo de pasos que un proceso puede numerar. Armá otro proceso para seguir.',
  tope_salidas: 'Ese paso ya tiene el máximo de salidas.',
  repetida: 'Esa conexión ya existe.',
  accion_como_valor: 'Eso es la acción del dato (entra, se crea, se modifica, sale), no el dato: cargá primero el dato y después elegí la acción.'
};

export function mensajeDeErrorTramo(e) {
  const razon = e && e.datos && typeof e.datos.reason === 'string' ? e.datos.reason : null;
  if (razon && Object.prototype.hasOwnProperty.call(ERRORES, razon)) return ERRORES[razon];
  return 'No se pudo completar la acción.';
}

// Texto del motivo por el que el servidor descarto operaciones: {motivo: n}. Solo codigos conocidos.
export function textoDescartes(descartadas) {
  const out = [];
  for (const k of Object.keys(descartadas || {})) {
    if (Object.prototype.hasOwnProperty.call(MOTIVOS_OPERACION, k)) out.push(MOTIVOS_OPERACION[k]);
  }
  return out.join(' ');
}

const idsSeguros = (xs) => (Array.isArray(xs) ? xs : []).filter((x) => typeof x === 'string' && RE_ITEM.test(x));

// Lineas del impacto en documentos guardados. Nunca texto del documento: solo conteos e ids con forma de item.
export function lineasImpacto(impacto) {
  const im = impacto || {};
  const todos = [];
  for (const p of Object.keys(im.por_paso || {})) for (const i of idsSeguros(im.por_paso[p])) if (!todos.includes(i)) todos.push(i);
  const n = Number.isInteger(im.items) && im.items >= 0 ? im.items : todos.length;
  const out = [];
  if (n === 0) out.push('Ningún ítem de los documentos guardados cita estos pasos.');
  else {
    const mostrados = todos.slice(0, IDS_MAX);
    const resto = todos.length - mostrados.length;
    out.push(n + (n === 1 ? ' ítem de documentos guardados cita' : ' ítems de documentos guardados citan') + ' estos pasos: '
      + mostrados.join(', ') + (resto > 0 ? ' y ' + resto + ' más' : '') + '.');
  }
  for (const d of Array.isArray(im.documentos) ? im.documentos : []) {
    if (!d || !RE_TIPO.test(String(d.tipo))) continue;
    if (d.firmado === true) out.push('El ' + d.tipo + ' está firmado o aprobado: el mapa no lo cambia, pero queda citando pasos que ya no existen.');
    else if (d.firmado === null || d.firmado === undefined) out.push('No se pudo confirmar si el ' + d.tipo + ' está firmado.');
  }
  for (const t of Array.isArray(im.sin_lectura) ? im.sin_lectura : []) {
    if (RE_TIPO.test(String(t))) out.push('No se pudo leer el documento ' + t + ': revisá a mano si cita estos pasos.');
  }
  return out;
}

export const textoImpacto = (impacto) => lineasImpacto(impacto).join(' ');

const clave = (e) => (e.desde || '') + '|' + (e.etiqueta === null || e.etiqueta === undefined ? '' : e.etiqueta);

// Una eleccion por origen y etiqueta. Con un unico destino posible (o ninguno) viene prellenada; con varios hay que elegir
// (hacia: undefined hasta que la persona elija; null = «dejar sin destino»).
export function enganchesIniciales(vista) {
  const eng = (vista && vista.enganches) || {};
  const vistos = new Set(), out = [];
  for (const e of Array.isArray(vista && vista.entradas) ? vista.entradas : []) {
    const k = clave(e);
    if (vistos.has(k)) continue;
    vistos.add(k);
    const prop = (eng.propuestos || []).find((p) => clave(p) === k);
    out.push({ desde: e.desde, etiqueta: e.etiqueta === undefined ? null : e.etiqueta, hacia: prop ? prop.hacia : undefined });
  }
  return out;
}

export function eleccionCompleta(vista, enganches, nuevoInicio, nuevoFin) {
  const falta = [];
  const cand = new Set(((vista && vista.enganches) || {}).candidatos || []);
  const elegidos = Array.isArray(enganches) ? enganches : [];
  for (const e of enganchesIniciales(vista)) {
    const x = elegidos.find((y) => clave(y) === clave(e));
    if (!x || x.hacia === undefined || (x.hacia !== null && !cand.has(x.hacia))) falta.push('enganche:' + e.desde);
  }
  const req = (vista && vista.requiere) || {};
  if (req.inicio && !(req.candidatos_inicio || []).includes(nuevoInicio)) falta.push('inicio');
  if (req.fin) {
    const usado = elegidos.some((x) => x.desde === nuevoFin && x.hacia !== null && x.hacia !== undefined);
    if (!(req.candidatos_fin || []).includes(nuevoFin) || usado) falta.push('fin');
  }
  return { ok: falta.length === 0, falta };
}

function aristasDe(mapa) {
  const ids = new Set(((mapa && mapa.pasos) || []).map((p) => p.id));
  const out = [];
  for (const c of (mapa && mapa.conexiones) || []) if (ids.has(c.desde) && ids.has(c.hasta)) out.push([c.desde, c.hasta]);
  for (const p of (mapa && mapa.pasos) || []) for (const s of (p.decision && p.decision.salidas) || []) if (ids.has(s.destino)) out.push([p.id, s.destino]);
  return out;
}

// Pasos despues de los cuales se puede mover `paso` (la misma regla lineal del servidor: no ofrece lo que se va a rechazar).
export function candidatosMover(mapa, paso) {
  const pasos = (mapa && mapa.pasos) || [];
  const p = pasos.find((x) => x.id === paso);
  if (!p || p.decision || p.fin) return [];
  const ar = aristasDe(mapa);
  const ants = ar.filter((a) => a[1] === paso), sucs = ar.filter((a) => a[0] === paso);
  if (ants.length > 1 || sucs.length > 1) return [];
  if (!ants.length && mapa.inicio === paso && !sucs.length) return [];
  return pasos.filter((d) => {
    if (d.id === paso || d.decision || d.fin) return false;
    const sig = ar.filter((a) => a[0] === d.id);
    return sig.length <= 1 && !(sig.length === 1 && sig[0][1] === paso);
  }).map((d) => d.id);
}

// Pasos a los que se puede conectar `paso`: no una decision, con tope de 3 salidas, sin el mismo paso ni los ya conectados.
export function candidatosConectar(mapa, paso) {
  const pasos = (mapa && mapa.pasos) || [];
  const p = pasos.find((x) => x.id === paso);
  if (!p || p.decision) return [];
  const ya = new Set(aristasDe(mapa).filter((a) => a[0] === paso).map((a) => a[1]));
  if (ya.size >= 3) return [];
  return pasos.filter((d) => d.id !== paso && !ya.has(d.id)).map((d) => d.id);
}

export function etiquetaTramo(vista) {
  const t = (vista && vista.tramo) || {};
  const n = Array.isArray(t.pasos) ? t.pasos.length : 0;
  if (!RE_PASO.test(String(t.desde)) || !RE_PASO.test(String(t.hasta)) || n === 0) return '';
  const cuerpo = t.desde === t.hasta ? t.desde : t.desde + ' a ' + t.hasta;
  return cuerpo + ' (' + n + (n === 1 ? ' paso)' : ' pasos)');
}
