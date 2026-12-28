// Dialogo propio (<dialog>) con formulario para el marco: sin alert/confirm/prompt.
// El foco vuelve al control que lo abrio; si ese control ya no existe (la lista se repinto), a destinoFoco() o al titulo.
import { el } from './dom.js';

let contador = 0;
export const nuevoId = (pref) => pref + '-' + (++contador);

// o: { titulo, intro?, campos[], textoOk, peligro?, textoCancelar?, primerCampo?, habilitado?(), validar?(): string|null,
//      alEnviar(): Promise, destinoFoco?(): Element|null }
// Si validar() devuelve un texto, se muestra en el dialogo y no se envia nada. Si alEnviar lanza, se muestra su mensaje.
export function abrirDialogo(host, o) {
  const abridor = document.activeElement;
  const idTitulo = nuevoId('sv-dlg');
  const aviso = el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert', hidden: true });
  let ocupado = false;
  const ok = el('button', { type: 'submit', class: 'sv-btn ' + (o.peligro ? 'sv-btn--peligro' : 'sv-btn--primario') }, o.textoOk);
  const dlg = el('dialog', { class: 'sv-dialogo', 'aria-labelledby': idTitulo });

  function refrescar() { ok.disabled = ocupado || (o.habilitado ? !o.habilitado() : false); }
  function error(texto) { aviso.textContent = texto; aviso.hidden = false; aviso.scrollIntoView({ block: 'nearest' }); }

  const form = el('form', {
    class: 'sv-form', novalidate: true,
    on: {
      submit: async (ev) => {
        ev.preventDefault();
        if (ocupado || ok.disabled) return;
        aviso.hidden = true; aviso.textContent = '';
        const falta = o.validar ? o.validar() : null;
        if (falta) { error(falta); return; }
        ocupado = true; refrescar();
        try {
          await o.alEnviar();
          ocupado = false;
          dlg.close();
        } catch (e) {
          ocupado = false; refrescar();
          error(e && e.message ? e.message : 'No se pudo completar la acción.');
        }
      }
    }
  },
  el('h2', { class: 'sv-dialogo__titulo', id: idTitulo }, o.titulo),
  o.intro ? el('p', { class: 'sv-dialogo__texto' }, o.intro) : null,
  aviso,
  ...(o.campos || []),
  el('div', { class: 'sv-dialogo__acciones' },
    el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => dlg.close() } }, o.textoCancelar || 'Cancelar'),
    ok));
  dlg.appendChild(form);
  dlg.addEventListener('close', () => {
    dlg.remove();
    let destino = abridor && abridor.isConnected ? abridor : null;
    if (!destino && o.destinoFoco) destino = o.destinoFoco();
    if (!destino) destino = host.querySelector('h1');
    if (destino) destino.focus();
  });
  host.appendChild(dlg);
  refrescar();
  dlg.showModal();
  const primero = o.primerCampo || dlg.querySelector('input, select, button');
  if (primero) primero.focus();
  return { dlg, error, refrescar };
}

// Cartel de espera: bloquea la pantalla mientras corre algo que no se puede repetir. No se cierra con Escape, retiene el foco, avisa antes de
// abandonar la página y muestra el tiempo que pasó. o: { titulo, aviso, reloj(ms) -> texto }. Devuelve { transcurrido(), cerrar() }.
export function abrirEspera(host, o) {
  const abridor = document.activeElement;
  const idTitulo = nuevoId('sv-esp'), idAviso = nuevoId('sv-esp');
  const desde = Date.now();
  const reloj = el('p', { class: 'sv-espera__reloj', role: 'timer' }, o.reloj(0));
  const dlg = el('dialog', { class: 'sv-dialogo sv-espera', tabindex: '-1', 'aria-labelledby': idTitulo, 'aria-describedby': idAviso },
    el('p', { class: 'sv-dialogo__titulo', id: idTitulo, role: 'status', 'aria-live': 'polite' }, o.titulo),
    reloj,
    el('p', { class: 'sv-dialogo__texto', id: idAviso }, o.aviso));
  let cerrado = false;
  const alSalir = (ev) => { ev.preventDefault(); ev.returnValue = ''; };
  dlg.addEventListener('cancel', (ev) => ev.preventDefault());
  dlg.addEventListener('keydown', (ev) => { if (ev.key === 'Tab' || ev.key === 'Escape') ev.preventDefault(); });
  // el navegador puede cerrarlo igual con Escape repetido: mientras dure la espera se vuelve a abrir
  dlg.addEventListener('close', () => { if (!cerrado && dlg.isConnected) { dlg.showModal(); dlg.focus(); } });
  window.addEventListener('beforeunload', alSalir);
  const tic = setInterval(() => { reloj.textContent = o.reloj(Date.now() - desde); }, 500);
  host.appendChild(dlg);
  dlg.showModal();
  dlg.focus();
  return {
    transcurrido: () => Date.now() - desde,
    cerrar() {
      if (cerrado) return;
      cerrado = true;
      clearInterval(tic);
      window.removeEventListener('beforeunload', alSalir);
      if (dlg.open) dlg.close();
      dlg.remove();
      if (abridor && abridor.isConnected) abridor.focus();
    }
  };
}

// Campo con etiqueta visible: el nombre accesible es solo la etiqueta.
export function campoEtiquetado(etiqueta, control, ayuda) {
  const idEtiqueta = nuevoId('sv-eti');
  control.setAttribute('aria-labelledby', idEtiqueta);
  let idAyuda = null;
  if (ayuda) { idAyuda = nuevoId('sv-ayuda'); control.setAttribute('aria-describedby', idAyuda); }
  return el('label', { class: 'sv-etiqueta' }, el('span', { id: idEtiqueta }, etiqueta), control,
    ayuda ? el('span', { class: 'sv-ayuda', id: idAyuda }, ayuda) : null);
}
