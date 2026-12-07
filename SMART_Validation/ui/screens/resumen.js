// Pantalla Resumen del proyecto: un vistazo de solo lectura (documentos, ejecucion, firmas, ultima actividad).
// Cada tarjeta dice con claridad cuando un dato no esta disponible; nada se inventa.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import { ORDEN_CICLO } from '../orden-documentos.js';
import { buildHash } from '../router.js';
import { formatearFecha } from './proyectos.js';
import { nombreTipo, estadoDeTipo, contarPorEstado, codigoDe, sinPersonal } from '../documentos-datos.js';

const ULTIMOS = 5;

// Resultado de una prueba segun lo que guarda la clasica (PASA / NO PASA / PASA CON OBSERVACIONES / NA).
export function resultadoLegible(estado) {
  const e = String(estado == null ? '' : estado).toUpperCase().trim();
  if (e === 'PASS' || e === 'PASA') return 'Pasa';
  if (e === 'FAIL' || e === 'NO PASA' || e === 'NOK') return 'No pasa';
  if (e === 'OBS' || e === 'PASS_OBS' || e === 'PASA CON OBSERVACIONES') return 'Pasa con observaciones';
  if (e === 'NA' || e === 'N/A' || e === 'NO APLICA') return 'No aplica';
  return 'Otro resultado';
}

function tarjeta(titulo, idTitulo, ...hijos) {
  return el('section', { class: 'sv-panel sv-tarjeta', 'aria-labelledby': idTitulo },
    el('h2', { class: 'sv-panel__titulo', id: idTitulo }, titulo), hijos);
}

function cifras(pares) {
  return el('dl', { class: 'sv-cifras' }, pares.map(([t, v]) => el('div', { class: 'sv-cifra' },
    el('dd', { class: 'sv-cifra__valor' }, String(v)), el('dt', { class: 'sv-cifra__rotulo' }, t))));
}

function sinDato(texto) {
  return el('p', { class: 'sv-suave sv-sin-dato' }, texto);
}

