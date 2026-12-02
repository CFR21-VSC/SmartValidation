// Cierre de sesion por inactividad del marco: mismos tiempos que la pagina clasica (aviso a los 9 min, cierre a los 10).
// La actividad dentro del iframe llega por mensajes (ver legacy-frame.js); la del marco, por sus propios eventos.
import { el } from './dom.js';

export const AVISO_MS = 9 * 60 * 1000;
export const CIERRE_MS = 10 * 60 * 1000;
export const REVISION_MS = 15 * 1000;
const REENVIO_MS = 5000;
const EVENTOS = ['mousemove', 'keydown', 'mousedown', 'click', 'scroll', 'touchstart'];

// Tiempos acortados solo para pruebas: ?sv-test-inactividad=aviso,cierre (en ms), unicamente en localhost.
export function tiemposDePrueba(search, hostname) {
  if (hostname !== '127.0.0.1' && hostname !== 'localhost') return null;
  const valor = new URLSearchParams(search || '').get('sv-test-inactividad');
  if (!valor) return null;
  const [a, c] = valor.split(',').map((n) => parseInt(n, 10));
  if (!(a > 0) || !(c > a)) return null;
  return { avisoMs: a, cierreMs: c };
}

// opciones: { avisoMs, cierreMs, alCerrar(), reenviar() }
export function iniciarInactividad(opciones) {
  const avisoMs = (opciones && opciones.avisoMs) || AVISO_MS;
  const cierreMs = (opciones && opciones.cierreMs) || CIERRE_MS;
  const alCerrar = (opciones && opciones.alCerrar) || (() => {});
  const reenviar = (opciones && opciones.reenviar) || (() => {});
  const revisionMs = Math.max(100, Math.min(REVISION_MS, Math.floor(avisoMs / 4)));

  let ultima = Date.now();
  let ultimoReenvio = 0;
  let dialogo = null;
  let cerrado = false;

  function ocultarAviso() {
    if (!dialogo) return;
    const d = dialogo;
    dialogo = null;
    if (d.open) d.close();
    d.remove();
  }

  function seguir() {
    ultima = Date.now();
    ocultarAviso();
    reenviar();
  }

  function mostrarAviso() {
    if (dialogo) return;
    const boton = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: seguir } }, 'Seguir trabajando');
    dialogo = el('dialog', { class: 'sv-dialogo', 'aria-labelledby': 'sv-inactividad-titulo', on: { cancel: (e) => { e.preventDefault(); seguir(); } } },
      el('h2', { id: 'sv-inactividad-titulo', class: 'sv-dialogo__titulo' }, 'Tu sesión se va a cerrar por inactividad'),
      el('p', null, 'Hace un rato que no hay actividad. Si querés seguir, tocá el botón.'),
      el('div', { class: 'sv-dialogo__acciones' }, boton));
    document.body.appendChild(dialogo);
    dialogo.showModal();
    boton.focus();
  }

  function revisar() {
    if (cerrado) return;
    const quieto = Date.now() - ultima;
    if (quieto >= cierreMs) {
      cerrado = true;
      detener();
      alCerrar();
    } else if (quieto >= avisoMs) {
      mostrarAviso();
    }
  }

  // Actividad (propia o del iframe). Con el aviso abierto solo cuenta el boton "Seguir trabajando".
  function registrar() {
    if (cerrado || dialogo) return;
    ultima = Date.now();
  }

  function actividadPropia(e) {
    if (e && e.isTrusted === false) return;
    registrar();
    const ahora = Date.now();
    if (!dialogo && ahora - ultimoReenvio >= REENVIO_MS) { ultimoReenvio = ahora; reenviar(); }
  }

  const reloj = setInterval(revisar, revisionMs);
  const alVolver = () => { if (document.visibilityState === 'visible') revisar(); };
  document.addEventListener('visibilitychange', alVolver);
  EVENTOS.forEach((ev) => document.addEventListener(ev, actividadPropia, { passive: true, capture: true }));

  function detener() {
    clearInterval(reloj);
    document.removeEventListener('visibilitychange', alVolver);
    EVENTOS.forEach((ev) => document.removeEventListener(ev, actividadPropia, { capture: true }));
    ocultarAviso();
  }

  return { registrar, detener };
}
