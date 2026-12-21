// Pantalla «Redactar documentos»: un selector de documento y, para el elegido, el mismo flujo de siempre: requisitos previos, estimar y
// confirmar el máximo, avance, revisión de la propuesta y guardado. Lo propio de cada documento (qué se confirma, qué se pide antes)
// sale de lo que manda el servidor y de la tabla de ui/redactar-logica.js; acá no hay ramas por tipo.
// Todo dato del servidor entra como nodo de texto. Lo que se ve de permisos y estado solo se muestra: el servidor decide cada paso.
// Nada del texto de los documentos se guarda en el navegador (ni almacenamiento, ni URL, ni consola): vive solo en la memoria de la página.
import '/js/personajes.js';   // el mismo código de los personajes que usan las otras pantallas (define window.Personajes)
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo } from '../dialogo.js';
import { buildHash } from '../router.js';
import {
  PASOS, ROTULO_PASO, TEXTO_MIN, MAX_IDS, ROTULO_DOC, NOMBRE_DOC, descriptorDe, unidadDe, rotuloClase, estadoDeDocumento, avisosDeEstado, avisoDeDocumento,
  filasRequisitos, avisosDe, puedeRedactar, modoSegun, controlesDeConfirmacion, controlesDeDocumento, opcionesDeEntero, rotuloOpcion, detalleDeFila,
  agruparPropuesta, textosPendientes, puedeGuardar, contadores, sinConfirmarPorCampo, filasCobertura, descartesPorMotivo, mensajeDeError, mensajeDeErrorApi,
  estadoVisible, intervaloDeConsulta, textoFuente, formatoUsd, resumenTanda, seExigeA, personajeDe
} from '../redactar-logica.js';

const ESTADO_FILA = { propuesto: ['Propuesto', 'atencion'], aceptado: ['Aceptado', 'bien'], editado: ['Editado y aceptado', 'bien'],
  descartado: ['Descartado', 'neutro'], fuera_alcance: ['Fuera de alcance', 'neutro'] };
const DECISIONES_DEFECTO = ['aceptar', 'editar', 'descartar', 'pendiente'];
const RE_ID_DOC = /^[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6}){0,2}-?\d{1,4}$/;
const DESTINOS = { mapa: 'Ir al mapa del proceso', ficha: 'Ir a la ficha del sistema', documentos: 'Ir a documentos' };

const flujoNuevo = () => ({ pre: null, trabajo: null, ultimo: null, estim: null, reanudar: null, prop: null, sel: {}, docSel: {}, editando: null,
  errorFila: null, errorDoc: null, guardado: null, cargando: true, fallos: 0 });

