// Pantalla Ficha del sistema (modo lectura): primera vista del proyecto para administrador y analista.
// Todo dato entra como nodo de texto. Los permisos que llegan en la respuesta solo se muestran: el servidor decide.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { formatearFecha } from './proyectos.js';
import {
  ETIQUETAS_AREA, ETIQUETAS_COLUMNA, textoValor, textoOrigen, nombreAutor, tonoOrigen, etiquetaEstado, resumenOrigen, agruparPorArea,
  filasDeLista, textosDeAvisos, AVISO_PROPUESTA, AVISO_CONFLICTO, NOTA_GAMP, TEXTO_MANTENIMIENTO, etiquetaDeConflicto,
  textoDeConflicto, etiquetaFirma, fechaSellado, textoResumenPruebas
} from '../ficha-logica.js';

const CLAVE_GAMP = 'identificacion.categoria_gamp';
// Nombres para mostrar de los autores de la ficha que se esta dibujando ({usuario: nombre}); lo informa el servidor.
let autores = {};

function tituloArea(area) {
  const m = /^(\d+)\s+(.*)$/.exec(ETIQUETAS_AREA[area] || '');
  return el('h2', { class: 'sv-ficha-area__barra' },
    m ? el('span', { class: 'sv-ficha-area__numero' }, m[1]) : null, m ? ' ' + m[2] : ETIQUETAS_AREA[area] || '');
}

function areaCaja(area, ...hijos) {
  return el('section', { class: 'sv-ficha-area', 'data-area': area }, tituloArea(area), el('div', { class: 'sv-ficha-area__cuerpo' }, hijos));
}

function lineaOrigen(origen) {
  return el('div', { class: 'sv-ficha-origen sv-ficha-origen--' + tonoOrigen(origen) },
    el('span', { 'aria-hidden': 'true' }, '↳ '), textoOrigen(origen, autores));
}

function fila(clave, etiqueta, valor, origen, extra) {
  const pendiente = valor === null || valor === undefined || valor === '';
  return el('div', { class: 'sv-ficha-fila', 'data-clave': clave },
    el('dt', { class: 'sv-ficha-fila__rotulo' }, etiqueta),
    el('dd', { class: 'sv-ficha-fila__dato' },
      el('div', { class: 'sv-ficha-valor' + (pendiente ? ' sv-ficha-valor--pendiente' : '') }, textoValor(clave, valor)),
      lineaOrigen(origen), extra || null));
}

function tabla(columnas, filas, clase) {
  return el('div', { class: 'sv-ficha-tabla-caja' },
    el('table', { class: 'sv-ficha-tabla' + (clase ? ' ' + clase : '') },
      el('thead', null, el('tr', null, columnas.map((c) => el('th', { scope: 'col' }, c)))),
      el('tbody', null, filas.map((celdas) => el('tr', null, celdas.map((c) => c instanceof Node ? c : el('td', null, c)))))));
}

function celdaOrigen(origen) {
  return el('td', { class: 'sv-ficha-celda-origen sv-ficha-origen--' + tonoOrigen(origen) }, textoOrigen(origen, autores));
}

function sinFilas(texto) {
  return el('p', { class: 'sv-ficha-vacio' }, texto);
}

function tablaDeLista(ficha, nombre, vacio) {
  const filas = filasDeLista(ficha, nombre);
  if (!filas.length) return sinFilas(vacio);
  const cols = Object.values(ETIQUETAS_COLUMNA[nombre]);
  return tabla([...cols, 'Origen'], filas.map((f) => [
    ...f.celdas.map((c) => {
      const pendiente = c.texto === 'Pendiente';
      if (nombre === 'interfaces' && c.clave === 'situacion') {
        const valor = f.datos.situacion;
        return el('td', null, el('span', { class: 'sv-ficha-estado sv-ficha-estado--' + (valor === 'validada' || valor === 'sin_validar' ? valor : 'sin_definir') }, c.texto));
      }
      const clases = [pendiente ? 'sv-ficha-valor--pendiente' : '', c.clave === 'fecha' ? 'sv-ficha-mono' : ''].filter(Boolean).join(' ');
      return el('td', clases ? { class: clases } : null, c.texto);
    }),
    celdaOrigen(f.origen)
  ]));
}

