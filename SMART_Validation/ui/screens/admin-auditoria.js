// Pantalla Registro de auditoria del servidor (Administracion). Solo lectura: consume GET /admin/audit-events
// y ofrece la descarga CSV del mismo filtro. El servidor decide los permisos (solo administradores).
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';

const POR_PAGINA = 50;

const ACCIONES = {
  login: 'Inicio de sesión',
  login_failed: 'Intento de ingreso fallido',
  login_lockout: 'Cuenta bloqueada por intentos fallidos',
  change_credentials: 'Cambio de contraseña o PIN propio',
  pin_set: 'PIN de firma establecido',
  project_create: 'Proyecto creado',
  project_branding_set: 'Marca del proyecto modificada',
  project_import: 'Proyecto importado',
  project_delete: 'Proyecto eliminado',
  snapshot_conflict: 'Conflicto al guardar un proyecto',
  snapshot_sync: 'Proyecto sincronizado',
  snapshot_delta: 'Cambios de proyecto sincronizados',
  doc_create: 'Documento creado',
  doc_update: 'Documento modificado',
  doc_delete: 'Documento eliminado',
  sent_to_firmas: 'Documento enviado a Firmas',
  aex_generado: 'Anexo de evidencias (AEX) generado',
  admin_user_create: 'Usuario creado',
  admin_user_update: 'Usuario modificado',
  admin_user_delete: 'Usuario eliminado',
  admin_user_unlock: 'Cuenta desbloqueada',
  admin_set_password: 'Contraseña de un usuario cambiada',
  admin_pin_reset: 'PIN de un usuario restablecido',
  admin_access_grant: 'Acceso a un proyecto otorgado',
  admin_access_revoke: 'Acceso a un proyecto revocado',
  admin_audit_export: 'Registro de auditoría exportado'
};

// Grupos para el filtro: el valor es el prefijo que entiende el servidor.
const GRUPOS = [
  ['login', 'Ingresos y bloqueos'],
  ['change_credentials', 'Cambios de contraseña propios'],
  ['pin_set', 'PIN de firma'],
  ['admin_', 'Administración de usuarios y accesos'],
  ['project_', 'Proyectos'],
  ['snapshot_', 'Sincronización de proyectos'],
  ['doc_', 'Documentos'],
  ['sent_to_firmas', 'Envíos a Firmas'],
  ['aex_', 'Anexos de evidencias (AEX)']
];

export function accionLegible(accion) {
  if (!accion) return '—';
  return ACCIONES[accion] || String(accion);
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

function isoLocal(valor, finDelDia) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(valor || '');
  if (!m) return null;
  const f = finDelDia
    ? new Date(+m[1], +m[2] - 1, +m[3], 23, 59, 59)
    : new Date(+m[1], +m[2] - 1, +m[3], 0, 0, 0);
  return Number.isNaN(f.getTime()) ? null : f.toISOString().replace(/\.\d+Z$/, 'Z');
}

