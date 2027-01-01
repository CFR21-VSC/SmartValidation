// Pantalla Ficha del sistema (modo lectura): primera vista del proyecto para administrador y analista.
// Todo dato entra como nodo de texto. Los permisos que llegan en la respuesta solo se muestran: el servidor decide.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { alFichaCambiada } from '../legacy-frame.js';
import { abrirDialogo, campoEtiquetado, nuevoId } from '../dialogo.js';
import { formatearFecha } from './proyectos.js';
import {
  ETIQUETAS_AREA, ETIQUETAS_COLUMNA, textoValor, textoOrigen, nombreAutor, tonoOrigen, etiquetaEstado, resumenOrigen, agruparPorArea,
  filasDeLista, textosDeAvisos, AVISO_PROPUESTA, AVISO_CONFLICTO, NOTA_GAMP, TEXTO_MANTENIMIENTO, etiquetaDeConflicto,
  textoDeConflicto, etiquetaFirma, fechaSellado, textoResumenPruebas,
  TIPOS_FUENTE, MOTIVO_MAX, AVISO_REVISION_CAMBIO, AVISO_PROPUESTA_CAMBIO, AVISO_AUDITORIA_PENDIENTE, MENSAJE_MOTIVO,
  modeloDeFicha, copiarModelo, armarCambios, hayCambios, motivoValido, erroresLocales, rebasar, opcionesDe, tipoDeControl,
  resolucionesVigentes, cuerpoDeGuardado, filaVacia, columnasDe, descartarCambioDe
} from '../ficha-logica.js';

const AVISO_CONFLICTO_EDICION = 'Elegí con qué valor quedarte en cada uno. Si no elegís, el dato queda como está y el conflicto sigue.';
const NOTA_CAMBIADA = 'Otra persona cambió este dato mientras editabas. Revisalo antes de guardar.';
const ETIQUETAS_LISTA = { roles_usuarios: 'usuarios por rol', procesos: 'procesos', interfaces: 'interfaces', documentos_cliente: 'documentos del cliente', componentes: 'componentes' };
// Listas con demasiadas columnas para una tabla: cada fila se dibuja como un bloque de campos rotulados (solo CSS,
// con el rotulo en data-rotulo), para que ninguna columna quede fuera de vista.
const LISTAS_EN_BLOQUES = ['componentes'];
const NOTA_CONFLICTO_BLOQUEA = 'Resolvé el conflicto de arriba para poder editar este dato.';
const CLAVE_GAMP = 'identificacion.categoria_gamp';
// Nombres para mostrar de los autores de la ficha que se esta dibujando ({usuario: nombre}); lo informa el servidor.
let autores = {};
// Contexto de edicion mientras se dibuja el modo edicion (null en lectura): { esquema, estado, alCambiar(), conflictos:Set, tocados:Set }.
let ED = null;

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
  if (ED && !ED.conflictos.has('lista:' + nombre)) return editorLista(nombre);
  const t = tablaLectura(ficha, nombre, vacio);
  return ED ? el('div', null, t, el('p', { class: 'sv-ficha-nota' }, NOTA_CONFLICTO_BLOQUEA)) : t;
}

function tablaLectura(ficha, nombre, vacio) {
  const filas = filasDeLista(ficha, nombre);
  if (!filas.length) return sinFilas(vacio);
  const cols = Object.values(ETIQUETAS_COLUMNA[nombre]);
  const enBloques = LISTAS_EN_BLOQUES.includes(nombre);
  const t = tabla([...cols, 'Origen'], filas.map((f) => [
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
  ]), enBloques ? 'sv-ficha-tabla--bloques' : '');
  if (enBloques) {
    const rotulos = [...cols, 'Origen'];
    t.querySelectorAll('tbody tr').forEach((tr) => [...tr.children].forEach((td, i) => td.setAttribute('data-rotulo', rotulos[i])));
  }
  return t;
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
  const filas = grupo.filas.map((f) => (ED && editable(f.clave) ? filaEdicion(f) : fila(f.clave, f.etiqueta, f.valor, f.origen,
    f.clave === CLAVE_GAMP ? el('p', { class: 'sv-ficha-nota' }, NOTA_GAMP) : null)));
  return areaCaja(grupo.area, el('dl', { class: 'sv-ficha-filas' }, filas), extras || null);
}

