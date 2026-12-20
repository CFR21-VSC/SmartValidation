// Lógica pura de la pantalla «Redactar URS»: sin DOM ni red. Los textos de acá son fijos: un código que el servidor mande y que no
// esté en las listas cerradas nunca se muestra crudo (puede traer texto de las fuentes), se usa el mensaje genérico.
export const PASOS = ['requisitos', 'estimar', 'avance', 'revision', 'guardar'];
export const ROTULO_PASO = { requisitos: 'Requisitos previos', estimar: 'Estimar y confirmar', avance: 'Avance', revision: 'Revisar la propuesta', guardar: 'Guardar' };
export const MENSAJE_GENERICO = 'No se pudo completar la acción. Probá de nuevo; si sigue igual, avisale a quien administra el servidor.';
export const TEXTO_MIN = 20;
export const TEXTO_MAX = 300;
export const MAX_IDS = 50;
export const INTERVALO_MS = 3000;

export const TIPOS = { M: 'Obligatorio (M)', D: 'Deseable (D)' };
export const CRITICIDADES = { CRITICO: 'Crítica', ALTO: 'Alta', MEDIO: 'Media' };

const FALTANTES = {
  mapa_inexistente: 'Todavía no hay un mapa del proceso. Armalo en «Mapa del proceso».',
  mapa_sin_cerrar: 'El mapa del proceso está sin cerrar. Cerralo en «Mapa del proceso» cuando esté completo.',
  sin_levantamiento_listo: 'No hay un levantamiento del manual terminado. Hacelo en la Ficha del sistema.',
  sin_items_usa: 'En el levantamiento no hay ninguna función marcada como «se usa». Decidilas en la Ficha del sistema.',
  categoria_sin_decidir: 'Falta decidir la categoría GAMP del sistema (Ficha del sistema).',
  hlra_faltante: 'Falta el HLRA del proyecto. Se carga en «Documentos».'
};
const AVISOS = {
  vp_faltante: 'No hay Plan de Validación (VP): el URS se redacta igual, pero sin ese contexto.',
  items_sin_decidir: 'Hay ítems del levantamiento sin decidir: no entran al URS hasta que se decidan.',
  ficha_vacia: 'La ficha del sistema está casi vacía: los requisitos no funcionales van a ser pocos.',
  funcion_del_mapa_sin_item: 'Hay funciones del mapa que no figuran en el levantamiento del manual.',
  item_clave_repetida: 'Hay ítems repetidos en el levantamiento: se usa uno solo de cada uno.'
};
const LOCALES = {
  consentimiento: 'Falta el consentimiento del proyecto para enviar datos al proveedor de IA.',
  agentes_apagados: 'Los agentes están apagados en este servidor.',
  sin_permiso: 'Tu cuenta no puede redactar el URS en este proyecto.',
  urs_ambiguo: 'El proyecto tiene más de un URS: no se puede elegir cuál usar.'
};

export function mensajeDeFaltante(codigo) {
  if (typeof codigo !== 'string') return MENSAJE_GENERICO;
  return Object.hasOwn(FALTANTES, codigo) ? FALTANTES[codigo] : Object.hasOwn(AVISOS, codigo) ? AVISOS[codigo]
    : Object.hasOwn(LOCALES, codigo) ? LOCALES[codigo] : MENSAJE_GENERICO;
}

