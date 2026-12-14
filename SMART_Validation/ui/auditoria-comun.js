// Piezas comunes de las pantallas que muestran el registro de auditoria del SERVIDOR (admin-auditoria.js y
// proyecto-auditoria.js): diccionario de acciones en castellano llano, fechas y detalle como texto.
// Todo lo que sale de aca es texto plano: quien lo use debe asignarlo con textContent (el() de dom.js lo hace).

// Clave tecnica que registra el servidor -> texto llano. La lista sale de recorrer server.py (INSERT INTO audit_events).
export const ACCIONES = {
  login: 'Inició sesión',
  login_failed: 'Intentó ingresar sin éxito',
  login_lockout: 'Su cuenta se bloqueó por intentos fallidos',
  change_credentials: 'Cambió su contraseña o su PIN',
  pin_set: 'Estableció su PIN de firma',
  project_create: 'Creó el proyecto',
  project_branding_set: 'Cambió la marca del proyecto',
  project_involucrados_set: 'Cambió los involucrados del proyecto',
  project_import: 'Importó un proyecto',
  project_delete: 'Eliminó el proyecto',
  snapshot_conflict: 'Un guardado se rechazó por conflicto',
  snapshot_sync: 'Guardó el proyecto completo',
  snapshot_delta: 'Guardó cambios del proyecto',
  entity_finalized: 'Finalizó un elemento',
  entity_reopened: 'Reabrió un elemento',
  doc_create: 'Creó un documento',
  doc_update: 'Guardó un documento',
  doc_delete: 'Eliminó un documento',
  corrected_via_firmas: 'Corrigió un documento desde Firmas',
  sent_to_firmas: 'Envió un documento a Firmas',
  superadmin_unico: 'El sistema dejó la superadministración en una sola cuenta',
  aex_generado: 'Generó el anexo de evidencias (AEX)',
  execution_save: 'Registró o cambió la ejecución de una prueba',
  execution_finalize: 'Finalizó la ejecución de una prueba',
  execution_reopen: 'Reabrió la ejecución de una prueba',
  evidence_upload: 'Subió evidencia',
  evidence_replace: 'Reemplazó evidencia',
  evidence_delete: 'Borró una evidencia',
  mobile_photo_incorporate: 'Incorporó una foto del celular a una prueba',
  mobile_photo_discard: 'Descartó una foto del celular',
  evidence_delete_all: 'Borró todas las evidencias y ejecuciones del proyecto',
  evidence_optimize: 'Optimizó imágenes de evidencia sin pérdida',
  project_export: 'Exportó el proyecto',
  admin_user_create: 'Creó un usuario',
  admin_user_update: 'Modificó un usuario',
  admin_user_delete: 'Eliminó un usuario',
  admin_user_unlock: 'Desbloqueó una cuenta',
  admin_set_password: 'Cambió la contraseña de una persona',
  admin_pin_reset: 'Restableció el PIN de una persona',
  admin_access_grant: 'Dio acceso a una persona',
  admin_access_revoke: 'Quitó el acceso a una persona',
  admin_audit_export: 'Exportó el registro de auditoría',
  migracion_accesos: 'Migración de accesos del sistema',
  lector_autorizacion: 'Autorizó la lectura de un manual',
  lector_documento_alta: 'Dio de alta un manual del proveedor',
  lector_reduccion: 'Redujo un manual a secciones',
  lector_seleccion: 'Guardó las secciones elegidas de un manual',
  lector_propuesta_reutilizada: 'Reutilizó una propuesta de Reedi ya guardada',
  lector_descripcion_aceptada: 'Aceptó la descripción del sistema propuesta por Reedi',
  lector_lectura_vencida: 'Una lectura de Reedi venció y se cerró como fallida',
  agente_corrida: 'Corrió un agente de IA'
};

export function accionLegible(accion) {
  if (!accion) return '—';
  return Object.prototype.hasOwnProperty.call(ACCIONES, accion) ? ACCIONES[accion] : String(accion);
}

export function esAccionConocida(accion) {
  return !!accion && Object.prototype.hasOwnProperty.call(ACCIONES, accion);
}

const dos = (n) => String(n).padStart(2, '0');

export function fechaHora(segundos) {
  const n = Number(segundos);
  if (!Number.isFinite(n)) return '—';
  const f = new Date(n * 1000);
  if (Number.isNaN(f.getTime())) return '—';
  return dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear() + ' '
    + dos(f.getHours()) + ':' + dos(f.getMinutes()) + ':' + dos(f.getSeconds());
}