// ctx: { vista, proyectoId, proyecto, usuario, vigente, senal }
export async function renderResumen(ctx) {
  const id = encodeURIComponent(ctx.proyectoId);
  const hash = (seccion) => buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion });
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Resumen');
  const actualizar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Actualizar');
  const cuerpo = el('div', { class: 'sv-resumen' });
  vaciar(ctx.vista);
  ctx.vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, el('span', { class: 'sv-sub' }, (ctx.proyecto && ctx.proyecto.name) || '')),
      actualizar),
    cuerpo);

  function tarjetaDocumentos(docs, firma) {
    const tiposConDoc = ORDEN_CICLO.filter((t) => docs.some((d) => String(d.doc_type || '').toUpperCase() === t)).length;
    const delCiclo = docs.filter((d) => ORDEN_CICLO.includes(String(d.doc_type || '').toUpperCase()));
    const c = contarPorEstado(delCiclo, firma);
    const cuentas = [['Borrador', c.borrador], ['En revisión', c.revision], ['En aprobación', c.aprobacion], ['Aprobado', c.aprobado]];
    if (c['sin-dato']) cuentas.push(['Sin dato de Firmas', c['sin-dato']]);
    return tarjeta('Documentos del ciclo', 'sv-res-doc',
      el('p', { class: 'sv-fuerte sv-cabecera-tarjeta' }, tiposConDoc + ' de ' + ORDEN_CICLO.length + ' tipos del ciclo con documento'),
      el('progress', { class: 'sv-progreso', max: ORDEN_CICLO.length, value: tiposConDoc, 'aria-label': 'Tipos del ciclo con documento' }),
      firma
        ? cifras(cuentas)
        : [sinDato('Sin dato de Firmas: no se puede decir cuántos documentos están en revisión o aprobados.'), cifras([['Documentos del ciclo', delCiclo.length]])],
      el('ul', { class: 'sv-tipos-lista' }, ORDEN_CICLO.map((t) => {
        const e = estadoDeTipo(docs, t, firma);
        return el('li', { class: 'sv-tipo-item sv-tipo-item--estado' },
          el('span', { class: 'sv-codigo sv-fuerte' }, t),
          el('span', { class: 'sv-pildora sv-pildora--' + e.tono }, e.texto));
      })),
      el('a', { class: 'sv-btn sv-btn--secundario', href: hash('documentos') }, 'Ver documentos'));
  }

  function tarjetaEjecucion(res) {
    let contenido;
    if (res.error) {
      contenido = sinDato('No se pudo cargar la ejecución. ' + res.error);
    } else {
      const ejecutadas = res.filas.filter((f) => String(f.status || '').trim() !== '');
      if (!ejecutadas.length) contenido = sinDato('Todavía no hay pruebas ejecutadas en este proyecto.');
      else {
        const por = {};
        ejecutadas.forEach((f) => { const k = resultadoLegible(f.status); por[k] = (por[k] || 0) + 1; });
        const fin = ejecutadas.filter((f) => f.finalized === 1 || f.finalized === true).length;
        contenido = [
          cifras([['Pruebas ejecutadas', ejecutadas.length], ['Finalizadas', fin]]),
          el('ul', { class: 'sv-tipos-lista' }, Object.entries(por).map(([k, n]) => el('li', { class: 'sv-tipo-item' }, k + ': ', el('span', { class: 'sv-fuerte' }, String(n)))))
        ];
      }
    }
    return tarjeta('Ejecución', 'sv-res-eje', contenido, el('a', { class: 'sv-btn sv-btn--secundario', href: hash('ejecucion') }, 'Ir a Ejecución'));
  }

  function tarjetaFirmas(docs, firma) {
    if (!firma) return tarjeta('Firmas', 'sv-res-fir', el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, 'Sin conexión con la Suite de Firmas'),
      sinDato('No se puede saber qué documentos esperan firma ni cuáles están aprobados.'));
    const c = contarPorEstado(docs, firma);
    const esperan = c.revision + c.aprobacion;
    return tarjeta('Firmas', 'sv-res-fir',
      cifras([['Esperando firma', esperan], ['Aprobados', c.aprobado]]),
      c['sin-dato'] ? sinDato(c['sin-dato'] + (c['sin-dato'] === 1 ? ' documento sin dato de Firmas (hay varios del mismo tipo).' : ' documentos sin dato de Firmas (hay varios del mismo tipo).')) : null,
      el('a', { class: 'sv-btn sv-btn--secundario', href: hash('documentos') }, 'Ver documentos'));
  }

  function tarjetaActividad(docs) {
    const recientes = docs.filter((d) => Number(d.updated_at) > 0).sort((a, b) => Number(b.updated_at) - Number(a.updated_at)).slice(0, ULTIMOS);
    return tarjeta('Última actividad', 'sv-res-act', recientes.length
      ? el('ul', { class: 'sv-actividad' }, recientes.map((d) => el('li', { class: 'sv-actividad__item' },
        el('span', { class: 'sv-codigo sv-fuerte' }, codigoDe(d)),
        el('span', { class: 'sv-suave' }, (nombreTipo(d.doc_type) ? nombreTipo(d.doc_type) + ' · ' : '') + 'rev ' + (d.rev == null ? '—' : d.rev)),
        el('span', { class: 'sv-suave sv-nowrap' }, formatearFecha(d.updated_at) + (d.updated_by ? ' · ' + d.updated_by : '')))))
      : sinDato('Todavía no hay cambios de documentos registrados.'));
  }

  async function cargar() {
    vaciar(cuerpo);
    cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando el resumen…'));
    // Los dos pedidos van en paralelo y fallan por separado: si Ejecucion no responde, igual se ven los documentos.
    const [rd, re] = await Promise.allSettled([
      api('/api/projects/' + id + '/documents', { senal: ctx.senal }),
      api('/api/projects/' + id + '/executions', { senal: ctx.senal })
    ]);
    if (!ctx.vigente() || (ctx.senal && ctx.senal.aborted)) return;
    vaciar(cuerpo);
    const ejecucion = re.status === 'fulfilled'
      ? { filas: Array.isArray(re.value.executions) ? re.value.executions : [] }
      : { error: (re.reason && re.reason.message) || '' };
    if (rd.status !== 'fulfilled') {
      cuerpo.append(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudo cargar el resumen. ' + ((rd.reason && rd.reason.message) || '') + ' ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar() } }, 'Reintentar')));
      return;
    }
    const docs = sinPersonal(rd.value.documents);   // el personal es un registro derivado: no cuenta
    const firma = rd.value.firma_disponible === true;
    if (!docs.length && !ejecucion.error && !ejecucion.filas.length) {
      cuerpo.append(el('div', { class: 'sv-vacio' },
        el('p', { class: 'sv-vacio__titulo' }, 'Este proyecto todavía no tiene documentos ni pruebas ejecutadas'),
        el('a', { class: 'sv-btn sv-btn--secundario', href: hash('documentos') }, 'Ir a Documentos')));
      return;
    }
    cuerpo.append(el('div', { class: 'sv-tarjetas' },
      tarjetaDocumentos(docs, firma), tarjetaEjecucion(ejecucion), tarjetaFirmas(docs, firma), tarjetaActividad(docs)));
  }

  await cargar();
  return titulo;
}
