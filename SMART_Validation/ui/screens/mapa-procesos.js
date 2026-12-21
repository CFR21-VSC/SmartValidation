// Pantalla «Procesos del sistema» (Mapi, nivel 1): la lista de procesos del proyecto y el estado del mapa de cada uno.
// Todo dato entra como nodo de texto. Los permisos y el estado que llegan del servidor solo se muestran: el servidor decide.
// Nada de lo que se ve o se escribe se guarda en el navegador; el proceso va siempre por su codigo (PR1, PR2...), nunca por su nombre.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo, campoEtiquetado } from '../dialogo.js';
import { buildHash } from '../router.js';
import { textoBloqueo } from '../mapa-logica.js';
import { ETIQUETA_ESTADO_MAPA, textoAviso, resumenLista, validarNombre, mensajeDeErrorProcesos, ordenSinMover, NOMBRE_MAX } from '../mapa-procesos-logica.js';

export async function renderListaProcesos(ctx) {
  const base = '/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/mapeador/procesos';
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Procesos del sistema');
  const aviso = el('div', { class: 'sv-aviso', role: 'status', hidden: true });
  const cuerpo = el('div', { class: 'sv-procs' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || ''))),
    aviso, cuerpo);

  const S = { datos: null, ocupado: false };

  function avisar(texto, tipo) {
    aviso.className = 'sv-aviso' + (tipo ? ' sv-aviso--' + tipo : '');
    aviso.textContent = texto || '';
    aviso.hidden = !texto;
  }

  function puedeEditar() {
    const d = S.datos;
    return !!(d && d.puede_editar && d.motor && d.motor.habilitado && !d.bloqueo);
  }

  // Un solo camino de escritura: {version, operaciones} (todo o nada). Ante un conflicto de version se muestra la lista vigente.
  async function escribir(operaciones) {
    try {
      const r = await api(base + '/editar', { metodo: 'POST', cuerpo: { version: S.datos.version, operaciones }, senal: ctx.senal });
      if (!vivo()) return null;
      S.datos = { ...S.datos, ...r };
      if (r.auditoria_pendiente) avisar('Se guardó, pero el registro de auditoría quedó pendiente. Avisale a quien administra el servidor.', 'atencion');
      return r;
    } catch (e) {
      if (!vivo()) return null;
      if (e.datos && e.datos.reason === 'conflicto_lista' && Array.isArray(e.datos.procesos)) {
        const { ok, reason, error, ...lista } = e.datos;
        S.datos = { ...S.datos, ...lista };
        dibujar();
      }
      throw new Error(mensajeDeErrorProcesos(e));
    }
  }

  async function accion(fn) {
    if (S.ocupado) return;
    S.ocupado = true;
    avisar('');
    dibujar();
    try { await fn(); } catch (e) { avisar(e.message, 'error'); }
    S.ocupado = false;
    if (vivo()) dibujar();
  }

  const aplicar = (ops) => accion(async () => { await escribir(ops); });

  function irA(codigo) {
    location.hash = buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa', proceso: codigo });
  }

  // ── piezas ──────────────────────────────────────────────────────────────────────────────────────────────────
  function dialogoNombre(p) {
    const campo = el('input', { class: 'sv-campo', type: 'text', maxlength: NOMBRE_MAX, value: p.nombre });
    return abrirDialogo(ctx.vista, {
      titulo: 'Renombrar el proceso ' + p.codigo,
      intro: 'El nombre es solo para reconocerlo. Los documentos y los enlaces usan el código (' + p.codigo + ').',
      campos: [campoEtiquetado('Nombre del proceso', campo, 'Hasta ' + NOMBRE_MAX + ' caracteres.')],
      textoOk: 'Guardar el nombre', primerCampo: campo,
      validar: () => { const v = validarNombre(campo.value); return v.ok ? null : v.motivo; },
      alEnviar: async () => { await escribir([{ op: 'renombrar', codigo: p.codigo, nombre: validarNombre(campo.value).valor }]); dibujar(); }
    });
  }

  function dialogoArchivar(p) {
    return abrirDialogo(ctx.vista, {
      titulo: 'Archivar el proceso ' + p.codigo,
      intro: 'El proceso sale de la lista de trabajo. Su mapa y su historial no se borran y se puede restaurar después. Su código no se vuelve a usar.',
      campos: [], textoOk: 'Archivar', peligro: true,
      alEnviar: async () => { await escribir([{ op: 'archivar', codigo: p.codigo }]); dibujar(); }
    });
  }

  // Posicion en el orden completo (activos y fuera de alcance): subir o bajar respeta a los demas.
  function mover(codigo, delta) {
    const d = S.datos;
    const todos = [...d.procesos, ...(d.fuera_de_alcance || [])].sort((a, b) => a.orden - b.orden).map((p) => p.codigo);
    const visibles = d.procesos.map((p) => p.codigo);
    const i = visibles.indexOf(codigo), j = i + delta;
    if (i < 0 || j < 0 || j >= visibles.length) return;
    aplicar([{ op: 'reordenar', codigos: ordenSinMover(todos, todos.indexOf(codigo), todos.indexOf(visibles[j])) }]);
  }

  function filaProceso(p, i, total) {
    const edita = puedeEditar() && !S.ocupado;
    const boton = (texto, fn, etiqueta, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--discreto'), 'aria-label': etiqueta, disabled: !edita, on: { click: fn } }, texto);
    const estadoMapa = ETIQUETA_ESTADO_MAPA[p.estado_mapa] || 'Sin mapa';
    return el('tr', { dataset: { proceso: p.codigo } },
      el('th', { scope: 'row' }, p.codigo),
      el('td', { class: 'sv-procs__nombre' }, p.nombre,
        p.nombre_provisorio ? el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Nombre provisorio') : null,
        p.mapa_ilegible ? el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Mapa ilegible') : null),
      el('td', null, String(p.pasos)),
      el('td', null, String(p.huecos_bloqueantes)),
      el('td', null, el('span', { class: 'sv-pildora sv-pildora--' + (p.estado_mapa === 'cerrado' ? 'bien' : 'neutro') }, estadoMapa),
        p.turno_en_curso ? el('span', { class: 'sv-sub' }, ' · Mapi está procesando una respuesta') : null),
      el('td', { class: 'sv-procs__acciones' },
        el('a', { class: 'sv-btn sv-btn--secundario', href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa', proceso: p.codigo }) },
          p.estado_mapa === 'sin_mapa' ? 'Mapear' : 'Abrir', el('span', { class: 'sv-solo-lector' }, ' el proceso ' + p.codigo)),
        edita ? [boton('Renombrar', () => dialogoNombre(p), 'Renombrar ' + p.codigo),
          boton('Subir', () => mover(p.codigo, -1), 'Subir ' + p.codigo, null),
          boton('Bajar', () => mover(p.codigo, 1), 'Bajar ' + p.codigo, null),
          boton('Archivar', () => dialogoArchivar(p), 'Archivar ' + p.codigo, 'sv-btn--peligro')] : null));
  }

  function tablaProcesos(procesos) {
    return el('div', { class: 'sv-mapa__tabla' }, el('table', { class: 'sv-tabla' },
      el('thead', null, el('tr', null, ['Código', 'Nombre', 'Pasos', 'Huecos que impiden cerrar', 'Estado del mapa', 'Acciones'].map((c) => el('th', { scope: 'col' }, c)))),
      el('tbody', null, procesos.map((p, i) => filaProceso(p, i, procesos.length)))));
  }

  function formularioAgregar() {
    if (!puedeEditar()) return null;
    const campo = el('input', { class: 'sv-campo', type: 'text', maxlength: NOMBRE_MAX, autocomplete: 'off' });
    const enviar = (ev) => {
      ev.preventDefault();
      const v = validarNombre(campo.value);
      if (!v.ok) { avisar(v.motivo, 'error'); campo.focus(); return; }
      accion(async () => { await escribir([{ op: 'agregar', nombre: v.valor }]); S.enfocarAgregar = true; });
    };
    return el('form', { class: 'sv-procs__agregar', novalidate: true, on: { submit: enviar } },
      campoEtiquetado('Nombre del proceso nuevo', campo, 'Hasta ' + NOMBRE_MAX + ' caracteres. Podés cambiarlo después.'),
      el('button', { type: 'submit', class: 'sv-btn sv-btn--primario', disabled: S.ocupado }, 'Agregar proceso'));
  }

  function seccionLateral(titulo, filas, textoBoton, op, clase) {
    if (!filas.length) return null;
    const edita = puedeEditar() && !S.ocupado;
    return el('section', { class: 'sv-procs__lateral', 'aria-label': titulo },
      el('h2', { class: 'sv-mapa__subtitulo' }, titulo + ' (' + filas.length + ')'),
      el('ul', { class: 'sv-procs__lista' }, filas.map((p) => el('li', { dataset: { proceso: p.codigo } },
        el('strong', null, p.codigo), ' ', p.nombre,
        edita ? el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': textoBoton + ' ' + p.codigo,
          on: { click: () => aplicar([{ op, codigo: p.codigo }]) } }, textoBoton) : null))));
  }

  function dibujar() {
    if (!vivo() || !S.datos) return;
    const d = S.datos;
    const y = window.scrollY;
    const hijos = [];
    hijos.push(el('p', { class: 'sv-procs__resumen' }, resumenLista(d)));
    if (d.bloqueo) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, textoBloqueo(d.bloqueo)));
    if (d.motor && !d.motor.habilitado) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El mapeador de procesos no está habilitado en este servidor.'));
    if (!d.puede_editar) hijos.push(el('p', { class: 'sv-sub' }, 'Tu rol puede ver la lista de procesos pero no modificarla.'));
    if (d.avisos && d.avisos.length) hijos.push(el('ul', { class: 'sv-procs__avisos', 'aria-label': 'Avisos' }, d.avisos.map((a) => el('li', { class: 'sv-aviso sv-aviso--atencion' }, textoAviso(a)))));
    if (!d.procesos.length) {
      hijos.push(el('p', { class: 'sv-sub' }, 'Todavía no hay procesos en este proyecto. '
        + (puedeEditar() ? 'Armá la lista a mano: agregá cada proceso del sistema con su nombre.' : '')));
    } else hijos.push(tablaProcesos(d.procesos));
    hijos.push(formularioAgregar());
    hijos.push(seccionLateral('Archivados', d.archivados || [], 'Restaurar', 'restaurar'));
    cuerpo.replaceChildren(...hijos.filter(Boolean));
    if (S.enfocarAgregar) {
      S.enfocarAgregar = false;
      const campo = cuerpo.querySelector('.sv-procs__agregar input');
      if (campo) campo.focus({ preventScroll: true });
    }
    window.scrollTo(window.scrollX, y);
  }

  try {
    S.datos = await api(base, { senal: ctx.senal });
  } catch (e) {
    if (!vivo()) return titulo;
    cuerpo.appendChild(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, mensajeDeErrorProcesos(e)));
    return titulo;
  }
  if (!vivo()) return titulo;
  dibujar();
  return titulo;
}
