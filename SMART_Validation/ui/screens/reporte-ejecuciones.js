// Pantalla Reporte de ejecuciones: la unica pantalla de proyecto del auditor; tambien la ven administrador y analista.
// SOLO LECTURA: consume GET /api/projects/{id}/execution-report y, a demanda, GET /api/projects/{id}/evidence/{cid}.
// Ningun control escribe nada. Todo dato del snapshot entra al DOM por textContent (nunca como marcado).
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { formatearFecha } from './proyectos.js';
import { resultadoLegible } from './resumen.js';

const MAX_PEDIDOS_IMAGEN = 4;
const SIN_EJECUTAR = 'Sin ejecutar';
const SIN_PROTOCOLO = '__sin_protocolo__';
const EN_CURSO = 'En curso';
const TONO = { 'Pasa': 'bien', 'No pasa': 'error', 'Pasa con observaciones': 'atencion', 'No aplica': 'neutro', 'Otro resultado': 'neutro', 'En curso': 'atencion', 'Sin ejecutar': 'neutro' };

const texto = (v) => (v === null || v === undefined ? '' : String(v));
const objetos = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === 'object' && !Array.isArray(x)) : []);

const pasosDe = (ejec) => (ejec ? objetos(ejec.pasos) : []);
const idsDe = (ejec) => (ejec && Array.isArray(ejec.evidence_ids) ? ejec.evidence_ids.filter((x) => typeof x === 'string') : []);

// Resultado visible de una prueba. REGLA: (1) si la ejecucion tiene estado propio, ese; (2) si no lo tiene pero hay
// pasos o evidencias registrados, "En curso" (solo cuenta lo registrado: el veredicto lo da la persona al finalizar
// la prueba, el reporte no lo inventa); (3) "Sin ejecutar" solo si no hay estado, ni pasos, ni evidencias.
export function resultadoDe(ejec) {
  const estado = ejec ? texto(ejec.status).trim() : '';
  if (estado !== '') return resultadoLegible(estado);
  return pasosDe(ejec).length || idsDe(ejec).length ? EN_CURSO : SIN_EJECUTAR;
}

// Si la tabla de ejecuciones no tiene el estado de una prueba pero el proyecto guardado (snapshot) la muestra FINALIZADA con un
// resultado, ese es el resultado a mostrar, marcado «según el proyecto guardado» (no «Sin ejecutar»). Devuelve el resultado
// legible o null si no corresponde el respaldo.
export function resultadoSegunProyecto(ejec, prueba) {
  if (ejec && texto(ejec.status).trim() !== '') return null;
  if (!prueba || prueba.finalized !== true || texto(prueba.resultado).trim() === '') return null;
  return resultadoLegible(prueba.resultado);
}
export const MARCA_SEGUN_PROYECTO = 'según el proyecto guardado';

// Texto de las condiciones de filtro aplicadas (para la hoja impresa). Sin filtros: «Sin filtros (todas las pruebas)».
export function describirFiltros(f, nombreProtocolo) {
  const partes = [];
  if (f.resultado) partes.push('Resultado: ' + f.resultado);
  if (f.protocolo) partes.push('Protocolo: ' + (nombreProtocolo || f.protocolo));
  if (texto(f.texto).trim()) partes.push('Búsqueda: «' + texto(f.texto).trim() + '»');
  if (f.soloObs) partes.push('Solo con observaciones');
  return partes.length ? partes.join(' · ') : 'Sin filtros (todas las pruebas)';
}

const plural = (n, uno, varios) => n + ' ' + (n === 1 ? uno : varios);

// Texto que acompana a "En curso": cuenta lo registrado, sin dar veredicto.
export function detalleEnCurso(ejec) {
  const pasos = pasosDe(ejec);
  if (!pasos.length) { const n = idsDe(ejec).length; return plural(n, 'evidencia cargada', 'evidencias cargadas'); }
  const por = (r) => pasos.filter((x) => resultadoLegible(x.resultado) === r && texto(x.resultado).trim() !== '').length;
  const pasan = por('Pasa'), noPasan = por('No pasa');
  const partes = [plural(pasos.length, 'paso', 'pasos'), plural(pasan, 'pasa', 'pasan')];
  if (noPasan) partes.push(plural(noPasan, 'no pasa', 'no pasan'));
  return partes.join(', ');
}

