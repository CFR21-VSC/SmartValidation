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
  ia: '9 Uso de inteligencia artificial',
  componentes: '10 Componentes del sistema',
  respaldo: '11 Respaldo y restauración',
  acceso: '12 Control de acceso',
  proteccion: '13 Protección de los datos',
  hora: '14 Hora del sistema',
  entornos: '15 Entornos'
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
  'identificacion.registros_electronicos': '¿El sistema crea, modifica o guarda registros electrónicos GxP?',
  'identificacion.firma_electronica': '¿El sistema usa firma electrónica?',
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
  'mantenimiento.estado_validado': 'Estado validado',
  'respaldo.frecuencia': 'Frecuencia del respaldo',
  'respaldo.retencion': 'Cuánto tiempo se conserva',
  'respaldo.ubicacion': 'Dónde se guarda el respaldo',
  'respaldo.restauracion_probada': '¿Se probó restaurar?',
  'respaldo.restauracion_fecha': 'Fecha de la última prueba de restauración',
  'acceso.autenticacion': '¿Cómo se identifica cada usuario?',
  'acceso.segundo_factor': '¿Usa segundo factor?',
  'acceso.contrasena_largo_minimo': 'Largo mínimo de la contraseña',
  'acceso.contrasena_vencimiento_dias': 'Vencimiento de la contraseña (días)',
  'acceso.bloqueo_intentos': 'Intentos fallidos antes de bloquear',
  'acceso.sesion_cierre_minutos': 'Cierre de sesión por inactividad (minutos)',
  'proteccion.cifrado_transito': '¿Los datos viajan cifrados?',
  'proteccion.cifrado_reposo': '¿Los datos se guardan cifrados?',
  'hora.sincronizada': '¿La hora está sincronizada?',
  'hora.fuente': 'Fuente de la hora',
  'entornos.prueba_separado': '¿Hay un entorno de prueba separado?'
};

// Columnas de las tablas de la ficha: lista -> columna -> rotulo.
export const ETIQUETAS_COLUMNA = {
  roles_usuarios: { rol: 'Rol', cantidad: 'Cantidad de usuarios' },
  procesos: { nombre: 'Proceso', gxp: 'GxP', criticidad: 'Criticidad', decision: 'Decisión que soporta', justificacion: 'Justificación' },
  interfaces: { nombre: 'Interfaz', sentido: 'Sentido', datos: 'Datos que intercambia', situacion: 'Situación' },
  documentos_cliente: { codigo: 'Código', titulo: 'Documento', version: 'Versión', elaboro: 'Elaboró', aprobo: 'Aprobó', fecha: 'Fecha', ubicacion: 'Ubicación' },
  componentes: {
    codigo: 'Código', categoria: 'Categoría', tipo: 'Tipo', nombre: 'Nombre', version: 'Versión', ubicacion: 'Ubicación', a_cargo: 'A cargo de',
    guarda_datos_gxp: '¿Guarda datos GxP?', detiene_proceso: '¿Sin él se detiene el proceso?', redundancia: '¿Tiene redundancia?', deteccion_falla: '¿Cómo se nota si falla?'
  }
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
  estado: ETIQUETAS_ESTADO,
  categoria_componente: { software: 'Software', infraestructura: 'Infraestructura', seguridad: 'Seguridad' },
  tipo_componente: {
    aplicacion: 'Aplicación', base_de_datos: 'Base de datos', servidor: 'Servidor', sistema_operativo: 'Sistema operativo', almacenamiento: 'Almacenamiento',
    respaldo: 'Respaldo', red: 'Red', estacion_de_trabajo: 'Estación de trabajo', equipo_conectado: 'Equipo conectado', energia: 'Energía',
    climatizacion: 'Climatización', certificado: 'Certificado', cortafuegos: 'Cortafuegos', directorio_de_usuarios: 'Directorio de usuarios',
    antivirus: 'Antivirus', otro: 'Otro'
  },
  a_cargo: { cliente: 'Cliente', proveedor: 'Proveedor', tercero: 'Tercero' },
  deteccion: { aviso_automatico: 'Aviso automático', revision_periodica: 'En una revisión periódica', no_se_nota: 'No se nota', no_se: 'No se sabe' },
  autenticacion: { propia: 'Usuarios propios del sistema', directorio: 'Directorio de usuarios', inicio_unico: 'Inicio de sesión único', otro: 'Otro' }
};

