// Documento que se arma por código desde la ficha del sistema (hoy el IRA), dentro de «Redactar documentos»: qué falta, qué se va a armar,
// confirmar el reemplazo de un borrador y la salida de cada inconsistencia. El estado sale del documento y de la ficha: no hay trabajo en cola.
// Todo dato del servidor entra como nodo de texto. El motivo escrito por la persona vive solo en la memoria de la página.
// Al servidor le va la huella de lo que se vio, la revisión y las decisiones: el documento lo arma él.
import { el } from '../dom.js';
import { api } from '../api.js';
import { abrirDialogo } from '../dialogo.js';
import { buildHash } from '../router.js';
import {
  ROTULO_DOC, NOMBRE_DOC, MOTIVO_IRA_MAX, estadoDeDocumento, faltantesIra, conteosIra, vistaArmado, cuerpoDeArmar, hallazgosIra, errorDeArmado
} from '../redactar-logica.js';

const TIPO = 'IRA';
const LIMITE_MS = 120000;

export function crearArmadoPorCodigo({ ctx, pid, vivo, S, pintar, avisar, ocupar, refrescarSelector, titulo }) {
  const rot = ROTULO_DOC[TIPO];
  const ruta = (accion) => '/api/projects/' + pid + '/redactor/' + TIPO + '/' + accion;
  const sigue = (f) => vivo() && S.f === f;
  const enlace = (seccion, texto, doc) => el('a', { class: 'sv-redactor-enlace', dataset: { ir: seccion },
    href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion, ...(doc ? { doc } : {}) }) }, texto);

  async function cargar(f) {
    const r = await api(ruta('armado'), { senal: ctx.senal });
    if (sigue(f)) f.armado = r;
  }

  async function recargar(f) {
    try { await cargar(f); } catch (_) { if (sigue(f)) f.armado = null; }
  }

  const comprobar = async (f) => {
    if (S.ocupado) return;
    ocupar(true); avisar(''); f.hallazgos = null; f.motivo = ''; f.terminal = null; pintar('comprobar');
    await recargar(f);
    ocupar(false);
    if (sigue(f)) { refrescarSelector(); pintar('comprobar'); }
  };

  async function armar(f, decisiones) {
    if (S.ocupado || !f.armado) return;
    ocupar(true); avisar(''); pintar();
    let foco = null;
    try {
      const r = await api(ruta('armar'), { metodo: 'POST', cuerpo: cuerpoDeArmar(f.armado, decisiones), senal: ctx.senal, limiteMs: LIMITE_MS });
      if (!sigue(f)) return;
      f.guardado = r; f.hallazgos = null; f.motivo = '';
      foco = 'guardado';
      const aceptados = r.total_autoverificacion_aceptada;
      avisar(r.cambiado === false ? 'El ' + rot + ' ya estaba igual: no hubo cambios.'
        : 'El ' + rot + ' se guardó como borrador.' + (aceptados ? ' Quedó registrado que se guardó con ' + aceptados + ' inconsistencia(s) aceptada(s).' : ''), 'bien');
      refrescarSelector();
    } catch (e) {
      if (!sigue(f)) return;
      const d = e.datos || {};
      if (e.estado === 422 && d.reason === 'autoverificacion') {
        // se recuerda lo ya confirmado: «Guardar igual» reenvía el mismo reemplazo, no lo pregunta de nuevo
        f.hallazgos = { ...hallazgosIra(d), mensaje: typeof d.error === 'string' ? d.error : errorDeArmado(e).texto, confirmo: !!(decisiones && decisiones.confirmo) };
        foco = 'hallazgos';
        return;
      }
      const x = errorDeArmado(e);
      if (!x.texto || (ctx.senal && ctx.senal.aborted)) return;
      if (x.recargar) {
        f.hallazgos = null; f.motivo = '';
        if (x.terminal) f.terminal = x.texto;
        await recargar(f);
        if (!sigue(f)) return;
        refrescarSelector();
      }
      avisar(x.texto, 'error');
    } finally {
      ocupar(false);
      if (sigue(f)) pintar(foco);
    }
  }

  function pedirArmado(f) {
    const d = f.armado.documento;
    if (!d) { armar(f, {}); return; }
    abrirDialogo(ctx.vista, {
      titulo: 'Reemplazar el ' + rot,
      intro: 'El proyecto ya tiene un ' + rot + ' en borrador (revisión ' + d.rev + '). Se vuelve a armar con lo que dice hoy la ficha: lo que se haya cambiado a mano en su contenido se pierde.',
      campos: [], textoOk: 'Reemplazar el ' + rot,
      destinoFoco: () => ctx.vista.querySelector('[data-foco="guardado"], [data-foco="hallazgos"], [data-foco="armar"]') || titulo,
      alEnviar: () => armar(f, { confirmo: true })
    });
  }

  function panel(etiqueta, ...hijos) {
    return el('section', { class: 'sv-redactor-panel', 'aria-labelledby': 'sv-rcod-' + etiqueta, dataset: { panel: etiqueta } }, hijos);
  }
  const subtitulo = (etiqueta, texto, foco) => el('h3', { class: 'sv-redactor__subtitulo', id: 'sv-rcod-' + etiqueta, ...(foco ? { tabindex: '-1', dataset: { foco } } : {}) }, texto);
  const botonComprobar = (f) => el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', disabled: S.ocupado, dataset: { foco: 'comprobar' }, on: { click: () => comprobar(f) } }, 'Volver a comprobar');

  function panelCerrado(texto) {
    return panel('cerrado', subtitulo('cerrado', 'No se puede armar el ' + rot),
      el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, texto), enlace('documentos', 'Ir a documentos'));
  }

  function panelFaltan(f) {
    const lista = faltantesIra(f.armado && f.armado.faltantes);
    return panel('faltan', subtitulo('faltan', 'Faltan datos de la ficha del sistema'),
      lista.length ? el('ul', { class: 'sv-redactor-lista', dataset: { lista: 'faltantes' } }, lista.map((t) => el('li', null, t)))
        : el('p', { class: 'sv-sub' }, 'No se pudo leer qué falta. Volvé a comprobar.'),
      el('p', null, 'Se cargan en la ficha del sistema. ', enlace('ficha', 'Ir a la ficha del sistema')),
      botonComprobar(f));
  }

  const datosDeConteo = (f) => el('dl', { class: 'sv-redactor-datos', dataset: { lista: 'conteos' } },
    conteosIra(f.armado.conteos).flatMap(([k, n]) => [el('dt', null, k), el('dd', null, String(n))]));

  function panelListo(f, puede) {
    const d = f.armado.documento;
    return panel('armar', subtitulo('armar', 'Armar el ' + rot),
      el('p', { class: 'sv-sub' }, 'Se arma con los componentes cargados en la ficha del sistema.'),
      datosDeConteo(f),
      d ? el('p', { class: 'sv-aviso sv-aviso--atencion' }, 'El proyecto ya tiene un ' + rot + ' en borrador (revisión ' + d.rev + '). Armarlo de nuevo lo reemplaza, y se pide confirmarlo.') : null,
      puede ? el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: S.ocupado, dataset: { foco: 'armar' }, on: { click: () => pedirArmado(f) } }, 'Armar ' + rot)
        : el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, 'Tu cuenta no puede armar el ' + rot + ' en este proyecto.'),
      el('p', null, enlace('ficha', 'Revisar la ficha del sistema')));
  }

  function panelHallazgos(f) {
    const h = f.hallazgos;
    const acciones = [];
    let motivo = null;
    if (h.salteable) {
      const guardar = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', disabled: S.ocupado || !(f.motivo || '').trim(), dataset: { foco: 'guardar-igual' },
        on: { click: () => armar(f, { confirmo: h.confirmo, aceptados: h.items, motivo: f.motivo }) } }, 'Guardar igual');
      const caja = el('textarea', { class: 'sv-campo', rows: 3, maxlength: MOTIVO_IRA_MAX, disabled: S.ocupado, dataset: { foco: 'motivo' },
        on: { input: (ev) => { f.motivo = ev.target.value; guardar.disabled = S.ocupado || !f.motivo.trim(); } } });
      caja.value = f.motivo || '';
      motivo = el('label', { class: 'sv-etiqueta' }, 'Motivo para guardar igual (obligatorio, hasta ' + MOTIVO_IRA_MAX + ' caracteres). Queda registrado en el documento.', caja);
      acciones.push(guardar);
    }
    acciones.push(el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', disabled: S.ocupado, dataset: { foco: 'volver' }, on: { click: () => comprobar(f) } }, 'Volver'));
    return panel('hallazgos', subtitulo('hallazgos', 'El sistema encontró una inconsistencia', 'hallazgos'),
      h.nuevos ? el('p', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, 'Apareció algo que no habías visto: revisalo de nuevo.') : null,
      el('p', null, h.mensaje),
      el('ul', { class: 'sv-redactor-lista', dataset: { lista: 'hallazgos' } }, h.items.map((i) => el('li', { dataset: { hallazgo: i.codigo } }, i.texto))),
      el('p', null, h.salteable ? 'Si es un dato mal cargado, corregilo en la ficha del sistema. ' : 'No se puede guardar así: corregí el dato en la ficha del sistema. ',
        enlace('ficha', 'Ir a la ficha del sistema')),
      motivo, el('div', { class: 'sv-redactor-acciones' }, acciones));
  }

  function panelGuardado(f) {
    const r = f.guardado, doc = r.documento || {};
    const codigo = typeof doc.code === 'string' && doc.code ? doc.code : null;
    return el('section', { class: 'sv-redactor-panel sv-redactor-panel--bien', 'aria-labelledby': 'sv-rcod-ok', dataset: { panel: 'guardado' } },
      subtitulo('ok', rot + ' guardado', 'guardado'),
      el('p', null, 'Se guardó el documento ', el('strong', null, codigo || rot), Number.isInteger(doc.rev) ? ' (revisión ' + doc.rev + ')' : null,
        ' como borrador, con ' + (Number.isInteger(r.componentes) ? r.componentes : 0) + ' componente(s).'),
      el('a', { class: 'sv-btn sv-btn--primario sv-redactor-enlace-boton', dataset: { foco: 'abrir' },
        href: buildHash({ vista: 'proyecto', proyectoId: ctx.proyectoId, seccion: 'documentos', doc: codigo || TIPO }) }, 'Abrir en Documentos'),
      el('p', { class: 'sv-sub' }, 'Lo encontrás en la sección Documentos del proyecto, como borrador. Falta revisarlo y mandarlo a firmas desde ahí.'));
  }

  function cuerpo(f) {
    if (f.guardado) return panelGuardado(f);
    if (f.terminal) return panelCerrado(f.terminal);
    if (!f.armado) return panel('sin-dato', subtitulo('sin-dato', 'No se pudo leer el estado del ' + rot), botonComprobar(f));
    const vista = vistaArmado(f.armado);
    if (vista === 'bloqueado') return panelCerrado(estadoDeDocumento({ tipo: TIPO, por_codigo: true, bloqueo: f.armado.bloqueo }).motivo);
    if (vista === 'aprobado') return panelCerrado(errorDeArmado({ estado: 409, datos: { reason: 'documento_aprobado' } }).texto);
    if (vista === 'ambiguo') return panelCerrado(errorDeArmado({ estado: 409, datos: { reason: 'documento_ambiguo' } }).texto);
    if (vista === 'faltan') return panelFaltan(f);
    if (f.hallazgos) return panelHallazgos(f);
    return panelListo(f, vista === 'listo');
  }

  function paneles(f) {
    return [el('div', { class: 'sv-redactar-encabezado' }, el('h2', { class: 'sv-redactor__subtitulo' }, rot + ' · ' + NOMBRE_DOC[TIPO])), cuerpo(f)];
  }

  return { cargar, paneles };
}