function encabezado(datos, ctx) {
  const areas = (datos.ficha && datos.ficha.areas) || {};
  const val = (a, k) => (areas[a] && areas[a][k] && areas[a][k].valor) || null;
  const p = ctx.proyecto || {};
  const codigo = val('identificacion', 'codigo_sistema') || p.code || p.system_name || null;
  const nombre = val('identificacion', 'nombre_sistema') || p.system_name || p.name || 'Sistema sin nombre';
  const funcion = val('identificacion', 'funcion_gxp');
  const lugar = [val('identificacion', 'cliente'), val('instalacion', 'planta')].filter(Boolean).join(' · ');
  const estado = datos.estado || {};
  const origenEstado = areas.mantenimiento && areas.mantenimiento.estado_validado ? areas.mantenimiento.estado_validado.origen : null;
  const version = datos.es_propuesta ? 'sin guardar' : 'versión ' + datos.rev + ' de la ficha';
  return el('div', { class: 'sv-ficha-id' },
    el('div', { class: 'sv-ficha-id__texto' },
      el('div', { class: 'sv-ficha-codigo' }, (codigo ? 'FS-' + codigo : 'FS') + ' · ' + version),
      el('p', { class: 'sv-ficha-nombre' }, nombre),
      funcion ? el('p', { class: 'sv-ficha-sub' }, funcion) : null,
      lugar ? el('p', { class: 'sv-ficha-sub' }, lugar) : null),
    el('div', { class: 'sv-ficha-sello sv-ficha-sello--' + (estado.valor || 'sin_dato') },
      el('div', { class: 'sv-ficha-sello__interior' },
        el('small', null, 'Estado validado'),
        el('b', null, etiquetaEstado(estado.valor).toUpperCase()),
        el('span', null, estado.propuesta ? 'Se propone: ' + etiquetaEstado(estado.propuesta.valor) : textoOrigen(origenEstado, autores)))));
}

function tira(datos) {
  const ind = datos.indicadores || {};
  const dato = (d) => (d && d.valor !== undefined ? d.valor : null);
  const celda = (rotulo, valor, sub, mono, pendiente, ayuda) => el('div', { class: 'sv-ficha-tira__celda', title: ayuda || null },
    el('small', null, rotulo),
    el('b', { class: (mono ? 'sv-ficha-mono' : '') + (pendiente ? ' sv-ficha-valor--pendiente' : '') }, valor),
    el('span', null, sub));
  const gamp = ind.categoria_gamp, crit = ind.criticidad_gxp, ver = ind.version_validada, prox = ind.proxima_revision;
  const o = ind.origen || {};
  return el('div', { class: 'sv-ficha-tira', role: 'group', 'aria-label': 'Indicadores de la ficha' },
    celda('Categoría GAMP', textoValor(CLAVE_GAMP, dato(gamp)), 'Se cambia desde el panel de agentes', false, dato(gamp) === null),
    celda('Criticidad GxP', textoValor('identificacion.criticidad_gxp', dato(crit)), textoOrigen(crit && crit.origen, autores), false, dato(crit) === null),
    celda('Versión validada', textoValor('identificacion.version_sistema', dato(ver)), textoOrigen(ver && ver.origen, autores), true, dato(ver) === null),
    celda('Próxima revisión', textoValor('', dato(prox)), 'Se define en la etapa de mantenimiento', true, dato(prox) === null),
    celda('Origen comprobado', (Number.isFinite(o.con_fuente) ? o.con_fuente : 0) + ' / ' + (Number.isFinite(o.total) ? o.total : 0),
      'datos con fuente', true, false, resumenOrigen(ind)));
}

