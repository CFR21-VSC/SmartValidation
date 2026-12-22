// Pantalla «Procesos del sistema» (Mapi, nivel 1): la lista de procesos del proyecto y el estado del mapa de cada uno.
// Todo dato entra como nodo de texto. Los permisos y el estado que llegan del servidor solo se muestran: el servidor decide.
// Nada de lo que se ve o se escribe se guarda en el navegador; el proceso va siempre por su codigo (PR1, PR2...), nunca por su nombre.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo, campoEtiquetado } from '../dialogo.js';
import { buildHash } from '../router.js';
import { textoBloqueo } from '../mapa-logica.js';
import { ETIQUETA_ESTADO_MAPA, textoAviso, resumenLista, validarNombre, mensajeDeErrorProcesos, ordenSinMover, agruparPorArea, filtrar, operacionesMasivas, NOMBRE_MAX, MASIVAS_MAX,
  marcaOtrosProcesos, diferenciaDeSeleccion, operacionesDeSeleccion, enLotes, filtrarFunciones, textoFunciones, LOTE_FUNCIONES, textoMapasIlegibles, TEXTO_FUNCIONES_SIN_LECTURA } from '../mapa-procesos-logica.js';

export async function renderListaProcesos(ctx) {
  const base = '/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/mapeador/procesos';
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Procesos del sistema');
  const aviso = el('div', { class: 'sv-aviso', role: 'status', hidden: true });
  const cuerpo = el('div', { class: 'sv-procs' });
  // Zonas que se redibujan por separado: el filtro y la barra de seleccion no se reconstruyen al escribir o tildar (se perderia el foco).
  const zonaSup = el('div', { class: 'sv-procs__zona' });
  const zonaFiltro = el('div', { class: 'sv-procs__filtro', hidden: true });
  const zonaMasiva = el('div', { class: 'sv-procs__masiva', hidden: true, role: 'region', 'aria-label': 'Acciones sobre los procesos elegidos' });
  const zonaLista = el('div', { class: 'sv-procs__zona' });
  const zonaInf = el('div', { class: 'sv-procs__zona' });
  cuerpo.append(zonaSup, zonaFiltro, zonaMasiva, zonaLista, zonaInf);
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || ''))),
    aviso, cuerpo);

  const S = { datos: null, ocupado: false, texto: '', estado: '', sel: new Set(), cerrados: new Set() };   // todo en memoria: nada va al navegador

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

  // La columna y el panel de funciones aparecen solo si el proyecto tiene funciones en uso o alguna ya asignada.
  const conFunciones = () => !!S.datos && ((S.datos.funciones || []).length > 0 || S.datos.procesos.some((p) => (p.funciones || []).length > 0));

  // Funciones de un proceso: casillas con el nombre (texto), «también en PRn», buscador local y confirmacion. Varias solicitudes
  // chicas (lotes de LOTE_FUNCIONES), cada una todo-o-nada; si una falla, lo ya aplicado queda y la lista se muestra al dia.
  function dialogoFunciones(p, preseleccion) {
    const d = S.datos;
    const conocidas = new Map((d.funciones || []).map((f) => [f.id, f]));
    const huerfanas = (p.funciones || []).filter((id) => !conocidas.has(id)).map((id) => ({ id, nombre: null, pagina: null, procesos: [p.codigo], huerfana: true }));
    const todas = [...(d.funciones || []), ...huerfanas];
    const actuales = p.funciones || [];
    const elegidas = new Set([...actuales, ...(preseleccion || [])]);
    const cajas = [];
    const filas = todas.map((f) => {
      const caja = el('input', { type: 'checkbox', checked: elegidas.has(f.id), dataset: { funcion: f.id },
        on: { change: (ev) => { if (ev.target.checked) elegidas.add(f.id); else elegidas.delete(f.id); dlg.refrescar(); } } });
      cajas.push(caja);
      const otros = marcaOtrosProcesos(f, p.codigo);
      return { f, fila: el('li', { class: 'sv-procs__fila-funcion', dataset: { funcion: f.id } },
        el('label', null, caja, ' ', el('strong', null, f.nombre || f.id), el('span', { class: 'sv-sub' }, ' ' + f.id + (f.pagina ? ' · pág. ' + f.pagina : '')),
          f.huerfana ? el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Ya no figura en el manual') : null,
          otros ? el('span', { class: 'sv-pildora sv-pildora--neutro' }, otros) : null)) };
    });
    const buscar = el('input', { type: 'search', class: 'sv-campo', maxlength: NOMBRE_MAX, autocomplete: 'off',
      on: { input: (ev) => {
        const visibles = new Set(filtrarFunciones(todas, ev.target.value).map((f) => f.id));
        for (const x of filas) x.fila.hidden = !visibles.has(x.f.id);
      } } });
    const confirmo = el('input', { type: 'checkbox', on: { change: () => dlg.refrescar() } });
    const lista = el('ul', { class: 'sv-procs__lista sv-procs__funciones-lista', 'aria-label': 'Funciones del manual' }, filas.map((x) => x.fila));
    const campos = [
      d.funciones_sin_lectura ? el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, 'No se pudieron leer las funciones del manual. Probá de nuevo más tarde.') : null,
      todas.length ? campoEtiquetado('Buscar una función', buscar) : el('p', { class: 'sv-sub' }, 'No hay funciones en uso en el manual de este proyecto.'),
      lista,
      el('label', { class: 'sv-etiqueta' }, confirmo, ' Confirmo las funciones de este proceso')];
    const hayCambios = () => { const dif = diferenciaDeSeleccion(actuales, [...elegidas]); return dif.asignar.length + dif.quitar.length > 0 || confirmo.checked; };
    const dlg = abrirDialogo(ctx.vista, {
      titulo: 'Funciones de ' + p.codigo,
      intro: 'Elegí las funciones del manual que pertenecen a este proceso. Una función puede estar en más de un proceso.',
      campos, textoOk: 'Guardar', primerCampo: todas.length ? buscar : null,
      habilitado: () => !d.funciones_sin_lectura && hayCambios(),
      alEnviar: async () => {
        const ops = operacionesDeSeleccion(p.codigo, diferenciaDeSeleccion(actuales, [...elegidas]));
        if (confirmo.checked) ops.push({ op: 'confirmar_funciones', codigo: p.codigo });
        try { for (const lote of enLotes(ops, LOTE_FUNCIONES)) await escribir(lote); } finally { if (vivo()) dibujar(); }
      }
    });
    return dlg;
  }

  // Funciones en uso que no estan en ningun proceso: se elige el proceso y se abre su dialogo con la funcion marcada.
  function panelFuncionesSinProceso() {
    const d = S.datos;
    const sin = (d.funciones || []).filter((f) => !(f.procesos || []).length);
    if (!sin.length || !puedeEditar() || !d.procesos.length) return null;
    const edita = !S.ocupado;
    return el('details', { class: 'sv-procs__lateral sv-procs__sin-proceso', open: true },
      el('summary', null, el('strong', null, 'Funciones sin proceso (' + sin.length + ')')),
      el('ul', { class: 'sv-procs__lista' }, sin.map((f) => {
        const sel = el('select', { class: 'sv-campo', 'aria-label': 'Proceso para ' + (f.nombre || f.id) },
          d.procesos.map((p) => el('option', { value: p.codigo }, p.codigo + ' · ' + p.nombre)));
        return el('li', { dataset: { funcion: f.id } }, el('strong', null, f.nombre || f.id), el('span', { class: 'sv-sub' }, ' ' + f.id + (f.pagina ? ' · pág. ' + f.pagina : '') + ' '), sel,
          el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: !edita, 'aria-label': 'Asignar ' + (f.nombre || f.id),
            on: { click: () => dialogoFunciones(d.procesos.find((p) => p.codigo === sel.value), [f.id]) } }, 'Asignar'));
      })));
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
    const areas = S.datos.areas || [];
    const selArea = (edita && areas.length) ? el('select', { class: 'sv-campo sv-procs__area', 'aria-label': 'Área de ' + p.codigo, on: { change: (ev) => aplicar([{ op: 'proceso_area', codigo: p.codigo, area: ev.target.value || null }]) } },
      el('option', { value: '' }, 'Sin área'),
      areas.filter((a) => a.estado === 'activa').map((a) => el('option', { value: a.codigo, selected: a.codigo === p.area }, a.nombre))) : null;
    const marca = edita ? el('input', { type: 'checkbox', 'aria-label': 'Elegir ' + p.codigo, checked: S.sel.has(p.codigo),
      on: { change: (ev) => { if (ev.target.checked) S.sel.add(p.codigo); else S.sel.delete(p.codigo); dibujarMasiva(); } } }) : null;
    return el('tr', { dataset: { proceso: p.codigo } },
      puedeEditar() ? el('td', null, marca) : null,
      el('th', { scope: 'row' }, p.codigo),
      el('td', { class: 'sv-procs__nombre' }, p.nombre,
        p.nombre_provisorio ? el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Nombre provisorio') : null,
        p.mapa_ilegible ? el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Mapa ilegible') : null),
      el('td', null, String(p.pasos)),
      el('td', null, String(p.huecos_bloqueantes)),
      areas.length ? el('td', null, selArea || (areas.find((a) => a.codigo === p.area) || { nombre: 'Sin área' }).nombre) : null,
      el('td', null, el('span', { class: 'sv-pildora sv-pildora--' + (p.estado_mapa === 'cerrado' ? 'bien' : 'neutro') }, estadoMapa),
        p.turno_en_curso ? el('span', { class: 'sv-sub' }, ' · Mapi está procesando una respuesta') : null),
      conFunciones() ? el('td', { class: 'sv-procs__funciones' }, el('span', { class: 'sv-sub' }, textoFunciones(p)),
        edita ? el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': 'Funciones de ' + p.codigo, on: { click: () => dialogoFunciones(p) } }, 'Funciones') : null) : null,
      el('td', { class: 'sv-procs__acciones' },
        el('a', { class: 'sv-btn sv-btn--secundario', href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa', proceso: p.codigo }) },
          p.estado_mapa === 'sin_mapa' ? 'Mapear' : 'Abrir', el('span', { class: 'sv-solo-lector' }, ' el proceso ' + p.codigo)),
        edita ? [boton('Renombrar', () => dialogoNombre(p), 'Renombrar ' + p.codigo),
          boton('Subir', () => mover(p.codigo, -1), 'Subir ' + p.codigo, null),
          boton('Bajar', () => mover(p.codigo, 1), 'Bajar ' + p.codigo, null),
          boton('Archivar', () => dialogoArchivar(p), 'Archivar ' + p.codigo, 'sv-btn--peligro')] : null));
  }

  function tablaProcesos(procesos) {
    const hayAreas = (S.datos.areas || []).length > 0;
    const cab = [puedeEditar() ? '' : null, 'Código', 'Nombre', 'Pasos', 'Huecos que impiden cerrar', hayAreas ? 'Área' : null, 'Estado del mapa', conFunciones() ? 'Funciones' : null, 'Acciones'];
    return el('div', { class: 'sv-mapa__tabla' }, el('table', { class: 'sv-tabla' },
      el('thead', null, el('tr', null, cab.filter((c) => c !== null).map((c) => el('th', { scope: 'col' }, c || el('span', { class: 'sv-solo-lector' }, 'Elegir'))))),
      el('tbody', null, procesos.map((p, i) => filaProceso(p, i, procesos.length)))));
  }

  // Grupos por area, plegables, con "N de M cerrados". Sin areas: la lista plana de siempre.
  function dibujarLista() {
    const d = S.datos;
    if (!d) return;
    const vista = filtrar(d.procesos, { texto: S.texto, estado: S.estado });
    const hayAreas = (d.areas || []).some((a) => a.estado === 'activa');
    if (!d.procesos.length) {
      zonaLista.replaceChildren(el('p', { class: 'sv-sub' }, 'Todavía no hay procesos en este proyecto. ' + (puedeEditar() ? 'Armá la lista a mano: agregá cada proceso del sistema con su nombre.' : '')));
      return;
    }
    if (!vista.length) { zonaLista.replaceChildren(el('p', { class: 'sv-sub', role: 'status' }, 'Ningún proceso coincide con la búsqueda.')); return; }
    if (!hayAreas) { zonaLista.replaceChildren(tablaProcesos(vista)); return; }
    const grupos = agruparPorArea(vista, d.areas.filter((a) => a.estado === 'activa')).filter((g) => g.procesos.length);
    zonaLista.replaceChildren(...grupos.map((g) => {
      const clave = g.area ? g.area.codigo : '-';
      return el('details', { class: 'sv-procs__grupo', open: !S.cerrados.has(clave), dataset: { area: clave },
        on: { toggle: (ev) => { if (ev.target.open) S.cerrados.delete(clave); else S.cerrados.add(clave); } } },
        el('summary', null, el('strong', null, g.area ? g.area.nombre : 'Sin área'), el('span', { class: 'sv-sub' }, ' · ' + g.resumen)),
        tablaProcesos(g.procesos));
    }));
  }

  function dibujarFiltro() {
    const d = S.datos;
    zonaFiltro.hidden = !(d && d.procesos.length > 1);
    if (zonaFiltro.hidden || zonaFiltro.childElementCount) return;   // se arma una sola vez: conserva el foco al escribir
    const q = el('input', { type: 'search', class: 'sv-campo', maxlength: NOMBRE_MAX, autocomplete: 'off', 'aria-label': 'Buscar un proceso por nombre o código',
      on: { input: (ev) => { S.texto = ev.target.value; dibujarLista(); } } });
    const est = el('select', { class: 'sv-campo', 'aria-label': 'Filtrar por estado del mapa', on: { change: (ev) => { S.estado = ev.target.value; dibujarLista(); } } },
      el('option', { value: '' }, 'Todos los estados'),
      Object.keys(ETIQUETA_ESTADO_MAPA).map((k) => el('option', { value: k }, ETIQUETA_ESTADO_MAPA[k])));
    zonaFiltro.append(campoEtiquetado('Buscar', q), campoEtiquetado('Estado del mapa', est));
  }

  // Barra de acciones masivas: una sola solicitud (todo o nada) con las operaciones de cada proceso elegido.
  function enviarMasiva(accion, area) {
    let ops;
    try { ops = operacionesMasivas(accion, [...S.sel], area); } catch (_) { avisar('Elegí entre 1 y ' + MASIVAS_MAX + ' procesos.', 'error'); return; }
    accion_(ops);
  }
  const accion_ = (ops) => accion(async () => { await escribir(ops); S.sel.clear(); });

  function dibujarMasiva() {
    const d = S.datos;
    const hay = !!d && puedeEditar() && S.sel.size > 0;
    zonaMasiva.hidden = !hay;
    if (!hay) { zonaMasiva.replaceChildren(); return; }
    const areas = (d.areas || []).filter((a) => a.estado === 'activa');
    const sel = el('select', { class: 'sv-campo', 'aria-label': 'Área para los procesos elegidos' },
      el('option', { value: '' }, 'Sin área'), areas.map((a) => el('option', { value: a.codigo }, a.nombre)));
    const b = (t, fn, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--secundario'), disabled: S.ocupado, on: { click: fn } }, t);
    zonaMasiva.replaceChildren(
      el('strong', null, S.sel.size + (S.sel.size === 1 ? ' proceso elegido' : ' procesos elegidos')),
      areas.length ? [sel, b('Asignar área', () => enviarMasiva('asignar_area', sel.value || null))] : null,
      b('Fuera de alcance', () => enviarMasiva('fuera_alcance')),
      b('Archivar', () => abrirDialogo(ctx.vista, { titulo: 'Archivar ' + S.sel.size + ' procesos',
        intro: 'Salen de la lista de trabajo. Sus mapas y su historial no se borran y se pueden restaurar.', campos: [], textoOk: 'Archivar', peligro: true,
        alEnviar: async () => { let ops; try { ops = operacionesMasivas('archivar', [...S.sel]); } catch (_) { throw new Error('Elegí entre 1 y ' + MASIVAS_MAX + ' procesos.'); } await escribir(ops); S.sel.clear(); dibujar(); } }), 'sv-btn--peligro'),
      b('Quitar la selección', () => { S.sel.clear(); dibujar(); }, 'sv-btn--discreto'));
  }

  // Administrador de areas: agregar, renombrar y archivar (los procesos de un area archivada quedan sin area).
  function seccionAreas() {
    if (!puedeEditar() && !(S.datos.areas || []).length) return null;
    const areas = (S.datos.areas || []).filter((a) => a.estado === 'activa');
    const edita = puedeEditar() && !S.ocupado;
    const campo = el('input', { class: 'sv-campo', type: 'text', maxlength: NOMBRE_MAX, autocomplete: 'off' });
    const alta = edita ? el('form', { class: 'sv-procs__agregar', novalidate: true, on: { submit: (ev) => {
      ev.preventDefault();
      const v = validarNombre(campo.value);
      if (!v.ok) { avisar(v.motivo, 'error'); campo.focus(); return; }
      aplicar([{ op: 'area_agregar', nombre: v.valor }]);
    } } }, campoEtiquetado('Área nueva', campo, 'Agrupa procesos en la lista. Hasta ' + NOMBRE_MAX + ' caracteres.'),
      el('button', { type: 'submit', class: 'sv-btn sv-btn--secundario' }, 'Agregar área')) : null;
    return el('details', { class: 'sv-procs__lateral' }, el('summary', null, el('strong', null, 'Áreas (' + areas.length + ')')),
      el('ul', { class: 'sv-procs__lista' }, areas.map((a) => el('li', { dataset: { area: a.codigo } },
        el('strong', null, a.codigo), ' ', a.nombre, el('span', { class: 'sv-sub' }, ' · ' + a.cerrados + ' de ' + a.activos + ' cerrados'),
        edita ? [el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': 'Renombrar el área ' + a.codigo, on: { click: () => dialogoArea(a) } }, 'Renombrar'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', 'aria-label': 'Archivar el área ' + a.codigo, on: { click: () => aplicar([{ op: 'area_archivar', area: a.codigo }]) } }, 'Archivar')] : null))),
      alta);
  }

  function dialogoArea(a) {
    const campo = el('input', { class: 'sv-campo', type: 'text', maxlength: NOMBRE_MAX, value: a.nombre });
    return abrirDialogo(ctx.vista, { titulo: 'Renombrar el área ' + a.codigo, campos: [campoEtiquetado('Nombre del área', campo, 'Hasta ' + NOMBRE_MAX + ' caracteres.')],
      textoOk: 'Guardar el nombre', primerCampo: campo,
      validar: () => { const v = validarNombre(campo.value); return v.ok ? null : v.motivo; },
      alEnviar: async () => { await escribir([{ op: 'area_renombrar', area: a.codigo, nombre: validarNombre(campo.value).valor }]); dibujar(); } });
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
    const sup = [];
    sup.push(el('p', { class: 'sv-procs__resumen' }, resumenLista(d)));
    if (d.bloqueo) sup.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, textoBloqueo(d.bloqueo)));
    if (d.motor && !d.motor.habilitado) sup.push(el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El mapeador de procesos no está habilitado en este servidor.'));
    if (!d.puede_editar) sup.push(el('p', { class: 'sv-sub' }, 'Tu rol puede ver la lista de procesos pero no modificarla.'));
    if (d.avisos && d.avisos.length) sup.push(el('ul', { class: 'sv-procs__avisos', 'aria-label': 'Avisos' }, d.avisos.map((a) => el('li', { class: 'sv-aviso sv-aviso--atencion' }, textoAviso(a)))));
    if (d.funciones_sin_lectura) sup.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status', dataset: { sinLectura: 'si' } }, TEXTO_FUNCIONES_SIN_LECTURA + ' ',
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado, on: { click: () => accion(async () => {
        const r = await api(base, { senal: ctx.senal });
        if (vivo()) S.datos = r;
      }) } }, 'Reintentar')));
    const ilegibles = textoMapasIlegibles(d.procesos);
    if (ilegibles) sup.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status', dataset: { ilegibles: 'si' } }, ilegibles));
    if (d.procesos.length) sup.push(el('p', null, el('a', { class: 'sv-btn sv-btn--discreto', href: base + '/contrato.csv', download: '' }, 'Descargar contrato del proyecto (CSV)')));
    zonaSup.replaceChildren(...sup);
    // la seleccion solo vale para procesos que siguen en la lista
    const vigentes = new Set(d.procesos.map((p) => p.codigo));
    for (const c of [...S.sel]) if (!vigentes.has(c)) S.sel.delete(c);
    dibujarFiltro();
    dibujarMasiva();
    dibujarLista();
    zonaInf.replaceChildren(...[panelFuncionesSinProceso(), formularioAgregar(), seccionAreas(),
      seccionLateral('Fuera de alcance', d.fuera_de_alcance || [], 'Volver a activar', 'activar'),
      seccionLateral('Archivados', d.archivados || [], 'Restaurar', 'restaurar')].filter(Boolean));
    if (S.enfocarAgregar) {
      S.enfocarAgregar = false;
      const campo = zonaInf.querySelector('.sv-procs__agregar input');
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