// 'AAAA-MM-DD' (campo de fecha) -> instante ISO (UTC) del comienzo o del final de ese dia local.
export function isoLocal(valor, finDelDia) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(valor || '');
  if (!m) return null;
  const f = finDelDia
    ? new Date(+m[1], +m[2] - 1, +m[3], 23, 59, 59)
    : new Date(+m[1], +m[2] - 1, +m[3], 0, 0, 0);
  return Number.isNaN(f.getTime()) ? null : f.toISOString().replace(/\.\d+Z$/, 'Z');
}

const ELEMENTOS = { tests: 'prueba', groups: 'carpeta', protocols: 'protocolo', proyecto: 'proyecto' };
const ELEMENTOS_PLURAL = { tests: ['prueba', 'pruebas'], groups: ['carpeta', 'carpetas'], protocols: ['protocolo', 'protocolos'] };

// Texto que ve la persona en "Detalle": nunca JSON crudo, nombres de funciones ni datos de implementacion.
export function detalleLegible(ev) {
  let d = ev && ev.detail != null ? String(ev.detail).trim() : '';
  if (!d) return '—';
  // JSON crudo -> "clave: valor; ..."
  if (/^[{[]/.test(d)) {
    try {
      const v = JSON.parse(d);
      const partes = (o) => Object.entries(o).filter(([, x]) => x !== null && typeof x !== 'object').map(([k, x]) => k + ': ' + x);
      const lista = Array.isArray(v) ? v.filter((x) => x && typeof x === 'object').flatMap(partes) : partes(v || {});
      return lista.length ? lista.join('; ') : '—';
    } catch (_) { /* no era JSON: se sigue como texto */ }
  }
  const a = ev.action;
  if (a === 'entity_finalized' || a === 'entity_reopened') {
    const m = /^(tests|groups|protocols|proyecto)\s+(\S+):\s*(\S+)/.exec(d);
    if (m) return (m[1] === 'proyecto' ? 'El proyecto' : (m[1] === 'protocols' ? 'El ' : 'La ') + ELEMENTOS[m[1]] + ' ' + m[2]) + (a === 'entity_finalized' ? (m[1] === 'protocols' || m[1] === 'proyecto' ? ' quedó finalizado.' : ' quedó finalizada.') : ' se reabrió.');
  }
  if (a === 'snapshot_delta') {
    const m = /^Sincronizó cambios:\s*(.*?)(?:\s*\(conflictos:\s*(\d+)\))?$/.exec(d);
    if (m) {
      const cantidades = m[1].split(',').map((s) => /^(tests|groups|protocols)\s+(\d+)$/.exec(s.trim())).filter(Boolean)
        .map((x) => x[2] + ' ' + ELEMENTOS_PLURAL[x[1]][Number(x[2]) === 1 ? 0 : 1]);
      return 'Cambios en ' + (cantidades.length ? cantidades.join(', ') : 'el proyecto') + (m[2] ? '; conflictos: ' + m[2] : '') + '.';
    }
  }
  // Documentos: se quita el bloque tecnico final "(origen: ..., rev N, estado: ..., hash_previo: ...)".
  d = d.replace(/\s*\((?:origen|source):[^)]*\)\s*$/, '');
  d = d.replace(/\s*,\s*hash_previo:\s*[0-9a-f]+/gi, '');
  // Nombres de funciones: "algo()" o "unaFuncion(args)" (camelCase).
  d = d.replace(/\b(?:\w+\(\)|[a-z]+[A-Z]\w*\([^)]*\))/g, '').replace(/\s{2,}/g, ' ').trim();
  return d || '—';
}

// "Sobre que": documento / prueba / tipo al que se refiere el evento.
export function sobreQue(ev) {
  const a = ev && ev.action;
  if (a === 'entity_finalized' || a === 'entity_reopened') {
    const m = /^(tests|groups|protocols|proyecto)\s+(\S+):/.exec(ev.detail || '');
    if (m) return m[1] === 'proyecto' ? 'Proyecto' : ELEMENTOS[m[1]].charAt(0).toUpperCase() + ELEMENTOS[m[1]].slice(1) + ' ' + m[2];
  }
  if (a === 'aex_generado') return 'Anexo de evidencias (AEX)';
  if (ev && ev.doc_type) return 'Documento ' + ev.doc_type;
  return '—';
}
