// Pantalla «Mapa del proceso» (Mapi): conversacion a la izquierda, mapa (diagrama, tabla, huecos) a la derecha.
// Todo dato entra como nodo de texto. Los permisos y el estado que llegan del servidor solo se muestran: el servidor decide.
// La conversacion vive solo en la memoria de la pagina: nada de lo que escribe la persona se guarda en el navegador.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo, campoEtiquetado } from '../dialogo.js';
import '/js/personajes.js';   // el mismo código de los personajes que usa la página clásica (define window.Personajes)
import { buildHash } from '../router.js';
import { candidatosConectar, candidatosMover, textoDescartes, mensajeDeErrorTramo, lineasImpacto, enganchesIniciales, eleccionCompleta, etiquetaTramo } from '../mapa-tramo-logica.js';
import { dibujar } from '../mapa-diagrama.js';
import { TEXTO_FUNCIONES_SIN_LECTURA } from '../mapa-procesos-logica.js';
import { nombreArchivo, svgAutocontenido, descargarSvg, descargar, svgAPng } from '../mapa-exportar.js';
import {
  NOMBRE_CAMPO, MOTIVOS_NO, mensajeDeError, textoBloqueo, textoOrigen, tonoOrigen, etiquetaHueco, resumenHuecos, fraseSalidas, textoDato,
  formatoUsd, idDeTurno, textoCambio, textoSugerencia, avisoDeTurno
} from '../mapa-logica.js';

const PRIMERA = 'Contame qué proceso querés mapear y con qué paso empieza. Con tus palabras alcanza: yo te voy preguntando lo que falte.';

