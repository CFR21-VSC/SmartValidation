// Pantalla Documentos del proyecto: lista nativa (orden oficial, estado, version, ultima modificacion) y,
// dentro de la misma seccion, el editor clasico con su barra de acciones intacta.
// Solo lectura: el servidor decide los permisos; aca solo se muestra u oculta.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { puede, accionesClasicas } from '../permisos.js';
import { SECCIONES } from '../secciones.js';
import { ocultarClasica, abrirDocumento } from '../legacy-frame.js';
import { buildHash } from '../router.js';
import { renderSeccionClasica } from './seccion-clasica.js';
import { formatearFecha } from './proyectos.js';
import { ORDEN_CICLO, agruparPorEtapa } from '../orden-documentos.js';
import { ESTADOS, nombreTipo, estadoDocumento, ordenarDocumentos, tiposSinCrear, intervaloDeRefresco, sinPersonal, ROTULO_PERSONAL } from '../documentos-datos.js';
import { renderPersonal } from './personal.js';

// Acciones del editor clasico que se ofrecen sobre la lista (mismos nombres que en la clasica).
const ACCIONES_LISTA = [
  { key: 'btnCargarPaquete', texto: 'Importar docs al proyecto', primaria: true },
  { key: 'btnImportarJSON', texto: 'Agregar doc al proyecto' },
  { key: 'dropSuiteDoc:8', texto: 'Abrir editor + preview' }
];

function pildora(est) {
  return el('span', { class: 'sv-pildora sv-pildora--' + est.tono }, est.texto);
}

function coincide(d, q, estado, firmaDisponible) {
  if (estado && estadoDocumento(d, firmaDisponible).clave !== estado) return false;
  if (!q) return true;
  const t = String(d.doc_type || '');
  return [d.code, t, nombreTipo(t), d.title].some((v) => v && String(v).toLowerCase().includes(q));
}

