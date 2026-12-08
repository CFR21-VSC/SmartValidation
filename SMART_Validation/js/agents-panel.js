/* ════════════════════════════════════════════════════════════════════════
   agents-panel.js — Panel derecho «Agentes»

   Gemelo del panel de Conclusiones: franja plegable en el margen derecho. Según
   la etapa del proyecto (la del documento abierto en el editor, o «inicio» si no
   hay ninguno) muestra el agente que ayuda en esa etapa. El panel solo se ve si
   el usuario puede usar agentes en este proyecto; si los agentes están apagados
   o falta la clave del proveedor, se ve con el aviso «No disponible».

   Tarjetas: aviso de disponibilidad, descripción del sistema y consentimiento por proyecto.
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
    const MSG_SIN_SERVIDOR = 'Este proyecto todavía no está en el servidor. Sincronizalo (Subir al servidor) y volvé a abrir el panel.';

    let panel, body, btn;
    let estado = null;        // última respuesta de /agentes/estado (data), o null si el panel no corresponde
    let pedido = 0;           // número del último pedido, para descartar respuestas viejas
    let vista = vistaNueva(); // lo que muestra la pantalla y no es del servidor: borrador, texto cargado, aviso
    let vistaPid = null;      // proyecto al que pertenece la vista

    function vistaNueva() {
        return { corrida: null, editando: false, borrador: null, texto: null, huella: null, aviso: null, ocupado: false };
    }

    /** Cantidad de caracteres como los cuenta el servidor (los de más de 16 bits cuentan uno). */
    function contarCaracteres(texto) {
        return Array.from(String(texto)).length;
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
            if (c.categoria_propuesta || c.propuesta) return 'resultado';
        }
        return 'listo';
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
            const n = contarCaracteres(area.value);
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
        const f1 = el('div', 'ap-fila');
        const editar = boton('Editar', 'ap-btn-secundario', function () { vista.editando = true; vista.borrador = null; vista.aviso = null; render(); });
        editar.disabled = vista.ocupado;
        f1.appendChild(editar);
        c.appendChild(f1);
        const quien = k.usuario ? ' por ' + k.usuario : '';
        const cuando = fechaCorta(k.en);
        c.appendChild(el('p', 'ap-card-texto ap-consent-linea', 'Se envía al proveedor de IA; aceptado' + (cuando ? ' el ' + cuando : '') + quien));
        const f2 = el('div', 'ap-fila');
        const retirar = boton('Retirar consentimiento', 'ap-btn-secundario', function () { retirarConsentimiento(); });
        retirar.disabled = vista.ocupado;
        f2.appendChild(retirar);
        c.appendChild(f2);
        return c;
    }

    // Acá van las tarjetas de «Clasificar», del resultado y de la decisión (tarea siguiente).

    // ── Llamadas al servidor ──────────────────────────────────────────────

    function proyectoActivo() {
        return window.ValidationSuite && ValidationSuite.projects && ValidationSuite.projects.getActiveId();
    }

    /** Mensaje para quien usa el panel según lo que contestó el servidor (null = sin respuesta o sesión vencida). */
    function mensajeDeError(r) {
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
        if (!pid || !S || typeof S.agentes !== 'function') { vista.aviso = mensajeDeError(null); render(); return false; }
        vista.ocupado = true; vista.aviso = null; render();
        let r = null;
        try { r = await S.agentes(pid, metodo, subruta, cuerpo); } catch (e) { r = null; }
        vista.ocupado = false;
        const bien = !!(r && r.status === 200 && r.data && r.data.ok);
        if (!bien) vista.aviso = mensajeDeError(r);
        return bien;
    }

    async function guardarDescripcion(texto) {
        if (contarCaracteres(texto) > topes().max) return;
        vista.borrador = texto;
        const bien = await escribir('PUT', '/descripcion', { descripcion_sistema: texto });
        if (bien) { vista.editando = false; vista.texto = texto.trim(); vista.huella = null; vista.aviso = null; await refresh(); return; }
        render();
    }

    async function darConsentimiento() {
        const bien = await escribir('POST', '/agentes/consentimiento', { version: estado.consentimiento.version_actual });
        if (bien) { await refresh(); return; }
        render();
        if (vista.aviso && /cambió/.test(vista.aviso)) refresh();   // la versión del texto cambió: se vuelve a pedir el texto vigente
    }

    async function retirarConsentimiento() {
        const bien = await escribir('DELETE', '/agentes/consentimiento');
        if (bien) { await refresh(); return; }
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
            else nodos.push(tarjetaListo());   // listo, y por ahora también resultado, decidida y error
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