export async function renderMapaProceso(ctx) {
  // Con el interruptor de procesos encendido, la ruta lleva el codigo del proceso; apagado (ctx.proceso nulo), las rutas de siempre.
  const base = '/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/mapeador' + (ctx.proceso ? '/procesos/' + encodeURIComponent(ctx.proceso) : '');
  const baseLeer = ctx.proceso ? base + '/estado' : base;   // por proceso la lectura es PRn/estado; la ruta vieja lee en la raiz
  const vivo = () => ctx.vigente() && !(ctx.senal && ctx.senal.aborted);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Mapa del proceso');
  const acciones = el('div', { class: 'sv-cabecera__acciones' });
  const aviso = el('div', { class: 'sv-aviso sv-mapa-solo-pantalla', role: 'status', hidden: true });
  const impresion = el('section', { class: 'sv-mapa-impresion', 'aria-hidden': 'true' });
  const cuerpo = el('div', { class: 'sv-mapa sv-mapa-solo-pantalla' });
  const barra = el('nav', { class: 'sv-procs__barra sv-mapa-solo-pantalla', 'aria-label': 'Proceso del mapa', hidden: true });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera sv-mapa-solo-pantalla' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || '')), acciones),
    barra, aviso, cuerpo, impresion);

  const S = { tramo: null, deshacerTramo: null, avisoReapertura: false, reabierto: false, revisiones: null, datos: null, mensajes: [], pestana: 'diagrama', elegido: null, ocupado: false, borrador: '', vaciarCaja: false, enfocar: false };

  function avisar(texto, tipo) {
    aviso.className = 'sv-aviso' + (tipo ? ' sv-aviso--' + tipo : '');
    aviso.textContent = texto || '';
    aviso.hidden = !texto;
  }

  async function llamar(ruta, cuerpoPedido) {
    try {
      const r = await api(base + '/' + ruta, { metodo: 'POST', cuerpo: { rev: S.datos.rev, ...cuerpoPedido }, limiteMs: 200000,   // peor caso del servidor: 45 s del primer intento + 120 s del segundo
         senal: ctx.senal });
      if (!vivo()) return null;
      if (r.sin_cambios) avisar('No hubo nada para cambiar: el mapa ya estaba así.', 'atencion');
      if (r.mapa) { S.datos.rev = r.rev; S.datos.mapa = r.mapa; S.datos.huecos = r.huecos; }
      if (Array.isArray(r.funciones_asignadas_automaticamente) && r.funciones_asignadas_automaticamente.length && S.datos.funciones_asignadas !== undefined) {
        S.datos.funciones_asignadas += r.funciones_asignadas_automaticamente.length;      // vincular una funcion a un paso la asigna al proceso
        dibujarBarra(S.lista);
      }
      if (r.reabierto) S.reabierto = true;          // editar un mapa cerrado lo reabrio: queda un aviso hasta que se vuelva a cerrar
      if (ruta === 'cerrar' || ruta === 'reabrir') S.reabierto = false;
      if (r.auditoria_pendiente) avisar('Se guardó, pero el registro de auditoría quedó pendiente. Avisale a quien administra el servidor.', 'atencion');
      return r;
    } catch (e) {
      if (!vivo()) return null;
      if (e.estado === 0 && ruta === 'turno') {
        // Se acabo la espera: el servidor puede haber aplicado el turno o no. Se vuelve a leer el estado real.
        try { await recargar(); } catch (_) { /* queda el aviso */ }
        throw new Error('La respuesta tardó demasiado. Se muestra el estado actual del mapa: revisá si el turno se aplicó antes de repetirlo.');
      }
      if (e.estado === 409 && e.datos && (e.datos.reason === 'conflicto_rev' || e.datos.reason === 'turno_en_curso')) await recargar();
      const motivo = textoDescartes(e.datos && e.datos.descartadas);       // por que el servidor descarto una operacion manual (texto fijo)
      if (e.datos && e.datos.reabierto) { S.reabierto = true; try { await recargar(); } catch (_) { /* queda el aviso */ } }
      throw new Error(motivo && e.datos && e.datos.reason === 'sin_cambios' ? motivo : mensajeDeError(e));
    }
  }

  // Tras un turno se vuelve a leer lo que cambia con el gasto (gastado, turnos de hoy), sin tocar el mapa ni la conversacion.
  async function refrescarMotor() {
    try {
      const nuevo = await api(baseLeer, { senal: ctx.senal });
      if (!vivo()) return;
      S.datos.motor = nuevo.motor; S.datos.turnos_uso = nuevo.turnos_uso; S.datos.estimado_usd = nuevo.estimado_usd;
      S.datos.puede_deshacer = nuevo.puede_deshacer;
    } catch (_) { /* se muestra lo ultimo conocido */ }
  }

  // Al cargar o recargar, si el tramo quitado es la revision vigente, el banner de deshacer sigue disponible.
  function recordarTramo() {
    if (S.datos && S.datos.ultima_revision_tipo === 'tramo') S.deshacerTramo = S.datos.rev;
    else if (S.deshacerTramo !== null && S.datos && S.deshacerTramo !== S.datos.rev) S.deshacerTramo = null;
  }

  async function recargar() {
    S.datos = await api(baseLeer, { senal: ctx.senal });
    if (!vivo()) return;
    recordarTramo();
    dibujarTodo();
    if (ctx.proceso && S.lista !== undefined) dibujarBarra(S.lista);
  }

  // Un proceso archivado o fuera de alcance se ve pero no se edita (el servidor tambien lo rechaza).
  function procesoEditable() {
    return !ctx.proceso || !S.datos.proceso || S.datos.proceso.estado === 'activo';
  }

  // Con la edicion avanzada un mapa cerrado se puede editar (se reabre solo); sin ella, hay que reabrirlo a mano.
  const avanzada = () => !!(S.datos.motor && S.datos.motor.edicion_avanzada);
  const cierraEdicion = () => S.datos.mapa.estado === 'cerrado' && !avanzada();

  // Primer cambio sobre un mapa cerrado: se avisa que se reabre (una vez por sesion de pantalla, en memoria).
  function conReapertura(fn) {
    if (S.datos.mapa.estado !== 'cerrado' || !avanzada() || S.avisoReapertura) return fn();
    return abrirDialogo(ctx.vista, { titulo: 'Editar un mapa cerrado', intro: 'Si editás, el mapa se reabre. Lo que no cambies sigue confirmado.',
      campos: [], textoOk: 'Editar y reabrir', alEnviar: async () => { S.avisoReapertura = true; await fn(); } });
  }

  function permiteEditar() {
    return !!(S.datos.puede_editar && S.datos.motor.habilitado && !S.datos.bloqueo && procesoEditable());
  }

  const irAProceso = (codigo) => { location.hash = buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa', proceso: codigo }); };

  // Nivel 2: «← Procesos · PRn · Nombre» y un selector de los procesos activos. El nombre entra como texto, nunca como marcado.
  function dibujarBarra(lista) {
    S.lista = lista;
    if (!ctx.proceso || !S.datos || !S.datos.proceso) { barra.hidden = true; return; }
    const pr = S.datos.proceso;
    const hijos = [
      el('a', { class: 'sv-btn sv-btn--discreto', href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa' }) }, '← Procesos'),
      el('strong', null, pr.codigo), el('span', null, pr.nombre)];
    const activos = lista && Array.isArray(lista.procesos) ? lista.procesos : [];
    if (activos.length > 1) {
      const sel = el('select', { class: 'sv-campo', 'aria-label': 'Cambiar de proceso', on: { change: (ev) => irAProceso(ev.target.value) } },
        activos.map((x) => el('option', { value: x.codigo, selected: x.codigo === pr.codigo }, x.codigo + ' · ' + x.nombre)));
      hijos.push(sel);
    }
    const d = S.datos;
    if (d.funciones_sin_lectura) hijos.push(el('span', { class: 'sv-aviso sv-aviso--atencion', role: 'status', dataset: { sinLectura: 'si' } }, TEXTO_FUNCIONES_SIN_LECTURA + ' ',
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => accion(async () => { await recargar(); }) } }, 'Reintentar')));
    else if ((d.funciones_conocidas || 0) > 0 || (d.funciones_asignadas || 0) > 0) {
      hijos.push(el('span', { class: 'sv-sub', dataset: { funcionesDelProceso: 'si' } }, 'Funciones del proceso: ' + (d.funciones_asignadas || 0)));
      if (!d.funciones_asignadas && pr.estado === 'activo') hijos.push(el('span', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, 'Este proceso no tiene funciones asignadas. Se puede mapear igual. ',
        el('a', { href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'mapa' }) }, 'Asignar funciones')));
    }
    if (pr.estado !== 'activo') hijos.push(el('span', { class: 'sv-aviso sv-aviso--atencion', role: 'status' },
      pr.estado === 'archivado' ? 'Este proceso está archivado: el mapa se puede ver pero no modificar.' : 'Este proceso no está activo: el mapa se puede ver pero no modificar.'));
    barra.replaceChildren(...hijos);
    barra.hidden = false;
  }

  // ── conversacion ────────────────────────────────────────────────────────────────────────────────────────
  function panelChat() {
    const d = S.datos, m = d.mapa;
    const lista = el('ol', { class: 'sv-mapa-chat__lista', 'aria-live': 'polite' });
    const inicial = m.pasos.length === 0 ? PRIMERA : null;
    if (inicial) lista.appendChild(burbuja('mapi', inicial));
    for (const x of S.mensajes) lista.appendChild(burbuja(x.de, x.texto));
    if (m.pregunta_abierta && !S.ocupado && !S.mensajes.some((x) => x.de === 'mapi' && x.texto === m.pregunta_abierta.texto)) {
      lista.appendChild(burbuja('mapi', m.pregunta_abierta.texto));
    }
    if (S.ocupado) lista.appendChild(el('li', { class: 'sv-mapa-burbuja sv-mapa-burbuja--mapi sv-mapa-burbuja--pensando', role: 'status' },
      el('span', { class: 'sv-mapa-burbuja__quien' }, d.motor.nombre_agente), el('p', null, 'Pensando…')));
    const caja = el('textarea', { class: 'sv-campo', rows: 3, maxlength: d.limites.respuesta, 'aria-label': 'Tu respuesta' });
    const enviar = el('button', { type: 'button', class: 'sv-btn sv-btn--primario' }, 'Enviar');
    const deshacer = el('button', { type: 'button', class: 'sv-btn sv-btn--discreto' }, 'Deshacer el último turno');
    const opciones = el('div', { class: 'sv-mapa-chat__opciones' });
    const consent = d.consentimiento || { vigente: true };
    const puede = permiteEditar() && consent.vigente && m.estado !== 'cerrado' && !d.turno_en_curso;
    const abierta = m.pregunta_abierta;
    if (puede && abierta && abierta.opciones) {
      abierta.opciones.forEach((txt, i) => opciones.appendChild(
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => responder({ opcion: i }, txt) } }, txt)));
    }
    enviar.addEventListener('click', () => {
      const t = caja.value.trim();
      if (t) responder({ texto: t }, t);
    });
    deshacer.addEventListener('click', async () => {
      await accion(async () => { await llamar('deshacer', {}); S.mensajes.push({ de: 'mapi', texto: 'Deshice el último turno.' }); });
    });
    for (const b of [caja, enviar]) b.disabled = !puede || S.ocupado;
    deshacer.hidden = !(permiteEditar() && d.puede_deshacer) || S.ocupado;
    const motivo = d.motor.motivo_no;
    return el('section', { class: 'sv-mapa-chat', 'aria-labelledby': 'sv-mapa-chat-t' },
      el('div', { class: 'sv-mapa-chat__cab' },
        window.Personajes.crear('mapi', 'mediano', { decorativo: true, pensando: S.ocupado }),
        el('h2', { id: 'sv-mapa-chat-t', class: 'sv-mapa__subtitulo' }, 'Conversación con ' + d.motor.nombre_agente)),
      !consent.vigente ? bloqueConsentimiento(consent) : null,
      motivo ? el('p', { class: 'sv-aviso sv-aviso--atencion' }, MOTIVOS_NO[motivo] || 'Por ahora no se puede conversar con el agente.') : null,
      d.bloqueo ? el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status' }, textoBloqueo(d.bloqueo)) : null,
      !d.puede_editar ? el('p', { class: 'sv-sub' }, 'Tu rol puede ver el mapa pero no modificarlo.') : null,
      m.estado === 'cerrado' ? el('p', { class: 'sv-sub' }, 'El mapa está cerrado. Reabrilo para seguir conversando.') : null,
      lista, opciones,
      el('div', { class: 'sv-mapa-chat__entrada' }, caja, el('div', { class: 'sv-mapa-chat__botones' }, enviar, deshacer)),
      bloqueCambios(),
      el('p', { class: 'sv-sub sv-mapa-consumo' }, 'Turnos de hoy: ' + ((d.turnos_uso && d.turnos_uso.hoy) || 0) + ' de ' + ((d.turnos_uso && d.turnos_uso.limite_dia) || '—')
        + ' · Gastado en este proyecto: ' + formatoUsd(d.motor.gastado_usd) + ' de ' + formatoUsd(d.motor.tope_usd)),
      el('p', { class: 'sv-sub' }, 'Costo estimado por respuesta: ' + formatoUsd(d.estimado_usd) + '. Turno ' + Math.min(m.turnos + 1, d.limites.turnos)
        + ' de ' + d.limites.turnos + ' de este mapa.'),
      el('p', { class: 'sv-sub' }, 'Mapi propone y ordena; lo que no dijiste vos queda marcado como «propuesto» hasta que lo confirmes.'));
  }

  // Mismo consentimiento que Gampi: se da una vez por proyecto y alcanza a todos los agentes. El servidor lo verifica en cada turno.
  function bloqueConsentimiento(consent) {
    const boton = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: abrirConsentimiento } }, 'Ver y dar el consentimiento');
    boton.disabled = !consent.puede_darlo;
    return el('div', { class: 'sv-aviso sv-aviso--atencion' },
      el('p', null, 'Para conversar con Mapi hace falta el consentimiento del proyecto para enviar lo que escribas al proveedor de IA. Podés editar el mapa a mano sin él.'),
      consent.puede_darlo ? boton : el('p', { class: 'sv-sub' }, 'Pedile a quien administra el proyecto que lo dé.'));
  }

  async function abrirConsentimiento() {
    let est;
    try { est = await api('/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/agentes/estado', { senal: ctx.senal }); } catch (e) { avisar(mensajeDeError(e), 'error'); return; }
    if (!vivo()) return;
    const c = est && est.consentimiento;
    if (!c) { avisar('No se pudo leer el texto del consentimiento.', 'error'); return; }
    abrirDialogo(ctx.vista, {
      titulo: 'Consentimiento para enviar datos al proveedor de IA',
      intro: c.texto || '',
      campos: [], textoOk: 'Doy el consentimiento',
      alEnviar: async () => {
        try {
          await api('/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/agentes/consentimiento', { metodo: 'POST', cuerpo: { version: c.version_actual }, senal: ctx.senal });
        } catch (e) { throw new Error(mensajeDeError(e)); }
        await recargar();
      }
    });
  }

  // «Cambios de este turno» y «Sugerencias de Mapi»: aparte de la conversacion, sin tapar la ultima pregunta.
  function bloqueCambios() {
    const d = S.datos, m = d.mapa;
    const cam = m.cambios && m.cambios.turno === m.turnos ? m.cambios : null;
    const sug = m.sugerencias || [];
    const hay = (cam && (cam.agregados.length || cam.items.length || (cam.reabiertos || []).length)) || sug.length;
    if (!hay) return null;
    const edita = permiteEditar() && !S.ocupado && m.estado !== 'cerrado';
    const boton = (texto, fn, clase) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--discreto'), disabled: !edita, on: { click: fn } }, texto);
    const partes = [];
    if (cam) {
      const filas = [];
      if (cam.agregados.length) filas.push(el('li', null, 'Pasos agregados: ' + cam.agregados.join(', ')));
      if ((cam.reabiertos || []).length) filas.push(el('li', null, 'Volvieron a borrador por una corrección: ' + cam.reabiertos.join(', ')));
      for (const it of cam.items) filas.push(el('li', null, el('span', null, textoCambio(it)),
        boton('Deshacer este cambio', () => accion(async () => { await llamar('deshacer_cambio', { cambio: it.id }); }))));
      if (filas.length) partes.push(el('div', null, el('h3', { class: 'sv-mapa__subtitulo' }, 'Cambios de este turno'), el('ul', { class: 'sv-mapa-cambios__lista' }, filas)));
    }
    if (sug.length) {
      partes.push(el('div', null, el('h3', { class: 'sv-mapa__subtitulo' }, 'Sugerencias de Mapi'),
        el('ul', { class: 'sv-mapa-cambios__lista' }, sug.map((x) => el('li', null, el('span', null, textoSugerencia(x)),
          boton('Aceptar', () => accion(async () => { await llamar('aceptar_sugerencia', { sugerencia: x.id }); }), 'sv-btn--secundario'),
          boton('Descartar', () => accion(async () => { await llamar('descartar_sugerencia', { sugerencia: x.id }); })))))));
    }
    return el('details', { class: 'sv-mapa-cambios', open: true }, el('summary', null, 'Cambios y sugerencias'), ...partes);
  }

  function burbuja(de, texto) {
    return el('li', { class: 'sv-mapa-burbuja sv-mapa-burbuja--' + de },
      el('span', { class: 'sv-mapa-burbuja__quien' }, de === 'mapi' ? S.datos.motor.nombre_agente : 'Vos'), el('p', null, texto));
  }

  async function accion(fn) {
    if (S.ocupado) return;
    S.ocupado = true;
    avisar('');
    dibujarTodo();
    try { await fn(); } catch (e) { avisar(e.message, 'error'); }
    S.ocupado = false;
    if (vivo()) dibujarTodo();
  }

  async function responder(parte, textoVisible) {
    await accion(async () => {
      S.mensajes.push({ de: 'persona', texto: textoVisible });
      let r;
      try {
        r = await llamar('turno', { turno_id: idDeTurno(), ...parte });
      } catch (e) { S.mensajes.pop(); throw e; }
      if (!r) return;
      S.vaciarCaja = true;
      S.enfocar = true;
      if (r.resumen_para_confirmar) S.mensajes.push({ de: 'mapi', texto: r.resumen_para_confirmar });
      if (r.pregunta) S.mensajes.push({ de: 'mapi', texto: r.pregunta.texto });
      else S.mensajes.push({ de: 'mapi', texto: 'Por ahora no tengo más preguntas. Revisá el mapa y confirmá los pasos.' });
      const n = Object.entries(r.descartadas || {}).filter(([k]) => k !== 'sugerencias_de_mas').reduce((a, [, b]) => a + b, 0);
      const aviso1 = avisoDeTurno(r);
      if (n || r.degradadas || aviso1) avisar((aviso1 ? aviso1 + ' ' : '') + (n ? n + ' cambio(s) propuestos por Mapi no se aplicaron por no cumplir las reglas. ' : '')
        + (r.degradadas ? r.degradadas + ' dato(s) quedaron como «propuestos» porque no se pudo comprobar de dónde salieron.' : ''), 'atencion');
      await refrescarMotor();
    });
  }

  // ── mapa ────────────────────────────────────────────────────────────────────────────────────────────────
  function panelMapa() {
    const d = S.datos;
    const pestanas = [['diagrama', 'Diagrama'], ['tabla', 'Tabla de 5 columnas'], ['huecos', 'Huecos (' + d.huecos.filter((h) => h.bloqueante).length + ')'], ['revisiones', 'Revisiones']];
    const barra = el('div', { class: 'sv-mapa__pestanas', role: 'tablist' }, pestanas.map(([k, t]) => el('button', {
      type: 'button', role: 'tab', class: 'sv-mapa__pestana', 'aria-selected': S.pestana === k ? 'true' : 'false',
      on: { click: () => { S.pestana = k; if (k === 'revisiones') S.revisiones = null; dibujarTodo(); } } }, t)));
    let vista;
    if (d.mapa.pasos.length === 0 && S.pestana !== 'revisiones') vista = el('div', { class: 'sv-mapa-vacio-estado' },
      window.Personajes.crear('mapi', 'grande', { decorativo: true }),
      el('p', { class: 'sv-sub' }, 'Todavía no hay pasos. Empezá contándole a ' + d.motor.nombre_agente + ' el proceso, o agregá un paso a mano.'));
    else if (S.pestana === 'diagrama') vista = el('div', { class: 'sv-mapa__diagrama' }, dibujar(d.mapa, (id) => { S.elegido = id; dibujarTodo(); }, '', S.tramo && S.tramo.vista ? S.tramo.vista.tramo.pasos : null),
      leyenda());
    else if (S.pestana === 'tabla') vista = tabla();
    else if (S.pestana === 'revisiones') vista = listaRevisiones();
    else vista = listaHuecos();
    return el('section', { class: 'sv-mapa-derecha', 'aria-labelledby': 'sv-mapa-der-t' },
      el('h2', { id: 'sv-mapa-der-t', class: 'sv-mapa__subtitulo' }, 'Mapa'),
      el('p', { class: 'sv-sub' }, resumenHuecos(d.huecos) + (d.mapa.estado === 'cerrado' ? ' · Mapa cerrado (revisión ' + d.rev + ')' : ' · Revisión ' + d.rev)),
      S.reabierto && d.mapa.estado !== 'cerrado' ? el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'status' },
        'Se reabrió el mapa al editarlo. Lo que no cambiaste sigue confirmado; volvé a cerrarlo cuando termines.') : null,
      bannerDeshacerTramo(), panelTramo(), barraAcciones(), barra, vista, detalle());
  }

  function leyenda() {
    return el('ul', { class: 'sv-mapa-leyenda' },
      el('li', null, el('span', { class: 'sv-mapa-leyenda__muestra sv-mapa-leyenda__muestra--dentro' }), 'En el sistema'),
      el('li', null, el('span', { class: 'sv-mapa-leyenda__muestra sv-mapa-leyenda__muestra--fuera' }), 'Fuera del sistema (papel, planilla, otro sistema)'),
      el('li', null, el('span', { class: 'sv-mapa-leyenda__muestra sv-mapa-leyenda__muestra--rombo' }), 'Decisión'),
      el('li', null, el('span', { class: 'sv-mapa-leyenda__muestra sv-mapa-leyenda__muestra--propuesto' }), 'Tiene algo propuesto sin confirmar'),
      el('li', null, el('span', { class: 'sv-mapa-leyenda__muestra sv-mapa-leyenda__muestra--confirmado' }), 'Paso confirmado'));
  }

  function enlaceDescarga(texto, ruta) {
    return el('a', { class: 'sv-btn sv-btn--discreto', href: base + '/' + ruta, download: '' }, texto);
  }

  function barraAcciones() {
    const d = S.datos, edita = permiteEditar() && !S.ocupado;
    const agregar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: !edita || cierraEdicion(),
      on: { click: () => conReapertura(() => dialogoPaso(null)) } }, 'Agregar paso');
    const cerrar = d.mapa.estado === 'cerrado'
      ? el('button', { type: 'button', class: 'sv-btn', disabled: !edita, on: { click: () => accion(async () => { await llamar('reabrir', {}); }) } }, 'Reabrir el mapa')
      : el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: !edita || d.huecos.some((h) => h.bloqueante),
        title: d.huecos.some((h) => h.bloqueante) ? 'Hay huecos que impiden cerrar' : null,
        on: { click: () => accion(async () => { await llamar('cerrar', {}); }) } }, 'Cerrar el mapa');
    const hayPasos = d.mapa.pasos.length > 0;
    const exportar = el('div', { class: 'sv-mapa__exportar', role: 'group', 'aria-label': 'Exportar' },
      el('span', { class: 'sv-mapa__exportar-titulo' }, 'Exportar'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: !hayPasos, on: { click: () => exportarDiagrama('svg') } }, 'Diagrama (SVG)'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: !hayPasos, on: { click: () => exportarDiagrama('png') } }, 'Diagrama (PNG)'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: !hayPasos, on: { click: () => window.print() } }, 'Imprimir / PDF'),
      enlaceDescarga('Tabla (CSV)', 'tabla.csv'), enlaceDescarga('Para agentes (CSV)', 'contrato.csv'),
      el('a', { class: 'sv-btn sv-btn--discreto', href: base + '/contrato', target: '_blank', rel: 'noopener' }, 'Para agentes (JSON)'));
    const tramoBtn = ctx.proceso && avanzada() && d.mapa.pasos.length > 1
      ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: !edita || !!S.tramo, on: { click: () => abrirTramo() } }, 'Elegir tramo') : null;
    return el('div', { class: 'sv-mapa__acciones' }, agregar, tramoBtn, cerrar, exportar);
  }

  function codigoProyecto() {
    const p = ctx.proyecto || {};
    return p.code || p.system_name || ctx.proyectoId;
  }

  // El SVG se arma aparte (con los estilos resueltos del documento) y se descarga tal como se ve en pantalla.
  async function exportarDiagrama(formato) {
    const sitio = el('div', { hidden: true });
    document.body.appendChild(sitio);
    try {
      const vivo = dibujar(S.datos.mapa, null, '-exp');
      sitio.appendChild(vivo);
      const titulo = 'Mapa del proceso · ' + codigoProyecto();
      const svg = svgAutocontenido(vivo, titulo);
      if (formato === 'svg') descargarSvg(svg, nombreArchivo(codigoProyecto(), 'mapa', 'svg'));
      else descargar(await svgAPng(svg), nombreArchivo(codigoProyecto(), 'mapa', 'png'));
    } catch (e) {
      avisar(e && e.message ? e.message : 'No se pudo exportar el diagrama.', 'error');
    } finally { sitio.remove(); }
  }

  // Vista de impresion (solo se ve al imprimir): encabezado, diagrama y tabla de pasos.
  function vistaImpresion() {
    const d = S.datos, p = ctx.proyecto || {};
    const cerrado = d.mapa.estado === 'cerrado';
    if (!d.mapa.pasos.length) return [];
    return [
      el('header', { class: 'sv-mapa-impresion__cab' },
        el('h1', null, 'Mapa del proceso'),
        el('p', null, [codigoProyecto(), p.name].filter(Boolean).join(' · ')),
        el('p', null, 'Fecha: ' + new Date().toISOString().slice(0, 10) + ' · Revisión ' + d.rev + ' · ' + (cerrado ? 'Mapa cerrado' : 'Mapa abierto')),
        cerrado ? null : el('p', { class: 'sv-mapa-impresion__borrador' }, 'Borrador')),
      el('div', { class: 'sv-mapa-impresion__diagrama' }, dibujar(d.mapa, null, '-imp')),
      tabla()];
  }

  function tabla() {
    const d = S.datos;
    const cab = ['Paso', 'Proceso', 'Quién', 'Dónde', 'Dato', 'Decisión', 'Estado'];
    const celda = (campo, texto) => el('td', null, texto || el('span', { class: 'sv-mapa-vacio' }, 'falta'),
      campo && campo.o ? el('div', { class: 'sv-mapa-origen sv-mapa-origen--' + tonoOrigen(campo.o) }, textoOrigen(campo.o)) : null);
    return el('div', { class: 'sv-mapa__tabla' }, el('table', { class: 'sv-tabla' },
      el('thead', null, el('tr', null, cab.map((c) => el('th', { scope: 'col' }, c)))),
      el('tbody', null, d.mapa.pasos.map((p) => el('tr', { class: S.elegido === p.id ? 'sv-tabla__destacada' : null },
        el('th', { scope: 'row' }, el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => { S.elegido = p.id; dibujarTodo(); } } }, p.id)),
        celda(p.proceso, p.proceso.v),
        celda(p.quien, p.quien.v),
        celda(p.donde, p.donde.v ? p.donde.v + (p.donde.fuera ? ' (fuera del sistema)' : '') : null),
        celda(p.dato, textoDato(p)),
        el('td', null, p.decision ? fraseSalidas(p) : el('span', { class: 'sv-sub' }, '—')),
        el('td', null, p.estado === 'confirmado' ? 'Confirmado' : 'Sin confirmar', p.fin ? ' · Final' : '', d.mapa.inicio === p.id ? ' · Inicio' : ''))))));
  }

  // Revisiones: cada guardado queda; «Volver a esta revisión» agrega una revisión nueva con ese contenido (no borra historia).
  function listaRevisiones() {
    if (!S.revisiones) {
      api(base + '/revisiones', { senal: ctx.senal }).then((r) => { S.revisiones = r.revisiones || []; if (vivo()) dibujarTodo(); })
        .catch((e) => { S.revisiones = []; avisar(mensajeDeError(e), 'error'); if (vivo()) dibujarTodo(); });
      return el('p', { class: 'sv-sub' }, 'Cargando revisiones…');
    }
    const edita = permiteEditar() && !S.ocupado;
    const nota = ctx.proceso ? el('p', { class: 'sv-sub' }, 'Los números de revisión se comparten con los demás procesos y pueden tener saltos.') : null;
    const TIPOS = { inicio: 'Inicio', turno: 'Turno con Mapi', edicion: 'Edición a mano', confirmacion: 'Confirmación', cierre: 'Cierre', reapertura: 'Reapertura',
      deshacer: 'Deshacer turno', restauracion: 'Volver a una revisión', cambio: 'Cambio deshecho', sugerencia: 'Sugerencia resuelta' };
    return el('div', null, nota, el('ul', { class: 'sv-mapa__huecos' }, S.revisiones.map((r) => el('li', { class: 'sv-mapa-hueco sv-mapa-hueco--aviso' },
      el('strong', null, 'Revisión ' + r.rev + ': '), (TIPOS[r.tipo] || r.tipo) + (r.turno ? ' (turno ' + r.turno + ')' : '') + ' · ' + new Date(r.creado_en * 1000).toISOString().slice(0, 16).replace('T', ' ') + ' UTC',
      r.rev === S.datos.rev ? el('span', { class: 'sv-sub' }, ' · es la vigente')
        : el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: !edita, on: { click: () => abrirDialogo(ctx.vista, {
          titulo: 'Volver a la revisión ' + r.rev, intro: 'Se crea una revisión nueva con el contenido de la ' + r.rev + '. No se borra nada del historial.',
          campos: [], textoOk: 'Volver a esta revisión',
          alEnviar: async () => { await llamar('restaurar', { desde: r.rev }); S.revisiones = null; dibujarTodo(); } }) } }, 'Volver a esta revisión')))));
  }

  function listaHuecos() {
    const hs = S.datos.huecos;
    if (!hs.length) return el('p', { class: 'sv-aviso sv-aviso--bien' }, 'No falta nada.');
    return el('ul', { class: 'sv-mapa__huecos' }, hs.map((h) => el('li', { class: 'sv-mapa-hueco sv-mapa-hueco--' + (h.bloqueante ? 'falta' : 'aviso') },
      el('strong', null, etiquetaHueco(h) + ': '), h.texto, h.paso ? el('button', { type: 'button', class: 'sv-btn sv-btn--discreto',
        on: { click: () => { S.elegido = h.paso; dibujarTodo(); } } }, 'Ver ' + h.paso) : null)));
  }

  // ── detalle de un paso ───────────────────────────────────────────────────────────────────────────────────
  function detalle() {
    const p = S.datos.mapa.pasos.find((x) => x.id === S.elegido);
    if (!p) return null;
    const edita = permiteEditar() && !S.ocupado && !cierraEdicion();
    const confirma = edita && S.datos.mapa.estado !== 'cerrado';         // confirmar y reabrir un paso siguen pidiendo un mapa abierto
    const filas = ['proceso', 'quien', 'donde', 'dato'].map((c) => el('div', { class: 'sv-mapa-detalle__fila' },
      el('dt', null, NOMBRE_CAMPO[c]), el('dd', null,
        el('div', null, (c === 'dato' ? textoDato(p) : c === 'donde' && p.donde.v ? p.donde.v + (p.donde.fuera ? ' (fuera del sistema)' : '') : p[c].v) || el('span', { class: 'sv-mapa-vacio' }, 'falta')),
        el('div', { class: 'sv-mapa-origen sv-mapa-origen--' + tonoOrigen(p[c].o) }, textoOrigen(p[c].o)))));
    filas.push(el('div', { class: 'sv-mapa-detalle__fila' }, el('dt', null, NOMBRE_CAMPO.decision),
      el('dd', null, p.decision ? fraseSalidas(p) : el('span', { class: 'sv-sub' }, 'En este paso no se decide nada'),
        p.decision ? el('div', { class: 'sv-mapa-origen sv-mapa-origen--' + tonoOrigen(p.decision.pregunta.o) }, textoOrigen(p.decision.pregunta.o)) : null)));
    const boton = (txt, fn, clase, soloAbierto) => el('button', { type: 'button', class: 'sv-btn ' + (clase || 'sv-btn--secundario'),
      disabled: !(soloAbierto ? confirma : edita), on: { click: () => (soloAbierto ? fn() : conReapertura(fn)) } }, txt);
    const ed = (ops) => accion(async () => { await llamar('editar', { operaciones: ops }); });
    const conf = (a) => accion(async () => { await llamar('confirmar', { paso: p.id, accion: a }); });
    const hayPropuestos = S.datos.huecos.some((h) => h.paso === p.id && h.tipo === 'propuesto_sin_confirmar');
    return el('section', { class: 'sv-mapa-detalle', 'aria-label': 'Paso ' + p.id },
      el('h3', { class: 'sv-mapa__subtitulo' }, 'Paso ' + p.id + (p.estado === 'confirmado' ? ' · confirmado por ' + (p.confirmado_por || 'una persona') : ' · sin confirmar')),
      el('dl', { class: 'sv-mapa-detalle__lista' }, filas),
      p.funciones.length ? el('p', { class: 'sv-sub' }, 'Funciones del manual vinculadas: ' + p.funciones.map((f) => f.id).join(', ')) : null,
      el('div', { class: 'sv-mapa__acciones' },
        boton('Editar', () => dialogoPaso(p)),
        boton(p.decision ? 'Editar la decisión' : 'Agregar una decisión', () => dialogoDecision(p)),
        hayPropuestos ? boton('Confirmar lo propuesto', () => conf('campos'), 'sv-btn--primario', true) : null,
        p.estado === 'confirmado' ? boton('Reabrir el paso', () => conf('reabrir'), null, true) : boton('Confirmar el paso', () => conf('paso'), hayPropuestos ? 'sv-btn--secundario' : 'sv-btn--primario', true),
        boton('Marcar como inicio', () => ed([{ op: 'marcar_inicio', paso: p.id }])),
        p.decision ? null : boton(p.fin ? 'Ya es un final' : 'Marcar como final', () => ed([{ op: 'marcar_fin', paso: p.id }])),
        S.tramo ? [boton('Usar como inicio del tramo', () => { S.tramo.desde = p.id; cambioTramo(); }, null, false),
          boton('Usar como fin del tramo', () => { S.tramo.hasta = p.id; cambioTramo(); }, null, false)] : null,
        avanzada() ? [boton('Conectar con…', () => dialogoOperacion(p, 'conectar')), boton('Desconectar de…', () => dialogoOperacion(p, 'desconectar')),
          boton('Unir con…', () => dialogoOperacion(p, 'unir')), boton('Mover (va después de…)', () => dialogoOperacion(p, 'mover'))] : null,
        boton('Quitar el paso', () => abrirDialogo(ctx.vista, { titulo: 'Quitar el paso ' + p.id, intro: 'Se quitan también sus conexiones con los otros pasos.',
          campos: [], textoOk: 'Quitar', peligro: true, alEnviar: async () => { await llamar('editar', { operaciones: [{ op: 'quitar_paso', paso: p.id }] }); S.elegido = null; dibujarTodo(); } }), 'sv-btn--peligro')));
  }

  // Conectar, desconectar, unir y mover: lista cerrada de candidatos y un texto que explica el efecto; el servidor decide.
  function dialogoOperacion(p, tipo) {
    const m = S.datos.mapa;
    const nombre = (id) => { const x = m.pasos.find((q) => q.id === id); return id + ' · ' + ((x && x.proceso.v) || '').slice(0, 40); };
    const salidas = m.conexiones.filter((c) => c.desde === p.id).map((c) => c.hasta);
    const cfg = {
      conectar: { titulo: 'Conectar el paso ' + p.id, etiqueta: 'Sigue con', ids: candidatosConectar(m, p.id), ok: 'Conectar',
        intro: 'El paso ' + p.id + ' pasa a seguir también con el paso que elijas. Queda marcado para volver a confirmarlo.',
        op: (d) => ({ op: 'conectar', paso: p.id, hasta: d }) },
      desconectar: { titulo: 'Desconectar el paso ' + p.id, etiqueta: 'Dejar de seguir con', ids: salidas, ok: 'Desconectar',
        intro: 'Se quita solo esa conexión; los dos pasos siguen en el mapa.', op: (d) => ({ op: 'desconectar', paso: p.id, hasta: d }) },
      unir: { titulo: 'Unir el paso ' + p.id + ' con otro', etiqueta: 'Unir con', ids: m.pasos.filter((x) => x.id !== p.id).map((x) => x.id), ok: 'Unir',
        intro: 'Los dos pasos pasan a ser uno solo (' + p.id + '): el otro desaparece y sus conexiones pasan a este.', confirmar: true,
        op: (d) => ({ op: 'unir_pasos', paso: p.id, paso_b: d }) },
      mover: { titulo: 'Mover el paso ' + p.id, etiqueta: 'Va después de', ids: candidatosMover(m, p.id), ok: 'Mover',
        intro: 'El paso ' + p.id + ' sale de donde está y va justo después del que elijas. Solo se mueven pasos en línea, sin ramas.',
        op: (d) => ({ op: 'mover_paso', paso: p.id, despues_de: d }) }
    }[tipo];
    if (!cfg.ids.length) { avisar('No hay con qué hacerlo desde este paso.', 'atencion'); return null; }
    const sel = el('select', { class: 'sv-campo' }, el('option', { value: '' }, 'Elegí un paso'), cfg.ids.map((id) => el('option', { value: id }, nombre(id))));
    const ack = cfg.confirmar ? el('input', { type: 'checkbox' }) : null;
    return abrirDialogo(ctx.vista, { titulo: cfg.titulo, intro: cfg.intro, textoOk: cfg.ok, primerCampo: sel, peligro: !!cfg.confirmar,
      campos: [campoEtiquetado(cfg.etiqueta, sel), ack ? el('label', { class: 'sv-etiqueta' }, ack, ' Entiendo que el otro paso desaparece') : null],
      validar: () => (!sel.value ? 'Elegí un paso.' : ack && !ack.checked ? 'Confirmá que entendés que el otro paso desaparece.' : null),
      alEnviar: async () => {
        const r = await llamar('editar', { operaciones: [cfg.op(sel.value)] });
        if (r && r.mapa && !r.mapa.pasos.some((x) => x.id === S.elegido)) S.elegido = null;
        dibujarTodo();
      } });
  }

  // ── quitar un tramo: elegir, ver la vista previa y aplicar (sin modelo, sin gasto) ───────────────────────────
  const claveEng = (e) => e.desde + '|' + (e.etiqueta === null || e.etiqueta === undefined ? '' : e.etiqueta);

  function abrirTramo() {
    S.tramo = { desde: '', hasta: '', incluye: true, vista: null, enganches: [], nuevoInicio: '', nuevoFin: '', error: '', cargando: false, confirmado: false, seq: 0 };
    S.deshacerTramo = null;
    dibujarTodo();
  }

  function cuerpoTramo() {
    const t = S.tramo;
    return { rev: S.datos.rev, desde: t.desde, hasta: t.hasta, incluye_extremos: t.incluye,
      enganches: t.enganches.filter((e) => e.hacia !== undefined).map((e) => ({ desde: e.desde, etiqueta: e.etiqueta === undefined ? null : e.etiqueta, hacia: e.hacia })),
      nuevo_inicio: t.nuevoInicio || null, nuevo_fin: t.nuevoFin || null };
  }

  // Cambio de extremos: se descartan las elecciones anteriores (ya no corresponden a este tramo) y se pide la vista previa.
  function cambioTramo(conservar) {
    const t = S.tramo;
    if (!conservar) { t.enganches = []; t.nuevoInicio = ''; t.nuevoFin = ''; t.confirmado = false; }
    pedirVista();
  }

  async function pedirVista() {
    const t = S.tramo;
    if (!t) return;
    t.vista = null; t.error = '';
    if (!t.desde || !t.hasta) { dibujarTodo(); return; }
    const mi = ++t.seq;
    t.cargando = true;
    dibujarTodo();
    try {
      const v = await api(base + '/tramo/vista_previa', { metodo: 'POST', cuerpo: cuerpoTramo(), senal: ctx.senal });
      if (!vivo() || S.tramo !== t || t.seq !== mi) return;
      t.vista = v;
      const previos = t.enganches;
      t.enganches = enganchesIniciales(v).map((e) => {
        const x = previos.find((y) => claveEng(y) === claveEng(e));
        return x && x.hacia !== undefined && (x.hacia === null || v.enganches.candidatos.includes(x.hacia)) ? x : e;
      });
    } catch (e) {
      if (!vivo() || S.tramo !== t || t.seq !== mi) return;
      t.error = mensajeDeErrorTramo(e);
      if (e.estado === 409 && e.datos && e.datos.reason === 'conflicto_rev') { try { await recargar(); } catch (_) { /* queda el aviso */ } }
    }
    t.cargando = false;
    dibujarTodo();
  }

  function selectDePasos(etiqueta, valor, vacio, ids, alCambiar) {
    const sel = el('select', { class: 'sv-campo', 'aria-label': etiqueta, on: { change: (ev) => alCambiar(ev.target.value) } }, el('option', { value: '' }, vacio),
      ids.map((id) => { const x = S.datos.mapa.pasos.find((q) => q.id === id); return el('option', { value: id, selected: id === valor }, id + ' · ' + ((x && x.proceso.v) || '').slice(0, 40)); }));
    return sel;
  }

  function panelTramo() {
    const t = S.tramo;
    if (!t) return null;
    const d = S.datos, v = t.vista, todos = d.mapa.pasos.map((p) => p.id);
    const hijos = [el('h3', { class: 'sv-mapa__subtitulo' }, v ? 'Quitar el tramo ' + etiquetaTramo(v) : 'Quitar un tramo del mapa'),
      el('p', { class: 'sv-sub' }, 'Elegí el primer y el último paso del tramo (también podés usar el detalle de un paso del diagrama). Los pasos quedan registrados como retirados y sus números no se vuelven a usar.'),
      el('div', { class: 'sv-mapa-tramo-fila' },
        campoEtiquetado('Primer paso del tramo', selectDePasos('Primer paso del tramo', t.desde, 'Elegí un paso', todos, (x) => { t.desde = x; cambioTramo(); })),
        campoEtiquetado('Último paso del tramo', selectDePasos('Último paso del tramo', t.hasta, 'Elegí un paso', todos, (x) => { t.hasta = x; cambioTramo(); }))),
      t.desde && t.hasta ? el('label', { class: 'sv-etiqueta' }, el('input', { type: 'checkbox', checked: t.incluye, 'aria-label': 'Incluir los pasos de los extremos',
        on: { change: (ev) => { t.incluye = ev.target.checked; cambioTramo(); } } }), ' Incluir también ' + t.desde + ' y ' + t.hasta + ' (si lo destildás, solo se quitan los pasos del medio)') : null];
    if (t.cargando) hijos.push(el('p', { class: 'sv-sub', role: 'status' }, 'Calculando la vista previa…'));
    if (t.error) hijos.push(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, t.error));
    let listo = false;
    if (v) {
      const grupos = new Map();
      for (const e of v.entradas) {
        const k = claveEng(e);
        (grupos.get(k) || grupos.set(k, []).get(k)).push(e);
      }
      if (v.reabre_mapa) hijos.push(el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El mapa está cerrado: quitar el tramo lo reabre. Lo que no cambie sigue confirmado.'));
      hijos.push(el('p', null, 'Se retiran ' + v.tramo.pasos.length + (v.tramo.pasos.length === 1 ? ' paso: ' : ' pasos: ') + v.tramo.pasos.join(', ') + '.'));
      if (v.entradas.length) {
        hijos.push(el('p', { class: 'sv-sub' }, 'Qué entraba al tramo y a dónde sigue ahora:'));
        const items = [];
        for (const e of t.enganches) {
          const et = e.etiqueta ? ' (salida «' + e.etiqueta + '»)' : '';
          const lleg = grupos.get(claveEng(e)) || [];
          const texto = lleg.map((x, i) => (i === 0 && x.hacia === v.tramo.pasos[0] ? e.desde + et + ' entra a ' + x.hacia : e.desde + et + ' también entra a ' + x.hacia)).join('; ');
          const sel = el('select', { class: 'sv-campo', 'aria-label': 'Enganche de ' + e.desde + et, on: { change: (ev) => {
            const val = ev.target.value;
            e.hacia = val === '' ? undefined : val === '__nada__' ? null : val;
            t.confirmado = false;
            pedirVista();
          } } },
          el('option', { value: '' }, 'Elegí a dónde sigue'),
          v.enganches.candidatos.map((id) => el('option', { value: id, selected: e.hacia === id }, 'Sigue con ' + id)),
          el('option', { value: '__nada__', selected: e.hacia === null }, 'Dejar sin destino (queda un hueco)'));
          items.push(el('li', null, texto + ' → ', sel));
        }
        hijos.push(el('ul', { 'aria-label': 'Entradas al tramo' }, items));
      }
      if (v.salidas.length) hijos.push(el('p', { class: 'sv-sub' }, 'Salidas del tramo que se quitan: ' + v.salidas.map((x) => x.desde + ' → ' + x.hacia + (x.etiqueta ? ' («' + x.etiqueta + '»)' : '')).join('; ') + '.'));
      if (v.requiere.inicio) hijos.push(el('div', { class: 'sv-mapa-tramo-fila' }, campoEtiquetado('El tramo incluye el inicio: nuevo paso de inicio',
        selectDePasos('Nuevo paso de inicio', t.nuevoInicio, 'Elegí un paso', v.requiere.candidatos_inicio, (x) => { t.nuevoInicio = x; pedirVista(); }))));
      if (v.requiere.fin) hijos.push(el('div', { class: 'sv-mapa-tramo-fila' }, v.requiere.candidatos_fin.length
        ? campoEtiquetado('El tramo incluye el último final: nuevo paso final', selectDePasos('Nuevo paso final', t.nuevoFin, 'Elegí un paso', v.requiere.candidatos_fin, (x) => { t.nuevoFin = x; pedirVista(); }))
        : el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El tramo incluye el último final y no hay otro paso que pueda serlo: agregá un paso final antes de quitarlo.')));
      const hs = v.despues.huecos.filter((h) => h.bloqueante);
      hijos.push(el('p', { class: 'sv-sub' }, 'Cómo quedaría: ' + v.despues.pasos + ' pasos y ' + hs.length + (hs.length === 1 ? ' hueco que impide cerrar.' : ' huecos que impiden cerrar.')));
      if (hs.length) hijos.push(el('ul', { 'aria-label': 'Huecos que quedarían' }, hs.slice(0, 12).map((h) => el('li', null, h.texto,
        v.despues.nuevos.includes(h.id) ? el('span', { class: 'sv-mapa-tramo-nuevo' }, ' (nuevo)') : null))));
      const lineas = lineasImpacto(v.impacto);
      hijos.push(el('ul', { 'aria-label': 'Impacto en documentos' }, lineas.map((l) => el('li', null, l))));
      const requiereAck = (v.impacto.documentos || []).some((x) => x.firmado === true || x.firmado === null || x.firmado === undefined);
      if (requiereAck) hijos.push(el('label', { class: 'sv-etiqueta' }, el('input', { type: 'checkbox', checked: t.confirmado, 'aria-label': 'Confirmo que el documento citado queda como está',
        on: { change: (ev) => { t.confirmado = ev.target.checked; dibujarTodo(); } } }), ' Entiendo que el documento firmado o sin verificar queda citando pasos que se quitan: el mapa no lo modifica.'));
      listo = eleccionCompleta(v, t.enganches, t.nuevoInicio || null, t.nuevoFin || null).ok && (!requiereAck || t.confirmado) && !t.error;
    }
    hijos.push(el('div', { class: 'sv-mapa__acciones' },
      el('button', { type: 'button', class: 'sv-btn sv-btn--peligro', disabled: !listo || S.ocupado || t.cargando || !permiteEditar(), on: { click: () => quitarTramo() } }, 'Quitar el tramo'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => { S.tramo = null; dibujarTodo(); } } }, 'Cancelar')));
    return el('section', { class: 'sv-mapa-tramo-panel', 'aria-label': 'Quitar un tramo' }, hijos);
  }

  function quitarTramo() {
    const t = S.tramo;
    if (!t || !t.vista) return;
    return accion(async () => {
      try {
        const r = await api(base + '/tramo/quitar', { metodo: 'POST', cuerpo: cuerpoTramo(), senal: ctx.senal });
        if (!vivo()) return;
        S.datos.rev = r.rev; S.datos.mapa = r.mapa; S.datos.huecos = r.huecos;
        if (r.reabierto) S.reabierto = true;
        S.deshacerTramo = r.rev;
        S.tramo = null;
        S.elegido = null;
        if (r.auditoria_pendiente) avisar('Se guardó, pero el registro de auditoría quedó pendiente. Avisale a quien administra el servidor.', 'atencion');
      } catch (e) {
        if (!vivo()) return;
        if (e.estado === 409 && e.datos && (e.datos.reason === 'conflicto_rev' || e.datos.reason === 'turno_en_curso')) { S.tramo = null; await recargar(); }
        throw new Error(mensajeDeErrorTramo(e));
      }
    });
  }

  function bannerDeshacerTramo() {
    if (S.deshacerTramo === null || S.deshacerTramo !== S.datos.rev) return null;       // solo mientras la revision vigente es la del tramo
    return el('div', { class: 'sv-mapa-deshacer-tramo', role: 'status' }, el('span', null, 'Se quitó un tramo del mapa.'),
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado || !permiteEditar(), on: { click: () => accion(async () => {
        try {
          const r = await api(base + '/deshacer_tramo', { metodo: 'POST', cuerpo: { rev: S.datos.rev }, senal: ctx.senal });
          if (!vivo()) return;
          S.datos.rev = r.rev; S.datos.mapa = r.mapa; S.datos.huecos = r.huecos;
          S.deshacerTramo = null;
          S.elegido = null;
        } catch (e) {
          if (!vivo()) return;
          S.deshacerTramo = null;
          if (e.estado === 409) { try { await recargar(); } catch (_) { /* queda el aviso */ } }
          throw new Error(mensajeDeErrorTramo(e));
        }
      }) } }, 'Deshacer este cambio de tramo'));
  }

  function selectPasos(excluir, vacio) {
    const s = el('select', { class: 'sv-campo' }, el('option', { value: '' }, vacio));
    for (const p of S.datos.mapa.pasos) if (p.id !== excluir) s.appendChild(el('option', { value: p.id }, p.id + ' · ' + (p.proceso.v || '').slice(0, 40)));
    return s;
  }

  function dialogoPaso(p) {
    const f = (v, max) => el('input', { class: 'sv-campo', type: 'text', maxlength: max || 200, value: v || '' });
    const proceso = f(p && p.proceso.v), quien = f(p && p.quien.v), donde = f(p && p.donde.v), dato = f(p && p.dato.v);
    const fuera = el('input', { type: 'checkbox' });
    fuera.checked = !!(p && p.donde.fuera);
    const accionDato = el('select', { class: 'sv-campo' }, el('option', { value: '' }, 'Sin aclarar'),
      [['entra', 'Entra'], ['crea', 'Se crea'], ['modifica', 'Se modifica'], ['sale', 'Sale']].map(([v, t]) => el('option', { value: v }, t)));
    accionDato.value = (p && p.dato.accion) || '';
    const despues = p ? null : selectPasos(null, 'Al principio / sin paso anterior');
    return abrirDialogo(ctx.vista, {
      titulo: p ? 'Editar el paso ' + p.id : 'Agregar un paso',
      intro: 'Lo que escribas acá queda como «cargado a mano». Quién es un rol o sector, nunca el nombre de una persona.',
      campos: [campoEtiquetado('Qué se hace', proceso), campoEtiquetado('Quién (rol o sector)', quien), campoEtiquetado('Dónde (sistema, módulo o pantalla)', donde),
        el('label', { class: 'sv-etiqueta' }, fuera, ' Se hace fuera del sistema (papel, planilla, otro sistema)'),
        campoEtiquetado('Dato (qué entra, se crea, se modifica o sale)', dato), campoEtiquetado('Qué pasa con el dato', accionDato),
        despues ? campoEtiquetado('Viene después de', despues) : null],
      textoOk: 'Guardar', primerCampo: proceso,
      validar: () => (proceso.value.trim() ? null : 'Escribí qué se hace en este paso.'),
      alEnviar: async () => {
        const ops = [];
        const val = (x) => x.value.trim();
        if (!p) {
          ops.push({ op: 'agregar_paso', paso: 'nuevo', valor: val(proceso), despues_de: despues.value || null });
          if (val(quien)) ops.push({ op: 'modificar_paso', paso: 'nuevo', campo: 'quien', valor: val(quien) });
          if (val(donde)) ops.push({ op: 'modificar_paso', paso: 'nuevo', campo: 'donde', valor: val(donde), fuera_sistema: fuera.checked });
          if (val(dato)) ops.push({ op: 'modificar_paso', paso: 'nuevo', campo: 'dato', valor: val(dato), accion_dato: accionDato.value || null });
        } else {
          if (val(proceso) !== (p.proceso.v || '')) ops.push({ op: 'modificar_paso', paso: p.id, campo: 'proceso', valor: val(proceso) });
          if (val(quien) && val(quien) !== (p.quien.v || '')) ops.push({ op: 'modificar_paso', paso: p.id, campo: 'quien', valor: val(quien) });
          if (val(donde) && (val(donde) !== (p.donde.v || '') || fuera.checked !== !!p.donde.fuera)) ops.push({ op: 'modificar_paso', paso: p.id, campo: 'donde', valor: val(donde), fuera_sistema: fuera.checked });
          if (val(dato) && (val(dato) !== (p.dato.v || '') || (accionDato.value || null) !== (p.dato.accion || null))) ops.push({ op: 'modificar_paso', paso: p.id, campo: 'dato', valor: val(dato), accion_dato: accionDato.value || null });
        }
        if (!ops.length) return;
        const r = await llamar('editar', { operaciones: ops });
        if (r && r.descartadas && Object.keys(r.descartadas).length) avisar('Algunos cambios no se aplicaron: revisá que quién sea un rol o sector.', 'atencion');
        dibujarTodo();
      }
    });
  }

  function dialogoDecision(p) {
    const pregunta = el('input', { class: 'sv-campo', type: 'text', maxlength: 200, value: p.decision ? p.decision.pregunta.v : '' });
    const filas = [];
    for (let i = 0; i < 4; i++) {
      const s0 = p.decision && p.decision.salidas[i];
      const et = el('input', { class: 'sv-campo', type: 'text', maxlength: 80, value: s0 ? s0.etiqueta : '' });
      const dest = selectPasos(p.id, 'Todavía no sé a qué paso lleva');
      if (s0 && s0.destino) dest.value = s0.destino;
      filas.push({ et, dest });
    }
    return abrirDialogo(ctx.vista, {
      titulo: 'Decisión del paso ' + p.id,
      intro: 'Escribí la pregunta y al menos dos salidas posibles (por ejemplo «Sí» y «No»), y a qué paso lleva cada una.',
      campos: [campoEtiquetado('Pregunta que se decide', pregunta),
        ...filas.map((f, i) => el('div', { class: 'sv-mapa-salida' }, campoEtiquetado('Salida ' + (i + 1), f.et), campoEtiquetado('Lleva al paso', f.dest)))],
      textoOk: 'Guardar la decisión', primerCampo: pregunta,
      validar: () => (!pregunta.value.trim() ? 'Escribí la pregunta.' : filas.filter((f) => f.et.value.trim()).length < 2 ? 'Hacen falta al menos dos salidas.' : null),
      alEnviar: async () => {
        const salidas = filas.filter((f) => f.et.value.trim()).map((f) => ({ etiqueta: f.et.value.trim(), destino: f.dest.value || null }));
        await llamar('editar', { operaciones: [{ op: 'marcar_decision', paso: p.id, valor: pregunta.value.trim(), salidas }] });
        dibujarTodo();
      }
    });
  }

  // ── armado ──────────────────────────────────────────────────────────────────────────────────────────────
  // Se vuelve a dibujar sin que la pagina salte: se conservan el scroll de la pagina y de cada area con scroll (tabla,
  // diagrama, conversacion), lo escrito en la caja de respuesta y el foco. La conversacion queda en su ultima pregunta.
  function dibujarTodo() {
    if (!vivo()) return;
    const area = ctx.vista.closest('main') || document.scrollingElement;
    const pos = { y: area ? area.scrollTop : 0, vy: window.scrollY };
    const viejos = [...cuerpo.querySelectorAll('.sv-mapa__diagrama, .sv-mapa__tabla, .sv-mapa-derecha')].map((n) => [n.className, n.scrollTop, n.scrollLeft]);
    const cajaVieja = cuerpo.querySelector('.sv-mapa-chat textarea');
    const teniaFoco = !!cajaVieja && document.activeElement === cajaVieja;
    if (cajaVieja && !cajaVieja.disabled) S.borrador = cajaVieja.value;
    if (S.vaciarCaja) { S.borrador = ''; S.vaciarCaja = false; }
    cuerpo.replaceChildren(panelChat(), panelMapa());
    const caja = cuerpo.querySelector('.sv-mapa-chat textarea');
    if (caja) {
      caja.value = S.borrador;
      if (S.enfocar || teniaFoco) {
        if (!caja.disabled) caja.focus({ preventScroll: true });
        S.enfocar = false;
      }
    }
    const lista = cuerpo.querySelector('.sv-mapa-chat__lista');
    if (lista) lista.scrollTop = lista.scrollHeight;       // dentro de su propio cuadro: no mueve la pagina
    const nuevos = [...cuerpo.querySelectorAll('.sv-mapa__diagrama, .sv-mapa__tabla, .sv-mapa-derecha')];
    nuevos.forEach((n, i) => { const v = viejos.find((x) => x[0] === n.className); if (v) { n.scrollTop = v[1]; n.scrollLeft = v[2]; } });
    if (area) area.scrollTop = pos.y;
    window.scrollTo(window.scrollX, pos.vy);
  }

  // La vista de impresion se arma recien al imprimir (tambien con Ctrl+P) y se vacia despues: no duplica el diagrama en pantalla.
  const antes = () => { if (S.datos && vivo()) impresion.replaceChildren(...vistaImpresion()); };
  const despues = () => impresion.replaceChildren();
  window.addEventListener('beforeprint', antes);
  window.addEventListener('afterprint', despues);
  const quitar = () => { window.removeEventListener('beforeprint', antes); window.removeEventListener('afterprint', despues); };
  if (ctx.senal) ctx.senal.addEventListener('abort', quitar, { once: true });

  try {
    S.datos = await api(baseLeer, { senal: ctx.senal });
  } catch (e) {
    if (!vivo()) return titulo;
    cuerpo.appendChild(el('p', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, mensajeDeError(e)));
    return titulo;
  }
  if (!vivo()) return titulo;
  recordarTramo();
  dibujarTodo();
  if (ctx.proceso) {
    // La lista de procesos activos alimenta el selector; si falla, la barra queda sin selector (no es critica).
    let lista = null;
    try { lista = await api('/api/projects/' + encodeURIComponent(ctx.proyectoId) + '/mapeador/procesos', { senal: ctx.senal }); } catch (_) { /* sin selector */ }
    if (vivo()) dibujarBarra(lista);
  }
  return titulo;
}