export function nombreEjecutor(ejec) {
  if (!ejec) return '—';
  return texto(ejec.executed_by_name).trim() || texto(ejec.executed_by).trim() || '—';
}

// Ordena el trabajo como lo organiza la clasica: protocolo > carpeta > prueba. Lo que no encaja va a "Sin protocolo" / "Sin carpeta".
export function armarEstructura(datos) {
  const protocolos = objetos(datos.protocolos);
  const carpetas = objetos(datos.carpetas);
  const pruebas = objetos(datos.pruebas);
  const ejecs = new Map();
  objetos(datos.ejecuciones).forEach((e) => ejecs.set(texto(e.test_id), e));
  const idsPrueba = new Set(pruebas.map((t) => texto(t.id)));

  const protoPorId = new Map();
  const estructura = protocolos.map((p) => {
    const nodo = { id: texto(p.id), codigo: texto(p.code), nombre: texto(p.name) || texto(p.code) || 'Protocolo sin nombre', carpetas: [] };
    protoPorId.set(nodo.id, nodo);
    return nodo;
  });
  const sinProtocolo = { id: SIN_PROTOCOLO, codigo: '', nombre: 'Sin protocolo', carpetas: [] };
  const carpetaPorId = new Map();
  carpetas.forEach((c) => {
    const nodo = { id: texto(c.id), nombre: texto(c.name) || 'Carpeta sin nombre', pruebas: [] };
    carpetaPorId.set(nodo.id, nodo);
    (protoPorId.get(texto(c.protocolId)) || sinProtocolo).carpetas.push(nodo);
  });
  const sinCarpeta = { id: '__sin_carpeta__', nombre: 'Sin carpeta', pruebas: [] };

  const agregar = (destino, t, huerfana) => {
    const ejec = ejecs.get(texto(t.id)) || null;
    const respaldo = resultadoSegunProyecto(ejec, t);
    const resultado = respaldo || resultadoDe(ejec);
    destino.pruebas.push({
      clave: texto(t.id), tcId: texto(t.tcId), nombre: texto(t.name) || texto(t.tcId) || texto(t.id), huerfana,
      ejec, resultado, segunProyecto: !!respaldo,
      // Finalizada: la fila de ejecucion manda; si no dice que lo esta pero el proyecto guardado si, se muestra con su marca.
      finalizada: (ejec && ejec.finalized === true) || t.finalized === true,
      finalizadaSegunProyecto: !(ejec && ejec.finalized === true) && t.finalized === true,
      conObservaciones: (ejec && texto(ejec.observations).trim() !== '') || pasosDe(ejec).some((x) => texto(x.observacion).trim() !== '') || resultado === 'Pasa con observaciones'
    });
  };
  pruebas.forEach((t) => agregar(carpetaPorId.get(texto(t.groupId)) || sinCarpeta, t, false));
  // Ejecuciones de pruebas que ya no estan en el protocolo: se muestran igual, no se pierden.
  ejecs.forEach((e, id) => { if (!idsPrueba.has(id)) agregar(sinCarpeta, { id, name: id }, true); });

  if (sinCarpeta.pruebas.length) sinProtocolo.carpetas.push(sinCarpeta);
  if (sinProtocolo.carpetas.some((c) => c.pruebas.length)) estructura.push(sinProtocolo);
  return estructura;
}

export function filtrarEstructura(estructura, f) {
  const q = texto(f.texto).trim().toLowerCase();
  const pasa = (t) => {
    if (f.resultado && t.resultado !== f.resultado) return false;
    if (f.soloObs && !t.conObservaciones) return false;
    if (q && !(t.tcId + ' ' + t.clave + ' ' + t.nombre).toLowerCase().includes(q)) return false;
    return true;
  };
  return estructura
    .filter((p) => !f.protocolo || p.id === f.protocolo)
    .map((p) => ({ ...p, carpetas: p.carpetas.map((c) => ({ ...c, pruebas: c.pruebas.filter(pasa) })).filter((c) => c.pruebas.length) }))
    .filter((p) => p.carpetas.length);
}

