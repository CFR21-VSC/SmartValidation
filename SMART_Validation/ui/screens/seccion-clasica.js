// Seccion que muestra la pagina clasica incrustada. Mismo encabezado que el resto de las pantallas:
// titulo a la izquierda y, a la derecha, las acciones de la seccion (la primaria en marino, las demas secundarias
// y las poco frecuentes dentro de "Mas acciones"). Los rotulos se normalizan al pintar; las claves no se tocan.
import { el, vaciar } from '../dom.js';
import { mostrarClasica, abrirProyecto, listarAcciones, ejecutar, alCambiarEstado, estadoClasica, fijarSeccion, cerrarVentanas, ocultarClasica } from '../legacy-frame.js';
import { rotuloAccion, repartirAcciones } from '../acciones.js';

function botonAccion(accion, clase, alFallar) {
  const rotulo = rotuloAccion(accion.label);
  return el('button', {
    type: 'button',
    class: 'sv-btn ' + clase,
    on: {
      click: async (ev) => {
        const panel = ev.currentTarget.closest('details');
        if (panel) panel.open = false;
        const ok = await ejecutar(accion.key);
        if (!ok) alFallar('No se encontró la acción "' + rotulo + '".');
      }
    }
  }, rotulo);
}

// El menu "Mas acciones" se cierra con Escape (devolviendo el foco al boton) y al hacer clic fuera.
let menusEscuchados = false;
function escucharMenus() {
  if (menusEscuchados) return;
  menusEscuchados = true;
  document.addEventListener('click', (ev) => {
    document.querySelectorAll('details.sv-mas[open]').forEach((d) => { if (!d.contains(ev.target)) d.open = false; });
  });
  // Un clic dentro de la pagina clasica (iframe) no llega a este documento: el marco pierde el foco y el menu se cierra.
  window.addEventListener('blur', () => {
    document.querySelectorAll('details.sv-mas[open]').forEach((d) => { d.open = false; });
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    const abierto = document.querySelector('details.sv-mas[open]');
    if (abierto) { abierto.open = false; const r = abierto.querySelector('summary'); if (r) r.focus(); ev.stopPropagation(); }
  }, true);
}

function menuMasAcciones(resto, avisar) {
  const panel = el('div', { class: 'sv-mas__panel', role: 'group', 'aria-label': 'Más acciones' },
    resto.map((a) => botonAccion(a, 'sv-btn--discreto sv-mas__item', avisar)));
  panel.addEventListener('keydown', (ev) => {
    if (ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp') return;
    const items = Array.from(panel.querySelectorAll('button:not([disabled])'));
    const i = items.indexOf(document.activeElement);
    if (!items.length) return;
    ev.preventDefault();
    items[(i + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
  });
  return el('details', { class: 'sv-mas' },
    el('summary', { class: 'sv-btn sv-btn--secundario sv-mas__resumen' }, 'Más acciones'),
    panel);
}

function armarBarra(barra, claves, principales, avisar) {
  vaciar(barra);
  const { visibles, primaria, resto } = repartirAcciones(claves, listarAcciones(), principales);
  if (!visibles.length && !resto.length) { barra.hidden = true; return; }
  barra.hidden = false;
  visibles.forEach((a) => barra.appendChild(botonAccion(a, a === primaria ? 'sv-btn--primario' : 'sv-btn--secundario', avisar)));
  if (resto.length) { escucharMenus(); barra.appendChild(menuMasAcciones(resto, avisar)); }
}

// ctx: { vista, clasica, seccion (clave que se le informa a la clasica), sinClasica?, titulo, subtitulo?, acciones, principales?, aviso?: {texto, enlace, hash}, proyectoId?, autoEjecutar?,
//        sinCabecera?, slotAcciones?, vigente(), alFallarProyecto() }
// sinCabecera: la pantalla que lo incrusta ya tiene su propio encabezado (h1) y pasa slotAcciones, el lugar de sus acciones.
export async function renderSeccionClasica(ctx) {
  const avisos = el('div', { class: 'sv-avisos' });
  const barra = ctx.slotAcciones || el('div', { class: 'sv-barra-acciones', role: 'group', 'aria-label': 'Acciones de la sección', hidden: true });
  if (ctx.slotAcciones) vaciar(barra);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, ctx.titulo);
  vaciar(ctx.vista);
  // Node.append() escribe "null" si recibe null: solo se agregan nodos reales.
  if (!ctx.sinCabecera) {
    ctx.vista.appendChild(el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, ctx.subtitulo ? el('span', { class: 'sv-sub' }, ctx.subtitulo) : null),
      barra));
  }
  ctx.vista.appendChild(avisos);
  if (ctx.aviso) {
    avisos.appendChild(el('div', { class: 'sv-aviso', role: 'note' },
      ctx.aviso.texto, el('a', { href: ctx.aviso.hash }, ctx.aviso.enlace), '.'));
  }
  const avisar = (texto) => {
    vaciar(avisos);
    avisos.appendChild(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, texto));
  };
  if (ctx.sinClasica) {
    // Seccion sin pantalla clasica: solo el aviso. Se cierra lo que haya quedado abierto de la seccion anterior.
    fijarSeccion(ctx.seccion);
    cerrarVentanas();
    ocultarClasica();
    return titulo;
  }
  fijarSeccion(ctx.seccion);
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
  armarBarra(barra, ctx.acciones, ctx.principales, avisar);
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
