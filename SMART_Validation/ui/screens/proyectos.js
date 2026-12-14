// Pantalla Proyectos: tabla con filtro, estados de carga, vacio y error.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { avanceCiclo } from '../ciclo.js';
import { puede, nuevoProyectoNativo, seccionInicialProyecto } from '../permisos.js';
import { abrirDialogo, campoEtiquetado } from '../dialogo.js';
import { armarFichaDeAlta, PREGUNTAS_IA_ALTA, OPCIONES_ALTA, AVISO_FICHA_ALTA } from '../ficha-logica.js';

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
  if (n === 0) return 'Sin personas asignadas';
  return n === 1 ? '1 persona' : n + ' personas';
}

function coincide(p, filtro) {
  if (!filtro) return true;
  const q = filtro.toLowerCase();
  return [p.name, p.cliente, p.system_name, p.code].some((v) => v && String(v).toLowerCase().includes(q));
}

const CATEGORIAS_GAMP = [['', 'Sin definir'], ['1', 'Categoría 1'], ['3', 'Categoría 3'], ['4', 'Categoría 4'], ['5', 'Categoría 5']];

// ctx: { vista, usuario, aviso?, irAProyecto(id), alCrearProyecto(id), nuevoProyecto(), gestionarProyectos(), vigente() }
// Lo que se muestra depende del rol, pero solo para ordenar la pantalla: el servidor decide y rechaza lo que no corresponde.
export async function renderProyectos(ctx) {
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Proyectos');
  const resumen = el('span', { class: 'sv-sub' }, '');
  const campo = el('input', { class: 'sv-campo sv-campo--busqueda', type: 'search', placeholder: 'Proyecto, cliente o código', 'aria-label': 'Filtrar proyectos' });
  const puedeCrear = puede(ctx.usuario, 'crear_proyecto');
  const puedeGestionar = puede(ctx.usuario, 'editar_datos_proyecto');   // administrador
  const nativo = nuevoProyectoNativo(ctx.usuario);                       // superadministrador
  const puedeBorrar = puede(ctx.usuario, 'borrar_proyecto');             // superadministrador
  const seccionFila = seccionInicialProyecto(ctx.usuario) || 'ejecucion';
  const crear = () => (nativo ? dialogoNuevo() : ctx.nuevoProyecto());
  const nuevo = puedeCrear ? el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: crear } }, 'Nuevo proyecto') : null;
  const mas = puedeGestionar ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => ctx.gestionarProyectos() } }, 'Más acciones de proyectos') : null;
  const cuerpo = el('div', { class: 'sv-proyectos__cuerpo' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, resumen),
      campo,
      (mas || nuevo) ? el('div', { class: 'sv-barra-acciones', role: 'group', 'aria-label': 'Acciones de proyectos' }, mas, nuevo) : null),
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
      cuerpo.appendChild(puedeCrear
        ? el('div', { class: 'sv-vacio' },
          el('p', { class: 'sv-vacio__titulo' }, 'Todavía no hay proyectos'),
          el('p', null, 'Creá el primero para empezar el ciclo de validación.'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: crear } }, 'Nuevo proyecto'))
        : el('div', { class: 'sv-vacio' },
          el('p', { class: 'sv-vacio__titulo' }, 'Todavía no tenés acceso a ningún proyecto.'),
          el('p', null, 'Pedile acceso a quien administra el sistema.')));
      return;
    }
    if (!visibles.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Ningún proyecto coincide con "' + filtro + '"')));
      return;
    }
    // La columna Acceso solo existe si el servidor mando access_count (solo para administradores).
    const conAcceso = proyectos.some((p) => typeof p.access_count === 'number');
    // La columna Avance solo existe si el servidor mando doc_status (solo para quien trabaja los documentos).
    const conAvance = proyectos.some((p) => p.doc_status !== undefined && p.doc_status !== null);
    const filas = visibles.map((p) => el('tr', { class: 'sv-fila-click', on: { click: () => ctx.irAProyecto(p.id) } },
      el('td', null,
        el('a', {
          class: 'sv-enlace-fila',
          href: '#proyecto/' + encodeURIComponent(p.id) + '/' + seccionFila,
          on: { click: (ev) => ev.stopPropagation() }
        }, p.name || 'Sin nombre'),
        (p.code || p.system_name) ? el('div', { class: 'sv-codigo sv-suave' }, p.code || p.system_name) : null),
      el('td', null, p.cliente || '—'),
      el('td', null, p.gamp_category || '—'),
      conAvance ? el('td', { 'data-avance': p.id }, celdaAvance(p.doc_status, firmas[p.id])) : null,
      el('td', null, pildoraEstado(p.status)),
      conAcceso ? el('td', { class: 'sv-suave' }, textoAcceso(p.access_count)) : null,
      el('td', { class: 'sv-suave' }, formatearFecha(p.updated_at)),
      puedeBorrar ? el('td', null, el('button', {
        type: 'button', class: 'sv-btn sv-btn--peligro', 'data-eliminar': p.id,
        'aria-label': 'Eliminar el proyecto ' + (p.name || 'Sin nombre'),
        on: { click: (ev) => { ev.stopPropagation(); dialogoEliminar(p); } }
      }, 'Eliminar')) : null
    ));
    const columnas = ['Proyecto', 'Cliente', 'GAMP', conAvance ? 'Avance' : null, 'Estado', conAcceso ? 'Acceso' : null, 'Última actividad', puedeBorrar ? 'Acciones' : null].filter(Boolean);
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
      // sin await: la tabla ya es usable. Sin doc_status no hay columna Avance y no se pide nada a Firmas.
      if (proyectos.some((p) => p.doc_status !== undefined && p.doc_status !== null)) cargarFirmas(proyectos).catch(() => {});
    } catch (e) {
      if (!ctx.vigente()) return;
      vaciar(cuerpo);
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudieron cargar los proyectos. ' + (e && e.message ? e.message : ''),
        ' ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: cargar } }, 'Reintentar')));
    }
  }

  // Superadministrador: alta nativa. Solo el nombre es obligatorio; el servidor valida de nuevo y genera el id.
  function dialogoNuevo() {
    const nombre = el('input', { class: 'sv-campo', type: 'text', maxlength: '200', autocomplete: 'off' });
    const cliente = el('input', { class: 'sv-campo', type: 'text', maxlength: '200', autocomplete: 'off' });
    const sistema = el('input', { class: 'sv-campo', type: 'text', maxlength: '200', autocomplete: 'off' });
    const gamp = el('select', { class: 'sv-select' }, CATEGORIAS_GAMP.map(([v, t]) => el('option', { value: v }, t)));
    // Datos opcionales de la ficha del sistema (se guardan como primera revisión; todo se puede completar después).
    const texto = (max) => el('input', { class: 'sv-campo', type: 'text', maxlength: String(max), autocomplete: 'off' });
    const lista = (opciones, vacio) => el('select', { class: 'sv-select' },
      [el('option', { value: '' }, vacio)].concat(opciones.map((o) => el('option', { value: o.valor }, o.etiqueta))));
    const f = {
      planta: texto(120), area: texto(120), proveedor: texto(200), alojamiento: lista(OPCIONES_ALTA.alojamiento, 'Sin definir'),
      dueno_proceso: texto(200), dueno_sistema: texto(200), version: texto(80)
    };
    for (const [clave] of PREGUNTAS_IA_ALTA) f[clave] = lista(OPCIONES_ALTA.si_no, 'Sin responder');
    const valoresFicha = () => Object.fromEntries(Object.entries(f).map(([k, c]) => [k, c.value]));
    let creado = null;   // id del proyecto ya creado: si la ficha falla, reintentar no crea otro proyecto
    const d = abrirDialogo(ctx.vista, {
      titulo: 'Nuevo proyecto',
      intro: 'Después de crearlo vas a poder elegir quién trabaja en él.',
      campos: [campoEtiquetado('Nombre (obligatorio)', nombre), campoEtiquetado('Cliente', cliente), campoEtiquetado('Sistema', sistema), campoEtiquetado('Categoría GAMP', gamp),
        el('p', { class: 'sv-dialogo__texto' }, 'Datos de la ficha del sistema (opcionales): se pueden completar después desde la ficha.'),
        campoEtiquetado('Planta', f.planta), campoEtiquetado('Área', f.area), campoEtiquetado('Proveedor', f.proveedor),
        campoEtiquetado('Tipo de alojamiento', f.alojamiento),
        campoEtiquetado('Dueño del proceso', f.dueno_proceso, 'Quién responde por el proceso que usa el sistema.'),
        campoEtiquetado('Dueño del sistema', f.dueno_sistema, 'Quién responde por el sistema en sí.'),
        campoEtiquetado('Versión del sistema', f.version)]
        .concat(PREGUNTAS_IA_ALTA.map(([clave, etiqueta]) => campoEtiquetado(etiqueta, f[clave]))),
      textoOk: 'Crear proyecto',
      primerCampo: nombre,
      validar: () => (nombre.value.trim() ? null : 'Escribí el nombre del proyecto.'),
      destinoFoco: () => nuevo,
      alEnviar: async () => {
        if (!creado) {
          const r = await api('/api/projects', { metodo: 'POST', cuerpo: {
            name: nombre.value.trim(), cliente: cliente.value.trim(), system_name: sistema.value.trim(), gamp_category: gamp.value } });
          creado = r && typeof r.id === 'string' ? r.id : null;
        }
        // Sin ningún dato de la ficha no se hace ninguna llamada. Si falla, el proyecto ya existe: se avisa y la persona puede
        // reintentar (solo la ficha) o cancelar y cargarla desde la pantalla de la ficha.
        const cuerpo = creado ? armarFichaDeAlta(valoresFicha()) : null;
        if (cuerpo) {
          try {
            await api('/api/projects/' + encodeURIComponent(creado) + '/ficha', { metodo: 'POST', cuerpo });
          } catch (e) {
            // 409 de revisión: la ficha ya estaba guardada (la respuesta anterior se perdió): cuenta como alta correcta.
            if (!(e && e.estado === 409 && e.datos && e.datos.reason === 'revision_cambio')) {
              if (ctx.vigente()) await cargar();
              // El proyecto ya existe: desde acá solo se reintenta la ficha.
              [nombre, cliente, sistema, gamp].forEach((c) => { c.disabled = true; });
              const ok = d.dlg.querySelector('button[type="submit"]');
              if (ok) ok.textContent = 'Guardar la ficha';
              throw new Error(AVISO_FICHA_ALTA);
            }
          }
        }
        if (ctx.alCrearProyecto && creado) ctx.alCrearProyecto(creado);
      }
    });
  }

  // Superadministrador: borrado definitivo. Hay que escribir el nombre exacto; el servidor decide y lo deja en la auditoria.
  function dialogoEliminar(p) {
    const nombre = p.name || '';
    const escrito = el('input', { class: 'sv-campo', type: 'text', maxlength: '200', autocomplete: 'off', spellcheck: 'false' });
    const coincide2 = () => (nombre ? escrito.value.trim() === nombre.trim() : escrito.value.trim() === 'ELIMINAR');
    // Cuantos manuales del lector se pierden: lo informa el servidor (mismo permiso que el borrado). Si el pedido falla, la
    // linea no aparece y el borrado sigue igual que siempre.
    const avisoManuales = el('p', { class: 'sv-dialogo__texto', role: 'status', hidden: true });
    const d = abrirDialogo(ctx.vista, {
      titulo: 'Eliminar proyecto',
      intro: 'Se borra el proyecto "' + (nombre || 'Sin nombre') + '" con sus documentos, ejecuciones, evidencias e imágenes. '
        + 'No se puede deshacer. El registro de auditoría se conserva.',
      campos: [avisoManuales, campoEtiquetado(nombre ? 'Para confirmar, escribí el nombre del proyecto' : 'Para confirmar, escribí ELIMINAR', escrito)],
      textoOk: 'Eliminar definitivamente',
      peligro: true,
      primerCampo: escrito,
      habilitado: coincide2,
      destinoFoco: () => titulo,
      alEnviar: async () => {
        await api('/api/projects/' + encodeURIComponent(p.id), { metodo: 'DELETE', limiteMs: 60000 });
        if (ctx.vigente()) await cargar();
      }
    });
    escrito.addEventListener('input', () => { const b = d.dlg.querySelector('button[type="submit"]'); if (b) b.disabled = !coincide2(); });
    api('/api/projects/' + encodeURIComponent(p.id) + '/borrado-previo').then((r) => {
      const n = r && Number.isInteger(r.manuales_lector) ? r.manuales_lector : 0;
      if (n < 1 || !avisoManuales.isConnected) return;
      avisoManuales.textContent = n === 1 ? 'También se borra 1 manual del lector.' : 'También se borran ' + n + ' manuales del lector.';
      avisoManuales.hidden = false;
    }).catch(() => {});
  }

  campo.addEventListener('input', pintarTabla);
  await cargar();
  return titulo;
}
