// Vista del personal del proyecto: registro DERIVADO (no es un documento; no se firma ni se envia a Firmas).
// Dos grupos: Firmantes (salen de las firmas selladas en Firmas) e Involucrados (participaron sin firmar; se editan aca).
// Todo se pinta con nodos de texto (nunca marcado) y nunca aparece un correo.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { formatearFecha } from './proyectos.js';
import { ROTULO_PERSONAL } from '../documentos-datos.js';

export const MAX_INVOLUCRADOS = 50;
export const MAX_NOMBRE = 120;
export const MAX_ROL = 120;

const FASE = { approval: 'aprobación', review: 'revisión' };

// Texto de los documentos de un firmante: "URS (aprobación), FRS (revisión)".
export function textoDocumentos(documentos) {
  return (Array.isArray(documentos) ? documentos : [])
    .map((d) => String(d.doc_type || '') + ' (' + (FASE[d.fase] || 'revisión') + ')').join(', ');
}

// Valida la lista del editor antes de enviarla (el servidor valida igual). Devuelve un mensaje o null.
export function errorDeLista(filas) {
  if (filas.length > MAX_INVOLUCRADOS) return 'Hay más de ' + MAX_INVOLUCRADOS + ' personas.';
  const vistos = new Set();
  for (let i = 0; i < filas.length; i++) {
    const n = filas[i].nombre.trim();
    if (!n) return 'La persona ' + (i + 1) + ' no tiene nombre.';
    if (n.length > MAX_NOMBRE) return 'El nombre de la persona ' + (i + 1) + ' supera ' + MAX_NOMBRE + ' caracteres.';
    if (filas[i].rol.trim().length > MAX_ROL) return 'El rol de la persona ' + (i + 1) + ' supera ' + MAX_ROL + ' caracteres.';
    const k = n.toLowerCase().replace(/\s+/g, ' ');
    if (vistos.has(k)) return 'El nombre «' + n + '» está repetido.';
    vistos.add(k);
  }
  return null;
}

function tabla(titulo, cabeceras, filas) {
  return el('div', { class: 'sv-tabla-caja' },
    el('table', { class: 'sv-tabla' },
      el('caption', { class: 'sv-solo-lector' }, titulo),
      el('thead', null, el('tr', null, cabeceras.map((t) => el('th', { scope: 'col' }, t)))),
      el('tbody', null, filas)));
}