function areaDocumentos(datos) {
  const docs = Array.isArray(datos.documentos) ? datos.documentos : [];
  const tablaDocs = docs.length
    ? tabla(['Código', 'Documento', 'Versión', 'Estado en Omega', 'Fecha', 'Firmantes'], docs.map((d) => [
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
        estado.propuesta ? el('p', { class: 'sv-ficha-nota' }, 'Se propone pasar a «' + etiquetaEstado(estado.propuesta.valor) + '»: ' + (estado.propuesta.ref || 'según Omega') + '.') : null))),
    el('p', { class: 'sv-ficha-nota' }, TEXTO_MANTENIMIENTO));
}

const editable = (clave) => !!(ED && ED.esquema && ED.esquema.campos && ED.esquema.campos[clave] && ED.esquema.campos[clave].editable !== false);

function versionConflicto(titulo, texto, origen) {
  return el('div', { class: 'sv-ficha-version' },
    el('small', null, titulo),
    el('div', { class: 'sv-ficha-version__valor' }, texto),
    origen ? el('div', { class: 'sv-ficha-origen' }, origen) : null);
}

function botonResolucion(c, decision, texto) {
  const ed = ED;
  const estado = ed && ed.estado;
  const pulsado = () => !!estado && estado.resoluciones[c.clave] === decision;
  const b = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario sv-ficha-resolucion', 'aria-pressed': 'false', 'data-decision': decision });
  b.textContent = texto;
  const pintar = () => { b.setAttribute('aria-pressed', pulsado() ? 'true' : 'false'); b.classList.toggle('sv-btn--primario', pulsado()); };
  b.addEventListener('click', () => {
    if (estado.resoluciones[c.clave] === decision) delete estado.resoluciones[c.clave];
    else {
      estado.resoluciones[c.clave] = decision;
      // el cambio tipeado de este mismo dato no puede viajar junto con la resolucion: se descarta y se avisa aca
      if (descartarCambioDe(estado.editado, estado.original, c.clave)) {
        const li = b.closest('li');
        if (li && !li.querySelector('.sv-ficha-nota--descarte')) {
          li.appendChild(el('p', { class: 'sv-ficha-nota sv-ficha-nota--descarte', role: 'status' }, 'Lo que habías tipeado en este dato se descartó: vale la resolución que elegiste.'));
        }
      }
    }
    const hermanos = b.parentNode ? b.parentNode.querySelectorAll('button') : [];
    hermanos.forEach((h) => h.dispatchEvent(new CustomEvent('refrescar')));
    ed.alCambiar();
  });
  b.addEventListener('refrescar', pintar);
  pintar();
  return b;
}

function bloqueConflictos(conflictos) {
  if (!Array.isArray(conflictos) || !conflictos.length) return null;
  const edicion = !!ED;
  return el('section', { class: 'sv-aviso sv-aviso--atencion sv-ficha-conflictos', 'aria-labelledby': 'sv-ficha-conf' },
    el('h2', { class: 'sv-ficha-conflictos__titulo', id: 'sv-ficha-conf' }, 'Datos con otro valor propuesto'),
    el('p', { class: 'sv-ficha-nota' }, edicion ? AVISO_CONFLICTO_EDICION : AVISO_CONFLICTO),
    el('ul', { class: 'sv-ficha-conflictos__lista' + (edicion ? ' sv-ficha-conflictos__lista--edicion' : '') }, conflictos.map((c) => el('li', { 'data-clave': c.clave },
      el('strong', null, etiquetaDeConflicto(c.clave)),
      edicion
        ? el('div', { class: 'sv-ficha-versiones' },
          versionConflicto('Lo que cargaste', textoDeConflicto(c.clave, c.guardado), null),
          versionConflicto('Lo que propone el sistema, desde ' + textoOrigen(c.origen_propuesto, autores).replace(/^Pendiente$/, 'el sistema'), textoDeConflicto(c.clave, c.propuesto), null),
          el('div', { class: 'sv-ficha-versiones__acciones' },
            botonResolucion(c, 'mantener', 'Quedarme con lo mío'), botonResolucion(c, 'usar_propuesta', 'Usar lo del sistema')))
        : ' — guardado: ' + textoDeConflicto(c.clave, c.guardado) + '; el sistema propone: ' + textoDeConflicto(c.clave, c.propuesto)))));
}

// ---------------------------------------------------------------------------------------------- edicion
function nodoError(clave) {
  return el('div', { class: 'sv-ficha-error', role: 'alert', hidden: true, 'data-error': clave });
}