const ERRORES = {
  redactor_urs_no_habilitado: 'El redactor de URS todavía no está habilitado en este servidor.',
  agentes_apagados: 'La generación con IA está apagada en este servidor.',
  sin_consentimiento: 'Falta el consentimiento del proyecto para enviar datos al proveedor de IA. Quien administra el proyecto lo puede dar desde la Ficha o el Mapa del proceso.',
  limite: 'Demasiadas solicitudes seguidas. Esperá un momento y volvé a intentar.',
  tope_generaciones: 'Se alcanzó el tope de tandas del redactor de URS del período. Avisale a quien administra el sistema.',
  contador_no_disponible: 'No se pudo contar el uso de tandas. Probá de nuevo en un momento.',
  faltan_precondiciones: 'Faltan datos del proyecto para redactar el URS. Revisá los requisitos previos.',
  urs_existente: 'El proyecto ya tiene un URS: se le pueden agregar requisitos (modo agregar).',
  sin_urs_base: 'El proyecto no tiene un URS al que agregar.',
  urs_ambiguo: LOCALES.urs_ambiguo,
  modelo_mal_configurado: 'El modelo del redactor está mal configurado en el servidor. Avisale a quien administra el servidor.',
  tope_mal_configurado: 'El tope de gasto está mal configurado. Avisale a quien administra el servidor.',
  particion_invalida: 'No se pudo repartir el trabajo en tandas. Avisale a quien administra el servidor.',
  trabajo_no_encontrado: 'No se encontró el trabajo. Puede que se haya reiniciado la pantalla: recargala.',
  trabajo_en_curso: 'Ya hay un trabajo de redacción en marcha para este proyecto.',
  hay_parcial: 'Ya hay un trabajo a medias con estas mismas fuentes: se puede continuar sin volver a pagar lo redactado.',
  estimado_cambio: 'El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo.',
  saldo_insuficiente: 'Al proyecto no le queda tope de gasto para este trabajo. Avisale a quien administra el servidor.',
  no_activo: 'Este trabajo ya no está en marcha.',
  no_continuable: 'Este trabajo no se puede continuar.',
  falta_confirmar: 'Confirmá el costo máximo de lo que falta redactar para continuar.',
  urs_cambio: 'El URS cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo sobre la versión actual.',
  fuentes_cambiaron: 'Las fuentes (mapa, levantamientos, HLRA, VP o ficha) cambiaron mientras tanto. Hay que empezar un trabajo nuevo.',
  ya_guardado: 'El URS de este trabajo ya se guardó.',
  en_marcha: 'El trabajo todavía está en marcha.',
  no_listo: 'Solo se guarda un trabajo que terminó de redactarse.',
  faltan_confirmaciones: 'Falta decidir o confirmar el tipo y la criticidad de algunos requisitos.',
  total_distinto: 'La cantidad de requisitos cambió respecto de lo que viste. Revisá la propuesta y volvé a intentar.',
  urs_aprobado: 'El URS está aprobado y no se puede modificar.',
  bloqueos_de_coherencia: 'El motor de análisis encontró problemas de coherencia con este URS. No se guardó nada.',
  motor_no_disponible: 'El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.',
  sin_requisitos: 'No hay ningún requisito aceptado para guardar.',
  documento_invalido: 'No se pudo armar el documento con los requisitos aceptados.',
  firmas_sin_dato: 'No se pudo confirmar con Omega si el URS está aprobado. No se guardó; probá de nuevo en unos minutos.',
  error_escritura: 'No se pudo guardar el URS.',
  requisito_no_encontrado: 'Algún requisito ya no existe. Recargá la propuesta.',
  sin_acceso: 'No se encontró el proyecto o no tenés acceso.',
  filtros: 'No se pudo leer la propuesta con esos filtros.'
};
const ERRORES_TEXTO = {
  texto: 'El texto no es válido.',
  forma: 'El texto tiene que completar «El sistema deberá…»: empezar con un verbo en infinitivo (por ejemplo «Registrar…») y ser una sola oración.',
  largo: 'El texto tiene que tener entre ' + TEXTO_MIN + ' y ' + TEXTO_MAX + ' caracteres.',
  contiene_id: 'El texto no puede llevar identificadores de requisitos.',
  norma_citada: 'El texto no puede citar normas: las pone el sistema.',
  cifra_sin_origen: 'El texto trae una cifra que no está en la fuente del requisito.',
  ref_inexistente: 'La fuente del requisito ya no existe.',
  ref_fuera_de_tanda: 'La fuente del requisito ya no corresponde.'
};
const POR_ESTADO = { 401: 'Tu sesión venció. Ingresá de nuevo.', 403: 'Tu cuenta no tiene permiso para esta acción.', 404: 'No se encontró lo pedido.',
  429: ERRORES.limite, 503: 'El servicio no está disponible por ahora. Probá de nuevo en un momento.', 500: 'Hubo un error interno. Probá de nuevo en un momento.' };

// Mensaje fijo para un código cerrado del servidor (`reason`) y, si hace falta desambiguar, el `campo`.
export function mensajeDeError(reason, campo) {
  if (campo === 'texto' && typeof reason === 'string' && Object.hasOwn(ERRORES_TEXTO, reason)) return ERRORES_TEXTO[reason];
  if (campo === 'texto') return ERRORES_TEXTO.texto;
  if (campo === 'confirmacion' || (reason === 'falta_confirmar' && campo === 'confirmacion')) return 'Falta confirmar el tipo y la criticidad del requisito.';
  if (campo === 'ids') return 'Los requisitos elegidos no son válidos.';
  if (campo === 'tipo') return 'El tipo no es válido.';
  if (campo === 'criticidad') return 'La criticidad no es válida.';
  if (campo === 'confirmo_maximo_usd') return 'Falta confirmar el costo máximo.';
  if (campo === 'confirmo_total') return 'Falta la cantidad de requisitos que viste.';
  if (typeof reason === 'string' && Object.hasOwn(ERRORES, reason)) return ERRORES[reason];
  return MENSAJE_GENERICO;
}

