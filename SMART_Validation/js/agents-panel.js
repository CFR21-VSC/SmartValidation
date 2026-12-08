/* ════════════════════════════════════════════════════════════════════════
   agents-panel.js — Panel derecho «Agentes»

   Gemelo del panel de Conclusiones: franja plegable en el margen derecho. Según
   la etapa del proyecto (la del documento abierto en el editor, o «inicio» si no
   hay ninguno) muestra el agente que ayuda en esa etapa. El panel solo se ve si
   el usuario puede usar agentes en este proyecto; si los agentes están apagados
   o falta la clave del proveedor, se ve con el aviso «No disponible».

   Tarjetas: aviso de disponibilidad, descripción del sistema, consentimiento por proyecto, «Clasificar» y resultado
   (o error) de la corrida. El resultado es siempre un borrador pendiente de QA: la decisión humana es de la tarea siguiente.
   Con los agentes apagados (o sin clave) la descripción y el consentimiento se pueden cargar igual:
   solo queda bloqueado el botón de clasificar (disponible(estado)). Nada se guarda sin que la persona
   apriete el botón; la descripción nunca va a la consola, a una dirección ni al almacenamiento local.
   ════════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    const STORAGE_KEY = 'smartValidation.agentsPanel.collapsed';
    const ANCHO_MIN_DOCUMENTO = 700;   // si el área de trabajo queda más angosta, abrir un panel cierra el otro
    const SVG_NS = 'http://www.w3.org/2000/svg';

    const AGENTES = [
        { id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }
    ];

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

    function vistaNueva() {
        return { corrida: null, corriendo: false, versionCambio: false, editando: false, borrador: null, texto: null, huella: null, aviso: null, ocupado: false };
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

    /**
     * Una única forma interna para una corrida, venga del POST (respuesta nueva: {corrida_id, resultado, ...salida}) o del
     * GET /agentes/corridas/{id} ({corrida: {id, resultado, decision, salida_json: {...salida}}}). Devuelve null si no hay datos.
     * {id, resultado, categoria, piso, techo, recorrido[], respuestas[], faltantes[], avisos[{codigo, mensaje}], decision, huella, error}
     */
    function corridaDesdeRespuesta(data) {
        if (!data || typeof data !== 'object') return null;
        const guardada = data.corrida && typeof data.corrida === 'object' ? data.corrida : null;
        let id, salida, decision = null, huella = null;
        if (guardada) { id = guardada.id; salida = guardada.salida_json || {}; decision = guardada.decision || null; huella = guardada.entrada_sha256 || null; }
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
            avisos: lista(salida.avisos).map(function (a) { return { codigo: a && a.codigo ? String(a.codigo) : '', mensaje: a && a.mensaje ? String(a.mensaje) : '' }; }),
            decision: decision, huella: huella,
            error: resultado.indexOf('error_') === 0 ? mensajeDeError(200, { resultado: resultado }) : null
        };
    }

    /** Id de la última corrida si espera decisión (propuesta o derivación sin decisión); si no, null. */
    function corridaPendiente(est) {
        const u = est && est.ultima_corrida;
        if (!u || u.decision || !u.id) return null;
        return (u.resultado === 'propuesta' || u.resultado === 'requiere_humano') ? u.id : null;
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

    /** Avatar del agente: círculo con una figura geométrica simple (tres barras escalonadas para Gampi). */
    function avatarSvg(agente) {
        const svg = svgEl('svg', { viewBox: '0 0 36 36', width: 36, height: 36, 'aria-hidden': 'true', focusable: 'false' });
        svg.setAttribute('class', 'ap-avatar-svg ' + agente.clase);
        svg.appendChild(svgEl('circle', { cx: 18, cy: 18, r: 17, fill: 'none', stroke: 'currentColor', 'stroke-width': 1, opacity: 0.4 }));
        [[9, 8], [15.5, 13], [22, 18]].forEach(function (b) {
            svg.appendChild(svgEl('rect', { x: b[0], y: 27 - b[1], width: 5, height: b[1], rx: 1, fill: 'currentColor' }));
        });
        return svg;
    }

    // ── Preferencia de plegado ────────────────────────────────────────────

    function isCollapsedPref() {
        try { return localStorage.getItem(STORAGE_KEY) !== '0'; } catch (e) { return true; }
    }

    function setCollapsed(collapsed) {
        panel.classList.toggle('collapsed', collapsed);
        btn.title = collapsed ? 'Mostrar agentes' : 'Ocultar agentes';
        btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        try { localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0'); } catch (e) { /* sin storage: no se recuerda */ }
    }

    /** Si al abrir este panel el área de trabajo queda muy angosta, se cierra Conclusiones. */
    function cederEspacio() {
        setTimeout(function () {
            if (panel.classList.contains('collapsed')) return;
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
        if (abrir) cederEspacio();
    }

    // ── Tarjetas (una función cada una; las siguientes tareas agregan las suyas) ──

    function cabeceraAgente(agente) {
        const c = el('div', 'ap-agente');
        const av = el('div', 'ap-avatar');
        av.appendChild(avatarSvg(agente));
        c.appendChild(av);
        const textos = el('div', 'ap-textos');
        textos.appendChild(el('div', 'ap-nombre', agente.nombre));
        textos.appendChild(el('div', 'ap-linea', agente.linea));
        c.appendChild(textos);
        return c;
    }

    function tarjetaNoDisponible(motivo) {
        const c = el('div', 'ap-card ap-nodisponible');
        c.appendChild(el('div', 'ap-card-titulo', 'No disponible'));
        c.appendChild(el('p', 'ap-card-texto', MOTIVOS_NO[motivo] || MOTIVO_GENERICO));
        return c;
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

    /** Texto del contador según lo escrito: cuánto falta, cuánto sobra o «va bien». */
    function textoContador(n) {
        const t = topes();
        if (n > t.max) return n + ' caracteres: el máximo es ' + t.max + ' (sobran ' + (n - t.max) + ')';
        if (n < t.min) return n + ' de ' + t.min + ' caracteres (faltan ' + (t.min - n) + ')';
        return n + ' de ' + t.min + ' caracteres';
    }

    function tarjetaDescripcion() {
        const t = topes();
        const c = el('div', 'ap-card ap-card-descripcion');
        c.appendChild(el('div', 'ap-card-titulo', vista.editando ? 'Descripción del sistema' : 'Falta la descripción'));
        c.appendChild(el('p', 'ap-card-texto', 'Contá en pocas líneas qué hace el sistema, cómo se usa y qué pasa si falla. Se necesitan al menos ' + t.min + ' caracteres.'));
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
        filaBotones.appendChild(guardar);
        if (vista.editando) filaBotones.appendChild(boton('Cancelar', 'ap-btn-secundario', function () { vista.editando = false; vista.borrador = null; vista.aviso = null; render(); }));
        c.appendChild(filaBotones);
        const actualizar = function () {
            const n = contarRecortado(area.value);
            contador.textContent = textoContador(n);
            contador.classList.toggle('ap-contador-mal', n > t.max);
            guardar.disabled = vista.ocupado || n === 0 || n > t.max;
        };
        area.addEventListener('input', function () { vista.borrador = area.value; actualizar(); });
        actualizar();
        return c;
    }

    function tarjetaConsentimiento() {
        const k = estado.consentimiento;
        const c = el('div', 'ap-card ap-card-consentimiento');
        c.appendChild(el('div', 'ap-card-titulo', 'Falta el consentimiento'));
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

    /** Una respuesta del recorrido: pregunta, respuesta del modelo, fundamento y la cita textual de la descripción. */
    function filaRespuesta(r) {
        const f = el('div', 'ap-resp');
        f.appendChild(el('div', 'ap-resp-titulo', String(r.pregunta_id || '?') + ' — ' + String(r.opcion || '').replace(/_/g, ' ')));
        if (r.fundamento) f.appendChild(el('p', 'ap-card-texto', String(r.fundamento)));
        if (r.cita) f.appendChild(el('blockquote', 'ap-resp-cita', String(r.cita)));
        return f;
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
        if (k.huella && estado && estado.descripcion && estado.descripcion.sha256 && k.huella !== estado.descripcion.sha256) {
            c.appendChild(el('p', 'ap-card-texto ap-meta', 'La descripción cambió después de esta corrida.'));
        }
        if (k.decision) c.appendChild(el('p', 'ap-card-texto ap-meta', 'Decisión registrada: ' + k.decision + '.'));
        const n = k.respuestas.length;
        const pasos = [];
        k.respuestas.forEach(function (r) { pasos.push(filaRespuesta(r)); });
        if (k.recorrido.length) {
            pasos.push(el('div', 'ap-resp-titulo ap-recorrido-pasos', 'Cómo se llegó'));
            pasos.push(listaDeTextos(k.recorrido));
        }
        if (pasos.length) c.appendChild(detalles('ap-recorrido', 'Recorrido (' + n + (n === 1 ? ' pregunta)' : ' preguntas)'), pasos));
        if (k.avisos.length) c.appendChild(detalles('ap-avisos', 'Avisos (' + k.avisos.length + ')', [listaDeTextos(k.avisos.map(function (a) { return a.mensaje; }))]));
        if (k.faltantes.length) c.appendChild(detalles('ap-faltantes', 'Datos faltantes (' + k.faltantes.length + ')', [listaDeTextos(k.faltantes.map(function (q) { return 'Pregunta ' + q + ': la descripción no lo dice.'; }))]));
        // Acá irá la decisión humana (aceptar, modificar, rechazar): tarea siguiente.
        return c;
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
        if (vista !== mia || proyectoActivo() !== pid) return;   // mientras se guardaba se pasó a otro proyecto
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
        mia.corriendo = true; mia.aviso = null; mia.corrida = null; render();
        let r = null;
        try { r = await S.agentes(pid, 'POST', '/agentes/clasificador-gamp', {}, TOPE_CORRIDA_MS); } catch (e) { r = null; }
        if (vista !== mia) return;   // mientras tanto se pasó a otro proyecto: nada de esto es de la pantalla actual
        mia.corriendo = false;
        let corrida = null;
        if (r && r.status === 200 && r.data && r.data.ok) corrida = corridaDesdeRespuesta(r.data);
        if (corrida) corrida.huella = huella;
        else corrida = { id: null, resultado: null, decision: null, error: mensajeDeError(r ? r.status : null, r ? r.data : null) };
        mia.corrida = corrida;
        render();
        refresh();   // la última corrida del estado cambió
    }

    /** Si la última corrida espera decisión y la pantalla no tiene ninguna, trae la corrida completa para mostrarla. */
    async function cargarCorridaPendiente() {
        const id = corridaPendiente(estado);
        const pid = proyectoActivo();
        const S = window.VS && VS.Storage;
        if (!id || vista.corrida || vista.corriendo || !pid || !S || typeof S.agentes !== 'function') return;
        const mio = pedido, mia = vista;
        let r = null;
        try { r = await S.agentes(pid, 'GET', '/agentes/corridas/' + encodeURIComponent(id)); } catch (e) { r = null; }
        if (mio !== pedido || vista !== mia || mia.corrida || mia.corriendo) return;
        const c = r && r.status === 200 && r.data && r.data.ok ? corridaDesdeRespuesta(r.data) : null;
        if (!c) return;
        mia.corrida = c;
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

    // ── Dibujo ────────────────────────────────────────────────────────────

    function etapaActual() {
        const doc = typeof window.vsDocumentoAbierto === 'function' ? window.vsDocumentoAbierto() : null;
        return etapaDeDocumento(doc);
    }

    function render() {
        // Solo se oculta si el usuario no tiene permiso (o no hay estado): apagado o sin clave se explican en el panel.
        if (!estado || estado.permitido !== true) { panel.hidden = true; return; }
        panel.hidden = false;
        const agente = agenteDeEtapa(etapaActual());
        if (!agente) {
            body.replaceChildren(el('p', 'ap-vacio', 'Esta etapa no tiene agente'));
            return;
        }
        const nodos = [cabeceraAgente(agente)];
        const paso = calcularPaso(estado, vista);
        if (paso === 'no_disponible' || !disponible(estado)) nodos.push(tarjetaNoDisponible(estado.motivo_no));
        if (vista.aviso) { const a = el('p', 'ap-aviso', vista.aviso); a.setAttribute('role', 'alert'); nodos.push(a); }
        if (paso !== 'no_disponible') {
            if (paso === 'sin_descripcion' || vista.editando) nodos.push(tarjetaDescripcion());
            else if (paso === 'sin_consentimiento') nodos.push(tarjetaConsentimiento());
            else if (paso === 'error') nodos.push(tarjetaError());
            else if (paso === 'resultado' || paso === 'decidida') nodos.push(tarjetaResultado());
            else nodos.push(tarjetaListo());
        }
        body.replaceChildren.apply(body, nodos);
    }

    /** Vuelve a pedir el estado al servidor y redibuja. */
    async function refresh() {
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
        cargarTexto();
        cargarCorridaPendiente();
    }

    function init() {
        panel = document.getElementById('agentsPanel');
        if (!panel) return;
        body = document.getElementById('agentsPanelBody');
        btn = document.getElementById('btnToggleAgents');
        btn.addEventListener('click', alternar);
        window.addEventListener('vs:documento-abierto', function () { if (estado) render(); });
        setCollapsed(isCollapsedPref());
        refresh();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.AgentsPanel = {
        refresh: refresh,
        cerrar: function () { if (panel && !panel.classList.contains('collapsed')) setCollapsed(true); },
        abrir: function () { if (panel && panel.classList.contains('collapsed')) { setCollapsed(false); cederEspacio(); } }
    };
})();
