// Logica pura de la ficha del sistema (sin DOM): etiquetas, textos de origen y armado de filas para mostrar.
// Todo texto que llega de los datos se devuelve como texto; quien dibuja lo agrega siempre como nodo de texto.

export const ETIQUETAS_AREA = {
  identificacion: '1 Identificación',
  instalacion: '2 Instalación y ubicación',
  proveedor: '3 Proveedor',
  responsables: '4 Responsables y usuarios',
  procesos: '5 Procesos que soporta',
  interfaces: '6 Interfaces con otros sistemas',
  documentos: '7 Documentos del sistema',
  mantenimiento: '8 Mantenimiento del estado validado',
  ia: '9 Uso de inteligencia artificial'
};

// Una por cada clave del catalogo de campos del servidor.
export const ETIQUETAS_CAMPO = {
  'identificacion.nombre_sistema': 'Nombre del sistema',
  'identificacion.codigo_sistema': 'Código del sistema',
  'identificacion.cliente': 'Cliente',
  'identificacion.funcion_gxp': 'Tipo y función GxP',
  'identificacion.version_sistema': 'Versión del sistema',
  'identificacion.categoria_gamp': 'Categoría GAMP',
  'identificacion.criticidad_gxp': 'Criticidad GxP',
  'instalacion.planta': 'Planta',
  'instalacion.area': 'Área',
  'instalacion.alojamiento': 'Alojamiento',
  'instalacion.alojamiento_detalle': 'Detalle del alojamiento',
  'proveedor.razon_social': 'Razón social',
  'proveedor.evaluacion': 'Evaluación del proveedor',
  'proveedor.evaluacion_fecha': 'Fecha de la evaluación',
  'proveedor.soporte': 'Soporte',
  'responsables.dueno_proceso': 'Dueño del proceso',
  'responsables.dueno_sistema': 'Dueño del sistema',
  'ia.incluye_ia': '¿Incluye funciones de IA?',
  'ia.decide_gxp': '¿Decide algo GxP?',
  'ia.cambia_con_uso': '¿Cambia con el uso?',
  'ia.desactivable': '¿Se puede desactivar?',
  'ia.detalle': 'Detalle',
  'mantenimiento.estado_validado': 'Estado validado'
};

// Columnas de las tablas de la ficha: lista -> columna -> rotulo.
export const ETIQUETAS_COLUMNA = {
  roles_usuarios: { rol: 'Rol', cantidad: 'Cantidad de usuarios' },
  procesos: { nombre: 'Proceso', gxp: 'GxP', criticidad: 'Criticidad', decision: 'Decisión que soporta', justificacion: 'Justificación' },
  interfaces: { nombre: 'Interfaz', sentido: 'Sentido', datos: 'Datos que intercambia', situacion: 'Situación' },
  documentos_cliente: { codigo: 'Código', titulo: 'Documento', version: 'Versión', elaboro: 'Elaboró', aprobo: 'Aprobó', fecha: 'Fecha', ubicacion: 'Ubicación' }
};

export const ETIQUETAS_ESTADO = {
  sin_validar: 'Sin validar',
  en_validacion: 'En validación',
  vigente: 'Vigente',
  vigente_con_observaciones: 'Vigente con observaciones',
  vencido: 'Vencido',
  suspendido: 'Suspendido'
};

// Etiquetas de las listas cerradas, por grupo. GRUPO_DE_CLAVE dice que grupo usa cada campo o columna.
export const ETIQUETAS_VALOR = {
  alojamiento: { local: 'En la planta', nube_proveedor: 'Nube del proveedor', nube_cliente: 'Nube del cliente', hibrido: 'Híbrido', otro: 'Otro' },
  evaluacion: { sin_evaluar: 'Sin evaluar', aprobada: 'Aprobada', aprobada_con_condiciones: 'Aprobada con condiciones', no_aprobada: 'No aprobada' },
  si_no: { si: 'Sí', no: 'No', no_se: 'No se sabe' },
  nivel: { alta: 'Alta', media: 'Media', baja: 'Baja' },
  sentido: { entrada: 'Entrada', salida: 'Salida', ambos: 'En ambos sentidos' },
  situacion: { validada: 'Validada', sin_validar: 'Sin validar', sin_definir: 'Sin definir' },
  estado: ETIQUETAS_ESTADO
};

export const GRUPO_DE_CLAVE = {
  'identificacion.criticidad_gxp': 'nivel',
  'instalacion.alojamiento': 'alojamiento',
  'proveedor.evaluacion': 'evaluacion',
  'ia.incluye_ia': 'si_no',
  'ia.decide_gxp': 'si_no',
  'ia.cambia_con_uso': 'si_no',
  'ia.desactivable': 'si_no',
  'mantenimiento.estado_validado': 'estado',
  'procesos.gxp': 'si_no',
  'procesos.criticidad': 'nivel',
  'interfaces.sentido': 'sentido',
  'interfaces.situacion': 'situacion'
};

const CLAVES_FECHA = ['proveedor.evaluacion_fecha', 'documentos_cliente.fecha'];