export async function renderRedactar(ctx) {
  const pid = encodeURIComponent(ctx.proyectoId);
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Redactar documentos');
  const aviso = el('div', { class: 'sv-aviso', role: 'status', 'aria-live': 'polite', hidden: true });
  const selectorNodo = el('div', { class: 'sv-redactar-selector-caja' });
  const cuerpo = el('div', { class: 'sv-redactor' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || ''))),
    aviso, selectorNodo, cuerpo);

  const S = { docs: [], tipo: null, f: flujoNuevo(), ocupado: false, temporizador: null, foco: null, errorEstado: null };
  const F = () => S.f;
  const tipo = () => S.tipo;
  const desc = () => descriptorDe(S.tipo);
  const rot = () => ROTULO_DOC[S.tipo] || 'documento';
  const U = (n) => unidadDe(S.tipo, n);

  function avisar(texto, t) {
    aviso.className = 'sv-aviso' + (t ? ' sv-aviso--' + t : '');
    aviso.setAttribute('role', t === 'error' ? 'alert' : 'status');
    aviso.textContent = texto || '';
    aviso.hidden = !texto;
  }
  const camposItem = () => (F().prop ? F().prop.camposItem : F().pre ? F().pre.campos_item : []) || [];
  const camposDoc = () => (F().prop ? F().prop.camposDoc : F().pre ? F().pre.campos_documento : []) || [];
  function fallar(e) { if (vivo()) { const m = mensajeDeErrorApi(e, S.tipo, camposItem(), camposDoc()); if (m) avisar(m, 'error'); } }
  function detener() { if (S.temporizador) { clearTimeout(S.temporizador); S.temporizador = null; } }
  if (ctx.senal) ctx.senal.addEventListener('abort', detener, { once: true });

  // La ruta lleva el tipo del documento elegido; el trabajo es de ese documento aunque la persona cambie de selección mientras tanto.
  const llamar = (ruta, metodo, cuerpoPedido) => api('/api/projects/' + pid + '/redactor/' + encodeURIComponent(S.tipo) + '/' + ruta,
    { metodo, cuerpo: cuerpoPedido, senal: ctx.senal, limiteMs: 60000 });
  const post = (ruta, cuerpoPedido) => llamar(ruta, 'POST', cuerpoPedido === undefined ? {} : cuerpoPedido);
  const modo = () => modoSegun(F().pre);
  const decisiones = () => (F().pre && Array.isArray(F().pre.decisiones) && F().pre.decisiones.length ? F().pre.decisiones : DECISIONES_DEFECTO);

  // ── carga ───────────────────────────────────────────────────────────────────────────────────────────────────
  async function cargarEstado() {
    const [est, ag] = await Promise.all([
      api('/api/projects/' + pid + '/redactor/estado', { senal: ctx.senal }).catch((e) => { if (e.estado === 503) return { documentos: [] }; throw e; }),
      api('/api/projects/' + pid + '/agentes/estado', { senal: ctx.senal })]);
    if (!vivo()) return;
    const on = ag && ag.redactores && typeof ag.redactores === 'object' ? ag.redactores : {};
    S.docs = (est.documentos || []).filter((d) => d && d.habilitado === true && on[d.tipo] === true);
  }

  async function cargar() {
    const f = F();
    const t = S.tipo;
    f.pre = await llamar('precondiciones', 'GET');
    if (!vivo() || S.f !== f) return;
    const lista = (await llamar('trabajos', 'GET')).trabajos || [];
    if (!vivo() || S.f !== f) return;
    const nuevo = lista[0] || null;
    f.ultimo = nuevo && nuevo.guardado ? nuevo : null;
    f.trabajo = nuevo && !nuevo.guardado ? nuevo : null;
    f.prop = null;
    if (f.trabajo && estadoVisible(f.trabajo).puede.revisar) await cargarPropuesta();
    if (!vivo() || S.f !== f || S.tipo !== t) return;
    f.cargando = false;
    pintar();
    programar();
  }

  async function cargarPropuesta() {
    const f = F();
    const filas = [];
    let r = null;
    for (let i = 0; i < 40; i++) {
      r = await llamar('trabajos/' + encodeURIComponent(f.trabajo.id) + '/propuesta?desde=' + filas.length + '&limite=200', 'GET');
      if (!vivo() || S.f !== f) return;
      filas.push(...r.filas);
      if (!r.filas.length || filas.length >= r.total) break;
    }
    f.trabajo = r.trabajo;
    f.prop = { filas, estados: r.estados, pendientes: r.pendientes, cobertura: r.cobertura, vigentes: r.fuentes_vigentes === true, total: r.total,
      confirmaciones: r.confirmaciones || {}, propuestaDoc: r.propuesta_doc || {}, camposItem: r.campos_item || [], camposDoc: r.campos_documento || [] };
    for (const fila of filas) {
      const s = f.sel[fila.id] || (f.sel[fila.id] = {});
      for (const c of controlesDeConfirmacion(f.prop.camposItem, fila, S.tipo)) {
        if (c.confirmado || s[c.nombre] === undefined) s[c.nombre] = c.valor;
      }
    }
    for (const c of controlesDeDocumento(f.prop.camposDoc, f.prop.propuestaDoc, f.prop.confirmaciones, S.tipo)) {
      if (c.confirmado || f.docSel[c.nombre] === undefined) f.docSel[c.nombre] = c.valor;
    }
  }

  // ── sondeo: se corta al terminar y al salir de la pantalla ─────────────────────────────────────────────────
  function programar() {
    detener();
    const ms = intervaloDeConsulta(F().trabajo);
    if (ms === null || !vivo()) return;
    S.temporizador = setTimeout(sondear, ms);
  }
  async function sondear() {
    S.temporizador = null;
    const f = F();
    if (!vivo() || !f.trabajo) return;
    const antes = f.trabajo;
    try {
      const r = await llamar('trabajos/' + encodeURIComponent(antes.id), 'GET');
      if (!vivo() || S.f !== f) return;
      f.fallos = 0;
      f.trabajo = r.trabajo;
    } catch (e) {
      if (!vivo() || S.f !== f) return;
      f.fallos += 1;
      if (e.estado === 0 && f.fallos < 5) { programar(); return; }
      fallar(e);
      return;
    }
    if (intervaloDeConsulta(f.trabajo) !== null) {
      if (f.trabajo.tandas_hechas !== antes.tandas_hechas) avisar('Redactando: ' + f.trabajo.tandas_hechas + ' de ' + f.trabajo.tandas_total + ' tandas hechas.');
      pintar();
      programar();
      return;
    }
    try {
      if (estadoVisible(f.trabajo).puede.revisar) await cargarPropuesta();
    } catch (e) { fallar(e); }
    if (!vivo() || S.f !== f) return;
    avisar('Terminó la redacción: ' + estadoVisible(f.trabajo).rotulo.toLowerCase() + '.', f.trabajo.estado === 'listo' ? 'bien' : 'atencion');
    refrescarSelector();
    pintar('revision');
  }

  async function refrescarSelector() {
    try { await cargarEstado(); } catch (_) { /* queda lo último que se vio */ }
    if (vivo()) pintarSelector();
  }

  // ── acciones ────────────────────────────────────────────────────────────────────────────────────────────────
  async function conOcupado(fn, foco) {
    if (S.ocupado) return;
    const f = F();
    S.ocupado = true; pintar(foco);
    try { await fn(); } catch (e) { fallar(e); } finally { S.ocupado = false; if (vivo() && S.f === f) pintar(S.foco || foco); }
  }

  const estimar = () => conOcupado(async () => {
    avisar('');
    F().estim = await post('estimar', { modo: modo() });
    if (vivo()) S.foco = 'confirmar';
  }, 'estimar');

  const iniciar = () => conOcupado(async () => {
    avisar('');
    const f = F();
    try {
      const r = await post('trabajos', { modo: modo(), confirmo_maximo_usd: f.estim.maximo_usd });
      f.trabajo = r.trabajo; f.estim = null; f.prop = null;
      if (r.reutilizado) { await cargarPropuesta(); avisar('Ya había un trabajo redactado con estas mismas fuentes: se muestra para revisar, sin volver a cobrar.', 'atencion'); }
      else avisar('Quedó en cola. La redacción corre en segundo plano.', 'bien');
      programar();
      refrescarSelector();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && d.reason === 'estimado_cambio' && d.estimado && f.estim) {
        f.estim = { ...f.estim, maximo_usd: d.estimado.maximo_usd, estimado_usd: d.estimado.estimado_usd, techo_teorico_usd: d.estimado.techo_usd };
        throw e;
      }
      if (e.estado === 409 && (d.reason === 'hay_parcial' || d.reason === 'trabajo_en_curso')) { f.estim = null; fallar(e); await cargar(); return; }
      throw e;
    }
  }, 'confirmar');

  const cancelar = () => conOcupado(async () => {
    const r = await post('trabajos/' + encodeURIComponent(F().trabajo.id) + '/cancelar');
    F().trabajo = r.trabajo;
    avisar('Se pidió cancelar: termina la tanda en curso y queda lo ya redactado.', 'atencion');
    programar();
  }, 'cancelar');

  const continuar = (confirmo) => conOcupado(async () => {
    const f = F();
    try {
      const r = await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/reanudar', confirmo === undefined ? {} : { confirmo_maximo_usd: confirmo });
      f.trabajo = r.trabajo; f.reanudar = null; f.prop = null;
      avisar('Se retomó la redacción desde la primera tanda sin redactar.', 'bien');
      programar();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && (d.reason === 'falta_confirmar' || d.reason === 'estimado_cambio') && d.estimado) {
        f.reanudar = { maximo: d.estimado.maximo_usd, estimado: d.estimado.estimado_usd, tandas: d.estimado.tandas, saldo: d.saldo_usd };
        if (d.reason === 'estimado_cambio') throw e;
        return;
      }
      throw e;
    }
  }, 'continuar');

  // Lo que se confirma con una decisión: los campos que el perfil exige a la clase del elemento, con lo que se ve en cada selector.
  function confirmarDe(fila) {
    const sel = F().sel[fila.id] || {};
    const salida = {};
    for (const c of camposItem()) {
      if (!seExigeA(c, fila.clase)) continue;
      if (typeof sel[c.nombre] !== 'string' || !sel[c.nombre]) return { falta: c.rotulo };
      salida[c.nombre] = sel[c.nombre];
    }
    return { valores: salida };
  }

  async function decidir(ids, decision, extra, foco) {
    if (S.ocupado) return false;
    const f = F();
    let ok = false;
    S.ocupado = true; f.errorFila = null; pintar(foco);
    try {
      const sinConfirmar = decision === 'descartar' || decision === 'pendiente';
      const lotes = new Map();           // mismos valores confirmados por lote: lo que la persona ve en cada fila
      for (const id of ids) {
        const fila = f.prop.filas.find((x) => x.id === id);
        let clave = '-';
        if (!sinConfirmar && fila) {
          const c = confirmarDe(fila);
          if (c.falta) {
            f.errorFila = { id, texto: 'Elegí «' + c.falta + '» antes de ' + (decision === 'aceptar' ? 'aceptar' : 'seguir') + '.' };
            return false;
          }
          clave = JSON.stringify(c.valores);
        }
        if (!lotes.has(clave)) lotes.set(clave, []);
        lotes.get(clave).push(id);
      }
      for (const [clave, lista] of lotes) {
        const confirmar = clave === '-' ? null : JSON.parse(clave);
        for (let i = 0; i < lista.length; i += MAX_IDS) {
          const pedido = { ids: lista.slice(i, i + MAX_IDS), decision, ...(confirmar && Object.keys(confirmar).length ? { confirmar } : {}), ...(extra || {}) };
          await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/revision', pedido);
          if (!vivo() || S.f !== f) return false;
        }
      }
      await cargarPropuesta();
      ok = true;
    } catch (e) {
      const m = mensajeDeErrorApi(e, S.tipo, camposItem(), camposDoc());
      if (ids.length === 1 && m) f.errorFila = { id: ids[0], texto: m }; else fallar(e);
      try { await cargarPropuesta(); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      S.ocupado = false;
      if (vivo() && S.f === f) pintar(foco);
    }
    return ok;
  }

  // Confirmaciones del documento: se mandan los valores elegidos en el panel; lo que quedó sin elegir no se manda.
  async function confirmarDocumento() {
    if (S.ocupado) return;
    const f = F();
    const valores = {};
    for (const c of camposDoc()) {
      const v = f.docSel[c.nombre];
      if (v === undefined || v === null || v === '') continue;
      valores[c.nombre] = c.tipo === 'entero' ? Number(v) : v;
    }
    f.errorDoc = null;
    if (!Object.keys(valores).length) { f.errorDoc = 'Elegí al menos un valor para confirmar.'; pintar('doc-confirmar'); return; }
    S.ocupado = true; pintar('doc-confirmar');
    try {
      await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/confirmaciones', { valores });
      await cargarPropuesta();
      avisar('Se confirmaron los datos del documento.', 'bien');
    } catch (e) {
      const m = mensajeDeErrorApi(e, S.tipo, camposItem(), camposDoc());
      f.errorDoc = m || mensajeDeError(null, null, S.tipo);
      try { await cargarPropuesta(); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      S.ocupado = false;
      if (vivo() && S.f === f) pintar('doc-confirmar');
    }
  }

  async function abrirConsentimiento() {
    let est;
    try { est = await api('/api/projects/' + pid + '/agentes/estado', { senal: ctx.senal }); } catch (e) { fallar(e); return; }
    if (!vivo()) return;
    const c = est && est.consentimiento;
    if (!c) { avisar('No se pudo leer el texto del consentimiento.', 'error'); return; }
    abrirDialogo(ctx.vista, {
      titulo: 'Consentimiento para enviar datos al proveedor de IA', intro: c.texto || '', campos: [], textoOk: 'Doy el consentimiento',
      destinoFoco: () => cuerpo.querySelector('[data-foco="consentimiento"]') || titulo,
      alEnviar: async () => {
        try { await api('/api/projects/' + pid + '/agentes/consentimiento', { metodo: 'POST', cuerpo: { version: c.version_actual }, senal: ctx.senal }); }
        catch (e) { throw new Error(mensajeDeErrorApi(e, S.tipo)); }
        await cargar();
      }
    });
  }

  function abrirGuardar() {
    const f = F();
    const cont = contadores(f.prop.estados);
    const nuevoModo = f.trabajo.modo;
    abrirDialogo(ctx.vista, {
      titulo: 'Guardar el ' + rot(),
      intro: 'Se va a guardar como borrador un ' + rot() + ' con ' + cont.total_guardar + ' ' + U(cont.total_guardar) + ': ' + cont.aceptados + ' aceptado(s)'
        + (cont.fuera ? ' y ' + cont.fuera + ' fuera de alcance' : '') + '. '
        + (nuevoModo === 'agregar' ? 'Se agregan al ' + rot() + ' existente: no se renumera ni se toca lo que ya estaba.' : 'Se crea el documento ' + rot() + ' del proyecto.')
        + ' Antes de escribir, el motor de análisis revisa la coherencia: si encuentra problemas, no se guarda nada.',
      campos: [], textoOk: 'Guardar ' + rot(),
      destinoFoco: () => cuerpo.querySelector('[data-foco="guardado"], [data-foco="guardar"]') || titulo,
      alEnviar: async () => {
        try {
          const r = await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/guardar', { confirmo_total: cont.total_guardar });
          if (!vivo() || S.f !== f) return;
          f.guardado = r; f.trabajo = null; f.ultimo = r.trabajo || null; f.prop = null; f.editando = null;
          avisar('El ' + rot() + ' se guardó como borrador.', 'bien');
          pintar('guardado');
          refrescarSelector();
        } catch (e) {
          const mensaje = mensajeDeErrorApi(e, S.tipo, camposItem(), camposDoc());
          if (e.estado === 409 || e.estado === 404) { try { await cargarPropuesta(); } catch (_) { /* se muestra lo anterior */ } if (vivo()) pintar(); }
          throw new Error(mensaje || mensajeDeError(null, null, S.tipo));
        }
      }
    });
  }

  // ── selector ────────────────────────────────────────────────────────────────────────────────────────────────
  function elegir(t) {
    if (t === S.tipo) return;
    detener();
    S.tipo = t;
    S.f = flujoNuevo();
    S.foco = null;
    avisar('');
    try { history.replaceState(null, '', buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'redactar', doc: t })); } catch (_) { /* sin historial: no pasa nada */ }
    pintarSelector();
    pintar();
    const f = S.f;
    cargar().catch((e) => { if (!vivo() || S.f !== f) return; f.cargando = false; pintarError(e); });
  }

  function pintarSelector() {
    vaciar(selectorNodo);
    if (!S.docs.length) return;
    selectorNodo.append(el('section', { class: 'sv-redactar-selector', 'aria-labelledby': 'sv-red-sel' },
      el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-red-sel' }, '¿Qué documento querés redactar?'),
      el('ul', { class: 'sv-redactar-docs' }, S.docs.map((d) => {
        const e = estadoDeDocumento(d);
        const avisos = avisosDeEstado(d);
        const activo = d.tipo === S.tipo;
        const pj = personaje(d.tipo, 'chico');
        return el('li', null, el('button', { type: 'button', class: 'sv-redactar-doc' + (activo ? ' sv-redactar-doc--activo' : '') + (e.ofrece ? '' : ' sv-redactar-doc--apagado'),
          'aria-pressed': activo ? 'true' : 'false', disabled: !e.ofrece, dataset: { doc: d.tipo }, on: { click: () => elegir(d.tipo) } },
        el('span', { class: 'sv-redactar-doc__cab' }, pj, el('span', { class: 'sv-redactar-doc__nombre' }, ROTULO_DOC[d.tipo] || d.tipo)),
        el('span', { class: 'sv-redactar-doc__titulo' }, NOMBRE_DOC[d.tipo] || ''),
        el('span', { class: 'sv-pildora sv-pildora--' + e.clase }, e.etiqueta),
        e.motivo ? el('span', { class: 'sv-redactar-doc__nota sv-sub' }, e.motivo) : null,
        ...avisos.map((a) => el('span', { class: 'sv-redactar-doc__nota sv-redactar-doc__aviso' }, a))));
      }))));
  }

  // Quién redacta el documento (decorativo: el nombre del documento ya está al lado en texto). Sin el dibujo la pantalla se ve igual.
  function personaje(t, tamano, pensando) {
    const id = personajeDe(t);
    return id && window.Personajes ? window.Personajes.crear(id, tamano, { decorativo: true, pensando: !!pensando }) : null;
  }

  function pintarError(e) {
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, mensajeDeErrorApi(e, S.tipo)));
  }

  // ── pintura ─────────────────────────────────────────────────────────────────────────────────────────────────
  function pintar(foco) {
    if (!vivo()) return;
    const area = ctx.vista.closest('main');
    const y = area ? area.scrollTop : 0;
    if (foco) S.foco = foco;
    vaciar(cuerpo);
    const f = F();
    if (!S.tipo) cuerpo.appendChild(el('p', { class: 'sv-sub', role: 'status' }, S.docs.length ? 'Elegí un documento para empezar.' : 'No hay ningún documento para redactar en este servidor.'));
    else if (f.cargando) cuerpo.appendChild(el('p', { class: 'sv-sub', role: 'status' }, 'Cargando…'));
    else cuerpo.append(...[encabezadoDoc(), pasos(), f.guardado ? panelGuardado() : null, panelRequisitos(), panelEstimar(), panelAvance(), panelRevision()].filter(Boolean));
    if (S.foco) {
      const n = cuerpo.querySelector('[data-foco="' + S.foco.replace(/[^A-Za-z0-9_-]/g, '') + '"]');
      if (n) n.focus({ preventScroll: true });
      S.foco = null;
    }
    if (area) area.scrollTop = y;
  }

  function encabezadoDoc() {
    const pj = personaje(S.tipo, 'mediano', S.ocupado || (F().trabajo && intervaloDeConsulta(F().trabajo) !== null));
    if (!pj) return null;
    return el('div', { class: 'sv-redactar-encabezado' }, pj, el('h2', { class: 'sv-redactor__subtitulo' }, (ROTULO_DOC[S.tipo] || '') + ' · ' + (NOMBRE_DOC[S.tipo] || '')));
  }

  function pasoActual() {
    const f = F();
    if (f.guardado) return 'guardar';
    if (f.trabajo && intervaloDeConsulta(f.trabajo) !== null) return 'avance';
    if (f.trabajo && f.prop) return 'revision';
    if (f.trabajo) return 'avance';
    if (puedeRedactar(f.pre, S.tipo)) return 'estimar';
    return 'requisitos';
  }

  function pasos() {
    const actual = pasoActual();
    const i = PASOS.indexOf(actual);
    return el('ol', { class: 'sv-redactor-pasos', 'aria-label': 'Pasos para redactar el ' + rot() }, PASOS.map((p, k) =>
      el('li', { class: 'sv-redactor-paso' + (k < i ? ' sv-redactor-paso--hecho' : '') + (k === i ? ' sv-redactor-paso--actual' : ''), 'aria-current': k === i ? 'step' : null },
        el('span', { class: 'sv-redactor-paso__n', 'aria-hidden': 'true' }, String(k + 1)), ROTULO_PASO[p],
        k < i ? el('span', { class: 'sv-redactor-solo-lector' }, ' (hecho)') : null)));
  }

  function enlaceA(seccion, texto) {
    return el('a', { class: 'sv-redactor-enlace', href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion }) }, texto);
  }
  const falta = (texto) => el('li', { class: 'sv-redactor-req-previo sv-redactor-req-previo--falta' }, el('span', { class: 'sv-pildora sv-pildora--error' }, 'Falta'), ' ', texto);

  function panelRequisitos() {
    const f = F();
    const filas = filasRequisitos(f.pre, S.tipo);
    const listo = puedeRedactar(f.pre, S.tipo);
    const cons = f.pre.consentimiento || {};
    const extra = [];
    if (f.pre.agentes_encendidos !== true) extra.push(falta('Los agentes están apagados en este servidor.'));
    if (f.pre.puede_redactar !== true) extra.push(falta('Tu cuenta no puede redactar el ' + rot() + ' en este proyecto.'));
    const avisos = avisosDe(f.pre, S.tipo);
    const cruzados = (S.docs.find((d) => d.tipo === S.tipo) || {}).avisos_cruzados || [];
    const delDoc = [...cruzados.map((c) => avisoDeDocumento(c, S.tipo)).filter(Boolean)];
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-req' },
      el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-req' }, 'Requisitos previos'),
      el('ul', { class: 'sv-redactor-lista' }, filas.map((r) => el('li', { class: 'sv-redactor-req-previo' + (r.ok ? '' : ' sv-redactor-req-previo--falta') },
        el('span', { class: 'sv-pildora ' + (r.ok ? 'sv-pildora--bien' : 'sv-pildora--error') }, r.ok ? 'Listo' : 'Falta'), ' ', r.rotulo,
        r.detalle ? el('span', { class: 'sv-redactor-detalle' }, r.detalle) : null,
        r.destino ? enlaceA(r.destino, DESTINOS[r.destino]) : null,
        r.clave === 'consentimiento' && !r.ok && cons.puede_darlo
          ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'consentimiento' }, on: { click: abrirConsentimiento } }, 'Ver y dar el consentimiento')
          : (r.clave === 'consentimiento' && !r.ok ? el('span', { class: 'sv-redactor-detalle' }, 'Pedile a quien administra el proyecto que lo dé.') : null))), extra),
      avisos.length || delDoc.length ? el('div', { class: 'sv-aviso sv-aviso--atencion' }, el('p', { class: 'sv-redactor-aviso-titulo' }, 'Avisos'),
        el('ul', { class: 'sv-redactor-lista' }, [...avisos, ...delDoc].map((a) => el('li', null, a)))) : null,
      listo ? el('p', { class: 'sv-sub' }, 'Todo está en orden para redactar.')
        : el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, 'Todavía no se puede redactar el ' + rot() + '. Resolvé lo que falta y volvé a comprobar.',
          ' ', el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'comprobar' }, on: { click: () => conOcupado(cargar, 'comprobar') } }, 'Volver a comprobar')));
  }

  function panelEstimar() {
    const f = F();
    if (!puedeRedactar(f.pre, S.tipo) || f.guardado || (f.trabajo && intervaloDeConsulta(f.trabajo) !== null)) return null;
    const m = modo();
    const e = f.estim;
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-est' }, 'Estimar y confirmar')];
    hijos.push(m === 'agregar'
      ? el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El proyecto ya tiene un ' + rot() + ' (revisión ' + f.pre.documento.rev + '). El redactor va a agregar ' + U(2) + ' nuevos: no renumera lo existente, los ids que ya están no cambian.')
      : el('p', { class: 'sv-sub' }, 'El proyecto todavía no tiene ' + rot() + ': se va a crear desde cero a partir de las fuentes del proyecto.'));
    hijos.push(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'estimar' }, disabled: S.ocupado || !m, on: { click: estimar } }, e ? 'Estimar de nuevo' : 'Estimar costo'));
    if (e) {
      hijos.push(el('dl', { class: 'sv-redactor-datos' },
        ...[['Tandas', String(e.tandas)], ['Costo estimado', formatoUsd(e.estimado_usd)], ['Máximo que se podría cobrar', formatoUsd(e.maximo_usd)],
          ['Saldo del proyecto', formatoUsd(e.saldo_usd)], ['Tope del proyecto', formatoUsd(e.tope_usd)]].flatMap(([k, v]) => [el('dt', null, k), el('dd', null, v)])));
      if (Array.isArray(e.plan) && e.plan.length) {
        hijos.push(el('ul', { class: 'sv-redactor-lista sv-redactor-plan' }, e.plan.map((t) => el('li', null,
          (/^T\d{2,3}$/.test(t.id) ? t.id : 'Tanda') + ' · ' + rotuloClase(t.clase) + ' · ' + t.items + ' ítem(s), ' + t.pasos + ' paso(s) del mapa'))));
      }
      const bloqueo = e.hay_otro_en_marcha ? 'Ya hay una redacción en marcha en este proyecto.' : e.alcanza === false ? mensajeDeError('saldo_insuficiente', null, S.tipo)
        : e.consentimiento && e.consentimiento.vigente === false ? mensajeDeError('sin_consentimiento', null, S.tipo) : null;
      if (bloqueo) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, bloqueo));
      const hay = e.existente || {};
      if (hay.listo || hay.continuable) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion' },
        'Ya hay un trabajo con estas mismas fuentes (' + (hay.listo ? 'ya redactado' : 'a medias') + '). Recargá la pantalla para verlo: no se cobra de nuevo lo ya redactado.'));
      hijos.push(el('p', { class: 'sv-redactor-maximo' }, 'Al confirmar autorizás un gasto de hasta ', el('strong', null, formatoUsd(e.maximo_usd)), ' en este trabajo.'));
      hijos.push(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'confirmar' }, disabled: S.ocupado || !!bloqueo || !!hay.listo || !!hay.continuable, on: { click: iniciar } },
        'Confirmar máximo y redactar'));
    }
    const raiz = el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-est' }, hijos);
    if (f.trabajo && !e) return el('details', { class: 'sv-redactor-panel' }, el('summary', null, 'Empezar un trabajo nuevo'), raiz);
    return raiz;
  }

  function panelAvance() {
    const f = F();
    const t = f.trabajo;
    if (!t) return null;
    const v = estadoVisible(t);
    const activo = intervaloDeConsulta(t) !== null;
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-avance' }, 'Avance'),
      el('p', null, el('span', { class: 'sv-pildora sv-pildora--' + v.tono }, v.rotulo), t.cancelando ? ' Cancelando: termina la tanda en curso.' : null,
        ' ', t.modo === 'agregar' ? 'Modo agregar.' : 'Modo nuevo.'),
      el('p', null, el('progress', { class: 'sv-redactor-barra', max: Math.max(1, t.tandas_total), value: Math.min(t.tandas_hechas, Math.max(1, t.tandas_total)), 'aria-label': 'Tandas hechas' }),
        ' ', t.tandas_hechas + ' de ' + t.tandas_total + ' tandas'),
      el('p', { class: 'sv-sub' }, 'Gastado: ' + formatoUsd(t.gastado_usd) + ' · estimado ' + formatoUsd(t.estimado_usd) + ' · máximo confirmado ' + formatoUsd(t.maximo_usd))];
    if (Array.isArray(t.progreso) && t.progreso.length) hijos.push(el('ul', { class: 'sv-redactor-lista' }, t.progreso.map((p) => el('li', null, resumenTanda(p)))));
    if (t.error) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, t.error.mensaje || mensajeDeError(t.error.codigo, null, S.tipo)));
    const acc = [];
    if (v.puede.cancelar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'cancelar' }, disabled: S.ocupado || t.cancelando, on: { click: cancelar } }, 'Cancelar'));
    if (v.puede.continuar && !f.reanudar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'continuar' }, disabled: S.ocupado, on: { click: () => continuar() } }, 'Continuar'));
    if (acc.length) hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    if (f.reanudar) hijos.push(el('div', { class: 'sv-aviso sv-aviso--atencion' },
      el('p', null, 'Lo que falta redactar cuesta unos ' + formatoUsd(f.reanudar.estimado) + ', con un máximo de ' + formatoUsd(f.reanudar.maximo) + '. Saldo del proyecto: ' + formatoUsd(f.reanudar.saldo) + '. Lo ya redactado no se vuelve a cobrar.'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'confirmar-continuar' }, disabled: S.ocupado, on: { click: () => continuar(f.reanudar.maximo) } }, 'Confirmar máximo y continuar')));
    if (activo) hijos.push(el('p', { class: 'sv-sub' }, 'Esta pantalla se actualiza sola mientras se redacta.'));
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-avance' }, hijos);
  }

  function panelGuardado() {
    const r = F().guardado;
    const doc = r.documento || {};
    const ids = Array.isArray(r.ids) ? r.ids.filter((i) => typeof i === 'string' && RE_ID_DOC.test(i)).slice(0, 80) : [];
    const avisos = (Array.isArray(r.avisos) ? r.avisos : []).map((c) => avisoDeDocumento(c, S.tipo)).filter(Boolean);
    return el('section', { class: 'sv-redactor-panel sv-redactor-panel--bien', 'aria-labelledby': 'sv-rur-ok' },
      el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-ok', tabindex: '-1', dataset: { foco: 'guardado' } }, rot() + ' guardado'),
      el('p', null, 'Se guardó el documento ', el('strong', null, typeof doc.code === 'string' ? doc.code : rot()), doc.rev ? ' (revisión ' + doc.rev + ')' : null,
        ' como borrador, con ' + (Number.isInteger(r.agregados) ? r.agregados : 0) + ' ' + U(r.agregados) + (Number.isInteger(r.fuera_de_alcance) && r.fuera_de_alcance ? ' (' + r.fuera_de_alcance + ' fuera de alcance)' : '') + '.'),
      ids.length ? el('p', { class: 'sv-sub' }, 'Ids: ' + ids.join(', ')) : null,
      avisos.length ? el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, el('ul', { class: 'sv-redactor-lista' }, avisos.map((a) => el('li', null, a)))) : null,
      el('a', { class: 'sv-btn sv-btn--primario sv-redactor-enlace-boton', dataset: { foco: 'abrir' },
        href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos', doc: typeof doc.code === 'string' ? doc.code : undefined }) }, 'Abrir en Documentos'),
      el('p', { class: 'sv-sub' }, 'Lo encontrás en la sección Documentos del proyecto, como borrador. Falta revisarlo y mandarlo a firmas desde ahí.'));
  }

  const pildoraFila = (fila) => {
    const [t, tono] = ESTADO_FILA[fila.estado] || ['Propuesto', 'neutro'];
    return el('span', { class: 'sv-pildora sv-pildora--' + tono }, t);
  };

  function panelRevision() {
    const f = F();
    if (!f.trabajo || !f.prop) return null;
    const p = f.prop, t = f.trabajo, v = estadoVisible(t);
    const cont = contadores(p.estados);
    const permiteFuera = decisiones().includes('fuera_alcance');
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-rev' }, 'Revisar la propuesta')];
    hijos.push(el('p', { class: 'sv-sub' }, 'Cada ' + U(1) + ' trae su fuente. Lo que se pide confirmar queda «propuesto» hasta que lo confirmes: aceptar'
      + (permiteFuera ? ', editar o mandar a fuera de alcance' : ' o editar') + ' lo confirma con lo que ves en los selectores.'));
    const sinConf = sinConfirmarPorCampo(p.pendientes, p.camposItem);
    hijos.push(el('ul', { class: 'sv-redactor-contadores', 'aria-label': 'Resumen de la revisión' },
      [['Aceptados', cont.aceptados, 'bien'], ['Pendientes de decidir', cont.pendientes, cont.pendientes ? 'atencion' : 'neutro'], ['Descartados', cont.descartados, 'neutro'],
        ...(permiteFuera ? [['Fuera de alcance', cont.fuera, 'neutro']] : []),
        ...sinConf.map((c) => ['Sin confirmar ' + c.rotulo.charAt(0).toLowerCase() + c.rotulo.slice(1), c.n, c.n ? 'atencion' : 'neutro'])]
        .map(([k, n, tono]) => el('li', { class: 'sv-redactor-contador' }, el('span', { class: 'sv-pildora sv-pildora--' + tono }, String(n)), ' ' + k))));
    if (!p.vigentes) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, mensajeDeError('fuentes_cambiaron', null, S.tipo) + ' Por eso no se puede calcular la cobertura ni guardar.'));
    const des = descartesPorMotivo(t.descartados);
    if (des.length) hijos.push(el('details', { class: 'sv-redactor-detalles' }, el('summary', null, 'Descartados automáticamente (' + des.reduce((a, d) => a + d.n, 0) + ')'),
      el('ul', { class: 'sv-redactor-lista' }, des.map((d) => el('li', null, d.n + ' · ' + d.texto)))));
    hijos.push(coberturaPanel(p.cobertura));
    if (p.camposDoc.length) hijos.push(panelDocumento());
    if (!p.filas.length) hijos.push(el('p', { class: 'sv-sub' }, 'La redacción no dejó ningún ' + U(1) + ' para revisar.'));
    let n = 0;
    for (const g of agruparPropuesta(p.filas, p.camposItem)) {
      const idsPend = g.filas.filter((x) => x.estado === 'propuesto').map((x) => x.id);
      hijos.push(el('section', { class: 'sv-redactor-grupo' },
        el('div', { class: 'sv-redactor-grupo__cab' },
          el('h3', { class: 'sv-redactor-grupo__titulo' }, g.grupo), el('span', { class: 'sv-pildora sv-pildora--neutro' }, rotuloClase(g.clase)),
          el('span', { class: 'sv-sub' }, g.filas.length + ' ' + U(g.filas.length) + ' · ' + g.pendientes + ' sin confirmar'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'grupo-' + g.tandas[0] + '-' + g.clase },
            disabled: S.ocupado || !idsPend.length, 'aria-label': 'Confirmar todos los de este grupo: ' + g.grupo,
            on: { click: () => decidir(idsPend, 'aceptar', null, 'grupo-' + g.tandas[0] + '-' + g.clase).then((ok) => { if (ok) avisar('Se confirmaron ' + idsPend.length + ' ' + U(idsPend.length) + ' del grupo con lo que se veía en cada uno.', 'bien'); }) } },
          'Confirmar todos los de este grupo')),
        el('div', { class: 'sv-redactor-grupo__nota sv-sub' }, 'Usa lo que ves en cada ' + U(1) + '.'),
        g.filas.map((x) => fila(x, ++n))));
    }
    hijos.push(panelGuardar(cont, v));
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-rev' }, hijos);
  }

  function coberturaPanel(c) {
    if (!c) return el('p', { class: 'sv-sub' }, 'La cobertura no está disponible porque las fuentes cambiaron.');
    const d = filasCobertura(c);
    if (!d) return null;
    return el('div', { class: 'sv-redactor-cobertura' }, el('p', { class: 'sv-sub' }, d.resumen),
      d.listas.map((l) => el('details', { class: 'sv-redactor-detalles' }, el('summary', null, l.titulo),
        l.items.length ? el('ul', { class: 'sv-redactor-lista' }, l.items.map((i) => el('li', null, i))) : el('p', { class: 'sv-sub' }, 'Ninguno.'))),
      (d.notas || []).map((x) => el('p', { class: 'sv-sub' }, x)));
  }

  // Confirmaciones a nivel documento: lo que sugirió el agente viene elegido pero sin confirmar; hasta confirmarlo no se puede guardar.
  function panelDocumento() {
    const f = F(), p = f.prop;
    const ctrl = controlesDeDocumento(p.camposDoc, p.propuestaDoc, p.confirmaciones, S.tipo);
    const nombresPend = new Set(Object.entries(p.pendientes).filter(([k, v]) => k.startsWith('sin_doc_') && v > 0).map(([k]) => k.slice(8)));
    const campo = (c) => {
      const actual = f.docSel[c.nombre];
      const opciones = c.tipo === 'entero' ? opcionesDeEntero(c).map((x) => [String(x), String(x)]) : c.opciones.map((x) => [x, x]);
      const sel = el('select', { class: 'sv-campo sv-redactor-select', id: 'sv-doc-' + c.nombre, disabled: S.ocupado, 'aria-label': c.rotulo,
        on: { change: (e) => { f.docSel[c.nombre] = e.target.value; } } },
      el('option', { value: '', selected: actual === undefined || actual === null || actual === '' }, 'Elegí…'),
      opciones.map(([val, txt]) => el('option', { value: val, selected: String(actual) === val }, txt)));
      const conf = c.confirmado && String(c.valor) === String(actual);
      return el('div', { class: 'sv-redactar-doc-campo' },
        el('label', { class: 'sv-redactor-etiqueta', for: 'sv-doc-' + c.nombre }, c.rotulo + ' ', sel, ' ',
          el('span', { class: 'sv-redactor-marca' + (conf ? ' sv-redactor-marca--ok' : '') }, conf ? 'confirmado' : nombresPend.has(c.nombre) || c.confirmado ? 'sin confirmar' : 'sugerido')),
        c.sugerido !== null && !c.confirmado ? el('p', { class: 'sv-sub sv-redactar-doc-nota' }, 'Sugerencia del agente: ' + c.sugerido + (c.nota ? ' — ' + c.nota : '')) : null,
        c.extra ? el('p', { class: 'sv-sub sv-redactar-doc-nota' }, c.extra) : null);
    };
    return el('section', { class: 'sv-redactor-detalles sv-redactar-doc-panel', 'aria-labelledby': 'sv-red-doc-t' },
      el('h3', { class: 'sv-redactor-grupo__titulo', id: 'sv-red-doc-t' }, 'Confirmaciones del documento'),
      el('p', { class: 'sv-sub' }, 'Estos datos los fija una persona: lo que sugirió el agente viene elegido, pero no vale hasta que lo confirmes. Cambialo si no estás de acuerdo.'),
      el('div', { class: 'sv-redactar-doc-campos' }, ctrl.map(campo)),
      f.errorDoc ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorDoc) : null,
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'doc-confirmar' }, disabled: S.ocupado, on: { click: confirmarDocumento } },
        'Confirmar los datos del documento'));
  }

  function fila(fl, n) {
    const f = F();
    const descartado = fl.estado === 'descartado';
    const etiqueta = ' ' + U(1) + ' ' + n;
    const sel = f.sel[fl.id] || (f.sel[fl.id] = {});
    const controles = controlesDeConfirmacion(camposItem(), fl, S.tipo);
    const bt = (texto, fn, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--secundario'), 'aria-label': texto + etiqueta, disabled: S.ocupado,
      dataset: { foco: 'req-' + fl.id + '-' + texto.split(' ')[0] }, on: { click: fn } }, texto);
    const foco = 'req-' + fl.id;
    const hijos = [el('div', { class: 'sv-redactor-req__cab' }, el('span', { class: 'sv-redactor-req__n' }, '#' + n), pildoraFila(fl), fl.editado ? el('span', { class: 'sv-sub' }, 'texto editado por la persona') : null)];
    const max = desc().textoMax;
    if (f.editando === fl.id) {
      const caja = el('textarea', { class: 'sv-campo', rows: 3, maxlength: max * 2, 'aria-label': 'Texto del' + etiqueta, dataset: { foco: foco + '-texto' } });
      caja.value = fl.texto;
      const cuenta = el('span', { class: 'sv-sub', 'aria-live': 'off' }, '');
      const actualizar = () => { const l = caja.value.split(/\s+/).filter(Boolean).join(' ').length; cuenta.textContent = l + ' de ' + max + ' caracteres (mínimo ' + TEXTO_MIN + ')'; };
      caja.addEventListener('input', actualizar); actualizar();
      hijos.push(el('div', { class: 'sv-redactor-edicion' }, caja, cuenta,
        f.errorFila && f.errorFila.id === fl.id ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto) : null,
        el('div', { class: 'sv-redactor-acciones' },
          el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: S.ocupado, 'aria-label': 'Guardar texto del' + etiqueta, on: { click: async () => {
            const tx = caja.value.split(/\s+/).filter(Boolean).join(' ');
            if (tx.length < TEXTO_MIN || tx.length > max) { f.errorFila = { id: fl.id, texto: mensajeDeError('largo', 'texto', S.tipo) }; pintar(foco + '-texto'); return; }
            const ok = await decidir([fl.id], 'editar', { texto: tx }, foco + '-Editar');
            if (ok) { f.editando = null; pintar(foco + '-Editar'); }
          } } }, 'Guardar texto'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: S.ocupado, 'aria-label': 'Cancelar la edición del' + etiqueta, on: { click: () => { f.editando = null; f.errorFila = null; pintar(foco + '-Editar'); } } }, 'Cancelar edición'))));
    } else {
      hijos.push(el('p', { class: 'sv-redactor-req__texto' + (descartado ? ' sv-redactor-req__texto--descartado' : '') }, fl.texto));
    }
    for (const d of detalleDeFila(S.tipo, fl)) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, d.texto === null ? d.rotulo + '.' : d.rotulo + ': ' + d.texto));
    hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Fuente: ' + textoFuente(fl)));
    if (fl.nota_ref) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Lleva una nota del documento de origen.'));
    if (!descartado && controles.length) hijos.push(el('div', { class: 'sv-redactor-req__clasif' }, controles.map((c) => {
      const actual = sel[c.nombre];
      const caja = el('select', { class: 'sv-campo sv-redactor-select', 'aria-label': c.rotulo + ' del' + etiqueta, disabled: S.ocupado,
        on: { change: (e) => { sel[c.nombre] = e.target.value; f.sel[fl.id] = sel; } } },
      c.propuesto === null && !c.confirmado ? el('option', { value: '', selected: !actual }, 'Elegí…') : null,
      c.opciones.map((o) => el('option', { value: o, selected: actual === o }, rotuloOpcion(c.nombre, o))));
      const textoMarca = c.confirmado ? 'confirmado' : (c.nombre === 'criticidad' && fl.criticidad_origen === 'hlra' ? 'propuesto por el HLRA' : c.propuesto !== null ? 'propuesto por el agente' : 'sin proponer');
      return el('label', { class: 'sv-redactor-etiqueta' }, c.rotulo + ' ', caja, ' ', el('span', { class: 'sv-redactor-marca' + (c.confirmado ? ' sv-redactor-marca--ok' : '') }, textoMarca));
    })));
    if (f.errorFila && f.errorFila.id === fl.id && f.editando !== fl.id) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto));
    if (f.editando !== fl.id) {
      const permitidas = decisiones();
      const acc = descartado ? [bt('Volver a pendiente', () => decidir([fl.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')]
        : [permitidas.includes('aceptar') ? bt('Aceptar', () => decidir([fl.id], 'aceptar', null, foco + '-Aceptar'), fl.estado === 'propuesto' ? 'sv-btn--primario' : 'sv-btn--secundario') : null,
          permitidas.includes('editar') ? bt('Editar', () => { f.editando = fl.id; f.errorFila = null; pintar(foco + '-texto'); }) : null,
          permitidas.includes('descartar') ? bt('Descartar', () => decidir([fl.id], 'descartar', null, foco + '-Descartar'), 'sv-btn--discreto') : null,
          permitidas.includes('fuera_alcance') ? bt('Fuera de alcance', () => decidir([fl.id], 'fuera_alcance', null, foco + '-Fuera'), 'sv-btn--discreto') : null,
          ...(fl.estado !== 'propuesto' ? [bt('Volver a pendiente', () => decidir([fl.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')] : [])].filter(Boolean);
      hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    }
    return el('article', { class: 'sv-redactor-req sv-redactor-req--' + fl.estado, dataset: { req: fl.id } }, hijos);
  }

  function panelGuardar(cont, v) {
    const f = F(), p = f.prop;
    const motivos = [];
    if (!v.puede.guardar) motivos.push('El trabajo quedó a medias: solo se guarda uno que terminó de redactarse. Continuá la redacción o empezá un trabajo nuevo.');
    if (!puedeGuardar(p.pendientes)) {
      const partes = textosPendientes(p.pendientes, p.camposItem, p.camposDoc);
      motivos.push('Faltan decisiones o confirmaciones' + (partes.length ? ': ' + partes.join(', ') + '.' : '.'));
    }
    if (cont.total_guardar === 0) motivos.push('No hay ningún ' + U(1) + ' aceptado' + (decisiones().includes('fuera_alcance') ? ' ni fuera de alcance' : '') + ' para guardar.');
    if (!p.vigentes) motivos.push('Las fuentes cambiaron desde que se redactó.');
    const habilitado = !motivos.length && !S.ocupado;
    return el('section', { class: 'sv-redactor-guardar', 'aria-labelledby': 'sv-rur-gu' },
      el('h3', { class: 'sv-redactor__subtitulo', id: 'sv-rur-gu' }, 'Guardar el ' + rot()),
      el('p', null, 'Se guardan ' + cont.total_guardar + ' ' + U(cont.total_guardar) + ' (' + cont.aceptados + ' aceptados' + (cont.fuera ? ', ' + cont.fuera + ' fuera de alcance' : '') + ') como borrador. Los descartados no entran.'),
      motivos.length ? el('ul', { class: 'sv-redactor-lista sv-redactor-motivos' }, motivos.map((m) => el('li', null, m))) : null,
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'guardar' }, disabled: !habilitado, on: { click: abrirGuardar } }, 'Guardar ' + rot()));
  }

  // ── arranque ────────────────────────────────────────────────────────────────────────────────────────────────
  try {
    await cargarEstado();
  } catch (e) {
    if (!vivo()) return titulo;
    pintarError(e);
    return titulo;
  }
  if (!vivo()) return titulo;
  const elegible = (t) => S.docs.find((d) => d.tipo === t && estadoDeDocumento(d).ofrece);
  const inicial = (ctx.doc && elegible(ctx.doc)) || S.docs.find((d) => estadoDeDocumento(d).ofrece) || null;
  pintarSelector();
  if (!inicial) {
    pintar();
    return titulo;
  }
  S.tipo = inicial.tipo;
  pintarSelector();
  pintar();
  const f0 = S.f;
  try {
    await cargar();
  } catch (e) {
    if (!vivo() || S.f !== f0) return titulo;
    f0.cargando = false;
    pintarError(e);
  }
  return titulo;
}
