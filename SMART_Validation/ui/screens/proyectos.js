// Pantalla Proyectos: tabla con filtro, estados de carga, vacio y error.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { avanceCiclo } from '../ciclo.js';

const ESTADOS = {
  in_progress: ['En curso', 'atencion'],
  approved: ['Aprobado', 'bien'],
  completed: ['Finalizado', 'bien'],
  finalized: ['Finalizado', 'bien'],
  closed: ['Cerrado', 'neutro'],
  archived: ['Archivado', 'neutro'],
  draft: ['Borrador', 'neutro']
};

function pildoraEstado(status) {
  const par = ESTADOS[status];
  const texto = par ? par[0] : (status ? String(status) : 'Sin estado');
  return el('span', { class: 'sv-pildora sv-pildora--' + (par ? par[1] : 'neutro') }, texto);
}

function aFecha(valor) {
  if (valor === null || valor === undefined || valor === '') return null;
  let ms;
  if (typeof valor === 'number' || /^\d+(\.\d+)?$/.test(String(valor))) {
    const n = Number(valor);
    ms = n < 1e12 ? n * 1000 : n;
  } else ms = Date.parse(valor);
  const f = new Date(ms);
  return Number.isNaN(f.getTime()) ? null : f;
}

export function formatearFecha(valor) {
  const f = aFecha(valor);
  if (!f) return '—';
  const d = (n) => String(n).padStart(2, '0');
  return d(f.getDate()) + '/' + d(f.getMonth() + 1) + '/' + f.getFullYear() + ' ' + d(f.getHours()) + ':' + d(f.getMinutes());
}

const ESTADO_ETAPA = { 'completa': 'completa', 'en-curso': 'en curso', 'pendiente': 'pendiente' };

// firma: respuesta de /firma-status ({disponible, documentos}) cuando ya llego; sin ella se muestra lo generado.
export function celdaAvance(docStatus, firma) {
  // Mientras Firmas no respondio (firma ausente) tampoco se afirma ninguna aprobacion: solo "N documentos generados".
  const av = avanceCiclo(docStatus, firma || { disponible: false, documentos: {} });
  const sinDato = !!firma && av.sinDatoFirmas === true;
  const descripcion = 'Avance del ciclo: ' + av.etapas.map((e) => e.nombre + ' ' + ESTADO_ETAPA[e.estado]).join(', ') + '. ' + av.texto + '.'
    + (sinDato ? ' Sin dato de Firmas.' : '');
  return el('div', { class: 'sv-etapas' },
    el('div', { class: 'sv-etapas__barra', role: 'img', 'aria-label': descripcion },
      av.etapas.map((e) => el('span', { class: 'sv-etapas__seg sv-etapas__seg--' + e.estado, title: e.nombre + ': ' + ESTADO_ETAPA[e.estado] }))),
    el('span', { class: 'sv-etapas__texto' }, av.texto),
    sinDato ? el('div', { class: 'sv-suave sv-etapas__sin-dato' }, 'Sin dato de Firmas') : null);
}

const FIRMAS_EN_PARALELO = 4;

// Solo se acepta lo que tiene la forma esperada; cualquier otra cosa es "sin dato" (nunca se arregla).
export function normalizarFirma(datos) {
  if (datos && datos.ok === true && datos.disponible === true && datos.documentos && typeof datos.documentos === 'object' && !Array.isArray(datos.documentos)) {
    return { disponible: true, documentos: datos.documentos };
  }
  return { disponible: false, documentos: {} };
}

export function textoAcceso(n) {
  if (n === 0) return 'Solo administradores';
  return n === 1 ? '1 persona' : n + ' personas';
}

function coincide(p, filtro) {
  if (!filtro) return true;
  const q = filtro.toLowerCase();
  return [p.name, p.cliente, p.system_name, p.code].some((v) => v && String(v).toLowerCase().includes(q));
}