const dos = (n) => String(n).padStart(2, '0');

// '2026-12-10' -> '10/12/2026'. Cualquier otra cosa devuelve null.
function fechaIso(texto) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(texto));
  return m ? m[3] + '/' + m[2] + '/' + m[1] : null;
}

// Marca de tiempo del servidor (segundos) -> dd/mm/aaaa. Sin dato valido devuelve null.
function fechaDeMarca(valor) {
  if (typeof valor !== 'number' || !Number.isFinite(valor) || valor <= 0) return null;
  const f = new Date(valor < 1e12 ? valor * 1000 : valor);
  if (Number.isNaN(f.getTime())) return null;
  return dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear();
}

export function textoValor(clave, valor) {
  if (valor === null || valor === undefined || valor === '') return 'Pendiente';
  const grupo = GRUPO_DE_CLAVE[clave];
  if (grupo && typeof valor === 'string') {
    const t = ETIQUETAS_VALOR[grupo][valor];
    return Object.prototype.hasOwnProperty.call(ETIQUETAS_VALOR[grupo], valor) && t ? t : valor;
  }
  if (CLAVES_FECHA.includes(clave)) return fechaIso(valor) || String(valor);
  return String(valor);
}

export function etiquetaEstado(valor) {
  return Object.prototype.hasOwnProperty.call(ETIQUETAS_ESTADO, valor) ? ETIQUETAS_ESTADO[valor] : 'Sin dato';
}

const ORIGEN_CON_FUENTE = ['prueba', 'documento', 'declarado'];

// «Nombre (usuario)» si el servidor informo el nombre; si no, solo el usuario.
export function nombreAutor(usuario, autores) {
  if (typeof usuario !== 'string' || !usuario.trim()) return null;
  const u = usuario.trim();
  const mapa = autores && typeof autores === 'object' ? autores : {};
  const n = Object.prototype.hasOwnProperty.call(mapa, u) && typeof mapa[u] === 'string' ? mapa[u].trim() : '';
  return n && n !== u ? n + ' (' + u + ')' : u;
}

export function textoOrigen(origen, autores) {
  if (!origen || typeof origen !== 'object' || origen.tipo === 'pendiente') return 'Pendiente';
  const ref = typeof origen.ref === 'string' && origen.ref.trim() ? origen.ref.trim() : null;
  switch (origen.tipo) {
    case 'prueba': return ref ? 'Prueba: ' + ref : 'Prueba';
    case 'documento': return ref ? 'Documento: ' + ref : 'Documento';
    case 'declarado': return ref ? 'Declarado: ' + ref : 'Declarado';
    case 'editado': {
      const por = nombreAutor(origen.por, autores);
      if (por) {
        const f = fechaDeMarca(origen.en);
        return 'Editado por ' + por + (f ? ' el ' + f : '');
      }
      return ref || 'Administración';   // sin persona: la referencia (p. ej. la decision de la categoria) o la administracion
    }
    default: return 'Pendiente';
  }
}

// 'ok' (con fuente), 'atencion' (cargado a mano, sin fuente) o 'pendiente'. Solo sirve para elegir la clase de color.
export function tonoOrigen(origen) {
  if (!origen || typeof origen !== 'object' || origen.tipo === 'pendiente') return 'pendiente';
  return ORIGEN_CON_FUENTE.includes(origen.tipo) ? 'ok' : 'atencion';
}

export function resumenOrigen(ind) {
  const o = ind && ind.origen;
  const con = o && Number.isFinite(o.con_fuente) ? o.con_fuente : 0;
  const total = o && Number.isFinite(o.total) ? o.total : 0;
  return con + ' de ' + total + ' datos con fuente';
}

export const AVISOS = {
  sin_firmas: 'Sin conexión con la Suite de Firmas: algunos datos pueden estar incompletos',
  varios_vsr: 'Hay más de un informe de cierre (VSR) en el proyecto: no se propone el estado vigente hasta que quede uno solo.',
  varios_hlra: 'Hay más de una evaluación de riesgo de alto nivel (HLRA): no se tomó la criticidad de ninguna.',
  varios_urs: 'Hay más de un documento de requisitos de usuario (URS): no se tomaron los roles de usuarios de ninguno.',
  vsr_ya_no_sellado: 'El informe de cierre (VSR) ya no figura como aprobado en Firmas. Revisá el estado validado.'
};
export const AVISO_PROPUESTA = 'Esta ficha todavía no se guardó. Revisala y guardala para empezar el historial.';
export const AVISO_CONFLICTO = 'El sistema propone otro valor. Se resuelve al editar.';
export const NOTA_GAMP = 'Solo se lee acá: la categoría se cambia desde la clasificación GAMP del panel de agentes, que deja registro.';
export const TEXTO_MANTENIMIENTO = 'El resto se completa en la etapa de mantenimiento.';

// Avisos del servidor en castellano claro. Un aviso desconocido no se muestra; no se repite ninguno.
export function textosDeAvisos(avisos) {
  const salida = [];
  for (const a of Array.isArray(avisos) ? avisos : []) {
    const t = typeof a === 'string' && Object.prototype.hasOwnProperty.call(AVISOS, a) ? AVISOS[a] : null;
    if (t && !salida.includes(t)) salida.push(t);
  }
  return salida;
}