function contar(estructura) {
  const todas = [];
  estructura.forEach((p) => p.carpetas.forEach((c) => c.pruebas.forEach((t) => todas.push(t))));
  return todas;
}

function cifras(pares) {
  return el('dl', { class: 'sv-cifras' }, pares.map(([t, v]) => el('div', { class: 'sv-cifra' },
    el('dd', { class: 'sv-cifra__valor' }, String(v)), el('dt', { class: 'sv-cifra__rotulo' }, t))));
}

function crearCola(max) {
  let activos = 0;
  const espera = [];
  const siguiente = () => {
    while (activos < max && espera.length) {
      const tarea = espera.shift();
      activos++;
      tarea().finally(() => { activos--; siguiente(); });
    }
  };
  return (fn) => new Promise((resolver, rechazar) => { espera.push(() => fn().then(resolver, rechazar)); siguiente(); });
}

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderReporteEjecuciones(ctx) {
  const idProyecto = encodeURIComponent(ctx.proyectoId);
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Reporte de ejecuciones');
  const subtitulo = el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || '');
  const generado = el('span', { class: 'sv-rep-generado', hidden: true });
  const btnActualizar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Actualizar');
  const btnImprimir = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => imprimir() } }, 'Imprimir');
  const lineaImpresion = el('p', { class: 'sv-rep-impresion' });
  const cuerpo = el('div', { class: 'sv-rep' });
  const dialogo = crearDialogo();
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, subtitulo, generado),
      el('div', { class: 'sv-rep-acciones sv-pildoras' }, btnActualizar, btnImprimir)),
    lineaImpresion, cuerpo, dialogo.nodo);

  const cola = crearCola(MAX_PEDIDOS_IMAGEN);
  const imagenes = new Map(); // cid -> Promise<data URI>; solo se guardan los aciertos
  const abiertas = new Set(); // pruebas con la evidencia desplegada (sobrevive a los filtros)
  const pasosAbiertos = new Set(); // pruebas con la lista de pasos desplegada
  let numero = 0;

  function pedirImagen(cid) {
    if (imagenes.has(cid)) return imagenes.get(cid);
    const p = cola(() => api('/api/projects/' + idProyecto + '/evidence/' + encodeURIComponent(cid), { senal: ctx.senal }))
      .then((r) => {
        if (typeof r.data !== 'string' || !r.data.startsWith('data:image/')) throw new Error('El servidor no devolvió una imagen.');
        return r.data;
      });
    imagenes.set(cid, p);
    p.catch(() => imagenes.delete(cid));
    return p;
  }

  function miniatura(cid) {
    const li = el('li', { class: 'sv-rep-item' }, el('span', { class: 'sv-suave sv-chico' }, 'Cargando ' + cid + '…'));
    const falla = (detalle) => {
      vaciar(li);
      li.append(el('p', { class: 'sv-aviso sv-aviso--error sv-rep-falla' }, detalle));
    };
    pedirImagen(cid).then((data) => {
      if (!ctx.vigente()) return;
      const img = el('img', { alt: 'Evidencia ' + cid, src: data, class: 'sv-rep-img' });
      const boton = el('button', { type: 'button', class: 'sv-rep-miniatura', on: { click: () => dialogo.abrir(cid, data, boton) } }, img);
      img.addEventListener('error', () => falla('No se pudo mostrar la evidencia ' + cid + ': la imagen está dañada o no se puede leer.'));
      vaciar(li);
      li.append(boton, el('span', { class: 'sv-rep-pie sv-codigo' }, cid));
    }).catch((e) => {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
      falla('No se pudo cargar la evidencia ' + cid + '. ' + ((e && e.message) || ''));
    });
    return li;
  }

  // Fila desplegable con los pasos que la clasica registro: texto plano, sin claves internas.
  function filaPasos(t, pasos, id) {
    const items = pasos.map((x) => {
      const res = texto(x.resultado).trim() === '' ? '' : resultadoLegible(x.resultado);
      const cuando = texto(x.capturado_en).trim();
      const fecha = cuando ? (formatearFecha(cuando) === '—' ? cuando : formatearFecha(cuando)) : '';
      return el('li', { class: 'sv-rep-paso' },
        el('span', { class: 'sv-rep-paso__n sv-fuerte' }, 'Paso ' + texto(x.n)),
        el('span', { class: 'sv-rep-paso__desc' }, texto(x.descripcion) || '—'),
        res ? el('span', { class: 'sv-pildora sv-pildora--' + (TONO[res] || 'neutro') }, res) : el('span', { class: 'sv-suave sv-chico' }, 'Sin resultado'),
        fecha ? el('span', { class: 'sv-rep-paso__fecha sv-suave sv-chico sv-nowrap' }, fecha) : null,
        texto(x.observacion).trim() ? el('span', { class: 'sv-rep-paso__obs' }, el('span', { class: 'sv-suave' }, 'Observación: '), texto(x.observacion)) : null);
    });
    return el('tr', { class: 'sv-rep-detalle sv-rep-detalle--pasos', id },
      el('td', { colspan: 6 }, el('ol', { class: 'sv-rep-pasos', 'aria-label': 'Pasos de ' + (t.tcId || t.nombre) }, items)));
  }

  function filaPrueba(t, cuerpoTabla, indice) {
    const ejec = t.ejec;
    const ids = idsDe(ejec);
    const pasos = pasosDe(ejec);
    const idDetalle = 'sv-rep-det-' + numero + '-' + indice;
    const detalle = el('tr', { class: 'sv-rep-detalle', id: idDetalle, hidden: !abiertas.has(t.clave) },
      el('td', { colspan: 6 }, el('ul', { class: 'sv-rep-miniaturas', 'aria-label': 'Evidencias de ' + (t.tcId || t.nombre) })));
    let cargada = false;
    const llenar = () => {
      if (cargada) return;
      cargada = true;
      detalle.querySelector('ul').append(...ids.map(miniatura));
    };
    const detallePasos = pasos.length ? filaPasos(t, pasos, 'sv-rep-pasos-' + numero + '-' + indice) : null;
    const botonPasos = pasos.length ? el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-expanded': pasosAbiertos.has(t.clave) ? 'true' : 'false', 'aria-controls': detallePasos.id }, 'Ver pasos (' + pasos.length + ')') : null;
    if (botonPasos) {
      detallePasos.hidden = !pasosAbiertos.has(t.clave);
      botonPasos.addEventListener('click', () => {
        const abrir = detallePasos.hidden;
        detallePasos.hidden = !abrir;
        botonPasos.setAttribute('aria-expanded', abrir ? 'true' : 'false');
        if (abrir) pasosAbiertos.add(t.clave); else pasosAbiertos.delete(t.clave);
      });
    }
    let celdaEvidencia;
    if (ids.length) {
      const boton = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-expanded': abiertas.has(t.clave) ? 'true' : 'false', 'aria-controls': idDetalle }, 'Ver evidencia (' + ids.length + ')');
      boton.addEventListener('click', () => {
        const abrir = detalle.hidden;
        detalle.hidden = !abrir;
        boton.setAttribute('aria-expanded', abrir ? 'true' : 'false');
        if (abrir) { abiertas.add(t.clave); llenar(); } else abiertas.delete(t.clave);
      });
      celdaEvidencia = boton;
      if (abiertas.has(t.clave)) llenar();
    } else celdaEvidencia = pasos.length ? null : el('span', { class: 'sv-suave' }, 'Sin evidencias');

    const notas = ejec ? texto(ejec.notes).trim() : '';
    const obs = ejec ? texto(ejec.observations).trim() : '';
    const quien = nombreEjecutor(ejec);
    const principal = el('tr', { class: 'sv-rep-fila' },
      el('th', { scope: 'row', class: 'sv-rep-prueba' },
        t.tcId ? el('span', { class: 'sv-codigo sv-fuerte' }, t.tcId) : null,
        el('span', { class: 'sv-rep-nombre' }, t.nombre),
        t.huerfana ? el('span', { class: 'sv-suave sv-chico' }, 'Ya no figura en el protocolo') : null),
      el('td', null,
        el('span', { class: 'sv-pildora sv-pildora--' + (TONO[t.resultado] || 'neutro') }, t.resultado),
        t.segunProyecto ? el('span', { class: 'sv-suave sv-chico sv-rep-final' }, '(' + MARCA_SEGUN_PROYECTO + ')') : null,
        t.resultado === EN_CURSO ? el('span', { class: 'sv-suave sv-chico sv-rep-final' }, detalleEnCurso(ejec)) : null,
        el('span', { class: 'sv-suave sv-chico sv-rep-final' }, 'Finalizada: ' + (t.finalizada ? 'Sí' : 'No') + (t.finalizadaSegunProyecto ? ' (' + MARCA_SEGUN_PROYECTO + ')' : ''))),
      el('td', null, quien),
      el('td', { class: 'sv-nowrap' }, ejec ? formatearFecha(ejec.executed_at) : '—'),
      el('td', { class: 'sv-rep-notas' },
        notas ? el('p', null, el('span', { class: 'sv-suave' }, 'Notas: '), notas) : null,
        obs ? el('p', null, el('span', { class: 'sv-suave' }, 'Observaciones: '), obs) : null,
        !notas && !obs ? el('span', { class: 'sv-suave' }, '—') : null),
      el('td', { class: 'sv-rep-evid' }, celdaEvidencia, botonPasos));
    cuerpoTabla.append(principal, detalle);
    if (detallePasos) cuerpoTabla.append(detallePasos);
  }

  function seccion(p, inicio) {
    let n = inicio;
    return el('section', { class: 'sv-rep-protocolo' },
      el('h2', { class: 'sv-panel__titulo' }, p.codigo ? p.codigo + ' · ' + p.nombre : p.nombre),
      p.carpetas.map((c) => {
        const cuerpoTabla = el('tbody');
        c.pruebas.forEach((t) => filaPrueba(t, cuerpoTabla, n++));
        return el('div', { class: 'sv-rep-carpeta' },
          el('h3', { class: 'sv-subtitulo' }, c.nombre, el('span', { class: 'sv-suave sv-chico' }, ' · ' + c.pruebas.length + (c.pruebas.length === 1 ? ' prueba' : ' pruebas'))),
          el('div', { class: 'sv-tabla-caja' }, el('table', { class: 'sv-tabla sv-tabla--reporte' },
            el('thead', null, el('tr', null, ['Prueba', 'Resultado', 'Ejecutó', 'Fecha', 'Notas y observaciones', 'Evidencia'].map((h) => el('th', { scope: 'col' }, h)))),
            cuerpoTabla)));
      }));
  }

  function mostrar(datos) {
    numero++;
    const estructura = armarEstructura(datos);
    const todas = contar(estructura);
    const por = {};
    todas.forEach((t) => { por[t.resultado] = (por[t.resultado] || 0) + 1; });
    const ejecutadas = todas.filter((t) => t.resultado !== SIN_EJECUTAR && t.resultado !== EN_CURSO).length;
    const pares = [['Pruebas totales', todas.length], ['Ejecutadas', ejecutadas], ['Finalizadas', todas.filter((t) => t.finalizada).length],
      ['Pasa', por['Pasa'] || 0], ['No pasa', por['No pasa'] || 0], ['Pasa con observaciones', por['Pasa con observaciones'] || 0]];
    if (por['No aplica']) pares.push(['No aplica', por['No aplica']]);
    if (por['Otro resultado']) pares.push(['Otro resultado', por['Otro resultado']]);
    pares.push([EN_CURSO, por[EN_CURSO] || 0], ['Sin ejecutar', por[SIN_EJECUTAR] || 0]);

    const f = { texto: '', resultado: '', protocolo: '', soloObs: false };
    const contador = el('p', { class: 'sv-rep-contador sv-fuerte', role: 'status' });
    const lista = el('div', { class: 'sv-rep-lista' });
    const pintar = () => {
      const visibles = filtrarEstructura(estructura, f);
      filtrosVigentes = f;
      const pr = estructura.find((x) => x.id === f.protocolo);
      nombreProtocoloVigente = pr ? (pr.codigo ? pr.codigo + ' · ' + pr.nombre : pr.nombre) : '';
      actualizarLineaImpresion();
      numero++;
      vaciar(lista);
      const n = contar(visibles).length;
      contador.textContent = 'Mostrando ' + n + ' de ' + todas.length + (todas.length === 1 ? ' prueba' : ' pruebas');
      if (!n) { lista.append(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Ninguna prueba coincide con los filtros.'))); return; }
      let inicio = 0;
      visibles.forEach((p) => { lista.append(seccion(p, inicio)); inicio += contar([p]).length; });
    };

    const opcionesRes = ['Pasa', 'No pasa', 'Pasa con observaciones', 'No aplica', 'Otro resultado', EN_CURSO, SIN_EJECUTAR].filter((r) => por[r]);
    const selRes = el('select', { class: 'sv-select sv-select--filtro', id: 'sv-rep-f-res', 'aria-label': 'Resultado', on: { change: (e) => { f.resultado = e.target.value; pintar(); } } },
      el('option', { value: '' }, 'Todos'), opcionesRes.map((r) => el('option', { value: r }, r)));
    const selProto = el('select', { class: 'sv-select sv-select--filtro', id: 'sv-rep-f-proto', 'aria-label': 'Protocolo', on: { change: (e) => { f.protocolo = e.target.value; pintar(); } } },
      el('option', { value: '' }, 'Todos'), estructura.map((p) => el('option', { value: p.id }, p.codigo ? p.codigo + ' · ' + p.nombre : p.nombre)));
    const buscar = el('input', { type: 'search', class: 'sv-campo sv-campo--busqueda', id: 'sv-rep-f-q', 'aria-label': 'Buscar', autocomplete: 'off', placeholder: 'Identificador o nombre', on: { input: (e) => { f.texto = e.target.value; pintar(); } } });
    const soloObs = el('input', { type: 'checkbox', id: 'sv-rep-f-obs', 'aria-label': 'Solo con observaciones', on: { change: (e) => { f.soloObs = e.target.checked; pintar(); } } });

    vaciar(cuerpo);
    cuerpo.append(
      el('section', { class: 'sv-panel sv-rep-resumen', 'aria-label': 'Resumen en números' }, cifras(pares)),
      el('div', { class: 'sv-filtros sv-rep-filtros' },
        el('label', { class: 'sv-etiqueta', for: 'sv-rep-f-res' }, 'Resultado', selRes),
        el('label', { class: 'sv-etiqueta', for: 'sv-rep-f-proto' }, 'Protocolo', selProto),
        el('label', { class: 'sv-etiqueta', for: 'sv-rep-f-q' }, 'Buscar', buscar),
        el('label', { class: 'sv-rep-check', for: 'sv-rep-f-obs' }, soloObs, 'Solo con observaciones')),
      contador, lista);
    pintar();
  }

  // Impresión: la hoja sale con TODO desplegado (pasos y evidencias) y una línea con los filtros aplicados y la fecha de
  // emisión. Se arma antes de imprimir (botón o Ctrl+P) y se deshace al terminar.
  let filtrosVigentes = null, nombreProtocoloVigente = '', desplegadosParaImprimir = [];
  function actualizarLineaImpresion() {
    lineaImpresion.textContent = 'Emitido el ' + formatearFecha(Date.now() / 1000) + ' · ' + (filtrosVigentes ? describirFiltros(filtrosVigentes, nombreProtocoloVigente) : 'Sin filtros (todas las pruebas)');
  }
  function desplegarTodo() {
    if (desplegadosParaImprimir.length) return;
    cuerpo.querySelectorAll('button[aria-expanded="false"]').forEach((b) => { desplegadosParaImprimir.push(b); b.click(); });
    actualizarLineaImpresion();
  }
  function replegar() {
    desplegadosParaImprimir.forEach((b) => { if (b.isConnected && b.getAttribute('aria-expanded') === 'true') b.click(); });
    desplegadosParaImprimir = [];
  }
  async function imprimir() {
    desplegarTodo();
    // las imágenes se piden a demanda: se espera (con tope) a que las desplegadas terminen de cargar
    const pendientes = [...cuerpo.querySelectorAll('.sv-rep-item')].filter((li) => !li.querySelector('img') && !li.querySelector('.sv-rep-falla'));
    if (pendientes.length) {
      const t0 = Date.now();
      while (Date.now() - t0 < 15000 && [...cuerpo.querySelectorAll('.sv-rep-item')].some((li) => !li.querySelector('img') && !li.querySelector('.sv-rep-falla'))) await new Promise((r) => setTimeout(r, 150));
    }
    window.print();
  }
  const antesDeImprimir = () => desplegarTodo();
  window.addEventListener('beforeprint', antesDeImprimir);
  window.addEventListener('afterprint', replegar);
  if (ctx.senal && ctx.senal.addEventListener) ctx.senal.addEventListener('abort', () => { window.removeEventListener('beforeprint', antesDeImprimir); window.removeEventListener('afterprint', replegar); });

  async function cargar() {
    const mio = ++numero;
    generado.hidden = true;
    vaciar(cuerpo);
    cuerpo.append(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando el reporte…'));
    let datos;
    try {
      datos = await api('/api/projects/' + idProyecto + '/execution-report', { senal: ctx.senal });
    } catch (e) {
      if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted) || mio !== numero) return;
      vaciar(cuerpo);
      const sinReintento = e && (e.estado === 403 || e.estado === 404);
      cuerpo.append(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar el reporte. ' + ((e && e.message) || '') + ' ',
        sinReintento ? null : el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Reintentar')));
      return;
    }
    if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted) || mio !== numero) return;
    const p = datos.project || {};
    subtitulo.textContent = (p.name || (ctx.proyecto && ctx.proyecto.name) || '') + (p.code ? ' · ' + p.code : '');
    generado.textContent = 'Generado el ' + formatearFecha(datos.generado);
    generado.hidden = false;
    if (!objetos(datos.ejecuciones).length) {
      vaciar(cuerpo);
      cuerpo.append(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Todavía no hay ejecuciones registradas en este proyecto.')));
      return;
    }
    mostrar(datos);
  }

  await cargar();
  return titulo;
}