export const GRUPO_DE_CLAVE = {
  'identificacion.criticidad_gxp': 'nivel',
  'identificacion.registros_electronicos': 'si_no',
  'identificacion.firma_electronica': 'si_no',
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
  'interfaces.situacion': 'situacion',
  'componentes.categoria': 'categoria_componente',
  'componentes.tipo': 'tipo_componente',
  'componentes.a_cargo': 'a_cargo',
  'componentes.guarda_datos_gxp': 'si_no',
  'componentes.detiene_proceso': 'si_no',
  'componentes.redundancia': 'si_no',
  'componentes.deteccion_falla': 'deteccion',
  'respaldo.restauracion_probada': 'si_no',
  'acceso.autenticacion': 'autenticacion',
  'acceso.segundo_factor': 'si_no',
  'proteccion.cifrado_transito': 'si_no',
  'proteccion.cifrado_reposo': 'si_no',
  'hora.sincronizada': 'si_no',
  'entornos.prueba_separado': 'si_no'
};

const CLAVES_FECHA = ['proveedor.evaluacion_fecha', 'documentos_cliente.fecha', 'respaldo.restauracion_fecha'];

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
  // Con fuente declarada por una persona (o elegida por ella frente a una propuesta), se agrega quien lo cargo.
  const quien = () => {
    const por = nombreAutor(origen.por, autores);
    if (!por) return '';
    const f = fechaDeMarca(origen.en);
    return ' · por ' + por + (f ? ' el ' + f : '');
  };
  switch (origen.tipo) {
    case 'prueba': return (ref ? 'Prueba: ' + ref : 'Prueba') + quien();
    case 'documento': return (ref ? 'Documento: ' + ref : 'Documento') + quien();
    case 'declarado': return (ref ? 'Declarado: ' + ref : 'Declarado') + quien();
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
  sin_firmas: 'Sin conexión con Omega: algunos datos pueden estar incompletos',
  varios_vsr: 'Hay más de un informe de cierre (VSR) en el proyecto: no se propone el estado vigente hasta que quede uno solo.',
  varios_hlra: 'Hay más de una evaluación de riesgo de alto nivel (HLRA): no se tomó la criticidad de ninguna.',
  varios_urs: 'Hay más de un documento de requisitos de usuario (URS): no se tomaron los roles de usuarios de ninguno.',
  vsr_ya_no_sellado: 'El informe de cierre (VSR) ya no figura como aprobado en Omega. Revisá el estado validado.'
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
  const claves = { roles_usuarios: 'Usuarios por rol', procesos: 'Procesos', interfaces: 'Interfaces', documentos_cliente: 'Documentos del cliente', componentes: 'Componentes' };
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
  aprobado: 'Aprobado', en_aprobacion: 'En aprobación', en_revision: 'En revisión', no_enviado: 'No enviado', sin_dato: 'Sin dato de Omega'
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

// ====================== Edicion ======================
// Modelo editable: { campos: {clave: valor}, fuentes: {clave: {tipo, ref}}, listas: {nombre: [{id, datos, fuente?}]} }.
// Nunca lleva origen, autor ni fecha: eso lo decide el servidor.

export const TIPOS_FUENTE = [
  { valor: '', etiqueta: 'Sin fuente' },
  { valor: 'declarado', etiqueta: 'Declarado por…', ayuda: 'Quién lo declara' },
  { valor: 'documento', etiqueta: 'Documento', ayuda: 'Código del documento y, si querés, la página' },
  { valor: 'prueba', etiqueta: 'Prueba', ayuda: 'Código de un caso con ejecución registrada, p. ej. TC-OQ-001' }
];
export const MOTIVO_MIN = 10;
export const MOTIVO_MAX = 500;
export const AVISO_REVISION_CAMBIO = 'Alguien guardó la ficha mientras la editabas. Tus cambios siguen acá; revisá los que quedan marcados antes de guardar de nuevo.';
export const AVISO_PROPUESTA_CAMBIO = 'El sistema actualizó su propuesta mientras editabas. Tus cambios siguen acá; revisá los conflictos antes de guardar de nuevo.';
export const AVISO_AUDITORIA_PENDIENTE = 'El cambio quedó guardado. El registro de auditoría se completará más tarde.';
export const MENSAJE_MOTIVO = 'El motivo debe tener entre ' + MOTIVO_MIN + ' y ' + MOTIVO_MAX + ' caracteres';
export const COLUMNAS_ENTERAS = ['roles_usuarios.cantidad'];

const vacio = (v) => v === null || v === undefined || (typeof v === 'string' && v.trim() === '');
// Un valor vacio es null; el resto, su texto sin espacios en los bordes (igual que el servidor).
const norm = (v) => (vacio(v) ? null : String(v).trim());
const mismo = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const fuenteCompleta = (f) => !!(f && typeof f === 'object' && f.tipo && norm(f.ref));
const fuenteNorm = (f) => (fuenteCompleta(f) ? { tipo: f.tipo, ref: norm(f.ref) } : null);

function datosNorm(nombre, columnas, datos) {
  const salida = {};
  for (const c of columnas) {
    const v = norm(datos && datos[c]);
    salida[c] = v !== null && COLUMNAS_ENTERAS.includes(nombre + '.' + c) && /^\d+$/.test(v) ? Number(v) : v;
  }
  return salida;
}

// Columnas que se cargan en una lista segun el esquema del servidor (o, sin esquema, las etiquetas locales). Las que el
// esquema marca como no editables (el codigo de un componente) no viajan: las asigna el servidor.
export function columnasDe(nombre, esquema) {
  const e = esquema && esquema.listas && esquema.listas[nombre];
  return e ? Object.keys(e).filter((c) => e[c].editable !== false) : Object.keys(ETIQUETAS_COLUMNA[nombre] || {});
}

// Lista de nombres de listas editables, en el orden del esquema.
function nombresDeListas(esquema) {
  return esquema && esquema.listas ? Object.keys(esquema.listas) : Object.keys(ETIQUETAS_COLUMNA);
}

export function filaVacia(nombre, esquema) {
  const datos = {};
  for (const c of columnasDe(nombre, esquema)) datos[c] = '';
  return { id: null, datos };
}

// Modelo editable de una ficha (solo los campos que el esquema marca como editables).
export function modeloDeFicha(ficha, esquema) {
  const campos = {};
  const catalogo = esquema && esquema.campos ? esquema.campos : {};
  for (const [clave, spec] of Object.entries(catalogo)) {
    if (!spec || spec.editable === false) continue;
    const [a, k] = clave.split('.');
    const d = ficha && ficha.areas && ficha.areas[a] && ficha.areas[a][k];
    campos[clave] = d && d.valor !== undefined && d.valor !== null ? String(d.valor) : '';
  }
  const listas = {};
  for (const nombre of nombresDeListas(esquema)) {
    const cols = columnasDe(nombre, esquema);
    const filas = ficha && ficha.listas && Array.isArray(ficha.listas[nombre]) ? ficha.listas[nombre] : [];
    listas[nombre] = filas.filter((f) => f && typeof f === 'object').map((f) => {
      const datos = {};
      for (const c of cols) datos[c] = f.datos && f.datos[c] !== undefined && f.datos[c] !== null ? String(f.datos[c]) : '';
      const fila = { id: typeof f.id === 'string' ? f.id : null, datos };
      // el codigo se guarda al lado, solo para mostrarlo
      if (f.datos && typeof f.datos.codigo === 'string' && !cols.includes('codigo')) fila.codigo = f.datos.codigo;
      return fila;
    });
  }
  return { campos, fuentes: {}, listas };
}

export function copiarModelo(m) {
  return JSON.parse(JSON.stringify(m));
}

function listaNorm(nombre, columnas, filas) {
  return (Array.isArray(filas) ? filas : [])
    .map((f) => ({ id: f && typeof f.id === 'string' ? f.id : null, datos: datosNorm(nombre, columnas, f && f.datos) }))
    .filter((f) => Object.values(f.datos).some((v) => v !== null));
}

// Lo que cambio la persona respecto del original: { campos: {clave: {valor, fuente?}}, listas: {nombre: [{id, datos, fuente?}]} }.
// Nunca incluye origen, autor ni fecha. `fuente` solo si la persona la completo (tipo y referencia).
export function armarCambios(original, editado, esquema) {
  const campos = {};
  const listas = {};
  const o = original || { campos: {}, listas: {} };
  const e = editado || { campos: {}, listas: {} };
  const fuentes = e.fuentes || {};
  for (const clave of Object.keys(e.campos || {})) {
    const nuevo = norm(e.campos[clave]);
    const fuente = fuenteNorm(fuentes[clave]);
    if (mismo(nuevo, norm(o.campos && o.campos[clave])) && !fuente) continue;
    const entero = esquema && esquema.campos && esquema.campos[clave] && esquema.campos[clave].tipo === 'entero';
    const valor = entero && nuevo !== null && /^\d+$/.test(nuevo) ? Number(nuevo) : nuevo;
    campos[clave] = fuente ? { valor, fuente } : { valor };
  }
  for (const nombre of Object.keys(e.listas || {})) {
    const cols = columnasDe(nombre, esquema);
    const antes = listaNorm(nombre, cols, o.listas && o.listas[nombre]);
    const filas = (e.listas[nombre] || []).filter((f) => f && Object.values(datosNorm(nombre, cols, f.datos)).some((v) => v !== null));
    const despues = listaNorm(nombre, cols, filas);
    const conFuente = filas.some((f) => fuenteCompleta(f.fuente));
    if (mismo(antes, despues) && !conFuente) continue;
    listas[nombre] = filas.map((f) => {
      const fila = { id: typeof f.id === 'string' ? f.id : null, datos: datosNorm(nombre, cols, f.datos) };
      const fuente = fuenteNorm(f.fuente);
      if (fuente) fila.fuente = fuente;
      return fila;
    });
  }
  return { campos, listas };
}

export function hayCambios(cambios) {
  return !!cambios && (Object.keys(cambios.campos || {}).length > 0 || Object.keys(cambios.listas || {}).length > 0);
}

export function motivoValido(texto) {
  if (typeof texto !== 'string') return false;
  const n = texto.trim().length;
  return n >= MOTIVO_MIN && n <= MOTIVO_MAX;
}

// Errores que se pueden detectar sin el servidor: una fuente con tipo pero sin referencia.
// Devuelve { clave | 'lista:nombre': mensaje }.
export function erroresLocales(editado) {
  const errores = {};
  const sinRef = (f) => !!(f && f.tipo && !norm(f.ref));
  for (const [clave, f] of Object.entries(editado.fuentes || {})) if (sinRef(f)) errores[clave] = 'Completá la referencia de la fuente o elegí «Sin fuente».';
  for (const [nombre, filas] of Object.entries(editado.listas || {})) {
    if ((filas || []).some((f) => sinRef(f.fuente))) errores['lista:' + nombre] = 'Completá la referencia de la fuente o elegí «Sin fuente».';
  }
  return errores;
}

// Tras un 409: conserva lo que la persona toco y toma del servidor lo demas.
// editado: lo que tiene la persona; original: la base que ella conocia; nuevo: la ficha recargada (modelos).
// Devuelve { editado, tocadosPorOtro: [clave | 'lista:nombre'] }: claves que ella toco y que ademas cambiaron en el servidor.
export function rebasar(editado, original, nuevo, esquema) {
  const salida = { campos: {}, fuentes: {}, listas: {} };
  const tocadosPorOtro = [];
  const fuentes = editado.fuentes || {};
  const claves = new Set([...Object.keys(editado.campos || {}), ...Object.keys(nuevo.campos || {})]);
  for (const clave of claves) {
    const mio = norm(editado.campos && editado.campos[clave]);
    const base = norm(original.campos && original.campos[clave]);
    const servidor = norm(nuevo.campos && nuevo.campos[clave]);
    const toque = !mismo(mio, base) || fuenteCompleta(fuentes[clave]);
    if (toque) {
      salida.campos[clave] = editado.campos[clave] === undefined || editado.campos[clave] === null ? '' : editado.campos[clave];
      if (fuentes[clave]) salida.fuentes[clave] = { ...fuentes[clave] };
      if (!mismo(servidor, base) && !mismo(servidor, mio)) tocadosPorOtro.push(clave);
    } else {
      salida.campos[clave] = nuevo.campos[clave] === undefined || nuevo.campos[clave] === null ? '' : nuevo.campos[clave];
    }
  }
  const nombres = new Set([...Object.keys(editado.listas || {}), ...Object.keys(nuevo.listas || {})]);
  for (const nombre of nombres) {
    const cols = columnasDe(nombre, esquema);
    const mias = (editado.listas && editado.listas[nombre]) || [];
    const base = listaNorm(nombre, cols, original.listas && original.listas[nombre]);
    const toque = !mismo(listaNorm(nombre, cols, mias), base) || mias.some((f) => fuenteCompleta(f.fuente));
    const del_servidor = (nuevo.listas && nuevo.listas[nombre]) || [];
    if (toque) {
      const ids = new Set(del_servidor.map((f) => f.id));
      // una fila que la persona edito y que ya no existe en el servidor se manda como fila nueva
      salida.listas[nombre] = mias.map((f) => {
        const copia = { ...copiarModelo(f), id: f.id && ids.has(f.id) ? f.id : null };
        if (!copia.id) delete copia.codigo;   // como fila nueva recibe otro codigo al guardar
        return copia;
      });
      if (!mismo(listaNorm(nombre, cols, del_servidor), base) && !mismo(listaNorm(nombre, cols, del_servidor), listaNorm(nombre, cols, mias))) tocadosPorOtro.push('lista:' + nombre);
    } else {
      salida.listas[nombre] = copiarModelo(del_servidor);
    }
  }
  return { editado: salida, tocadosPorOtro };
}

// Opciones de una lista cerrada en el orden del servidor: [{valor, etiqueta}]. `clave` es 'area.campo' o 'lista.columna'.
export function opcionesDe(clave, esquema) {
  let valores = null;
  const [a, b] = String(clave).split('.');
  if (esquema && esquema.campos && esquema.campos[clave] && esquema.campos[clave].tipo === 'lista') valores = esquema.campos[clave].valores;
  else if (esquema && esquema.listas && esquema.listas[a] && esquema.listas[a][b] && esquema.listas[a][b].tipo === 'lista') valores = esquema.listas[a][b].valores;
  const grupo = GRUPO_DE_CLAVE[clave];
  if (!Array.isArray(valores)) valores = grupo ? Object.keys(ETIQUETAS_VALOR[grupo]) : [];
  return valores.map((v) => ({ valor: v, etiqueta: grupo && Object.prototype.hasOwnProperty.call(ETIQUETAS_VALOR[grupo], v) ? ETIQUETAS_VALOR[grupo][v] : v }));
}

// Tipo de control de un campo o columna: 'texto' | 'multilinea' | 'lista' | 'fecha' | 'entero'.
export function tipoDeControl(clave, esquema) {
  const [a, b] = String(clave).split('.');
  const spec = (esquema && esquema.campos && esquema.campos[clave]) || (esquema && esquema.listas && esquema.listas[a] && esquema.listas[a][b]) || null;
  if (!spec) return CLAVES_FECHA.includes(clave) ? 'fecha' : 'texto';
  if (spec.tipo === 'texto') return spec.multilinea ? 'multilinea' : 'texto';
  return spec.tipo;
}

// Claves de resoluciones que siguen siendo conflictos reales en la ficha recargada.
export function resolucionesVigentes(resoluciones, conflictos) {
  const vivas = new Set((Array.isArray(conflictos) ? conflictos : []).map((c) => c && c.clave));
  const salida = {};
  for (const [k, v] of Object.entries(resoluciones || {})) if (vivas.has(k)) salida[k] = v;
  return salida;
}

// Cuerpo del pedido de guardado. `motivo` se omite si es null (alta con revision 0).
export function cuerpoDeGuardado({ rev, motivo, cambios, resoluciones, propuestaHash }) {
  const cuerpo = { base_rev: rev, cambios: { campos: cambios.campos, listas: cambios.listas }, resoluciones: resoluciones || {}, propuesta_hash: propuestaHash || null };
  if (motivo !== null && motivo !== undefined) cuerpo.motivo = String(motivo).trim();
  return cuerpo;
}

// Al elegir una resolucion para `clave` ('area.campo' o 'lista:nombre'), el cambio tipeado de esa misma clave se descarta:
// el servidor rechaza cambiar y resolver un dato a la vez. Devuelve true si habia algo tipeado que se descarto.
export function descartarCambioDe(editado, original, clave) {
  if (typeof clave === 'string' && clave.startsWith('lista:')) {
    const nombre = clave.slice(6);
    if (!editado.listas || !original.listas || !(nombre in editado.listas)) return false;
    const habia = !mismo(listaNorm(nombre, columnasDe(nombre, null), editado.listas[nombre]), listaNorm(nombre, columnasDe(nombre, null), original.listas[nombre]))
      || (editado.listas[nombre] || []).some((f) => fuenteCompleta(f.fuente));
    editado.listas[nombre] = copiarModelo(original.listas[nombre] || []);
    return habia;
  }
  if (!editado.campos || !(clave in editado.campos)) return false;
  const habia = !mismo(norm(editado.campos[clave]), norm(original.campos && original.campos[clave])) || fuenteCompleta(editado.fuentes && editado.fuentes[clave]);
  editado.campos[clave] = original.campos && original.campos[clave] !== undefined ? original.campos[clave] : '';
  if (editado.fuentes) delete editado.fuentes[clave];
  return habia;
}

// ---- Alta del proyecto: unica implementacion, usada por el dialogo nativo y por el asistente clasico ----
const MOTIVO_ALTA = 'Alta del proyecto';
const FUENTE_ALTA = { tipo: 'declarado', ref: 'Alta del proyecto' };

// Clave del formulario de alta -> campo de la ficha.
export const CAMPOS_DE_ALTA = {
  planta: 'instalacion.planta',
  area: 'instalacion.area',
  proveedor: 'proveedor.razon_social',
  alojamiento: 'instalacion.alojamiento',
  dueno_proceso: 'responsables.dueno_proceso',
  dueno_sistema: 'responsables.dueno_sistema',
  version: 'identificacion.version_sistema',
  ia_incluye: 'ia.incluye_ia',
  ia_decide: 'ia.decide_gxp',
  ia_cambia: 'ia.cambia_con_uso',
  ia_desactivable: 'ia.desactivable'
};

// Etiquetas de las preguntas de IA y opciones de las listas del formulario de alta (mismo orden que el servidor).
export const PREGUNTAS_IA_ALTA = [
  ['ia_incluye', '¿Incluye funciones de IA?'],
  ['ia_decide', '¿Decide algo GxP?'],
  ['ia_cambia', '¿Cambia con el uso?'],
  ['ia_desactivable', '¿Se puede desactivar?']
];
export const OPCIONES_ALTA = {
  alojamiento: Object.entries(ETIQUETAS_VALOR.alojamiento).map(([valor, etiqueta]) => ({ valor, etiqueta })),
  si_no: Object.entries(ETIQUETAS_VALOR.si_no).map(([valor, etiqueta]) => ({ valor, etiqueta }))
};
export const AVISO_FICHA_ALTA = 'El proyecto se creó, pero no se pudieron guardar los datos de la ficha. Cargalos desde la ficha.';

// `valores` usa las claves de CAMPOS_DE_ALTA. Devuelve el cuerpo de guardado de la revision 1 o null si no se cargo ningun dato.
// Nunca manda origen: el servidor lo decide; solo va la fuente declarada «Alta del proyecto». Las respuestas sin contestar no se mandan.
export function armarFichaDeAlta(valores) {
  if (!valores || typeof valores !== 'object') return null;
  const campos = {};
  for (const [clave, campo] of Object.entries(CAMPOS_DE_ALTA)) {
    const v = valores[clave];
    if (typeof v !== 'string') continue;
    const t = v.trim();
    if (t) campos[campo] = { valor: t, fuente: { ...FUENTE_ALTA } };
  }
  return Object.keys(campos).length ? { base_rev: 0, motivo: MOTIVO_ALTA, cambios: { campos } } : null;
}
