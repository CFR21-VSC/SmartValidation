// Textos y reglas de presentacion del mapa de proceso. Modulo puro (sin DOM): solo muestra; el servidor decide.

export const NOMBRE_CAMPO = { proceso: 'Qué se hace', quien: 'Quién', donde: 'Dónde', dato: 'Dato', decision: 'Decisión' };
export const NOMBRE_TIPO = { ...NOMBRE_CAMPO, flujo: 'Flujo', inicio: 'Inicio', union: 'Unión de pasos' };
export const ACCION_DATO = { entra: 'entra', crea: 'se crea', modifica: 'se modifica', sale: 'sale' };

export const MOTIVOS_NO = {
  apagado: 'Los agentes están apagados en este servidor.',
  mapeador_no_habilitado: 'El mapeador de procesos todavía no está habilitado en este servidor.',
  tope_mal_configurado: 'El tope de gasto está mal configurado. Avisale a quien administra el servidor.',
  sin_clave: 'No hay conexión con el servicio de IA configurada.'
};

const ERRORES = {
  conflicto_rev: 'El mapa cambió desde que lo abriste. Se muestra la versión actual; revisá y volvé a intentar.',
  turno_en_curso: 'Mapi está procesando una respuesta. Esperá a que termine.',
  turno_repetido: 'Esa respuesta ya se había enviado.',
  mapa_cerrado: 'El mapa está cerrado. Reabrilo para seguir.',
  limite_turnos: 'Se alcanzó el máximo de turnos de este mapa.',
  tope_proyecto: 'Este proyecto llegó al tope de gasto de los agentes.',
  error_contrato: 'Mapi no pudo ordenar la respuesta. Probá de nuevo o editá el mapa a mano.',
  error_proveedor: 'El servicio de IA no pudo completar la consulta. Probá de nuevo más tarde.',
  nada_que_deshacer: 'Solo se puede deshacer el último turno, y solo si no hubo cambios después.',
  huecos_bloqueantes: 'Todavía hay huecos que impiden cerrar el mapa.',
  propuestos_sin_confirmar: 'Primero confirmá o corregí lo que propuso Mapi en este paso.',
  campo_vacio: 'Al paso le falta quién, dónde o dato. Completalo o marcalo como pendiente.',
  sin_cambios: 'No se pudo aplicar ningún cambio. Revisá que quién sea un rol o sector, no una persona.',
  sin_consentimiento: 'Falta el consentimiento del proyecto para enviar datos al proveedor de IA. Quien administre el proyecto puede darlo desde acá.',
  mapeador_no_habilitado: 'El mapa del proceso no está habilitado en este servidor.',
  limite: 'Hiciste muchas consultas seguidas. Esperá un minuto y probá de nuevo.',
  cambio_obsoleto: 'Ese dato se modificó después; ya no se puede deshacer solo este cambio.',
  sugerencia_obsoleta: 'La sugerencia quedó vieja: el paso o el dato ya cambió.',
  proyecto_cerrado: 'El proyecto está cerrado: el mapa se puede ver, pero ya no se modifica.',
  estado_sin_dato: 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.',
  firmas_sin_dato: 'No se pudo confirmar el estado del proyecto con Omega. Probá de nuevo en unos minutos.',
  mapa_ilegible: 'El mapa guardado no se pudo leer. Avisale a quien administra el servidor.',
  proceso_archivado: 'Ese proceso está archivado: el mapa se puede ver pero no modificar.',
  proceso_fuera_alcance: 'Ese proceso está fuera del alcance de la validación: el mapa se puede ver pero no modificar.'
};

// Motivo (en palabras) por el que el servidor bloquea las escrituras del mapa; '' si no hay bloqueo.
export function textoBloqueo(codigo) {
  return codigo && ERRORES[codigo] ? ERRORES[codigo] : (codigo ? 'Por ahora no se puede modificar el mapa.' : '');
}

export function mensajeDeError(e) {
  const razon = e && e.datos && e.datos.reason;
  if (razon && ERRORES[razon]) return ERRORES[razon];
  return (e && e.message) || 'No se pudo completar la acción.';
}

