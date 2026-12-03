// Pantalla Accesos del proyecto: quien trabaja en este proyecto y con que rol.
// El servidor decide todo (permisos, a quien se puede sumar o quitar); aca solo se muestra u oculta.
// Todo dato de personas entra al DOM por textContent (el() agrega texto, nunca marcado).
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { puede, ETIQUETA_ROL } from '../permisos.js';
import { abrirDialogo, campoEtiquetado } from '../dialogo.js';
import { formatearFecha } from './proyectos.js';

const TEXTO_FIJO = 'Este proyecto lo ven solo las personas de esta lista. Cada una trabaja según su rol.';
const TEXTO_SOLO_LECTURA = 'Para sumar o quitar personas, pedíselo a quien administra el sistema.';

const nombreDe = (m) => String(m.display_name || m.username || 'Sin nombre');
const rolDe = (rol) => ETIQUETA_ROL[rol] || String(rol || '');

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderProyectoAccesos(ctx) {
  const ruta = '/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/members';
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Accesos');
  const nombreProyecto = ctx.proyecto && ctx.proyecto.name ? String(ctx.proyecto.name) : '';
  const esSuper = !!ctx.usuario && ctx.usuario.isSuperadmin === true;
  const intentaGestionar = puede(ctx.usuario, 'administrar_accesos');   // solo para decidir si se pide la lista de candidatos

  const btnSumar = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', hidden: true, on: { click: () => dialogoSumar() } }, 'Sumar persona');
  const acciones = el('div', { class: 'sv-barra-acciones', role: 'group', 'aria-label': 'Acciones de accesos' }, btnSumar);
  const avisos = el('div', { class: 'sv-avisos' });
  const cuerpo = el('div', { class: 'sv-accesos-cuerpo' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, nombreProyecto ? el('span', { class: 'sv-sub' }, nombreProyecto) : null),
      acciones),
    el('p', { class: 'sv-nota sv-suave' }, TEXTO_FIJO),
    avisos, cuerpo);

  let miembros = [];
  let candidatos = null;   // null: el servidor no dejo pedirlos -> solo lectura

  const puedeQuitarA = (m) => candidatos !== null && (esSuper || m.role !== 'admin');
  const destinoFoco = () => (!btnSumar.hidden ? btnSumar : titulo);

  function pintar() {
    vaciar(avisos); vaciar(cuerpo);
    btnSumar.hidden = candidatos === null;
    if (candidatos === null) {
      avisos.appendChild(el('div', { class: 'sv-aviso', role: 'note' }, TEXTO_SOLO_LECTURA));
    }
    if (!miembros.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, 'Todavía nadie tiene acceso a este proyecto.')));
      return;
    }
    const conAcciones = miembros.some(puedeQuitarA);
    const filas = miembros.map((m) => el('tr', null,
      el('td', null,
        el('span', { class: 'sv-fuerte' }, nombreDe(m)),
        m.username ? el('div', { class: 'sv-suave sv-chico sv-codigo' }, String(m.username)) : null),
      el('td', null,
        el('span', { class: 'sv-pildoras' }, rolDe(m.role), m.is_active === false ? el('span', { class: 'sv-pildora sv-pildora--neutro' }, 'Desactivada') : null)),
      el('td', { class: 'sv-suave sv-nowrap' }, formatearFecha(m.granted_at)),
      conAcciones ? el('td', null, puedeQuitarA(m)
        ? el('button', { type: 'button', class: 'sv-btn sv-btn--peligro', 'aria-label': 'Quitar acceso a ' + nombreDe(m), on: { click: () => dialogoQuitar(m) } }, 'Quitar acceso')
        : null) : null));
    const columnas = ['Persona', 'Rol', 'Desde', conAcciones ? 'Acciones' : null].filter(Boolean);
    cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
      el('table', { class: 'sv-tabla sv-tabla--accesos' },
        el('caption', { class: 'sv-solo-lector' }, 'Personas con acceso a este proyecto'),
        el('thead', null, el('tr', null, columnas.map((t) => el('th', { scope: 'col' }, t)))),
        el('tbody', null, filas))));
  }

  async function cargar() {
    vaciar(avisos); vaciar(cuerpo);
    btnSumar.hidden = true;
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando accesos…'));
    try {
      const [lista, cands] = await Promise.all([
        api(ruta, { senal: ctx.senal }),
        intentaGestionar
          ? api(ruta + '/candidatos', { senal: ctx.senal }).then((d) => (Array.isArray(d.candidatos) ? d.candidatos : null), () => null)
          : Promise.resolve(null)
      ]);
      if (!ctx.vigente()) return;
      miembros = Array.isArray(lista.members) ? lista.members : [];
      candidatos = cands;
      pintar();
    } catch (e) {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
      vaciar(avisos); vaciar(cuerpo);
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudieron cargar los accesos. ' + (e && e.message ? e.message + ' ' : ''),
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: cargar } }, 'Reintentar')));
    }
  }

  function dialogoSumar() {
    const lista = candidatos || [];
    const select = el('select', { class: 'sv-select', disabled: lista.length === 0 },
      lista.map((c) => el('option', { value: String(c.id) }, String(c.displayName || 'Sin nombre') + ' — ' + rolDe(c.role))));
    abrirDialogo(ctx.vista, {
      titulo: 'Sumar persona',
      intro: lista.length ? 'La persona va a ver este proyecto y a trabajar según su rol.' : null,
      campos: lista.length
        ? [campoEtiquetado('Persona', select)]
        : [el('p', { class: 'sv-dialogo__texto' }, 'No hay personas para sumar: todas las que trabajan en proyectos ya tienen acceso.')],
      textoOk: 'Sumar',
      habilitado: () => lista.length > 0,
      primerCampo: select,
      destinoFoco,
      alEnviar: async () => {
        await api(ruta, { metodo: 'POST', cuerpo: { user_id: select.value }, senal: ctx.senal });
        if (ctx.vigente()) await cargar();
      }
    });
  }

  function dialogoQuitar(m) {
    abrirDialogo(ctx.vista, {
      titulo: 'Quitar acceso',
      intro: 'Vas a quitarle a ' + nombreDe(m) + ' el acceso a este proyecto. Deja de verlo en cuanto se confirma.',
      campos: [],
      textoOk: 'Quitar acceso',
      peligro: true,
      destinoFoco,
      alEnviar: async () => {
        await api(ruta + '/' + encodeURIComponent(m.user_id), { metodo: 'DELETE', senal: ctx.senal });
        if (ctx.vigente()) await cargar();
      }
    });
  }

  await cargar();
  return titulo;
}