// Mensaje para un ErrorApi (estado, datos.reason, datos.campo). Agrega los conteos y los ids cerrados que mandó el servidor.
export function mensajeDeErrorApi(e) {
  if (!e) return MENSAJE_GENERICO;
  if (e.estado === 0) return typeof e.message === 'string' && /cancelado/i.test(e.message) ? '' : 'No se pudo conectar con el servidor. Probá de nuevo.';
  const d = e.datos || {};
  const reason = typeof d.reason === 'string' ? d.reason : null;
  let m = reason || d.campo ? mensajeDeError(reason, typeof d.campo === 'string' ? d.campo : null) : (POR_ESTADO[e.estado] || MENSAJE_GENERICO);
  if (m === MENSAJE_GENERICO && !reason && POR_ESTADO[e.estado]) m = POR_ESTADO[e.estado];
  if (reason === 'faltan_confirmaciones') {
    const partes = [['sin_decidir', 'sin decidir'], ['sin_tipo', 'sin tipo confirmado'], ['sin_criticidad', 'sin criticidad confirmada']]
      .filter(([k]) => Number.isInteger(d[k]) && d[k] > 0).map(([k, t]) => d[k] + ' ' + t);
    if (partes.length) m += ' Quedan: ' + partes.join(', ') + '.';
  } else if (reason === 'bloqueos_de_coherencia') {
    const ids = idsDeBloqueos(d.blockingIssues);
    if (ids.length) m += ' Hallazgos del motor: ' + ids.join(', ') + '.';
  } else if (reason === 'total_distinto' && Number.isInteger(d.total)) {
    m += ' Ahora son ' + d.total + '.';
  } else if (reason === 'estimado_cambio' && d.estimado && typeof d.estimado.maximo_usd === 'number') {
    m += ' Nuevo máximo: ' + formatoUsd(d.estimado.maximo_usd) + '.';
  }
  return m;
}

// Solo códigos e ids con forma segura: lo que mande el motor se filtra, nunca se muestra texto libre.
const RE_TOKEN = /^[A-Za-z0-9._ -]{1,80}$/;
export function idsDeBloqueos(lista) {
  if (!Array.isArray(lista)) return [];
  const vistos = [];
  for (const b of lista.slice(0, 40)) {
    if (!b || typeof b !== 'object') continue;
    const partes = ['code', 'type', 'id', 'valor', 'tcId'].map((k) => b[k]).filter((v) => typeof v === 'string' && RE_TOKEN.test(v));
    const t = partes.join(' ');
    if (t && !vistos.includes(t)) vistos.push(t);
  }
  return vistos;
}

const ESTADOS = {
  en_cola: ['En cola', 'neutro'], en_curso: ['Redactando', 'atencion'], listo: ['Listo para revisar', 'bien'], parcial: ['A medias', 'atencion'],
  tope: ['Frenado por el tope de gasto', 'atencion'], error: ['Con error', 'error'], cancelado: ['Cancelado', 'neutro']
};
const ACTIVOS = ['en_cola', 'en_curso'];
const CONTINUABLES = ['parcial', 'tope', 'error'];

export function estadoVisible(trabajo) {
  const est = trabajo && typeof trabajo.estado === 'string' && Object.hasOwn(ESTADOS, trabajo.estado) ? trabajo.estado : null;
  if (!est) return { rotulo: 'Estado desconocido', tono: 'neutro', puede: { cancelar: false, continuar: false, revisar: false, guardar: false } };
  const guardado = !!trabajo.guardado;
  const p = trabajo.puede && typeof trabajo.puede === 'object' ? trabajo.puede : null;
  const derivado = { cancelar: ACTIVOS.includes(est), continuar: CONTINUABLES.includes(est) && !guardado,
    revisar: ['listo', 'parcial', 'tope', 'error', 'cancelado'].includes(est) && !guardado, guardar: est === 'listo' && !guardado };
  const puede = p ? { cancelar: p.cancelar === true, continuar: p.continuar === true, revisar: p.revisar === true, guardar: p.guardar === true } : derivado;
  return { rotulo: guardado ? 'Guardado' : ESTADOS[est][0], tono: guardado ? 'bien' : ESTADOS[est][1], puede };
}

export function intervaloDeConsulta(trabajo) {
  return trabajo && ACTIVOS.includes(trabajo.estado) ? INTERVALO_MS : null;
}