// Origen del dato, en palabras. `o` = {t, turno, fuente, pagina, confirmado, confirmado_por}.
export function textoOrigen(o) {
  if (!o) return 'Sin dato todavía';
  switch (o.t) {
    case 'persona': return o.turno ? 'Lo dijo la persona (turno ' + o.turno + ')' : 'Cargado a mano';
    case 'ficha': return 'Ficha del sistema';
    case 'manual': return 'Manual' + (o.fuente ? ': ' + o.fuente : '') + (o.pagina ? ', p. ' + o.pagina : '');
    case 'propuesto': return o.confirmado ? 'Propuesto por Mapi, confirmado por ' + (o.confirmado_por || 'una persona') : 'Propuesto por Mapi: falta confirmar';
    case 'pendiente': return 'Pendiente: todavía no se sabe';
    default: return 'Origen desconocido';
  }
}

export function tonoOrigen(o) {
  if (!o) return 'vacio';
  if (o.t === 'propuesto') return o.confirmado ? 'ok' : 'atencion';
  return o.t === 'pendiente' ? 'pendiente' : 'ok';
}

export function etiquetaHueco(h) {
  return h.bloqueante ? 'Falta' : 'Aviso';
}

export function resumenHuecos(huecos) {
  const bloq = huecos.filter((h) => h.bloqueante).length;
  return bloq ? bloq + (bloq === 1 ? ' hueco impide cerrar el mapa' : ' huecos impiden cerrar el mapa') : 'Sin huecos que impidan cerrar';
}

export function fraseSalidas(paso) {
  const d = paso.decision;
  if (!d) return '';
  return d.pregunta.v + ' — ' + d.salidas.map((s) => s.etiqueta + (s.destino ? ' → ' + s.destino : ' → (sin destino)')).join('; ');
}

export function textoDato(paso) {
  if (!paso.dato.v) return '';
  return paso.dato.v + (paso.dato.accion ? ' (' + ACCION_DATO[paso.dato.accion] + ')' : '');
}

export function formatoUsd(n) {
  if (typeof n !== 'number' || !isFinite(n)) return '—';
  return 'USD ' + (n < 0.01 ? n.toFixed(4) : n.toFixed(2)).replace('.', ',');
}

export function idDeTurno() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
}

// «P2 · Qué se hace: antes «x» → ahora «y»». Los textos son datos: quien llama los muestra como texto, nunca como HTML.
export function textoCambio(c) {
  const t = NOMBRE_TIPO[c.tipo] || 'Dato';
  const f = (v) => (v === null || v === undefined || v === '' ? '(vacío)' : '«' + v + '»');
  return (c.paso || '—') + ' · ' + t + ': antes ' + f(c.antes) + ' → ahora ' + f(c.despues);
}

export function textoSugerencia(s) {
  const t = NOMBRE_TIPO[s.tipo] || 'Dato';
  const f = (v) => (v === null || v === undefined || v === '' ? '(vacío)' : '«' + v + '»');
  if (s.valor) return (s.paso || '—') + ' · ' + t + ': hoy ' + f(s.antes) + ' → sugiere ' + f(s.valor);
  return (s.paso || '—') + ' · ' + t + ': Mapi sugiere cambiarlo' + (s.antes ? ' (hoy ' + f(s.antes) + ')' : '');
}

// Aviso tras un turno: lo que se aplico de lo ya cargado y lo que quedo como sugerencia. Solo ids y conteos.
export function avisoDeTurno(r) {
  const partes = [];
  const sug = r.sugeridas || 0;
  if (sug) partes.push('Mapi quiso cambiar ' + sug + (sug === 1 ? ' dato ya cargado y no se aplicó' : ' datos ya cargados y no se aplicaron')
    + '. Si corresponde, aceptalo en «Sugerencias de Mapi» o editalo a mano.');
  const cam = r.cambios_aplicados || [];
  if (cam.length) partes.push('Según lo que dijiste, Mapi corrigió ' + cam.length + (cam.length === 1 ? ' dato' : ' datos') + ' ya cargados ('
    + [...new Set(cam.map((c) => c.paso).filter(Boolean))].join(', ') + '). Podés deshacer cada cambio abajo.');
  return partes.join(' ');
}
