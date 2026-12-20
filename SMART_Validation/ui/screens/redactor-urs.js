// Pantalla «Redactar URS»: requisitos previos, estimar y confirmar el máximo, avance, revisión de la propuesta y guardado.
// Todo dato del servidor entra como nodo de texto. Lo que se ve de permisos y estado solo se muestra: el servidor decide cada paso.
// Nada del texto de los requisitos se guarda en el navegador (ni almacenamiento, ni URL, ni consola): vive solo en la memoria de la página.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo } from '../dialogo.js';
import { buildHash } from '../router.js';
import {
  PASOS, ROTULO_PASO, TEXTO_MIN, TEXTO_MAX, MAX_IDS, TIPOS, CRITICIDADES, mensajeDeErrorApi, mensajeDeError, estadoVisible,
  intervaloDeConsulta, agruparPropuesta, puedeGuardar, contadores, textoFuente, formatoUsd, descartesPorMotivo, filasRequisitos,
  avisosDe, puedeRedactar, modoSegunUrs, resumenTanda
} from '../redactor-urs-logica.js';

const ESTADO_FILA = { propuesto: ['Propuesto', 'atencion'], aceptado: ['Aceptado', 'bien'], editado: ['Editado y aceptado', 'bien'],
  descartado: ['Descartado', 'neutro'], fuera_alcance: ['Fuera de alcance', 'neutro'] };
const CLASE = { funcional: 'Funcional', no_funcional: 'No funcional' };

