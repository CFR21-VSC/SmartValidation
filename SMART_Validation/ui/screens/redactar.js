// Pantalla «Redactar documentos»: un selector de documento y, para el elegido, el mismo flujo de siempre: requisitos previos, estimar y
// confirmar el máximo, avance, revisión de la propuesta y guardado. Lo propio de cada documento (qué se confirma, qué se pide antes)
// sale de lo que manda el servidor y de la tabla de ui/redactar-logica.js; acá no hay ramas por tipo. El documento que el servidor marca
// `por_codigo` se arma desde la ficha y tiene su propio flujo (./redactar-codigo.js): sin estimación, consentimiento ni trabajo en cola.
// Todo dato del servidor entra como nodo de texto. Lo que se ve de permisos y estado solo se muestra: el servidor decide cada paso.
// Nada del texto de los documentos se guarda en el navegador (ni almacenamiento, ni URL, ni consola): vive solo en la memoria de la página.
import '/js/personajes.js';   // el mismo código de los personajes que usan las otras pantallas (define window.Personajes)
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo, abrirEspera } from '../dialogo.js';
import { buildHash } from '../router.js';
import {
  PASOS, ROTULO_PASO, MAX_IDS, ROTULO_DOC, NOMBRE_DOC, unidadDe, rotuloClase, estadoDeDocumento, documentoExistente, avisosDeEstado, avisoDeDocumento,
  filasRequisitos, avisosDe, citasDesactualizadas, puedeRedactar, modoSegun, controlesDeConfirmacion, controlesDeDocumento, opcionesDeEntero, rotuloOpcion, detalleDeFila,
  agruparPropuesta, leyendaDeGrupo, textosPendientes, puedeGuardar, contadores, sinConfirmarPorCampo, filasCobertura, descartesPorMotivo, avisoDeRiesgosSinRehacer, mensajeDeError, mensajeDeErrorApi,
  estadoVisible, intervaloDeConsulta, textoFuente, formatoUsd, resumenTanda, seExigeA, personajeDe, largoDe, mensajeLargo, grupoSeConfirmaJunto,
  valorInicialDeSelector, valoresAConfirmar, textoPiso, avisoDeResidual, avisoDeAlcance, avisosDeConsolidacion, avisosDeCoherencia, avisosDeControlConsiderado, bloqueConsolidacion, calculoDeFila, textoPrioridad, paresDeRiesgo, camposEditablesDe, camposCambiados, hallazgosDeAutoverificacion, cuerpoDeGuardar, textoCorreccion, rotuloCorreccion, AVISO_CONCLUSION_DESACTUALIZADA, salidasDeHallazgo, TEXTO_SIN_SALIDA,
  partesResaltadas, estadoVerif, salidasDeParcial, preguntaDeBrecha, filaConHallazgoAbierto, filaEnPanelAparte, resumenVerificacion, pasadaSoloVerifica,
  plazoDeGuardadoMs, guardadoIncierto, decidirTrasCorte, formatoReloj, INTERVALO_MS, TEXTO_GUARDANDO, TEXTO_NO_CERRAR, AVISO_GUARDADO_TARDIO,
  MENSAJE_NO_GUARDADO, MENSAJE_SIN_CONFIRMAR, sePuedeEditar
} from '../redactar-logica.js';
import { crearArmadoPorCodigo } from './redactar-codigo.js';

const ESTADO_FILA = { propuesto: ['Propuesto', 'atencion'], aceptado: ['Aceptado', 'bien'], editado: ['Editado y aceptado', 'bien'],
  descartado: ['Descartado', 'neutro'], fuera_alcance: ['Fuera de alcance', 'neutro'] };
const DECISIONES_DEFECTO = ['aceptar', 'editar', 'descartar', 'pendiente'];
const RE_ID_DOC = /^[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6}){0,2}-?\d{1,4}$/;
const DESTINOS = { mapa: 'Ir al mapa del proceso', ficha: 'Ir a la ficha del sistema', documentos: 'Ir a documentos' };