// ctx: { vista, clasica, proyectoId, proyecto, usuario, vigente, senal, modoClasica(activo), alFallarProyecto() }
export async function renderDocumentos(ctx) {
  const id = encodeURIComponent(ctx.proyectoId);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Documentos');
  const contexto = el('span', { class: 'sv-sub', role: 'status' }, '');
  const puedeClasica = puede(ctx.usuario, 'leer_documentos');
  const puedeEscribir = puede(ctx.usuario, 'escribir_documentos');
  const puedeEditarDatos = puede(ctx.usuario, 'editar_datos_proyecto');
  const btnLista = el('button', { type: 'button', 'aria-pressed': 'true', on: { click: () => mostrarLista() } }, 'Lista');
  const btnClasica = el('button', { type: 'button', 'aria-pressed': 'false', on: { click: () => mostrarClasica() } }, 'Editor clásico');
  const alternar = puedeClasica
    ? el('div', { class: 'sv-tabs sv-alternar', role: 'group', 'aria-label': 'Vista de documentos' }, btnLista, btnClasica)
    : null;
  const avisos = el('div', { class: 'sv-avisos' });
  const zonaLista = el('div', { class: 'sv-lista-doc' });
  const zonaClasica = el('div', { class: 'sv-zona-clasica', hidden: true });
  const zonaPersonal = el('div', { class: 'sv-zona-personal', hidden: true });
  const notaAbrir = el('div', { class: 'sv-avisos' });

  const campo = el('input', { class: 'sv-campo sv-campo--busqueda', type: 'search', id: 'sv-doc-filtro', placeholder: 'Código, tipo o título' });
  const estadoSel = el('select', { class: 'sv-select sv-select--filtro', id: 'sv-doc-estado' },
    el('option', { value: '' }, 'Todos los estados'),
    ESTADOS.map((e) => el('option', { value: e.clave }, e.texto)));
  const filtros = el('div', { class: 'sv-filtros' },
    el('label', { class: 'sv-etiqueta', for: 'sv-doc-filtro' }, 'Buscar', campo),
    el('label', { class: 'sv-etiqueta', for: 'sv-doc-estado' }, 'Estado', estadoSel));
  const acciones = el('div', { class: 'sv-barra-acciones', role: 'group', 'aria-label': 'Acciones de documentos' });
  const cuerpo = el('div', { class: 'sv-doc-cuerpo' });
  const sinCrear = el('section', { class: 'sv-sin-crear', 'aria-labelledby': 'sv-sin-crear-t' });

  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, contexto), acciones),
    ...(alternar ? [alternar] : []),   // append() escribe "null" si recibe null
    avisos, zonaLista, zonaPersonal, notaAbrir, zonaClasica);
  zonaLista.append(filtros, cuerpo, sinCrear);

  let docs = [];
  let firmaDisponible = false;
  let sig = null;
  let vista = 'lista';
  let hayDatos = false;
  let sinCrearAbierto = null; // null = decide el programa (abierta con pocos creados); true/false = lo que eligio la persona
  let intento = 0; // cada apertura de documento invalida a la anterior

  function aviso(texto, clase) {
    avisos.appendChild(el('div', { class: 'sv-aviso' + (clase ? ' sv-aviso--' + clase : ''), role: clase === 'error' ? 'alert' : 'note' }, texto));
  }

  // El enlace de la barra de direcciones recuerda el documento abierto (sin recargar ni agregar historial).
  function fijarEnlace(codigo) {
    const ruta = { vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos' };
    if (codigo) ruta.doc = codigo;
    try { history.replaceState(history.state, '', buildHash(ruta)); } catch (_) { /* sin historial: el enlace no se actualiza */ }
  }

  function textoFallo(razon, codigo) {
    const d = '«' + codigo + '»';
    switch (razon) {
      case 'no_encontrado': return 'No se encontró ' + d + ' en este proyecto: puede haberse eliminado o cambiado de código. Volvé a la lista y elegí otro documento.';
      case 'proyecto_distinto': return 'El editor clásico tiene abierto otro proyecto, por eso no se abrió ' + d + '. Volvé a la lista o recargá la pantalla.';
      case 'cambios_sin_guardar': return 'El editor tiene cambios sin guardar en otro documento, por eso no se abrió ' + d + '. Guardalos o descartalos en el editor y volvé a tocar Abrir.';
      case 'tarde': return 'El editor clásico tardó demasiado en estar listo y no se abrió ' + d + '. Probá de nuevo en unos segundos.';
      default: return 'No se pudo abrir ' + d + ' en el editor. Probá de nuevo; si sigue igual, usá las acciones del editor clásico.';
    }
  }

  async function mostrarClasica(accion, codigo, tipo) {
    const mio = ++intento;
    vista = 'clasica';
    btnLista.setAttribute('aria-pressed', 'false');
    btnClasica.setAttribute('aria-pressed', 'true');
    zonaLista.hidden = true;
    zonaPersonal.hidden = true;
    zonaClasica.hidden = false;
    ctx.modoClasica(true);
    vaciar(notaAbrir);
    fijarEnlace(codigo || null);
    if (codigo) {
      notaAbrir.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Abriendo «' + codigo + '» en el editor…'));
    }
    await renderSeccionClasica({
      vista: zonaClasica, clasica: ctx.clasica, seccion: 'documentos', titulo: 'Documentos', sinCabecera: true, slotAcciones: acciones,
      acciones: accionesClasicas('documentos', ctx.usuario, SECCIONES.documentos.acciones), principales: SECCIONES.documentos.principales,
      proyectoId: ctx.proyectoId, autoEjecutar: accion || null,
      vigente: ctx.vigente, alFallarProyecto: ctx.alFallarProyecto
    });
    if (!codigo || mio !== intento || !ctx.vigente()) return;
    const r = await abrirDocumento({ code: tipo ? '' : codigo, type: tipo || undefined, projectId: ctx.proyectoId });
    if (mio !== intento || !ctx.vigente()) return;
    vaciar(notaAbrir);
    if (r.ok) return;
    fijarEnlace(null);
    notaAbrir.appendChild(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'alert' },
      textoFallo(r.reason, codigo), ' ',
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => mostrarLista() } }, 'Volver a la lista')));
  }

  function mostrarLista() {
    intento++;
    fijarEnlace(null);
    vista = 'lista';
    btnLista.setAttribute('aria-pressed', 'true');
    btnClasica.setAttribute('aria-pressed', 'false');
    zonaClasica.hidden = true;
    zonaPersonal.hidden = true;
    vaciar(zonaPersonal);
    zonaLista.hidden = false;
    vaciar(notaAbrir);
    ocultarClasica();
    ctx.modoClasica(false);
    pintarAccionesLista();
    if (hayDatos) cargar(true);
  }

  // Vista de solo lectura del personal (registro derivado): dos tablas y, para quien puede, el editor de involucrados.
  function mostrarPersonal() {
    intento++;
    fijarEnlace(null);
    vista = 'personal';
    zonaLista.hidden = true;
    zonaClasica.hidden = true;
    zonaPersonal.hidden = false;
    vaciar(notaAbrir);
    ocultarClasica();
    ctx.modoClasica(false);
    renderPersonal({
      contenedor: zonaPersonal, proyectoId: ctx.proyectoId, puedeEditar: puedeEditarDatos,
      senal: ctx.senal, vigente: () => ctx.vigente() && vista === 'personal', alCerrar: () => mostrarLista()
    });
  }

  // Acciones de la vista Lista (en el encabezado); en la vista Editor clasico las pone renderSeccionClasica en el mismo lugar.
  function pintarAccionesLista() {
    vaciar(acciones);
    if (puedeEscribir) {
      ACCIONES_LISTA.forEach((a) => acciones.appendChild(el('button', {
        type: 'button', class: 'sv-btn ' + (a.primaria ? 'sv-btn--primario' : 'sv-btn--secundario'),
        on: { click: () => mostrarClasica(a.key) }
      }, a.texto)));
    }
    if (puedeClasica) {
      acciones.appendChild(el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => mostrarClasica() } }, 'Más en el editor clásico'));
    }
    acciones.hidden = !acciones.firstChild;
  }
  pintarAccionesLista();

  function resumen() {
    const aprobados = docs.filter((d) => estadoDocumento(d, firmaDisponible).clave === 'aprobado').length;
    const n = docs.length;
    const total = n === 1 ? '1 documento' : n + ' documentos';
    if (!n) contexto.textContent = 'Sin documentos';
    else if (firmaDisponible) contexto.textContent = total + ', ' + aprobados + (aprobados === 1 ? ' aprobado' : ' aprobados');
    else contexto.textContent = total + ', aprobados: sin dato de Omega';
  }

  function filaDe(d) {
    const est = estadoDocumento(d, firmaDisponible);
    const tipo = String(d.doc_type || '').toUpperCase();
    const codigo = d.code || tipo;
    return el('tr', null,
      el('th', { scope: 'row', class: 'sv-celda-codigo' }, el('span', { class: 'sv-codigo sv-fuerte' }, codigo)),
      el('td', null, el('span', { class: 'sv-fuerte' }, tipo), nombreTipo(tipo) ? el('div', { class: 'sv-suave sv-chico' }, nombreTipo(tipo)) : null),
      el('td', { class: 'sv-detalle' }, d.title || '—'),
      el('td', null, pildora(est), est.firmas ? el('div', { class: 'sv-suave sv-chico' }, est.firmas) : null),
      el('td', { class: 'sv-nowrap' }, el('span', { class: 'sv-codigo' }, String(d.rev == null ? '—' : d.rev))),
      el('td', null, el('span', { class: 'sv-nowrap' }, formatearFecha(d.updated_at)), d.updated_by ? el('div', { class: 'sv-suave sv-chico' }, d.updated_by) : null),
      el('td', null, el('button', {
        type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-label': 'Abrir ' + codigo,
        on: { click: () => mostrarClasica(null, d.code || tipo, d.code ? null : tipo) }
      }, 'Abrir')));
  }

  // Entrada final de la lista: el personal se arma solo. No es un documento (no tiene estado de firma, no se envia a Firmas y
  // no cuenta como pendiente), por eso va aparte de la tabla de documentos, siempre al final.
  function entradaPersonal() {
    return el('div', { class: 'sv-panel sv-entrada-personal', 'data-personal': '1' },
      el('div', null,
        el('span', { class: 'sv-fuerte' }, ROTULO_PERSONAL),
        el('div', { class: 'sv-suave sv-chico' }, 'Firmantes e involucrados del proyecto. Se actualiza solo; no se firma.')),
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-label': 'Ver el personal', on: { click: () => mostrarPersonal() } }, 'Ver'));
  }

  function pintar() {
    vaciar(cuerpo);
    vaciar(sinCrear);
    resumen();
    filtros.hidden = !docs.length; // sin documentos no hay nada que filtrar: un solo estado vacio
    if (!docs.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, 'Este proyecto todavía no tiene documentos'),
        el('p', null, 'Importalos o agregalos desde las acciones de arriba, o generalos con el asistente del editor clásico.')));
    } else {
      const q = campo.value.trim().toLowerCase();
      const visibles = ordenarDocumentos(docs).filter((d) => coincide(d, q, estadoSel.value, firmaDisponible));
      if (!visibles.length) {
        cuerpo.appendChild(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Ningún documento coincide con los filtros')));
      } else {
        cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
          el('table', { class: 'sv-tabla sv-tabla--documentos' },
            el('caption', { class: 'sv-solo-lector' }, 'Documentos del proyecto en el orden del Libro de Validación'),
            el('thead', null, el('tr', null,
              ['Código', 'Tipo', 'Título', 'Estado', 'Versión', 'Última modificación', 'Acciones'].map((t) => el('th', { scope: 'col' }, t)))),
            el('tbody', null, visibles.map(filaDe)))));
      }
    }
    if (docs.length) cuerpo.appendChild(entradaPersonal());
    pintarSinCrear(tiposSinCrear(docs));
  }

  // Tipos del ciclo sin documento, agrupados por etapa. Abierta mientras hay pocos documentos creados; plegada si ya hay muchos.
  function pintarSinCrear(faltan) {
    if (!faltan.length) return;
    const total = ORDEN_CICLO.length;
    const creados = total - faltan.length;
    const ayuda = !docs.length
      ? 'Los ' + total + ' tipos del ciclo de validación, en el orden del Libro de validación.'
      : puedeEscribir
        ? 'Se agregan con «Importar docs al proyecto» o «Agregar doc al proyecto», arriba, o con el asistente del editor clásico.'
        : 'Todavía no tienen documento en este proyecto.';
    const grupos = agruparPorEtapa(faltan).map((g) => el('div', { class: 'sv-faltantes__grupo' },
      el('h3', { class: 'sv-faltantes__etapa' }, g.nombre),
      el('ul', { class: 'sv-faltantes__lista' }, g.tipos.map((t) => el('li', { class: 'sv-faltantes__tipo', 'data-tipo': t },
        el('span', { class: 'sv-faltantes__sigla' }, t), el('span', { class: 'sv-faltantes__nombre' }, nombreTipo(t)))))));
    const detalle = el('details', { class: 'sv-faltantes' },
      el('summary', { class: 'sv-faltantes__resumen' },
        el('span', { class: 'sv-faltantes__mostrar' }, 'Mostrar el detalle por etapa'),
        el('span', { class: 'sv-faltantes__ocultar' }, 'Ocultar el detalle')),
      el('div', { class: 'sv-faltantes__cuerpo' }, ...grupos));
    if (sinCrearAbierto === null ? creados < 10 : sinCrearAbierto) detalle.setAttribute('open', '');
    detalle.addEventListener('toggle', () => { sinCrearAbierto = detalle.open; });
    sinCrear.append(
      el('div', { class: 'sv-faltantes__cabecera' },
        el('h2', { class: 'sv-subtitulo', id: 'sv-sin-crear-t' }, 'Todavía sin crear (' + faltan.length + ')'),
        el('span', { class: 'sv-suave sv-faltantes__avance' }, creados + ' de ' + total + ' tipos creados')),
      el('p', { class: 'sv-suave sv-faltantes__ayuda' }, ayuda),
      detalle);
  }

  // silencioso: refresco automatico; si falla no se pisa lo que ya se ve.
  async function cargar(silencioso) {
    if (!silencioso) {
      vaciar(avisos); vaciar(cuerpo); vaciar(sinCrear);
      cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando documentos…'));
    }
    try {
      const datos = await api('/api/projects/' + id + '/documents', { senal: ctx.senal });
      if (!ctx.vigente()) return;
      docs = sinPersonal(datos.documents);   // el registro de personal (PEOPLE) se muestra aparte, al final, y no cuenta
      firmaDisponible = datos.firma_disponible === true;
      sig = datos.docs_sig == null ? null : datos.docs_sig;
      hayDatos = true;
      vaciar(avisos);
      if (!firmaDisponible && docs.length) aviso('Sin conexión con Omega: no se puede afirmar qué documentos están aprobados.', 'atencion');
      pintar();
    } catch (e) {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
      if (silencioso) return;
      vaciar(cuerpo); vaciar(sinCrear); vaciar(avisos);
      contexto.textContent = '';
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar la lista. ' + (e && e.message ? e.message + ' ' : ''),
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(false) } }, 'Reintentar')));
    }
  }

  // Cada 30 s (solo con la lista a la vista y la pestana activa) se pregunta por la huella de los documentos.
  const intervalo = intervaloDeRefresco(location.search, location.hostname);
  let reloj = null;
  async function revisar() {
    reloj = null;
    if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
    if (vista === 'lista' && hayDatos && !document.hidden) {
      try {
        const r = await api('/api/projects/' + id + '/rev', { senal: ctx.senal, limiteMs: 8000 });
        if (ctx.vigente() && r.docs_sig != null && r.docs_sig !== sig) await cargar(true);
      } catch (_) { /* se reintenta en el proximo ciclo */ }
    }
    if (ctx.vigente() && !(ctx.senal && ctx.senal.aborted)) reloj = setTimeout(revisar, intervalo);
  }
  if (ctx.senal) ctx.senal.addEventListener('abort', () => { if (reloj) { clearTimeout(reloj); reloj = null; } }, { once: true });

  campo.addEventListener('input', () => { if (hayDatos) pintar(); });
  estadoSel.addEventListener('change', () => { if (hayDatos) pintar(); });
  await cargar(false);
  if (ctx.vigente()) reloj = setTimeout(revisar, intervalo);
  // Enlace con ?doc=<codigo> (p. ej. al recargar): vuelve directo al editor con ese documento.
  // El enlace puede traer solo el tipo (p. ej. desde «Redactar documentos»): se abre el documento de ese tipo, si hay uno solo.
  if (ctx.vigente() && ctx.doc && puedeClasica) {
    const porCodigo = docs.some((d) => d.code === ctx.doc);
    const delTipo = porCodigo ? [] : docs.filter((d) => String(d.doc_type || '').toUpperCase() === ctx.doc.toUpperCase());
    if (delTipo.length === 1) mostrarClasica(null, delTipo[0].code || ctx.doc.toUpperCase(), delTipo[0].code ? null : ctx.doc.toUpperCase());
    else mostrarClasica(null, ctx.doc);
  }
  return titulo;
}
