/* ════════════════════════════════════════════════════════════════════════
   agents-panel.js — Panel derecho «Agentes»

   Gemelo del panel de Conclusiones: franja plegable en el margen derecho. Según
   la etapa del proyecto (la del documento abierto en el editor, o «inicio» si no
   hay ninguno) muestra el agente que ayuda en esa etapa. El panel solo se ve si
   el usuario puede usar agentes en este proyecto; si los agentes están apagados
   o falta la clave del proveedor, se ve con el aviso «No disponible».

   Tarjetas: aviso de disponibilidad, descripción del sistema, consentimiento por proyecto, «Clasificar» y resultado
   (o error) de la corrida. El resultado es siempre un borrador pendiente de QA hasta que una persona decide (aceptar, modificar
   o rechazar); la categoría decidida manda sobre la ficha del sistema y se cambia a mano desde acá.
   Con los agentes apagados (o sin clave) la descripción y el consentimiento se pueden cargar igual:
   solo queda bloqueado el botón de clasificar (disponible(estado)). Nada se guarda sin que la persona
   apriete el botón; la descripción nunca va a la consola, a una dirección ni al almacenamiento local.
   ════════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    const STORAGE_KEY = 'smartValidation.agentsPanel.collapsed';
    const ANCHO_MIN_EDITOR = 1100;     // ancho mínimo que se quiere para el editor de documentos con el panel abierto
    const ANCHO_ABIERTO = 320, ANCHO_SIN_PANEL = 960;   // ancho del panel abierto; por debajo de 960 px no se ve
    const ANCHO_MIN_DOCUMENTO = 700;   // si el área de trabajo queda más angosta, abrir un panel cierra el otro
    const SVG_NS = 'http://www.w3.org/2000/svg';

    const AGENTES = [
        { id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }
    ];

    // Segundo agente del panel: no depende de la etapa (anda con los agentes apagados). Nombre provisorio.
    const LECTOR = { id: 'lector', nombre: 'Reedi', linea: 'Manuales del proveedor', inicial: 'R', clase: 'ap-av-lector' };

    const MOTIVOS_NO = {
        apagado: 'Los agentes están apagados en este sistema. Pedile a quien administra que los encienda.',
        sin_clave: 'Falta la clave del servicio de inteligencia artificial. Pedile a quien administra que la cargue.'
    };
    const MOTIVO_GENERICO = 'Por ahora no se puede usar. Probá de nuevo más tarde.';
    const DESC_MIN = 200;    // mismos topes que el servidor (agentes/config.py); si el estado trae los suyos, valen esos
    const DESC_MAX = 8000;
    const PREVIA_CHARS = 200;
    const TOPE_CORRIDA_MS = 180000;   // el modelo puede tardar: tope largo para el pedido de clasificar
    const MSG_SIN_SERVIDOR = 'Este proyecto todavía no está en el servidor. Sincronizalo (Subir al servidor) y volvé a abrir el panel.';

    let panel, body, btn;
    let estado = null;        // última respuesta de /agentes/estado (data), o null si el panel no corresponde
    let pedido = 0;           // número del último pedido, para descartar respuestas viejas
    let vista = vistaNueva(); // lo que muestra la pantalla y no es del servidor: borrador, texto cargado, aviso
    let vistaPid = null;      // proyecto al que pertenece la vista
    let lector = { pid: null, docs: null };   // manuales del proyecto (código, páginas, retirado) según GET /lector/documentos; solo en memoria
    let pedidoLector = 0;     // número del último pedido de manuales, para descartar respuestas viejas
    let contadorBloques = 0;

    function vistaNueva() {
        return { corrida: null, corriendo: false, versionCambio: false, editando: false, borrador: null, texto: null, huella: null, aviso: null, ocupado: false, formulario: null, confirmacion: null, corridas: null, listaAbierta: false, abierto: null, autoAbierto: false };
    }

    /** Estado corto del encabezado de Gampi, sacado de lo que ya sabe el panel (sin texto libre de la persona). */
    function estadoDeGampi(est, v) {
        const paso = calcularPaso(est, v);
        if (paso === 'no_disponible' || !disponible(est)) return 'No disponible';
        if (paso === 'sin_descripcion') return 'Falta la descripción';
        if (paso === 'sin_consentimiento') return 'Falta el consentimiento';
        if (paso === 'error') return 'No se pudo clasificar';
        const c = v && v.corrida;
        if (paso === 'resultado') return c.resultado === 'propuesta' && c.categoria ? 'Categoría propuesta: ' + c.categoria : 'Requiere revisión humana';
        if (paso === 'decidida') return textoDeDecision(c) || 'Decidida';
        return 'Lista para clasificar';
    }

    /** Manuales que cuentan para el encabezado del Lector (los retirados no). */
    function manualesVigentes(docs) {
        return (Array.isArray(docs) ? docs : []).filter(function (d) { return !!d && d.retirado !== true; });
    }

    /** Estado corto del encabezado del Lector: «Sin manuales», «1 manual» o «N manuales». Sin lista (pedido fallido), null. */
    function estadoDeLector(docs) {
        if (!Array.isArray(docs)) return null;
        const n = manualesVigentes(docs).length;
        return n === 0 ? 'Sin manuales' : (n === 1 ? '1 manual' : n + ' manuales');
    }

    /** Solo las corridas de Gampi: la lista del servidor trae las de todos los agentes (la lectura de Reedi también queda en la bitácora). */
    function corridasDeGampi(lista) {
        return (Array.isArray(lista) ? lista : []).filter(function (c) { return !!c && c.agente === 'clasificador_gamp'; });
    }

    /** Si el proyecto todavía no tiene la descripción mínima. */
    function faltaDescripcion(est) {
        const d = est && est.descripcion;
        const minimo = d && typeof d.minimo === 'number' ? d.minimo : 200;
        return !d || !(d.chars >= minimo);
    }

    /** Texto del bloque de Reedi: ofrece proponer la descripción mientras el proyecto no la tiene. */
    function lecturaHabilitada(est) {
        if (!est || est.puede === false || est.motivo_no === 'apagado') return false;   // agentes apagados
        return !!est.lector && est.lector.lectura_habilitada === true;   // sin el dato (servidor viejo) cuenta como apagada
    }

    function textoReedi(est) {
        if (!lecturaHabilitada(est)) return 'Cargá el manual del proveedor y elegí qué secciones leer.';
        if (faltaDescripcion(est)) return 'Si tenés el manual del proveedor, Reedi propone la descripción del sistema con la página de cada dato. Vos la corregís y la aceptás.';
        return 'Cargá el manual del proveedor y elegí qué secciones leer.';
    }

    /** De dónde salió la descripción vigente, en una frase («» si no hay origen registrado). */
    function textoOrigenDescripcion(origen, manuales) {
        if (!origen || typeof origen !== 'object') return '';
        const f = typeof origen.en === 'number' && origen.en > 0 ? new Date(origen.en * 1000) : null;
        const dos = function (n) { return (n < 10 ? '0' : '') + n; };
        const cuando = f ? ' el ' + dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear() : '';
        const quien = typeof origen.por === 'string' && origen.por ? origen.por : '';
        if (origen.tipo === 'editado' && origen.previo && typeof origen.previo === 'object') {
            // Editada sobre la propuesta de Reedi: el código del manual solo si se puede resolver con la lista ya cargada.
            const pv = origen.previo;
            let codigo = '';
            (Array.isArray(manuales) ? manuales : []).forEach(function (m) { if (m && m.id === pv.documento && typeof m.codigo === 'string') codigo = m.codigo; });
            const pgs = Array.isArray(pv.paginas) && pv.paginas.length ? ' (p. ' + pv.paginas.join(', ') + ')' : '';
            return 'Editada a mano' + (quien ? ' por ' + quien : '') + ' sobre la propuesta de Reedi' + (codigo ? ' desde ' + codigo : '') + pgs + cuando + '.';
        }
        if (origen.tipo === 'editado') return 'Escrita a mano' + (quien ? ' por ' + quien : '') + cuando + '.';
        if (origen.tipo !== 'documento' && origen.tipo !== 'documento_editado') return '';
        const paginas = Array.isArray(origen.paginas) && origen.paginas.length ? ' (p. ' + origen.paginas.join(', ') + ')' : '';
        const desde = typeof origen.codigo === 'string' && origen.codigo ? ' desde ' + origen.codigo : '';
        const accion = origen.tipo === 'documento_editado' ? 'corregida y aceptada' : 'aceptada';
        return 'Propuesta por Reedi' + desde + paginas + ' y ' + accion + (quien ? ' por ' + quien : '') + cuando + '.';
    }

    /** Cantidad de caracteres como los cuenta el servidor (los de más de 16 bits cuentan uno). */
    function contarCaracteres(texto) {
        return Array.from(String(texto)).length;
    }

    /** Caracteres sin los espacios de los extremos: así los cuenta el servidor antes de validar y guardar la descripción. */
    function contarRecortado(texto) {
        return contarCaracteres(String(texto).trim());
    }

    /** Si el agente se puede correr ahora (agentes encendidos, con clave y con permiso). Lo usará «Clasificar». */
    function disponible(est) {
        return !!est && est.puede === true;
    }

    /** Si el panel muestra la tarjeta del lector de manuales (permiso `lector` del estado; sin ese dato no se muestra). */
    function puedeVerLector(est) {
        return !!est && est.permitido === true && !!est.lector && est.lector.permitido === true;
    }

    /** Paso en el que está el proyecto. No mira `puede`: con los agentes apagados la descripción y el consentimiento siguen a mano. */
    function calcularPaso(est, v) {
        if (!est || est.permitido !== true || !est.descripcion || !est.consentimiento) return 'no_disponible';
        const minimo = typeof est.descripcion.minimo === 'number' ? est.descripcion.minimo : 200;
        if (!(est.descripcion.chars >= minimo)) return 'sin_descripcion';
        if (est.consentimiento.vigente !== true) return 'sin_consentimiento';
        const c = v && v.corrida;
        if (c) {
            if (c.error) return 'error';
            if (c.decision) return 'decidida';
            if (c.resultado === 'propuesta' || c.resultado === 'requiere_humano') return 'resultado';
        }
        return 'listo';
    }

    /** Mensaje para quien usa el panel ante un pedido de clasificar: {texto, reintentar}. status null = sin respuesta. */
    function mensajeDeError(status, data) {
        const d = data && typeof data === 'object' ? data : {};
        if (status === null || status === undefined) return { texto: 'No hay conexión con el servidor.', reintentar: true };
        if (status === 200 && typeof d.resultado === 'string' && d.resultado.indexOf('error_') === 0) {
            return d.resultado === 'error_contrato'
                ? { texto: 'El modelo no devolvió un formulario válido; derivar a QA.', reintentar: true }
                : { texto: 'Error interno del agente.', reintentar: true };
        }
        if (status === 401) return { texto: 'La sesión venció. Volvé a ingresar; lo que escribiste se conserva.', reintentar: false };
        if (status === 400 && (d.reason === 'sin_descripcion' || d.campo) && typeof d.error === 'string') return { texto: d.error, reintentar: false };
        if (status === 403) {
            return d.reason === 'sin_consentimiento'
                ? { texto: 'Falta el consentimiento de este proyecto.', reintentar: false }
                : { texto: 'No tenés permiso para usar agentes en este proyecto.', reintentar: false };
        }
        if (status === 429) return { texto: 'Se alcanzó un tope de uso. Probá más tarde o avisá al administrador.', reintentar: false };
        if (status === 502) return { texto: 'El proveedor de IA no pudo completar la solicitud.', reintentar: true };
        if (status === 503) return { texto: 'Los agentes no están disponibles en este servidor.', reintentar: false };
        return { texto: 'Error interno del agente.', reintentar: true };
    }

    /** «categoría mínima 3, máxima 5»; si son iguales, «categoría 3»; vacío si no hay ninguno. */
    function fraseDePisoYTecho(piso, techo) {
        const tiene = function (x) { return x !== null && x !== undefined && x !== ''; };
        if (tiene(piso) && tiene(techo)) return String(piso) === String(techo) ? 'categoría ' + piso : 'categoría mínima ' + piso + ', máxima ' + techo;
        if (tiene(piso)) return 'categoría mínima ' + piso;
        if (tiene(techo)) return 'categoría máxima ' + techo;
        return '';
    }

    /** «GAMP 3» -> «3»; cualquier otro texto (o vacío) -> null. */
    function numeroDeCategoria(texto) {
        const m = /^GAMP ([1345])$/.exec(String(texto === null || texto === undefined ? '' : texto).trim());
        return m ? m[1] : null;
    }

    /** Si dejar la categoría `categoria` («3») pisaría una vigente distinta: sin vigente no hay nada que confirmar. */
    function hayQueConfirmar(vigente, categoria) {
        if (vigente === null || vigente === undefined) return false;
        const v = String(vigente).trim();
        return v !== '' && v !== 'GAMP ' + categoria;
    }

    /** «Hoy: GAMP 3 → pasaría a GAMP 4». Una vigente heredada (texto libre) se muestra tal cual. */
    function fraseDeCambio(vigente, categoria) {
        return 'Hoy: ' + vigente + ' → pasaría a GAMP ' + categoria;
    }

    /** Motivo escrito por la persona: de 10 a 500 caracteres si es obligatorio; hasta 500 si es opcional. {ok, n, texto} */
    function validarMotivo(texto, obligatorio) {
        const t = String(texto === null || texto === undefined ? '' : texto).trim();
        const n = contarCaracteres(t);
        return { ok: n <= 500 && (!obligatorio || n >= 10), n: n, texto: t };
    }

    /** Cuerpo del pedido de decisión. Rechazar no lleva categoría, vista ni confirmación; el motivo vacío no se manda. */
    function cuerpoDeDecision(d) {
        const cuerpo = { decision: d.decision };
        if (d.decision === 'rechazada') {
            cuerpo.categoria_final = null;
        } else {
            cuerpo.categoria_final = String(d.categoria);
            cuerpo.categoria_vigente_vista = d.vista === undefined || d.vista === '' ? null : d.vista;   // lo que la persona vio, tal cual
            cuerpo.confirmar_cambio = d.confirmar === true;
        }
        const motivo = String(d.motivo === null || d.motivo === undefined ? '' : d.motivo).trim();
        if (motivo) cuerpo.motivo = motivo;
        return cuerpo;
    }

    /** Mensaje ante la respuesta de una decisión o de un cambio manual: {texto, accion, vigente}. status null = sin respuesta. */
    function mensajeDeDecision(status, data) {
        const d = data && typeof data === 'object' ? data : {};
        if (status === null || status === undefined) return { texto: 'No hubo respuesta del servidor o se venció la sesión. Lo que escribiste sigue acá; probá de nuevo.', accion: 'ninguna', vigente: null };
        if (status === 409 && (d.reason === 'categoria_cambio' || d.reason === 'requiere_confirmacion')) {
            return { texto: 'La categoría del proyecto cambió mientras la mirabas. Revisala y volvé a confirmar.', accion: 'recargar_categoria', vigente: typeof d.vigente === 'string' ? d.vigente : null };
        }
        if (status === 409 && d.reason === 'corrida_desactualizada') return { texto: 'Esta corrida ya no es la vigente. Volvé a clasificar.', accion: 'recargar_corrida', vigente: null };
        if (status === 409) return { texto: 'Esta corrida ya tenía una decisión registrada.', accion: 'recargar_corrida', vigente: null };
        if (status === 400 && typeof d.error === 'string') return { texto: d.error, accion: 'ninguna', vigente: null };
        if (status === 403) return { texto: 'No tenés permiso para decidir en este proyecto.', accion: 'ninguna', vigente: null };
        if (status === 404) return { texto: 'No se encontró el proyecto o la corrida en el servidor. Actualizá el panel.', accion: 'ninguna', vigente: null };
        if (status === 429) return { texto: 'Hay demasiados pedidos seguidos. Esperá un momento y probá de nuevo.', accion: 'ninguna', vigente: null };
        return { texto: 'No se pudo completar. Probá de nuevo.', accion: 'ninguna', vigente: null };
    }

    /** «Aceptar» solo existe con una propuesta (una derivación a una persona no propone categoría) y sin decisión previa. */
    function puedeAceptar(corrida) {
        return !!corrida && corrida.resultado === 'propuesta' && !!corrida.categoria && !corrida.decision;
    }

    /** Qué se decidió: «Aceptada: GAMP 3», «Modificada: GAMP 4» o «Rechazada». */
    function textoDeDecision(k) {
        const cat = k.categoriaFinal ? ': GAMP ' + k.categoriaFinal : '';
        if (k.decision === 'aceptada') return 'Aceptada' + cat;
        if (k.decision === 'modificada') return 'Modificada' + cat;
        if (k.decision === 'rechazada') return 'Rechazada';
        return '';
    }

    /**
     * Una única forma interna para una corrida, venga del POST (respuesta nueva: {corrida_id, resultado, ...salida}) o del
     * GET /agentes/corridas/{id} ({corrida: {id, resultado, decision, salida_json: {...salida}}}). Devuelve null si no hay datos.
     * {id, resultado, categoria, piso, techo, recorrido[], respuestas[], faltantes[], avisos[{codigo, mensaje}], decision, huella, error}
     */
    function corridaDesdeRespuesta(data) {
        if (!data || typeof data !== 'object') return null;
        const guardada = data.corrida && typeof data.corrida === 'object' ? data.corrida : null;
        let id, salida, decision = null, huella = null, datos = null;
        if (guardada) { id = guardada.id; salida = guardada.salida_json || {}; decision = guardada.decision || null; huella = guardada.entrada_sha256 || null; datos = guardada; }
        else if (typeof data.corrida_id === 'string' && typeof data.resultado === 'string') { id = data.corrida_id; salida = data; }
        else return null;
        const resultado = (guardada ? guardada.resultado : salida.resultado) || null;
        if (!id || !resultado) return null;
        const lista = function (x) { return Array.isArray(x) ? x : []; };
        const categoria = guardada ? guardada.categoria_propuesta : salida.categoria_propuesta;
        return {
            id: id, resultado: resultado,
            categoria: categoria === undefined || categoria === '' ? null : categoria,
            piso: salida.piso_categoria === undefined ? null : salida.piso_categoria,
            techo: salida.techo_categoria === undefined ? null : salida.techo_categoria,
            recorrido: lista(salida.recorrido).map(String),
            respuestas: lista(salida.respuestas),
            faltantes: lista(salida.faltantes).map(String),
            textos: data.textos && typeof data.textos === 'object' ? data.textos : null,
            versionGuia: guardada ? (guardada.version_guia || null) : ((salida.uso && salida.uso.version_guia) || null),
            avisos: lista(salida.avisos).map(function (a) { return { codigo: a && a.codigo ? String(a.codigo) : '', mensaje: a && a.mensaje ? String(a.mensaje) : '' }; }),
            decision: decision, huella: huella,
            categoriaFinal: datos && datos.categoria_final ? String(datos.categoria_final) : null,
            decisionUsuario: datos && datos.decision_usuario ? String(datos.decision_usuario) : null,
            decisionMotivo: datos && datos.decision_motivo ? String(datos.decision_motivo) : null,
            decisionEn: datos && datos.decision_en ? String(datos.decision_en) : null,
            error: resultado.indexOf('error_') === 0 ? mensajeDeError(200, { resultado: resultado }) : null
        };
    }

    /** Si la descripción guardada ya no es la de la última corrida (hay corrida con huella, y la de ahora es otra). */
    function descripcionCambio(est) {
        const u = est && est.ultima_corrida, d = est && est.descripcion;
        return !!(u && u.entrada_sha256 && d && d.sha256 && u.entrada_sha256 !== d.sha256);
    }

    /** «08/12 14:05 · Categoría 3 · aceptada»: una línea por corrida de la lista (fecha local; sin fecha válida no se muestra). */
    function resumenDeCorrida(c) {
        const partes = [];
        const f = new Date(c && c.creado_en);
        if (!isNaN(f.getTime())) {
            const dos = function (n) { return (n < 10 ? '0' : '') + n; };
            partes.push(dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + ' ' + dos(f.getHours()) + ':' + dos(f.getMinutes()));
        }
        const res = c && c.resultado ? String(c.resultado) : '';
        if (res.indexOf('error') === 0) { partes.push('error'); return partes.join(' · '); }
        partes.push(res === 'requiere_humano' ? 'requiere revisión humana' : (c && c.categoria_propuesta ? 'Categoría ' + c.categoria_propuesta : 'sin categoría'));
        partes.push(c && c.decision ? String(c.decision) : 'sin decisión');
        return partes.join(' · ');
    }

    function esPendienteDeDecision(resultado) {
        return resultado === 'propuesta' || resultado === 'requiere_humano';
    }

    /**
     * Si a esta corrida se le ofrecen los botones de decisión: sin decisión, con propuesta, hecha con la descripción de ahora y
     * la más reciente de todas (las anteriores quedan para leer). Sin lista cargada, o con una corrida que todavía no está en
     * ella, se decide por la huella sola. Es la misma regla que aplica el servidor para aceptar o modificar (409 corrida_desactualizada).
     */
    function puedeDecidir(corrida, shaDescripcion, corridas) {
        if (!corrida || corrida.decision || !esPendienteDeDecision(corrida.resultado)) return false;
        if (corrida.huella && shaDescripcion && corrida.huella !== shaDescripcion) return false;
        if (Array.isArray(corridas) && corridas.some(function (c) { return c.id === corrida.id; })) {
            return corridas[0].id === corrida.id;   // la lista viene de la más nueva a la más vieja
        }
        return true;
    }

    function propio(obj, clave) {
        return !!obj && typeof obj === 'object' && Object.prototype.hasOwnProperty.call(obj, clave);
    }

    /** El enunciado de la pregunta según la guía de ahora; null si la guía no la tiene (corrida hecha con otra guía). */
    function enunciadoDePregunta(id, textos) {
        const q = textos && propio(textos.preguntas, id) ? textos.preguntas[id] : null;
        return q && typeof q.enunciado === 'string' && q.enunciado.trim() !== '' ? q.enunciado.trim() : null;
    }

    /**
     * Lo que eligió el modelo, en palabras: de la guía, lo que va antes de los dos puntos del texto de la opción («Software
     * comercial»); si no hay dos puntos, el texto entero. Las de sí o no, «Sí» y «No». Si la guía no la tiene, el código con espacios.
     */
    function etiquetaDeOpcion(id, opcion, textos) {
        const o = String(opcion === null || opcion === undefined ? '' : opcion);
        const q = textos && propio(textos.preguntas, id) ? textos.preguntas[id] : null;
        const t = q && propio(q.opciones, o) && typeof q.opciones[o] === 'string' ? q.opciones[o].trim() : '';
        if (t) { const i = t.indexOf(':'); return i > 0 ? t.slice(0, i).trim() : t; }
        if (o === 'si') return 'Sí';
        if (o === 'no') return 'No';
        return o.replace(/_/g, ' ');
    }

    /** Separa las respuestas en las que tienen dato (con su enunciado y su opción en palabras) y las de «sin dato» (solo el enunciado). */
    function recorridoEnPalabras(respuestas, textos) {
        const respondidas = [], sinDato = [];
        (Array.isArray(respuestas) ? respuestas : []).forEach(function (r) {
            const id = String((r && r.pregunta_id) || '?');
            const enunciado = enunciadoDePregunta(id, textos);
            if (r && r.opcion === 'sin_dato') { sinDato.push({ id: id, enunciado: enunciado }); return; }
            respondidas.push({ id: id, enunciado: enunciado, opcion: String((r && r.opcion) || ''),
                etiqueta: etiquetaDeOpcion(id, r && r.opcion, textos),
                fundamento: r && r.fundamento ? String(r.fundamento) : '', cita: r && r.cita ? String(r.cita) : '' });
        });
        return { respondidas: respondidas, sinDato: sinDato };
    }

    /** «3 preguntas sin dato en la descripción». */
    function tituloSinDato(n) {
        return n + (n === 1 ? ' pregunta sin dato en la descripción' : ' preguntas sin dato en la descripción');
    }

    /** «Recorrido», «Recorrido (1 pregunta)», «Recorrido (5 preguntas)». */
    function tituloDelRecorrido(n) {
        return n > 0 ? 'Recorrido (' + n + (n === 1 ? ' pregunta)' : ' preguntas)') : 'Recorrido';
    }

    /** Id de la última corrida si espera decisión (propuesta o derivación sin decisión); si no, null. */
    function corridaPendiente(est) {
        const u = est && est.ultima_corrida;
        if (!u || u.decision || !u.id) return null;
        return esPendienteDeDecision(u.resultado) ? u.id : null;
    }

    /**
     * Aviso de una línea cuando la corrida se hizo con otra versión de la guía que la de los textos que se muestran (las
     * preguntas y opciones se leen con el texto de la guía de ahora). Sin las dos versiones, o iguales, null.
     */
    function avisoDeVersionGuia(corrida) {
        const x = corrida && corrida.versionGuia, y = corrida && corrida.textos && corrida.textos.version_guia;
        if (x === null || x === undefined || y === null || y === undefined || String(x) === String(y)) return null;
        return 'Corrida hecha con otra versión de la guía (' + String(x) + '); las preguntas se muestran con el texto de la versión actual (' + String(y) + ').';
    }

    /** 'inicio' si no hay documento abierto; si no, el tipo en mayúsculas. */
    function etapaDeDocumento(doc) {
        return doc && doc.type ? String(doc.type).toUpperCase() : 'inicio';
    }

    /** El agente que trabaja en esa etapa, o null si la etapa no tiene. */
    function agenteDeEtapa(etapa) {
        return AGENTES.find(function (a) { return a.etapas.indexOf(etapa) !== -1; }) || null;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function svgEl(tag, atributos) {
        const node = document.createElementNS(SVG_NS, tag);
        Object.keys(atributos).forEach(function (k) { node.setAttribute(k, String(atributos[k])); });
        return node;
    }

    let contadorAvatares = 0;   // cada avatar lleva sus propios degradados: los ids no se repiten aunque haya varios en la página

    /** Avatar del agente: la «Gota» (mancha azul con otra dorada y lima adentro y un punto de luz). */
    function avatarSvg(agente) {
        const n = ++contadorAvatares;
        const idAzul = 'ap-av-azul-' + n, idDorado = 'ap-av-dorado-' + n;
        const svg = svgEl('svg', { viewBox: '0 0 64 64', width: 36, height: 36, 'aria-hidden': 'true', focusable: 'false' });
        svg.setAttribute('class', 'ap-avatar-svg ' + agente.clase);
        const defs = svgEl('defs', {});
        [[idAzul, 0, 0, 1, 1, ['ap-av-s1', 'ap-av-s2']], [idDorado, 0, 1, 1, 0, ['ap-av-s3', 'ap-av-s4']]].forEach(function (g) {
            const lg = svgEl('linearGradient', { id: g[0], x1: g[1], y1: g[2], x2: g[3], y2: g[4] });
            lg.appendChild(svgEl('stop', { offset: 0, 'class': g[5][0] }));   // los colores viven en el css
            lg.appendChild(svgEl('stop', { offset: 1, 'class': g[5][1] }));
            defs.appendChild(lg);
        });
        svg.appendChild(defs);
        svg.appendChild(svgEl('path', { fill: 'url(#' + idAzul + ')', d: 'M32 4c15 0 27 10 27 26 0 17-11 30-28 30C15 60 5 48 5 33 5 16 17 4 32 4z' }));
        svg.appendChild(svgEl('path', { fill: 'url(#' + idDorado + ')', opacity: 0.95, d: 'M40 20c8 2 12 9 10 17-2 9-10 14-19 12-8-2-12-9-9-17 3-8 10-14 18-12z' }));
        svg.appendChild(svgEl('circle', { cx: 26, cy: 24, r: 5, 'class': 'ap-av-luz', opacity: 0.9 }));
        return svg;
    }

    // ── Preferencia de plegado ────────────────────────────────────────────

    function isCollapsedPref() {
        try { return localStorage.getItem(STORAGE_KEY) !== '0'; } catch (e) { return true; }
    }

    function setCollapsed(collapsed, recordar) {
        panel.classList.toggle('collapsed', collapsed);
        btn.title = collapsed ? 'Mostrar agentes' : 'Ocultar agentes';
        btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        if (recordar !== false) { try { localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0'); } catch (e) { /* sin storage: no se recuerda */ } }
        sincronizarConEditor();
    }

    // ── Panel junto al editor de documentos ───────────────────────────────
    // Con el editor abierto (pantalla ancha) el panel se pone fijo a la derecha, a pantalla completa, y el editor
    // termina donde empieza el panel. El css mide el ancho que cede el editor según las clases vs-con-panel y vs-panel-plegado del body.

    function editorAbierto() { return typeof window.vsEditorVisible === 'function' && window.vsEditorVisible(); }

    function sincronizarConEditor() {
        if (!panel) return;
        const activo = editorAbierto() && !panel.hidden && !document.documentElement.classList.contains('sv-embed');
        document.body.classList.toggle('vs-con-panel', activo);
        document.body.classList.toggle('vs-panel-plegado', activo && panel.classList.contains('collapsed'));
    }

    let editorEstabaAbierto = false;
    let reglaAnchoEvaluada = false;   // la regla de ancho se evalúa una vez por apertura del editor, cuando el panel se ve por primera vez

    /**
     * Si con el panel abierto al editor le quedara poco ancho, el panel arranca plegado (sin tocar la preferencia guardada).
     * Se evalúa al abrir un documento (o, si el panel todavía no se veía, cuando aparece) y no se reevalúa al cambiar el tamaño
     * de la ventana con el editor abierto (límite aceptado).
     */
    function evaluarReglaAncho() {
        if (reglaAnchoEvaluada || !panel || panel.hidden || !editorAbierto()) return;
        reglaAnchoEvaluada = true;
        if (window.innerWidth > ANCHO_SIN_PANEL && window.innerWidth - ANCHO_ABIERTO < ANCHO_MIN_EDITOR &&
            !panel.classList.contains('collapsed')) setCollapsed(true, false);
    }

    function alCambiarEditor() {
        const abierto = editorAbierto();
        if (!abierto) reglaAnchoEvaluada = false;
        else if (!editorEstabaAbierto) { reglaAnchoEvaluada = false; evaluarReglaAncho(); }
        if (!abierto && editorEstabaAbierto && panel) {
            const plegar = isCollapsedPref();   // al cerrar vuelve a lo que el usuario dejó guardado
            const abrirDeNuevo = !plegar && panel.classList.contains('collapsed');
            setCollapsed(plegar, false);
            if (abrirDeNuevo) cederEspacio();
        }
        editorEstabaAbierto = abierto;
        sincronizarConEditor();
    }

    /** Si al abrir este panel el área de trabajo queda muy angosta, se cierra Conclusiones. */
    function cederEspacio() {
        setTimeout(function () {
            if (panel.classList.contains('collapsed') || editorAbierto()) return;
            const main = document.querySelector('.app-main');
            const conclusiones = document.getElementById('conclusionsPanel');
            const botonConclusiones = document.getElementById('btnToggleConclusions');
            if (main && main.getBoundingClientRect().width < ANCHO_MIN_DOCUMENTO &&
                conclusiones && !conclusiones.classList.contains('collapsed') && botonConclusiones) botonConclusiones.click();
        }, 320);   // después de la transición de ancho
    }

    function alternar() {
        const abrir = panel.classList.contains('collapsed');
        setCollapsed(!abrir);
        if (abrir) { cederEspacio(); refresh(); }   // el estado pudo cambiar con el panel cerrado
    }

    // ── Tarjetas (una función cada una; las siguientes tareas agregan las suyas) ──

    function avatarMonograma(agente) {
        const m = el('div', 'ap-avatar-mono ' + agente.clase, agente.inicial);
        m.setAttribute('aria-hidden', 'true');
        return m;
    }

    /**
     * Bloque plegable de un agente: el encabezado (avatar, nombre, lo que hace, estado corto, indicador) es un botón y el
     * trabajo del agente queda dentro, oculto hasta que se despliega. Uno abierto a la vez (`vista.abierto`).
     */
    function bloqueAgente(agente, estadoCorto, nodos, extraClase) {
        const n = ++contadorBloques;
        const idCuerpo = 'ap-bloque-cuerpo-' + n, idBoton = 'ap-bloque-cab-' + n;
        const abierto = vista.abierto === agente.id;
        const b = el('section', 'ap-bloque' + (extraClase ? ' ' + extraClase : '') + (abierto ? ' ap-bloque-abierto' : ''));
        b.setAttribute('data-agente', agente.id);
        const cab = el('button', 'ap-bloque-cab');
        cab.type = 'button';
        cab.id = idBoton;
        cab.setAttribute('aria-expanded', abierto ? 'true' : 'false');
        cab.setAttribute('aria-controls', idCuerpo);
        const av = el('div', 'ap-avatar');
        av.appendChild(agente.inicial ? avatarMonograma(agente) : avatarSvg(agente));
        cab.appendChild(av);
        const textos = el('div', 'ap-textos');
        textos.appendChild(el('div', 'ap-nombre', agente.nombre));
        textos.appendChild(el('div', 'ap-linea', agente.linea));
        cab.appendChild(textos);
        if (estadoCorto) cab.appendChild(el('div', 'ap-estado-corto', estadoCorto));
        cab.appendChild(el('span', 'ap-pliegue'));
        cab.addEventListener('click', function () { alternarBloque(agente.id); });
        b.appendChild(cab);
        const cuerpo = el('div', 'ap-bloque-cuerpo');
        cuerpo.id = idCuerpo;
        cuerpo.setAttribute('role', 'region');
        cuerpo.setAttribute('aria-labelledby', idBoton);
        cuerpo.hidden = !abierto;
        nodos.forEach(function (x) { cuerpo.appendChild(x); });
        b.appendChild(cuerpo);
        return b;
    }

    /** Despliega o pliega un bloque sin redibujar el panel (el foco y lo escrito se quedan donde están). */
    function alternarBloque(id) {
        vista.abierto = vista.abierto === id ? null : id;
        if (!body) return;
        body.querySelectorAll('.ap-bloque').forEach(function (b) {
            const abre = b.getAttribute('data-agente') === vista.abierto;
            b.classList.toggle('ap-bloque-abierto', abre);
            const cab = b.querySelector('.ap-bloque-cab'), cuerpo = b.querySelector('.ap-bloque-cuerpo');
            if (cab) cab.setAttribute('aria-expanded', abre ? 'true' : 'false');
            if (cuerpo) cuerpo.hidden = !abre;
        });
    }

    function tarjetaNoDisponible(motivo) {
        const c = el('div', 'ap-card ap-nodisponible');
        c.appendChild(el('div', 'ap-card-titulo', 'No disponible'));
        c.appendChild(el('p', 'ap-card-texto', MOTIVOS_NO[motivo] || MOTIVO_GENERICO));
        return c;
    }

    /** Bloque del Lector: anda con los agentes apagados (la carga y la selección no usan al proveedor de IA). */
    function bloqueLector() {
        const c = el('div', 'ap-lector');
        c.appendChild(el('p', 'ap-lector-texto', textoReedi(estado)));
        const docs = lector.pid === proyectoActivo() && Array.isArray(lector.docs) ? lector.docs : null;
        if (docs && docs.length) {
            const ul = el('ul', 'ap-lector-lista');
            docs.forEach(function (d) {
                const paginas = typeof d.paginas === 'number' ? ' · ' + (d.paginas === 1 ? '1 página' : d.paginas + ' páginas') : '';
                ul.appendChild(el('li', 'ap-lector-doc', String(d.codigo || '') + paginas + (d.retirado === true ? ' · retirado' : '')));
            });
            c.appendChild(ul);
        }
        c.appendChild(boton('Leer un manual', 'ap-btn-lector', function () {
            if (window.LectorManual && typeof window.LectorManual.abrir === 'function') window.LectorManual.abrir(proyectoActivo(), faltaDescripcion(estado) && lecturaHabilitada(estado) ? { objetivo: 'descripcion' } : undefined);
        }));
        // REEDI-PANTALLA: «Levantar el manual» solo se ofrece si el servidor lo informa habilitado (sin el dato, no se promete nada).
        if (estado && estado.lector && estado.lector.levantar_habilitado === true && lecturaHabilitada(estado)) {
            c.appendChild(boton('Levantar el manual', 'ap-btn-levantar', function () {
                if (window.LectorLevantar && typeof window.LectorLevantar.abrir === 'function') window.LectorLevantar.abrir(proyectoActivo());
            }));
        }
        const docsEstado = lector.pid === proyectoActivo() ? lector.docs : null;
        return bloqueAgente(LECTOR, estadoDeLector(docsEstado), [c], 'ap-bloque-lector');
    }

    /** Trae la lista de manuales del proyecto para el encabezado y la lista del Lector. Sin permiso o con falla: sin estado. */
    async function cargarLector(docsDados) {
        const pid = proyectoActivo();
        if (!pid || !puedeVerLector(estado)) return;
        const mio = ++pedidoLector;
        let docs = null;
        if (Array.isArray(docsDados)) docs = docsDados;
        else {
            let r = null;
            try { const S = window.VS && VS.Storage; if (S && typeof S.agentes === 'function') r = await S.agentes(pid, 'GET', '/lector/documentos'); } catch (e) { r = null; }
            if (mio !== pedidoLector) return;
            if (r && r.status === 200 && r.data && r.data.ok && Array.isArray(r.data.documentos)) docs = r.data.documentos;
        }
        if (pid !== proyectoActivo()) return;
        lector = { pid: pid, docs: docs === null ? null : docs.map(function (d) { return { id: d && d.id, codigo: d && d.codigo, paginas: d && d.paginas, retirado: !!(d && d.retirado) }; }) };
        render();
    }

    function boton(texto, clase, accion) {
        const b = el('button', 'ap-btn ' + clase, texto);
        b.type = 'button';
        b.addEventListener('click', accion);
        return b;
    }

    function topes() {
        const d = (estado && estado.descripcion) || {};
        return { min: typeof d.minimo === 'number' ? d.minimo : DESC_MIN, max: typeof d.maximo === 'number' ? d.maximo : DESC_MAX };
    }

    /** Frase del contador de la descripción (la misma en el panel, el alta y la edición): cuánto falta para el mínimo,
     *  cuántos caracteres hay (con el máximo) o cuántos sobran. */
    function textoContadorDescripcion(n, min, max) {
        if (n > max) return 'Sobran ' + (n - max) + ': el máximo es ' + max;
        if (n < min) return 'Faltan ' + (min - n) + ' para el mínimo de ' + min;
        return n + ' caracteres (máximo ' + max + ')';
    }

    function textoContador(n) {
        const t = topes();
        return textoContadorDescripcion(n, t.min, t.max);
    }

    /** Línea con el origen de la descripción vigente (null si no hay origen registrado). */
    function lineaOrigen() {
        const t = textoOrigenDescripcion(estado && estado.descripcion ? estado.descripcion.origen : null, lector.pid === proyectoActivo() ? lector.docs : null);
        return t ? el('p', 'ap-card-texto ap-origen', t) : null;
    }

    /** El texto es igual al guardado (sin espacios de los extremos): no hay nada que guardar. */
    function sinCambios(texto) {
        return vista.texto !== null && vista.texto !== undefined && String(texto).trim() === String(vista.texto).trim();
    }

    function tarjetaDescripcion() {
        const t = topes();
        const c = el('div', 'ap-card ap-card-descripcion');
        c.appendChild(el('div', 'ap-card-titulo', vista.editando ? 'Descripción del sistema' : 'Falta la descripción'));
        c.appendChild(el('p', 'ap-card-texto', 'Contá en pocas líneas qué hace el sistema, cómo se usa y qué pasa si falla. Se necesitan al menos ' + t.min + ' caracteres.'));
        if (vista.editando) { const o = lineaOrigen(); if (o) c.appendChild(o); }
        const area = el('textarea', 'ap-textarea');
        area.rows = 9;
        area.setAttribute('aria-label', 'Descripción del sistema');
        area.value = vista.borrador !== null ? vista.borrador : (vista.texto || '');
        c.appendChild(area);
        const contador = el('div', 'ap-contador');
        contador.setAttribute('aria-live', 'polite');
        c.appendChild(contador);
        const filaBotones = el('div', 'ap-fila');
        const guardar = boton('Guardar descripción', 'ap-btn-primario', function () { guardarDescripcion(area.value); });
        const sinCamb = el('p', 'ap-card-texto ap-sin-cambios');
        sinCamb.id = 'ap-sin-cambios';
        guardar.setAttribute('aria-describedby', 'ap-sin-cambios');
        filaBotones.appendChild(guardar);
        if (!vista.editando && puedeVerLector(estado) && lecturaHabilitada(estado)) {
            filaBotones.appendChild(boton('Proponer desde un manual', 'ap-btn-secundario ap-btn-proponer', function () {
                if (window.LectorManual && typeof window.LectorManual.abrir === 'function') window.LectorManual.abrir(proyectoActivo(), { objetivo: 'descripcion' });
            }));
        }
        if (vista.editando) filaBotones.appendChild(boton('Cancelar', 'ap-btn-secundario', function () { vista.editando = false; vista.borrador = null; vista.aviso = null; render(); }));
        c.appendChild(filaBotones);
        c.appendChild(sinCamb);
        const actualizar = function () {
            const n = contarRecortado(area.value);
            contador.textContent = textoContador(n);
            contador.classList.toggle('ap-contador-mal', n > t.max);
            guardar.disabled = vista.ocupado || n === 0 || n > t.max || sinCambios(area.value);
            sinCamb.textContent = n > 0 && n <= t.max && sinCambios(area.value) ? 'No hay cambios para guardar.' : '';
        };
        area.addEventListener('input', function () { vista.borrador = area.value; actualizar(); });
        actualizar();
        return c;
    }

    function tarjetaConsentimiento() {
        const k = estado.consentimiento;
        const c = el('div', 'ap-card ap-card-consentimiento');
        c.appendChild(el('div', 'ap-card-titulo', 'Falta el consentimiento'));
        const origenCons = lineaOrigen();
        if (origenCons) c.appendChild(origenCons);
        if (k.dado) c.appendChild(el('p', 'ap-card-texto', 'El texto cambió desde la última vez que aceptaste. Leelo de nuevo.'));
        c.appendChild(el('p', 'ap-card-texto ap-pre', k.texto || ''));
        const fila = el('div', 'ap-fila');
        const b = boton('Acepto para este proyecto', 'ap-btn-primario', function () { darConsentimiento(); });
        b.disabled = vista.ocupado;
        fila.appendChild(b);
        c.appendChild(fila);
        return c;
    }

    function fechaCorta(iso) {
        const d = new Date(iso);
        return isNaN(d.getTime()) ? '' : d.toLocaleDateString('es-AR');
    }

    function tarjetaListo() {
        const k = estado.consentimiento;
        const c = el('div', 'ap-card ap-card-listo');
        c.appendChild(el('div', 'ap-card-titulo', disponible(estado) ? 'Listo para correr' : 'Descripción y consentimiento al día'));
        const texto = vista.texto || '';
        const previa = Array.from(texto).slice(0, PREVIA_CHARS).join('') + (contarCaracteres(texto) > PREVIA_CHARS ? '…' : '');
        c.appendChild(el('p', 'ap-card-texto ap-previa', previa));
        c.appendChild(el('div', 'ap-meta', estado.descripcion.chars + ' caracteres'));
        const origenListo = lineaOrigen();
        if (origenListo) c.appendChild(origenListo);
        const f0 = el('div', 'ap-fila');
        const botonClasificar = boton(vista.corriendo ? 'Clasificando…' : 'Clasificar', 'ap-btn-primario ap-btn-clasificar', function () { clasificar(); });
        botonClasificar.disabled = !disponible(estado) || vista.ocupado || vista.corriendo;
        f0.appendChild(botonClasificar);
        c.appendChild(f0);
        const f1 = el('div', 'ap-fila');
        const editar = boton('Editar', 'ap-btn-secundario', function () { vista.editando = true; vista.borrador = null; vista.aviso = null; render(); });
        editar.disabled = vista.ocupado || vista.corriendo;
        f1.appendChild(editar);
        c.appendChild(f1);
        const quien = k.usuario ? ' por ' + k.usuario : '';
        const cuando = fechaCorta(k.en);
        c.appendChild(el('p', 'ap-card-texto ap-consent-linea', 'Se envía al proveedor de IA; aceptado' + (cuando ? ' el ' + cuando : '') + quien));
        const f2 = el('div', 'ap-fila');
        const retirar = boton('Retirar consentimiento', 'ap-btn-secundario', function () { retirarConsentimiento(); });
        retirar.disabled = vista.ocupado || vista.corriendo;
        f2.appendChild(retirar);
        c.appendChild(f2);
        return c;
    }

    function detalles(clase, titulo, hijos) {
        const d = el('details', 'ap-detalles ' + clase);
        d.appendChild(el('summary', 'ap-detalles-titulo', titulo));
        hijos.forEach(function (h) { d.appendChild(h); });
        return d;
    }

    function listaDeTextos(textos) {
        const ul = el('ul', 'ap-lista');
        textos.forEach(function (t) { ul.appendChild(el('li', 'ap-card-texto', t)); });
        return ul;
    }

    /** Una respuesta del recorrido: la pregunta, lo que se eligió, el fundamento y la cita textual. El código queda chico, para rastrear. */
    function filaRespuesta(r) {
        const f = el('div', 'ap-resp');
        f.appendChild(el('div', 'ap-resp-titulo ap-resp-pregunta', r.enunciado || r.id));
        const resp = el('div', 'ap-resp-respuesta');
        resp.appendChild(el('span', 'ap-resp-etiqueta', r.etiqueta));
        resp.appendChild(el('span', 'ap-resp-codigo', ' · ' + r.id + (r.opcion ? ' / ' + r.opcion : '')));
        f.appendChild(resp);
        if (r.fundamento) f.appendChild(el('p', 'ap-card-texto', r.fundamento));
        if (r.cita) f.appendChild(el('blockquote', 'ap-resp-cita', r.cita));
        return f;
    }

    /** «3 preguntas sin dato en la descripción», plegado: adentro cuáles son, por su enunciado. */
    function detalleSinDato(sinDato) {
        const d = el('details', 'ap-sindato');
        d.appendChild(el('summary', 'ap-sindato-titulo', tituloSinDato(sinDato.length)));
        const ul = el('ul', 'ap-lista');
        sinDato.forEach(function (q) {
            const li = el('li', 'ap-card-texto');
            li.appendChild(el('span', '', q.enunciado || q.id));
            if (q.enunciado) li.appendChild(el('span', 'ap-resp-codigo', ' · ' + q.id));
            ul.appendChild(li);
        });
        d.appendChild(ul);
        return d;
    }

    /** Resultado de la corrida. Siempre un borrador: lo que sale del modelo no se aplica solo. */
    function tarjetaResultado() {
        const k = vista.corrida;
        const c = el('div', 'ap-card ap-card-resultado');
        c.appendChild(el('div', 'ap-card-titulo', 'Resultado'));
        if (k.resultado === 'propuesta') {
            c.appendChild(el('div', 'ap-resultado-categoria', 'Categoría ' + k.categoria));
        } else {
            c.appendChild(el('div', 'ap-resultado-categoria ap-resultado-humano', 'Requiere revisión humana'));
            const frase = fraseDePisoYTecho(k.piso, k.techo);
            if (frase) c.appendChild(el('p', 'ap-card-texto', 'El sistema no pudo decidir solo: ' + frase + '.'));
            else if (k.categoria) c.appendChild(el('p', 'ap-card-texto', 'Lo más cercano que encontró es la categoría ' + k.categoria + ', pero no alcanza para proponerla.'));
        }
        c.appendChild(el('div', 'ap-leyenda-borrador', 'Borrador pendiente de QA'));
        const sha = estado && estado.descripcion ? estado.descripcion.sha256 : null;
        if (k.huella && sha && k.huella !== sha) c.appendChild(el('p', 'ap-card-texto ap-meta ap-corrida-anterior', 'Corrida con una descripción anterior'));
        const avisoGuia = avisoDeVersionGuia(k);
        if (avisoGuia) c.appendChild(el('p', 'ap-card-texto ap-meta ap-corrida-otra-guia', avisoGuia));
        const rec = recorridoEnPalabras(k.respuestas, k.textos);
        const n = rec.respondidas.length;
        const pasos = [];
        rec.respondidas.forEach(function (r) { pasos.push(filaRespuesta(r)); });
        if (rec.sinDato.length) pasos.push(detalleSinDato(rec.sinDato));
        if (pasos.length) c.appendChild(detalles('ap-recorrido', tituloDelRecorrido(n), pasos));
        if (k.avisos.length) c.appendChild(detalles('ap-avisos', 'Avisos (' + k.avisos.length + ')', [listaDeTextos(k.avisos.map(function (a) { return a.mensaje; }))]));
        if (k.faltantes.length) c.appendChild(detalles('ap-faltantes', 'Datos faltantes (' + k.faltantes.length + ')', [listaDeTextos(k.faltantes.map(function (q) { const e = enunciadoDePregunta(q, k.textos); return e ? e + ' La descripción no lo dice.' : 'Pregunta ' + q + ': la descripción no lo dice.'; }))]));
        if (!k.decision && !vista.confirmacion) {
            if (puedeDecidir(k, sha, vista.corridas)) c.appendChild(zonaDecision(k));
            else {   // corrida para leer: la persona sale con «Cerrar»
                const fila = el('div', 'ap-fila');
                fila.appendChild(boton('Cerrar', 'ap-btn-secundario ap-btn-cerrar', function () { vista.corrida = null; vista.formulario = null; vista.aviso = null; render(); }));
                c.appendChild(fila);
            }
        }
        // Los pasos crudos del árbol de decisión (con los códigos internos de la guía) quedan al final y plegados: la
        // lectura de siempre es la lista de respuestas en palabras de más arriba.
        if (k.recorrido.length) c.appendChild(detalles('ap-detalle-tecnico', 'Detalle técnico (códigos de la guía)', [listaDeTextos(k.recorrido)]));
        return c;
    }

    /** Aviso de que la descripción guardada ya no es la de la última corrida. */
    function tarjetaCambio() {
        const c = el('div', 'ap-card ap-card-cambio');
        c.appendChild(el('div', 'ap-card-titulo', 'La descripción cambió desde la última corrida'));
        c.appendChild(el('p', 'ap-card-texto', 'Las corridas anteriores se hicieron con el texto de antes. La categoría ya decidida no se toca.'));
        const f = el('div', 'ap-fila');
        const b = boton('Volver a clasificar', 'ap-btn-primario ap-btn-reclasificar', function () { clasificar(); });
        b.disabled = !disponible(estado) || vista.ocupado || vista.corriendo;
        f.appendChild(b);
        c.appendChild(f);
        return c;
    }

    /** Sección plegada con una fila por corrida (las que da el servidor, hasta 50). */
    function tarjetaCorridas() {
        const lista = vista.corridas;
        const d = el('details', 'ap-detalles ap-corridas');
        d.open = vista.listaAbierta;
        d.appendChild(el('summary', 'ap-detalles-titulo', 'Corridas anteriores (' + lista.length + ')'));
        const abierta = vista.corrida && vista.corrida.id;
        lista.forEach(function (c) {
            const b = boton(resumenDeCorrida(c), 'ap-corrida-fila' + (c.id === abierta ? ' ap-corrida-abierta' : ''), function () { abrirCorrida(c.id); });
            if (c.id === abierta) b.setAttribute('aria-current', 'true');
            b.disabled = vista.ocupado || vista.corriendo;
            d.appendChild(b);
        });
        d.addEventListener('toggle', function () { vista.listaAbierta = d.open; });
        return d;
    }

    function tarjetaError() {
        const e = vista.corrida.error;
        const c = el('div', 'ap-card ap-card-error');
        c.appendChild(el('div', 'ap-card-titulo', 'No se pudo clasificar'));
        c.appendChild(el('p', 'ap-card-texto', e.texto));
        const f = el('div', 'ap-fila');
        if (e.reintentar) f.appendChild(boton('Reintentar', 'ap-btn-primario ap-btn-reintentar', function () { vista.corrida = null; clasificar(); }));
        f.appendChild(boton('Volver', 'ap-btn-secundario', function () { vista.corrida = null; render(); }));
        c.appendChild(f);
        return c;
    }

    // ── Decisión humana (aceptar, modificar, rechazar) y cambio manual de la categoría ──

    const CATEGORIAS = ['1', '3', '4', '5'];

    /** Texto del contador de un motivo según lo escrito. */
    function textoContadorMotivo(n, obligatorio) {
        if (n > 500) return n + ' caracteres: el máximo es 500 (sobran ' + (n - 500) + ')';
        if (obligatorio && n < 10) return n + ' de 10 caracteres como mínimo (faltan ' + (10 - n) + ')';
        return n + ' de 500 caracteres como máximo' + (obligatorio ? '' : ' (opcional)');
    }

    /** La categoría del proyecto tal como la mostró el último estado cargado (null = sin categoría). Es lo que se manda como «lo que viste». */
    function categoriaVigenteVista() {
        const c = estado && estado.categoria;
        return c && typeof c.vigente === 'string' && c.vigente.trim() !== '' ? c.vigente : null;
    }

    /**
     * Formulario de categoría y motivo. Opciones: f (objeto con categoria y motivo, se va llenando), conCategoria, obligatorio,
     * boton (texto), clase (clase extra del botón), etiqueta(f) (texto dinámico del botón), hoy(categoria) (línea de comparación),
     * bloqueo(f) (true = no se puede enviar), onEnviar(f), onCancelar().
     */
    function formularioMotivo(o) {
        const f = o.f;
        const c = el('div', 'ap-formulario');
        let select = null;
        if (o.conCategoria) {
            select = el('select', 'ap-select-categoria');
            select.setAttribute('aria-label', 'Categoría GAMP');
            const vacia = el('option', '', 'Elegí una categoría');
            vacia.value = '';
            select.appendChild(vacia);
            CATEGORIAS.forEach(function (n) { const op = el('option', '', 'GAMP ' + n); op.value = n; select.appendChild(op); });
            select.value = f.categoria || '';
            c.appendChild(select);
        }
        const hoy = o.hoy ? el('p', 'ap-card-texto ap-cambio') : null;
        if (hoy) c.appendChild(hoy);
        const area = el('textarea', 'ap-textarea ap-motivo');
        area.rows = 3;
        area.setAttribute('aria-label', 'Motivo');
        area.value = f.motivo || '';
        c.appendChild(area);
        const contador = el('div', 'ap-contador ap-contador-motivo');
        contador.setAttribute('aria-live', 'polite');
        c.appendChild(contador);
        const fila = el('div', 'ap-fila');
        const enviar = boton(o.boton, 'ap-btn-primario ap-btn-enviar' + (o.clase ? ' ' + o.clase : ''), function () { o.onEnviar(f); });
        const cancelar = boton('Cancelar', 'ap-btn-secundario ap-btn-cancelar', function () { o.onCancelar(); });
        cancelar.disabled = vista.ocupado;
        fila.appendChild(enviar);
        fila.appendChild(cancelar);
        c.appendChild(fila);
        const actualizar = function () {
            const m = validarMotivo(f.motivo, o.obligatorio);
            contador.textContent = textoContadorMotivo(m.n, o.obligatorio);
            contador.classList.toggle('ap-contador-mal', !m.ok);
            if (hoy) hoy.textContent = f.categoria ? o.hoy(f.categoria) : '';
            if (o.etiqueta) enviar.textContent = o.etiqueta(f);
            enviar.disabled = vista.ocupado || !m.ok || (!!o.conCategoria && !f.categoria) || (o.bloqueo ? o.bloqueo(f) : false);
        };
        if (select) select.addEventListener('change', function () { f.categoria = select.value; actualizar(); });
        area.addEventListener('input', function () { f.motivo = area.value; actualizar(); });
        actualizar();
        return c;
    }

    /** Los tres botones de la decisión, o el formulario de «Modificar» / «Rechazar» si la persona ya eligió uno. */
    function zonaDecision(k) {
        const f = vista.formulario;
        if (f && f.tipo === 'modificar') {
            return formularioMotivo({
                f: f, conCategoria: true, obligatorio: true, boton: 'Guardar decisión',
                etiqueta: function (x) { return hayQueConfirmar(categoriaVigenteVista(), x.categoria) ? 'Continuar' : 'Guardar decisión'; },
                onEnviar: function (x) { decidir('modificada', x.categoria, x.motivo); },
                onCancelar: function () { vista.formulario = null; vista.aviso = null; render(); }
            });
        }
        if (f && f.tipo === 'rechazar') {
            return formularioMotivo({
                f: f, conCategoria: false, obligatorio: false, boton: 'Confirmar rechazo',
                onEnviar: function (x) { decidir('rechazada', null, x.motivo); },
                onCancelar: function () { vista.formulario = null; vista.aviso = null; render(); }
            });
        }
        const z = el('div', 'ap-decision');
        z.appendChild(el('div', 'ap-resp-titulo', 'Tu decisión'));
        const fila = el('div', 'ap-fila');
        const aceptar = boton('Aceptar', 'ap-btn-primario ap-btn-aceptar', function () { decidir('aceptada', k.categoria, ''); });
        aceptar.disabled = vista.ocupado || !puedeAceptar(k);
        const modificar = boton('Modificar', 'ap-btn-secundario ap-btn-modificar', function () { vista.formulario = { tipo: 'modificar', categoria: '', motivo: '' }; vista.aviso = null; render(); });
        modificar.disabled = vista.ocupado;
        const rechazar = boton('Rechazar', 'ap-btn-secundario ap-btn-rechazar', function () { vista.formulario = { tipo: 'rechazar', categoria: '', motivo: '' }; vista.aviso = null; render(); });
        rechazar.disabled = vista.ocupado;
        fila.appendChild(aceptar);
        fila.appendChild(modificar);
        fila.appendChild(rechazar);
        z.appendChild(fila);
        if (!puedeAceptar(k)) z.appendChild(el('p', 'ap-card-texto ap-meta', 'No hay una categoría propuesta: elegí una con «Modificar».'));
        return z;
    }

    /** «Hoy: GAMP 3 → pasaría a GAMP 4»: la categoría ya está decidida, así que cambiarla pide confirmar con un motivo. */
    function tarjetaConfirmar() {
        const k = vista.confirmacion;
        const c = el('div', 'ap-card ap-card-confirmar');
        c.appendChild(el('div', 'ap-card-titulo', 'Confirmá el cambio'));
        c.appendChild(el('p', 'ap-card-texto ap-cambio', fraseDeCambio(k.vigente, k.categoria)));
        c.appendChild(el('p', 'ap-card-texto', 'El proyecto ya tiene una categoría. Para cambiarla hace falta un motivo de 10 a 500 caracteres.'));
        c.appendChild(formularioMotivo({
            f: k, conCategoria: false, obligatorio: true, boton: 'Confirmar cambio', clase: 'ap-btn-confirmar',
            onEnviar: function (x) { decidir(x.decision, x.categoria, x.motivo, x); },
            onCancelar: function () { vista.confirmacion = null; vista.aviso = null; render(); }
        }));
        return c;
    }

    /** Qué se decidió, quién, cuándo y por qué. */
    function tarjetaDecidida() {
        const k = vista.corrida;
        const c = el('div', 'ap-card ap-card-decidida');
        c.appendChild(el('div', 'ap-card-titulo', 'Decidida'));
        c.appendChild(el('div', 'ap-resultado-categoria ap-decidida-que', textoDeDecision(k)));
        const cuando = k.decisionEn ? fechaCorta(k.decisionEn) : '';
        const quien = k.decisionUsuario ? 'Por ' + k.decisionUsuario : '';
        const linea = quien + (cuando ? (quien ? ' el ' : 'El ') + cuando : '');
        if (linea) c.appendChild(el('div', 'ap-meta', linea));
        if (k.decisionMotivo) c.appendChild(el('p', 'ap-card-texto ap-decidida-motivo', 'Motivo: ' + k.decisionMotivo));
        const fila = el('div', 'ap-fila');
        fila.appendChild(boton('Cerrar', 'ap-btn-secundario ap-btn-cerrar', function () { vista.corrida = null; vista.aviso = null; render(); }));
        c.appendChild(fila);
        return c;
    }

    /** La categoría del proyecto según el servidor, cuando hay una decisión vigente; desde acá se cambia a mano. */
    function tarjetaCategoria() {
        const cat = estado.categoria;
        const c = el('div', 'ap-card ap-card-categoria');
        c.appendChild(el('div', 'ap-card-titulo', 'Categoría del proyecto'));
        c.appendChild(el('div', 'ap-resultado-categoria ap-categoria-valor', cat.vigente || 'Sin definir'));
        const cuando = cat.decidida_en ? fechaCorta(cat.decidida_en) : '';
        const quien = cat.decidida_por ? 'Definida por ' + cat.decidida_por : 'Definida';
        c.appendChild(el('div', 'ap-meta', quien + (cuando ? ' el ' + cuando : '')));
        const f = vista.formulario;
        if (f && f.tipo === 'cambiar') {
            c.appendChild(formularioMotivo({
                f: f, conCategoria: true, obligatorio: true, boton: 'Cambiar categoría',
                hoy: function (n) { const v = categoriaVigenteVista(); return v === null ? '' : (v === 'GAMP ' + n ? 'La categoría ya es ' + v + '.' : fraseDeCambio(v, n)); },
                bloqueo: function (x) { return categoriaVigenteVista() === 'GAMP ' + x.categoria; },
                onEnviar: function (x) { cambiarCategoria(x); },
                onCancelar: function () { vista.formulario = null; vista.aviso = null; render(); }
            }));
        } else {
            const fila = el('div', 'ap-fila');
            const cambiar = boton('Cambiar categoría', 'ap-btn-secundario ap-btn-cambiar', function () { vista.formulario = { tipo: 'cambiar', categoria: '', motivo: '' }; vista.aviso = null; render(); });
            cambiar.disabled = vista.ocupado || vista.corriendo;
            fila.appendChild(cambiar);
            c.appendChild(fila);
        }
        return c;
    }

    /** Pone en la pantalla de siempre (la ficha del sistema) la categoría que quedó en el servidor. */
    function aplicarEnPantalla(categoria, origen, info) {
        if (typeof window.aplicarCategoriaGampDelServidor !== 'function') return;
        window.aplicarCategoriaGampDelServidor(categoria, Object.assign({ origen: origen || null }, info || {}));
    }

    /** Con una decisión vigente manda el servidor: la ficha del sistema muestra su categoría y no se edita desde ahí. */
    function reconciliarPantalla() {
        const c = estado && estado.categoria;
        if (!c || !c.origen) return;
        aplicarEnPantalla(c.vigente, c.origen, { decidida_por: c.decidida_por, decidida_en: c.decidida_en });
    }

    // ── Llamadas al servidor ──────────────────────────────────────────────

    function proyectoActivo() {
        return window.ValidationSuite && ValidationSuite.projects && ValidationSuite.projects.getActiveId();
    }

    /** Mensaje para quien usa el panel según lo que contestó el servidor (null = sin respuesta o sesión vencida). */
    function mensajeDeEscritura(r) {
        if (!r) return 'No hubo respuesta del servidor o se venció la sesión. Lo que escribiste sigue acá; probá de nuevo.';
        if (r.status === 404) return MSG_SIN_SERVIDOR;
        if (r.status === 403) return 'No tenés permiso para hacer esto en este proyecto.';
        if (r.status === 429) return 'Hay demasiados pedidos seguidos. Esperá un momento y probá de nuevo.';
        if (r.status === 400 && r.data && r.data.reason === 'version_distinta') return 'El texto del consentimiento cambió. Leelo de nuevo y aceptá otra vez.';
        if (r.status === 400 && r.data && typeof r.data.error === 'string') return r.data.error;
        return 'No se pudo completar. Probá de nuevo.';
    }

    /** Hace un pedido de escritura: bloquea los botones mientras tanto y deja el aviso si falla. Devuelve true si salió bien. */
    async function escribir(metodo, subruta, cuerpo) {
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!pid || !S || typeof S.agentes !== 'function') { vista.aviso = mensajeDeEscritura(null); render(); return false; }
        vista.ocupado = true; vista.aviso = null; render();
        let r = null;
        try { r = await S.agentes(pid, metodo, subruta, cuerpo); } catch (e) { r = null; }
        vista.ocupado = false;
        const bien = !!(r && r.status === 200 && r.data && r.data.ok);
        vista.versionCambio = !bien && !!(r && r.status === 400 && r.data && r.data.reason === 'version_distinta');
        if (!bien) vista.aviso = mensajeDeEscritura(r);
        return bien;
    }

    async function guardarDescripcion(texto) {
        const limpio = String(texto).trim();   // el servidor guarda el texto sin espacios en los extremos
        if (limpio === '' || contarCaracteres(limpio) > topes().max) return;
        const pid = proyectoActivo(), mia = vista;
        vista.borrador = texto;
        const bien = await escribir('PUT', '/descripcion', { descripcion_sistema: limpio });
        if (vista !== mia || proyectoActivo() !== pid) { render(); return; }   // mientras se guardaba se pasó a otro proyecto
        if (bien) { vista.editando = false; vista.borrador = null; vista.texto = limpio; vista.huella = null; vista.aviso = null; await refresh(); return; }
        render();
    }

    async function darConsentimiento() {
        const bien = await escribir('POST', '/agentes/consentimiento', { version: estado.consentimiento.version_actual });
        if (bien) { await refresh(); return; }
        render();
        if (vista.versionCambio) { vista.versionCambio = false; refresh(); }   // la versión del texto cambió: se vuelve a pedir el texto vigente
    }

    async function retirarConsentimiento() {
        const bien = await escribir('DELETE', '/agentes/consentimiento');
        if (bien) { await refresh(); return; }
        render();
    }

    /** Corre el clasificador sobre la descripción guardada. Una sola corrida a la vez (bandera `corriendo`). */
    async function clasificar() {
        if (vista.corriendo || !disponible(estado)) return;
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        const mia = vista;
        if (!pid || !S || typeof S.agentes !== 'function') { mia.corrida = { id: null, resultado: null, decision: null, error: mensajeDeError(null, null) }; render(); return; }
        const huella = estado.descripcion ? estado.descripcion.sha256 : null;
        mia.corriendo = true; mia.aviso = null; mia.corrida = null; mia.formulario = null; mia.confirmacion = null; render();
        let r = null;
        try { r = await S.agentes(pid, 'POST', '/agentes/clasificador-gamp', {}, TOPE_CORRIDA_MS); } catch (e) { r = null; }
        if (vista !== mia) return;   // mientras tanto se pasó a otro proyecto: nada de esto es de la pantalla actual
        mia.corriendo = false;
        let corrida = null;
        try { if (r && r.status === 200 && r.data && r.data.ok) corrida = corridaDesdeRespuesta(r.data); } catch (e) { corrida = null; }
        if (corrida) corrida.huella = huella;
        else corrida = { id: null, resultado: null, decision: null, error: mensajeDeError(r ? r.status : null, r ? r.data : null) };
        await cargarCorridas();   // con la corrida nueva ya en la lista, así se sabe si es la última con propuesta
        if (vista !== mia) return;
        mia.corrida = corrida;
        render();
        refresh(true);   // la última corrida del estado cambió; la lista ya se trajo arriba
    }

    /** Si la última corrida espera decisión y la pantalla no tiene ninguna, trae la corrida completa para mostrarla. */
    async function cargarCorridaPendiente() {
        const id = corridaPendiente(estado);
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!id || descripcionCambio(estado) || vista.corrida || vista.corriendo || !pid || !S || typeof S.agentes !== 'function') return;
        const mio = pedido, mia = vista;
        let r = null;
        try { r = await S.agentes(pid, 'GET', '/agentes/corridas/' + encodeURIComponent(id)); } catch (e) { r = null; }
        if (mio !== pedido || vista !== mia || mia.corrida || mia.corriendo) return;
        const c = r && r.status === 200 && r.data && r.data.ok ? corridaDesdeRespuesta(r.data) : null;
        if (!c) return;
        mia.corrida = c;
        render();
    }

    let pedidoLista = 0;

    /** Trae la lista de corridas del proyecto (sin la salida) y redibuja. Sin lista, las tarjetas se arreglan sin ella. */
    async function cargarCorridas() {
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!pid || !S || typeof S.agentes !== 'function' || !estado || estado.permitido !== true) return;
        const mio = ++pedidoLista, mia = vista;
        let r = null;
        try { r = await S.agentes(pid, 'GET', '/agentes/corridas?agente=clasificador_gamp'); } catch (e) { r = null; }
        if (mio !== pedidoLista || vista !== mia) return;
        mia.corridas = r && r.status === 200 && r.data && r.data.ok && Array.isArray(r.data.corridas) ? corridasDeGampi(r.data.corridas) : null;
        render();
    }

    /** Abre una corrida de la lista (completa, con su recorrido) en la tarjeta de resultado. */
    async function abrirCorrida(id) {
        if (vista.ocupado || vista.corriendo) return;
        const mia = vista;
        await traerCorrida(id, mia);
        if (vista !== mia) return;
        mia.formulario = null; mia.confirmacion = null; mia.aviso = null;
        render();
    }

    /** Pide el texto de la descripción cuando hace falta (para la vista previa y para editar). Nunca lo registra. */
    async function cargarTexto() {
        const d = estado && estado.descripcion;
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!d || !d.presente || !pid || !S || typeof S.agentes !== 'function') return;
        if (vista.texto !== null && vista.huella === d.sha256) return;
        const mio = pedido;
        let r = null;
        try { r = await S.agentes(pid, 'GET', '/descripcion'); } catch (e) { r = null; }
        if (mio !== pedido || !r || r.status !== 200 || !r.data || !r.data.ok) return;
        vista.texto = r.data.descripcion || '';
        vista.huella = r.data.sha256 || d.sha256;
        render();
    }

    /** Trae la corrida completa (con su decisión) y la deja en la vista. */
    async function traerCorrida(id, mia) {
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!id || !pid || !S || typeof S.agentes !== 'function') return;
        let r = null;
        try { r = await S.agentes(pid, 'GET', '/agentes/corridas/' + encodeURIComponent(id)); } catch (e) { r = null; }
        if (vista !== mia) return;
        const c = r && r.status === 200 && r.data && r.data.ok ? corridaDesdeRespuesta(r.data) : null;
        if (c) mia.corrida = c;
    }

    /**
     * Manda la decisión de la persona sobre la corrida que tiene a la vista. Si ya hay una categoría decidida y la nueva es
     * otra, primero pasa por la tarjeta de confirmación (con motivo). `categoria_vigente_vista` es lo que la persona vio.
     */
    async function decidir(decision, categoria, motivo, confirmacion) {
        if (vista.ocupado || vista.corriendo || !vista.corrida || !vista.corrida.id) return;
        const mia = vista, k = vista.corrida, pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        const visto = confirmacion ? confirmacion.vigente : categoriaVigenteVista();
        if (decision !== 'rechazada' && !confirmacion && hayQueConfirmar(visto, categoria)) {
            mia.formulario = null; mia.aviso = null;
            mia.confirmacion = { decision: decision, categoria: String(categoria), motivo: String(motivo || ''), vigente: visto };
            render();
            return;
        }
        if (!pid || !S || typeof S.agentes !== 'function') { mia.aviso = mensajeDeDecision(null, null).texto; render(); return; }
        const cuerpo = cuerpoDeDecision({ decision: decision, categoria: categoria, motivo: motivo, vista: visto, confirmar: !!confirmacion });
        mia.ocupado = true; mia.aviso = null; render();
        let r = null;
        try { r = await S.agentes(pid, 'POST', '/agentes/corridas/' + encodeURIComponent(k.id) + '/decision', cuerpo); } catch (e) { r = null; }
        if (vista !== mia) return;   // mientras tanto se pasó a otro proyecto
        mia.ocupado = false;
        if (r && r.status === 200 && r.data && r.data.ok) {
            mia.formulario = null; mia.confirmacion = null;
            k.decision = r.data.decision; k.categoriaFinal = r.data.categoria_final || null;   // por si no se puede releer la corrida
            if (r.data.gamp_category) aplicarEnPantalla(r.data.gamp_category, r.data.gamp_origen, { decidida_en: new Date().toISOString() });
            await traerCorrida(k.id, mia);
            if (vista !== mia) return;
            render();
            await refresh();   // la última corrida y la categoría vigente cambiaron
            return;
        }
        const m = mensajeDeDecision(r ? r.status : null, r ? r.data : null);
        mia.aviso = m.texto;
        if (m.accion === 'recargar_categoria') {
            await refresh();   // trae la categoría de ahora; la comparación que sigue es contra esa
            if (vista !== mia) return;
            const ahora = estado && estado.categoria ? categoriaVigenteVista() : m.vigente;
            mia.formulario = null;
            mia.confirmacion = decision !== 'rechazada' && hayQueConfirmar(ahora, categoria)
                ? { decision: decision, categoria: String(categoria), motivo: String(motivo || ''), vigente: ahora } : null;
        } else if (m.accion === 'recargar_corrida') {
            mia.formulario = null; mia.confirmacion = null;
            await traerCorrida(k.id, mia);
            if (vista !== mia) return;
            await refresh();
            if (vista !== mia) return;
        }
        render();
    }

    /** Cambio manual de la categoría (sin corrida): motivo obligatorio; el servidor la compara con la que la persona vio. */
    async function cambiarCategoria(f) {
        if (vista.ocupado) return;
        const mia = vista, pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!pid || !S || typeof S.agentes !== 'function') { mia.aviso = mensajeDeDecision(null, null).texto; render(); return; }
        const cuerpo = { categoria: String(f.categoria), motivo: String(f.motivo).trim(), categoria_vigente_vista: categoriaVigenteVista() };
        mia.ocupado = true; mia.aviso = null; render();
        let r = null;
        try { r = await S.agentes(pid, 'POST', '/agentes/categoria', cuerpo); } catch (e) { r = null; }
        if (vista !== mia) return;
        mia.ocupado = false;
        if (r && r.status === 200 && r.data && r.data.ok) {
            mia.formulario = null;
            if (r.data.gamp_category) aplicarEnPantalla(r.data.gamp_category, r.data.gamp_origen || 'manual_panel', { decidida_en: new Date().toISOString() });
            render();
            await refresh();
            return;
        }
        const m = mensajeDeDecision(r ? r.status : null, r ? r.data : null);
        mia.aviso = m.texto;
        if (m.accion === 'recargar_categoria') { await refresh(); if (vista !== mia) return; }   // la comparación se rehace con la categoría de ahora
        render();
    }

    // ── Dibujo ────────────────────────────────────────────────────────────

    function etapaActual() {
        const doc = typeof window.vsDocumentoAbierto === 'function' ? window.vsDocumentoAbierto() : null;
        return etapaDeDocumento(doc);
    }

    function render() {
        // Solo se oculta si el usuario no tiene permiso (o no hay estado): apagado o sin clave se explican en el panel.
        if (!estado || estado.permitido !== true) { panel.hidden = true; sincronizarConEditor(); return; }
        panel.hidden = false;
        evaluarReglaAncho();   // el editor pudo abrirse antes de que llegara el estado
        sincronizarConEditor();
        const agente = agenteDeEtapa(etapaActual());
        if (!agente) {
            const sinAgente = [];
            if (puedeVerLector(estado)) sinAgente.push(bloqueLector());   // Reedi primero en las tres ramas
            sinAgente.push(el('p', 'ap-vacio', 'Esta etapa no tiene agente'));
            body.replaceChildren.apply(body, sinAgente);
            return;
        }
        const nodos = [];
        const paso = calcularPaso(estado, vista);
        const apagado = !disponible(estado);
        if (paso === 'no_disponible' || apagado) nodos.push(tarjetaNoDisponible(estado.motivo_no));
        if (vista.aviso) { const a = el('p', 'ap-aviso', vista.aviso); a.setAttribute('role', 'alert'); nodos.push(a); }
        if (apagado) {
            // Sin agentes (apagados o sin clave) no hay nada que preparar: ni descripción, ni consentimiento, ni clasificar.
            // Las corridas anteriores, si el proyecto las tiene, se siguen pudiendo leer.
            if (vista.corridas && vista.corridas.length) nodos.push(tarjetaCorridas());
        } else if (paso !== 'no_disponible') {
            if (descripcionCambio(estado) && !vista.editando && (paso === 'listo' || paso === 'resultado' || paso === 'decidida' || paso === 'error')) nodos.push(tarjetaCambio());
            if (paso === 'sin_descripcion' || vista.editando) nodos.push(tarjetaDescripcion());
            else if (paso === 'sin_consentimiento') nodos.push(tarjetaConsentimiento());
            else if (paso === 'error') nodos.push(tarjetaError());
            else if (paso === 'resultado' || paso === 'decidida') {
                nodos.push(tarjetaResultado());
                if (paso === 'decidida') nodos.push(tarjetaDecidida());
                else if (vista.confirmacion) nodos.push(tarjetaConfirmar());
            }
            else nodos.push(tarjetaListo());
            if (estado.categoria && estado.categoria.origen) nodos.push(tarjetaCategoria());
            if (vista.corridas && vista.corridas.length) nodos.push(tarjetaCorridas());
        }
        // Una propuesta esperando decisión abre a Gampi (una vez por proyecto; después manda la persona).
        if (paso === 'resultado' && !vista.autoAbierto) { vista.autoAbierto = true; if (!vista.abierto) vista.abierto = agente.id; }
        // Orden: Reedi primero (el manual va antes que la categoría) y Gampi después.
        const bloques = [];
        if (puedeVerLector(estado)) bloques.push(bloqueLector());
        bloques.push(bloqueAgente(agente, estadoDeGampi(estado, vista), nodos, 'ap-bloque-gampi'));
        // Si el foco estaba en la cabecera de un bloque, vuelve a la cabecera del mismo bloque tras redibujar.
        const activo = document.activeElement;
        const antes = activo && activo.classList && activo.classList.contains('ap-bloque-cab') && activo.closest('.ap-bloque') ? activo.closest('.ap-bloque').getAttribute('data-agente') : null;
        body.replaceChildren.apply(body, bloques);
        if (antes) { const nuevo = body.querySelector('[data-agente="' + antes + '"] .ap-bloque-cab'); if (nuevo) nuevo.focus(); }
    }

    /** Vuelve a pedir el estado al servidor y redibuja. */
    async function refresh(sinLista) {
        if (!panel) return;
        const mio = ++pedido;
        let r = null;
        const pid = proyectoActivo();
        try {
            const S = window.VS && VS.Storage;
            if (pid && S && typeof S.agentes === 'function') r = await S.agentes(pid, 'GET', '/agentes/estado');
        } catch (e) { r = null; }
        if (mio !== pedido) return;   // llegó otra respuesta más nueva
        if (pid !== vistaPid) { vista = vistaNueva(); vistaPid = pid; }   // otro proyecto: nada del anterior queda a la vista
        estado = (r && r.status === 200 && r.data && r.data.ok) ? r.data : null;
        render();
        reconciliarPantalla();
        cargarTexto();
        cargarCorridaPendiente();
        cargarLector();
        if (sinLista !== true) cargarCorridas();   // `sinLista`: quien llama ya trajo la lista
    }

    function init() {
        panel = document.getElementById('agentsPanel');
        if (!panel) return;
        body = document.getElementById('agentsPanelBody');
        btn = document.getElementById('btnToggleAgents');
        btn.addEventListener('click', alternar);
        window.addEventListener('vs:documento-abierto', function () { alCambiarEditor(); if (estado) render(); });
        window.addEventListener('vs:documento-cerrado', alCambiarEditor);
        // Un guardado de la ficha terminó y el servidor dice con qué categoría quedó el proyecto: si hay una decisión, manda el servidor.
        window.addEventListener('vs:categoria-gamp', function (ev) {
            const d = ev && ev.detail;
            if (!d || !d.origen || d.projectId !== proyectoActivo()) return;
            aplicarEnPantalla(d.categoria, d.origen);
            const c = estado && estado.categoria;
            if (!c || c.vigente !== d.categoria || c.origen !== d.origen) refresh();   // la leyenda y la tarjeta se ponen al día
        });
        // El diálogo del Lector avisa cuando trae la lista (con los manuales) o cuando cambió algo (sin lista: se vuelve a pedir).
        window.addEventListener('vs:lector-manuales', function (ev) {
            const d = ev && ev.detail;
            if (!d || d.projectId !== proyectoActivo()) return;
            cargarLector(Array.isArray(d.documentos) ? d.documentos : undefined);
        });
        setCollapsed(isCollapsedPref());
        avisarDescripcionNoGuardada();
        avisarFichaNoGuardada();
        refresh();
    }

    /** El alta del proyecto no pudo guardar la descripción: la marca (solo «1») se lee una vez y se borra. */
    function avisarDescripcionNoGuardada() {
        let marca = null;
        try { marca = sessionStorage.getItem('smartValidation.avisoDescripcion'); sessionStorage.removeItem('smartValidation.avisoDescripcion'); } catch (e) { marca = null; }
        if (marca === '1' && typeof window.showNotification === 'function') {
            window.showNotification('El proyecto se creó, pero la descripción no se guardó. Cargala desde el panel de Agentes o al editar el proyecto.', 'warning', 9000);
        }
    }

    /** El alta del proyecto no pudo guardar los datos de la ficha: la marca (solo «1») se lee una vez y se borra. */
    function avisarFichaNoGuardada() {
        let marca = null;
        try { marca = sessionStorage.getItem('smartValidation.avisoFicha'); sessionStorage.removeItem('smartValidation.avisoFicha'); } catch (e) { marca = null; }
        if (marca === '1' && typeof window.showNotification === 'function') {
            window.showNotification('El proyecto se creó, pero no se pudieron guardar los datos de la ficha. Cargalos desde la ficha.', 'warning', 9000);
        }
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.AgentsPanel = {
        refresh: refresh,
        cerrar: function () { if (panel && !panel.classList.contains('collapsed')) setCollapsed(true); },
        abrir: function () { if (panel && panel.classList.contains('collapsed')) { setCollapsed(false); cederEspacio(); } }
    };
})();