export function etiquetaDeLista(nombre) {
  const claves = { roles_usuarios: 'Usuarios por rol', procesos: 'Procesos', interfaces: 'Interfaces', documentos_cliente: 'Documentos del cliente' };
  return claves[nombre] || 'Lista';
}

// Una fila de lista, en texto, para mostrar en un conflicto: «Rol (cantidad)» o la primera columna.
export function textoDeFilaLista(nombre, datos) {
  const d = datos && typeof datos === 'object' ? datos : {};
  const col = Object.keys(ETIQUETAS_COLUMNA[nombre] || {})[0];
  const v = col ? d[col] : null;
  return v === null || v === undefined || v === '' ? 'Pendiente' : String(v);
}

// Etiqueta de la clave de un conflicto ('area.campo' o 'lista:nombre').
export function etiquetaDeConflicto(clave) {
  if (typeof clave === 'string' && clave.startsWith('lista:')) return etiquetaDeLista(clave.slice(6));
  return ETIQUETAS_CAMPO[clave] || 'Dato';
}

// Texto de un valor guardado o propuesto en un conflicto (escalar o lista de filas).
export function textoDeConflicto(clave, valor) {
  if (typeof clave === 'string' && clave.startsWith('lista:')) {
    const nombre = clave.slice(6);
    const filas = Array.isArray(valor) ? valor : [];
    return filas.length ? filas.map((f) => textoDeFilaLista(nombre, f)).join(', ') : 'Sin filas';
  }
  return textoValor(clave, valor);
}

// Areas con campos sueltos, en el orden de la ficha: [{area, titulo, filas:[{clave, etiqueta, valor, origen}]}].
// El area 8 (mantenimiento) no va: se dibuja aparte con el estado validado. Un area sin campos no se devuelve.
export function agruparPorArea(ficha) {
  const areas = ficha && ficha.areas && typeof ficha.areas === 'object' ? ficha.areas : {};
  const salida = [];
  for (const area of Object.keys(ETIQUETAS_AREA)) {
    if (area === 'mantenimiento' || !areas[area] || typeof areas[area] !== 'object') continue;
    const filas = [];
    for (const [campo, dato] of Object.entries(areas[area])) {
      const clave = area + '.' + campo;
      if (!Object.prototype.hasOwnProperty.call(ETIQUETAS_CAMPO, clave)) continue;
      const d = dato && typeof dato === 'object' ? dato : {};
      filas.push({ clave, etiqueta: ETIQUETAS_CAMPO[clave], valor: d.valor === undefined ? null : d.valor, origen: d.origen || null });
    }
    if (filas.length) salida.push({ area, titulo: ETIQUETAS_AREA[area], filas });
  }
  return salida;
}

// Filas de una lista de la ficha, listas para mostrar: [{id, datos, celdas:[{clave, texto}], origen}].
export function filasDeLista(ficha, nombre) {
  const filas = ficha && ficha.listas && Array.isArray(ficha.listas[nombre]) ? ficha.listas[nombre] : [];
  const columnas = Object.keys(ETIQUETAS_COLUMNA[nombre] || {});
  return filas.filter((f) => f && typeof f === 'object').map((f) => ({
    id: f.id,
    datos: f.datos && typeof f.datos === 'object' ? f.datos : {},
    celdas: columnas.map((col) => {
      const v = f.datos && typeof f.datos === 'object' ? f.datos[col] : null;
      return { clave: col, texto: textoValor(nombre + '.' + col, v) };
    }),
    origen: f.origen || null
  }));
}

export const ETIQUETAS_FIRMA = {
  aprobado: 'Aprobado', en_aprobacion: 'En aprobación', en_revision: 'En revisión', no_enviado: 'No enviado', sin_dato: 'Sin dato de Firmas'
};

export function etiquetaFirma(valor) {
  return Object.prototype.hasOwnProperty.call(ETIQUETAS_FIRMA, valor) ? ETIQUETAS_FIRMA[valor] : ETIQUETAS_FIRMA.sin_dato;
}

// Fecha del sellado (ISO con hora) -> dd/mm/aaaa; sin dato valido, '—'.
export function fechaSellado(valor) {
  const t = typeof valor === 'string' ? Date.parse(valor) : NaN;
  if (Number.isNaN(t)) return '—';
  const f = new Date(t);
  return dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear();
}

// Resumen de pruebas en una frase. Sin pruebas cargadas lo dice.
export function textoResumenPruebas(r) {
  const x = r && typeof r === 'object' ? r : {};
  if (!x.total) return 'Todavía no hay pruebas cargadas en este proyecto.';
  return x.ejecutadas + ' de ' + x.total + ' pruebas ejecutadas: ' + x.pasan + ' pasan, ' + x.no_pasan + ' no pasan, '
    + x.con_observaciones + ' con observaciones. Finalizadas: ' + x.finalizadas + '.';
}