// Una fila está pendiente si no se decidió o le falta confirmar tipo o criticidad (los descartados no cuentan).
export function filaPendiente(f) {
  return !!f && f.estado !== 'descartado' && (f.estado === 'propuesto' || !f.tipo_confirmado || !f.criticidad_confirmada);
}

// [{grupo, clase, tandas, filas, pendientes}] en el orden en que aparece cada grupo (orden de tanda).
export function agruparPropuesta(filas) {
  const grupos = [], por = new Map();
  for (const f of Array.isArray(filas) ? filas : []) {
    const clave = String(f.clase) + '\u0000' + String(f.grupo);
    let g = por.get(clave);
    if (!g) { g = { grupo: f.grupo, clase: f.clase, tandas: [], filas: [], pendientes: 0 }; por.set(clave, g); grupos.push(g); }
    if (!g.tandas.includes(f.tanda)) g.tandas.push(f.tanda);
    g.filas.push(f);
    if (filaPendiente(f)) g.pendientes += 1;
  }
  return grupos;
}

// El guardado exige los tres contadores en cero; el servidor lo vuelve a exigir.
export function puedeGuardar(pendientes) {
  return !!pendientes && ['sin_tipo', 'sin_criticidad', 'sin_decidir'].every((k) => pendientes[k] === 0);
}

// Totales a mostrar: aceptados (aceptados + editados), pendientes, descartados, fuera de alcance, y el total que confirma el guardado.
export function contadores(estados, pendientes) {
  const e = estados && typeof estados === 'object' ? estados : {};
  const n = (k) => (Number.isInteger(e[k]) ? e[k] : 0);
  const aceptados = n('aceptado') + n('editado');
  const p = pendientes || {};
  return { aceptados, pendientes: n('propuesto'), descartados: n('descartado'), fuera: n('fuera_alcance'),
    sin_tipo: Number.isInteger(p.sin_tipo) ? p.sin_tipo : 0, sin_criticidad: Number.isInteger(p.sin_criticidad) ? p.sin_criticidad : 0,
    sin_confirmar: Math.max(Number.isInteger(p.sin_tipo) ? p.sin_tipo : 0, Number.isInteger(p.sin_criticidad) ? p.sin_criticidad : 0),
    total_guardar: aceptados + n('fuera_alcance') };
}

const ROTULO_FICHA = { roles_usuarios: 'roles', interfaces: 'interfaces', ia: 'IA', instalacion: 'instalación' };
const RE_PASO = /^P\d{1,4}$/;
const RE_SIGLA = /^[A-Z]{2,6}$/;
// «Manual (MAN) pág. 37» | «Mapa del proceso, paso P7» | «Ficha: roles». Lo demás, «Origen desconocido».
export function etiquetaOrigen(o) {
  if (!o || typeof o !== 'object') return 'Origen desconocido';
  if (o.tipo === 'manual') {
    const sigla = typeof o.sigla === 'string' && RE_SIGLA.test(o.sigla) ? ' (' + o.sigla + ')' : '';
    const pag = Number.isInteger(o.pagina) && o.pagina > 0 ? ' pág. ' + o.pagina : '';
    return 'Manual' + sigla + pag;
  }
  if (o.tipo === 'mapa') return typeof o.ref === 'string' && RE_PASO.test(o.ref) ? 'Mapa del proceso, paso ' + o.ref : 'Mapa del proceso';
  if (o.tipo === 'ficha') {
    const g = typeof o.ref === 'string' ? o.ref.split('.')[0] : '';
    return 'Ficha: ' + (Object.hasOwn(ROTULO_FICHA, g) ? ROTULO_FICHA[g] : 'datos del sistema');
  }
  return 'Origen desconocido';
}

// Texto de fuente de una fila: lo que armó el servidor («MAN §4.2 (pág. 37)») o, si no llegó, las etiquetas de sus orígenes.
export function textoFuente(fila) {
  if (fila && typeof fila.fuente === 'string' && fila.fuente.trim()) return fila.fuente;
  const os = fila && Array.isArray(fila.origenes) ? fila.origenes : [];
  return os.length ? [...new Set(os.map(etiquetaOrigen))].join(' | ') : 'Sin fuente';
}

export function formatoUsd(n) {
  if (typeof n !== 'number' || !isFinite(n)) return '—';
  return 'USD ' + (n < 0.01 ? n.toFixed(4) : n.toFixed(2)).replace('.', ',');
}

