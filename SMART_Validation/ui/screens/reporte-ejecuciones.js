// Pantalla Reporte de ejecuciones (provisoria: la completa la Task 13).
import { el, vaciar } from '../dom.js';

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderReporteEjecuciones(ctx) {
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Reporte de ejecuciones');
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo)),
    el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Esta sección se completa en una próxima entrega.')));
  return titulo;
}