// ctx: { vista, aviso?, irAProyecto(id), nuevoProyecto(), gestionarProyectos(), vigente() }
export async function renderProyectos(ctx) {
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Proyectos');
  const resumen = el('span', { class: 'sv-sub' }, '');
  const campo = el('input', { class: 'sv-campo sv-campo--busqueda', type: 'search', placeholder: 'Proyecto, cliente o código', 'aria-label': 'Filtrar proyectos' });
  const nuevo = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: () => ctx.nuevoProyecto() } }, 'Nuevo proyecto');
  const mas = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => ctx.gestionarProyectos() } }, 'Más acciones de proyectos');
  const cuerpo = el('div', { class: 'sv-proyectos__cuerpo' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, resumen),
      campo, mas, nuevo),
    ...(ctx.aviso ? [el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, ctx.aviso)] : []),
    cuerpo
  );

  let proyectos = [];
  const firmas = {};   // id de proyecto -> firma-status ya recibido (la tabla se repinta al filtrar)

  function pintarTabla() {
    vaciar(cuerpo);
    const filtro = campo.value.trim();
    const visibles = proyectos.filter((p) => coincide(p, filtro));
    resumen.textContent = proyectos.length === 1 ? '1 proyecto' : proyectos.length + ' proyectos';
    if (!proyectos.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, 'Todavía no hay proyectos'),
        el('p', null, 'Creá el primero para empezar el ciclo de validación.'),
        el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: () => ctx.nuevoProyecto() } }, 'Nuevo proyecto')));
      return;
    }
    if (!visibles.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Ningún proyecto coincide con "' + filtro + '"')));
      return;
    }
    // La columna Acceso solo existe si el servidor mando access_count (solo para administradores).
    const conAcceso = proyectos.some((p) => typeof p.access_count === 'number');
    const filas = visibles.map((p) => el('tr', { class: 'sv-fila-click', on: { click: () => ctx.irAProyecto(p.id) } },
      el('td', null,
        el('a', {
          class: 'sv-enlace-fila',
          href: '#proyecto/' + encodeURIComponent(p.id) + '/ejecucion',
          on: { click: (ev) => ev.stopPropagation() }
        }, p.name || 'Sin nombre'),
        (p.code || p.system_name) ? el('div', { class: 'sv-codigo sv-suave' }, p.code || p.system_name) : null),
      el('td', null, p.cliente || '—'),
      el('td', null, p.gamp_category || '—'),
      el('td', { 'data-avance': p.id }, celdaAvance(p.doc_status, firmas[p.id])),
      el('td', null, pildoraEstado(p.status)),
      conAcceso ? el('td', { class: 'sv-suave' }, textoAcceso(p.access_count)) : null,
      el('td', { class: 'sv-suave' }, formatearFecha(p.updated_at))
    ));
    const columnas = ['Proyecto', 'Cliente', 'GAMP', 'Avance', 'Estado', conAcceso ? 'Acceso' : null, 'Última actividad'].filter(Boolean);
    cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
      el('table', { class: 'sv-tabla' },
        el('thead', null, el('tr', null,
          columnas.map((t) => el('th', { scope: 'col' }, t)))),
        el('tbody', null, filas))));
  }

  function actualizarAvance(id) {
    for (const td of cuerpo.querySelectorAll('td[data-avance]')) {
      if (td.getAttribute('data-avance') === id) { vaciar(td); td.appendChild(celdaAvance((proyectos.find((p) => p.id === id) || {}).doc_status, firmas[id])); }
    }
  }

  // Estado de aprobacion de cada proyecto: despues de pintar, sin bloquear la tabla, 4 pedidos a la vez.
  // Se cancela al salir de la pantalla (ctx.senal) y nunca se muestra "aprobado" sin que Firmas lo afirme.
  async function cargarFirmas(lista) {
    const cola = lista.map((p) => p.id);
    const senal = ctx.senal;
    const trabajador = async () => {
      while (cola.length) {
        if (!ctx.vigente() || (senal && senal.aborted)) return;
        const id = cola.shift();
        let f;
        try {
          f = normalizarFirma(await api('/api/projects/' + encodeURIComponent(id) + '/firma-status', { senal, limiteMs: 8000 }));
        } catch (e) {
          if (!ctx.vigente() || (senal && senal.aborted)) return;
          f = { disponible: false, documentos: {} };
        }
        if (!ctx.vigente() || (senal && senal.aborted)) return;
        firmas[id] = f;
        actualizarAvance(id);
      }
    };
    await Promise.all(Array.from({ length: Math.min(FIRMAS_EN_PARALELO, cola.length) }, trabajador));
  }

  async function cargar() {
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando proyectos…'));
    try {
      const datos = await api('/api/projects');
      if (!ctx.vigente()) return;
      proyectos = Array.isArray(datos.projects) ? datos.projects : [];
      pintarTabla();
      cargarFirmas(proyectos).catch(() => {});   // sin await: la tabla ya es usable
    } catch (e) {
      if (!ctx.vigente()) return;
      vaciar(cuerpo);
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudieron cargar los proyectos. ' + (e && e.message ? e.message : ''),
        ' ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: cargar } }, 'Reintentar')));
    }
  }

  campo.addEventListener('input', pintarTabla);
  await cargar();
  return titulo;
}