// Selector de fuente (tipo + referencia) para un dato; `obtener`/`poner` leen y escriben { tipo, ref } en el modelo.
function controlFuente(obtener, poner, etiqueta) {
  const ed = ED;
  const f = obtener() || { tipo: '', ref: '' };
  const tipo = el('select', { class: 'sv-select sv-ficha-fuente__tipo', 'aria-label': 'Tipo de fuente de ' + etiqueta },
    TIPOS_FUENTE.map((t) => el('option', { value: t.valor }, t.etiqueta)));
  tipo.value = f.tipo || '';
  const ref = el('input', { type: 'text', class: 'sv-campo sv-ficha-fuente__ref', maxlength: 200, 'aria-label': 'Referencia de la fuente de ' + etiqueta });
  ref.value = f.ref || '';
  // Para «Documento» y «Prueba» la referencia se elige entre los codigos que ya conoce el sistema (armados con nodos).
  const idLista = nuevoId('sv-ficha-codigos');
  const codigos = el('datalist', { id: idLista });
  const sugerir = () => {
    vaciar(codigos);
    const lista = tipo.value === 'documento' || tipo.value === 'prueba' ? (ed.codigos ? ed.codigos(tipo.value) : []) : [];
    lista.forEach((c) => codigos.appendChild(el('option', { value: c })));
    if (lista.length) ref.setAttribute('list', idLista); else ref.removeAttribute('list');
  };
  const aplicar = () => {
    const t = TIPOS_FUENTE.find((x) => x.valor === tipo.value) || TIPOS_FUENTE[0];
    ref.disabled = !tipo.value;
    ref.placeholder = t.ayuda || '';
    if (!tipo.value) ref.value = '';
    sugerir();
  };
  ref.addEventListener('focus', sugerir);
  const guardar = () => { poner(tipo.value ? { tipo: tipo.value, ref: ref.value } : null); ed.alCambiar(); };
  tipo.addEventListener('change', () => { aplicar(); guardar(); });
  ref.addEventListener('input', guardar);
  aplicar();
  return el('div', { class: 'sv-ficha-fuente' }, el('span', { class: 'sv-ficha-fuente__rotulo' }, 'Fuente'), tipo, ref, codigos);
}

// Control de un valor (campo o celda de tabla). `clave` es 'area.campo' o 'lista.columna'.
function controlValor(clave, valorInicial, alEscribir, etiqueta, idRotulo) {
  const ed = ED;
  const tipo = tipoDeControl(clave, ED.esquema);
  const [a, b] = clave.split('.');
  const spec = (ED.esquema.campos && ED.esquema.campos[clave]) || (ED.esquema.listas && ED.esquema.listas[a] && ED.esquema.listas[a][b]) || {};
  let c;
  if (tipo === 'lista') {
    c = el('select', { class: 'sv-select' }, el('option', { value: '' }, 'Sin dato'),
      opcionesDe(clave, ED.esquema).map((o) => el('option', { value: o.valor }, o.etiqueta)));
  } else if (tipo === 'multilinea') {
    c = el('textarea', { class: 'sv-campo sv-ficha-campo-largo', rows: 3, maxlength: spec.max || null });
  } else if (tipo === 'fecha') {
    c = el('input', { type: 'date', class: 'sv-campo' });
  } else if (tipo === 'entero') {
    c = el('input', { type: 'number', class: 'sv-campo', min: spec.min === undefined ? 0 : spec.min, max: spec.max || null, step: 1, inputmode: 'numeric' });
  } else {
    c = el('input', { type: 'text', class: 'sv-campo', maxlength: spec.max || null });
  }
  c.value = valorInicial === null || valorInicial === undefined ? '' : String(valorInicial);
  if (idRotulo) c.setAttribute('aria-labelledby', idRotulo); else c.setAttribute('aria-label', etiqueta);
  const evento = c.tagName === 'SELECT' ? 'change' : 'input';
  c.addEventListener(evento, () => { alEscribir(c.value); ed.alCambiar(); });
  return c;
}

