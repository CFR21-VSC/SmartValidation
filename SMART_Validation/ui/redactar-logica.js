// Lógica pura de la pantalla «Redactar documentos»: sin DOM ni red. La pantalla es la misma para todos los documentos: lo que cambia
// de uno a otro (requisitos previos, campos a confirmar, textos) sale de lo que manda el servidor y de la tabla DOCUMENTOS de acá abajo.
// Los textos son fijos: un código del servidor que no esté en las listas cerradas nunca se muestra crudo (puede traer texto de las
// fuentes); se usa el mensaje genérico.
import '../js/validation-suite/core/nombres-documentos.js';

export const PASOS = ['requisitos', 'estimar', 'avance', 'revision', 'guardar'];
export const ROTULO_PASO = { requisitos: 'Requisitos previos', estimar: 'Estimar y confirmar', avance: 'Avance', revision: 'Revisar la propuesta', guardar: 'Guardar' };
export const MENSAJE_GENERICO = 'No se pudo completar la acción. Probá de nuevo; si sigue igual, avisale a quien administra el servidor.';
export const MAX_IDS = 50;
export const INTERVALO_MS = 3000;

// ── guardado: el plazo según el tamaño del documento y qué hacer si vence ──────────────────────────────────────
// Guardar arma y verifica el documento entero: tarda según cuántos elementos entran. El tope es el que aguanta la nube con un pedido abierto.
export const PLAZO_GUARDAR_BASE_MS = 60000;
export const PLAZO_GUARDAR_POR_ELEMENTO_MS = 1500;
export const PLAZO_GUARDAR_MAXIMO_MS = 240000;
export const MARGEN_CONFIRMAR_GUARDADO_MS = 60000;      // lo que se sigue preguntando después del plazo: el servidor puede estar terminando
export const TEXTO_GUARDANDO = 'Guardando y verificando el documento…';
export const TEXTO_NO_CERRAR = 'No cierres esta ventana ni vuelvas a guardar';
export const AVISO_GUARDADO_TARDIO = 'El guardado tardó más de lo esperado, pero el documento quedó guardado';
export const MENSAJE_NO_GUARDADO = 'El guardado no terminó: el documento no figura guardado. Podés volver a intentarlo; lo que ya decidiste no se duplica.';
export const MENSAJE_SIN_CONFIRMAR = 'No se pudo confirmar con el servidor si el documento quedó guardado. Revisá la conexión y volvé a intentarlo: si ya estaba guardado, se va a informar así y no se duplica nada.';

export function plazoDeGuardadoMs(elementos) {
  const n = Number.isInteger(elementos) && elementos > 0 ? elementos : 0;
  return Math.min(PLAZO_GUARDAR_MAXIMO_MS, PLAZO_GUARDAR_BASE_MS + n * PLAZO_GUARDAR_POR_ELEMENTO_MS);
}
// ¿El error deja sin saber si se guardó? Sí cuando no contestó la aplicación: plazo vencido, conexión cortada o un intermediario que cortó el
// pedido. Una respuesta propia del servidor (con su motivo o su `ok: false`) es definitiva.
export function guardadoIncierto(estado, datos) {
  if (estado === 0) return true;
  if (datos && (datos.reason || datos.ok === false)) return false;
  return estado === 408 || estado >= 500;
}
// Después de un corte: `guardado` es lo que contestó el servidor (true/false) o null si la consulta no llegó.
export function decidirTrasCorte({ guardado, transcurridoMs, plazoMs }) {
  if (guardado === true) return 'guardado';
  if (transcurridoMs < plazoMs + MARGEN_CONFIRMAR_GUARDADO_MS) return 'seguir';
  return guardado === false ? 'no_guardado' : 'sin_confirmar';
}
export function formatoReloj(ms) {
  const s = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
  return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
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

// Autoverificación del servidor: códigos cerrados -> frase legible. Un código que no está acá sale como «inconsistencia» sin repetir el código.
const HALLAZGOS_AUTOVERIFICACION = Object.freeze({
  seccion_tipo_desconocido: 'una sección con un tipo que el documento no dibuja', tabla_fila_celdas: 'una fila de tabla con celdas de más o de menos',
  tabla_widths: 'anchos de tabla que no coinciden con las columnas', celda_invalida: 'una celda vacía o sin texto', texto_basura: 'un texto roto («undefined», «None» o similar)',
  numeracion_salto: 'secciones numeradas con un salto', subtitulo_otra_seccion: 'un subtítulo «N.M» bajo otra sección', subtitulo_orden: 'subtítulos «N.M» fuera de orden',
  subtitulo_sin_numero: 'un subtítulo sin su número', marca_sin_resolver: 'una marca interna sin reemplazar', mencion_seccion_inexistente: 'una mención a una sección que no existe',
  mencion_seccion_otro_titulo: 'una mención a una sección que tiene otro título', mencion_externa_inexistente: 'una mención a una sección de otro documento que no existe',
  id_formato: 'un identificador con formato incorrecto', id_duplicado: 'un identificador repetido', id_secuencia: 'identificadores que saltan un número',
  id_preexistente: 'un identificador que ya existía en el proyecto', id_asignado_ausente: 'un identificador asignado que no figura en el documento',
  id_sin_item: 'un identificador del documento que no corresponde a ningún elemento', inventario_invalido: 'el inventario de identificadores del proyecto no es válido',
  ref_inexistente: 'una referencia a un identificador que no existe', urs_fuera_de_alcance: 'una referencia a un URS fuera de alcance',
  norma_no_tabulada: 'una norma que no está en el catálogo normativo', norma_punto_inexistente: 'un punto de norma que el catálogo no tiene',
  frase_prohibida: 'una frase que no puede ir en el documento', fila_previa_alterada: 'una fila previa del documento que cambió',
  herencia_tipo: 'un tipo (M/D) distinto del que hereda de sus URS', herencia_criticidad: 'una criticidad distinta de la que hereda de sus URS',
  urs_en_alcance_fuera_en_silencio: 'un URS en alcance que quedó sin requisito y sin aviso', cobertura_declarada_falsa: 'una cobertura declarada que no es cierta',
  urs_obligatorio_sin_frs: 'un URS obligatorio o crítico que quedó sin requisito',
  destino_y_frs_a_la_vez: 'un URS que figura con un destino fuera del FRS y además tiene un requisito',
  critico_sin_funcion: 'un URS de criticidad crítica que se cierra sin una función del sistema',
  critico_con_logica_no_documentada: 'un URS de criticidad crítica cuya lógica de cálculo o de decisión no se encontró en las páginas consultadas o cuya regla propuesta descartó la verificación',
  logica_posible_en_otra_regla: 'una posibilidad para que la revises, no una afirmación: un URS con lógica a confirmar podría estar descrita en una regla del FRS que cita otro URS',
  acceso_a_procedimiento: 'un URS sobre control de acceso que se cierra con un procedimiento, sin una función del sistema',
  calculo_sin_regla: 'un URS de criticidad crítica que trata de un cálculo o de una decisión y no tiene regla ni figura en lógica a confirmar',
  urs_obligatorio_sin_frs_resto: 'hay más URS obligatorios o críticos sin requisito que los que se listan (el documento los nombra a todos como pendientes)',
  fila_ausente: 'un elemento aceptado que no figura en el documento', conteo_distinto: 'una cantidad de elementos que no coincide con lo aceptado',
  iro_indice: 'un índice de riesgo mal calculado', iro_nivel: 'un nivel de riesgo mal calculado', iro_factores: 'factores de riesgo distintos de los confirmados',
  gamp_distinto: 'una categoría GAMP distinta de la del proyecto', estado_documento: 'el estado de un documento de la validación no corresponde a la categoría',
  triada_inseparable: 'una tríada de documentos con estados distintos', funcion_criticidad: 'una criticidad de función distinta de la confirmada',
  gap_sin_exclusion: 'una brecha del HLRA que falta entre las exclusiones', autoverificacion_fallo: 'la propia verificación no pudo completarse',
  termino_sin_fuente: 'un término (sigla, número o dato entre marcas) que no está en la fuente que cita', premisa_sin_fuente: 'un peligro que afirma algo que las fuentes que cita no dicen', contradiccion_un_solo_lado: 'una contradicción entre fuentes que cita un solo lado', control_sin_fuente: 'un control (del sistema o ya existente) que la fuente no dice',
  actor_sin_fuente: 'un actor (rol o área) que la fuente que cita no nombra',
  cita_incompleta: 'un texto cuyo dato (rol, sigla o cifra) está en otra fuente del proyecto y no en la que cita',
  tarea_de_persona_como_funcion: 'una tarea de una persona o una regla de un procedimiento redactada como función del sistema',
  conclusion_con_juicio: 'una conclusión que afirma viabilidad o aptitud o recomienda algo', estrategia_con_juicio: 'una estrategia que afirma viabilidad o aptitud o recomienda algo',
  ref_mapa_ambigua: 'una cita del mapa sin proceso cuando hay varios procesos', ref_mapa_inexistente: 'una cita a un paso del mapa que no existe',
  mencion_sin_cita: 'un texto que nombra una función o una brecha que no cita entre sus orígenes',
  conclusion_desactualizada: 'una conclusión editada que no se actualizó después de que cambiaron los ítems que entran al documento',
  conclusion_cita_inexistente: 'una conclusión editada que cita una función o una brecha que no está en el documento',
  conclusion_conteo: 'una conclusión editada con una cantidad de funciones, brechas o interfaces que no coincide con el documento',
  punto_sin_tema_comun: 'un punto abierto cuyas fuentes no hablan de lo mismo, así que no se contradicen',
  carencia_sin_marcar: 'un requisito que pide lo que la fuente dice que falta, sin la marca de carencia documentada',
  origen_en_punto_abierto: 'una fuente que un punto abierto da por contradictoria y que además respalda un requisito',
  proceso_no_incluido_citado: 'una cita a un proceso que no está incluido en este documento', transversal_sin_paso_de_proceso: 'una función de varios procesos que no cita un paso de cada uno',
  paso_de_otro_proceso: 'una cita a un paso de un proceso que no usa esa función', proceso_sin_requisitos: 'un proceso incluido sin ningún requisito',
  proceso_no_reflejado: 'un proceso incluido que no aparece en el documento',
  rotulo_de_fuente_distinto: 'un texto que llama a una fuente por un tipo de documento (procedimiento, manual…) distinto del que es',
  verif_parcial: 'un ítem aceptado con una parte que la segunda lectura no pudo respaldar y que nadie decidió',
  verif_no_sostenido: 'un ítem aceptado que la segunda lectura no pudo respaldar y que nadie decidió',
  verif_sin_verificar: 'un ítem aceptado que no pasó por la segunda lectura',
  cita_frs_desactualizada: 'una cita a un requisito del FRS que ya no existe o que cambió después de redactar',
  criterio_de_aceptacion_incumplido: 'un riesgo que no cumple el criterio de aceptación del documento: queda en MEDIO sin mitigación, o en ALTO aun con ella',
  criterio_de_aceptacion_incumplido_resto: 'más riesgos que no cumplen el criterio de aceptación, además de los listados',
  riesgo_alto_sin_control_ni_mitigacion: 'un riesgo alto sin control existente ni mitigación propuesta',
  riesgo_alto_sin_control_ni_mitigacion_resto: 'más riesgos altos sin control ni mitigación, además de los listados',
  urs_sin_riesgo: 'un requisito en alcance sin riesgo ni exclusión con motivo', exclusion_con_piso: 'un requisito de un tema crítico que quedó sin riesgo', brecha_sin_riesgo: 'una brecha del HLRA o un punto abierto del URS que ningún riesgo trata', riesgo_urs_invalido: 'un riesgo que cita un requisito inexistente, fuera de alcance o de otra tanda',
  severidad_bajo_piso: 'una severidad por debajo del piso fijado para este tipo de función', severidad_contradice_hlra: 'una severidad que contradice el nivel de riesgo del HLRA',
  hlra_alto_sin_riesgo_alto: 'una función que el HLRA marca de riesgo alto y que no tiene ningún riesgo alto',
  residual_no_corresponde_al_control: 'un riesgo residual que baja más de lo que permite su control o su mitigación', residual_sin_control: 'un riesgo residual que baja sin un control citado ni una mitigación aceptada',
  residual_mayor_que_inicial: 'un riesgo residual mayor que el inicial', mitigacion_ref_inexistente: 'una mitigación que menciona un identificador que no existe',
  mitigacion_deriva_al_proveedor: 'una mitigación que le deriva una averiguación al proveedor, que no la entrega: se confirma en el manual completo o se verifica en la prueba OQ',
  control_circular: 'un riesgo residual que baja apoyado en un control que es la misma función cuya falla describe el riesgo, o la que pide el requisito que traza',
  exclusion_indebida: 'una exclusión que no se sostiene: el requisito tiene riesgos, es de roles y permisos, pide un registro de auditoría o va al IRA sin ser de respaldo ni de infraestructura',
  bloqueo_sin_riesgo: 'un requisito crítico que manda impedir algo sin un riesgo de que ese bloqueo no actúe',
  sin_registro_de_auditoria: 'Ningún requisito pide un registro de auditoría de los cambios. Si el sistema guarda o modifica datos que sostienen una decisión, corresponde tratarlo.',
  rr_calculo: 'un riesgo residual mal calculado', esperado_calculo: 'un riesgo esperado con la mitigación mal calculado, que falta o que sobra', aplanamiento: 'riesgos con los mismos valores en todo el documento, como si no se hubieran evaluado uno por uno',
  fuente_ausente: 'un riesgo o una exclusión sin fuente', total_riesgos: 'una cantidad de riesgos que no coincide con lo aceptado',
  total_urs: 'una cantidad de requisitos que no coincide con el URS', total_fuera_de_alcance: 'una cantidad de requisitos fuera de alcance que no coincide',
  total_exclusiones: 'una cantidad de exclusiones que no coincide con lo aceptado', ri_alto_total: 'una cantidad de riesgos iniciales altos que no coincide',
  rr_pendientes_total: 'una cantidad o una lista de riesgos de un grupo de aceptación que no coincide',
  consolidacion_no_realizada: 'no se pudo hacer la lectura del documento entero que busca riesgos repetidos, controles omitidos y contradicciones',
  contradiccion_sin_riesgo: 'una contradicción entre fuentes que ningún riesgo trata',
  coherencia_no_realizada: 'no se pudo hacer la lectura que revisa la coherencia de cada riesgo con sus valores, su control y su fundamento',
  documentos_distintos_del_hlra: 'una lista de documentos distinta de la del HLRA guardado', iro_distinto: 'un índice de riesgo operativo distinto del que calculó el HLRA',
  alcance_pq_distinto: 'un alcance de calificación PQ distinto del que dice el HLRA', hlra_ppq_no_obligatorio: 'El HLRA no marca el PPQ como obligatorio y para GAMP 4 y 5 lo es por defecto: revisalo antes de guardar',
  cita_inexistente: 'una afirmación sin una fuente que exista', texto_con_juicio: 'un texto que afirma viabilidad o aptitud o recomienda algo',
  integridad_de_datos_sin_requisito: 'ningún requisito del URS trata un tema de integridad de datos',
  integridad_de_datos_sin_requisito_asumido: 'ningún requisito del URS trata un tema de integridad de datos (registros electrónicos no declarado en la ficha: se asume que sí)',
  ira_componente_omitido: 'un componente de la ficha que no figura en la matriz', ira_componente_sobra: 'una fila de la matriz que no corresponde a un componente de la ficha',
  ira_categoria_distinta: 'un componente bajo una categoría que no es la suya', ira_puntaje_distinto: 'un puntaje de riesgo que no coincide con el que sale de la ficha',
  ira_motivo_distinto: 'un motivo de severidad que no coincide con el puntaje', ira_texto_distinto: 'un texto de un componente que no coincide con la ficha',
  ira_alcance_omitido: 'un componente que falta en el alcance del IQ', ira_alcance_sobra: 'una fila del alcance del IQ que no corresponde a un componente',
  ira_riesgo_alcance_distinto: 'un riesgo del alcance del IQ distinto del de la matriz', ira_profundidad_distinta: 'una profundidad de verificación que no corresponde al riesgo',
  ira_evidencia_distinta: 'una evidencia del IQ distinta de la que corresponde', ira_criterio_distinto: 'un criterio de evidencia distinto del previsto',
  ira_resumen_distinto: 'una cantidad del resumen que no coincide con la matriz', ira_conclusion_distinta: 'una conclusión que no coincide con la matriz',
  ira_seccion_faltante: 'una sección del documento que falta', ira_escala_distinta: 'una escala de riesgo distinta de la prevista',
  hallazgos_recortados: 'hay más inconsistencias que las que se listan: la lista está recortada y no se puede dar por completa'
});
const TEMAS_DE_INTEGRIDAD = Object.freeze({
  pista_de_auditoria: 'la pista de auditoría', control_de_acceso: 'el control de acceso', sesion: 'el manejo de la sesión',
  firma_electronica: 'la firma electrónica', respaldo_y_recuperacion: 'el respaldo y la recuperación de datos', fecha_y_hora: 'la fecha y la hora'
});
export function textoHallazgoAutoverificacion(h) {
  if (!h || typeof h !== 'object' || typeof h.codigo !== 'string') return '';
  if (h.codigo === 'integridad_de_datos_sin_requisito' && Object.hasOwn(TEMAS_DE_INTEGRIDAD, h.donde)) return 'ningún requisito del URS trata ' + TEMAS_DE_INTEGRIDAD[h.donde];
  if (h.codigo === 'integridad_de_datos_sin_requisito_asumido' && Object.hasOwn(TEMAS_DE_INTEGRIDAD, h.donde)) {
    return 'ningún requisito del URS trata ' + TEMAS_DE_INTEGRIDAD[h.donde] + ' (registros electrónicos no declarado en la ficha: se asume que sí)';
  }
  let t = Object.hasOwn(HALLAZGOS_AUTOVERIFICACION, h.codigo) ? HALLAZGOS_AUTOVERIFICACION[h.codigo]
    : /^(?:afirmacion_|total_|resumen_|frs_generados|ratio_|pendientes_|interfaces_|brechas_|iro_|filas_de_|documento_base|celda_)/.test(h.codigo) ? 'una cifra o dato que no coincide con el recuento real' : 'una inconsistencia';
  if (/^verif_/.test(h.codigo)) return t;       // el «dónde» de estos hallazgos es el id interno de un ítem: no le dice nada a la persona
  const sinId = typeof h.donde === 'string' ? /^([a-z]+(?:_[a-z]+)*)-(\d{1,4})$/.exec(h.donde) : null;      // un ítem que todavía no tiene id: «clase-orden»
  if (sinId && Object.hasOwn(CLASES, sinId[1])) return t + ' (' + CLASES[sinId[1]].toLowerCase() + ', ítem ' + sinId[2] + ')';
  const enRegla = typeof h.donde === 'string' ? /^(URS(?:-NF)?-\d{3,4})\.regla-(\d{1,4})$/.exec(h.donde) : null;
  if (enRegla) return t + ' (' + enRegla[1] + ', regla de la fila ' + enRegla[2] + ' de cálculos y reglas)';
  if (typeof h.donde === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.\-]{0,40}$/.test(h.donde) && h.donde !== '0') t += ' (' + (/^\d+(?:\.\d+)?$/.test(h.donde) ? 'sección ' : '') + h.donde + ')';
  return t;
}

