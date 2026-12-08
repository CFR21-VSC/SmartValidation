/* ════════════════════════════════════════════════════════════════════════
   agents-panel.js — Panel derecho «Agentes»

   Gemelo del panel de Conclusiones: franja plegable en el margen derecho. Según
   la etapa del proyecto (la del documento abierto en el editor, o «inicio» si no
   hay ninguno) muestra el agente que ayuda en esa etapa. El panel solo se ve si
   el usuario puede usar agentes en este proyecto; si los agentes están apagados
   o falta la clave del proveedor, se ve con el aviso «No disponible».

   Esta primera versión es el esqueleto: cabecera del agente y aviso de
   disponibilidad. Las tarjetas de trabajo se agregan debajo, una función cada una.
   No guarda nada en el servidor y nunca muestra ni registra la descripción del sistema.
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

    let panel, body, btn;
    let estado = null;        // última respuesta de /agentes/estado (data), o null si el panel no corresponde
    let pedido = 0;           // número del último pedido, para descartar respuestas viejas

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

    // ── Dibujo ────────────────────────────────────────────────────────────

    function etapaActual() {
        const doc = typeof window.vsDocumentoAbierto === 'function' ? window.vsDocumentoAbierto() : null;
        return etapaDeDocumento(doc);
    }

    function render() {
        // Solo se oculta si el usuario no tiene permiso (o no hay estado): apagado o sin clave se explican en el panel.
        if (!estado || estado.permitido !== true) { panel.hidden = true; return; }
        panel.hidden = false;
        body.textContent = '';
        const agente = agenteDeEtapa(etapaActual());
        if (!agente) {
            body.appendChild(el('p', 'ap-vacio', 'Esta etapa no tiene agente'));
            return;
        }
        body.appendChild(cabeceraAgente(agente));
        if (estado.puede !== true) {
            body.appendChild(tarjetaNoDisponible(estado.motivo_no));
            return;
        }
        // Acá van las tarjetas de trabajo del agente (descripción, consentimiento, corrida, resultado, decisión).
    }

    /** Vuelve a pedir el estado al servidor y redibuja. */
    async function refresh() {
        if (!panel) return;
        const mio = ++pedido;
        let r = null;
        try {
            const pid = window.ValidationSuite && ValidationSuite.projects && ValidationSuite.projects.getActiveId();
            const S = window.VS && VS.Storage;
            if (pid && S && typeof S.agentes === 'function') r = await S.agentes(pid, 'GET', '/agentes/estado');
        } catch (e) { r = null; }
        if (mio !== pedido) return;   // llegó otra respuesta más nueva
        estado = (r && r.status === 200 && r.data && r.data.ok) ? r.data : null;
        render();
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
