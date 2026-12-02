// Seccion que muestra la pagina clasica incrustada, con la barra de acciones de la seccion.
import { el, vaciar } from '../dom.js';
import { mostrarClasica, abrirProyecto, listarAcciones, ejecutar, alCambiarEstado, estadoClasica } from '../legacy-frame.js';

const MAX_VISIBLES = 8;

function botonAccion(accion, alFallar) {
  return el('button', {
    type: 'button',
    class: 'sv-btn sv-btn--secundario',
    on: {
      click: async (ev) => {
        const panel = ev.currentTarget.closest('details');
        if (panel) panel.open = false;
        const ok = await ejecutar(accion.key);
        if (!ok) alFallar('No se encontró la acción "' + accion.label + '".');
      }
    }
  }, accion.label);
}

function armarBarra(barra, claves, avisar) {
  vaciar(barra);
  const disponibles = new Map(listarAcciones().map((a) => [a.key, a]));
  const acciones = claves.map((k) => disponibles.get(k)).filter(Boolean);
  if (!acciones.length) { barra.hidden = true; return; }
  barra.hidden = false;
  acciones.slice(0, MAX_VISIBLES).forEach((a) => barra.appendChild(botonAccion(a, avisar)));
  const resto = acciones.slice(MAX_VISIBLES);
  if (resto.length) {
    barra.appendChild(el('details', { class: 'sv-mas' },
      el('summary', { class: 'sv-btn sv-btn--discreto' }, 'Más acciones (' + resto.length + ')'),
      el('div', { class: 'sv-mas__panel' }, resto.map((a) => botonAccion(a, avisar)))
    ));
  }
}

// ctx: { vista, clasica, titulo, subtitulo?, acciones, aviso?: {texto, enlace, hash}, proyectoId?, autoEjecutar?, vigente(), alFallarProyecto() }
export async function renderSeccionClasica(ctx) {
  const avisos = el('div', { class: 'sv-avisos' });
  const barra = el('div', { class: 'sv-barra-acciones', 'aria-label': 'Acciones de la sección', hidden: true });
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, ctx.titulo);
  vaciar(ctx.vista);
  // sinCabecera: la pantalla que lo incrusta ya tiene su propio titulo (h1).
  ctx.vista.append(
    ctx.sinCabecera ? null : el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, ctx.subtitulo ? el('span', { class: 'sv-sub' }, ctx.subtitulo) : null)),
    avisos,
    barra
  );
  if (ctx.aviso) {
    avisos.appendChild(el('div', { class: 'sv-aviso', role: 'note' },
      ctx.aviso.texto, el('a', { href: ctx.aviso.hash }, ctx.aviso.enlace), '.'));
  }
  const avisar = (texto) => {
    vaciar(avisos);
    avisos.appendChild(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, texto));
  };
  try {
    await mostrarClasica(ctx.clasica);
    if (!ctx.vigente()) return titulo;
    if (ctx.proyectoId) await abrirProyecto(ctx.proyectoId);
  } catch (e) {
    if (!ctx.vigente()) return titulo;
    if (ctx.proyectoId) { ctx.alFallarProyecto(); return titulo; }
    ctx.clasica.hidden = true;
    avisos.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
      'No se pudo cargar la sección. ',
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => location.reload() } }, 'Reintentar')
    ));
    return titulo;
  }
  if (!ctx.vigente()) return titulo;
  armarBarra(barra, ctx.acciones, avisar);
  // Mientras la clasica se recarga ("cargando") los botones quedan deshabilitados.
  const sincronizar = (estado) => {
    barra.querySelectorAll('button').forEach((b) => { b.disabled = estado === 'cargando'; });
  };
  alCambiarEstado(sincronizar);
  sincronizar(estadoClasica());
  if (ctx.autoEjecutar) await ejecutar(ctx.autoEjecutar);
  if (ctx.alMostrar) ctx.alMostrar();
  return titulo;
}