// ctx: { contenedor, proyectoId, puedeEditar, senal, vigente(), alCerrar() }
export async function renderPersonal(ctx) {
  const id = encodeURIComponent(ctx.proyectoId);
  const raiz = ctx.contenedor;
  vaciar(raiz);
  const cuerpo = el('div', { class: 'sv-personal' });
  raiz.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' },
        el('h2', { class: 'sv-subtitulo', tabindex: '-1', id: 'sv-personal-titulo' }, ROTULO_PERSONAL),
        el('span', { class: 'sv-sub' }, 'Registro derivado: se arma solo con las firmas selladas y los involucrados cargados. No se firma ni se envía a Firmas.')),
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', id: 'sv-personal-volver', on: { click: () => ctx.alCerrar() } }, 'Volver a la lista')),
    cuerpo);

  let datos = null;

  async function cargar() {
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando el personal…'));
    try {
      datos = await api('/api/projects/' + id + '/personal', { senal: ctx.senal });
      if (!ctx.vigente()) return;
      pintarVista();
    } catch (e) {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
      vaciar(cuerpo);
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar el personal. ' + (e && e.message ? e.message + ' ' : ''),
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Reintentar')));
    }
  }

  function pintarVista() {
    vaciar(cuerpo);
    const firmantes = Array.isArray(datos.firmantes) ? datos.firmantes : [];
    const invol = Array.isArray(datos.involucrados) ? datos.involucrados : [];
    const prop = Array.isArray(datos.propuestos) ? datos.propuestos : [];
    if (datos.disponible === false) {
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note', id: 'sv-personal-sin-firmas' },
        'Sin conexión con la Suite de Firmas: no se puede confirmar quién firmó.' +
        (datos.desactualizado && datos.firmantes_a_las
          ? ' Se muestran los firmantes de la última consulta (' + formatearFecha(datos.firmantes_a_las) + '), que pueden estar desactualizados.'
          : ' Por eso no se muestra ningún firmante.')));
    }

    cuerpo.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Firmantes'));
    if (firmantes.length) {
      cuerpo.appendChild(tabla('Firmantes', ['Nombre', 'Iniciales', 'Rol con el que firmó', 'Documentos'],
        firmantes.map((f) => el('tr', { 'data-firmante': f.nombre },
          el('th', { scope: 'row' }, f.nombre),
          el('td', null, f.iniciales || ''),
          el('td', null, (f.roles || []).join(', ')),
          el('td', { class: 'sv-detalle' }, textoDocumentos(f.documentos))))));
    } else if (datos.disponible !== false) {
      cuerpo.appendChild(el('p', { class: 'sv-suave' }, 'Todavía no hay firmas selladas en Firmas.'));
    }

    cuerpo.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Involucrados'));
    cuerpo.appendChild(el('p', { class: 'sv-suave' }, 'Participaron sin firmar (por ejemplo, quienes ejecutaron las pruebas). No son firmantes.'));
    if (invol.length) {
      cuerpo.appendChild(tabla('Involucrados', ['Nombre', 'Iniciales', 'Rol'],
        invol.map((p) => el('tr', { 'data-involucrado': p.nombre },
          el('th', { scope: 'row' }, p.nombre), el('td', null, p.iniciales || ''), el('td', null, p.rol || '')))));
    } else {
      cuerpo.appendChild(el('p', { class: 'sv-suave' }, 'Todavía no hay involucrados confirmados.'));
    }

    if (prop.length) {
      cuerpo.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Propuestos (sin confirmar)'));
      cuerpo.appendChild(el('p', { class: 'sv-suave' }, 'Figuran en las ejecuciones o en el registro anterior. No entran al libro hasta que se confirmen.'));
      cuerpo.appendChild(tabla('Propuestos', ['Nombre', 'Rol', 'De dónde sale'],
        prop.map((p) => el('tr', { 'data-propuesto': p.nombre },
          el('th', { scope: 'row' }, p.nombre), el('td', null, p.rol || ''),
          el('td', null, p.fuente === 'ejecucion' ? 'Ejecuciones del proyecto' : 'Registro de personal anterior')))));
    }
    if (ctx.puedeEditar) {
      cuerpo.appendChild(el('div', { class: 'sv-barra-acciones' },
        el('button', { type: 'button', class: 'sv-btn sv-btn--primario', id: 'sv-personal-editar', on: { click: () => pintarEditor() } }, 'Editar involucrados')));
    }
  }

  function pintarEditor() {
    vaciar(cuerpo);
    const filas = (datos.involucrados || []).map((p) => ({ nombre: p.nombre, rol: p.rol || '' }));
    const aviso = el('div', { class: 'sv-avisos', role: 'alert', id: 'sv-personal-error' });
    const lista = el('div', { class: 'sv-personal-editor', id: 'sv-personal-editor' });
    const propBox = el('div', { class: 'sv-personal-propuestos' });
    let sobrantes = [];     // propuestos aun no agregados
    sobrantes = (datos.propuestos || []).slice();

    function pintarFilas() {
      vaciar(lista);
      filas.forEach((f, i) => {
        const nombre = el('input', { class: 'sv-campo', type: 'text', maxlength: String(MAX_NOMBRE), value: f.nombre, 'aria-label': 'Nombre de la persona ' + (i + 1) });
        const rol = el('input', { class: 'sv-campo', type: 'text', maxlength: String(MAX_ROL), value: f.rol, 'aria-label': 'Rol de la persona ' + (i + 1) });
        nombre.addEventListener('input', () => { f.nombre = nombre.value; });
        rol.addEventListener('input', () => { f.rol = rol.value; });
        lista.appendChild(el('div', { class: 'sv-personal-fila', 'data-fila': String(i) },
          nombre, rol,
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': 'Quitar a la persona ' + (i + 1),
            on: { click: () => { filas.splice(i, 1); pintarFilas(); pintarPropuestos(); } } }, 'Quitar')));
      });
      if (!filas.length) lista.appendChild(el('p', { class: 'sv-suave' }, 'No hay involucrados. Agregá personas o confirmá los propuestos.'));
    }

    function pintarPropuestos() {
      vaciar(propBox);
      const ya = new Set(filas.map((f) => f.nombre.trim().toLowerCase().replace(/\s+/g, ' ')));
      const faltan = sobrantes.filter((p) => !ya.has(String(p.nombre).toLowerCase().replace(/\s+/g, ' ')));
      if (!faltan.length) return;
      propBox.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Propuestos'));
      propBox.appendChild(el('p', { class: 'sv-suave' }, 'Confirmalos o corregí el nombre y el rol antes de guardar.'));
      faltan.forEach((p) => propBox.appendChild(el('div', { class: 'sv-personal-fila', 'data-propuesto': p.nombre },
        el('span', { class: 'sv-fuerte' }, p.nombre), el('span', { class: 'sv-suave' }, p.rol || ''),
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-label': 'Confirmar a ' + p.nombre,
          on: { click: () => { filas.push({ nombre: p.nombre, rol: p.rol || '' }); pintarFilas(); pintarPropuestos(); } } }, 'Confirmar'))));
    }

    async function guardar(boton) {
      vaciar(aviso);
      const err = errorDeLista(filas);
      if (err) { aviso.appendChild(el('div', { class: 'sv-aviso sv-aviso--error' }, err)); return; }
      boton.disabled = true;
      try {
        await api('/api/projects/' + id + '/involucrados', {
          metodo: 'POST', senal: ctx.senal,
          cuerpo: { involucrados: filas.map((f) => ({ nombre: f.nombre.trim(), rol: f.rol.trim() })) }
        });
        if (!ctx.vigente()) return;
        await cargar();
      } catch (e) {
        boton.disabled = false;
        if (!ctx.vigente()) return;
        aviso.appendChild(el('div', { class: 'sv-aviso sv-aviso--error' }, 'No se pudo guardar. ' + (e && e.message ? e.message : '')));
      }
    }

    const guardarBtn = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', id: 'sv-personal-guardar', on: { click: () => guardar(guardarBtn) } }, 'Guardar involucrados');
    cuerpo.append(
      el('h3', { class: 'sv-subtitulo' }, 'Editar involucrados'),
      el('p', { class: 'sv-suave' }, 'Personas que participaron sin firmar. Hasta ' + MAX_INVOLUCRADOS + '; quien ya firma no hace falta cargarlo.'),
      aviso, lista,
      el('div', { class: 'sv-barra-acciones' },
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', id: 'sv-personal-agregar', on: { click: () => {
          if (filas.length >= MAX_INVOLUCRADOS) { vaciar(aviso); aviso.appendChild(el('div', { class: 'sv-aviso sv-aviso--error' }, 'Máximo ' + MAX_INVOLUCRADOS + ' personas.')); return; }
          filas.push({ nombre: '', rol: '' }); pintarFilas();
        } } }, 'Agregar persona')),
      propBox,
      el('div', { class: 'sv-barra-acciones' }, guardarBtn,
        el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', id: 'sv-personal-cancelar', on: { click: () => pintarVista() } }, 'Cancelar')));
    pintarFilas();
    pintarPropuestos();
  }

  await cargar();
}