// ctx: { vista, vigente() }
export async function renderAdminAuditoria(ctx) {
  const vista = ctx.vista;
  let proyectos = new Map();
  let pagina = 0;
  let total = 0;
  let pedido = 0;
  let filtros = {};

  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Registro de auditoría del servidor');
  const resumen = el('span', { class: 'sv-sub' }, '');
  const csv = el('a', { class: 'sv-btn sv-btn--secundario', href: '/admin/audit-events/export', download: 'registro-auditoria.csv' }, 'Descargar CSV');

  const iDesde = el('input', { class: 'sv-campo', type: 'date', id: 'aud-desde' });
  const iHasta = el('input', { class: 'sv-campo', type: 'date', id: 'aud-hasta' });
  const iUsuario = el('input', { class: 'sv-campo', type: 'text', id: 'aud-usuario', autocomplete: 'off', maxlength: '100', placeholder: 'Nombre de usuario' });
  const sAccion = el('select', { class: 'sv-select', id: 'aud-accion' },
    el('option', { value: '' }, 'Todas las acciones'),
    GRUPOS.map(([valor, texto]) => el('option', { value: valor }, texto)));
  const sProyecto = el('select', { class: 'sv-select', id: 'aud-proyecto' }, el('option', { value: '' }, 'Todos los proyectos'));
  const campo = (etiqueta, control, id) => el('div', { class: 'sv-etiqueta' }, el('label', { for: id }, etiqueta), control);
  const filtrar = el('button', { type: 'submit', class: 'sv-btn sv-btn--primario' }, 'Filtrar');
  const limpiar = el('button', { type: 'button', class: 'sv-btn sv-btn--discreto' }, 'Quitar filtros');
  const form = el('form', { class: 'sv-filtros', novalidate: true, 'aria-label': 'Filtros del registro' },
    campo('Desde', iDesde, 'aud-desde'), campo('Hasta', iHasta, 'aud-hasta'), campo('Usuario', iUsuario, 'aud-usuario'),
    campo('Acción', sAccion, 'aud-accion'), campo('Proyecto', sProyecto, 'aud-proyecto'),
    el('div', { class: 'sv-filtros__botones' }, filtrar, limpiar));

  const avisos = el('div', { class: 'sv-avisos', role: 'status' });
  const cuerpo = el('div', { class: 'sv-proyectos__cuerpo' });
  const local = el('a', { href: '#admin/auditoria-local' }, 'Registro local de este navegador');

  vaciar(vista);
  vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, resumen), csv),
    el('p', { class: 'sv-suave sv-nota' },
      'Es el registro central del servidor: reúne las acciones de todos los usuarios y no se puede modificar ni borrar. ',
      'También podés ver el ', local, ', que guarda solo lo que se hizo en esta computadora.'),
    form, avisos, cuerpo);

  function armarConsulta() {
    const p = new URLSearchParams();
    const d = isoLocal(filtros.desde, false); const h = isoLocal(filtros.hasta, true);
    if (d) p.set('desde', d);
    if (h) p.set('hasta', h);
    if (filtros.usuario) p.set('usuario', filtros.usuario);
    if (filtros.accion) p.set('accion', filtros.accion);
    if (filtros.proyecto) p.set('project_id', filtros.proyecto);
    return p;
  }

  function nombreProyecto(id) {
    if (!id) return null;
    return proyectos.get(id) || null;
  }

  function filaEvento(ev) {
    const nombre = nombreProyecto(ev.project_id);
    return el('tr', null,
      el('td', { class: 'sv-nowrap' }, fechaHora(ev.created_at)),
      el('td', null, ev.username ? el('span', { class: 'sv-codigo' }, ev.username) : '—'),
      el('td', null, el('div', { class: 'sv-fuerte' }, accionLegible(ev.action)),
        ACCIONES[ev.action] ? null : el('div', { class: 'sv-codigo sv-suave' }, ev.action || '')),
      el('td', null, ev.project_id
        ? [el('div', null, nombre || 'Proyecto sin nombre'), el('div', { class: 'sv-codigo sv-suave sv-chico' }, ev.project_id)]
        : '—'),
      el('td', { class: 'sv-detalle' }, ev.detail || '—'));
  }

  function paginacion() {
    const desde = total === 0 ? 0 : pagina * POR_PAGINA + 1;
    const hasta = Math.min(total, (pagina + 1) * POR_PAGINA);
    const ant = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(pagina - 1) } }, 'Anterior');
    const sig = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(pagina + 1) } }, 'Siguiente');
    if (pagina === 0) ant.disabled = true;
    if (hasta >= total) sig.disabled = true;
    return el('nav', { class: 'sv-paginacion', 'aria-label': 'Paginación' },
      el('span', { class: 'sv-suave' }, 'Mostrando ' + desde + '–' + hasta + ' de ' + total), ant, sig);
  }

  function pintar(eventos) {
    vaciar(cuerpo);
    resumen.textContent = total === 1 ? '1 evento' : total + ' eventos';
    if (!eventos.length) {
      const hay = Object.values(filtros).some(Boolean);
      cuerpo.appendChild(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, hay ? 'Ningún evento coincide con los filtros' : 'Todavía no hay eventos registrados'),
        hay ? el('p', { class: 'sv-suave' }, 'Probá con otras fechas o quitá algún filtro.') : null));
      if (total > 0) cuerpo.appendChild(paginacion());
      return;
    }
    cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
      el('table', { class: 'sv-tabla sv-tabla--auditoria' },
        el('caption', { class: 'sv-solo-lector' }, 'Eventos del registro de auditoría, del más nuevo al más viejo'),
        el('thead', null, el('tr', null,
          ['Fecha y hora', 'Usuario', 'Acción', 'Proyecto', 'Detalle'].map((t) => el('th', { scope: 'col' }, t)))),
        el('tbody', null, eventos.map(filaEvento)))));
    cuerpo.appendChild(paginacion());
  }

  async function cargar(nuevaPagina) {
    const mio = ++pedido;
    pagina = Math.max(0, nuevaPagina);
    vaciar(avisos);
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando el registro…'));
    const p = armarConsulta();
    csv.setAttribute('href', '/admin/audit-events/export' + (p.toString() ? '?' + p.toString() : ''));
    p.set('limit', String(POR_PAGINA));
    p.set('offset', String(pagina * POR_PAGINA));
    try {
      const datos = await api('/admin/audit-events?' + p.toString());
      if (mio !== pedido || !ctx.vigente()) return;
      total = Number(datos.total) || 0;
      const eventos = Array.isArray(datos.eventos) ? datos.eventos : [];
      // Si borraron filas y la pagina quedo fuera de rango, se vuelve a la ultima con datos.
      if (!eventos.length && total > 0 && pagina > 0) { cargar(Math.floor((total - 1) / POR_PAGINA)); return; }
      pintar(eventos);
    } catch (e) {
      if (mio !== pedido || !ctx.vigente()) return;
      vaciar(cuerpo);
      resumen.textContent = '';
      if (e && e.estado === 403) {
        form.hidden = true; csv.hidden = true;
        cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, 'No tenés permiso para ver esta sección.'));
        return;
      }
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar el registro. ' + (e && e.message ? e.message : ''), ' ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(pagina) } }, 'Reintentar')));
    }
  }

  form.addEventListener('submit', (ev) => {
    ev.preventDefault();
    if (iDesde.value && iHasta.value && iDesde.value > iHasta.value) {
      vaciar(avisos);
      avisos.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, 'La fecha «Desde» no puede ser posterior a «Hasta».'));
      iDesde.setAttribute('aria-invalid', 'true');
      iDesde.focus();
      return;
    }
    iDesde.removeAttribute('aria-invalid');
    filtros = { desde: iDesde.value, hasta: iHasta.value, usuario: iUsuario.value.trim(), accion: sAccion.value, proyecto: sProyecto.value };
    cargar(0);
  });
  limpiar.addEventListener('click', () => {
    iDesde.value = ''; iHasta.value = ''; iUsuario.value = ''; sAccion.value = ''; sProyecto.value = '';
    iDesde.removeAttribute('aria-invalid');
    filtros = {};
    cargar(0);
  });

  // Los nombres de proyecto son una ayuda: si no llegan, se muestra el identificador.
  const listaProyectos = api('/api/projects').then((d) => {
    const lista = Array.isArray(d.projects) ? d.projects : [];
    proyectos = new Map(lista.filter((p) => p && p.id).map((p) => [p.id, p.name || p.id]));
    if (!ctx.vigente()) return;
    lista.filter((p) => p && p.id).forEach((p) => sProyecto.appendChild(el('option', { value: p.id }, p.name || p.id)));
  }).catch(() => {});

  await listaProyectos;
  if (!ctx.vigente()) return titulo;
  await cargar(0);
  return titulo;
}