function filaEdicion(f) {
  const clave = f.clave;
  const est = ED.estado;
  const idRotulo = nuevoId('sv-ficha-rot');
  const bloqueado = ED.conflictos.has(clave);
  const cambiada = ED.tocados.has(clave);
  return el('div', { class: 'sv-ficha-fila sv-ficha-fila--edicion' + (cambiada ? ' sv-ficha-fila--cambiada' : ''), 'data-clave': clave },
    el('dt', { class: 'sv-ficha-fila__rotulo', id: idRotulo }, f.etiqueta),
    el('dd', { class: 'sv-ficha-fila__dato' },
      bloqueado
        ? [el('div', { class: 'sv-ficha-valor' }, textoValor(clave, f.valor)), el('p', { class: 'sv-ficha-nota' }, NOTA_CONFLICTO_BLOQUEA)]
        : [controlValor(clave, est.editado.campos[clave], (v) => { est.editado.campos[clave] = v; }, f.etiqueta, idRotulo),
          controlFuente(() => est.editado.fuentes[clave], (v) => { if (v) est.editado.fuentes[clave] = v; else delete est.editado.fuentes[clave]; }, f.etiqueta)],
      cambiada ? el('p', { class: 'sv-ficha-nota sv-ficha-nota--cambiada' }, NOTA_CAMBIADA) : null,
      nodoError(clave),
      lineaOrigen(f.origen)));
}

