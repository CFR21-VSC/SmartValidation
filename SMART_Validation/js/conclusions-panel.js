/* ════════════════════════════════════════════════════════════════════════
   conclusions-panel.js — Panel derecho de conclusiones (solo lectura)

   Muestra en el margen derecho las conclusiones ya escritas del proyecto, de
   cada protocolo, carpeta y prueba, en el mismo orden jerárquico que el árbol
   de la izquierda. Se puede ocultar para recuperar el espacio; la preferencia
   se recuerda en este navegador.

   No guarda ni modifica nada: lee las variables de logica-modular.js
   (projectData, protocols, groups, tests) y se vuelve a dibujar cada vez que
   esa lógica redibuja el árbol o el área de trabajo.
   ════════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    const STORAGE_KEY = 'smartValidation.conclusionsPanel.collapsed';
    const ANCHO_MIN_DOCUMENTO = 700;   // si el área de trabajo queda más angosta, abrir un panel cierra el otro

    let panel, body, countBadge;
    let renderQueued = false;

    function isCollapsedPref() {
        try { return localStorage.getItem(STORAGE_KEY) !== '0'; } catch (e) { return true; }
    }

    function setCollapsed(collapsed) {
        panel.classList.toggle('collapsed', collapsed);
        const btn = document.getElementById('btnToggleConclusions');
        if (btn) btn.title = collapsed ? 'Mostrar conclusiones' : 'Ocultar conclusiones';
        try { localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0'); } catch (e) { /* sin storage: no se recuerda */ }
        btn && btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        if (!collapsed) { render(); cederEspacio(); }
    }

    /** Si al abrir este panel el área de trabajo queda muy angosta, se cierra el panel Agentes. */
    function cederEspacio() {
        setTimeout(function () {
            if (panel.classList.contains('collapsed')) return;
            const main = document.querySelector('.app-main');
            if (main && main.getBoundingClientRect().width < ANCHO_MIN_DOCUMENTO) window.AgentsPanel && AgentsPanel.cerrar();
        }, 320);   // después de la transición de ancho
    }

    function resultClass(resultado) {
        const r = String(resultado || '').toUpperCase();
        if (r === 'NO PASA') return 'cp-res-fail';
        if (r === 'PASA CON OBSERVACIONES') return 'cp-res-obs';
        if (r === 'PASA') return 'cp-res-ok';
        return 'cp-res-na';
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    /** Una tarjeta de conclusión. `level`: project | protocol | folder | test. */
    function card(level, levelLabel, name, item, onClick, isCurrent) {
        const c = el('div', 'cp-card cp-' + level + (isCurrent ? ' cp-current' : ''));
        const head = el('div', 'cp-card-head');
        head.appendChild(el('span', 'cp-level', levelLabel));
        if (item.resultado) head.appendChild(el('span', 'cp-res ' + resultClass(item.resultado), item.resultado));
        c.appendChild(head);
        c.appendChild(el('div', 'cp-name', name));
        // textContent: la conclusión es texto libre del usuario, nunca se interpreta como HTML.
        c.appendChild(el('div', 'cp-text', item.conclusion));
        if (onClick) {
            c.classList.add('cp-clickable');
            c.title = 'Ir a esta prueba';
            c.addEventListener('click', onClick);
        }
        return c;
    }

    function hasConclusion(item) {
        return !!(item && typeof item.conclusion === 'string' && item.conclusion.trim());
    }

    function render() {
        renderQueued = false;
        if (!panel) return;

        // Variables de logica-modular.js; si todavía no cargó, no hay nada que mostrar.
        const proj   = (typeof projectData !== 'undefined' && projectData) || {};
        const protos = (typeof protocols   !== 'undefined' && protocols)   || [];
        const grps   = (typeof groups      !== 'undefined' && groups)      || [];
        const tsts   = (typeof tests       !== 'undefined' && tests)       || [];
        const currentTestId = (typeof activeTestId !== 'undefined') ? activeTestId : null;

        const frag = document.createDocumentFragment();
        let count = 0;

        if (hasConclusion(proj)) {
            frag.appendChild(card('project', 'Proyecto', 'Conclusión del proyecto', proj));
            count++;
        }

        const addGroup = (g) => {
            if (hasConclusion(g)) {
                frag.appendChild(card('folder', 'Carpeta', g.name || '(sin nombre)', g));
                count++;
            }
            tsts.filter(t => t.groupId === g.id).forEach(addTest);
        };
        const addTest = (t) => {
            if (!hasConclusion(t)) return;
            const go = (typeof selectTest === 'function') ? () => selectTest(t.id) : null;
            frag.appendChild(card('test', 'Prueba', t.name || '(sin nombre)', t, go, t.id === currentTestId));
            count++;
        };

        protos.forEach(p => {
            if (hasConclusion(p)) {
                frag.appendChild(card('protocol', 'Protocolo', p.name || '(sin nombre)', p));
                count++;
            }
            grps.filter(g => g.protocolId === p.id).forEach(addGroup);
        });
        // Carpetas sin protocolo y pruebas sin carpeta (proyectos viejos o datos sueltos).
        const protoIds = new Set(protos.map(p => p.id));
        const groupIds = new Set(grps.map(g => g.id));
        grps.filter(g => !protoIds.has(g.protocolId)).forEach(addGroup);
        tsts.filter(t => !groupIds.has(t.groupId)).forEach(addTest);

        body.textContent = '';
        if (count === 0) {
            body.appendChild(el('p', 'cp-empty',
                'Todavía no hay conclusiones. Aparecen acá a medida que se finalizan pruebas, carpetas, protocolos o el proyecto.'));
        } else {
            body.appendChild(frag);
        }
        countBadge.textContent = count ? String(count) : '';
        countBadge.hidden = !count;
    }

    function scheduleRender() {
        if (renderQueued || !panel) return;
        renderQueued = true;
        // Colapsado no se dibuja la lista, pero el contador de la pestaña sí se mantiene al día.
        requestAnimationFrame(render);
    }

    /** Redibuja el panel cada vez que la lógica principal redibuja árbol o área de trabajo. */
    function hook(name) {
        const original = window[name];
        if (typeof original !== 'function' || original.__cpHooked) return;
        const wrapped = function () {
            const out = original.apply(this, arguments);
            scheduleRender();
            return out;
        };
        wrapped.__cpHooked = true;
        window[name] = wrapped;
    }

    function init() {
        panel = document.getElementById('conclusionsPanel');
        if (!panel) return;
        body = document.getElementById('conclusionsPanelBody');
        countBadge = document.getElementById('conclusionsPanelCount');

        document.getElementById('btnToggleConclusions')
            .addEventListener('click', () => setCollapsed(!panel.classList.contains('collapsed')));

        hook('renderTests');
        hook('renderWorkArea');

        setCollapsed(isCollapsedPref());
        render();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.ConclusionsPanel = { refresh: scheduleRender };
})();