const MOTIVOS = {
  ref_inexistente: 'fuente inexistente', ref_fuera_de_tanda: 'fuente de otra tanda', forma: 'forma incorrecta', largo: 'largo fuera de rango',
  contiene_id: 'llevaba identificadores', norma_citada: 'citaba normas', cifra_sin_origen: 'cifra sin origen', duplicado: 'repetido',
  existente: 'ya estaba en el URS', hlra_ref: 'referencia al HLRA inexistente', nota_ref: 'nota inexistente'
};
// [{motivo, texto, n}] de los descartes automáticos del trabajo ({motivo: n}); motivo desconocido -> «otro motivo».
export function descartesPorMotivo(d) {
  if (!d || typeof d !== 'object') return [];
  return Object.entries(d).filter(([, n]) => Number.isInteger(n) && n > 0)
    .map(([m, n]) => ({ motivo: m, texto: Object.hasOwn(MOTIVOS, m) ? MOTIVOS[m] : 'otro motivo', n })).sort((a, b) => b.n - a.n);
}

// Filas de «Requisitos previos»: [{clave, rotulo, ok, detalle, destino}]. destino = sección del proyecto donde se arregla.
export function filasRequisitos(pre) {
  const falt = pre && Array.isArray(pre.faltantes) ? pre.faltantes : [];
  const tiene = (c) => falt.includes(c);
  const fila = (clave, rotulo, codigos, destino) => {
    const c = codigos.find(tiene);
    return { clave, rotulo, ok: !c, detalle: c ? mensajeDeFaltante(c) : '', destino: c ? destino : null };
  };
  const cons = pre && pre.consentimiento ? pre.consentimiento.vigente === true : false;
  const urs = pre && pre.urs ? pre.urs : {};
  return [
    fila('mapa', 'Mapa del proceso cerrado', ['mapa_inexistente', 'mapa_sin_cerrar'], 'mapa'),
    fila('levantamiento', 'Levantamiento del manual terminado', ['sin_levantamiento_listo'], 'ficha'),
    fila('items', 'Funciones en uso decididas en el levantamiento', ['sin_items_usa'], 'ficha'),
    fila('gamp', 'Categoría GAMP decidida', ['categoria_sin_decidir'], 'ficha'),
    fila('hlra', 'HLRA del proyecto', ['hlra_faltante'], 'documentos'),
    { clave: 'consentimiento', rotulo: 'Consentimiento para enviar datos al proveedor de IA', ok: cons, detalle: cons ? '' : mensajeDeFaltante('consentimiento'), destino: null },
    { clave: 'urs', rotulo: 'URS del proyecto sin ambigüedad', ok: !urs.ambiguo, detalle: urs.ambiguo ? mensajeDeFaltante('urs_ambiguo') : '', destino: null }
  ];
}

export function avisosDe(pre) {
  const a = pre && Array.isArray(pre.avisos) ? pre.avisos : [];
  return a.filter((c) => typeof c === 'string' && Object.hasOwn(AVISOS, c)).map((c) => {
    const n = c === 'items_sin_decidir' && Number.isInteger(pre.sin_decidir) && pre.sin_decidir > 0 ? ' (' + pre.sin_decidir + ')' : '';
    return AVISOS[c].replace(/\.$/, '') + n + '.';
  });
}

// ¿Se puede ofrecer redactar? Falla cerrada: todo tiene que estar en orden.
export function puedeRedactar(pre) {
  if (!pre || pre.listo !== true || pre.agentes_encendidos !== true || pre.puede_redactar !== true) return false;
  return filasRequisitos(pre).every((f) => f.ok);
}

// Modo del trabajo: agregar si ya existe un URS (no renumera lo existente), nuevo si no; null si es ambiguo.
export function modoSegunUrs(pre) {
  const u = pre && pre.urs;
  if (!u || u.ambiguo) return null;
  return u.existe ? 'agregar' : 'nuevo';
}

// Pasos del avance: [{id, texto}] a partir del progreso del trabajo (sin texto de requisitos).
export function resumenTanda(p) {
  const r = p && p.resultado;
  const t = r === 'redactado' ? 'redactada' : r === 'error' ? 'con error' : r === 'tope' ? 'frenada por el tope' : r ? 'sin redactar' : 'pendiente';
  const n = Number.isInteger(p && p.requisitos) ? p.requisitos : 0;
  return (typeof (p && p.tanda) === 'string' && /^T\d{2,3}$/.test(p.tanda) ? p.tanda : 'Tanda') + ': ' + t + (r === 'redactado' ? ' (' + n + (n === 1 ? ' requisito)' : ' requisitos)') : '');
}