function areaCampos(grupo, extras) {
  const filas = grupo.filas.map((f) => fila(f.clave, f.etiqueta, f.valor, f.origen,
    f.clave === CLAVE_GAMP ? el('p', { class: 'sv-ficha-nota' }, NOTA_GAMP) : null));
  return areaCaja(grupo.area, el('dl', { class: 'sv-ficha-filas' }, filas), extras || null);
}

function areaDocumentos(datos) {
  const docs = Array.isArray(datos.documentos) ? datos.documentos : [];
  const tablaDocs = docs.length
    ? tabla(['Código', 'Documento', 'Versión', 'Estado en Firmas', 'Fecha', 'Firmantes'], docs.map((d) => [
      el('td', { class: 'sv-ficha-mono' }, d.codigo || '—'),
      el('td', null, [d.tipo, d.titulo].filter(Boolean).join(' · ') || '—'),
      el('td', { class: 'sv-ficha-mono' }, d.version === null || d.version === undefined ? '—' : String(d.version)),
      el('td', null, etiquetaFirma(d.estado_firma)),
      el('td', { class: 'sv-ficha-mono' }, fechaSellado(d.fecha_sellado)),
      el('td', null, (Array.isArray(d.firmantes) && d.firmantes.length)
        ? d.firmantes.map((f) => f.nombre + (f.rol ? ' (' + f.rol + ')' : '')).join(', ') : '—')
    ]))
    : sinFilas('Todavía no hay documentos del sistema en este proyecto.');
  return areaCaja('documentos',
    el('h3', { class: 'sv-ficha-subtitulo' }, 'Documentos del proyecto'), tablaDocs,
    el('h3', { class: 'sv-ficha-subtitulo' }, 'Documentos del cliente'),
    tablaDeLista(datos.ficha, 'documentos_cliente', 'Todavía no se cargó ningún documento del cliente.'),
    el('h3', { class: 'sv-ficha-subtitulo' }, 'Pruebas del proyecto'),
    el('p', { class: 'sv-ficha-resumen-pruebas' }, textoResumenPruebas(datos.resumen_pruebas)));
}

function areaMantenimiento(datos) {
  const estado = datos.estado || {};
  const dato = datos.ficha && datos.ficha.areas && datos.ficha.areas.mantenimiento && datos.ficha.areas.mantenimiento.estado_validado;
  return areaCaja('mantenimiento',
    el('dl', { class: 'sv-ficha-filas' }, el('div', { class: 'sv-ficha-fila', 'data-clave': 'mantenimiento.estado_validado' },
      el('dt', { class: 'sv-ficha-fila__rotulo' }, 'Estado validado'),
      el('dd', { class: 'sv-ficha-fila__dato' },
        el('div', { class: 'sv-ficha-valor' }, etiquetaEstado(estado.valor)),
        lineaOrigen(dato ? dato.origen : null),
        estado.propuesta ? el('p', { class: 'sv-ficha-nota' }, 'Se propone pasar a «' + etiquetaEstado(estado.propuesta.valor) + '»: ' + (estado.propuesta.ref || 'según Firmas') + '.') : null))),
    el('p', { class: 'sv-ficha-nota' }, TEXTO_MANTENIMIENTO));
}

function bloqueConflictos(conflictos) {
  if (!Array.isArray(conflictos) || !conflictos.length) return null;
  return el('section', { class: 'sv-aviso sv-aviso--atencion sv-ficha-conflictos', 'aria-labelledby': 'sv-ficha-conf' },
    el('h2', { class: 'sv-ficha-conflictos__titulo', id: 'sv-ficha-conf' }, 'Datos con otro valor propuesto'),
    el('p', { class: 'sv-ficha-nota' }, AVISO_CONFLICTO),
    el('ul', { class: 'sv-ficha-conflictos__lista' }, conflictos.map((c) => el('li', { 'data-clave': c.clave },
      el('strong', null, etiquetaDeConflicto(c.clave)),
      ' — guardado: ' + textoDeConflicto(c.clave, c.guardado) + '; el sistema propone: ' + textoDeConflicto(c.clave, c.propuesto)))));
}

