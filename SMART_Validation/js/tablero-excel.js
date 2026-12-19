/* Tablero de trazabilidad (Excel): boton junto al AEX, en la pagina clasica.
 * Pide al servidor GET /api/projects/{id}/tablero-excel (mismo permiso que exportar el proyecto) y baja el libro.
 * El libro lo arma el servidor; aca no se arma ni se interpreta nada. Los textos son propios (nada del servidor entra
 * como marcado). Sin recursos externos. */
(function () {
  'use strict';

  const ID_BOTON = 'btnTableroExcel';
  let enCurso = false;

  // El analista no tiene este permiso (el servidor igual lo rechaza): se oculta el boton.
  try {
    const st = document.createElement('style');
    st.textContent = 'body[data-rol="analyst"] #' + ID_BOTON + '{display:none !important}';
    document.head.appendChild(st);
  } catch (_) { /* solo ordena la pantalla */ }

  function aviso(texto, tipo, ms) {
    if (typeof window.showNotification === 'function') window.showNotification(texto, tipo || 'info', ms || 7000);
  }

  function proyectoActivo() {
    try {
      const vs = window.ValidationSuite;
      return vs && vs.projects && typeof vs.projects.getActiveId === 'function' ? vs.projects.getActiveId() : null;
    } catch (_) { return null; }
  }

  function nombreDeArchivo(cab) {
    const m = /filename="([A-Za-z0-9_.-]{1,120})"/.exec(cab || '');
    return m ? m[1] : 'Tablero-trazabilidad.xlsx';
  }

  async function confirmar() {
    const msg = 'Se arma una copia controlada de la trazabilidad (requisitos, riesgos, casos, evidencias y desvíos) con indicadores y gráficos. '
      + 'Sale BLOQUEADA con una contraseña al azar que nadie conoce, para que no se edite. '
      + 'Queda registrada en la auditoría con su huella. Si la validación no está cerrada, el libro lo dice en grande (PRELIMINAR).';
    if (typeof window.drpConfirm === 'function') {
      return window.drpConfirm(msg, 'Tablero de trazabilidad (Excel)', 'confirm', { okLabel: 'Generar tablero', cancelLabel: 'Cancelar' });
    }
    return window.confirm(msg);
  }

  async function generar() {
    if (enCurso) return;
    const pid = proyectoActivo();
    if (!pid) { aviso('Elegí un proyecto antes de generar el tablero.', 'warning'); return; }
    if (!(await confirmar())) return;
    enCurso = true;
    const boton = document.getElementById(ID_BOTON);
    if (boton) boton.disabled = true;
    aviso('Armando el tablero…', 'info', 4000);
    try {
      const r = await fetch('/api/projects/' + encodeURIComponent(pid) + '/tablero-excel', { credentials: 'include', cache: 'no-store' });
      if (!r.ok) {
        const texto = r.status === 403 || r.status === 404 ? 'No tenés permiso para generar el tablero de este proyecto.'
          : r.status === 401 ? 'Tu sesión venció. Volvé a ingresar.'
          : r.status === 503 ? 'Se están armando otros tableros. Probá de nuevo en un momento.'
          : r.status === 504 ? 'El tablero tardó demasiado en armarse. Probá de nuevo.'
          : r.status === 413 ? 'El tablero resultó demasiado grande para emitirse.'
          : 'No se pudo generar el tablero.';
        aviso(texto, 'error', 9000);
        return;
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = nombreDeArchivo(r.headers.get('Content-Disposition'));
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      const emision = String(r.headers.get('X-Tablero-Emision') || '').replace(/[^A-Za-z0-9-]/g, '').slice(0, 40);
      const prelim = r.headers.get('X-Tablero-Preliminar') === '1';
      aviso('Tablero generado' + (emision ? ' (emisión ' + emision + ')' : '') + '. Sale bloqueado y quedó registrado en la auditoría.'
        + (prelim ? ' Es PRELIMINAR: la validación todavía no está cerrada.' : ''), prelim ? 'warning' : 'success', 9000);
    } catch (_) {
      aviso('No se pudo generar el tablero. Revisá la conexión y probá de nuevo.', 'error', 9000);
    } finally {
      enCurso = false;
      if (boton) boton.disabled = false;
    }
  }

  function iniciar() {
    const boton = document.getElementById(ID_BOTON);
    if (boton) boton.addEventListener('click', generar);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