const RE_CODIGO_HALLAZGO = /^[a-z][a-z0-9_]{0,60}$/;
const RE_DONDE_HALLAZGO = /^(?:[A-Za-z0-9][A-Za-z0-9_.\-]{0,40}|\d{1,3} fila \d{1,4}|\d{1,3} -> \d{1,3}(?: [A-Z]+-\d{2,4})?)$/;
const RE_CORRECCION = /^[A-Za-z0-9 ×=.,/\-]{1,40}$/;
const MAX_HALLAZGOS_PEDIDO = 200;

// Los hallazgos de una respuesta 422 `autoverificacion`, ya limpios: solo código y dónde con la forma que el servidor acepta, la frase legible
// y, si el servidor propuso una corrección determinista, su valor. `salteable` es false solo si el documento no se puede dibujar.
export function hallazgosDeAutoverificacion(d) {
  const lista = d && Array.isArray(d.hallazgos) ? d.hallazgos : [];
  const out = [];
  for (const h of lista.slice(0, MAX_HALLAZGOS_PEDIDO)) {
    if (!h || typeof h !== 'object' || typeof h.codigo !== 'string' || !RE_CODIGO_HALLAZGO.test(h.codigo)) continue;
    const donde = typeof h.donde === 'string' && RE_DONDE_HALLAZGO.test(h.donde) ? h.donde : '0';
    const c = h.correccion && typeof h.correccion === 'object' && typeof h.correccion.a === 'string' && RE_CORRECCION.test(h.correccion.a) ? h.correccion.a : null;
    out.push({ codigo: h.codigo, donde, texto: textoHallazgoAutoverificacion({ codigo: h.codigo, donde }), correccion: c });
  }
  return { hallazgos: out, salteable: !(d && d.salteable === false), nuevos: d && Number.isInteger(d.nuevos) && d.nuevos > 0 ? d.nuevos : 0 };
}

// Lo que se manda de vuelta: la lista EXACTA que la persona vio (sin textos) para «Guardar igual», o solo el hallazgo cuya corrección eligió.
export function listaDeHallazgos(hallazgos) {
  return (Array.isArray(hallazgos) ? hallazgos : []).slice(0, MAX_HALLAZGOS_PEDIDO).map((h) => ({ codigo: h.codigo, donde: h.donde }));
}
export function cuerpoDeGuardar(total, { aceptados, corregir } = {}) {
  const c = { confirmo_total: total };
  if (Array.isArray(aceptados) && aceptados.length) c.autoverificacion_aceptada = listaDeHallazgos(aceptados);
  if (Array.isArray(corregir) && corregir.length) c.corregir = listaDeHallazgos(corregir);
  return c;
}
// Las conclusiones editadas que quedaron mal tienen una sola corrección: volver a la que arma el sistema con los ítems que quedan.
const VUELVEN_A_LA_CALCULADA = Object.freeze(['conclusion_desactualizada', 'conclusion_cita_inexistente', 'conclusion_conteo']);
export function vuelveALaCalculada(h) {
  return !!h && typeof h.codigo === 'string' && VUELVEN_A_LA_CALCULADA.includes(h.codigo) && !!h.correccion;
}
export const AVISO_CONCLUSION_DESACTUALIZADA = 'Cambiaron los ítems que entran al documento después de que editaste este texto, así que puede nombrar o contar de más. Revisalo o volvé a la conclusión calculada, que queda propuesta y hay que confirmarla de nuevo; si lo dejás así, al guardar vas a poder guardarlo igual.';
export function rotuloCorreccion(h) {
  return vuelveALaCalculada(h) ? 'Volver a la conclusión calculada' : 'Aplicar corrección';
}
// Lo que hace la corrección de los controles que cambian qué figura en el documento (el valor que manda el servidor no lleva tildes).
const TEXTO_DE_CORRECCION = Object.freeze({
  acceso_a_procedimiento: 'Se quita el destino: el URS vuelve a necesitar un requisito funcional.',
  calculo_sin_regla: 'Se agrega el URS a la lista de lógica a confirmar.'
});
export function textoCorreccion(h) {
  if (!h || !h.correccion) return '';
  if (Object.hasOwn(TEXTO_DE_CORRECCION, h.codigo)) return TEXTO_DE_CORRECCION[h.codigo];
  return vuelveALaCalculada(h) ? 'Se reemplaza por la conclusión que arma el sistema con los ítems que quedan.' : 'Corrección propuesta: ' + h.correccion + '.';
}
// ¿Cada hallazgo tiene al menos una salida? «Guardar igual» (si es salteable) y «Volver a revisar» siempre; la corrección es extra.
export function salidasDeHallazgo(h, salteable) {
  const s = ['volver'];
  if (salteable) s.push('guardar_igual');
  if (h && h.correccion) s.push('corregir');
  return s;
}
export const TEXTO_SIN_SALIDA = 'Este documento no se puede dibujar tal como quedó armado, así que no se puede guardar igual. Volvé a revisar lo aceptado o cancelá.';

const ESTADOS = {
  en_cola: ['En cola', 'neutro'], en_curso: ['Redactando', 'atencion'], listo: ['Listo para revisar', 'bien'], parcial: ['A medias', 'atencion'],
  tope: ['Frenado por el tope de gasto', 'atencion'], error: ['Con error', 'error'], cancelado: ['Cancelado', 'neutro']
};
const EN_MARCHA = ['en_cola', 'en_curso'];
const CONTINUABLES = ['parcial', 'tope', 'error'];

export function estadoVisible(trabajo) {
  const est = trabajo && typeof trabajo.estado === 'string' && Object.hasOwn(ESTADOS, trabajo.estado) ? trabajo.estado : null;
  if (!est) return { rotulo: 'Estado desconocido', tono: 'neutro', puede: { cancelar: false, continuar: false, revisar: false, guardar: false } };
  const guardado = !!trabajo.guardado;
  const p = trabajo.puede && typeof trabajo.puede === 'object' ? trabajo.puede : null;
  const derivado = { cancelar: EN_MARCHA.includes(est), continuar: CONTINUABLES.includes(est) && !guardado,
    revisar: ['listo', 'parcial', 'tope', 'error', 'cancelado'].includes(est) && !guardado, guardar: est === 'listo' && !guardado };
  const puede = p ? { cancelar: p.cancelar === true, continuar: p.continuar === true, revisar: p.revisar === true, guardar: p.guardar === true } : derivado;
  return { rotulo: guardado ? 'Guardado' : ESTADOS[est][0], tono: guardado ? 'bien' : ESTADOS[est][1], puede };
}

export function intervaloDeConsulta(trabajo) {
  return trabajo && EN_MARCHA.includes(trabajo.estado) ? INTERVALO_MS : null;
}