export async function renderRedactorUrs(ctx) {
  const pid = encodeURIComponent(ctx.proyectoId);
  const base = '/api/projects/' + pid + '/redactor-urs';
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Redactar URS');
  const aviso = el('div', { class: 'sv-aviso', role: 'status', 'aria-live': 'polite', hidden: true });
  const cuerpo = el('div', { class: 'sv-redactor' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || ''))),
    aviso, cuerpo);

  const S = { pre: null, trabajo: null, ultimo: null, estim: null, reanudar: null, prop: null, sel: {}, editando: null, errorFila: null,
    ocupado: false, temporizador: null, guardado: null, foco: null, cargando: true, fallos: 0 };

  function avisar(texto, tipo) {
    aviso.className = 'sv-aviso' + (tipo ? ' sv-aviso--' + tipo : '');
    aviso.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
    aviso.textContent = texto || '';
    aviso.hidden = !texto;
  }
  function fallar(e) { if (vivo()) { const m = mensajeDeErrorApi(e); if (m) avisar(m, 'error'); } }
  function detener() { if (S.temporizador) { clearTimeout(S.temporizador); S.temporizador = null; } }
  if (ctx.senal) ctx.senal.addEventListener('abort', detener, { once: true });

  const llamar = (ruta, metodo, cuerpoPedido) => api(base + '/' + ruta, { metodo, cuerpo: cuerpoPedido, senal: ctx.senal, limiteMs: 60000 });
  const post = (ruta, cuerpoPedido) => llamar(ruta, 'POST', cuerpoPedido === undefined ? {} : cuerpoPedido);
  const modo = () => modoSegunUrs(S.pre);

  // ── carga ───────────────────────────────────────────────────────────────────────────────────────────────────
  async function cargar() {
    S.pre = await llamar('precondiciones', 'GET');
    if (!vivo()) return;
    const lista = (await llamar('trabajos', 'GET')).trabajos || [];
    if (!vivo()) return;
    const nuevo = lista[0] || null;
    S.ultimo = nuevo && nuevo.guardado ? nuevo : null;
    S.trabajo = nuevo && !nuevo.guardado ? nuevo : null;
    S.prop = null;
    if (S.trabajo && estadoVisible(S.trabajo).puede.revisar) await cargarPropuesta();
    if (!vivo()) return;
    S.cargando = false;
    pintar();
    programar();
  }

  async function cargarPropuesta() {
    const filas = [];
    let r = null;
    for (let i = 0; i < 40; i++) {
      r = await llamar('trabajos/' + encodeURIComponent(S.trabajo.id) + '/propuesta?desde=' + filas.length + '&limite=200', 'GET');
      if (!vivo()) return;
      filas.push(...r.filas);
      if (!r.filas.length || filas.length >= r.total) break;
    }
    S.trabajo = r.trabajo;
    S.prop = { filas, estados: r.estados, pendientes: r.pendientes, cobertura: r.cobertura, vigentes: r.fuentes_vigentes === true, total: r.total };
    for (const f of filas) {
      const s = S.sel[f.id] || (S.sel[f.id] = { tipo: f.tipo_propuesto, crit: f.criticidad_propuesta });
      if (f.tipo_confirmado) s.tipo = f.tipo_confirmado;
      if (f.criticidad_confirmada) s.crit = f.criticidad_confirmada;
    }
  }

  // ── sondeo: se corta al terminar y al salir de la pantalla ─────────────────────────────────────────────────
  function programar() {
    detener();
    const ms = intervaloDeConsulta(S.trabajo);
    if (ms === null || !vivo()) return;
    S.temporizador = setTimeout(sondear, ms);
  }
  async function sondear() {
    S.temporizador = null;
    if (!vivo() || !S.trabajo) return;
    const antes = S.trabajo;
    try {
      const r = await llamar('trabajos/' + encodeURIComponent(antes.id), 'GET');
      if (!vivo()) return;
      S.fallos = 0;
      S.trabajo = r.trabajo;
    } catch (e) {
      if (!vivo()) return;
      S.fallos += 1;
      if (e.estado === 0 && S.fallos < 5) { programar(); return; }
      fallar(e);
      return;
    }
    if (intervaloDeConsulta(S.trabajo) !== null) {
      if (S.trabajo.tandas_hechas !== antes.tandas_hechas) avisar('Redactando: ' + S.trabajo.tandas_hechas + ' de ' + S.trabajo.tandas_total + ' tandas hechas.');
      pintar();
      programar();
      return;
    }
    try {
      if (estadoVisible(S.trabajo).puede.revisar) await cargarPropuesta();
    } catch (e) { fallar(e); }
    if (!vivo()) return;
    avisar('Terminó la redacción: ' + estadoVisible(S.trabajo).rotulo.toLowerCase() + '.', S.trabajo.estado === 'listo' ? 'bien' : 'atencion');
    pintar('revision');
  }

  // ── acciones ────────────────────────────────────────────────────────────────────────────────────────────────
  async function conOcupado(fn, foco) {
    if (S.ocupado) return;
    S.ocupado = true; pintar(foco);
    try { await fn(); } catch (e) { fallar(e); } finally { S.ocupado = false; if (vivo()) pintar(S.foco || foco); }
  }

  const estimar = () => conOcupado(async () => {
    avisar('');
    S.estim = await post('estimar', { modo: modo() });
    if (vivo()) S.foco = 'confirmar';
  }, 'estimar');

  const iniciar = () => conOcupado(async () => {
    avisar('');
    try {
      const r = await post('trabajos', { modo: modo(), confirmo_maximo_usd: S.estim.maximo_usd });
      S.trabajo = r.trabajo; S.estim = null; S.prop = null;
      if (r.reutilizado) { await cargarPropuesta(); avisar('Ya había un trabajo redactado con estas mismas fuentes: se muestra para revisar, sin volver a cobrar.', 'atencion'); }
      else avisar('Quedó en cola. La redacción corre en segundo plano.', 'bien');
      programar();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && d.reason === 'estimado_cambio' && d.estimado && S.estim) {
        S.estim = { ...S.estim, maximo_usd: d.estimado.maximo_usd, estimado_usd: d.estimado.estimado_usd, techo_teorico_usd: d.estimado.techo_usd };
        throw e;
      }
      if (e.estado === 409 && (d.reason === 'hay_parcial' || d.reason === 'trabajo_en_curso')) { S.estim = null; fallar(e); await cargar(); return; }
      throw e;
    }
  }, 'confirmar');

  const cancelar = () => conOcupado(async () => {
    const r = await post('trabajos/' + encodeURIComponent(S.trabajo.id) + '/cancelar');
    S.trabajo = r.trabajo;
    avisar('Se pidió cancelar: termina la tanda en curso y queda lo ya redactado.', 'atencion');
    programar();
  }, 'cancelar');

  const continuar = (confirmo) => conOcupado(async () => {
    try {
      const r = await post('trabajos/' + encodeURIComponent(S.trabajo.id) + '/reanudar', confirmo === undefined ? {} : { confirmo_maximo_usd: confirmo });
      S.trabajo = r.trabajo; S.reanudar = null; S.prop = null;
      avisar('Se retomó la redacción desde la primera tanda sin redactar.', 'bien');
      programar();
    } catch (e) {
      const d = e.datos || {};
      if (e.estado === 409 && (d.reason === 'falta_confirmar' || d.reason === 'estimado_cambio') && d.estimado) {
        S.reanudar = { maximo: d.estimado.maximo_usd, estimado: d.estimado.estimado_usd, tandas: d.estimado.tandas, saldo: d.saldo_usd };
        if (d.reason === 'estimado_cambio') throw e;
        return;
      }
      throw e;
    }
  }, 'continuar');

  async function decidir(ids, decision, extra, foco) {
    if (S.ocupado) return false;
    let ok = false;
    S.ocupado = true; S.errorFila = null; pintar(foco);
    try {
      const lotes = new Map();           // mismo tipo y criticidad por lote: lo que la persona ve en cada fila
      for (const id of ids) {
        const s = S.sel[id] || {};
        const c = decision === 'descartar' || decision === 'pendiente' ? '-' : s.tipo + '|' + s.crit;
        if (!lotes.has(c)) lotes.set(c, []);
        lotes.get(c).push(id);
      }
      for (const [c, lista] of lotes) {
        const [tipo, criticidad] = c === '-' ? [undefined, undefined] : c.split('|');
        for (let i = 0; i < lista.length; i += MAX_IDS) {
          const cuerpoPedido = { ids: lista.slice(i, i + MAX_IDS), decision, ...(tipo ? { tipo, criticidad } : {}), ...(extra || {}) };
          await post('trabajos/' + encodeURIComponent(S.trabajo.id) + '/revision', cuerpoPedido);
          if (!vivo()) return false;
        }
      }
      await cargarPropuesta();
      ok = true;
    } catch (e) {
      const m = mensajeDeErrorApi(e);
      if (ids.length === 1 && m) S.errorFila = { id: ids[0], texto: m }; else fallar(e);
      try { await cargarPropuesta(); } catch (_) { /* queda lo último que se vio */ }
    } finally {
      S.ocupado = false;
      if (vivo()) pintar(foco);
    }
    return ok;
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
        catch (e) { throw new Error(mensajeDeErrorApi(e)); }
        await cargar();
      }
    });
  }

  function abrirGuardar() {
    const cont = contadores(S.prop.estados, S.prop.pendientes);
    const nuevoModo = S.trabajo.modo;
    abrirDialogo(ctx.vista, {
      titulo: 'Guardar el URS',
      intro: 'Se va a guardar como borrador un URS con ' + cont.total_guardar + ' requisito(s): ' + cont.aceptados + ' aceptado(s) y ' + cont.fuera
        + ' fuera de alcance. ' + (nuevoModo === 'agregar' ? 'Se agregan al URS existente: no se renumera ni se toca lo que ya estaba.' : 'Se crea el documento URS del proyecto.')
        + ' Antes de escribir, el motor de análisis revisa la coherencia: si encuentra problemas, no se guarda nada.',
      campos: [], textoOk: 'Guardar URS',
      destinoFoco: () => cuerpo.querySelector('[data-foco="guardado"], [data-foco="guardar"]') || titulo,
      alEnviar: async () => {
        try {
          const r = await post('trabajos/' + encodeURIComponent(S.trabajo.id) + '/guardar', { confirmo_total: cont.total_guardar });
          if (!vivo()) return;
          S.guardado = r; S.trabajo = null; S.ultimo = r.trabajo || null; S.prop = null; S.editando = null;
          avisar('El URS se guardó como borrador.', 'bien');
          pintar('guardado');
        } catch (e) {
          const mensaje = mensajeDeErrorApi(e);
          if (e.estado === 409 || e.estado === 404) { try { await cargarPropuesta(); } catch (_) { /* se muestra lo anterior */ } if (vivo()) pintar(); }
          throw new Error(mensaje || mensajeDeError(null));
        }
      }
    });
  }

  // ── pintura ─────────────────────────────────────────────────────────────────────────────────────────────────
  function pintar(foco) {
    if (!vivo()) return;
    const area = ctx.vista.closest('main');
    const y = area ? area.scrollTop : 0;
    if (foco) S.foco = foco;
    vaciar(cuerpo);
    if (S.cargando) cuerpo.appendChild(el('p', { class: 'sv-sub', role: 'status' }, 'Cargando…'));
    else cuerpo.append(...[pasos(), S.guardado ? panelGuardado() : null, panelRequisitos(), panelEstimar(), panelAvance(), panelRevision()].filter(Boolean));
    if (S.foco) {
      const n = cuerpo.querySelector('[data-foco="' + S.foco.replace(/[^A-Za-z0-9_-]/g, '') + '"]');
      if (n) n.focus({ preventScroll: true });
      S.foco = null;
    }
    if (area) area.scrollTop = y;
  }

  function pasoActual() {
    if (S.guardado) return 'guardar';
    if (S.trabajo && intervaloDeConsulta(S.trabajo) !== null) return 'avance';
    if (S.trabajo && S.prop) return 'revision';
    if (S.trabajo) return 'avance';
    if (puedeRedactar(S.pre)) return 'estimar';
    return 'requisitos';
  }

  function pasos() {
    const actual = pasoActual();
    const i = PASOS.indexOf(actual);
    return el('ol', { class: 'sv-redactor-pasos', 'aria-label': 'Pasos para redactar el URS' }, PASOS.map((p, k) =>
      el('li', { class: 'sv-redactor-paso' + (k < i ? ' sv-redactor-paso--hecho' : '') + (k === i ? ' sv-redactor-paso--actual' : ''), 'aria-current': k === i ? 'step' : null },
        el('span', { class: 'sv-redactor-paso__n', 'aria-hidden': 'true' }, String(k + 1)), ROTULO_PASO[p],
        k < i ? el('span', { class: 'sv-redactor-solo-lector' }, ' (hecho)') : null)));
  }

  function enlaceA(seccion, texto) {
    return el('a', { class: 'sv-redactor-enlace', href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion }) }, texto);
  }
  const destinos = { mapa: 'Ir al mapa del proceso', ficha: 'Ir a la ficha del sistema', documentos: 'Ir a documentos' };

  function panelRequisitos() {
    const filas = filasRequisitos(S.pre);
    const listo = puedeRedactar(S.pre);
    const cons = S.pre.consentimiento || {};
    const extra = [];
    if (S.pre.agentes_encendidos !== true) extra.push(el('li', { class: 'sv-redactor-req-previo sv-redactor-req-previo--falta' }, el('span', { class: 'sv-pildora sv-pildora--error' }, 'Falta'), ' ', 'Los agentes están apagados en este servidor.'));
    if (S.pre.puede_redactar !== true) extra.push(el('li', { class: 'sv-redactor-req-previo sv-redactor-req-previo--falta' }, el('span', { class: 'sv-pildora sv-pildora--error' }, 'Falta'), ' ', 'Tu cuenta no puede redactar el URS en este proyecto.'));
    const avisos = avisosDe(S.pre);
    const pieza = el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-req' },
      el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-req' }, 'Requisitos previos'),
      el('ul', { class: 'sv-redactor-lista' }, filas.map((f) => el('li', { class: 'sv-redactor-req-previo' + (f.ok ? '' : ' sv-redactor-req-previo--falta') },
        el('span', { class: 'sv-pildora ' + (f.ok ? 'sv-pildora--bien' : 'sv-pildora--error') }, f.ok ? 'Listo' : 'Falta'), ' ', f.rotulo,
        f.detalle ? el('span', { class: 'sv-redactor-detalle' }, f.detalle) : null,
        f.destino ? enlaceA(f.destino, destinos[f.destino]) : null,
        f.clave === 'consentimiento' && !f.ok && cons.puede_darlo
          ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'consentimiento' }, on: { click: abrirConsentimiento } }, 'Ver y dar el consentimiento')
          : (f.clave === 'consentimiento' && !f.ok ? el('span', { class: 'sv-redactor-detalle' }, 'Pedile a quien administra el proyecto que lo dé.') : null))), extra),
      avisos.length ? el('div', { class: 'sv-aviso sv-aviso--atencion' }, el('p', { class: 'sv-redactor-aviso-titulo' }, 'Avisos'),
        el('ul', { class: 'sv-redactor-lista' }, avisos.map((a) => el('li', null, a)))) : null,
      listo ? el('p', { class: 'sv-sub' }, 'Todo está en orden para redactar.')
        : el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, 'Todavía no se puede redactar el URS. Resolvé lo que falta y volvé a comprobar.',
          ' ', el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'comprobar' }, on: { click: () => conOcupado(cargar, 'comprobar') } }, 'Volver a comprobar')));
    return pieza;
  }

  function panelEstimar() {
    if (!puedeRedactar(S.pre) || S.guardado || (S.trabajo && intervaloDeConsulta(S.trabajo) !== null)) return null;
    const m = modo();
    const e = S.estim;
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-est' }, 'Estimar y confirmar')];
    hijos.push(m === 'agregar'
      ? el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El proyecto ya tiene un URS (revisión ' + S.pre.urs.rev + '). El redactor va a agregar requisitos nuevos: no renumera lo existente, los ids que ya están no cambian.')
      : el('p', { class: 'sv-sub' }, 'El proyecto todavía no tiene URS: se va a crear desde cero a partir del mapa, los levantamientos, el HLRA y la ficha.'));
    hijos.push(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'estimar' }, disabled: S.ocupado, on: { click: estimar } }, e ? 'Estimar de nuevo' : 'Estimar costo'));
    if (e) {
      hijos.push(el('dl', { class: 'sv-redactor-datos' },
        ...[['Tandas', String(e.tandas)], ['Costo estimado', formatoUsd(e.estimado_usd)], ['Máximo que se podría cobrar', formatoUsd(e.maximo_usd)],
          ['Saldo del proyecto', formatoUsd(e.saldo_usd)], ['Tope del proyecto', formatoUsd(e.tope_usd)]].flatMap(([k, v]) => [el('dt', null, k), el('dd', null, v)])));
      if (Array.isArray(e.plan) && e.plan.length) {
        hijos.push(el('ul', { class: 'sv-redactor-lista sv-redactor-plan' }, e.plan.map((t) => el('li', null,
          (/^T\d{2,3}$/.test(t.id) ? t.id : 'Tanda') + ' · ' + (CLASE[t.clase] || 'Requisitos') + ' · ' + t.items + ' ítem(s), ' + t.pasos + ' paso(s) del mapa'))));
      }
      const bloqueo = e.hay_otro_en_marcha ? 'Ya hay una redacción en marcha en este proyecto.' : e.alcanza === false ? mensajeDeError('saldo_insuficiente')
        : e.consentimiento && e.consentimiento.vigente === false ? mensajeDeError('sin_consentimiento') : null;
      if (bloqueo) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, bloqueo));
      const hay = e.existente || {};
      if (hay.listo || hay.continuable) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion' },
        'Ya hay un trabajo con estas mismas fuentes (' + (hay.listo ? 'ya redactado' : 'a medias') + '). Recargá la pantalla para verlo: no se cobra de nuevo lo ya redactado.'));
      hijos.push(el('p', { class: 'sv-redactor-maximo' }, 'Al confirmar autorizás un gasto de hasta ', el('strong', null, formatoUsd(e.maximo_usd)), ' en este trabajo.'));
      hijos.push(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'confirmar' }, disabled: S.ocupado || !!bloqueo || !!hay.listo || !!hay.continuable, on: { click: iniciar } },
        'Confirmar máximo y redactar'));
    }
    const raiz = el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-est' }, hijos);
    if (S.trabajo && !e) return el('details', { class: 'sv-redactor-panel' }, el('summary', null, 'Empezar un trabajo nuevo'), raiz);
    return raiz;
  }

  function panelAvance() {
    const t = S.trabajo;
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
    if (t.error) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, t.error.mensaje || mensajeDeError(t.error.codigo)));
    const acc = [];
    if (v.puede.cancelar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'cancelar' }, disabled: S.ocupado || t.cancelando, on: { click: cancelar } }, 'Cancelar'));
    if (v.puede.continuar && !S.reanudar) acc.push(el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'continuar' }, disabled: S.ocupado, on: { click: () => continuar() } }, 'Continuar'));
    if (acc.length) hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    if (S.reanudar) hijos.push(el('div', { class: 'sv-aviso sv-aviso--atencion' },
      el('p', null, 'Lo que falta redactar cuesta unos ' + formatoUsd(S.reanudar.estimado) + ', con un máximo de ' + formatoUsd(S.reanudar.maximo) + '. Saldo del proyecto: ' + formatoUsd(S.reanudar.saldo) + '. Lo ya redactado no se vuelve a cobrar.'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'confirmar-continuar' }, disabled: S.ocupado, on: { click: () => continuar(S.reanudar.maximo) } }, 'Confirmar máximo y continuar')));
    if (activo) hijos.push(el('p', { class: 'sv-sub' }, 'Esta pantalla se actualiza sola mientras se redacta.'));
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-avance' }, hijos);
  }

  function panelGuardado() {
    const r = S.guardado;
    const doc = r.documento || {};
    return el('section', { class: 'sv-redactor-panel sv-redactor-panel--bien', 'aria-labelledby': 'sv-rur-ok' },
      el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-ok', tabindex: '-1', dataset: { foco: 'guardado' } }, 'URS guardado'),
      el('p', null, 'Se guardó el documento ', el('strong', null, typeof doc.code === 'string' ? doc.code : 'URS'), doc.rev ? ' (revisión ' + doc.rev + ')' : null,
        ' como borrador, con ' + (Number.isInteger(r.agregados) ? r.agregados : 0) + ' requisito(s) agregado(s)'
        + (Number.isInteger(r.fuera_de_alcance) && r.fuera_de_alcance ? ' y ' + r.fuera_de_alcance + ' fuera de alcance' : '') + '.'),
      Array.isArray(r.ids) && r.ids.length ? el('p', { class: 'sv-sub' }, 'Ids: ' + r.ids.filter((i) => /^URS(-NF)?-\d{3}$/.test(i)).join(', ')) : null,
      el('a', { class: 'sv-btn sv-btn--primario sv-redactor-enlace-boton', dataset: { foco: 'abrir' },
        href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos', doc: typeof doc.code === 'string' ? doc.code : undefined }) }, 'Abrir en Documentos'),
      el('p', { class: 'sv-sub' }, 'Lo encontrás en la sección Documentos del proyecto, como borrador. Falta revisarlo y mandarlo a firmas desde ahí.'));
  }

  function pildoraFila(f) {
    const [t, tono] = ESTADO_FILA[f.estado] || ['Propuesto', 'neutro'];
    return el('span', { class: 'sv-pildora sv-pildora--' + tono }, t);
  }

  function panelRevision() {
    if (!S.trabajo || !S.prop) return null;
    const p = S.prop, t = S.trabajo, v = estadoVisible(t);
    const cont = contadores(p.estados, p.pendientes);
    const hijos = [el('h2', { class: 'sv-redactor__subtitulo', id: 'sv-rur-rev' }, 'Revisar la propuesta')];
    hijos.push(el('p', { class: 'sv-sub' }, 'Cada requisito trae su fuente. Tipo y criticidad quedan «propuestos» hasta que los confirmes: aceptar, editar o mandar a fuera de alcance los confirma con lo que ves en los selectores.'));
    hijos.push(el('ul', { class: 'sv-redactor-contadores', 'aria-label': 'Resumen de la revisión' },
      [['Aceptados', cont.aceptados, 'bien'], ['Pendientes de decidir', cont.pendientes, cont.pendientes ? 'atencion' : 'neutro'], ['Descartados', cont.descartados, 'neutro'],
        ['Fuera de alcance', cont.fuera, 'neutro'], ['Sin confirmar tipo', cont.sin_tipo, cont.sin_tipo ? 'atencion' : 'neutro'], ['Sin confirmar criticidad', cont.sin_criticidad, cont.sin_criticidad ? 'atencion' : 'neutro']]
        .map(([k, n, tono]) => el('li', { class: 'sv-redactor-contador' }, el('span', { class: 'sv-pildora sv-pildora--' + tono }, String(n)), ' ' + k))));
    if (!p.vigentes) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, mensajeDeError('fuentes_cambiaron') + ' Por eso no se puede calcular la cobertura ni guardar.'));
    const des = descartesPorMotivo(t.descartados);
    if (des.length) hijos.push(el('details', { class: 'sv-redactor-detalles' }, el('summary', null, 'Descartados automáticamente (' + des.reduce((a, d) => a + d.n, 0) + ')'),
      el('ul', { class: 'sv-redactor-lista' }, des.map((d) => el('li', null, d.n + ' · ' + d.texto)))));
    hijos.push(coberturaPanel(p.cobertura));
    if (!p.filas.length) hijos.push(el('p', { class: 'sv-sub' }, 'La redacción no dejó ningún requisito para revisar.'));
    let n = 0;
    for (const g of agruparPropuesta(p.filas)) {
      const idsPend = g.filas.filter((f) => f.estado === 'propuesto').map((f) => f.id);
      hijos.push(el('section', { class: 'sv-redactor-grupo' },
        el('div', { class: 'sv-redactor-grupo__cab' },
          el('h3', { class: 'sv-redactor-grupo__titulo' }, g.grupo), el('span', { class: 'sv-pildora sv-pildora--neutro' }, CLASE[g.clase] || 'Requisitos'),
          el('span', { class: 'sv-sub' }, g.filas.length + ' requisito(s) · ' + g.pendientes + ' sin confirmar'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', dataset: { foco: 'grupo-' + g.tandas[0] + '-' + g.clase },
            disabled: S.ocupado || !idsPend.length, 'aria-label': 'Confirmar todos los de este grupo: ' + g.grupo,
            on: { click: () => decidir(idsPend, 'aceptar', null, 'grupo-' + g.tandas[0] + '-' + g.clase).then((ok) => { if (ok) avisar('Se confirmaron ' + idsPend.length + ' requisito(s) del grupo con el tipo y la criticidad que se veían.', 'bien'); }) } },
            'Confirmar todos los de este grupo')),
        el('div', { class: 'sv-redactor-grupo__nota sv-sub' }, 'Usa el tipo y la criticidad que ves en cada requisito.'),
        g.filas.map((f) => fila(f, ++n))));
    }
    hijos.push(panelGuardar(cont, v));
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rur-rev' }, hijos);
  }

  function coberturaPanel(c) {
    if (!c) return el('p', { class: 'sv-sub' }, 'La cobertura no está disponible porque las fuentes cambiaron.');
    const lista = (items, tit, texto) => el('details', { class: 'sv-redactor-detalles' }, el('summary', null, tit),
      items.length ? el('ul', { class: 'sv-redactor-lista' }, items.map((i) => el('li', null, texto(i)))) : el('p', { class: 'sv-sub' }, 'Ninguno.'));
    return el('div', { class: 'sv-redactor-cobertura' },
      el('p', { class: 'sv-sub' }, 'Cobertura: ' + c.total_funciones + ' función(es) en uso y ' + c.total_pasos + ' paso(s) del mapa sin requisito.'),
      lista(c.funciones_sin_requisito || [], 'Funciones en uso sin requisito (' + c.total_funciones + ')', (i) => i.nombre),
      lista(c.pasos_sin_requisito || [], 'Pasos del mapa sin requisito (' + c.total_pasos + ')', (i) => i.id + ' · ' + i.proceso));
  }

  function fila(f, n) {
    const desc = f.estado === 'descartado';
    const sel = S.sel[f.id] || { tipo: f.tipo_propuesto, crit: f.criticidad_propuesta };
    const etiqueta = ' requisito ' + n;
    const tipoSel = el('select', { class: 'sv-campo sv-redactor-select', 'aria-label': 'Tipo del' + etiqueta, disabled: S.ocupado || desc, on: { change: (e) => { sel.tipo = e.target.value; S.sel[f.id] = sel; } } },
      Object.entries(TIPOS).map(([k, tx]) => el('option', { value: k, selected: sel.tipo === k }, tx)));
    const critSel = el('select', { class: 'sv-campo sv-redactor-select', 'aria-label': 'Criticidad del' + etiqueta, disabled: S.ocupado || desc, on: { change: (e) => { sel.crit = e.target.value; S.sel[f.id] = sel; } } },
      Object.entries(CRITICIDADES).map(([k, tx]) => el('option', { value: k, selected: sel.crit === k }, tx)));
    const marca = (conf, propuesto) => el('span', { class: 'sv-redactor-marca' + (conf ? ' sv-redactor-marca--ok' : '') }, conf ? 'confirmado' : propuesto);
    const bt = (texto, fn, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--secundario'), 'aria-label': texto + etiqueta, disabled: S.ocupado,
      dataset: { foco: 'req-' + f.id + '-' + texto.split(' ')[0] }, on: { click: fn } }, texto);
    const foco = 'req-' + f.id;
    const hijos = [el('div', { class: 'sv-redactor-req__cab' }, el('span', { class: 'sv-redactor-req__n' }, '#' + n), pildoraFila(f), f.editado ? el('span', { class: 'sv-sub' }, 'texto editado por la persona') : null)];
    if (S.editando === f.id) {
      const caja = el('textarea', { class: 'sv-campo', rows: 3, maxlength: TEXTO_MAX * 2, 'aria-label': 'Texto del' + etiqueta, dataset: { foco: foco + '-texto' } });
      caja.value = f.texto;
      const cuenta = el('span', { class: 'sv-sub', 'aria-live': 'off' }, '');
      const actualizar = () => { const l = caja.value.split(/\s+/).filter(Boolean).join(' ').length; cuenta.textContent = l + ' de ' + TEXTO_MAX + ' caracteres (mínimo ' + TEXTO_MIN + ')'; };
      caja.addEventListener('input', actualizar); actualizar();
      hijos.push(el('div', { class: 'sv-redactor-edicion' }, caja, cuenta,
        S.errorFila && S.errorFila.id === f.id ? el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, S.errorFila.texto) : null,
        el('div', { class: 'sv-redactor-acciones' },
          el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: S.ocupado, 'aria-label': 'Guardar texto del' + etiqueta, on: { click: async () => {
            const t = caja.value.split(/\s+/).filter(Boolean).join(' ');
            if (t.length < TEXTO_MIN || t.length > TEXTO_MAX) { S.errorFila = { id: f.id, texto: mensajeDeError('largo', 'texto') }; pintar(foco + '-texto'); return; }
            const ok = await decidir([f.id], 'editar', { texto: t }, foco + '-Editar');
            if (ok) { S.editando = null; pintar(foco + '-Editar'); }
          } } }, 'Guardar texto'),
          el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: S.ocupado, 'aria-label': 'Cancelar la edición del' + etiqueta, on: { click: () => { S.editando = null; S.errorFila = null; pintar(foco + '-Editar'); } } }, 'Cancelar edición'))));
    } else {
      hijos.push(el('p', { class: 'sv-redactor-req__texto' + (desc ? ' sv-redactor-req__texto--descartado' : '') }, f.texto));
    }
    hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Fuente: ' + textoFuente(f)));
    if (f.nota_ref) hijos.push(el('p', { class: 'sv-redactor-req__fuente sv-sub' }, 'Lleva una nota del documento de origen.'));
    if (!desc) hijos.push(el('div', { class: 'sv-redactor-req__clasif' },
      el('label', { class: 'sv-redactor-etiqueta' }, 'Tipo ', tipoSel, ' ', marca(!!f.tipo_confirmado, 'propuesto por el agente')),
      el('label', { class: 'sv-redactor-etiqueta' }, 'Criticidad ', critSel, ' ', marca(!!f.criticidad_confirmada, f.criticidad_origen === 'hlra' ? 'propuesto por el HLRA' : 'propuesto por el agente'))));
    if (S.errorFila && S.errorFila.id === f.id && S.editando !== f.id) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, S.errorFila.texto));
    if (S.editando !== f.id) {
      const acc = desc ? [bt('Volver a pendiente', () => decidir([f.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')]
        : [bt('Aceptar', () => decidir([f.id], 'aceptar', null, foco + '-Aceptar'), f.estado === 'propuesto' ? 'sv-btn--primario' : 'sv-btn--secundario'),
          bt('Editar', () => { S.editando = f.id; S.errorFila = null; pintar(foco + '-texto'); }),
          bt('Descartar', () => decidir([f.id], 'descartar', null, foco + '-Descartar'), 'sv-btn--discreto'),
          bt('Fuera de alcance', () => decidir([f.id], 'fuera_alcance', null, foco + '-Fuera'), 'sv-btn--discreto'),
          ...(f.estado !== 'propuesto' ? [bt('Volver a pendiente', () => decidir([f.id], 'pendiente', null, foco + '-Volver'), 'sv-btn--discreto')] : [])];
      hijos.push(el('div', { class: 'sv-redactor-acciones' }, acc));
    }
    return el('article', { class: 'sv-redactor-req sv-redactor-req--' + f.estado, dataset: { req: f.id } }, hijos);
  }

  function panelGuardar(cont, v) {
    const p = S.prop;
    const motivos = [];
    if (!v.puede.guardar) motivos.push('El trabajo quedó a medias: solo se guarda uno que terminó de redactarse. Continuá la redacción o empezá un trabajo nuevo.');
    if (!puedeGuardar(p.pendientes)) motivos.push('Faltan decisiones: ' + cont.pendientes + ' sin decidir, ' + cont.sin_tipo + ' sin tipo confirmado, ' + cont.sin_criticidad + ' sin criticidad confirmada.');
    if (cont.total_guardar === 0) motivos.push('No hay ningún requisito aceptado ni fuera de alcance para guardar.');
    if (!p.vigentes) motivos.push('Las fuentes cambiaron desde que se redactó.');
    const habilitado = !motivos.length && !S.ocupado;
    return el('section', { class: 'sv-redactor-guardar', 'aria-labelledby': 'sv-rur-gu' },
      el('h3', { class: 'sv-redactor__subtitulo', id: 'sv-rur-gu' }, 'Guardar el URS'),
      el('p', null, 'Se guardan ' + cont.total_guardar + ' requisito(s) (' + cont.aceptados + ' aceptados, ' + cont.fuera + ' fuera de alcance) como borrador. Los descartados no entran.'),
      motivos.length ? el('ul', { class: 'sv-redactor-lista sv-redactor-motivos' }, motivos.map((m) => el('li', null, m))) : null,
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', dataset: { foco: 'guardar' }, disabled: !habilitado, on: { click: abrirGuardar } }, 'Guardar URS'));
  }

  // ── arranque ────────────────────────────────────────────────────────────────────────────────────────────────
  pintar();
  try {
    await cargar();
  } catch (e) {
    if (!vivo()) return titulo;
    S.cargando = false; vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, mensajeDeErrorApi(e)));
  }
  return titulo;
}
