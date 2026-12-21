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

// Campo con etiqueta visible: el nombre accesible es solo la etiqueta.
export function campoEtiquetado(etiqueta, control, ayuda) {
  const idEtiqueta = nuevoId('sv-eti');
  control.setAttribute('aria-labelledby', idEtiqueta);
  let idAyuda = null;
  if (ayuda) { idAyuda = nuevoId('sv-ayuda'); control.setAttribute('aria-describedby', idAyuda); }
  return el('label', { class: 'sv-etiqueta' }, el('span', { id: idEtiqueta }, etiqueta), control,
    ayuda ? el('span', { class: 'sv-ayuda', id: idAyuda }, ayuda) : null);
}