function editorLista(nombre) {
  const ed = ED;
  const est = ED.estado;
  const cols = columnasDe(nombre, ED.esquema);
  const rotulos = ETIQUETAS_COLUMNA[nombre] || {};
  const conCodigo = cols.length !== Object.keys(rotulos).length && 'codigo' in rotulos;
  const encabezados = conCodigo ? ['codigo', ...cols] : cols;
  const max = (ED.esquema && ED.esquema.max_filas) || 60;
  const cuerpo = el('tbody');
  const agregar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario' }, 'Agregar fila');
  const filas = () => est.editado.listas[nombre];
  function pintarFilas() {
    const previo = ED;
    ED = ed;                       // los controles se arman con el contexto de edicion aunque se repinte fuera de pintar()
    try { armarFilas(); } finally { ED = previo; }
  }
  function armarFilas() {
    vaciar(cuerpo);
    filas().forEach((fila, i) => {
      const n = i + 1;
      const celdas = cols.map((col) => {
        const control = controlValor(nombre + '.' + col, fila.datos[col], (v) => { fila.datos[col] = v; }, (rotulos[col] || col) + ', fila ' + n);
        if (conCodigo && fila.codigo && col === 'categoria') control.disabled = true;   // la categoria define el codigo
        return el('td', { 'data-rotulo': rotulos[col] || col }, control);
      });
      if (conCodigo) celdas.unshift(el('td', { class: 'sv-ficha-mono', 'data-rotulo': rotulos.codigo }, fila.codigo || 'Se asigna al guardar'));
      cuerpo.appendChild(el('tr', { 'data-fila': i, class: 'sv-ficha-tr-valores' }, celdas));
      // la fuente y «Quitar» van en un segundo renglon de la misma fila, para que ninguna columna quede fuera de vista
      cuerpo.appendChild(el('tr', { 'data-fila-extra': i, class: 'sv-ficha-tr-extra' }, el('td', { colspan: encabezados.length },
        el('div', { class: 'sv-ficha-fila-extra' },
          controlFuente(() => fila.fuente, (v) => { fila.fuente = v || undefined; }, (ETIQUETAS_LISTA[nombre] || 'fila') + ', fila ' + n),
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': 'Quitar la fila ' + n + ' de ' + (ETIQUETAS_LISTA[nombre] || 'la lista'),
            on: { click: () => { filas().splice(i, 1); pintarFilas(); ed.alCambiar(); } } }, 'Quitar')))));
    });
    if (!filas().length) cuerpo.appendChild(el('tr', null, el('td', { colspan: encabezados.length, class: 'sv-ficha-vacio' }, 'Sin filas. Agregá una con el botón de abajo.')));
    agregar.disabled = filas().length >= max;
  }
  agregar.addEventListener('click', () => { filas().push(filaVacia(nombre, ed.esquema)); pintarFilas(); ed.alCambiar();
    const ult = cuerpo.querySelector('tr:last-child input, tr:last-child select'); if (ult) ult.focus(); });
  pintarFilas();
  return el('div', { class: 'sv-ficha-lista' + (ED.tocados.has('lista:' + nombre) ? ' sv-ficha-fila--cambiada' : ''), 'data-lista': nombre },
    el('div', { class: 'sv-ficha-tabla-caja' }, el('table', { class: 'sv-ficha-tabla sv-ficha-tabla--edicion' + (LISTAS_EN_BLOQUES.includes(nombre) ? ' sv-ficha-tabla--bloques' : '') },
      el('thead', null, el('tr', null, encabezados.map((c) => el('th', { scope: 'col' }, rotulos[c] || c)))), cuerpo)),
    el('div', { class: 'sv-ficha-lista__acciones' }, agregar,
      el('span', { class: 'sv-ficha-nota' }, 'Quitar una fila la deja afuera de la versión nueva; las versiones anteriores la conservan.')),
    ED.tocados.has('lista:' + nombre) ? el('p', { class: 'sv-ficha-nota sv-ficha-nota--cambiada' }, NOTA_CAMBIADA) : null,
    nodoError('lista:' + nombre));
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
  const acciones = el('div', { class: 'sv-cabecera__acciones sv-ficha-acciones' });
  const cuerpo = el('div', { class: 'sv-ficha' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || '')),
      acciones),
    cuerpo);

  // Estado de la pantalla. Nada de esto se guarda fuera de la memoria de la pagina.
  const S = { datos: null, revisiones: [], errorHistorial: false, modo: 'lectura', original: null, editado: null, resoluciones: {}, tocados: new Set(), notas: [], motivos: { guardar: '', confirmar: '' } };
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  let cargando = false;
  let pendiente = false; // lo pone solo el aviso de la clasica si llega con una carga en curso
  let barra = null;

  async function traer() {
    const datos = await api(base, { senal: ctx.senal });
    let revisiones = [];
    let errorHistorial = false;
    let nombres = datos.autores && typeof datos.autores === 'object' ? datos.autores : {};
    if (datos.rev > 0) {
      try {
        const h = await api(base + '/revisiones', { senal: ctx.senal });
        revisiones = h.revisiones || [];
        nombres = { ...nombres, ...(h.autores && typeof h.autores === 'object' ? h.autores : {}) };
      } catch (_) { errorHistorial = true; }
    }
    if (!vivo()) return false;
    S.datos = datos; S.revisiones = revisiones; S.errorHistorial = errorHistorial; autores = nombres;
    return true;
  }

  async function cargar(opciones) {
    if (cargando) { if (opciones && opciones.encolar) pendiente = true; return; }
    cargando = true;
    try {
      vaciar(cuerpo);
      cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando la ficha…'));
      let listo;
      try { listo = await traer(); } catch (e) {
        if (!vivo()) return;
        vaciar(cuerpo);
        cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
          'No se pudo cargar la ficha. Probá de nuevo en un momento. ',
          el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Reintentar')));
        pintarAcciones();
        return;
      }
      if (!listo) return;
      S.modo = 'lectura'; S.original = null; S.editado = null; S.resoluciones = {}; S.tocados = new Set();
      pintar();
    } finally {
      cargando = false;
      if (pendiente && vivo()) { pendiente = false; cargar(); }
    }
  }

  const puedeEditar = () => !!(S.datos && S.datos.permisos && S.datos.permisos.editar && S.datos.esquema);
  const puedeConfirmar = () => !!(S.datos && S.datos.estado && S.datos.estado.propuesta && S.datos.permisos && S.datos.permisos.confirmar_estado && S.datos.estado.puede_confirmar);

  function pintarAcciones() {
    vaciar(acciones);
    if (S.modo === 'edicion') return;
    if (puedeEditar()) acciones.appendChild(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: () => entrarEdicion() } }, 'Editar'));
    if (puedeConfirmar()) acciones.appendChild(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => dialogoConfirmar() } }, 'Confirmar estado vigente'));
    acciones.appendChild(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => { S.notas = []; cargar(); } } }, 'Actualizar'));
  }

  function notasNodos() {
    return S.notas.length ? el('div', { class: 'sv-avisos sv-ficha-notas' }, S.notas.map((n) => el('div', { class: 'sv-aviso' + (n.tono ? ' sv-aviso--' + n.tono : ''), role: n.tono === 'error' ? 'alert' : 'status' }, n.texto))) : null;
  }

  // Codigos que una fuente puede citar: los mismos que verifica el servidor (documentos del proyecto, documentos del
  // cliente de la ficha en edicion y casos de prueba del proyecto).
  function codigosConocidos(tipo) {
    const d = S.datos || {};
    const TOPE = 2000;
    const unicos = (xs) => [...new Set(xs.filter((x) => typeof x === 'string' && x.trim()).map((x) => x.trim()))].slice(0, TOPE);
    if (tipo === 'prueba') return unicos(Array.isArray(d.casos_prueba) ? d.casos_prueba : []);
    const cliente = S.editado && S.editado.listas && Array.isArray(S.editado.listas.documentos_cliente)
      ? S.editado.listas.documentos_cliente.map((f) => f && f.datos && f.datos.codigo) : [];
    return unicos([...(Array.isArray(d.documentos) ? d.documentos.map((x) => x && x.codigo) : []), ...cliente]);
  }

  function pintar() {
    const datos = S.datos;
    const edicion = S.modo === 'edicion';
    ED = edicion ? {
      esquema: datos.esquema, estado: S, alCambiar: refrescarBarra, codigos: codigosConocidos,
      conflictos: new Set((datos.conflictos || []).map((c) => c.clave)), tocados: S.tocados
    } : null;
    try {
      vaciar(cuerpo);
      barra = null;
      pintarAcciones();
      if (edicion) { barra = barraEdicion(); cuerpo.appendChild(barra.nodo); }
      const notas = notasNodos();
      if (notas) cuerpo.appendChild(notas);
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
        else if (area === 'componentes') hoja.appendChild(areaCaja('componentes', tablaDeLista(datos.ficha, 'componentes', 'Todavía no se cargó ningún componente.')));
        else if (area === 'documentos') hoja.appendChild(areaDocumentos(datos));
        else if (area === 'mantenimiento') hoja.appendChild(areaMantenimiento(datos));
        else if (area === 'responsables' && porArea(area)) {
          hoja.appendChild(areaCampos(porArea(area), [
            el('h3', { class: 'sv-ficha-subtitulo' }, 'Usuarios por rol'),
            tablaDeLista(datos.ficha, 'roles_usuarios', 'Todavía no hay roles de usuarios cargados.')]));
        } else if (porArea(area)) hoja.appendChild(areaCampos(porArea(area)));
      }
      cuerpo.appendChild(hoja);
      cuerpo.appendChild(historial(S.revisiones, S.errorHistorial));
    } finally { ED = null; }
    if (edicion) refrescarBarra();
  }

  // ---- barra de edicion ----
  function cambiosActuales() {
    return armarCambios(S.original, S.editado, S.datos.esquema);
  }
  function resolucionesActuales() {
    return resolucionesVigentes(S.resoluciones, S.datos.conflictos);
  }
  function barraEdicion() {
    const texto = el('span', { class: 'sv-ficha-edicion__texto', 'aria-live': 'polite' });
    const guardar = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: () => guardarCambios() } }, 'Guardar cambios');
    const cancelar = el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => cancelarEdicion() } }, 'Cancelar');
    const nodo = el('div', { class: 'sv-ficha-edicion', role: 'group', 'aria-label': 'Edición de la ficha' },
      el('strong', { class: 'sv-ficha-edicion__titulo' }, 'Editando la ficha'), texto, el('div', { class: 'sv-ficha-edicion__botones' }, cancelar, guardar));
    return { nodo, texto, guardar };
  }
  function refrescarBarra() {
    if (!barra || !S.editado) return;
    const c = cambiosActuales();
    const n = Object.keys(c.campos).length + Object.keys(c.listas).length;
    const r = Object.keys(resolucionesActuales()).length;
    const partes = [];
    if (n) partes.push(n === 1 ? '1 dato con cambios' : n + ' datos con cambios');
    if (r) partes.push(r === 1 ? '1 conflicto resuelto' : r + ' conflictos resueltos');
    barra.texto.textContent = partes.length ? partes.join(' · ') + ', sin guardar.' : 'Todavía no hay cambios.';
    barra.guardar.disabled = !(n || r);
  }

  function entrarEdicion() {
    if (!puedeEditar()) return;
    S.original = modeloDeFicha(S.datos.ficha, S.datos.esquema);
    S.editado = copiarModelo(S.original);
    S.resoluciones = {}; S.tocados = new Set(); S.notas = []; S.modo = 'edicion';
    pintar();
    titulo.focus();
  }

  function salirEdicion() {
    S.motivos = { guardar: '', confirmar: '' };
    S.modo = 'lectura'; S.original = null; S.editado = null; S.resoluciones = {}; S.tocados = new Set();
  }

  function cancelarEdicion() {
    const c = cambiosActuales();
    if (!hayCambios(c) && !Object.keys(resolucionesActuales()).length) { salirEdicion(); pintar(); titulo.focus(); return; }
    abrirDialogo(ctx.vista, {
      titulo: 'Descartar los cambios', intro: 'Hay cambios sin guardar. Si seguís, se pierden.', campos: [], textoOk: 'Descartar', peligro: true, textoCancelar: 'Seguir editando',
      alEnviar: async () => { salirEdicion(); pintar(); titulo.focus(); }
    });
  }

  // ---- errores del servidor ----
  function limpiarErrores() {
    cuerpo.querySelectorAll('.sv-ficha-error').forEach((n) => { n.hidden = true; n.textContent = ''; });
  }
  function marcarError(campo, texto) {
    const n = typeof campo === 'string' ? cuerpo.querySelector('.sv-ficha-error[data-error="' + campo.replace(/["\\]/g, '') + '"]') : null;
    if (!n) return false;
    n.textContent = texto; n.hidden = false;
    return true;
  }
  function nota(tono, texto) {
    S.notas = [{ tono, texto }];
    const previa = cuerpo.querySelector('.sv-ficha-notas');
    const nueva = notasNodos();
    if (previa && nueva) previa.replaceWith(nueva);
    else if (previa) previa.remove();
    else if (nueva) cuerpo.insertBefore(nueva, cuerpo.children[S.modo === 'edicion' ? 1 : 0] || null);
  }

  // Tras un 409 por otra version o por otra propuesta: se recarga y se conserva lo tecleado.
  async function recargarYRebasar(razon) {
    const previo = { editado: S.editado, original: S.original, resoluciones: S.resoluciones };
    if (!(await traer())) return;
    if (previo.editado) {
      const nuevoModelo = modeloDeFicha(S.datos.ficha, S.datos.esquema);
      const rb = rebasar(previo.editado, previo.original, nuevoModelo, S.datos.esquema);
      S.original = nuevoModelo; S.editado = rb.editado; S.tocados = new Set(rb.tocadosPorOtro);
      S.resoluciones = resolucionesVigentes(previo.resoluciones, S.datos.conflictos);
      S.modo = 'edicion';
    }
    S.notas = [{ tono: 'atencion', texto: razon === 'propuesta' ? AVISO_PROPUESTA_CAMBIO : (previo.editado ? AVISO_REVISION_CAMBIO : 'Alguien guardó la ficha mientras tanto. Ya está actualizada: revisá y volvé a intentar.') }];
    pintar();
  }

  // Devuelve el texto a mostrar dentro del dialogo (si se queda abierto) o null si el dialogo puede cerrarse.
  async function resolverError(e) {
    const d = (e && e.datos) || {};
    if (e && e.estado === 409 && d.reason === 'revision_cambio') { await recargarYRebasar('revision'); return null; }
    if (e && e.estado === 409 && d.reason === 'propuesta_cambio') { await recargarYRebasar('propuesta'); return null; }
    if (e && e.estado === 409 && d.reason === 'ya_vigente') { await traer(); salirEdicion(); S.notas = [{ tono: 'atencion', texto: e.message }]; pintar(); return null; }
    if (e && e.estado === 400 && d.campo && d.campo !== 'motivo' && marcarError(d.campo, e.message)) {
      nota('error', 'Revisá los datos marcados: ' + e.message);
      return null;
    }
    return (e && e.message) || 'No se pudo guardar la ficha.';
  }

  async function enviar(cuerpoPedido, textoExito) {
    const r = await api(base, { metodo: 'POST', cuerpo: cuerpoPedido, limiteMs: 30000 });
    salirEdicion();
    let recargada;
    try { recargada = await traer(); } catch (_) {
      // el cambio ya esta guardado: no queda nada para reenviar; se avisa y se ofrece Actualizar
      S.notas = [{ tono: 'atencion', texto: 'El cambio quedó guardado, pero no se pudo recargar la pantalla. Tocá «Actualizar» para ver la ficha al día.' }];
      if (r && r.auditoria_pendiente === true) S.notas.push({ tono: 'atencion', texto: AVISO_AUDITORIA_PENDIENTE });
      pintar();
      return;
    }
    if (!recargada) return;
    S.notas = [{ tono: '', texto: textoExito + (S.datos.rev ? ' Versión ' + S.datos.rev + '.' : '') }];
    if (r && r.auditoria_pendiente === true) S.notas.push({ tono: 'atencion', texto: AVISO_AUDITORIA_PENDIENTE });
    pintar();
    titulo.focus();
  }

  // El motivo tipeado vive solo en memoria (S.motivos, uno por dialogo): sobrevive a un 409 con rebase y se limpia al guardar o salir.
  function campoMotivo(clave) {
    const area = el('textarea', { class: 'sv-campo', rows: 4, maxlength: MOTIVO_MAX + 100, 'aria-required': 'true', name: 'motivo', autocomplete: 'off' });
    area.value = S.motivos[clave];
    area.addEventListener('input', () => { S.motivos[clave] = area.value; });
    return { area, nodo: campoEtiquetado('Motivo del cambio', area, 'Entre 10 y ' + MOTIVO_MAX + ' caracteres. Queda en el historial de la ficha.') };
  }

  async function guardarCambios() {
    limpiarErrores();
    const locales = erroresLocales(S.editado);
    const claves = Object.keys(locales);
    if (claves.length) {
      claves.forEach((k) => marcarError(k, locales[k]));
      nota('error', 'Revisá los datos marcados.');
      return;
    }
    const resoluciones = resolucionesActuales();
    Object.keys(resoluciones).forEach((k) => descartarCambioDe(S.editado, S.original, k));   // nunca cambiar y resolver la misma clave
    const cambios = cambiosActuales();
    if (!hayCambios(cambios) && !Object.keys(resoluciones).length) { nota('atencion', 'No hay cambios para guardar.'); return; }
    const armar = (motivo) => cuerpoDeGuardado({ rev: S.datos.rev, motivo, cambios, resoluciones, propuestaHash: S.datos.propuesta_hash });
    if (S.datos.rev === 0) {
      barra.guardar.disabled = true;
      try { await enviar(armar(null), 'Cambios guardados.'); } catch (e) {
        try {
          const texto = await resolverError(e);
          if (texto && vivo()) nota('error', texto);
        } catch (_) {
          if (vivo()) nota('error', 'No se pudo guardar la ficha. Tocá «Actualizar» e intentá de nuevo.');
        }
      } finally {
        if (vivo()) refrescarBarra();
      }
      return;
    }
    const { area, nodo } = campoMotivo('guardar');
    abrirDialogo(ctx.vista, {
      titulo: 'Guardar cambios', intro: 'Contá brevemente por qué se hace este cambio. Queda en el historial de la ficha.', campos: [nodo], textoOk: 'Guardar', primerCampo: area,
      validar: () => (motivoValido(area.value) ? null : MENSAJE_MOTIVO),
      alEnviar: async () => {
        try { await enviar(armar(area.value), 'Cambios guardados.'); } catch (e) {
          const texto = await resolverError(e);
          if (texto) throw new Error(texto);
        }
      }
    });
  }

  function dialogoConfirmar() {
    const { area, nodo } = campoMotivo('confirmar');
    abrirDialogo(ctx.vista, {
      titulo: 'Confirmar estado vigente', intro: 'Omega informa que el informe de cierre está sellado. ¿Confirmás que el sistema queda vigente?',
      campos: [nodo], textoOk: 'Confirmar', primerCampo: area,
      validar: () => (motivoValido(area.value) ? null : MENSAJE_MOTIVO),
      alEnviar: async () => {
        const pedido = cuerpoDeGuardado({ rev: S.datos.rev, motivo: area.value, cambios: { campos: {}, listas: {} }, resoluciones: {}, propuestaHash: S.datos.propuesta_hash });
        pedido.confirmar_estado = 'vigente';
        try { await enviar(pedido, 'Estado confirmado: vigente.'); } catch (e) {
          const texto = await resolverError(e);
          if (texto) throw new Error(texto);
        }
      }
    });
  }

  // La clasica avisa (solo con el id del proyecto) que la ficha cambio, por ejemplo al dar de alta un manual desde el panel de agentes.
  const AVISO_CAMBIO = 'La ficha cambió desde el panel de agentes.';
  const AVISO_CAMBIO_EDICION = AVISO_CAMBIO + ' Al guardar vas a ver qué cambió.';
  const quitarAviso = alFichaCambiada((pid) => {
    if (pid !== ctx.proyectoId || !vivo()) return;
    if (S.modo === 'edicion') {
      // Sin recargar: lo tecleado se conserva y el guardado ya detecta el cambio con la version.
      if (S.notas.some((n) => n.texto === AVISO_CAMBIO_EDICION)) return;
      S.notas.push({ tono: 'atencion', texto: AVISO_CAMBIO_EDICION });
      const previa = cuerpo.querySelector('.sv-ficha-notas');
      const nueva = notasNodos();
      if (previa && nueva) previa.replaceWith(nueva);
      else if (nueva) cuerpo.insertBefore(nueva, cuerpo.children[1] || null);
      return;
    }
    S.notas = [{ texto: AVISO_CAMBIO, tono: '' }];
    cargar({ encolar: true });
  });
  if (!ctx.senal || ctx.senal.aborted) quitarAviso(); else ctx.senal.addEventListener('abort', quitarAviso, { once: true });

  await cargar();
  return titulo;
}
