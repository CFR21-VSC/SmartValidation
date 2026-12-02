// Pantalla Accesos del proyecto (provisoria: la completa la Task 12).
import { el, vaciar } from '../dom.js';

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderProyectoAccesos(ctx) {
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Accesos');
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo)),
    el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Esta sección se completa en una próxima entrega.')));
  return titulo;
}
