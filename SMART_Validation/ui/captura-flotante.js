// Barra flotante de captura dentro del marco. La clasica corre en un iframe y desde un iframe el navegador no deja
// abrir una ventana Document Picture-in-Picture (solo el documento de nivel superior puede). Por eso la clasica le
// pide al marco que la abra; el marco la abre y se la entrega a la clasica, que dibuja la barra y atiende los clics.
// Mensajes (mismo origen, lista cerrada, solo ordenes y estado, nunca datos de evidencias):
//   clasica -> marco: { sv: 'captura-flotante', accion: 'abrir' }
//   marco -> clasica: { sv: 'captura-flotante-resultado', ok: boolean, motivo: string }
import { alPedidoFlotante, alDescargarClasica, responderFlotante, entregarFlotante } from './legacy-frame.js';

const ANCHO = 260;
const ALTO = 70;
let ventana = null;

export function soportaFlotante() {
  return typeof window !== 'undefined' && 'documentPictureInPicture' in window;
}

function abierta() { return !!(ventana && !ventana.closed); }

// Abre la ventana flotante (o reutiliza la abierta) y se la entrega a la clasica. Devuelve { ok, motivo }.
export async function abrirFlotante() {
  if (!soportaFlotante()) return { ok: false, motivo: 'sin-soporte' };
  if (abierta()) return { ok: entregarFlotante(ventana), motivo: 'clasica' };
  try {
    ventana = await window.documentPictureInPicture.requestWindow({ width: ANCHO, height: ALTO });
  } catch (e) {
    ventana = null;
    return { ok: false, motivo: e && e.name === 'NotAllowedError' ? 'sin-gesto' : 'error' };
  }
  if (!entregarFlotante(ventana)) {
    try { ventana.close(); } catch (_) { /* ya cerrada */ }
    ventana = null;
    return { ok: false, motivo: 'clasica' };
  }
  ventana.addEventListener('pagehide', () => { ventana = null; });
  return { ok: true, motivo: '' };
}

export function cerrarFlotante() {
  if (abierta()) { try { ventana.close(); } catch (_) { /* ya cerrada */ } }
  ventana = null;
}

// Conecta el pedido de la clasica. El origen y la ventana de origen ya los verifica legacy-frame.js; aca se valida el tipo.
export function iniciarCapturaFlotante() {
  alPedidoFlotante(async (datos) => {
    if (!datos || datos.accion !== 'abrir') return;
    const r = await abrirFlotante();
    responderFlotante(r.ok, r.motivo);
  });
  alDescargarClasica(cerrarFlotante);
}