const flujoNuevo = (tipo = null) => ({ tipo, pre: null, trabajo: null, ultimo: null, estim: null, reanudar: null, prop: null, sel: {}, docSel: {}, editando: null,
  errorFila: null, errorDoc: null, guardado: null, guardadoIncierto: false, cargando: true, fallos: 0, verifEstim: null, verificando: false, elegirFuente: null, abrirAparte: null,
  porCodigo: false, armado: null, hallazgos: null, motivo: '', terminal: null });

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
  const esPorCodigo = (t) => S.docs.some((d) => d.tipo === t && d.por_codigo === true);
  const flujoDe = (t) => ({ ...flujoNuevo(t), porCodigo: esPorCodigo(t) });
  const tipo = () => S.tipo;
  const rot = () => ROTULO_DOC[S.tipo] || 'documento';
  const U = (n) => unidadDe(S.tipo, n);

  function avisar(texto, t) {
    aviso.className = 'sv-aviso' + (t ? ' sv-aviso--' + t : '');
    aviso.setAttribute('role', t === 'error' ? 'alert' : 'status');
    aviso.textContent = texto || '';
    aviso.hidden = !texto;
  }
  const camposItem = (f = F()) => (f.prop ? f.prop.camposItem : f.pre ? f.pre.campos_item : []) || [];
  const camposDoc = (f = F()) => (f.prop ? f.prop.camposDoc : f.pre ? f.pre.campos_documento : []) || [];
  const largos = (f = F()) => (f.prop ? f.prop.largos : f.pre ? f.pre.largos : null) || {};
  const mensaje = (e, f) => mensajeDeErrorApi(e, f.tipo, camposItem(f), camposDoc(f));
  // Un error de una acción solo se muestra si la persona sigue en el documento donde la empezó.
  function fallar(e, f = F()) { if (vivo() && S.f === f) { const m = mensaje(e, f); if (m) avisar(m, 'error'); } }
  function ocupar(valor) { S.ocupado = valor; if (vivo()) pintarSelector(); }
  function detener() { if (S.temporizador) { clearTimeout(S.temporizador); S.temporizador = null; } }
  if (ctx.senal) ctx.senal.addEventListener('abort', detener, { once: true });

  // La ruta lleva el tipo del flujo en que empezó la acción (no el seleccionado ahora): el trabajo es de ese documento.
  const llamar = (ruta, metodo, cuerpoPedido, f = F(), limiteMs = 60000) => api('/api/projects/' + pid + '/redactor/' + encodeURIComponent(f.tipo) + '/' + ruta,
    { metodo, cuerpo: cuerpoPedido, senal: ctx.senal, limiteMs });
  const post = (ruta, cuerpoPedido, f = F()) => llamar(ruta, 'POST', cuerpoPedido === undefined ? {} : cuerpoPedido, f);
  const modo = (f = F()) => modoSegun(f.pre);
  const decisiones = () => (F().pre && Array.isArray(F().pre.decisiones) && F().pre.decisiones.length ? F().pre.decisiones : DECISIONES_DEFECTO);

  const armado = crearArmadoPorCodigo({ ctx, pid, vivo, S, titulo, avisar, ocupar, pintar: (foco) => pintar(foco), refrescarSelector: () => refrescarSelector() });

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
    if (f.porCodigo) {
      await armado.cargar(f);
      if (!vivo() || S.f !== f) return;
      f.cargando = false;
      pintar();
      return;
    }
    f.pre = await llamar('precondiciones', 'GET', undefined, f);
    if (!vivo() || S.f !== f) return;
    const lista = (await llamar('trabajos', 'GET', undefined, f)).trabajos || [];
    if (!vivo() || S.f !== f) return;
    const nuevo = lista[0] || null;
    f.ultimo = nuevo && nuevo.guardado ? nuevo : null;
    f.trabajo = nuevo && !nuevo.guardado ? nuevo : null;
    f.prop = null;
    if (f.trabajo && estadoVisible(f.trabajo).puede.revisar) await cargarPropuesta(f);
    if (!vivo() || S.f !== f || S.tipo !== t) return;
    f.cargando = false;
    pintar();
    programar();
  }

  async function cargarPropuesta(f = F()) {
    const filas = [];
    let r = null;
    for (let i = 0; i < 40; i++) {
      r = await llamar('trabajos/' + encodeURIComponent(f.trabajo.id) + '/propuesta?desde=' + filas.length + '&limite=200', 'GET', undefined, f);
      if (!vivo() || S.f !== f) return;
      filas.push(...r.filas);
      if (!r.filas.length || filas.length >= r.total) break;
    }
    f.trabajo = r.trabajo;
    f.prop = { filas, estados: r.estados, pendientes: r.pendientes, cobertura: r.cobertura, vigentes: r.fuentes_vigentes === true, total: r.total,
      confirmaciones: r.confirmaciones || {}, propuestaDoc: r.propuesta_doc || {}, camposItem: r.campos_item || [], camposDoc: r.campos_documento || [],
      largos: r.largos || {}, verificacion: r.verificacion || null, descartados2l: Array.isArray(r.descartados_2l) ? r.descartados_2l : [] };
    for (const fila of filas) {
      const s = f.sel[fila.id] || (f.sel[fila.id] = {});
      for (const c of controlesDeConfirmacion(f.prop.camposItem, fila, f.tipo)) {
        if (c.confirmado || s[c.nombre] === undefined) s[c.nombre] = valorInicialDeSelector(c);     // la sugerencia del agente nunca viene elegida
      }
    }
    for (const c of controlesDeDocumento(f.prop.camposDoc, f.prop.propuestaDoc, f.prop.confirmaciones, f.tipo)) {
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
      const r = await llamar('trabajos/' + encodeURIComponent(antes.id), 'GET', undefined, f);
      if (!vivo() || S.f !== f) return;
      f.fallos = 0;
      f.trabajo = r.trabajo;
    } catch (e) {
      if (!vivo() || S.f !== f) return;
      f.fallos += 1;
      if (e.estado === 0 && f.fallos < 5) { programar(); return; }
      fallar(e, f);
      return;
    }
    if (intervaloDeConsulta(f.trabajo) !== null) {
      if (f.trabajo.tandas_hechas !== antes.tandas_hechas) avisar('Redactando: ' + f.trabajo.tandas_hechas + ' de ' + f.trabajo.tandas_total + ' tandas hechas.');
      pintar();
      programar();
      return;
    }
    try {
      if (estadoVisible(f.trabajo).puede.revisar) await cargarPropuesta(f);
    } catch (e) { fallar(e, f); }
    if (!vivo() || S.f !== f) return;
    avisar(f.verificando ? 'Terminó la segunda lectura.' : 'Terminó la redacción: ' + estadoVisible(f.trabajo).rotulo.toLowerCase() + '.', f.trabajo.estado === 'listo' ? 'bien' : 'atencion');
    f.verificando = false;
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
    ocupar(true); pintar(foco);
    try { await fn(f); } catch (e) { fallar(e, f); } finally { ocupar(false); if (vivo() && S.f === f) pintar(S.foco || foco); }
  }

  const estimar = () => conOcupado(async (f) => {
    avisar('');
    f.estim = await post('estimar', { modo: modo(f) }, f);
    if (vivo()) S.foco = 'confirmar';
  }, 'estimar');

  const iniciar = () => conOcupado(async (f) => {
    avisar('');
    try {
      const r = await post('trabajos', { modo: modo(f), confirmo_maximo_usd: f.estim.maximo_usd }, f);
      f.trabajo = r.trabajo; f.estim = null; f.prop = null;
      if (r.reutilizado) { await cargarPropuesta(f); avisar('Ya había un trabajo redactado con estas mismas fuentes: se muestra para revisar, sin volver a cobrar.', 'atencion'); }
      else avisar('Quedó en cola. La redacción corre en segundo plano.', 'bien');
      programar();
      refrescarSelector();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && d.reason === 'estimado_cambio' && d.estimado && f.estim) {
        f.estim = { ...f.estim, maximo_usd: d.estimado.maximo_usd, estimado_usd: d.estimado.estimado_usd, techo_teorico_usd: d.estimado.techo_usd };
        throw e;
      }
      if (e.estado === 409 && (d.reason === 'hay_parcial' || d.reason === 'trabajo_en_curso')) { f.estim = null; fallar(e, f); await cargar(); return; }
      throw e;
    }
  }, 'confirmar');

  const cancelar = () => conOcupado(async (f) => {
    const soloVerifica = pasadaSoloVerifica(f.trabajo);
    const r = await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/cancelar', undefined, f);
    f.trabajo = r.trabajo;
    if (r.resultado === 'detenido') avisar('La verificación se detuvo. El trabajo sigue listo, con todo lo ya redactado y decidido.', 'atencion');
    else if (soloVerifica) avisar('Se pidió detener la verificación: termina el lote en curso y el trabajo sigue listo.', 'atencion');
    else avisar('Se pidió cancelar: termina la tanda en curso y queda lo ya redactado.', 'atencion');
    programar();
  }, 'cancelar');

  const continuar = (confirmo) => conOcupado(async (f) => {
    try {
      const r = await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/reanudar', confirmo === undefined ? {} : { confirmo_maximo_usd: confirmo }, f);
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

  // Segunda lectura: el costo de lo pendiente (no gasta), la confirmación del máximo (gasta una sola vez) y la salida de cada hallazgo.
  const rutaVerif = (f, accion) => 'trabajos/' + encodeURIComponent(f.trabajo.id) + '/verificacion/' + accion;
  const estimarVerificacion = () => conOcupado(async (f) => {
    avisar('');
    f.verifEstim = await post(rutaVerif(f, 'estimar'), {}, f);
  }, 'verificar-estimar');

  const verificarPendientes = () => conOcupado(async (f) => {
    try {
      const r = await post(rutaVerif(f, 'pendientes'), { confirmo_maximo_usd: f.verifEstim.maximo_usd }, f);
      f.trabajo = r.trabajo; f.verifEstim = null; f.prop = null; f.verificando = true;
      avisar('Quedó en cola: la segunda lectura corre en segundo plano.', 'bien');
      programar();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && d.reason === 'estimado_cambio' && d.estimado && f.verifEstim) { f.verifEstim = { ...f.verifEstim, ...d.estimado }; throw e; }
      if (e.estado === 409) { f.verifEstim = null; try { await cargarPropuesta(f); } catch (_) { /* queda lo último que se vio */ } }
      throw e;
    }
  }, 'verificar-confirmar');

  async function decidirVerif(fl, salida, origen, foco) {
    if (S.ocupado) return false;
    const f = F();
    let ok = false;
    ocupar(true); f.errorFila = null; pintar(foco);
    try {
      await post(rutaVerif(f, 'decidir'), { id: fl.id, salida, ...(origen ? { origen: { tipo: origen.tipo, ref: origen.ref } } : {}) }, f);
      f.elegirFuente = null;
      await cargarPropuesta(f);
      ok = true;
    } catch (e) {
      f.errorFila = { id: fl.id, texto: mensaje(e, f) || mensajeDeError(null, null, f.tipo) };
      try { await cargarPropuesta(f); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      ocupar(false);
      if (vivo() && S.f === f) pintar(foco);
    }
    return ok;
  }

  // Lo que se confirma con una decisión: los campos que el perfil exige a la clase del elemento, con lo que se ve en cada selector.
  function confirmarDe(fila, f = F()) {
    return valoresAConfirmar(camposItem(f), { ...fila, tipo: f.tipo }, f.sel[fila.id] || {});
  }

  async function decidir(ids, decision, extra, foco) {
    if (S.ocupado) return false;
    const f = F();
    let ok = false;
    ocupar(true); f.errorFila = null; pintar(foco);
    try {
      const sinConfirmar = decision === 'descartar' || decision === 'pendiente';
      const lotes = new Map();           // mismos valores confirmados por lote: lo que la persona ve en cada fila
      for (const id of ids) {
        const fila = f.prop.filas.find((x) => x.id === id);
        let clave = '-';
        if (!sinConfirmar && fila) {
          const c = confirmarDe(fila, f);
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
          await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/revision', pedido, f);
          if (!vivo() || S.f !== f) return false;
        }
      }
      await cargarPropuesta(f);
      ok = true;
    } catch (e) {
      let m = mensaje(e, f);
      const d = e.datos || {};
      if (d.reason === 'largo' && d.campo === 'texto' && ids.length === 1) {
        const fl = f.prop && f.prop.filas.find((x) => x.id === ids[0]);
        m = mensajeLargo(fl ? largoDe(largos(f), fl.clase) : null);
      }
      if (ids.length === 1 && m) f.errorFila = { id: ids[0], texto: m }; else fallar(e, f);
      try { await cargarPropuesta(f); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      ocupar(false);
      if (vivo() && S.f === f) pintar(foco);
    }
    return ok;
  }

  // Confirmaciones del documento: se mandan los valores elegidos en el panel; lo que quedó sin elegir no se manda.
  async function confirmarDocumento() {
    if (S.ocupado) return;
    const f = F();
    const valores = {};
    for (const c of camposDoc(f)) {
      const v = f.docSel[c.nombre];
      if (v === undefined || v === null || v === '') continue;
      valores[c.nombre] = c.tipo === 'entero' ? Number(v) : v;
    }
    f.errorDoc = null;
    if (!Object.keys(valores).length) { f.errorDoc = 'Elegí al menos un valor para confirmar.'; pintar('doc-confirmar'); return; }
    ocupar(true); pintar('doc-confirmar');
    try {
      await post('trabajos/' + encodeURIComponent(f.trabajo.id) + '/confirmaciones', { valores }, f);
      await cargarPropuesta(f);
      avisar('Se confirmaron los datos del documento.', 'bien');
    } catch (e) {
      const m = mensaje(e, f);
      f.errorDoc = m || mensajeDeError(null, null, f.tipo);
      try { await cargarPropuesta(f); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      ocupar(false);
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

  // Todo guardado pasa por acá: cartel de espera, plazo según el tamaño y, si el plazo vence o se corta la conexión, antes de hablar de error se
  // le pregunta al servidor si el documento quedó guardado. Devuelve la respuesta del guardado (o la reconstruida desde el trabajo).
  async function pedirGuardado(f, cuerpoPedido, cont) {
    const plazoMs = plazoDeGuardadoMs(cont.total_guardar);
    const ruta = 'trabajos/' + encodeURIComponent(f.trabajo.id);
    const espera = abrirEspera(ctx.vista, { titulo: TEXTO_GUARDANDO, aviso: TEXTO_NO_CERRAR, reloj: formatoReloj });
    try {
      return await llamar(ruta + '/guardar', 'POST', cuerpoPedido, f, plazoMs);
    } catch (e) {
      // un reintento tras un corte puede encontrar que el pedido anterior sí terminó
      const yaEstaba = f.guardadoIncierto && e.estado === 409 && !!e.datos && e.datos.reason === 'ya_guardado';
      if (!vivo() || !(yaEstaba || guardadoIncierto(e.estado, e.datos))) throw e;
      for (;;) {
        let t = null;
        try { t = (await llamar(ruta, 'GET', undefined, f, 15000)).trabajo; } catch (_) { /* no respondió: se vuelve a preguntar */ }
        if (!vivo()) throw e;
        const paso = decidirTrasCorte({ guardado: t ? t.guardado === true : null, transcurridoMs: espera.transcurrido(), plazoMs });
        if (paso === 'guardado') return { tardio: true, documento: { rev: t.guardado_rev }, agregados: cont.total_guardar, fuera_de_alcance: cont.fuera, trabajo: t };
        if (paso !== 'seguir') {
          f.guardadoIncierto = true;
          e.textoFijo = e.message = paso === 'no_guardado' ? MENSAJE_NO_GUARDADO : MENSAJE_SIN_CONFIRMAR;
          throw e;
        }
        await new Promise((r) => setTimeout(r, INTERVALO_MS));
      }
    } finally {
      espera.cerrar();
    }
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
          terminarGuardado(f, await pedirGuardado(f, cuerpoDeGuardar(cont.total_guardar), cont));
        } catch (e) {
          if (e.textoFijo) throw e;
          if (esAutoverificacion(e)) { setTimeout(() => abrirAutoverificacion(f, cont, e.datos), 0); return; }
          const texto = mensaje(e, f);
          if (e.estado === 409 || e.estado === 404) { try { await cargarPropuesta(f); } catch (_) { /* se muestra lo anterior */ } if (vivo() && S.f === f) pintar(); }
          throw new Error(texto || mensajeDeError(null, null, f.tipo));
        }
      }
    });
  }

  function terminarGuardado(f, r) {
    if (!vivo() || S.f !== f) return;
    f.guardado = r; f.trabajo = null; f.ultimo = r.trabajo || null; f.prop = null; f.editando = null;
    avisar(r.tardio ? AVISO_GUARDADO_TARDIO
      : 'El ' + rot() + ' se guardó como borrador.' + (r.total_autoverificacion_aceptada ? ' Quedó registrado que se guardó con ' + r.total_autoverificacion_aceptada + ' inconsistencia(s) aceptada(s).' : ''), 'bien');
    pintar('guardado');
    refrescarSelector();
  }

  const esAutoverificacion = (e) => !!e && e.estado === 422 && !!e.datos && e.datos.reason === 'autoverificacion';

  // El sistema encontró una inconsistencia: nunca es un callejón. Cada hallazgo se puede corregir (si el código sabe cómo), se vuelve a revisar
  // cancelando, o se guarda igual con una confirmación explícita; lo que se acepta es exactamente la lista que se ve y queda registrado.
  function abrirAutoverificacion(f, cont, datos, corregidas = []) {
    if (!vivo() || S.f !== f) return;
    const v = hallazgosDeAutoverificacion(datos);
    let refrescarOk = () => {};
    const confirmar = el('input', { type: 'checkbox', dataset: { foco: 'guardar-igual' }, on: { change: () => refrescarOk() } });
    const botones = [];
    let dlg = null;
    let avisarError = () => {};
    // Lo corregido se manda de nuevo en cada pedido: el documento se arma otra vez desde cero y la corrección no queda guardada hasta que se guarda.
    const reabrir = (e, c = corregidas) => { if (dlg) dlg.close(); setTimeout(() => abrirAutoverificacion(f, cont, e.datos, c), 0); };
    async function corregir(h, boton) {
      botones.forEach((b) => { b.disabled = true; });
      try {
        const todas = [...corregidas, h];
        const r = await pedirGuardado(f, cuerpoDeGuardar(cont.total_guardar, { corregir: todas }), cont);
        if (dlg) dlg.close();
        terminarGuardado(f, r);
      } catch (e) {
        if (esAutoverificacion(e)) { reabrir(e, [...corregidas, h]); return; }
        botones.forEach((b) => { b.disabled = false; });
        avisarError(e.textoFijo || mensaje(e, f) || mensajeDeError(null, null, f.tipo));
      }
    }
    const items = v.hallazgos.map((h) => {
      const boton = h.correccion ? el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', dataset: { corregir: h.codigo }, on: { click: () => corregir(h) } }, rotuloCorreccion(h)) : null;
      if (boton) botones.push(boton);
      return el('li', { dataset: { hallazgo: h.codigo } }, h.texto || 'una inconsistencia',
        h.correccion ? [' ', el('span', { class: 'sv-sub' }, textoCorreccion(h)), ' ', boton] : null);
    });
    const campos = [el('ul', { class: 'sv-redactor__lista', dataset: { hallazgos: 'autoverificacion' } }, items)];
    if (v.salteable) {
      campos.push(el('label', { class: 'sv-etiqueta sv-etiqueta--casilla' }, confirmar,
        ' Entiendo que el ' + rot() + ' se guarda igual con esto, y que queda registrado en el documento y en la auditoría.'));
    }
    const abierto = abrirDialogo(ctx.vista, {
      titulo: 'El sistema encontró una inconsistencia',
      intro: (v.nuevos ? 'Apareció algo que no habías visto: revisalo de nuevo. ' : '') + 'El ' + rot() + ' armado no se guardó. ' + (v.salteable
        ? 'Podés volver a revisar, aplicar la corrección propuesta donde la hay, o guardarlo igual: se guarda tal como está y quedan registradas estas ' + v.hallazgos.length + ' inconsistencia(s).'
        : TEXTO_SIN_SALIDA),
      campos, textoOk: v.salteable ? 'Guardar igual' : 'Entendido', textoCancelar: 'Volver a revisar',
      habilitado: () => !v.salteable || confirmar.checked,
      primerCampo: v.salteable ? confirmar : null,
      destinoFoco: () => cuerpo.querySelector('[data-foco="guardado"], [data-foco="guardar"]') || titulo,
      alEnviar: async () => {
        if (!v.salteable) return;
        botones.forEach((b) => { b.disabled = true; });
        try {
          terminarGuardado(f, await pedirGuardado(f, cuerpoDeGuardar(cont.total_guardar, { aceptados: v.hallazgos, corregir: corregidas }), cont));
        } catch (e) {
          if (esAutoverificacion(e)) { reabrir(e); return; }
          botones.forEach((b) => { b.disabled = false; });
          if (e.textoFijo) throw e;
          if (e.estado === 409 || e.estado === 404) { try { await cargarPropuesta(f); } catch (_) { /* se muestra lo anterior */ } if (vivo() && S.f === f) pintar(); }
          throw new Error(mensaje(e, f) || mensajeDeError(null, null, f.tipo));
        }
      }
    });
    dlg = abierto.dlg; avisarError = abierto.error; refrescarOk = abierto.refrescar;
  }

  // ── selector ────────────────────────────────────────────────────────────────────────────────────────────────
  function elegir(t) {
    if (t === S.tipo || S.ocupado) return;
    detener();
    S.tipo = t;
    S.f = flujoDe(t);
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
        const ex = documentoExistente(d);
        return el('li', null, el('button', { type: 'button', class: 'sv-redactar-doc' + (activo ? ' sv-redactar-doc--activo' : '') + (e.ofrece ? '' : ' sv-redactar-doc--apagado'),
          'aria-pressed': activo ? 'true' : 'false', disabled: !e.ofrece || S.ocupado, dataset: { doc: d.tipo }, on: { click: () => elegir(d.tipo) } },
        el('span', { class: 'sv-redactar-doc__cab' }, pj, el('span', { class: 'sv-redactar-doc__nombre' }, ROTULO_DOC[d.tipo] || d.tipo)),
        el('span', { class: 'sv-redactar-doc__titulo' }, NOMBRE_DOC[d.tipo] || ''),
        el('span', { class: 'sv-pildora sv-pildora--' + e.clase }, e.etiqueta),
        e.motivo ? el('span', { class: 'sv-redactar-doc__nota sv-sub' }, e.motivo) : null,
        ...avisos.map((a) => el('span', { class: 'sv-redactar-doc__nota sv-redactar-doc__aviso' }, a))),
        ex ? el('span', { class: 'sv-redactar-doc__existente', dataset: { existente: d.tipo } },
          'En Documentos: ', el('span', { class: 'sv-pildora sv-pildora--' + ex.clase }, ex.rotulo), ' ',
          el('a', { class: 'sv-redactar-doc__enlace', dataset: { abrir: d.tipo }, 'aria-label': 'Abrir ' + (ROTULO_DOC[d.tipo] || d.tipo) + ' en Documentos',
            href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos', doc: d.tipo }) }, 'Abrir en Documentos')) : null);
      })),
      el('p', { class: 'sv-sub sv-redactar-recorrido' }, 'Lo que guardes queda como borrador en Documentos. Ahí lo completás, ves el PDF y lo mandás a firmar.')));
  }

  // Quién redacta el documento (decorativo: el nombre del documento ya está al lado en texto). Sin el dibujo la pantalla se ve igual.
  function personaje(t, tamano, pensando) {
    const id = esPorCodigo(t) ? null : personajeDe(t);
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
    else if (f.porCodigo) cuerpo.append(...armado.paneles(f));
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

  // «Guardar igual» sobre las citas al FRS que quedaron viejas: queda registrado en el documento; volver a redactar es otra decisión.
  const aceptarCitas = (ids) => conOcupado(async (f) => {
    avisar('');
    await post('citas-frs', { ids }, f);
    if (!vivo() || S.f !== f) return;
    await cargar();
    avisar('Quedó registrado que se guardó igual, con ' + ids.length + ' cita(s) desactualizada(s).', 'bien');
  }, 'citas');

  function panelRequisitos() {
    const f = F();
    const filas = filasRequisitos(f.pre, S.tipo);
    const listo = puedeRedactar(f.pre, S.tipo);
    const cons = f.pre.consentimiento || {};
    const extra = [];
    if (f.pre.agentes_encendidos !== true) extra.push(falta('Los agentes están apagados en este servidor.'));
    if (f.pre.puede_redactar !== true) extra.push(falta('Tu cuenta no puede redactar el ' + rot() + ' en este proyecto.'));
    const avisos = avisosDe(f.pre, S.tipo);
    const citas = citasDesactualizadas(f.pre);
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
        el('ul', { class: 'sv-redactor-lista' }, [...avisos, ...delDoc].map((a) => el('li', null, a))),
        citas.length && f.pre.puede_redactar === true ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado, dataset: { foco: 'citas' },
          on: { click: () => aceptarCitas(citas) } }, 'Guardar igual') : null) : null,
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
    // una pasada que solo verifica (nada por redactar) no se cancela: se detiene y el trabajo sigue listo con todo lo ya hecho y decidido
    const soloVerifica = pasadaSoloVerifica(t);
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-avance' }, 'Avance'),
      el('p', null, el('span', { class: 'sv-pildora sv-pildora--' + v.tono }, v.rotulo),
        t.cancelando ? (soloVerifica ? ' Deteniendo: termina el lote en curso. El trabajo sigue como estaba.' : ' Cancelando: termina la tanda en curso.') : null,
        ' ', t.modo === 'agregar' ? 'Modo agregar.' : 'Modo nuevo.'),
      el('p', null, el('progress', { class: 'sv-redactor-barra', max: Math.max(1, t.tandas_total), value: Math.min(t.tandas_hechas, Math.max(1, t.tandas_total)), 'aria-label': 'Tandas hechas' }),
        ' ', t.tandas_hechas + ' de ' + t.tandas_total + ' tandas'),
      el('p', { class: 'sv-sub' }, 'Gastado: ' + formatoUsd(t.gastado_usd) + ' · estimado ' + formatoUsd(t.estimado_usd) + ' · máximo confirmado ' + formatoUsd(t.maximo_usd))];
    if (Array.isArray(t.progreso) && t.progreso.length) hijos.push(el('ul', { class: 'sv-redactor-lista' }, t.progreso.map((p) => el('li', null, resumenTanda(p)))));
    if (t.error) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, t.error.mensaje || mensajeDeError(t.error.codigo, null, S.tipo)));
    const acc = [];
    if (v.puede.cancelar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'cancelar' }, disabled: S.ocupado || t.cancelando, on: { click: cancelar } }, soloVerifica ? 'Detener la verificación' : 'Cancelar'));
    if (v.puede.continuar && !f.reanudar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'continuar' }, disabled: S.ocupado, on: { click: () => continuar() } }, 'Continuar'));
    if (acc.length) hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    if (f.reanudar) hijos.push(el('div', { class: 'sv-aviso sv-aviso--atencion' },
      el('p', null, 'Lo que falta redactar cuesta unos ' + formatoUsd(f.reanudar.estimado) + ', con un máximo de ' + formatoUsd(f.reanudar.maximo) + '. Saldo del proyecto: ' + formatoUsd(f.reanudar.saldo) + '. Lo ya redactado no se vuelve a cobrar.'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'confirmar-continuar' }, disabled: S.ocupado, on: { click: () => continuar(f.reanudar.maximo) } }, 'Confirmar máximo y continuar')));
    if (activo && f.verificando) hijos.push(el('p', { class: 'sv-sub', role: 'status' }, 'Se está haciendo la segunda lectura de los ítems pendientes.'));
    if (activo) hijos.push(el('p', { class: 'sv-sub' }, 'Esta pantalla se actualiza sola mientras se ' + (f.verificando ? 'verifica.' : 'redacta.')));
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
        href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos', doc: typeof doc.code === 'string' && doc.code ? doc.code : S.tipo }) }, 'Abrir en Documentos'),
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
    hijos.push(el('p', { class: 'sv-sub' }, 'Cada ' + U(1) + ' trae su fuente. Lo que se pide confirmar lo elegís vos en cada selector: el agente solo lo sugiere al lado. Aceptar'
      + (permiteFuera ? ', editar o mandar a fuera de alcance' : ' o editar') + ' confirma lo que elegiste.'));
    const sinConf = sinConfirmarPorCampo(p.pendientes, p.camposItem);
    const rv = resumenVerificacion(p.verificacion);
    hijos.push(el('ul', { class: 'sv-redactor-contadores', 'aria-label': 'Resumen de la revisión' },
      [['Aceptados', cont.aceptados, 'bien'], ['Pendientes de decidir', cont.pendientes, cont.pendientes ? 'atencion' : 'neutro'], ['Descartados', cont.descartados, 'neutro'],
        ...(permiteFuera ? [['Fuera de alcance', cont.fuera, 'neutro']] : []),
        ...sinConf.map((c) => ['Sin confirmar ' + c.rotulo.charAt(0).toLowerCase() + c.rotulo.slice(1), c.n, c.n ? 'atencion' : 'neutro']),
        ...(rv ? [['Sin resolver de la segunda lectura', rv.abiertos, rv.abiertos ? 'atencion' : 'neutro']] : [])]
        .map(([k, n, tono]) => el('li', { class: 'sv-redactor-contador' }, el('span', { class: 'sv-pildora sv-pildora--' + tono }, String(n)), ' ' + k))));
    if (!p.vigentes) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, mensajeDeError('fuentes_cambiaron', null, S.tipo) + ' Por eso no se puede calcular la cobertura ni guardar.'));
    const des = descartesPorMotivo(t.descartados);
    if (des.length) hijos.push(el('details', { class: 'sv-redactor-detalles' }, el('summary', null, 'Descartados automáticamente (' + des.reduce((a, d) => a + d.n, 0) + ')'),
      el('ul', { class: 'sv-redactor-lista' }, des.map((d) => el('li', null, d.n + ' · ' + d.texto)))));
    const sinRehacer = avisoDeRiesgosSinRehacer(t);
    if (sinRehacer) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, sinRehacer));
    hijos.push(coberturaPanel(p.cobertura));
    const cons = bloqueConsolidacion(t.consolidacion, p.filas, t.coherencia);
    if (cons) hijos.push(el('div', { class: 'sv-redactor-consolidacion', dataset: { panel: 'consolidacion' } }, el('h3', { class: 'sv-redactor-grupo__titulo' }, cons.titulo),
      cons.resumen ? el('p', { class: cons.atencion ? 'sv-aviso sv-aviso--atencion' : 'sv-sub', role: cons.atencion ? 'note' : null }, cons.resumen) : null,
      cons.coherencia ? el('p', { class: 'sv-sub', dataset: { coherencia: 'resumen' } }, cons.coherencia) : null,
      cons.listas.map((l) => el('details', { class: 'sv-redactor-detalles' }, el('summary', null, l.titulo), el('ul', { class: 'sv-redactor-lista' }, l.items.map((i) => el('li', null, i)))))));
    if (rv) hijos.push(panelVerificacion(rv));
    if (p.camposDoc.length) hijos.push(panelDocumento());
    if (!p.filas.length) hijos.push(el('p', { class: 'sv-sub' }, 'La redacción no dejó ningún ' + U(1) + ' para revisar.'));
    let n = 0;
    for (const g of agruparPropuesta(p.filas.filter((x) => !filaEnPanelAparte(x)), p.camposItem)) {
      const idsPend = g.filas.filter((x) => x.estado === 'propuesto' && !filaConHallazgoAbierto(x)).map((x) => x.id);       // «confirmar todos» deja afuera lo que tiene algo por resolver
      // «Confirmar todos» solo existe donde a la clase no se le pide ningún dato regulatorio por elemento: ese dato lo elige la persona una por una.
      const juntos = grupoSeConfirmaJunto(p.camposItem, g.clase);
      hijos.push(el('section', { class: 'sv-redactor-grupo' },
        el('div', { class: 'sv-redactor-grupo__cab' },
          el('h3', { class: 'sv-redactor-grupo__titulo' }, g.grupo), el('span', { class: 'sv-pildora sv-pildora--neutro' }, rotuloClase(g.clase)),
          el('span', { class: 'sv-sub' }, g.filas.length + ' ' + U(g.filas.length) + ' · ' + g.pendientes + ' sin confirmar'),
          juntos ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'grupo-' + g.tandas[0] + '-' + g.clase },
            disabled: S.ocupado || !idsPend.length, 'aria-label': 'Confirmar todos los de este grupo: ' + g.grupo,
            on: { click: () => decidir(idsPend, 'aceptar', null, 'grupo-' + g.tandas[0] + '-' + g.clase).then((ok) => { if (ok) avisar('Se aceptaron ' + idsPend.length + ' ' + U(idsPend.length) + ' del grupo.', 'bien'); }) } },
          'Confirmar todos los de este grupo') : null),
        el('div', { class: 'sv-redactor-grupo__nota sv-sub' }, juntos ? 'Acepta todo lo pendiente del grupo tal como está.'
          : 'Cada ' + U(1) + ' de este grupo se confirma eligiendo sus datos: no hay confirmación en bloque.'),
        leyendaDeGrupo(g.clase) ? el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, leyendaDeGrupo(g.clase)) : null,
        g.filas.map((x) => fila(x, ++n))));
    }
    if (rv) hijos.push(...panelesAparte());
    hijos.push(panelGuardar(cont, v));
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-rev' }, hijos);
  }

  function coberturaPanel(c) {
    if (!c) return el('p', { class: 'sv-sub' }, 'La cobertura no está disponible porque las fuentes cambiaron.');
    const d = filasCobertura(c);
    if (!d) return null;
    return el('div', { class: 'sv-redactor-cobertura' }, d.titulo ? el('h3', { class: 'sv-redactor-grupo__titulo' }, d.titulo) : null,
      el('p', { class: 'sv-sub' }, d.resumen),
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
    const rango = largoDe(largos(f), fl.clase);          // el servidor publica el rango de cada clase; sin él, solo valida el servidor
    if (f.editando === fl.id) {
      const caja = el('textarea', { class: 'sv-campo', rows: 3, maxlength: rango ? rango.max * 2 : 4000, 'aria-label': 'Texto del' + etiqueta, dataset: { foco: foco + '-texto' } });
      caja.value = fl.texto;
      const cuenta = el('span', { class: 'sv-sub', 'aria-live': 'off' }, '');
      const actualizar = () => { const l = caja.value.split(/\s+/).filter(Boolean).join(' ').length; cuenta.textContent = rango ? l + ' caracteres (entre ' + rango.min + ' y ' + rango.max + ')' : l + ' caracteres'; };
      caja.addEventListener('input', actualizar); actualizar();
      // datos que el servidor deja corregir además del texto (protocolo, métrica, notificación…): lista cerrada por clase del descriptor
      const extras = camposEditablesDe(S.tipo, fl).map((e) => {
        const entrada = el('input', { type: 'text', class: 'sv-campo', maxlength: 300, 'aria-label': e.rotulo + ' del' + etiqueta, dataset: { foco: foco + '-' + e.clave, campo: e.clave } });
        entrada.value = e.valor;
        return { e, entrada, nodo: el('label', { class: 'sv-redactor-etiqueta' }, e.rotulo + ' ', entrada) };
      });
      hijos.push(el('div', { class: 'sv-redactor-edicion' }, caja, cuenta, extras.map((x) => x.nodo),
        f.errorFila && f.errorFila.id === fl.id ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto) : null,
        el('div', { class: 'sv-redactor-acciones' },
          el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: S.ocupado, 'aria-label': 'Guardar texto del' + etiqueta, on: { click: async () => {
            const tx = caja.value.split(/\s+/).filter(Boolean).join(' ');
            if (rango && (tx.length < rango.min || tx.length > rango.max)) { f.errorFila = { id: fl.id, texto: mensajeLargo(rango) }; pintar(foco + '-texto'); return; }
            const cambios = camposCambiados(S.tipo, fl, Object.fromEntries(extras.map((x) => [x.e.clave, x.entrada.value])));
            const ok = await decidir([fl.id], 'editar', { texto: tx, ...(Object.keys(cambios).length ? { campos: cambios } : {}) }, foco + '-Editar');
            if (ok) { f.editando = null; pintar(foco + '-Editar'); }
          } } }, 'Guardar texto'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: S.ocupado, 'aria-label': 'Cancelar la edición del' + etiqueta, on: { click: () => { f.editando = null; f.errorFila = null; pintar(foco + '-Editar'); } } }, 'Cancelar edición'))));
    } else {
      const ev0 = estadoVerif(fl);
      const resaltar = ev0.hay && !ev0.desactualizado && fl.verif.texto_visto && Array.isArray(fl.verif.fragmentos) && fl.verif.fragmentos.length && !descartado;
      hijos.push(el('p', { class: 'sv-redactor-req__texto' + (descartado ? ' sv-redactor-req__texto--descartado' : '') },
        resaltar ? partesResaltadas(fl.verif.texto_visto, fl.verif.fragmentos).map((x) => (x.resaltado ? el('mark', { class: 'sv-verif-marca' }, x.texto) : x.texto)) : fl.texto));
    }
    for (const d of detalleDeFila(S.tipo, fl)) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, d.texto === null ? d.rotulo + '.' : d.rotulo + ': ' + d.texto));
    hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Fuente: ' + textoFuente(fl)));
    if (fl.nota_ref) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Lleva una nota del documento de origen.'));
    if (fl.derivado && !descartado) {       // la conclusión: la arma el sistema con los ítems que quedan, o la editó la persona y puede haber quedado atrás
      if (fl.derivado.desactualizada) {
        hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status', dataset: { conclusion: 'desactualizada' } },
          AVISO_CONCLUSION_DESACTUALIZADA),
        el('div', { class: 'sv-redactor-acciones' }, el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado, 'aria-label': 'Volver a la conclusión calculada del' + etiqueta,
          dataset: { foco: foco + '-Calculada' }, on: { click: () => decidir([fl.id], 'pendiente', null, foco + '-Calculada') } }, 'Volver a la conclusión calculada')));
      } else if (!fl.derivado.editada) {
        hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub', dataset: { conclusion: 'calculada' } }, 'Texto armado por el sistema con los ítems que quedan: se actualiza solo. Podés editarlo.'));
      }
    }
    if (!descartado && controles.length) hijos.push(el('div', { class: 'sv-redactor-req__clasif' }, controles.map((c) => {
      const actual = sel[c.nombre];
      const opciones = c.tipo === 'entero' ? opcionesDeEntero(c) : c.opciones;      // en un entero el mínimo ya trae el piso que fijó el servidor
      const caja = el('select', { class: 'sv-campo sv-redactor-select', 'aria-label': c.rotulo + ' del' + etiqueta, disabled: S.ocupado,
        on: { change: (e) => { sel[c.nombre] = e.target.value; f.sel[fl.id] = sel; } } },
      c.confirmado ? null : el('option', { value: '', selected: !actual }, 'Elegí…'),
      opciones.map((o) => el('option', { value: String(o), selected: actual === String(o) }, rotuloOpcion(c.nombre, o))));
      // La sugerencia del agente (o del HLRA) se muestra al lado como texto: el selector arranca sin elegir, así que confirmar exige un gesto de la persona.
      const origen = c.nombre === 'criticidad' && fl.criticidad_origen === 'hlra' ? 'Sugerencia del HLRA' : 'Sugerencia del agente';
      const sugerencia = !c.confirmado ? el('span', { class: 'sv-sub sv-redactor-sugerencia' }, c.propuesto !== null ? origen + ': ' + rotuloOpcion(c.nombre, c.propuesto) : 'Sin sugerencia del agente') : null;
      return el('label', { class: 'sv-redactor-etiqueta' }, c.rotulo + ' ', caja, ' ', el('span', { class: 'sv-redactor-marca' + (c.confirmado ? ' sv-redactor-marca--ok' : '') }, c.confirmado ? 'confirmado' : 'sin confirmar'),
        sugerencia ? ' ' : null, sugerencia);
    })));
    const calc = calculoDeFila(fl);
    if (calc && !descartado) {       // lo calcula el servidor con lo propuesto o confirmado: acá solo se muestra
      const pares = paresDeRiesgo(calc);
      if (pares.length) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub', dataset: { calculo: 'riesgo' } },
        pares.map((x) => x[0] + ': ' + x[1] + (x[2] ? ' (' + x[2] + ')' : '')).join(' · ') + '. Calculado por el sistema con los valores vigentes.'));
      if (textoPrioridad(calc)) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub', dataset: { calculo: 'prioridad' } }, textoPrioridad(calc)));
    }
    if (fl.clase === 'riesgo' && textoPiso(fl)) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note', dataset: { piso: 'severidad' } }, textoPiso(fl)));
    if (fl.clase === 'riesgo' && !descartado && avisoDeResidual(fl)) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note', dataset: { residual: 'ajustado' } }, avisoDeResidual(fl)));
    if (fl.clase === 'riesgo' && !descartado && avisoDeAlcance(fl)) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note', dataset: { alcance: 'revisar' } }, avisoDeAlcance(fl)));
    const considerados = descartado ? [] : avisosDeControlConsiderado(fl);
    if (considerados.length) hijos.push(el('ul', { class: 'sv-redactor-lista sv-aviso sv-aviso--atencion', role: 'note', dataset: { control: 'considerado' } }, considerados.map((a) => el('li', null, a))));
    const avisos = avisosDeConsolidacion(fl);       // lo que anotó la lectura del documento entero, también en la fila que se unió a otra
    if (avisos.length) hijos.push(el('ul', { class: 'sv-redactor-lista sv-aviso sv-aviso--atencion', role: 'note', dataset: { consolidacion: 'fila' } }, avisos.map((a) => el('li', null, a))));
    const coh = avisosDeCoherencia(fl);       // lo que la lectura de coherencia cambió o señaló (texto plano)
    if (coh.length) hijos.push(el('ul', { class: 'sv-redactor-lista sv-aviso sv-aviso--atencion', role: 'note', dataset: { coherencia: 'fila' } }, coh.map((a) => el('li', null, a))));
    if (fl.clase === 'riesgo' && Number.isInteger(fl.S_sugerida) && !descartado) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Severidad sugerida por la criticidad de los URS que cita: ' + fl.S_sugerida + '.'));
    if (fl.clase === 'exclusion') hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Este requisito queda sin riesgo: el texto de arriba es el motivo. Revisalo antes de aceptarlo.'));
    hijos.push(...bloqueVerificacion(fl, etiqueta, bt, foco));
    if (f.errorFila && f.errorFila.id === fl.id && f.editando !== fl.id) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto));
    if (f.editando !== fl.id) {
      const permitidas = decisiones();
      const abierta = filaConHallazgoAbierto(fl);
      const acc = descartado ? [bt('Volver a pendiente', () => decidir([fl.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')]
        : [permitidas.includes('aceptar') && !abierta ? bt('Aceptar', () => decidir([fl.id], 'aceptar', null, foco + '-Aceptar'), fl.estado === 'propuesto' ? 'sv-btn--primario' : 'sv-btn--secundario') : null,
          permitidas.includes('editar') && sePuedeEditar(fl) && !(preguntaDeBrecha(fl) || {}).abierta ? bt('Editar', () => { f.editando = fl.id; f.errorFila = null; pintar(foco + '-texto'); }) : null,
          permitidas.includes('descartar') ? bt('Descartar', () => decidir([fl.id], 'descartar', null, foco + '-Descartar'), 'sv-btn--discreto') : null,
          permitidas.includes('fuera_alcance') && !abierta ? bt('Fuera de alcance', () => decidir([fl.id], 'fuera_alcance', null, foco + '-Fuera'), 'sv-btn--discreto') : null,
          ...(fl.estado !== 'propuesto' ? [bt('Volver a pendiente', () => decidir([fl.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')] : [])].filter(Boolean);
      hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    }
    return el('article', { class: 'sv-redactor-req sv-redactor-req--' + fl.estado, dataset: { req: fl.id } }, hijos);
  }

  // Lo que la segunda lectura le dice a la persona de un ítem: la marca discreta, el hallazgo con sus salidas y la pregunta de una brecha.
  // Todo sale con nodos de texto; los botones solo piden una salida y el servidor decide si vale.
  function bloqueVerificacion(fl, etiqueta, bt, foco) {
    const f = F();
    const ev = estadoVerif(fl);
    const q = preguntaDeBrecha(fl);
    const out = [];
    if (ev.hay) {
      const partes = [el('span', { class: 'sv-pildora sv-pildora--' + ev.tono, dataset: { verif: fl.verif.v } }, ev.rotulo)];
      if (ev.decision) partes.push(' ', el('span', { class: 'sv-sub', dataset: { verifDecision: '1' } }, ev.decision));
      out.push(el('p', { class: 'sv-verif-marca-fila' }, partes));
    }
    const salidas = salidasDeParcial(fl);
    if (salidas.length && fl.estado === 'propuesto') {
      const botones = salidas.map((x) => bt(x.rotulo, () => {
        if (x.salida === 'corregir') { f.editando = fl.id; f.errorFila = null; pintar(foco + '-texto'); }
        else if (x.salida === 'confirmar_fuente') { f.elegirFuente = f.elegirFuente === fl.id ? null : fl.id; pintar(foco + '-Confirmar'); }
        else decidirVerif(fl, x.salida, null, foco + '-' + x.rotulo.split(' ')[0]);
      }, x.salida === 'guardar_igual' || x.salida === 'quitar' ? 'sv-btn--discreto' : 'sv-btn--secundario'));
      const elegir = salidas.find((x) => x.salida === 'confirmar_fuente');
      out.push(el('div', { class: 'sv-verif-hallazgo', role: 'group', 'aria-label': 'Segunda lectura del' + etiqueta, dataset: { hallazgo: fl.verif.v } },
        el('p', { class: 'sv-verif-motivo' }, ev.motivo),
        fl.verif.v === 'parcial' ? el('p', { class: 'sv-sub' }, 'Lo marcado en el texto no se pudo respaldar con las fuentes que cita este ítem. Elegí qué hacer: ninguna opción cambia el texto por su cuenta.')
          : el('p', { class: 'sv-sub' }, 'Este ítem no pasó por la segunda lectura. Podés verificarlo, quitarlo o dejarlo igual.'),
        ev.desactualizado ? el('p', { class: 'sv-sub' }, 'El texto cambió después de la segunda lectura: por eso no se resalta nada.') : null,
        el('div', { class: 'sv-redactor-acciones' }, botones),
        elegir && f.elegirFuente === fl.id ? el('ul', { class: 'sv-redactor-lista sv-verif-fuentes', 'aria-label': 'Fuentes que se pueden agregar al' + etiqueta },
          elegir.candidatas.map((c) => el('li', null, el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado, dataset: { foco: foco + '-fuente' },
            'aria-label': 'Agregar la fuente ' + c.rotulo, on: { click: () => decidirVerif(fl, 'confirmar_fuente', c, foco + '-Confirmar') } }, c.rotulo)))) : null));
    } else if (ev.hay && ev.motivo && ev.fuera) {
      out.push(el('p', { class: 'sv-sub' }, 'La segunda lectura lo dejó fuera. ' + ev.motivo));
    }
    if (q && (fl.estado !== 'descartado' || q.resp)) {
      out.push(el('div', { class: 'sv-verif-pregunta', role: 'group', 'aria-label': 'Pregunta sobre la brecha' + etiqueta, dataset: { pregunta: q.resp || 'abierta' } },
        el('p', { class: 'sv-verif-pregunta__texto' }, q.texto),
        q.abierta ? el('p', { class: 'sv-sub' }, 'Esta brecha la dedujo el sistema y ninguna fuente la declara. Hasta que respondas, no entra al documento.') : el('p', { class: 'sv-sub' }, q.nota),
        el('div', { class: 'sv-redactor-acciones' }, q.opciones.map((o) => el('button', { type: 'button', class: 'sv-btn ' + (q.resp === o.valor ? 'sv-btn--primario' : 'sv-btn--secundario'),
          'aria-pressed': q.resp === o.valor ? 'true' : 'false', disabled: S.ocupado, 'aria-label': o.rotulo + ': ' + q.texto,
          dataset: { foco: 'req-' + fl.id + '-resp-' + o.valor, respuesta: o.valor }, on: { click: () => decidirVerif(fl, 'responder_' + o.valor, null, 'req-' + fl.id + '-resp-' + o.valor) } }, o.rotulo)))));
    }
    return out;
  }

  // El resumen de la segunda lectura y, si quedaron ítems sin verificar, cómo completarla (con el costo a la vista antes de gastar).
  function panelVerificacion(rv) {
    const f = F();
    const e = f.verifEstim;
    const hijos = [el('h3', { class: 'sv-redactor-grupo__titulo', id: 'sv-red-verif-t' }, 'Segunda lectura'),
      el('p', { class: 'sv-sub' }, 'Terminada la redacción, el sistema vuelve a leer cada ítem contra las fuentes que cita y marca lo que no pudo respaldar. No cambia ningún texto: '
        + 'vos decidís qué hacer con cada marca. Lo que dejó fuera queda a la vista y se puede recuperar.'),
      el('ul', { class: 'sv-redactor-contadores', 'aria-label': 'Resultado de la segunda lectura' }, [['Respaldados', rv.sostenido, 'bien'], ['Para revisar', rv.parcial, rv.parcial ? 'atencion' : 'neutro'],
        ['Dejados fuera', rv.fuera, 'neutro'], ['Sin verificar', rv.sinVerificar, rv.sinVerificar ? 'atencion' : 'neutro']]
        .map(([k, n, tono]) => el('li', { class: 'sv-redactor-contador' }, el('span', { class: 'sv-pildora sv-pildora--' + tono }, String(n)), ' ' + k)))];
    if (rv.sinVerificar > 0 || rv.porVerificar > 0) {
      hijos.push(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'status', dataset: { banner: 'sin-verificar' } },
        el('p', null, rv.sinVerificar > 0 ? rv.sinVerificar + (rv.sinVerificar === 1 ? ' ítem quedó sin verificar.' : ' ítems quedaron sin verificar.')
          : rv.porVerificar + (rv.porVerificar === 1 ? ' ítem tiene un veredicto que ya no vale o todavía no pasó por la segunda lectura.' : ' ítems tienen un veredicto que ya no vale o todavía no pasaron por la segunda lectura.')),
        rv.causas.length ? el('ul', { class: 'sv-redactor-lista' }, rv.causas.map((c) => el('li', null, c.n + ' · ' + c.texto))) : null,
        rv.puedeVerificar
          ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'verificar-estimar' }, disabled: S.ocupado, on: { click: estimarVerificacion } }, e ? 'Calcular de nuevo' : 'Verificar lo pendiente')
          : el('p', { class: 'sv-sub' }, rv.habilitada ? 'Ahora no se puede pedir la segunda lectura. Cada ítem se puede quitar o dejar igual.' : 'La segunda lectura no está disponible en este servidor. Cada ítem se puede quitar o dejar igual.')));
    }
    if (e && rv.puedeVerificar) {
      hijos.push(el('div', { class: 'sv-redactor-panel', dataset: { estimado: 'verificacion' } },
        el('dl', { class: 'sv-redactor-datos' }, ...[['Ítems por verificar', String(e.items)], ['Costo estimado', formatoUsd(e.estimado_usd)], ['Máximo que se podría cobrar', formatoUsd(e.maximo_usd)],
          ['Saldo del proyecto', formatoUsd(e.saldo_usd)]].flatMap(([k, v]) => [el('dt', null, k), el('dd', null, v)])),
        e.alcanza === false ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, mensajeDeError('saldo_insuficiente', null, S.tipo)) : null,
        el('p', { class: 'sv-redactor-maximo' }, 'Al confirmar autorizás un gasto de hasta ', el('strong', null, formatoUsd(e.maximo_usd)), ' en esta segunda lectura.'),
        el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'verificar-confirmar' }, disabled: S.ocupado || e.alcanza === false, on: { click: verificarPendientes } },
          'Confirmar máximo y verificar')));
    }
    return el('section', { class: 'sv-redactor-detalles sv-verif-panel', 'aria-labelledby': 'sv-red-verif-t' }, hijos);
  }

  // Lo que la segunda lectura dejó fuera (con su motivo y «Recuperar») y las brechas que quedaron en «no sé» (con la pregunta, para volver a responderla).
  function panelesAparte() {
    const f = F(), lista = f.prop.descartados2l || [];
    const dependeDe = (x) => (typeof x.cascada_de === 'string' ? x.cascada_de : (x.verif && typeof x.verif.cascada_de === 'string' ? x.verif.cascada_de : null));
    const fuera = lista.filter((x) => (x.verif && x.verif.fuera === true) || dependeDe(x));
    const sinConfirmar = lista.filter((x) => x.pregunta && x.pregunta.resp === 'no_se' && !(x.verif && x.verif.fuera));
    const out = [];
    const bt = (fl, texto, fn, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--secundario'), disabled: S.ocupado, 'aria-label': texto + ': ' + fl.texto,
      dataset: { foco: 'aparte-' + fl.id + '-' + texto.split(' ')[0] }, on: { click: fn } }, texto);
    if (fuera.length) {
      out.push(el('details', { class: 'sv-redactor-detalles sv-verif-aparte', dataset: { panel: 'descartados-2l' }, open: f.abrirAparte === 'fuera' },
        el('summary', null, 'Descartados por la segunda lectura (' + fuera.length + ')'),
        el('ul', { class: 'sv-redactor-lista' }, fuera.map((fl) => {
          const dep = dependeDe(fl);
          const origen = dep ? [...(f.prop.filas || []), ...lista].find((o) => o.id === dep) : null;
          return el('li', { dataset: { req: fl.id } },
            el('p', { class: 'sv-redactor-req__texto' }, fl.texto),
            el('p', { class: 'sv-sub' }, dep ? 'Se descartó junto con ' + (origen ? '«' + origen.texto + '»' : 'el ítem del que depende') + '. Vuelve cuando ese ítem vuelve a pendiente o se recupera.' : estadoVerif(fl).motivo),
            f.errorFila && f.errorFila.id === fl.id ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto) : null,
            dep ? null : bt(fl, 'Recuperar', () => { f.abrirAparte = 'fuera'; decidirVerif(fl, 'recuperar', null, 'aparte-' + fl.id + '-Recuperar'); }));
        }))));
    }
    if (sinConfirmar.length) {
      out.push(el('details', { class: 'sv-redactor-detalles sv-verif-aparte', dataset: { panel: 'brechas-sin-confirmar' }, open: f.abrirAparte === 'brechas' },
        el('summary', null, 'Brechas sin confirmar (' + sinConfirmar.length + ')'),
        el('p', { class: 'sv-sub' }, 'Estas brechas no entran al documento mientras no las confirmes. Podés volver a responder hasta guardar.'),
        el('ul', { class: 'sv-redactor-lista' }, sinConfirmar.map((fl) => {
          const q = preguntaDeBrecha(fl);
          return el('li', { dataset: { req: fl.id } }, el('p', { class: 'sv-redactor-req__texto' }, fl.texto), el('p', { class: 'sv-verif-pregunta__texto' }, q.texto),
            f.errorFila && f.errorFila.id === fl.id ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, f.errorFila.texto) : null,
            el('div', { class: 'sv-redactor-acciones' }, q.opciones.map((o) => el('button', { type: 'button', class: 'sv-btn ' + (q.resp === o.valor ? 'sv-btn--primario' : 'sv-btn--secundario'),
              'aria-pressed': q.resp === o.valor ? 'true' : 'false', disabled: S.ocupado, 'aria-label': o.rotulo + ': ' + q.texto, dataset: { respuesta: o.valor, foco: 'aparte-' + fl.id + '-' + o.valor },
              on: { click: () => { f.abrirAparte = 'brechas'; decidirVerif(fl, 'responder_' + o.valor, null, 'aparte-' + fl.id + '-' + o.valor); } } }, o.rotulo))));
        }))));
    }
    return out;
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
  S.f = flujoDe(S.tipo);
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
