// Pantalla "Auditoria del proyecto": el registro del SERVIDOR (GET /admin/audit-events) filtrado por este proyecto.
// Solo lectura. El servidor decide quien puede verlo y que eventos le tocan; aca no se asume ningun permiso.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { accionLegible, esAccionConocida, detalleLegible, sobreQue, fechaHora, isoLocal } from '../auditoria-comun.js';

const POR_PAGINA = 50;

// El valor es el prefijo que entiende el servidor.
const GRUPOS = [
  ['doc_', 'Documentos guardados o eliminados'],
  ['sent_to_firmas', 'Envíos a Firmas'],
  ['aex_', 'Anexos de evidencias (AEX)'],
  ['execution_', 'Ejecución de pruebas'],
  ['evidence_', 'Evidencias subidas, reemplazadas o borradas'],
  ['snapshot_', 'Guardados del proyecto'],
  ['entity_', 'Finalizaciones y reaperturas'],
  ['admin_access_', 'Accesos de personas'],
  ['project_', 'Datos del proyecto']
];

// ctx: { vista, proyectoId, proyecto, vigente, senal }
export async function renderProyectoAuditoria(ctx) {
  const idCodificado = encodeURIComponent(ctx.proyectoId);
  let eventos = [];
  let total = 0;
  let pedido = 0;
  let filtros = {};
  let texto = '';

  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Auditoría del proyecto');
  const nombre = ctx.proyecto && ctx.proyecto.name ? ctx.proyecto.name : '';
  const resumen = el('span', { class: 'sv-sub' }, nombre);
  const exportar = el('a', { class: 'sv-btn sv-btn--secundario', href: '/admin/audit-events/export?project_id=' + idCodificado, download: 'registro-auditoria.csv' }, 'Exportar');

  const iTexto = el('input', { class: 'sv-campo', type: 'search', id: 'paud-texto', autocomplete: 'off', maxlength: '100', placeholder: 'Buscar en lo cargado' });
  const iDesde = el('input', { class: 'sv-campo', type: 'date', id: 'paud-desde' });
  const iHasta = el('input', { class: 'sv-campo', type: 'date', id: 'paud-hasta' });
  const iPersona = el('input', { class: 'sv-campo', type: 'text', id: 'paud-persona', autocomplete: 'off', maxlength: '100', placeholder: 'Nombre de usuario' });
  const sAccion = el('select', { class: 'sv-select', id: 'paud-accion' },
    el('option', { value: '' }, 'Todas las acciones'),
    GRUPOS.map(([valor, t]) => el('option', { value: valor }, t)));
  const campo = (etiqueta, control, id) => el('div', { class: 'sv-etiqueta' }, el('label', { for: id }, etiqueta), control);
  const form = el('form', { class: 'sv-filtros', novalidate: true, role: 'search', 'aria-label': 'Filtros de la auditoría' },
    campo('Texto', iTexto, 'paud-texto'), campo('Acción', sAccion, 'paud-accion'), campo('Persona', iPersona, 'paud-persona'),
    campo('Desde', iDesde, 'paud-desde'), campo('Hasta', iHasta, 'paud-hasta'),
    el('div', { class: 'sv-filtros__botones' },
      el('button', { type: 'submit', class: 'sv-btn sv-btn--primario' }, 'Filtrar'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: quitar } }, 'Quitar filtros')));
  const avisos = el('div', { class: 'sv-avisos', role: 'status' });
  const cuerpo = el('div', { class: 'sv-proyectos__cuerpo' });

  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, resumen), exportar),
    form, avisos, cuerpo);

  function consulta() {
    const p = new URLSearchParams();
    p.set('project_id', ctx.proyectoId);
    const d = isoLocal(filtros.desde, false); const h = isoLocal(filtros.hasta, true);
    if (d) p.set('desde', d);
    if (h) p.set('hasta', h);
    if (filtros.persona) p.set('usuario', filtros.persona);
    if (filtros.accion) p.set('accion', filtros.accion);
    return p;
  }

  function fila(ev) {
    return el('tr', null,
      el('td', { class: 'sv-nowrap' }, fechaHora(ev.created_at)),
      el('td', null, el('div', { class: 'sv-fuerte' }, accionLegible(ev.action)),
        esAccionConocida(ev.action) ? null : el('div', { class: 'sv-suave sv-chico' }, 'Acción sin descripción')),
      el('td', null, ev.username || '—'),
      el('td', null, sobreQue(ev)),
      el('td', { class: 'sv-detalle' }, detalleLegible(ev)));
  }

  function coincide(ev) {
    if (!texto) return true;
    const t = texto.toLowerCase();
    return [accionLegible(ev.action), ev.action, ev.username, sobreQue(ev), detalleLegible(ev)]
      .some((x) => String(x || '').toLowerCase().includes(t));
  }

  function pintar() {
    vaciar(cuerpo);
    const visibles = eventos.filter(coincide);
    resumen.textContent = (nombre ? nombre + ' · ' : '') + (total === 1 ? '1 evento' : total + ' eventos');
    if (!visibles.length) {
      const hay = texto || Object.values(filtros).some(Boolean);
      cuerpo.appendChild(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, hay ? 'Ningún evento coincide con los filtros' : 'Todavía no hay eventos registrados en este proyecto'),
        hay ? el('p', { class: 'sv-suave' }, 'Probá con otras fechas o quitá algún filtro.') : null));
    } else {
      cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
        el('table', { class: 'sv-tabla sv-tabla--auditoria' },
          el('caption', { class: 'sv-solo-lector' }, 'Eventos del proyecto, del más nuevo al más viejo'),
          el('thead', null, el('tr', null,
            ['Fecha y hora', 'Acción', 'Persona', 'Sobre qué', 'Detalle'].map((t) => el('th', { scope: 'col' }, t)))),
          el('tbody', null, visibles.map(fila)))));
    }
    if (total > 0) {
      const mas = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(false) } }, 'Cargar más');
      if (eventos.length >= total) mas.hidden = true;
      cuerpo.appendChild(el('nav', { class: 'sv-paginacion', 'aria-label': 'Totales' },
        el('span', { class: 'sv-suave' }, 'Mostrando ' + visibles.length + ' de ' + total + (texto ? ' (la búsqueda de texto mira lo ya cargado)' : '')),
        mas));
    }
  }

  async function cargar(desdeCero) {
    const mio = ++pedido;
    if (desdeCero) { eventos = []; total = 0; }
    vaciar(avisos);
    if (desdeCero) { vaciar(cuerpo); cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando la auditoría…')); }
    const p = consulta();
    exportar.setAttribute('href', '/admin/audit-events/export?' + p.toString());
    p.set('limit', String(POR_PAGINA));
    p.set('offset', String(eventos.length));
    try {
      const datos = await api('/admin/audit-events?' + p.toString(), { senal: ctx.senal });
      if (mio !== pedido || !ctx.vigente()) return;
      total = Number(datos.total) || 0;
      eventos = eventos.concat(Array.isArray(datos.eventos) ? datos.eventos : []);
      pintar();
    } catch (e) {
      if (mio !== pedido || !ctx.vigente()) return;
      vaciar(cuerpo);
      resumen.textContent = nombre;
      if (e && e.estado === 403) {
        form.hidden = true; exportar.hidden = true;
        cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, 'No tenés permiso para ver esta sección.'));
        return;
      }
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar la auditoría. ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(eventos.length === 0) } }, 'Reintentar')));
    }
  }

  function quitar() {
    iTexto.value = ''; iDesde.value = ''; iHasta.value = ''; iPersona.value = ''; sAccion.value = '';
    iDesde.removeAttribute('aria-invalid');
    filtros = {}; texto = '';
    cargar(true);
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
    texto = iTexto.value.trim();
    filtros = { desde: iDesde.value, hasta: iHasta.value, persona: iPersona.value.trim(), accion: sAccion.value };
    cargar(true);
  });

  await cargar(true);
  return titulo;
}