// Diálogo para ver una evidencia en grande. Escape lo cierra (nativo) y el foco vuelve a la miniatura.
function crearDialogo() {
  const grande = el('img', { class: 'sv-rep-grande', alt: '' });
  const tit = el('h2', { class: 'sv-dialogo__titulo', id: 'sv-rep-dlg-titulo' }, '');
  const falla = el('p', { class: 'sv-aviso sv-aviso--error', hidden: true }, '');
  let origen = null;
  const nodo = el('dialog', { class: 'sv-dialogo sv-dialogo--ancho sv-rep-dialogo', 'aria-labelledby': 'sv-rep-dlg-titulo' },
    tit, grande, falla,
    el('div', { class: 'sv-dialogo__acciones' },
      el('button', { type: 'button', class: 'sv-btn sv-btn--primario', on: { click: () => nodo.close() } }, 'Cerrar')));
  nodo.addEventListener('close', () => { if (origen && origen.isConnected) origen.focus(); origen = null; });
  grande.addEventListener('error', () => { falla.hidden = false; falla.textContent = 'No se pudo mostrar la imagen.'; });
  return {
    nodo,
    abrir(cid, data, desde) {
      origen = desde;
      tit.textContent = 'Evidencia ' + cid;
      falla.hidden = true;
      grande.alt = 'Evidencia ' + cid;
      grande.src = data;
      nodo.showModal();
    }
  };
}