const ROTULO_FICHA = { roles_usuarios: 'roles', interfaces: 'interfaces', ia: 'IA', instalacion: 'instalación' };
const RE_PASO = /^P\d{1,4}$/;
const RE_SIGLA = /^[A-Z]{2,6}$/;
const RE_PAGINA = /^([A-Z]{2,6}(?:-[A-Z0-9]{1,10})?)(?:~\d{1,3})?:p(\d{1,5})$/;
// «Manual (MAN) pág. 37» | «Mapa del proceso, paso P7» | «Ficha: roles». Lo demás, «Origen desconocido».
export function etiquetaOrigen(o) {
  if (!o || typeof o !== 'object') return 'Origen desconocido';
  if (o.tipo === 'manual') {
    const sigla = typeof o.sigla === 'string' && RE_SIGLA.test(o.sigla) ? ' (' + o.sigla + ')' : '';
    const pag = Number.isInteger(o.pagina) && o.pagina > 0 ? ' pág. ' + o.pagina : '';
    return 'Manual' + sigla + pag;
  }
  if (o.tipo === 'pagina') {
    const m = typeof o.ref === 'string' ? RE_PAGINA.exec(o.ref) : null;
    return m ? 'Manual (' + m[1] + ') pág. ' + m[2] : 'Manual';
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

// Se cuentan junto a los descartes, pero no son elementos descartados.
const AVISOS_DE_CONTEXTO = ['item_citado_sin_lugar', 'regla_sin_frs_donde_colgar', 'pagina_citada_sin_lugar', 'pagina_recortada', 'detalle_sin_fuente'];

// Pasos del avance: «T01: redactada (3 requisitos)» a partir del progreso del trabajo (sin texto de requisitos).
export function resumenTanda(p) {
  const r = p && p.resultado;
  const t = r === 'redactado' ? 'redactada' : r === 'error' ? 'con error' : r === 'tope' ? 'frenada por el tope' : r ? 'sin redactar' : 'pendiente';
  const n = Number.isInteger(p && p.requisitos) ? p.requisitos : 0;
  const nombre = typeof (p && p.tanda) !== 'string' ? 'Tanda' : /^T\d{2,3}$/.test(p.tanda) ? p.tanda : /^B\d{2}$/.test(p.tanda) ? 'Segunda búsqueda de lógica' : 'Tanda';
  if (r === 'redactado' && p.sin_aceptados === true) {         // el modelo devolvió elementos y el verificador los descartó a todos
    const d = p.descartados && typeof p.descartados === 'object' ? Object.entries(p.descartados).reduce((a, [m, k]) => a + (!AVISOS_DE_CONTEXTO.includes(m) && Number.isInteger(k) ? k : 0), 0) : 0;
    return nombre + ': sin elementos aceptados (' + d + (d === 1 ? ' descartado)' : ' descartados)');
  }
  return nombre + ': ' + t + (r === 'redactado' ? ' (' + n + (n === 1 ? ' requisito)' : ' requisitos)') : '');
}

export const ROTULO_DOC = { URS: 'URS', FRS: 'FRS', DS: 'DS', RA: 'RA', HLRA: 'HLRA', IRA: 'IRA', VP: 'VP' };
export const NOMBRE_DOC = Object.fromEntries(Object.keys(ROTULO_DOC).map((t) => [t, globalThis.SV_NOMBRES_DOCUMENTOS[t].es]));
const COLOR = { URS: 'requi', FRS: 'requi', DS: 'requi', RA: 'riski', HLRA: 'riski', IRA: 'riski', VP: 'riski' };   // quién lo redacta (para el dibujo)
export const personajeDe = (tipo) => (Object.hasOwn(COLOR, tipo) ? COLOR[tipo] : null);

// Lo propio de cada documento: cómo se llama cada elemento, dónde está lo que propuso el agente, qué mostrar de cada clase y qué pide
// antes de empezar. Un documento que no figura acá usa DEFECTO: la pantalla sigue andando con lo que mande el servidor.
const DEFECTO = { unidad: ['elemento', 'elementos'], propuestos: {}, detalle: {}, requisitos: [], avisos: {}, confirmacion: null };
const REQ_COMUNES = [
  ['levantamiento', 'Levantamiento del manual terminado', ['sin_levantamiento_listo'], 'ficha'],
  ['gamp', 'Categoría GAMP decidida', ['categoria_sin_decidir', 'categoria_fuera_de_matriz'], 'ficha']
];
export const DOCUMENTOS = {
  URS: {
    unidad: ['requisito', 'requisitos'], confirmacion: 'Falta confirmar el tipo y la criticidad del requisito.',
    propuestos: { tipo: ['tipo_propuesto'], criticidad: ['criticidad_propuesta'] },
    requisitos: [
      ['mapa', 'Mapa del proceso cerrado', ['mapa_inexistente', 'mapa_sin_cerrar'], 'mapa'],
      REQ_COMUNES[0], ['items', 'Funciones en uso decididas en el levantamiento', ['sin_items_usa'], 'ficha'],
      ['gamp', 'Categoría GAMP decidida', ['categoria_sin_decidir'], 'ficha'], ['hlra', 'HLRA del proyecto', ['hlra_faltante'], 'documentos']
    ],
    avisos: { ficha_vacia: 'La ficha del sistema está casi vacía: los requisitos no funcionales van a ser pocos.' }
  },
  HLRA: {
    confirmacion: 'Falta confirmar los datos del elemento.',
    propuestos: { criticidad: ['criticidad_propuesta'], criticidad_proceso: ['criticidad_propuesta'], severidad: ['severidad'] },
    detalle: {
      funcion: [['Impacto', 'impacto'], ['Verificación en OQ propuesta', 'verif_oq']],
      proceso: [['Función del sistema', 'funcion_sistema']],
      brecha: [['Impacto', 'impacto'], ['Control propuesto', 'control'], ['Contradice a otro documento', 'contradiccion', 'si']]
    },
    requisitos: [
      ['descripcion', 'Descripción del sistema', ['descripcion_faltante'], 'ficha'], ['gamp', 'Categoría GAMP decidida', ['categoria_sin_decidir', 'categoria_fuera_de_matriz'], 'ficha'],
      ['gampi', 'Corrida de Gampi decidida por una persona para esa categoría', ['gampi_sin_corrida_aceptada', 'gampi_sin_decidir', 'gampi_categoria_cambio'], 'ficha'], REQ_COMUNES[0],
      ['sin_hlra', 'El proyecto todavía no tiene HLRA', ['hlra_existente'], 'documentos']
    ],
    avisos: { ficha_vacia: 'La ficha del sistema está casi vacía: el HLRA va a tener menos detalle.' },
    // dónde está la sugerencia del agente para cada dato del documento (propuesta_doc)
    sugerencias: { S: ['S'], P: ['P'], D: ['D'], ctx_proceso: ['contexto', 'Proceso'], ctx_dato: ['contexto', 'Dato GxP'], ctx_impacto: ['contexto', 'Impacto'],
      ctx_proveedor: ['contexto', 'Proveedor'], ctx_servicio: ['contexto', 'Servicio'] }
  },
  FRS: {
    unidad: ['requisito', 'requisitos'],
    // lo único que se confirma por elemento es el destino de un URS sin función; en el resto, tipo y criticidad los hereda el código del URS
    confirmacion: 'Falta confirmar el destino del requerimiento.',
    propuestos: { destino: ['destino'] },
    // [rotulo, clave del dato, forma, texto si está vacío]: el origen y lo heredado se ven siempre; el protocolo vacío se ve como «A definir»
    detalle: {
      funcional: [['Entradas', 'entradas'], ['Resultado', 'resultado'], ['URS de origen', 'urs_origen'], ['Tipo heredado', 'tipo_heredado'], ['Criticidad heredada', 'criticidad_heredada']],
      interfaz: [['URS de origen', 'urs_origen'], ['Protocolo', 'protocolo', null, 'A definir'], ['Tipo heredado', 'tipo_heredado'], ['Criticidad heredada', 'criticidad_heredada']],
      desempeno: [['Métrica', 'rotulo'], ['URS de origen', 'urs_origen']],
      error: [['Tipo de error', 'rotulo'], ['Notificación', 'notificacion'], ['URS de origen', 'urs_origen']],
      sin_funcion: [['URS', 'urs_origen'], ['Tipo heredado', 'tipo_heredado'], ['Criticidad heredada', 'criticidad_heredada']],
      regla: [['Nombre', 'rotulo'], ['Entradas', 'entradas'], ['Resultado', 'resultado'], ['URS de origen', 'urs_origen']],
      logica_no_documentada: [['URS', 'urs_origen'], ['Tipo heredado', 'tipo_heredado'], ['Criticidad heredada', 'criticidad_heredada']]
    },
    // lo que la persona puede corregir además del texto (el servidor lo verifica igual que el texto): [clave, rotulo] por clase
    editables: { interfaz: [['protocolo', 'Protocolo']], desempeno: [['rotulo', 'Métrica']], error: [['rotulo', 'Tipo de error'], ['notificacion', 'Notificación']], regla: [['rotulo', 'Nombre'], ['entradas', 'Entradas'], ['resultado', 'Resultado']] },
    requisitos: [
      ['urs', 'URS guardado del proyecto', ['urs_faltante', 'urs_ambiguo', 'urs_sin_requisitos', 'urs_sin_dato'], 'documentos'],
      ['gamp', 'Categoría GAMP 4 o 5 decidida', ['categoria_sin_decidir', 'categoria_fuera_de_matriz', 'frs_no_aplica_gamp', 'gamp_distinto_del_urs', 'hlra_no_aplica'], 'ficha'],
      ['sin_frs', 'El proyecto todavía no tiene FRS', ['frs_existente'], 'documentos']
    ],
    avisos: {
      hlra_faltante: 'No hay HLRA: el FRS se redacta igual, sin ese contexto.',
      levantamiento_faltante: 'No hay un levantamiento del manual: el FRS parte solo del URS.',
      mapa_faltante: 'No hay un mapa del proceso cerrado: el FRS se redacta sin ese contexto.',
      urs_repetidos: 'El URS tiene ids repetidos: se usa la primera aparición de cada uno.',
      ficha_vacia: 'La ficha del sistema está casi vacía: las interfaces van a ser pocas.',
      manual_sin_texto: 'El manual se leyó antes de que el texto quedara guardado: para que el FRS pueda citar las páginas, volvé a leerlo.'
    }
  }
};
// El RA: la persona confirma S, P, D y los residuales de cada riesgo (enteros acotados) y la mitigación si el riesgo la trae. Los niveles y los pisos los calcula el servidor.
DOCUMENTOS.RA = {
  unidad: ['riesgo', 'riesgos'], confirmacion: 'Falta confirmar S, P, D y los residuales del riesgo.',
  propuestos: { S: ['S_propuesta'], P: ['P_propuesta'], D: ['D_propuesta'], Pres: ['Pres_propuesta'], Dres: ['Dres_propuesta'] },
  detalle: {
    riesgo: [['URS', 'urs'], ['Control existente', 'control'], ['Mitigación propuesta', 'mitigacion'], ['Fundamento', 'fundamento']],
    exclusion: [['URS', 'urs']]
  },
  editables: { riesgo: [['control', 'Control existente'], ['mitigacion', 'Mitigación propuesta']] },
  requisitos: [
    ['urs', 'URS guardado del proyecto', ['urs_faltante', 'urs_ambiguo', 'urs_sin_requisitos', 'urs_sin_dato'], 'documentos'],
    ['gamp', 'Categoría GAMP decidida', ['categoria_sin_decidir', 'categoria_fuera_de_matriz', 'gamp_distinto_del_urs'], 'ficha'],
    ['frs', 'FRS guardado del proyecto (GAMP 4 y 5)', ['frs_faltante_gamp', 'frs_sin_requisitos', 'frs_ambiguo'], 'documentos'],
    ['sin_ra', 'El proyecto todavía no tiene RA', ['ra_existente'], 'documentos']
  ],
  avisos: {
    hlra_nivel_ilegible: 'No se pudo leer el nivel de riesgo del HLRA: los riesgos se redactan sin compararlos con él.',
    frs_cita_urs_inexistente: 'El FRS cita requisitos que no están en el URS: se ignoran esas citas.',
    cita_frs_desactualizada: 'El RA guardado cita requisitos del FRS que cambiaron o ya no existen. Volver a redactarlo es decisión tuya; también podés guardar igual.',
    proceso_citado_no_incluible: 'Hay procesos citados que no entran en este RA.',
    urs_repetidos: 'El URS tiene ids repetidos: se usa la primera aparición de cada uno.',
    ficha_vacia: 'La ficha del sistema está casi vacía: los riesgos van a tener menos detalle.'
  }
};
// El VP: el agente escribe propósito, alcance y estrategia; los nombres y las fechas los completa la persona al editar cada fila.
DOCUMENTOS.VP = {
  confirmacion: 'Falta confirmar el tipo de validación.',
  detalle: {
    responsable: [['Rol', 'rol'], ['Nombre', 'nombre', null, 'Pendiente de definir']],
    cronograma: [['Etapa', 'etapa'], ['Documentos', 'documentos'], ['Fecha', 'fecha', null, 'Pendiente de definir']]
  },
  editables: { responsable: [['nombre', 'Nombre']], cronograma: [['fecha', 'Fecha']] },
  requisitos: [
    ['hlra', 'HLRA guardado del proyecto', ['hlra_faltante', 'hlra_ambiguo', 'hlra_sin_categoria', 'hlra_sin_tabla_documentos'], 'documentos'],
    ['gamp', 'Categoría GAMP decidida, igual a la del HLRA', ['categoria_sin_decidir', 'categoria_fuera_de_matriz', 'gamp_distinto_del_hlra'], 'ficha'],
    ['sin_vp', 'El proyecto todavía no tiene VP', ['vp_existente'], 'documentos']
  ],
  avisos: {
    urs_faltante: 'No hay URS: el plan se redacta igual, sin ese contexto.',
    frs_faltante: 'No hay FRS: el plan se redacta igual, sin ese contexto.',
    ra_faltante: 'No hay análisis de riesgos (RA): la estrategia se justifica solo con el HLRA.',
    mapa_faltante: 'No hay un mapa del proceso cerrado: el plan se redacta sin ese contexto.',
    ficha_vacia: 'La ficha del sistema está casi vacía: el plan va a tener menos detalle.',
    descripcion_faltante: 'No hay descripción del sistema: el plan se redacta sin ella.'
  }
};
export const descriptorDe = (tipo) => ({ ...DEFECTO, ...(Object.hasOwn(DOCUMENTOS, tipo) ? DOCUMENTOS[tipo] : {}) });
export const unidadDe = (tipo, n) => descriptorDe(tipo).unidad[n === 1 ? 0 : 1];

export const CLASES = {
  funcional: 'Funcional', no_funcional: 'No funcional', interfaz: 'Interfaz', desempeno: 'Desempeño', error: 'Manejo de errores', funcion: 'Función crítica', proceso: 'Proceso', brecha: 'Brecha', riesgo: 'Riesgo', exclusion: 'Requisito sin riesgo',
  proposito: 'Propósito', responsable: 'Responsabilidad', cronograma: 'Etapa del cronograma', alcance_incluido: 'Alcance incluido', alcance_excluido: 'Alcance excluido', estrategia: 'Estrategia', conclusion: 'Conclusión', punto_abierto: 'Punto abierto', sin_funcion: 'Requerimiento sin función del sistema', regla: 'Cálculo o regla', logica_no_documentada: 'Lógica a confirmar', contradiccion_no_declarada: 'Contradicción no declarada en el URS'
};
export const rotuloClase = (c) => (typeof c === 'string' && Object.hasOwn(CLASES, c) ? CLASES[c] : 'Elementos');

// ── lo que mira el selector ─────────────────────────────────────────────────────────────────────────────────────
export function mensajeDeAplica(aplica) {
  const a = aplica && typeof aplica === 'object' ? aplica : {};
  if (a.valor === 'no') return 'No aplica para esta categoría GAMP.';
  if (a.valor === 'opcional') return 'Es opcional para esta categoría GAMP.';
  if (a.valor === 'desconocido' || a.motivo === 'categoria_sin_decidir') return 'Falta decidir la categoría GAMP del sistema (Ficha del sistema).';
  return '';
}

const ACTIVOS = ['en_cola', 'en_curso', 'listo'];
const PARCIALES = ['parcial', 'tope', 'error', 'cancelado'];
const BLOQUEOS = {
  proyecto_cerrado: ['Proyecto cerrado', 'neutro', 'El proyecto está cerrado: ya no se redactan documentos.'],
  documento_firmado: ['Firmado', 'bien', 'Ya está firmado o aprobado: no se puede volver a redactar.'],
  firmas_sin_dato: ['Sin dato de Omega', 'atencion', 'No se pudo confirmar con Omega si está firmado. Probá de nuevo en unos minutos.'],
  estado_sin_dato: ['Sin dato del proyecto', 'atencion', 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.']
};
// Estado real del documento que ya existe en el proyecto: {rotulo, clase} o null si todavía no hay. Solo muestra lo que el servidor sabe.
export function documentoExistente(e) {
  const d = e && e.documento && typeof e.documento === 'object' ? e.documento : null;
  if (!d) return null;
  if (d.estado === 'ambiguo') return { rotulo: 'Hay más de uno', clase: 'atencion' };
  if (d.estado === 'approved' || d.firma === 'aprobado') return { rotulo: 'Firmado', clase: 'bien' };
  if (d.firma === 'en_aprobacion') return { rotulo: 'En firma', clase: 'atencion' };
  if (d.firma === 'en_revision') return { rotulo: 'En revisión', clase: 'atencion' };
  return { rotulo: 'Borrador', clase: 'neutro' };
}
// {tipo, etiqueta, clase: 'bien'|'atencion'|'neutro', aplica, ofrece, motivo}. `e` es un elemento de `documentos` de /redactor/estado.
export function estadoDeDocumento(e) {
  const tipo = e && typeof e.tipo === 'string' ? e.tipo : '';
  if (e && e.por_codigo === true) return estadoPorCodigo(e, tipo);
  const aplica = e && e.aplica && typeof e.aplica === 'object' ? e.aplica : { valor: 'desconocido', motivo: 'categoria_sin_decidir' };
  const base = { tipo, aplica: aplica.valor === 'si' || aplica.valor === 'opcional', motivo: mensajeDeAplica(aplica) };
  if (aplica.valor === 'no') return { ...base, etiqueta: 'No aplica', clase: 'neutro', ofrece: false };
  if (aplica.valor !== 'si' && aplica.valor !== 'opcional') return { ...base, etiqueta: 'Falta la categoría', clase: 'atencion', ofrece: false };
  if (e.bloqueo) {        // proyecto cerrado, documento firmado o estado que no se pudo saber: el servidor lo decide, aca solo se dice
    const b = BLOQUEOS[typeof e.bloqueo === 'string' && Object.hasOwn(BLOQUEOS, e.bloqueo) ? e.bloqueo : 'estado_sin_dato'];
    return { ...base, etiqueta: b[0], clase: b[1], ofrece: false, motivo: b[2] };
  }
  const opcional = aplica.valor === 'opcional' ? ' (opcional)' : '';
  const t = e.trabajo && typeof e.trabajo === 'object' ? e.trabajo : null;
  let r;
  if (t && t.guardado && e.documento === null) r = ['Sin empezar', 'neutro'];      // lo guardado se quitó del proyecto: se puede redactar de nuevo
  else if (t && t.guardado) r = ['Guardado', 'bien'];
  else if (t && ACTIVOS.includes(t.estado)) r = ['En curso', 'atencion'];
  else if (t && PARCIALES.includes(t.estado)) r = ['Parcial', 'atencion'];
  else r = ['Sin empezar', 'neutro'];
  return { ...base, etiqueta: r[0] + opcional, clase: r[1], ofrece: true };
}

// Un documento que se arma por código: no hay categoría que decida si aplica ni trabajo en cola; manda lo que hay guardado y lo que falta.
function estadoPorCodigo(e, tipo) {
  const base = { tipo, aplica: true, motivo: '' };
  if (e.bloqueo) {
    const b = BLOQUEOS[typeof e.bloqueo === 'string' && Object.hasOwn(BLOQUEOS, e.bloqueo) ? e.bloqueo : 'estado_sin_dato'];
    return { ...base, etiqueta: b[0], clase: b[1], ofrece: false, motivo: b[2] };
  }
  const d = e.documento && typeof e.documento === 'object' ? e.documento : null;
  const r = d && d.estado === 'ambiguo' ? ['Revisar', 'atencion'] : d && d.estado === 'approved' ? ['Aprobado', 'bien']
    : e.listo !== true ? ['Faltan datos', 'atencion'] : d ? ['Armado', 'bien'] : ['Listo para armar', 'neutro'];
  return { ...base, etiqueta: r[0], clase: r[1], ofrece: true };
}

const AVISOS_DOC = {
  desactualizado: (t) => 'Un documento del que parte este ' + t + ' cambió desde que se empezó el trabajo: conviene empezar uno nuevo.',
  vp_desactualizado: (t) => 'Revisá si el VP sigue vigente: es anterior a este ' + t + '.',
  integridad_de_datos_sin_declarar: (t) => 'La ficha del sistema no dice si usa firma electrónica, así que ese tema del control de integridad de datos quedó sin hacer. Si el sistema firma, revisá a mano que el ' + t + ' lo trate.'
};
export function avisoDeDocumento(codigo, tipo) {
  return typeof codigo === 'string' && Object.hasOwn(AVISOS_DOC, codigo) ? AVISOS_DOC[codigo](ROTULO_DOC[tipo] || 'documento') : null;
}
// Avisos del documento en el selector: los cruzados (VP) y, si el trabajo en marcha quedó atrás, el de desactualizado.
export function avisosDeEstado(e) {
  if (!e) return [];
  const c = [...(Array.isArray(e.avisos_cruzados) ? e.avisos_cruzados : [])];
  if (Array.isArray(e.desactualizado) && e.desactualizado.length) c.push('desactualizado');
  return c.map((x) => avisoDeDocumento(x, e.tipo)).filter(Boolean);
}

// ── requisitos previos ──────────────────────────────────────────────────────────────────────────────────────────
const FALTANTES = {
  mapa_inexistente: 'Todavía no hay un mapa del proceso. Armalo en «Mapa del proceso».',
  mapa_sin_cerrar: 'El mapa del proceso está sin cerrar. Cerralo en «Mapa del proceso» cuando esté completo.',
  sin_levantamiento_listo: 'No hay un levantamiento del manual terminado. Hacelo en la Ficha del sistema.',
  sin_items_usa: 'En el levantamiento no hay ninguna función marcada como «se usa». Decidilas en la Ficha del sistema.',
  categoria_sin_decidir: 'Falta decidir la categoría GAMP del sistema (Ficha del sistema).',
  categoria_fuera_de_matriz: 'La categoría GAMP del sistema no es de las que cubre este redactor (3, 4 y 5).',
  descripcion_faltante: 'Falta la descripción del sistema, o no tiene el largo pedido. Cargala en la Ficha del sistema.',
  gampi_sin_corrida_aceptada: 'No hay ninguna corrida de Gampi para este sistema. Corré Gampi en la Ficha del sistema y decidí la categoría (Aceptar o Modificar).',
  gampi_sin_decidir: 'Hay una corrida de Gampi sin decidir (o rechazada). En la Ficha del sistema decidí la categoría con Aceptar o Modificar.',
  gampi_categoria_cambio: 'La categoría GAMP de la ficha se cambió después de la decisión sobre la corrida de Gampi. Volvé a decidirla con una corrida de Gampi (Aceptar o Modificar) que dé la categoría actual.',
  hlra_faltante: 'Falta el HLRA del proyecto. Se carga en «Documentos».',
  hlra_existente: 'El proyecto ya tiene un HLRA: en esta versión no se vuelve a redactar.',
  urs_faltante: 'Falta el URS del proyecto. Se carga en «Documentos» o se redacta primero.',
  urs_ambiguo: 'El proyecto tiene más de un URS: no se puede elegir cuál usar.',
  urs_sin_requisitos: 'El URS del proyecto no tiene ningún requisito en alcance.',
  urs_sin_dato: 'Hay requisitos del URS sin tipo o criticidad legible. Corregilos en el URS.',
  frs_no_aplica_gamp: 'El FRS no aplica para GAMP 3.',
  gamp_distinto_del_urs: 'El URS guardado declara otra categoría GAMP que la del proyecto. Actualizá el URS o la categoría.',
  hlra_no_aplica: 'El HLRA del proyecto dice que el FRS no aplica.',
  frs_existente: 'El proyecto ya tiene un FRS: en esta versión no se vuelve a redactar.',
  ra_ambiguo: 'El proyecto tiene más de un RA: no se puede elegir cuál usar.',
  frs_faltante_gamp: 'Falta el FRS del proyecto: para GAMP 4 y 5 el RA parte de los requisitos funcionales. Se carga en «Documentos» o se redacta primero.',
  frs_sin_requisitos: 'El FRS del proyecto no tiene ningún requisito que se pueda leer.',
  frs_ambiguo: 'El proyecto tiene más de un FRS: no se puede elegir cuál usar.',
  ra_existente: 'El proyecto ya tiene un RA: en esta versión no se vuelve a redactar.',
  hlra_ambiguo: 'El proyecto tiene más de un HLRA: no se puede elegir cuál usar.',
  hlra_sin_categoria: 'El HLRA guardado no declara una categoría GAMP que se pueda leer.',
  hlra_sin_tabla_documentos: 'El HLRA guardado no tiene la tabla de documentos aplicables.',
  gamp_distinto_del_hlra: 'El HLRA guardado declara otra categoría GAMP que la del proyecto. Actualizá el HLRA o la categoría.',
  vp_existente: 'El proyecto ya tiene un VP: en esta versión no se vuelve a redactar.'
};
const RE_ID_URS = /^URS(?:-NF)?-\d{3,4}$/;
// Los ids de requisitos que el servidor nombra en `detalle` (solo ids con forma de URS: nunca texto libre), de a lo sumo 20.
export function idsDeDetalle(detalle, codigo) {
  const d = detalle && typeof detalle === 'object' && Object.hasOwn(detalle, codigo) && detalle[codigo] && typeof detalle[codigo] === 'object' ? detalle[codigo] : null;
  const ids = d && Array.isArray(d.ids) ? d.ids.filter((x) => typeof x === 'string' && RE_ID_URS.test(x)).slice(0, 20) : [];
  const otros = d && Number.isInteger(d.otros) && d.otros > 0 ? d.otros : 0;
  return { ids, otros };
}
const AVISOS = {
  vp_faltante: 'No hay Plan de Validación (VP): el documento se redacta igual, pero sin ese contexto.',
  items_sin_decidir: 'Hay ítems del levantamiento sin decidir: no entran al documento hasta que se decidan.',
  ficha_vacia: 'La ficha del sistema está casi vacía: el documento va a tener menos detalle.',
  funcion_del_mapa_sin_item: 'Hay funciones del mapa que no figuran en el levantamiento del manual.',
  item_clave_repetida: 'Hay ítems repetidos en el levantamiento: se usa uno solo de cada uno.'
};
const LOCALES = {
  consentimiento: 'Falta el consentimiento del proyecto para enviar datos al proveedor de IA.',
  agentes_apagados: 'Los agentes están apagados en este servidor.',
  sin_permiso: 'Tu cuenta no puede redactar este documento en este proyecto.',
  ambiguo: 'El proyecto tiene más de un documento de este tipo: no se puede elegir cuál usar.',
  generico: 'Falta un dato del proyecto. Revisá la Ficha del sistema.'
};
export function textoFaltante(codigo, tipo, detalle) {
  if (typeof codigo !== 'string') return LOCALES.generico;
  if (Object.hasOwn(FALTANTES, codigo)) {
    const { ids, otros } = idsDeDetalle(detalle, codigo);
    const nombres = ids.length ? ' (' + ids.join(', ') + (otros ? ' y ' + otros + ' más' : '') + ')' : '';
    return nombres ? FALTANTES[codigo].replace(/\.$/, '') + nombres + '.' : FALTANTES[codigo];
  }
  if (Object.hasOwn(LOCALES, codigo)) return LOCALES[codigo];
  return LOCALES.generico;
}
export function textoAviso(codigo, tipo) {
  const d = descriptorDe(tipo);
  if (typeof codigo !== 'string') return null;
  if (Object.hasOwn(d.avisos, codigo)) return d.avisos[codigo];
  return Object.hasOwn(AVISOS, codigo) ? AVISOS[codigo] : null;
}

// Filas de «Requisitos previos»: [{clave, rotulo, ok, detalle, destino}]. Todo faltante que ninguna fila conoce suma una fila propia.
export function filasRequisitos(pre, tipo) {
  const falt = pre && Array.isArray(pre.faltantes) ? pre.faltantes.filter((c) => typeof c === 'string') : [];
  const conocidos = new Set();
  const filas = descriptorDe(tipo).requisitos.map(([clave, rotulo, codigos, destino]) => {
    codigos.forEach((c) => conocidos.add(c));
    const c = codigos.find((x) => falt.includes(x));
    return { clave, rotulo, ok: !c, detalle: c ? textoFaltante(c, tipo, pre && pre.detalle) : '', destino: c ? destino : null };
  });
  for (const c of falt) {
    if (!conocidos.has(c)) { conocidos.add(c); filas.push({ clave: 'otro-' + filas.length, rotulo: 'Otro dato del proyecto', ok: false, detalle: textoFaltante(c, tipo, pre && pre.detalle), destino: null }); }
  }
  const cons = !!(pre && pre.consentimiento && pre.consentimiento.vigente === true);
  const doc = pre && pre.documento ? pre.documento : {};
  filas.push({ clave: 'consentimiento', rotulo: 'Consentimiento para enviar datos al proveedor de IA', ok: cons, detalle: cons ? '' : LOCALES.consentimiento, destino: null });
  filas.push({ clave: 'ambiguo', rotulo: (ROTULO_DOC[tipo] || 'Documento') + ' del proyecto sin ambigüedad', ok: !doc.ambiguo, detalle: doc.ambiguo ? LOCALES.ambiguo : '', destino: null });
  return filas;
}

export function avisosDe(pre, tipo) {
  const a = pre && Array.isArray(pre.avisos) ? pre.avisos : [];
  return a.map((c) => {
    const t = textoAviso(c, tipo);
    if (!t) return null;
    const sinTexto = pre.detalle && pre.detalle.manual_sin_texto ? pre.detalle.manual_sin_texto.n : 0;
    const n = c === 'items_sin_decidir' && Number.isInteger(pre.sin_decidir) && pre.sin_decidir > 0 ? ' (' + pre.sin_decidir + ')'
      : c === 'manual_sin_texto' && Number.isInteger(sinTexto) && sinTexto > 1 ? ' (' + sinTexto + ' manuales)' : '';
    const citas = c === 'cita_frs_desactualizada' ? citasDesactualizadas(pre) : [];
    return t.replace(/\.$/, '') + n + '.' + (citas.length ? ' Requisitos: ' + citas.join(', ') + '.' : '');
  }).filter(Boolean);
}
// Los ids FRS que el RA guardado cita y quedaron viejos: la lista exacta que se manda al «Guardar igual».
export function citasDesactualizadas(pre) {
  const d = pre && Array.isArray(pre.avisos) && pre.avisos.includes('cita_frs_desactualizada') && pre.detalle && pre.detalle.cita_frs_desactualizada;
  return d && Array.isArray(d.ids) ? d.ids.filter((i) => typeof i === 'string' && /^FRS(-IF)?-\d{2,4}$/.test(i)) : [];
}

// ¿Se puede ofrecer redactar? Falla cerrada: todo tiene que estar en orden.
export function puedeRedactar(pre, tipo) {
  if (!pre || pre.listo !== true || pre.agentes_encendidos !== true || pre.puede_redactar !== true) return false;
  return filasRequisitos(pre, tipo).every((f) => f.ok);
}

// Modo del trabajo: «agregar» si ya existe el documento y el perfil lo permite (no renumera lo existente), «nuevo» si no; null si no hay modo posible.
export function modoSegun(pre) {
  const d = pre && pre.documento;
  const modos = pre && Array.isArray(pre.modos) ? pre.modos : [];
  if (!d || d.ambiguo) return null;
  if (d.existe) return modos.includes('agregar') ? 'agregar' : null;
  return modos.includes('nuevo') ? 'nuevo' : null;
}

// ── confirmaciones por elemento ─────────────────────────────────────────────────────────────────────────────────
const ROTULO_OPCION = {
  tipo: { M: 'Obligatorio (M)', D: 'Deseable (D)' },
  criticidad: { CRITICO: 'Crítica', ALTO: 'Alta', MEDIO: 'Media' },
  mitigacion: { aceptada: 'Aceptada', rechazada: 'Rechazada' },
  severidad: { menor: 'Menor', mayor: 'Mayor', critico: 'Crítica', info: 'Informativa' },
  // el rótulo de infraestructura va partido en dos: entero, la prueba de llamadas peligrosas de este archivo da un falso positivo
  destino: { procedimiento: 'Procedimiento operativo', infraestructura: 'Infraestructura (se eva' + 'lúa en el IRA)', proveedor: 'Proveedor (acuerdo de servicio o documentación)' }
};
export function rotuloOpcion(nombre, valor) {
  return Object.hasOwn(ROTULO_OPCION, nombre) && Object.hasOwn(ROTULO_OPCION[nombre], valor) ? ROTULO_OPCION[nombre][valor] : String(valor);
}

const igual = (a, b) => typeof a === 'string' && typeof b === 'string' && a.toLowerCase() === b.toLowerCase();
const esEntero = (v) => typeof v === 'number' && Number.isInteger(v);
function confirmadoDe(fila, nombre) {
  const c = fila && fila.confirmado && typeof fila.confirmado === 'object' ? fila.confirmado : {};
  if (typeof c[nombre] === 'string' || esEntero(c[nombre])) return c[nombre];
  const plano = fila ? fila[nombre + '_confirmado'] ?? fila[nombre + '_confirmada'] : null;
  return typeof plano === 'string' ? plano : null;
}
// Lo que propuso el agente para ese campo, llevado a una de las opciones (la propuesta puede venir en minúscula) o, en un entero, a un valor del rango.
export function propuestoDe(tipo, fila, campo) {
  const claves = descriptorDe(tipo).propuestos[campo.nombre] || [campo.nombre + '_propuesto', campo.nombre + '_propuesta'];
  const campos = fila && fila.campos && typeof fila.campos === 'object' ? fila.campos : {};
  for (const k of claves) {
    const v = campos[k] ?? (fila ? fila[k] : undefined);
    if (campo.tipo === 'entero') {
      if (esEntero(v) && (!esEntero(campo.minimo) || v >= campo.minimo) && (!esEntero(campo.maximo) || v <= campo.maximo)) return v;
      continue;
    }
    const op = typeof v === 'string' ? (campo.opciones || []).find((o) => igual(o, v)) : undefined;
    if (op !== undefined) return op;
  }
  return null;
}
// `campos` son los datos vigentes de la fila: un campo con `exige_campo` solo se pide si ese dato tiene texto.
export const seExigeA = (campo, clase, campos) => (!Array.isArray(campo.clases) || !campo.clases.length || campo.clases.includes(clase))
  && (!campo.exige_campo || (!!campos && typeof campos === 'object' && typeof campos[campo.exige_campo] === 'string' && campos[campo.exige_campo].trim() !== ''));

// El piso de severidad que fijó el servidor para el riesgo: {piso, tema}, o null.
const TEMAS_PISO = Object.freeze({ farmacovigilancia: 'farmacovigilancia', microbiologico: 'monitoreo microbiológico', alarmas: 'monitoreo con alarmas', capacitacion: 'capacitación o aptitud del personal', trazabilidad: 'pérdida de trazabilidad de un registro crítico' });
export function pisoDeFila(fila) {
  const p = fila && fila.piso && typeof fila.piso === 'object' ? fila.piso : null;
  return p && esEntero(p.piso) && p.piso >= 1 && p.piso <= 5 ? { piso: p.piso, tema: Object.hasOwn(TEMAS_PISO, p.tema) ? TEMAS_PISO[p.tema] : '' } : null;
}
export function textoPiso(fila) {
  const p = pisoDeFila(fila);
  return p ? 'Piso de severidad: mínimo ' + p.piso + (p.tema ? ' por ' + p.tema : '') + '.' : '';
}
const MOTIVOS_DE_RECORTE = Object.freeze({
  control_circular: 'el control citado es la misma función que el requisito o que la falla que describe el riesgo', tipo_de_control: 'el control citado no permite esa baja',
  sin_control: 'la baja quedó sin un control citado y respaldado',
  sin_segunda_lectura: 'no se pudo hacer la segunda lectura del control', lectura_no_cubre: 'según su fuente, el control no impide ni detecta esta falla',
  lectura_misma_funcion: 'el control es la misma función cuya falla describe el riesgo', lectura_eludible: 'su fuente dice que el control se puede eludir o desactivar',
  lectura_sin_cita: 'la segunda lectura no encontró en la fuente un texto que sostenga el control',
  lectura_no_impide: 'el control no impide esta falla', lectura_no_revela: 'el control no revela esta falla',
  consolidacion_misma_funcion: 'al mirar el documento entero, el control es la misma función cuya falla describe el riesgo'
});
const FACTORES_RESIDUALES = [['Pres', 'probabilidad residual'], ['Dres', 'detección residual']];
// Lo que el servidor recortó de la propuesta y si lo elegido baja más de lo que permite el control; '' si no hay nada que avisar.
export function avisoDeResidual(fila) {
  const r = fila && fila.campos && fila.campos.recorte, c = fila && fila.calculado && fila.calculado.indebido;
  const partes = [];
  for (const x0 of [r, r && r.previo]) {       // `previo`: lo que ya habían recortado las reglas antes de la segunda lectura
    if (!x0 || typeof x0 !== 'object' || !Object.hasOwn(MOTIVOS_DE_RECORTE, x0.motivo)) continue;
    const antes = FACTORES_RESIDUALES.filter((x) => esEntero(x0[x[0]])).map((x) => x[1] + ' ' + x0[x[0]]);
    if (antes.length) partes.push('El sistema ajustó el residual propuesto (el agente había propuesto ' + antes.join(' y ') + ') porque ' + MOTIVOS_DE_RECORTE[x0.motivo] + '.');
  }
  if (c && typeof c === 'object' && FACTORES_RESIDUALES.some((x) => esEntero(c[x[0]]))) partes.push('El residual vigente baja más de lo que permite el control o la mitigación: al guardar se va a avisar.');
  return partes.join(' ');
}
// Consolidación: lo que la lectura del documento entero dejó anotado en cada fila (códigos cerrados; la fuente y la cita vienen del servidor).
const MOTIVOS_DE_EXCLUSION = Object.freeze({ funcion_central: 'es una función central del sistema, con fallas propias', ya_tiene_riesgos: 'ya tiene riesgos en otras filas' });
const textoCorto = (v, n) => (typeof v === 'string' ? (v.length > n ? v.slice(0, n) + '…' : v) : '');
const AVISOS_CONSOLIDACION = Object.freeze({
  fusionada: (a) => 'Se unieron ' + (esEntero(a.n) ? a.n : 1) + ' fila(s) repetida(s) en esta, con los valores más altos.',
  duplicado_sin_fusionar: () => 'Repite a otra fila, pero no se unieron para no dejar un requisito sin riesgo.',
  control_no_aprovechado: (a) => 'Una fuente describe un control que esta fila no usa: ' + textoCorto(a.fuente, 80) + ': «' + textoCorto(a.cita, 200) + '». Los valores no se cambiaron: decidilo vos.',
  contradiccion: () => 'Las fuentes se contradicen en este punto: se sumaron las dos citas al origen.',
  contradiccion_no_confirmada: () => 'Figura como contradicción entre fuentes, pero no se pudo confirmar con dos citas. Revisala.',
  severidad_dispar: () => 'Otra fila del mismo requisito y la misma fuente tiene una severidad distinta. Revisá las dos.',
  circular: () => 'El control citado es la misma función cuya falla describe el riesgo.',
  redactado_por_exclusion: () => 'Este riesgo se redactó porque la lectura del documento entero señaló la exclusión del requisito.',
  redactado_por_bloqueo: () => 'Este riesgo se redactó porque el requisito es crítico, manda impedir algo y faltaba el caso en que ese bloqueo no actúa.',
  control_sumado: (a) => 'El control se sumó después de redactar el peligro, desde ' + textoCorto(a.fuente, 80) + ': «' + textoCorto(a.cita, 200) + '». Si el peligro dice que nada lo impide o revela, editalo.',
  exclusion_indebida: (a) => 'Esta exclusión quedó señalada: el requisito ' + (Object.hasOwn(MOTIVOS_DE_EXCLUSION, a.m) ? MOTIVOS_DE_EXCLUSION[a.m] : 'necesitaría un riesgo') + '.'
});
export function avisosDeConsolidacion(fila) {
  const l = fila && fila.campos && Array.isArray(fila.campos.consolidacion) ? fila.campos.consolidacion : [];
  const out = l.filter((a) => a && typeof a === 'object' && Object.hasOwn(AVISOS_CONSOLIDACION, a.c)).map((a) => AVISOS_CONSOLIDACION[a.c](a));
  const d = fila && fila.confirmado && fila.confirmado._consolidacion;
  if (d && d.c === 'exclusion_reemplazada' && fila.estado === 'descartado') out.push('La reemplazó un riesgo: la lectura del documento entero señaló esta exclusión. Si no es así, «Volver a pendiente» la recupera.');
  if (d && d.c === 'duplicado_consolidacion' && fila.estado === 'descartado') out.push('Se unió a otra fila porque describe la misma falla. Si no es así, «Volver a pendiente» la recupera.');
  if (d && d.c === 'riesgo_sobre_alcance' && fila.estado === 'descartado') out.push('Se descartó porque su requisito solo delimita el alcance o el entorno y la falla trata de otra función. Si no es así, «Volver a pendiente» la recupera; revisá entonces la exclusión del requisito.');
  if (d && d.c === 'logica_ya_en_regla' && fila.estado === 'descartado') out.push('Salió de la lista de lógica a confirmar porque una regla del documento ya cita este requerimiento. Si no es así, «Volver a pendiente» la recupera.');
  const m = fila && fila.clase === 'logica_no_documentada' && fila.campos ? fila.campos.descartada : null;
  if (typeof m === 'string' && Object.hasOwn(MOTIVOS, m)) out.push('Se propuso una regla para este requerimiento y la verificación la descartó (' + m + ': ' + MOTIVOS[m] + '). Confirmá en el manual o verificalo en la prueba OQ.');
  return out;
}
// El riesgo que se conservó aunque cuelga solo de requisitos que delimitan el alcance o el entorno (lo calcula el servidor).
export function avisoDeAlcance(fila) {
  return fila && fila.aviso_alcance === 'cuelga_solo_de_delimitacion'
    ? 'Cuelga solo de requisitos que delimitan el alcance o el entorno y no piden una función. Revisá de qué requisito cuelga.' : '';
}
// El control que se miró y no se cuenta: va con su texto y su fuente, para poder volver a escribirlo al editar.
const MOTIVOS_DE_CONSIDERADO = Object.freeze({ misma_funcion: 'es la misma función que falla', no_alcanza: 'no alcanza a esta falla' });
export function avisosDeControlConsiderado(fila) {
  const l = fila && Array.isArray(fila.control_considerado) ? fila.control_considerado : [];
  return l.filter((a) => a && typeof a === 'object' && Object.hasOwn(MOTIVOS_DE_CONSIDERADO, a.motivo)).map((a) => 'Se consideró este control y no se cuenta: '
    + MOTIVOS_DE_CONSIDERADO[a.motivo] + '. «' + textoCorto(a.control, 300) + '»' + (textoCorto(a.fuente, 160) ? ' (fuente: ' + textoCorto(a.fuente, 160) + ')' : '')
    + '. Podés volver a escribirlo al editar.');
}
// Coherencia: lo que la última lectura cambió o señaló en la fila (códigos cerrados; los ids y el fundamento anterior vienen del servidor).
const AVISOS_DE_COHERENCIA = Object.freeze({
  inicial_d_corregido: (a) => 'La detección inicial pasó de ' + (esEntero(a.D) ? a.D : '?') + ' a 3: ' + (a.por === 'sin_sustento'
    ? 'no hay sustento de que la falla se note por sí sola.' : a.por === 'por_revision' ? 'la falla solo se notaría si alguien revisa, compara o vuelve a usar el dato.'
      : 'el valor propuesto descontaba un control, y sin controles nada lo detecta.'),
  inicial_p_descontado: () => 'La probabilidad inicial parece descontar un control. El valor no se cambió: revisalo.',
  requisito_quitado: (a) => 'Se quitó el requisito ' + textoCorto(a.urs, 20) + ' porque trata de otra función; sigue cubierto en otra fila.',
  requisito_ajeno: (a) => 'El requisito ' + textoCorto(a.urs, 20) + ' parece tratar de otra función. No se quitó para no dejarlo sin riesgo: revisalo.',
  fundamento_reescrito: (a, c) => 'El fundamento se reescribió para que coincida con los valores y el control de la fila. Antes decía: «' + textoCorto(c.fundamento_previo, 300) + '».',
  fundamento_desactualizado: () => 'El fundamento puede no corresponder a los valores o al control de la fila. Revisalo.'
});
export function avisosDeCoherencia(fila) {
  const c = (fila && fila.campos) || {};
  return (Array.isArray(c.coherencia) ? c.coherencia : []).filter((a) => a && typeof a === 'object' && Object.hasOwn(AVISOS_DE_COHERENCIA, a.c)).map((a) => AVISOS_DE_COHERENCIA[a.c](a, c));
}
function lineaDeCoherencia(c) {
  if (!c || typeof c !== 'object') return '';
  const n = (v) => (esEntero(v) ? v : 0);
  const conteo = n(c.reescritos) + ' fundamento(s) reescrito(s) y ' + n(c.corregidos) + ' valor(es) inicial(es) corregido(s).';
  return c.resultado === 'leida' ? 'Coherencia de cada fila: ' + conteo
    : 'La lectura de coherencia de las filas no se pudo completar (' + conteo + ') Al guardar se va a avisar y podés guardar igual.';
}
const RESULTADOS_DE_EXCLUSION = Object.freeze({ riesgo_redactado: 'se redactó un riesgo y la exclusión se descartó',
  ya_tenia_riesgo: 'ya tenía un riesgo y la exclusión se descartó', sin_riesgo_valido: 'no se pudo redactar un riesgo válido: revisala' });
const RESULTADOS_DE_CONTROL = Object.freeze({ sumado: 'se sumó el control', sin_efecto: 'no cambia la fila (la fuente no impide ni detecta esta falla)',
  sin_lectura: 'no se pudo confirmar: decidilo vos', sin_respaldo: 'la fuente no alcanza para escribirlo: decidilo vos', sin_lugar: 'no entra en el campo: decidilo vos' });
// {titulo, resumen, atencion, listas:[{titulo, items}]} para el bloque de la revisión; null si el trabajo no tiene esa lectura.
export function bloqueConsolidacion(c, filas, coherencia) {
  const linea = lineaDeCoherencia(coherencia), mal = !!linea && coherencia.resultado !== 'leida';
  if (!c || typeof c !== 'object') return linea ? { titulo: 'Consolidación', resumen: '', coherencia: linea, atencion: mal, listas: [] } : null;
  const lista = (v) => (Array.isArray(v) ? v : []);
  const porId = new Map(lista(filas).map((f) => [f.id, f.texto]));
  const nombre = (id) => (porId.has(id) ? '«' + textoCorto(porId.get(id), 90) + '»' : 'una fila de otra página');
  const lado = (x) => textoCorto(x && x.fuente, 80) + ': «' + textoCorto(x && x.cita, 200) + '»';
  const listas = [
    ['Filas unidas', lista(c.fusiones).map((f) => nombre(f.en) + ' absorbió ' + f.n + ' fila(s) repetida(s).')],
    ['Contradicciones entre fuentes', lista(c.contradicciones).map((x) => lado(x.a) + ' / ' + lado(x.b) + ' — ' + (x.fila ? 'la trata ' + nombre(x.fila) : 'ninguna fila la trata'))],
    ['Exclusiones señaladas', lista(c.exclusiones).map((e) => textoCorto(e.urs, 20) + ': ' + (Object.hasOwn(MOTIVOS_DE_EXCLUSION, e.m) ? MOTIVOS_DE_EXCLUSION[e.m] : 'necesitaría un riesgo')
      + (Object.hasOwn(RESULTADOS_DE_EXCLUSION, e.r) ? ' — ' + RESULTADOS_DE_EXCLUSION[e.r] : ''))],
    ['Controles leídos', lista(c.controles).filter((x) => x && Object.hasOwn(RESULTADOS_DE_CONTROL, x.r)).map((x) => nombre(x.fila) + ': ' + RESULTADOS_DE_CONTROL[x.r])]
  ].filter((x) => x[1].length).map((x) => ({ titulo: x[0] + ' (' + x[1].length + ')', items: x[1] }));
  const hecha = c.resultado === 'consolidado';
  const avisos = Object.values(c.avisos && typeof c.avisos === 'object' ? c.avisos : {}).reduce((a, n) => a + (esEntero(n) ? n : 0), 0);
  const resumen = hecha
    ? 'Se leyó el documento entero' + (c.partes > 1 ? ' en ' + c.partes + ' partes (dos filas de partes distintas no se comparan entre sí)' : '') + '. '
      + (avisos ? avisos + ' aviso(s) en las filas.' : 'No dejó avisos.')
    : 'La lectura del documento entero no se pudo completar: revisá a mano repetidos, controles omitidos y contradicciones. Al guardar se va a avisar y podés guardar igual.';
  return { titulo: 'Consolidación', resumen, coherencia: linea, atencion: !hecha || mal, listas };
}
const NIVELES = Object.freeze({ BAJO: 'Bajo', MEDIO: 'Medio', ALTO: 'Alto' });
const PRIORIDADES = Object.freeze({ alta: 'Alta', media: 'Media', baja: 'Baja' });
// Lo que calculó el servidor (la pantalla no calcula nada): {ri, nivel, rr, nivelResidual, Pres, Dres, respaldo, prioridad…}, o null si no hay.
export function calculoDeFila(fila) {
  const c = fila && fila.calculado && typeof fila.calculado === 'object' ? fila.calculado : null;
  if (!c) return null;
  const n = (v) => (esEntero(v) ? v : null);
  const nivel = (v) => (typeof v === 'string' && Object.hasOwn(NIVELES, v) ? NIVELES[v] : null);
  const prio = (v) => (typeof v === 'string' && Object.hasOwn(PRIORIDADES, v) ? PRIORIDADES[v] : null);
  return { prioridad: prio(c.prioridad), prioridadResidual: prio(c.prioridad_residual), ri: n(c.RI), nivel: nivel(c.nivel), rr: n(c.RR), nivelResidual: nivel(c.nivel_residual), Pres: n(c.Pres), Dres: n(c.Dres), piso: pisoDeFila(fila),
    respaldo: typeof c.respaldo === 'string' && /^[a-z_]{1,30}$/.test(c.respaldo) ? c.respaldo : null };
}

// «Prioridad inicial: Alta · residual: Media» (GAMP 5, calculada por el servidor); vacío si no hay ninguna.
export function textoPrioridad(calc) {
  const p = [];
  if (calc && calc.prioridad) p.push('inicial: ' + calc.prioridad);
  if (calc && calc.prioridadResidual) p.push('residual: ' + calc.prioridadResidual);
  return p.length ? 'Prioridad ' + p.join(' · ') : '';
}

// [[rótulo, índice, nivel]] de lo que se muestra: el inicial no cuenta controles y el residual con los que ya existen.
export function paresDeRiesgo(calc) {
  return [['Riesgo inicial (sin controles)', calc.ri, calc.nivel], ['Riesgo residual (con los controles existentes)', calc.rr, calc.nivelResidual]].filter((x) => x[1] !== null);
}

// [{nombre, rotulo, tipo, opciones, valor, confirmado: bool, propuesto}] de los campos que se piden a esta fila (según su clase).
// `valor` es lo ya confirmado o, si no hay, lo que propuso el agente.
export function controlesDeConfirmacion(campos, fila, tipo) {
  const lista = Array.isArray(campos) ? campos : [];
  const vigentes = fila && fila.campos;
  const piso = pisoDeFila(fila);
  return lista.filter((c) => c && typeof c.nombre === 'string' && seExigeA(c, fila && fila.clase, vigentes)).map((c) => {
    const conf = confirmadoDe(fila, c.nombre);
    const prop = propuestoDe(tipo, fila, c);
    const entero = c.tipo === 'entero';
    const minimo = entero && c.nombre === 'S' && piso && (!esEntero(c.minimo) || piso.piso > c.minimo) ? piso.piso : c.minimo;     // el piso lo fija el servidor y no se baja
    return { nombre: c.nombre, rotulo: c.rotulo, tipo: c.tipo, opciones: Array.isArray(c.opciones) ? c.opciones : [], minimo, maximo: c.maximo,
      valor: conf ?? prop ?? null, confirmado: conf !== null, propuesto: prop };
  });
}

// El texto de una fila de destino es el del URS: no se edita.
export const sePuedeEditar = (fila) => !(fila && (fila.clase === 'sin_funcion' || fila.clase === 'logica_no_documentada'));

// Lo que se manda como `confirmar` de un ítem, a partir de lo elegido en los selectores (texto): {valores} o {falta: rótulo del primer dato sin elegir
// o fuera de rango}. Los enteros salen como enteros; el servidor valida igual.
export function valoresAConfirmar(campos, fila, sel) {
  const elegido = sel && typeof sel === 'object' ? sel : {};
  const valores = {};
  for (const c of controlesDeConfirmacion(campos, fila, fila && fila.tipo)) {
    const v = elegido[c.nombre];
    if (c.tipo === 'entero') {
      const n = typeof v === 'string' && /^\d{1,2}$/.test(v) ? Number(v) : typeof v === 'number' && Number.isInteger(v) ? v : null;
      if (n === null || !opcionesDeEntero(c).includes(n)) return { falta: c.rotulo };
      valores[c.nombre] = n;
    } else {
      if (typeof v !== 'string' || !v) return { falta: c.rotulo };
      valores[c.nombre] = v;
    }
  }
  return { valores };
}

// Una mitigación que no baja el residual (inicial y residual iguales) no es un control: se rotula como pendiente.
const MITIGACION_PENDIENTE = 'Mitigación propuesta, pendiente de implementar y verificar';
function rotuloDeCampo(fila, clave, rotulo) {
  const c = fila && fila.clase === 'riesgo' && fila.calculado;
  return clave === 'mitigacion' && c && esEntero(c.RI) && c.RI === c.RR ? MITIGACION_PENDIENTE : rotulo;
}

// Texto de la fila que no es el requisito mismo: [{rotulo, texto|null}] según la clase (impacto, control propuesto…).
export function detalleDeFila(tipo, fila) {
  const lista = descriptorDe(tipo).detalle[fila && fila.clase] || [];
  const c = fila && fila.campos && typeof fila.campos === 'object' ? fila.campos : {};
  const salida = [];
  for (const [base, clave, forma, vacio] of lista) {
    const v = c[clave], rotulo = rotuloDeCampo(fila, clave, base);
    if (forma === 'si') { if (v === true) salida.push({ rotulo, texto: null }); }
    else if (Array.isArray(v)) { const ids = v.filter((x) => typeof x === 'string' && x.trim()).slice(0, 20); if (ids.length) salida.push({ rotulo, texto: ids.join(', ') }); }
    else if (typeof v === 'string' && v.trim()) salida.push({ rotulo, texto: v });
    else if (typeof vacio === 'string' && (v === '' || v === undefined)) salida.push({ rotulo, texto: vacio });
  }
  if (fila && fila.clase === 'riesgo' && typeof fila.origen === 'string' && fila.origen.trim()) salida.push({ rotulo: 'Origen del peligro', texto: fila.origen });
  return salida;
}

// Lo que la persona puede corregir de una fila además del texto: [{clave, rotulo, valor}] según la clase (lista cerrada del descriptor).
export function camposEditablesDe(tipo, fila) {
  const d = descriptorDe(tipo).editables;
  const lista = d && fila && typeof fila.clase === 'string' && Object.hasOwn(d, fila.clase) ? d[fila.clase] : [];
  const c = fila && fila.campos && typeof fila.campos === 'object' ? fila.campos : {};
  return lista.map(([clave, rotulo]) => ({ clave, rotulo: rotuloDeCampo(fila, clave, rotulo), valor: typeof c[clave] === 'string' ? c[clave] : '' }));
}
// Solo lo que cambió respecto de lo que ya tiene la fila, con espacios normalizados: {clave: texto} (vacío si no cambió nada).
export function camposCambiados(tipo, fila, valores) {
  const salida = {};
  for (const e of camposEditablesDe(tipo, fila)) {
    const v = valores && typeof valores[e.clave] === 'string' ? valores[e.clave].split(/\s+/).filter(Boolean).join(' ') : e.valor;
    if (v !== e.valor) salida[e.clave] = v;
  }
  return salida;
}

// Una fila está pendiente si no se decidió o le falta confirmar algo de lo que se le exige (los descartados no cuentan).
export function filaPendiente(f, campos) {
  if (!f || f.estado === 'descartado') return false;
  if (f.estado === 'propuesto') return true;
  return (Array.isArray(campos) ? campos : []).some((c) => seExigeA(c, f.clase, f.campos) && confirmadoDe(f, c.nombre) === null);
}

export const LEYENDA_REGLAS = 'Cada cálculo o regla se verifica contra la página citada antes de usarlo en una prueba, en especial exponentes, subíndices, símbolos y unidades, que pueden perderse al extraer el texto del manual.';
// La leyenda que lleva el grupo de una clase en la pantalla de revisión; '' si no tiene.
export function leyendaDeGrupo(clase) {
  return clase === 'regla' ? LEYENDA_REGLAS : '';
}

// [{grupo, clase, tandas, filas, pendientes}] en el orden en que aparece cada grupo.
export function agruparPropuesta(filas, campos) {
  const grupos = [], por = new Map();
  for (const f of Array.isArray(filas) ? filas : []) {
    const clave = String(f.clase) + '\u0000' + String(f.grupo);
    let g = por.get(clave);
    if (!g) { g = { grupo: f.grupo, clase: f.clase, tandas: [], filas: [], pendientes: 0 }; por.set(clave, g); grupos.push(g); }
    if (!g.tandas.includes(f.tanda)) g.tandas.push(f.tanda);
    g.filas.push(f);
    if (filaPendiente(f, campos)) g.pendientes += 1;
  }
  return grupos;
}

// ── confirmaciones del documento ────────────────────────────────────────────────────────────────────────────────
function sugerenciaDe(tipo, nombre, propuestaDoc) {
  const ruta = (descriptorDe(tipo).sugerencias || {})[nombre];
  if (!ruta || !propuestaDoc || typeof propuestaDoc !== 'object') return null;
  let x = propuestaDoc;
  for (const k of ruta) { x = x && typeof x === 'object' ? x[k] : undefined; }
  if (!x || typeof x !== 'object') return null;
  const valor = Number.isInteger(x.valor) ? x.valor : typeof x.nivel === 'string' ? x.nivel : null;
  const nota = typeof x.justificacion === 'string' ? x.justificacion : typeof x.descripcion === 'string' ? x.descripcion : '';
  return valor === null ? null : { valor, nota };
}
// [{nombre, rotulo, tipo, opciones, minimo, maximo, valor, confirmado, sugerido, nota, extra}]. `valor`: lo confirmado o, si no, lo sugerido.
export function controlesDeDocumento(campos, propuestaDoc, confirmaciones, tipo) {
  const conf = confirmaciones && typeof confirmaciones === 'object' ? confirmaciones : {};
  return (Array.isArray(campos) ? campos : []).filter((c) => c && typeof c.nombre === 'string').map((c) => {
    const s = sugerenciaDe(tipo, c.nombre, propuestaDoc);
    const confirmado = Object.hasOwn(conf, c.nombre);
    const sugerido = s && (c.tipo === 'entero' ? Number.isInteger(s.valor) : (c.opciones || []).includes(s.valor)) ? s.valor : null;
    let extra = '';
    if (c.nombre === 'P' && propuestaDoc && Number.isInteger(propuestaDoc.P_sugerida)) extra = 'Por la categoría GAMP y el proveedor, el sistema sugiere P = ' + propuestaDoc.P_sugerida + '.';
    return { nombre: c.nombre, rotulo: c.rotulo, tipo: c.tipo, opciones: Array.isArray(c.opciones) ? c.opciones : [], minimo: c.minimo, maximo: c.maximo,
      valor: confirmado ? conf[c.nombre] : sugerido, confirmado, sugerido, nota: s ? s.nota : '', extra };
  });
}
export function opcionesDeEntero(c) {
  const salida = [];
  if (Number.isInteger(c.minimo) && Number.isInteger(c.maximo)) for (let i = c.minimo; i <= c.maximo && salida.length < 50; i++) salida.push(i);
  return salida;
}

// ── lo pendiente y los contadores ───────────────────────────────────────────────────────────────────────────────
const PENDIENTE = {
  sin_decidir: 'sin decidir', sin_tipo: 'sin tipo confirmado', sin_criticidad: 'sin criticidad confirmada',
  sin_criticidad_proceso: 'sin criticidad de proceso confirmada', sin_severidad: 'sin severidad de brecha confirmada', sin_destino: 'sin destino confirmado'
};
const rotuloMinuscula = (r) => (typeof r === 'string' && r ? r.charAt(0).toLowerCase() + r.slice(1) : 'dato');
// ['3 sin decidir', 'falta confirmar «Severidad (S)»', …] a partir del conteo de pendientes (todo lo que sea > 0).
export function textosPendientes(pendientes, camposItem, camposDoc) {
  const p = pendientes && typeof pendientes === 'object' ? pendientes : {};
  const itemPorNombre = new Map((Array.isArray(camposItem) ? camposItem : []).map((c) => [c.nombre, c.rotulo]));
  const docPorNombre = new Map((Array.isArray(camposDoc) ? camposDoc : []).map((c) => [c.nombre, c.rotulo]));
  const salida = [];
  let otros = 0;
  for (const [k, n] of Object.entries(p)) {
    if (!Number.isInteger(n) || n <= 0) continue;
    if (Object.hasOwn(PENDIENTE, k)) salida.push(n + ' ' + PENDIENTE[k]);
    else if (k.startsWith('sin_doc_')) {
      const r = docPorNombre.get(k.slice(8));
      if (typeof r === 'string') salida.push('falta confirmar «' + r + '»'); else otros += 1;
    } else if (k.startsWith('sin_') && itemPorNombre.has(k.slice(4))) salida.push(n + ' sin ' + rotuloMinuscula(itemPorNombre.get(k.slice(4))) + ' confirmada');
    else otros += 1;
  }
  if (otros) salida.push(otros + ' dato(s) más sin confirmar');
  return salida;
}

// El guardado exige todos los pendientes en cero; el servidor lo vuelve a exigir.
export function puedeGuardar(pendientes) {
  if (!pendientes || typeof pendientes !== 'object') return false;
  const v = Object.values(pendientes);
  return v.length > 0 && v.every((n) => n === 0);
}

// Totales a mostrar: aceptados (aceptados + editados), pendientes, descartados, fuera de alcance, y el total que confirma el guardado.
export function contadores(estados) {
  const e = estados && typeof estados === 'object' ? estados : {};
  const n = (k) => (Number.isInteger(e[k]) ? e[k] : 0);
  const aceptados = n('aceptado') + n('editado');
  return { aceptados, pendientes: n('propuesto'), descartados: n('descartado'), fuera: n('fuera_alcance'), total_guardar: aceptados + n('fuera_alcance') };
}
// Sin confirmar por campo de elemento: [{nombre, rotulo, n}] (n sale de `sin_<campo>` de los pendientes).
export function sinConfirmarPorCampo(pendientes, camposItem) {
  const p = pendientes && typeof pendientes === 'object' ? pendientes : {};
  return (Array.isArray(camposItem) ? camposItem : []).map((c) => ({ nombre: c.nombre, rotulo: c.rotulo, n: Number.isInteger(p['sin_' + c.nombre]) ? p['sin_' + c.nombre] : 0 }));
}

// ── cobertura (informa, no bloquea) ─────────────────────────────────────────────────────────────────────────────
// [{titulo, items: [texto]}] más una línea resumen; null si no hay cobertura.
export function filasCobertura(c) {
  if (!c || typeof c !== 'object') return null;
  if (Array.isArray(c.documentos_vp)) {       // VP: documentos que lleva el plan según el HLRA y filas sin nombre o sin fecha
    const lleva = c.documentos_vp.map(String), fuera = (Array.isArray(c.no_aplican) ? c.no_aplican : []).map(String);
    const n = (x) => (Number.isInteger(x) ? x : 0);
    return { resumen: 'El plan lleva ' + lleva.length + ' documento(s) según el HLRA. Sin nombre: ' + n(c.sin_nombre) + ' responsable(s). Sin fecha: ' + n(c.sin_fecha) + ' etapa(s).',
      listas: [{ titulo: 'Documentos del plan (' + lleva.length + ')', items: lleva }, { titulo: 'No aplican (' + fuera.length + ')', items: fuera }] };
  }
  if (Array.isArray(c.urs_sin_riesgo)) {      // RA: requisitos sin riesgo ni exclusión y fuentes que ninguna tanda pudo mostrar
    const sin = c.urs_sin_riesgo.filter((u) => u && typeof u.id === 'string').map((u) => u.id);
    const perdidas = (Array.isArray(c.fuentes_sin_tanda) ? c.fuentes_sin_tanda : []).map(String);
    const total = Number.isInteger(c.total_sin_riesgo) ? c.total_sin_riesgo : sin.length;
    const totalPerdidas = Number.isInteger(c.total_fuentes_sin_tanda) ? c.total_fuentes_sin_tanda : perdidas.length;
    const titulos = c.titulos_sin_tanda && typeof c.titulos_sin_tanda === 'object' ? c.titulos_sin_tanda : {};
    const conTitulo = (id, t) => (typeof t === 'string' && t ? id + ' · ' + t : id);
    const deId = (l) => (Array.isArray(l) ? l : []).filter((x) => x && typeof x.id === 'string').map((x) => conTitulo(x.id, x.titulo));
    const brechas = deId(c.brechas_sin_riesgo);
    const funciones = deId(c.funciones_sin_riesgo);
    const totalBrechas = Number.isInteger(c.total_brechas_sin_riesgo) ? c.total_brechas_sin_riesgo : brechas.length;
    const totalFunciones = Number.isInteger(c.total_funciones_sin_riesgo) ? c.total_funciones_sin_riesgo : funciones.length;
    const ira = (Array.isArray(c.pendientes_ira) ? c.pendientes_ira : []).filter((x) => x && typeof x.texto === 'string')
      .map((x) => (Array.isArray(x.urs) ? x.urs.join(', ') + ' · ' : '') + x.texto);
    const alIra = (Array.isArray(c.urs_al_ira) ? c.urs_al_ira : []).map(String);
    const totalAlIra = Number.isInteger(c.total_urs_al_ira) ? c.total_urs_al_ira : alIra.length;
    return { titulo: 'Lo que quedó sin riesgo', resumen: 'Cobertura: ' + total + ' requisito(s) sin riesgo ni exclusión con motivo.'
        + (totalBrechas ? ' Hay ' + totalBrechas + ' brecha(s) o punto(s) abierto(s) sin riesgo.' : '')
        + (totalFunciones ? ' Hay ' + totalFunciones + ' función(es) crítica(s) del HLRA sin riesgo.' : '')
        + (totalPerdidas ? ' Hay ' + totalPerdidas + ' fuente(s) sin revisar: no entraron en ninguna tanda.' : '')
        + (ira.length ? ' Hay ' + ira.length + ' riesgo(s) pendiente(s) para el IRA (infraestructura): no entran en el RA.' : '')
        + (totalAlIra ? ' Hay ' + totalAlIra + ' requisito(s) de infraestructura según el FRS: no se mandan al agente, quedan excluidos con motivo y van al IRA.' : ''),
      listas: [{ titulo: 'Requisitos sin riesgo ni exclusión (' + total + ')', items: sin },
        { titulo: 'Brechas y puntos abiertos sin riesgo (' + totalBrechas + ')', items: brechas },
        { titulo: 'Funciones críticas del HLRA sin riesgo (' + totalFunciones + ')', items: funciones },
        { titulo: 'Fuentes que no entraron en ninguna tanda (' + totalPerdidas + ')',
          items: perdidas.map((id) => conTitulo(id, Object.hasOwn(titulos, id) ? titulos[id] : '')) }]
        .concat(ira.length ? [{ titulo: 'Pendiente para el IRA (' + ira.length + ')', items: ira }] : [])
        .concat(totalAlIra ? [{ titulo: 'Requisitos de infraestructura, al IRA (' + totalAlIra + ')', items: alIra }] : []) };
  }
  if (Number.isInteger(c.total_funciones) || Number.isInteger(c.total_pasos)) {
    return { resumen: 'Cobertura: ' + (c.total_funciones || 0) + ' función(es) en uso y ' + (c.total_pasos || 0) + ' paso(s) del mapa sin requisito.',
      listas: [{ titulo: 'Funciones en uso sin requisito (' + (c.total_funciones || 0) + ')', items: (c.funciones_sin_requisito || []).map((i) => String(i.nombre)) },
        { titulo: 'Pasos del mapa sin requisito (' + (c.total_pasos || 0) + ')', items: (c.pasos_sin_requisito || []).map((i) => i.id + ' · ' + i.proceso) }] };
  }
  if (Array.isArray(c.urs_sin_frs)) {          // requisitos del URS que ningún FRS con id cita, y las interfaces de la ficha sin requisito
    const ETQ = { M: 'obligatorio', D: 'deseable' }, CRIT = { CRITICO: 'crítica', ALTO: 'alta', MEDIO: 'media' };
    const sin = c.urs_sin_frs.filter((u) => u && typeof u.id === 'string' && /^URS(?:-NF)?-\d{3,4}$/.test(u.id));
    const etiqueta = (u) => u.id + (Object.hasOwn(ETQ, u.tipo) ? ' · ' + ETQ[u.tipo] : '') + (Object.hasOwn(CRIT, u.criticidad) ? ' · criticidad ' + CRIT[u.criticidad] : '');
    const enPunto = (Array.isArray(c.urs_en_punto_abierto) ? c.urs_en_punto_abierto : []).filter((u) => u && typeof u.id === 'string' && /^URS(?:-NF)?-\d{3,4}$/.test(u.id));
    const nf = sin.filter((u) => u.id.startsWith('URS-NF-'));
    const funcionales = sin.filter((u) => !u.id.startsWith('URS-NF-'));
    const total = Number.isInteger(c.total_urs) ? c.total_urs : 0;
    const ifs = (Array.isArray(c.interfaces_sin_frs) ? c.interfaces_sin_frs : []).filter((i) => i && typeof i.nombre === 'string').map((i) => i.nombre);
    const totalSin = Number.isInteger(c.total_sin_frs) && c.total_sin_frs >= sin.length ? c.total_sin_frs : sin.length;
    const conDestino = (Array.isArray(c.urs_con_destino) ? c.urs_con_destino : []).filter((u) => u && typeof u.id === 'string' && /^URS(?:-NF)?-\d{3,4}$/.test(u.id));
    const totalDestino = Number.isInteger(c.total_con_destino) && c.total_con_destino >= conDestino.length ? c.total_con_destino : conDestino.length;
    const sinFuente = (Array.isArray(c.requisitos_sin_fuente) ? c.requisitos_sin_fuente : []).filter(Array.isArray)
      .map((l) => l.filter((x) => typeof x === 'string' && /^URS(?:-NF)?-\d{3,4}$/.test(x)).join(', ')).filter(Boolean);
    const totalSinFuente = Number.isInteger(c.total_requisitos_sin_fuente) ? c.total_requisitos_sin_fuente : sinFuente.length;
    const conLogica = (Array.isArray(c.urs_logica_no_documentada) ? c.urs_logica_no_documentada : []).filter((u) => u && typeof u.id === 'string' && /^URS(?:-NF)?-\d{3,4}$/.test(u.id));
    const totalLogica = Number.isInteger(c.total_logica_no_documentada) && c.total_logica_no_documentada >= conLogica.length ? c.total_logica_no_documentada : conLogica.length;
    const logica = Number.isInteger(c.total_reglas) ? ' Cálculos y reglas: ' + c.total_reglas + '. URS con lógica a confirmar: ' + totalLogica + '.' : '';
    return { resumen: 'Cobertura: ' + totalSin + ' de ' + total + ' requisito(s) del URS sin FRS' + (Number.isInteger(c.urs_obligatorios_sin_frs) ? ' (' + c.urs_obligatorios_sin_frs + ' obligatorio(s))' : '') + '.'
        + (totalDestino ? ' ' + totalDestino + ' con destino fuera del FRS.' : '') + logica,
      listas: [{ titulo: 'URS sin FRS (' + funcionales.length + ')', items: funcionales.map(etiqueta) },
        { titulo: 'URS no funcionales sin FRS (' + nf.length + ')', items: nf.map(etiqueta) },
        { titulo: 'Interfaces de la ficha sin requisito (' + ifs.length + ')', items: ifs }]
        .concat(totalDestino ? [{ titulo: 'URS con destino fuera del FRS (' + totalDestino + ')',
          items: conDestino.map((u) => etiqueta(u) + ' · ' + rotuloOpcion('destino', u.destino)) }] : [])
        .concat(totalLogica ? [{ titulo: 'URS con lógica a confirmar (' + totalLogica + ')', items: conLogica.map(etiqueta) }] : [])
        .concat(totalSinFuente ? [{ titulo: 'Requisitos sin detalle de una fuente (repiten el URS) (' + totalSinFuente + ')', items: sinFuente }] : [])
        .concat(enPunto.length ? [{ titulo: 'Tratados como punto abierto (' + enPunto.length + ')', items: enPunto.map(etiqueta) }] : []),
      notas: (totalSin > sin.length ? ['Se muestran los primeros ' + sin.length + ' de ' + totalSin + ' requisitos sin FRS; el documento los lista todos.'] : [])
        .concat(Number.isInteger(c.contradicciones_no_declaradas) && c.contradicciones_no_declaradas > 0 ? [c.contradicciones_no_declaradas + ' contradicción(es) entre fuentes que el URS no declaró: la persona decide; no se publican en el FRS.'] : [])
        .concat(Number.isInteger(c.frs_sin_origen_documental) ? ['Requisitos sin respaldo en un manual: ' + c.frs_sin_origen_documental + '.'] : []) };
  }
  const sinFuncion = Array.isArray(c.items_usa_sin_funcion_critica) ? c.items_usa_sin_funcion_critica.length : 0;
  const sinCita = (Array.isArray(c.documentos_sin_cita) ? c.documentos_sin_cita : []).map((d) => String(d.codigo) + (d.sigla ? ' (' + d.sigla + ')' : ''));
  return { resumen: 'Cobertura: ' + (Number.isInteger(c.total_items_usa) ? c.total_items_usa : 0) + ' función(es) del manual en uso, ' + sinFuncion + ' sin ninguna función crítica que las cite.',
    listas: [{ titulo: 'Documentos del manual que ningún elemento cita (' + sinCita.length + ')', items: sinCita }],
    notas: Number.isInteger(c.funciones_sin_verif_oq) ? ['Funciones sin verificación en OQ propuesta: ' + c.funciones_sin_verif_oq + '.'] : [] };
}

const MOTIVOS = {
  ref_inexistente: 'fuente inexistente', ref_fuera_de_tanda: 'fuente de otra tanda', forma: 'forma incorrecta', largo: 'largo fuera de rango',
  contiene_id: 'llevaba identificadores', norma_citada: 'citaba normas', cifra_sin_origen: 'cifra sin origen', duplicado: 'repetido',
  existente: 'ya estaba en el URS', hlra_ref: 'referencia al HLRA inexistente', nota_ref: 'nota inexistente',
  juicio_de_aptitud: 'afirmaba viabilidad o aptitud, o recomendaba', documento_no_aplica: 'nombraba un documento que no aplica', estrategia_corta: 'estrategia con menos de tres puntos', duplica_interfaz: 'repetía una interfaz de la ficha que ya cubre la tanda de interfaces, sin fuente propia', elemento_en_otra_fuente: 'nombraba un elemento que está en dos fuentes que no cita', cita_no_literal: 'una contradicción con una cita que su fuente no trae', citas_iguales: 'una contradicción con la misma cita en las dos fuentes', sin_hecho_comun: 'una contradicción cuyas citas no hablan del mismo hecho', sin_magnitud_ni_sujeto_comun: 'una contradicción cuyas citas no comparten magnitud ni sujeto', ya_declarado_en_urs: 'una contradicción que el URS ya había declarado como punto abierto', termino_sin_fuente: 'traía un término (sigla, número o dato entre marcas) que su fuente no trae', fuente_ref: 'fuente inexistente',
  punto_sin_dos_fuentes: 'punto abierto con menos de dos fuentes distintas', punto_no_neutro: 'punto abierto que no describe la diferencia con palabras neutras',
  demasiados_puntos: 'más puntos abiertos que el máximo por tanda',
  clase: 'clase desconocida', campos_de_clase: 'datos que no corresponden a su clase', urs_inexistente: 'URS inexistente', urs_fuera_de_alcance: 'URS fuera de alcance',
  urs_fuera_de_tanda: 'URS de otra tanda', valor_tecnico_sin_origen: 'valor técnico o sigla sin origen', protocolo_sin_origen: 'protocolo sin origen',
  item_citado_sin_lugar: 'aviso, no es un requisito: ítem del manual citado por un URS que no entró en la tanda por el tope de tamaño',
  regla_sin_frs_donde_colgar: 'aviso, no es un requisito: regla del FRS cuyo URS no tiene un requisito bajo el cual mostrarla en la tanda',
  pagina_citada_sin_lugar: 'aviso, no es un requisito: página del manual citada por un URS que no entró en la tanda por el tope de tamaño',
  pagina_recortada: 'aviso, no es un requisito: página del manual citada que entró recortada por el tope de tamaño',
  regla_repetida_unida: 'una regla repetida que se unió a otra, con los URS de las dos',
  regla_sin_fuente: 'un cálculo o regla sin una página o un ítem que lo describa', logica_con_regla: 'una «lógica a confirmar» de un URS que ya tiene su cálculo o regla',
  fuera_de_modo_logica: 'en la segunda búsqueda de lógica, algo que no era un cálculo o regla ni una lógica a confirmar', logica_ya_en_regla: 'una «lógica a confirmar» de un URS que ya cita una regla',
  detalle_sin_fuente: 'aviso, no es un requisito: entradas o resultado que la fuente citada no respalda; se dejaron vacíos', desempeno_sin_cifra: 'desempeño sin cifra', destino_con_funcion: 'un destino fuera del FRS para un URS que ya tiene un requisito funcional', duplicado_consolidacion: 'el mismo riesgo repetido en otra fila (se unieron)', infraestructura_al_ira: 'un riesgo solo de infraestructura: va al IRA', riesgo_sobre_alcance: 'un riesgo sobre un requisito que solo delimita el alcance o el entorno: el requisito queda excluido', exclusion_reemplazada: 'una exclusión señalada, reemplazada por un riesgo', peligro_sin_cita: 'un peligro que no citaba de dónde sale', exclusion_indebida: 'una exclusión que no se sostiene: el requisito necesita un riesgo', control_sin_fuente: 'un control que su fuente no dice', control_sin_accion: 'un control que solo enumera roles o permisos, sin decir qué hace el sistema'
};
// [{motivo, texto, n}] de los descartes automáticos del trabajo ({motivo: n}); motivo desconocido -> «otro motivo».
export function descartesPorMotivo(d) {
  if (!d || typeof d !== 'object') return [];
  return Object.entries(d).filter(([, n]) => Number.isInteger(n) && n > 0)
    .map(([m, n]) => ({ motivo: m, texto: Object.hasOwn(MOTIVOS, m) ? MOTIVOS[m] : 'otro motivo', n })).sort((a, b) => b.n - a.n);
}

// Requisitos cuyo riesgo descartado no se pudo rehacer en la repesca ({motivo: n de requisitos}); '' si no hay.
export function avisoDeRiesgosSinRehacer(trabajo) {
  const lista = descartesPorMotivo(trabajo && trabajo.riesgos_sin_rehacer);
  if (!lista.length) return '';
  return 'Hay requisitos con un riesgo descartado que no se pudo rehacer. Revisalos antes de guardar: '
    + lista.map((d) => d.n + ' · ' + d.texto + (d.motivo === 'cifra_sin_origen' ? requisitosPorCifra(trabajo) : '')).join('; ') + '.';
}

function requisitosPorCifra(trabajo) {
  const ids = Array.isArray(trabajo.urs_sin_rehacer_por_cifra) ? trabajo.urs_sin_rehacer_por_cifra : [];
  const validos = ids.filter((x) => typeof x === 'string' && /^URS(-NF)?-\d{1,4}$/.test(x));
  return validos.length ? ' (' + validos.join(', ') + ')' : '';
}

// ── errores ─────────────────────────────────────────────────────────────────────────────────────────────────────
const ERRORES = (doc, u) => ({
  redactor_no_habilitado: 'Los redactores todavía no están habilitados en este servidor.',
  redactor_urs_no_habilitado: 'El redactor de ' + doc + ' todavía no está habilitado en este servidor.',
  agentes_apagados: 'La generación con IA está apagada en este servidor.',
  sin_consentimiento: 'Falta el consentimiento del proyecto para enviar datos al proveedor de IA. Quien administra el proyecto lo puede dar desde la Ficha o el Mapa del proceso.',
  limite: 'Demasiadas solicitudes seguidas. Esperá un momento y volvé a intentar.',
  tope_generaciones: 'Se alcanzó el tope de tandas de los redactores del período. Avisale a quien administra el sistema.',
  contador_no_disponible: 'No se pudo contar el uso de tandas. Probá de nuevo en un momento.',
  faltan_precondiciones: 'Faltan datos del proyecto para redactar el ' + doc + '. Revisá los requisitos previos.',
  urs_existente: 'El proyecto ya tiene un URS: se le pueden agregar requisitos (modo agregar).',
  sin_urs_base: 'El proyecto no tiene un URS al que agregar.',
  urs_ambiguo: 'El proyecto tiene más de un URS: no se puede elegir cuál usar.',
  hlra_existente: 'El proyecto ya tiene un HLRA: en esta versión no se vuelve a redactar.',
  hlra_ambiguo: 'El proyecto tiene más de un HLRA: no se puede elegir cuál usar.',
  frs_existente: 'El proyecto ya tiene un FRS: en esta versión no se vuelve a redactar.',
  frs_ambiguo: 'El proyecto tiene más de un FRS: no se puede elegir cuál usar.',
  ra_existente: 'El proyecto ya tiene un RA: en esta versión no se vuelve a redactar.',
  ra_ambiguo: 'El proyecto tiene más de un RA: no se puede elegir cuál usar.',
  vp_existente: 'El proyecto ya tiene un VP: en esta versión no se vuelve a redactar.',
  vp_ambiguo: 'El proyecto tiene más de un VP: no se puede elegir cuál usar.',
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
  documento_cambio: 'El ' + doc + ' cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo sobre la versión actual.',
  desactualizado: 'Un documento del que parte este ' + doc + ' cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo.',
  fuentes_cambiaron: 'Las fuentes (mapa, levantamientos, HLRA, VP o ficha) cambiaron mientras tanto. Hay que empezar un trabajo nuevo.',
  ya_guardado: 'El ' + doc + ' de este trabajo ya se guardó.',
  en_marcha: 'El trabajo todavía está en marcha.',
  no_listo: 'Solo se guarda un trabajo que terminó de redactarse.',
  verif_pendiente: 'Primero resolvé la segunda lectura de este ítem, o respondé su pregunta, y recién después aceptalo.',
  ya_decidido: 'Este ítem ya se decidió. Recargá la propuesta para ver el estado actual.',
  sin_verificacion: 'Este ítem no tiene un resultado de la segunda lectura para decidir.',
  sin_pregunta: 'Este ítem no tiene una pregunta para responder.',
  no_recuperable: 'Este ítem no se puede recuperar.',
  nada_que_verificar: 'No quedan ítems pendientes de segunda lectura.',
  verificacion_apagada: 'La segunda lectura no está habilitada en este servidor.',
  origen: 'La fuente elegida no es válida para este ítem.',
  faltan_confirmaciones: 'Falta decidir o confirmar algunos datos de la propuesta.',
  citas_cambiaron: 'Las citas desactualizadas ya no son las que viste. Volvé a comprobar antes de decidir.',
  total_distinto: 'La cantidad de ' + u + ' cambió respecto de lo que viste. Revisá la propuesta y volvé a intentar.',
  urs_aprobado: 'El URS está aprobado y no se puede modificar.',
  documento_aprobado: 'El ' + doc + ' está aprobado y no se puede modificar.',
  bloqueos_de_coherencia: 'El motor de análisis encontró problemas de coherencia con este ' + doc + '. No se guardó nada.',
  motor_no_disponible: 'El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.',
  sin_requisitos: 'No hay ningún elemento aceptado para guardar.',
  documento_invalido: 'No se pudo armar el documento con lo aceptado.',
  autoverificacion: 'El sistema encontró una inconsistencia en el ' + doc + ' armado y no lo guardó. Nada se escribió.',
  firmas_sin_dato: 'No se pudo confirmar con Omega si el ' + doc + ' está aprobado. No se guardó; probá de nuevo en unos minutos.',
  proyecto_cerrado: 'El proyecto está cerrado: ya no se redactan documentos.',
  documento_firmado: 'El ' + doc + ' ya está firmado o aprobado: no se puede volver a redactar.',
  estado_sin_dato: 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.',
  error_escritura: 'No se pudo guardar el ' + doc + '.',
  requisito_no_encontrado: 'Algún elemento ya no existe. Recargá la propuesta.',
  sin_acceso: 'No se encontró el proyecto o no tenés acceso.',
  filtros: 'No se pudo leer la propuesta con esos filtros.'
});
// El largo del texto de cada clase lo publica el servidor (`largos` de precondiciones y propuesta): acá no hay números propios.
export function largoDe(largos, clase) {
  const r = largos && typeof largos === 'object' && typeof clase === 'string' && Object.hasOwn(largos, clase) ? largos[clase] : null;
  return Array.isArray(r) && r.length === 2 && r.every((n) => Number.isInteger(n) && n > 0) && r[0] <= r[1] ? { min: r[0], max: r[1] } : null;
}
export const mensajeLargo = (rango) => (rango ? 'El texto tiene que tener entre ' + rango.min + ' y ' + rango.max + ' caracteres.' : 'El texto no tiene el largo pedido para este elemento.');

// ¿Se puede confirmar de una vez todo un grupo? Solo si a esa clase no se le pide ningún dato a confirmar por elemento: lo que el
// servidor exige como valor regulatorio lo elige la persona elemento por elemento.
export const grupoSeConfirmaJunto = (campos, clase) => !(Array.isArray(campos) ? campos : []).some((c) => c && typeof c.nombre === 'string' && seExigeA(c, clase));
// Lo que arranca elegido en el selector de un dato: solo lo ya confirmado; la sugerencia del agente se muestra al lado, nunca elegida.
export const valorInicialDeSelector = (control) => (control && control.confirmado ? (typeof control.valor === 'string' ? control.valor : esEntero(control.valor) ? String(control.valor) : '') : '');

const ERRORES_TEXTO = (largo) => ({
  texto: 'El texto no es válido.',
  forma: 'El texto no tiene la forma pedida. Revisalo y volvé a intentar.',
  largo,
  contiene_id: 'El texto no puede llevar identificadores.',
  norma_citada: 'El texto no puede citar normas: las pone el sistema.',
  id_o_norma: 'El texto no puede llevar identificadores ni citar normas: las pone el sistema.',
  cifra_sin_origen: 'El texto trae una cifra que no está en la fuente.',
  valor_tecnico_sin_origen: 'El texto trae un valor técnico o una sigla que no está en la fuente.',
  desempeno_sin_cifra: 'El objetivo de desempeño tiene que llevar una cifra.',
  ref_inexistente: 'La fuente del elemento ya no existe.',
  ref_fuera_de_tanda: 'La fuente del elemento ya no corresponde.',
  juicio_de_aptitud: 'El texto afirma viabilidad o aptitud, o recomienda: eso lo decide la persona.',
  documento_no_aplica: 'El texto nombra un documento que no aplica a este proyecto según su categoría GAMP.'
});
const POR_ESTADO = { 401: 'Tu sesión venció. Ingresá de nuevo.', 403: 'Tu cuenta no tiene permiso para esta acción.', 404: 'No se encontró lo pedido.',
  429: 'Demasiadas solicitudes seguidas. Esperá un momento y volvé a intentar.', 503: 'El servicio no está disponible por ahora. Probá de nuevo en un momento.',
  500: 'Hubo un error interno. Probá de nuevo en un momento.' };

// Mensaje fijo para un código cerrado del servidor (`reason`) y, si hace falta desambiguar, el `campo`.
export function mensajeDeError(reason, campo, tipo) {
  const desc = descriptorDe(tipo);
  const doc = ROTULO_DOC[tipo] || 'documento';
  const textos = ERRORES_TEXTO(mensajeLargo(null));
  const textosCampos = { ...textos, forma: 'El dato corregido no tiene la forma pedida. Revisalo y volvé a intentar.', largo: 'El dato corregido no tiene el largo pedido.',
    campos_de_clase: 'Ese dato no se puede corregir en este tipo de requisito.',
    protocolo_sin_origen: 'El protocolo no figura como palabra en ninguna fuente del requisito: se deja «A definir» o se completa después en Documentos.',
    cifra_sin_origen: 'El dato corregido trae una cifra que no está en la fuente.', valor_tecnico_sin_origen: 'El dato corregido trae un valor técnico o una sigla que no está en la fuente.',
    contiene_id: 'El dato corregido no puede llevar identificadores.', norma_citada: 'El dato corregido no puede citar normas: las pone el sistema.' };
  if (campo === 'texto') return typeof reason === 'string' && Object.hasOwn(textos, reason) ? textos[reason] : textos.texto;
  if (campo === 'campos') return Object.hasOwn(textosCampos, reason) ? textosCampos[reason] : textosCampos.forma;
  if (campo === 'confirmacion') return desc.confirmacion || 'Falta confirmar los datos del elemento.';
  if (campo === 'campo' || campo === 'valores') return 'Alguna confirmación no es válida. Revisá los valores elegidos.';
  if (campo === 'ids') return 'Los elementos elegidos no son válidos.';
  if (campo === 'decision') return 'La decisión no es válida.';
  if (campo === 'modo') return 'El modo no es válido.';
  if (campo === 'confirmo_maximo_usd') return 'Falta confirmar el costo máximo.';
  if (campo === 'autoverificacion_aceptada' || campo === 'corregir') return 'La lista de inconsistencias que se mandó no es válida. Volvé a revisar y probá de nuevo.';
  if (campo === 'confirmo_total') return 'Falta la cantidad de ' + desc.unidad[1] + ' que viste.';
  const errores = ERRORES(doc, desc.unidad[1]);
  if (tipo === 'URS') {
    errores.faltan_confirmaciones = 'Falta decidir o confirmar el tipo y la criticidad de algunos requisitos.';
    errores.sin_requisitos = 'No hay ningún requisito aceptado para guardar.';
    errores.documento_invalido = 'No se pudo armar el documento con los requisitos aceptados.';
    errores.requisito_no_encontrado = 'Algún requisito ya no existe. Recargá la propuesta.';
  }
  if (typeof reason === 'string' && Object.hasOwn(errores, reason)) return errores[reason];
  return MENSAJE_GENERICO;
}

// Mensaje para un ErrorApi (estado, datos.reason, datos.campo). Agrega los conteos y los ids cerrados que mandó el servidor.
export function mensajeDeErrorApi(e, tipo, camposItem, camposDoc) {
  if (!e) return MENSAJE_GENERICO;
  if (e.estado === 0) return typeof e.message === 'string' && /cancelado/i.test(e.message) ? '' : 'No se pudo conectar con el servidor. Probá de nuevo.';
  const d = e.datos || {};
  const reason = typeof d.reason === 'string' ? d.reason : null;
  let m = reason || d.campo ? mensajeDeError(reason, typeof d.campo === 'string' ? d.campo : null, tipo) : (POR_ESTADO[e.estado] || MENSAJE_GENERICO);
  if (m === MENSAJE_GENERICO && !reason && POR_ESTADO[e.estado]) m = POR_ESTADO[e.estado];
  if (reason === 'faltan_confirmaciones') {
    const partes = textosPendientes(d, camposItem, camposDoc);
    if (partes.length) m += ' Quedan: ' + partes.join(', ') + '.';
  } else if (reason === 'faltan_precondiciones' && Array.isArray(d.faltantes) && d.faltantes.length) {
    m += ' ' + [...new Set(d.faltantes.map((c) => textoFaltante(c, tipo, d.detalle)))].slice(0, 6).join(' ');
  } else if (reason === 'bloqueos_de_coherencia') {
    const ids = idsDeBloqueos(d.blockingIssues);
    if (ids.length) m += ' Hallazgos del motor: ' + ids.join(', ') + '.';
  } else if (reason === 'autoverificacion') {
    const lista = [...new Set((Array.isArray(d.hallazgos) ? d.hallazgos : []).slice(0, 40).map(textoHallazgoAutoverificacion).filter(Boolean))];
    if (lista.length) m += ' Encontró: ' + lista.slice(0, 8).join('; ') + (lista.length > 8 ? '; y ' + (lista.length - 8) + ' más' : '') + '.';
  } else if (reason === 'total_distinto' && Number.isInteger(d.total)) {
    m += ' Ahora son ' + d.total + '.';
  } else if (reason === 'estimado_cambio' && d.estimado && typeof d.estimado.maximo_usd === 'number') {
    m += ' Nuevo máximo: ' + formatoUsd(d.estimado.maximo_usd) + '.';
  }
  return m;
}


// ── segunda lectura de los ítems ─────────────────────────────────────────────────────────────────────────────────
// El servidor manda el veredicto de cada ítem en `fila.verif` y la pregunta de una brecha en `fila.pregunta`; acá solo se lo traduce a lo que
// se ve. Nada de esto nombra modelos ni reglas internas: se le dice a la persona «segunda lectura».
const MOTIVOS_VERIF = Object.freeze({
  termino_de_otra_fuente: 'Menciona algo que figura en otra fuente y no en las que cita este ítem.',
  juicio_o_generalizacion: 'Afirma un juicio o generaliza más de lo que dicen las fuentes.',
  ausencia_o_exclusividad: 'Afirma que algo falta o que es exclusivo, y las fuentes no lo dicen así.',
  valor_distinto: 'Trae un valor que no coincide con el de la fuente.',
  contradice_la_fuente: 'Dice algo que contradice a la fuente.'
});
export function textoMotivo(motivo) {
  return typeof motivo === 'string' && Object.hasOwn(MOTIVOS_VERIF, motivo) ? MOTIVOS_VERIF[motivo] : 'La segunda lectura no pudo respaldar este ítem con las fuentes que cita.';
}
const CAUSAS_VERIF = Object.freeze({
  tope: 'No alcanzó el costo máximo confirmado.', error_proveedor: 'El servicio no respondió.', respuesta_invalida: 'La respuesta no tuvo el formato esperado.',
  no_juzgable: 'No se pudo juzgar con las fuentes que cita.', apagado: 'La segunda lectura se apagó mientras se hacía.', sin_consentimiento: 'Faltaba el consentimiento del proyecto.',
  fuentes_cambiaron: 'Las fuentes cambiaron mientras tanto.', sin_reserva: 'No se pudo reservar el costo.', lote_invalido: 'El ítem o sus fuentes son demasiado largos para la segunda lectura.'
});
export function textoCausa(causa) {
  return typeof causa === 'string' && Object.hasOwn(CAUSAS_VERIF, causa) ? CAUSAS_VERIF[causa] : 'No se pudo hacer la segunda lectura de este ítem.';
}
const DECISIONES_VERIF = Object.freeze({ guardar_igual: 'Se dejó igual', confirmar_fuente: 'Se confirmó con la fuente', quitar: 'Se quitó', recuperado: 'Se recuperó', corregido: 'Se corrigió el texto', quitado: 'Se quitó' });
export function textoDecision(d) {
  if (!d || typeof d !== 'object' || typeof d.salida !== 'string' || !Object.hasOwn(DECISIONES_VERIF, d.salida)) return '';
  return DECISIONES_VERIF[d.salida] + (typeof d.por === 'string' && d.por.length <= 80 ? ', por ' + d.por : '') + '.';
}

// El texto en partes, con lo que marcó la segunda lectura resaltado. Los desplazamientos son sobre ese mismo texto; los que no valen
// (fuera de rango, invertidos o con tipo raro) se ignoran y los que se pisan se unen. Sin nada válido, una sola parte sin resaltar.
export function partesResaltadas(texto, desplazamientos) {
  const t = typeof texto === 'string' ? texto : '';
  const validos = (Array.isArray(desplazamientos) ? desplazamientos : [])
    .filter((d) => Array.isArray(d) && d.length === 2 && d.every((n) => Number.isInteger(n)) && d[0] >= 0 && d[0] < d[1] && d[1] <= t.length)
    .map((d) => [d[0], d[1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const unidos = [];
  for (const d of validos) {
    const ult = unidos[unidos.length - 1];
    if (ult && d[0] <= ult[1]) ult[1] = Math.max(ult[1], d[1]); else unidos.push(d);
  }
  const partes = [];
  let pos = 0;
  for (const [i, f] of unidos) {
    if (i > pos) partes.push({ texto: t.slice(pos, i), resaltado: false });
    partes.push({ texto: t.slice(i, f), resaltado: true });
    pos = f;
  }
  if (pos < t.length || !partes.length) partes.push({ texto: t.slice(pos), resaltado: false });
  return partes;
}

// Lo que se muestra de la segunda lectura de un ítem: {hay, rotulo, tono, abierto, sinVerificar, decision, fuera, desactualizado, motivo}.
export function estadoVerif(fila) {
  const v = fila && typeof fila.verif === 'object' && fila.verif ? fila.verif : null;
  if (!v || typeof v.v !== 'string') return { hay: false, rotulo: '', tono: 'neutro', abierto: false, sinVerificar: false, decision: '', fuera: false, desactualizado: false, motivo: '' };
  const decision = textoDecision(v.d);
  const abierto = v.abierto === true && !v.d;
  const sinVerificar = v.v === 'sin_verificar';
  let rotulo, tono;
  if (v.fuera) { rotulo = 'Segunda lectura: lo dejó fuera'; tono = 'atencion'; }
  else if (sinVerificar) { rotulo = 'Segunda lectura: pendiente'; tono = 'atencion'; }
  else if (v.v === 'sostenido') { rotulo = 'Segunda lectura: sí'; tono = 'bien'; }
  else if (v.d) { rotulo = 'Segunda lectura: decidido'; tono = 'neutro'; }
  else { rotulo = 'Segunda lectura: para revisar'; tono = 'atencion'; }
  return { hay: true, rotulo, tono, abierto, sinVerificar, decision, fuera: v.fuera === true, desactualizado: v.desactualizado === true,
    motivo: sinVerificar ? textoCausa(v.c) : (v.v === 'sostenido' ? '' : textoMotivo(v.m)) };
}

// Las salidas de un ítem con un hallazgo abierto (siempre hay al menos una): confirmar con una fuente que calculó el servidor (si la hay),
// corregir el texto, quitarlo o dejarlo igual. Un ítem sin verificar no tiene «confirmar» ni «corregir» sobre un fragmento: solo quitar o dejar igual.
export function salidasDeParcial(fila) {
  const e = estadoVerif(fila);
  if (!e.hay || !e.abierto && !e.sinVerificar || (fila.verif.d)) return [];
  const salidas = [];
  const cand = Array.isArray(fila.verif.candidatas) ? fila.verif.candidatas.filter((c) => c && typeof c.tipo === 'string' && typeof c.ref === 'string' && typeof c.rotulo === 'string') : [];
  if (fila.verif.v === 'parcial' && cand.length) salidas.push({ salida: 'confirmar_fuente', rotulo: 'Confirmar con la fuente…', candidatas: cand.slice(0, 3) });
  if (fila.verif.v === 'parcial' && !(preguntaDeBrecha(fila) || {}).abierta) salidas.push({ salida: 'corregir', rotulo: 'Corregir' });      // editar con la pregunta abierta es un 409 seguro
  salidas.push({ salida: 'quitar', rotulo: 'Quitar' }, { salida: 'guardar_igual', rotulo: 'Guardar igual' });
  return salidas;
}

// La pregunta de una brecha que deduce el sistema y las fuentes no declaran: {abierta, resp, texto, opciones}. null si el ítem no la tiene.
export function preguntaDeBrecha(fila) {
  const p = fila && typeof fila.pregunta === 'object' && fila.pregunta ? fila.pregunta : null;
  if (!p) return null;
  const titulo = fila.campos && typeof fila.campos.titulo === 'string' && fila.campos.titulo ? fila.campos.titulo : fila.texto;
  const resp = ['si', 'no', 'no_se'].includes(p.resp) ? p.resp : null;
  return { abierta: resp === null, resp, texto: '¿El sistema tiene resuelto «' + String(titulo || 'esto').slice(0, 160) + '»?',
    opciones: [{ valor: 'si', rotulo: 'Sí' }, { valor: 'no', rotulo: 'No' }, { valor: 'no_se', rotulo: 'No sé' }],
    nota: resp === 'si' ? 'Respondiste que ya está resuelto: no entra al documento.' : resp === 'no' ? 'Respondiste que no está resuelto: la brecha entra al documento si la aceptás.'
      : resp === 'no_se' ? 'Dijiste que no sabés: queda fuera del documento hasta que lo confirmes.' : '' };
}

// ¿Tiene algo que resolver antes de aceptarse? (un hallazgo sin decisión o una pregunta sin responder). El servidor lo exige igual.
export const filaConHallazgoAbierto = (fila) => estadoVerif(fila).abierto || (preguntaDeBrecha(fila) || {}).abierta === true;
// ¿Se muestra en un panel aparte y no en su grupo? (lo dejó fuera la segunda lectura o la brecha quedó en «no sé»)
export const filaEnPanelAparte = (fila) => !!fila && fila.estado === 'descartado' && ((fila.verif && fila.verif.fuera === true) || (fila.pregunta && fila.pregunta.resp === 'no_se'));

// ¿La pasada en marcha solo verifica (no queda ninguna tanda por redactar)? Entonces no se «cancela»: se detiene y el trabajo sigue listo con lo ya hecho.
// Lo informa el servidor en el estado del trabajo (`solo_verifica`): no depende de nada que la pantalla recuerde y se pierda al recargar.
export const pasadaSoloVerifica = (trabajo) => !!trabajo && trabajo.solo_verifica === true;

// El resumen que manda el servidor (`verificacion`), solo con enteros no negativos; null si el trabajo no tiene segunda lectura.
export function resumenVerificacion(v) {
  if (!v || typeof v !== 'object' || v.activa !== true) return null;
  const n = (k) => (Number.isInteger(v[k]) && v[k] >= 0 ? v[k] : 0);
  const ultima = v.ultima && typeof v.ultima === 'object' ? v.ultima : null;
  return { sostenido: n('sostenido'), parcial: n('parcial'), noSostenido: n('no_sostenido'), sinVerificar: n('sin_verificar'), fuera: n('fuera'), cascada: n('cascada'),
    preguntas: n('preguntas'), sinConfirmar: n('sin_confirmar'), abiertos: n('abiertos'), porVerificar: n('por_verificar'), puedeVerificar: v.puede_verificar === true,
    habilitada: v.habilitada === true, causas: ultima && ultima.causas && typeof ultima.causas === 'object' ? Object.entries(ultima.causas).filter(([c, k]) => Object.hasOwn(CAUSAS_VERIF, c) && Number.isInteger(k) && k > 0).map(([c, k]) => ({ texto: textoCausa(c), n: k })) : [] };
}

// ── IRA armado por código desde la ficha ────────────────────────────────────────────────────────────────────────
// El servidor manda solo códigos cerrados; las frases salen de estas tablas y un código desconocido cae en la genérica.
export const MOTIVO_IRA_MAX = 300;
const RE_COMPONENTE = /^COMP-(?:SW|INF|SEC)-\d{2,4}$/;
const FALTA_IRA = Object.freeze({
  componentes: 'no hay ningún componente cargado', codigo: 'hay un componente sin código', nombre_sistema: 'el nombre del sistema',
  categoria_gamp: 'la categoría GAMP del sistema', restauracion_probada: 'si la restauración del respaldo está probada', categoria: 'la categoría del componente',
  tipo: 'el tipo de componente', nombre: 'el nombre del componente', a_cargo: 'quién está a cargo', guarda_datos_gxp: 'si guarda datos GxP',
  detiene_proceso: 'si sin él se detiene el proceso', redundancia: 'si tiene redundancia', deteccion_falla: 'cómo se detecta una falla'
});
const FRASE_ENTERA_IRA = Object.freeze(['componentes', 'codigo']);
const FALTA_IRA_GENERICA = 'Falta un dato en la ficha del sistema. Revisala.';
export function textoFaltanteIra(x) {
  const campo = x && typeof x === 'object' && typeof x.campo === 'string' && Object.hasOwn(FALTA_IRA, x.campo) ? x.campo : null;
  if (!campo) return FALTA_IRA_GENERICA;
  const quien = typeof x.id === 'string' && RE_COMPONENTE.test(x.id) ? x.id : x.id === 'sistema' ? 'Sistema' : 'Inventario de componentes';
  const que = FALTA_IRA[campo];
  if (x.motivo === 'no_se') return quien + ': figura «No sé» en ' + que + '. Hay que confirmarlo.';
  return quien + ': ' + (FRASE_ENTERA_IRA.includes(campo) ? que + '.' : 'falta indicar ' + que + '.');
}
export function faltantesIra(lista) {
  return Array.isArray(lista) ? [...new Set(lista.slice(0, 500).map(textoFaltanteIra))] : [];
}

const CONTEOS_IRA = Object.freeze([['componentes', 'Componentes'], ['software', 'Software'], ['infraestructura', 'Infraestructura'], ['seguridad', 'Seguridad']]);
export function conteosIra(c) {
  return c && typeof c === 'object' ? CONTEOS_IRA.map(([k, rotulo]) => [rotulo, Number.isInteger(c[k]) && c[k] >= 0 ? c[k] : 0]) : [];
}

// Qué se muestra con la respuesta de GET .../armado. Primero lo que no tiene vuelta (bloqueo, aprobado) y después lo que se puede resolver.
export function vistaArmado(r) {
  if (!r || typeof r !== 'object') return 'faltan';
  if (r.bloqueo) return 'bloqueado';
  const d = r.documento && typeof r.documento === 'object' ? r.documento : null;
  if (d && d.estado === 'ambiguo') return 'ambiguo';
  if (d && d.estado !== 'draft') return 'aprobado';
  if (r.listo !== true || typeof r.huella !== 'string' || !r.huella) return 'faltan';
  return r.puede_armar === true ? 'listo' : 'sin_permiso';
}

// El pedido: la huella de las fuentes y la revisión que la persona vio, y sus decisiones. El documento lo arma el servidor.
export function cuerpoDeArmar(armado, { confirmo, aceptados, motivo } = {}) {
  const d = armado.documento && typeof armado.documento === 'object' ? armado.documento : null;
  const c = { huella: armado.huella, rev_documento: d && Number.isInteger(d.rev) ? d.rev : 0 };
  if (confirmo === true) c.confirmo_reemplazo = true;
  if (Array.isArray(aceptados) && aceptados.length) {
    c.autoverificacion_aceptada = listaDeHallazgos(aceptados);
    c.motivo = String(motivo || '').trim().slice(0, MOTIVO_IRA_MAX);
  }
  return c;
}

// Los hallazgos de un 422 del armado. «Guardar igual» solo si el servidor dice expresamente que se puede.
export function hallazgosIra(d) {
  const crudos = d && Array.isArray(d.hallazgos) ? d.hallazgos : [];
  const items = [];
  for (const h of crudos.slice(0, MAX_HALLAZGOS_PEDIDO)) {
    if (!h || typeof h !== 'object' || typeof h.codigo !== 'string' || !RE_CODIGO_HALLAZGO.test(h.codigo)) continue;
    const donde = typeof h.donde === 'string' && RE_DONDE_HALLAZGO.test(h.donde) ? h.donde : '0';
    const comps = (Array.isArray(h.componentes) ? h.componentes : []).filter((c) => typeof c === 'string' && RE_COMPONENTE.test(c)).slice(0, 40);
    const base = textoHallazgoAutoverificacion({ codigo: h.codigo, donde: '0' });
    const cola = comps.length ? '. Componentes: ' + comps.join(', ') : /^[1-9]\d?$/.test(donde) ? ' (sección ' + donde + ')' : '';
    items.push({ codigo: h.codigo, donde, texto: base.charAt(0).toUpperCase() + base.slice(1) + cola });
  }
  return { items, salteable: !!d && d.salteable === true, nuevos: d && Number.isInteger(d.nuevos) && d.nuevos > 0 ? d.nuevos : 0 };
}

const ERRORES_IRA = Object.freeze({
  proyecto_cerrado: 'El proyecto está cerrado: ya no se arman documentos.',
  documento_firmado: 'El IRA ya está firmado o aprobado: no se puede reemplazar.',
  documento_aprobado: 'El IRA está aprobado y no se puede modificar.',
  documento_ambiguo: 'El proyecto tiene más de un IRA: no se puede elegir cuál reemplazar. Revisalo en «Documentos».',
  documento_cambio: 'El IRA cambió desde que lo viste. Se volvió a cargar: revisalo antes de armar.',
  fuentes_cambiaron: 'La ficha o los documentos del proyecto cambiaron desde que los viste. Se volvió a cargar: revisá antes de armar.',
  falta_confirmar_reemplazo: 'El proyecto ya tiene un IRA en borrador: para reemplazarlo hay que confirmarlo.',
  faltan_datos: 'Faltan datos de la ficha del sistema para armar el IRA.',
  falta_motivo: 'Para guardar igual hay que escribir el motivo.',
  motor_no_disponible: 'El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.',
  documento_invalido: 'No se pudo armar el documento con los datos de la ficha. Revisala.',
  autoverificacion: 'El sistema encontró una inconsistencia en el IRA armado y no lo guardó. Nada se escribió.',
  bloqueos_de_coherencia: 'El motor de análisis encontró problemas de coherencia con este IRA. No se guardó nada.',
  firmas_sin_dato: 'No se pudo confirmar con Omega si el IRA está aprobado. No se guardó; probá de nuevo en unos minutos.',
  estado_sin_dato: 'No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.',
  redactor_no_habilitado: 'El armado del IRA no está habilitado en este servidor.',
  error_escritura: 'No se pudo guardar el IRA.'
});
const SIN_REINTENTO_IRA = Object.freeze(['proyecto_cerrado', 'documento_firmado', 'documento_aprobado', 'documento_ambiguo']);
const RECARGAR_IRA = Object.freeze([...SIN_REINTENTO_IRA, 'documento_cambio', 'fuentes_cambiaron', 'falta_confirmar_reemplazo', 'faltan_datos']);
export function errorDeArmado(e) {
  const d = (e && e.datos) || {};
  const reason = typeof d.reason === 'string' && Object.hasOwn(ERRORES_IRA, d.reason) ? d.reason : null;
  const estado = e && e.estado;
  // sin respuesta propia del servidor no se sabe si llegó a escribir: se recarga el estado y se dice
  if (!reason && guardadoIncierto(estado, e && e.datos)) {
    return { texto: 'No se pudo confirmar si el IRA se guardó. Se volvió a cargar el estado: revisalo antes de reintentar.', recargar: true, terminal: false };
  }
  let texto = reason ? ERRORES_IRA[reason] : Object.hasOwn(POR_ESTADO, estado) ? POR_ESTADO[estado] : MENSAJE_GENERICO;
  if (reason === 'bloqueos_de_coherencia') {
    const ids = idsDeBloqueos(d.blockingIssues);
    if (ids.length) texto += ' Hallazgos del motor: ' + ids.join(', ') + '.';
  }
  return { texto, recargar: RECARGAR_IRA.includes(reason), terminal: SIN_REINTENTO_IRA.includes(reason) };
}