function historial(revisiones, error) {
  let cuerpo;
  if (error) cuerpo = sinFilas('No se pudo cargar el historial.');
  else if (!revisiones.length) cuerpo = sinFilas('Todavía no hay versiones guardadas de esta ficha.');
  else cuerpo = tabla(['Versión', 'Fecha', 'Autor', 'Motivo', 'Datos cambiados'], revisiones.map((r) => [
    el('td', { class: 'sv-ficha-mono' }, String(r.rev)),
    el('td', { class: 'sv-ficha-mono' }, formatearFecha(r.creado_en)),
    el('td', null, nombreAutor(r.autor, autores) || 'Administración'),
    el('td', null, r.motivo || '—'),
    el('td', { class: 'sv-ficha-mono' }, String(Array.isArray(r.campos_cambiados) ? r.campos_cambiados.length : 0))
  ]), 'sv-ficha-tabla--historial');
  return el('details', { class: 'sv-ficha-historial' }, el('summary', null, 'Historial de esta ficha'), cuerpo);
}

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderFicha(ctx) {
  const base = '/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/ficha';
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Ficha del sistema');
  const actualizar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Actualizar');
  const cuerpo = el('div', { class: 'sv-ficha' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || '')),
      actualizar),
    cuerpo);

  let cargando = false;
  async function cargar() {
    if (cargando) return;
    cargando = true;
    try { await cargarFicha(); } finally { cargando = false; }
  }

  async function cargarFicha() {
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando la ficha…'));
    let datos;
    try {
      datos = await api(base, { senal: ctx.senal });
    } catch (e) {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
      vaciar(cuerpo);
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar la ficha. Probá de nuevo en un momento. ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Reintentar')));
      return;
    }
    autores = datos.autores && typeof datos.autores === 'object' ? datos.autores : {};
    let revisiones = [];
    let errorHistorial = false;
    if (datos.rev > 0) {
      try {
        const h = await api(base + '/revisiones', { senal: ctx.senal });
        revisiones = h.revisiones || [];
        autores = { ...autores, ...(h.autores && typeof h.autores === 'object' ? h.autores : {}) };
      } catch (_) { errorHistorial = true; }
    }
    if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
    vaciar(cuerpo);

    const avisos = [];
    if (datos.es_propuesta) avisos.push(AVISO_PROPUESTA);
    textosDeAvisos(datos.avisos).forEach((t) => avisos.push(t));
    if (avisos.length) {
      cuerpo.appendChild(el('div', { class: 'sv-avisos' }, avisos.map((t) => el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, t))));
    }
    const conflictos = bloqueConflictos(datos.conflictos);
    if (conflictos) cuerpo.appendChild(conflictos);

    const grupos = agruparPorArea(datos.ficha);
    const hoja = el('div', { class: 'sv-ficha-hoja' }, encabezado(datos, ctx), tira(datos));
    const porArea = (a) => grupos.find((g) => g.area === a);
    for (const area of Object.keys(ETIQUETAS_AREA)) {
      if (area === 'procesos') hoja.appendChild(areaCaja('procesos', tablaDeLista(datos.ficha, 'procesos', 'Todavía no se cargó ningún proceso.')));
      else if (area === 'interfaces') hoja.appendChild(areaCaja('interfaces', tablaDeLista(datos.ficha, 'interfaces', 'Todavía no se cargó ninguna interfaz.')));
      else if (area === 'documentos') hoja.appendChild(areaDocumentos(datos));
      else if (area === 'mantenimiento') hoja.appendChild(areaMantenimiento(datos));
      else if (area === 'responsables' && porArea(area)) {
        hoja.appendChild(areaCampos(porArea(area), [
          el('h3', { class: 'sv-ficha-subtitulo' }, 'Usuarios por rol'),
          tablaDeLista(datos.ficha, 'roles_usuarios', 'Todavía no hay roles de usuarios cargados.')]));
      } else if (porArea(area)) hoja.appendChild(areaCampos(porArea(area)));
    }
    cuerpo.appendChild(hoja);
    cuerpo.appendChild(historial(revisiones, errorHistorial));
  }

  await cargar();
  return titulo;
}
