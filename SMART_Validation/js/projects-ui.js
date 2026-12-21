/* ====================================================================
   PROJECTS UI - modal + button + top-bar chip para multi-proyecto.
   Depende de VS.projects (projects-manager.js).
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    // El almacenamiento del servidor vive en window.VS (storage-server.js), NO en ValidationSuite: antes el selector no lo veía
    // y nunca listaba los proyectos del servidor (solo las copias locales de cada navegador).
    const _storage = () => (global.VS && global.VS.Storage) || null;
    if (!VS.projects) {
        console.error('[projects-ui] VS.projects no esta cargado.');
        return;
    }

    // IDs ya sincronizados al servidor en esta sesión — evita re-pushear en cada
    // apertura del modal y previene ráfagas de POSTs grandes (HTTP 429 en Railway).
    const _syncedThisSession = new Set();

    function escapeHtml(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    // Valor dentro de una cadena JS entre comillas simples dentro de un atributo HTML (onclick="f('...')"):
    // primero escapa para JS y despues para HTML (el navegador decodifica el atributo antes de ejecutarlo).
    function escapeJsAttr(v) {
        const js = String(v == null ? '' : v)
            .replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/"/g, '\\x22')
            .replace(/\n/g, '\\n').replace(/\r/g, '\\r').replace(/</g, '\\x3c').replace(/>/g, '\\x3e');
        return escapeHtml(js);
    }

    function relativeTime(iso) {
        if (!iso) return 'nunca';
        const then = new Date(iso).getTime();
        const now = Date.now();
        const diff = Math.max(0, now - then);
        const m = Math.floor(diff / 60000);
        if (m < 1) return 'recien';
        if (m < 60) return 'hace ' + m + ' min';
        const h = Math.floor(m / 60);
        if (h < 24) return 'hace ' + h + ' h';
        const d = Math.floor(h / 24);
        if (d < 30) return 'hace ' + d + ' día' + (d > 1 ? 's' : '');
        return new Date(iso).toLocaleDateString('es-AR');
    }

    // ============== RENDER ==============
    async function refresh() {
        const modal = document.getElementById('modalProyectos');
        if (!modal) return;
        const container = modal.querySelector('#projGrid');
        const headerStats = modal.querySelector('#projStats');
        const activeId = VS.projects.getActiveId();

        try {
            // Paso 1: lista local (IndexedDB) — tiene stats y snapshot frescos
            const localList = await VS.projects.listAll();
            const localMap = new Map(localList.map(p => [p.id, p]));

            // Paso 2: lista del servidor (fuente de verdad) — muestra proyectos de todos los navegadores
            // Se intenta siempre (no gateado por isAvailable), ya que la probe puede no haber
            // completado aún cuando el modal se abre por primera vez.
            let serverList = [];
            let serverError = null;
            if (_storage()) {
                try {
                    if (typeof _storage().listProjectsStrict === 'function') {
                        const sr = await _storage().listProjectsStrict();
                        serverList = sr.projects || [];
                        if (!sr.ok) serverError = sr.status ? ('el servidor respondió ' + sr.status) : 'sin respuesta del servidor';
                    } else {
                        serverList = (await _storage().listProjects()) || [];
                    }
                } catch (_) { serverError = 'sin respuesta del servidor'; }
            }
            console.log('[projects-ui] serverList:', serverList.length, serverList.map(p => p.id + ' ' + p.name));
            console.log('[projects-ui] localList:', localList.length, localList.map(p => p.id + ' ' + p.name));
            const serverIds = new Set(serverList.map(sp => sp.id));

            // Paso 3: unificar — servidor como base, IndexedDB enriquece con stats
            const merged = serverList.map(sp => {
                const local = localMap.get(sp.id);
                if (local) return local; // IndexedDB tiene snapshot completo + stats
                // Solo en servidor: construir entry mínimo para mostrar la card
                return {
                    id: sp.id,
                    name: sp.name || sp.system_name || sp.id,
                    cliente: sp.cliente || '',
                    sistemaCode: '',
                    sistemaName: sp.system_name || '',
                    gampCat: sp.gamp_category || '',
                    stats: { tests: 0, evidences: 0, protocols: 0, packageDocs: 0, sizeKB: 0 },
                    archived: false,
                    lastOpenedAt: sp.updated_at ? new Date(sp.updated_at * 1000).toISOString() : null,
                };
            });

            // Proyectos solo locales (no están en el servidor aún).
            // Se pushean una sola vez por sesión para no saturar Railway (429).
            const localOnly = localList.filter(p => !serverIds.has(p.id));
            if (_storage() && localOnly.length > 0) {
                localOnly
                    .filter(p => p.id && p.snapshot && !_syncedThisSession.has(p.id))
                    .forEach(p => {
                        _syncedThisSession.add(p.id);
                        _storage().syncSnapshot(p.id, p.snapshot, p.name).catch(() => {});
                    });
            }
            const all = [...merged, ...localOnly];

            const activos = all.filter(p => !p.archived);
            const archivados = all.filter(p => p.archived);

            if (headerStats) {
                headerStats.innerHTML =
                    '<span><strong>' + all.length + '</strong> proyecto' + (all.length !== 1 ? 's' : '') + '</span>' +
                    '<span>&middot;</span>' +
                    '<span>' + activos.length + ' activo' + (activos.length !== 1 ? 's' : '') + '</span>' +
                    (archivados.length ? '<span>&middot;</span><span>' + archivados.length + ' archivado' + (archivados.length !== 1 ? 's' : '') + '</span>' : '');
            }

            const cards = all
                .sort((a, b) => new Date(b.lastOpenedAt || 0) - new Date(a.lastOpenedAt || 0))
                .map(p => renderCard(p, activeId))
                .join('');

            const aviso = serverError
                ? '<div style="grid-column:1/-1;background:var(--sv-error-fondo);color:var(--sv-error);border:1px solid var(--sv-error);padding:12px 16px;border-radius:8px;font-size:13px;display:flex;gap:14px;align-items:center;justify-content:space-between;">' +
                  '<span><strong>No se pudo consultar el servidor</strong> (' + escapeHtml(serverError) + '). Esta lista muestra solo copias guardadas en este navegador; puede faltar el proyecto real.</span>' +
                  '<button type="button" onclick="VS.projectsUI.refresh()" style="background:var(--sv-superficie);color:var(--sv-error);border:1px solid var(--sv-error);border-radius:5px;padding:7px 14px;font-weight:700;cursor:pointer;white-space:nowrap;">Reintentar</button></div>'
                : '';
            if (all.length === 0) {
                container.innerHTML = aviso +
                    '<div class="proj-empty">' +
                    '<div class="proj-empty-title">No hay proyectos todavia</div>' +
                    '<div class="proj-empty-text">Crea tu primer proyecto desde el boton <strong>+ Nuevo proyecto</strong> de arriba a la derecha.</div>' +
                    '</div>';
            } else {
                container.innerHTML = aviso + cards;
            }
        } catch (e) {
            container.innerHTML = '<div class="proj-empty"><div class="proj-empty-title">Error</div><div class="proj-empty-text">' + escapeHtml(e.message) + '</div></div>';
        }
    }

    function renderCard(p, activeId) {
        const isActive = (p.id === activeId);
        const stats = p.stats || { tests: 0, evidences: 0, protocols: 0, packageDocs: 0, sizeKB: 0 };
        const archivedBadge = p.archived
            ? '<span class="proj-card-badge proj-badge-archived">Archivado</span>'
            : (isActive ? '<span class="proj-card-badge proj-badge-active">Activo</span>' : '');

        const sistemaLine = (p.sistemaCode || p.sistemaName)
            ? '<div class="proj-card-system">' + escapeHtml(p.sistemaName || '') + ' ' + (p.sistemaCode ? '<code>' + escapeHtml(p.sistemaCode) + '</code>' : '') + '</div>'
            : '<div class="proj-card-system proj-card-empty-line">Sin sistema asignado</div>';

        const clienteLine = p.cliente
            ? '<div class="proj-card-cliente">Cliente: <strong>' + escapeHtml(p.cliente) + '</strong></div>'
            : '';

        const gampBadge = p.gampCat
            ? '<span class="proj-card-gamp">' + escapeHtml(p.gampCat) + '</span>'
            : '';

        const statsLine =
            '<div class="proj-card-stats">' +
            '<span title="Test Cases">TC ' + escapeHtml(stats.tests) + '</span>' +
            '<span title="Evidencias">EV ' + escapeHtml(stats.evidences) + '</span>' +
            '<span title="Documentos en paquete">DOC ' + escapeHtml(stats.packageDocs) + '</span>' +
            '<span title="Tamaño del snapshot">' + escapeHtml(stats.sizeKB) + ' KB</span>' +
            '</div>';

        const openBtn = isActive
            ? '<button class="proj-btn proj-btn-active-state" disabled>&#10003; Abierto</button>'
            : '<button class="proj-btn proj-btn-primary" onclick="handleProjectSwitch(\'' + escapeJsAttr(p.id) + '\')" title="Cerrar el proyecto actual y abrir este">Abrir</button>';

        // Acciones del proyecto
        const deleteBtn = !isActive
            ? '<button class="proj-btn proj-btn-danger" onclick="handleProjectDelete(\'' + escapeJsAttr(p.id) + '\')" title="Eliminar definitivamente">X</button>'
            : '';
        const actions = openBtn +
            '<button class="proj-btn" onclick="handleProjectDuplicate(\'' + escapeJsAttr(p.id) + '\')" title="Crear copia con un nombre nuevo">Duplicar</button>' +
            '<button class="proj-btn" onclick="handleProjectRename(\'' + escapeJsAttr(p.id) + '\')" title="Renombrar">Renombrar</button>' +
            '<button class="proj-btn" onclick="handleProjectExport(\'' + escapeJsAttr(p.id) + '\')" title="Descargar copia de seguridad del proyecto">Exportar</button>' +
            '<button class="proj-btn" onclick="handleProjectArchive(\'' + escapeJsAttr(p.id) + '\', ' + (!p.archived) + ')" title="' + (p.archived ? 'Desarchivar' : 'Archivar') + '">' + (p.archived ? 'Desarchivar' : 'Archivar') + '</button>' +
            deleteBtn;

        return '' +
            '<div class="proj-card ' + (isActive ? 'proj-card-active' : '') + '" data-id="' + escapeHtml(p.id) + '">' +
                '<div class="proj-card-header">' +
                    '<div class="proj-card-name-row">' +
                        '<div class="proj-card-name" title="' + escapeHtml(p.name) + '">' + escapeHtml(p.name) + '</div>' +
                        gampBadge +
                    '</div>' +
                    archivedBadge +
                '</div>' +
                clienteLine +
                sistemaLine +
                statsLine +
                '<div class="proj-card-footer">' +
                    '<span class="proj-card-time">Última edición: ' + relativeTime(p.lastOpenedAt) + '</span>' +
                '</div>' +
                '<div class="proj-card-actions">' +
                    actions +
                '</div>' +
            '</div>';
    }

    // ============== OPEN / CLOSE ==============
    async function openProjectsModal() {
        const modal = document.getElementById('modalProyectos');
        if (!modal) { alert('Modal de proyectos no presente.'); return; }
        await refresh();
        modal.style.display = 'flex';
    }
    function closeProjectsModal() {
        const modal = document.getElementById('modalProyectos');
        if (modal) modal.style.display = 'none';
    }

    // ============== ACCIONES ==============
    async function handleProjectSwitch(id) {
        try { await VS.projects.switchTo(id); }
        catch (e) { alert('Error abriendo proyecto: ' + e.message); }
    }

    async function handleProjectDownload(id) {
        try {
            await VS.projects.downloadFromServer(id);
            await VS.projects.switchTo(id);
        } catch (e) {
            alert('Error restaurando proyecto desde el servidor: ' + e.message);
        }
    }

    // ═══════════════════════════════════════════════════════════════════
    // WIZARD DE CREACIÓN DE PROYECTO (3 pasos)
    // ═══════════════════════════════════════════════════════════════════
    let _wizState = null;
    // Campos opcionales de la ficha del sistema en el paso 1 (clave de armarFichaDeAlta -> id del control).
    const WIZ_CAMPOS_FICHA = {
        planta: 'wizPlanta', area: 'wizArea', proveedor: 'wizProveedor', alojamiento: 'wizAlojamiento',
        dueno_proceso: 'wizDuenoProceso', dueno_sistema: 'wizDuenoSistema', version: 'wizVersion',
        ia_incluye: 'wizIaIncluye', ia_decide: 'wizIaDecide', ia_cambia: 'wizIaCambia', ia_desactivable: 'wizIaDesactivable'
    };
    const WIZ_ROTULOS_FICHA = {
        planta: 'Planta', area: 'Área', proveedor: 'Proveedor', alojamiento: 'Alojamiento', dueno_proceso: 'Dueño del proceso',
        dueno_sistema: 'Dueño del sistema', version: 'Versión del sistema', ia_incluye: '¿Incluye funciones de IA?',
        ia_decide: '¿Decide algo GxP?', ia_cambia: '¿Cambia con el uso?', ia_desactivable: '¿Se puede desactivar?'
    };

    // ── Descripción del sistema (la usan los agentes) ──────────────────
    // Misma cuenta que hace el servidor (agentes/config.py): se cuenta el texto SIN los espacios de los extremos y un
    // emoji vale 1. El texto nunca va a la consola, a la dirección ni al almacenamiento del navegador: viaja solo por
    // PUT/GET /descripcion.
    const DESCRIPCION_MAX = 8000;

    function contarDescripcion(texto) {
        return Array.from(String(texto === null || texto === undefined ? '' : texto).trim()).length;
    }

    const DESCRIPCION_MIN = 200;   // el mínimo que piden los agentes (agentes/config.py)

    /** Frase del contador de la descripción: la misma que usa el panel de Agentes (agents-panel.js). */
    function textoContadorDescripcion(n, min, max) {
        if (n > max) return 'Sobran ' + (n - max) + ': el máximo es ' + max;
        if (n < min) return 'Faltan ' + (min - n) + ' para el mínimo de ' + min;
        return n + ' caracteres (máximo ' + max + ')';
    }

    /** Pone en `idContador` cuántos caracteres hay en `idArea` (y avisa si sobran). `extra(n)` puede sumar una frase. */
    function actualizarContadorDescripcion(idArea, idContador, extra) {
        const area = document.getElementById(idArea), cont = document.getElementById(idContador);
        if (!area || !cont) return;
        const n = contarDescripcion(area.value);
        let t = textoContadorDescripcion(n, DESCRIPCION_MIN, DESCRIPCION_MAX);
        const plus = typeof extra === 'function' ? extra(n) : '';
        if (plus) t += '. ' + plus;
        cont.textContent = t;
        cont.classList.toggle('desc-contador-mal', n > DESCRIPCION_MAX);
    }

    /** Engancha el contador una sola vez (sin atributos en línea: la política de seguridad no los quiere). */
    function enlazarContadorDescripcion(idArea, idContador, extra) {
        const area = document.getElementById(idArea);
        if (!area) return;
        if (!area.dataset.contadorListo) {
            area.dataset.contadorListo = '1';
            area.addEventListener('input', function () { actualizarContadorDescripcion(idArea, idContador, extra); });
        }
        actualizarContadorDescripcion(idArea, idContador, extra);
    }

    function handleProjectNew() {
        openWizard();
    }
    // (export global ya está al final del archivo, no duplicar acá)

    function openWizard() {
        const modal = document.getElementById('modalCrearProyectoWizard');
        if (!modal) { alert('Modal del wizard no presente'); return; }
        // Cerrar el modal de Suite Proyectos si está abierto (sino quedan
        // overlappeados y hay que cerrar manualmente el de atrás).
        const projectsModal = document.getElementById('modalProyectos');
        const wasProjectsOpen = projectsModal && projectsModal.style.display !== 'none';
        if (wasProjectsOpen) projectsModal.style.display = 'none';

        _wizState = {
            step: 1,
            data: { name: '', cliente: '', sistemaCode: '', sistemaName: '', gampCat: '', tipoSistema: '', descripcion: '' },
            folderHandle: null,    // FileSystemDirectoryHandle elegido por el usuario
            folderName: null,      // nombre de la carpeta física (para display y storagePath)
            _projectsModalWasOpen: wasProjectsOpen
        };
        // Detectar modo online/offline y mostrar panel correcto.
        // Si la probe aún no completó, re-probar y actualizar el panel cuando responda.
        const onlineInfo  = document.getElementById('wizOnlineStorageInfo');
        const offlineInfo = document.getElementById('wizOfflineStorageInfo');
        function _applyStorageMode(online) {
            if (onlineInfo)  onlineInfo.style.display  = online ? 'block' : 'none';
            if (offlineInfo) offlineInfo.style.display = online ? 'none'  : 'block';
        }
        const isOnline = _storage() && _storage().isAvailable();
        _applyStorageMode(isOnline);
        // Si aparentemente offline, re-probar una vez para no quedar colgado en el estado inicial
        if (!isOnline && _storage() && typeof _storage().listProjects === 'function') {
            _storage().listProjects().then(list => {
                if (list && list.length >= 0) _applyStorageMode(true);
            }).catch(() => {});
        }

        const campoDescripcion = document.getElementById('wizDescripcion');
        if (campoDescripcion) campoDescripcion.value = '';
        Object.keys(WIZ_CAMPOS_FICHA).forEach(function (k) { const c = document.getElementById(WIZ_CAMPOS_FICHA[k]); if (c) c.value = ''; });
        enlazarContadorDescripcion('wizDescripcion', 'wizDescripcionContador');
        renderWizardStep();
        modal.style.display = 'flex';
        // Focus al primer campo
        setTimeout(() => {
            const n = document.getElementById('wizProjectName');
            // Si la persona ya está escribiendo en otro campo del asistente, el foco inicial no se lo quita
            // (le mandaba el resto de lo tecleado al nombre del proyecto).
            const a = document.activeElement;
            if (n && !(a && a !== n && modal.contains(a) && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))) n.focus();
        }, 100);
    }

    function wizardCancel() {
        if (!confirm('Cancelar la creación del proyecto? Se pierden los datos ingresados.')) return;
        const reopenProjects = _wizState && _wizState._projectsModalWasOpen;
        closeWizard();
        // Si veníamos de Suite Proyectos, volver ahí (mejor UX que dejar al usuario
        // sin contexto tras cancelar).
        if (reopenProjects) {
            setTimeout(() => openProjectsModal(), 100);
        }
    }

    function closeWizard() {
        const modal = document.getElementById('modalCrearProyectoWizard');
        if (modal) modal.style.display = 'none';
        _wizState = null;
    }

    function renderWizardStep() {
        if (!_wizState) return;
        const step = _wizState.step;
        // Activar el step content correcto -- wizStep3 (HTML) es el paso 2 visible
        // (el "Equipo de firmantes" intermedio se eliminó 2026-09-02).
        ['wizStep1', 'wizStep3'].forEach((id, i) => {
            const el = document.getElementById(id);
            if (el) el.style.display = (i + 1 === step) ? 'block' : 'none';
        });
        // Actualizar el stepper visual
        document.querySelectorAll('#modalCrearProyectoWizard .modal-themed-step').forEach(el => {
            const n = parseInt(el.getAttribute('data-step'), 10);
            el.classList.remove('active', 'done');
            if (n < step) el.classList.add('done');
            else if (n === step) el.classList.add('active');
        });
        document.querySelectorAll('#modalCrearProyectoWizard .modal-themed-step-divider').forEach((el, i) => {
            el.classList.toggle('passed', i + 1 < step);
        });
        // Subtitle
        const sub = document.getElementById('wizSubtitle');
        if (sub) {
            const labels = ['Datos del proyecto', 'Confirmar y crear'];
            sub.textContent = 'Paso ' + step + ' de 2 · ' + labels[step - 1];
        }
        // Botones de navegación
        const btnBack = document.getElementById('wizBtnBack');
        const btnNext = document.getElementById('wizBtnNext');
        const btnConfirm = document.getElementById('wizBtnConfirm');
        btnBack.style.display = step > 1 ? '' : 'none';
        btnNext.style.display = step < 2 ? '' : 'none';
        btnConfirm.style.display = step === 2 ? '' : 'none';

        if (step === 2) {
            renderWizardSummary();
        }
    }

    function wizardBack() {
        if (!_wizState || _wizState.step <= 1) return;
        _wizState.step--;
        renderWizardStep();
    }

    function wizardNext() {
        if (!_wizState) return;
        const step = _wizState.step;
        if (step === 1) {
            // Validar y capturar datos
            const name = document.getElementById('wizProjectName').value.trim();
            if (!name) {
                alert('El nombre del proyecto es requerido');
                document.getElementById('wizProjectName').focus();
                return;
            }
            _wizState.data.name = name;
            _wizState.data.cliente = document.getElementById('wizCliente').value.trim();
            _wizState.data.sistemaCode = document.getElementById('wizSistemaCode').value.trim();
            _wizState.data.sistemaName = document.getElementById('wizSistemaName').value.trim();
            _wizState.data.gampCat = document.getElementById('wizGampCat').value;
            _wizState.data.tipoSistema = document.getElementById('wizTipoSistema').value;
            const campoDescripcion = document.getElementById('wizDescripcion');
            const descripcion = campoDescripcion ? campoDescripcion.value.trim() : '';
            if (contarDescripcion(descripcion) > DESCRIPCION_MAX) {
                if (typeof showNotification === 'function') showNotification('La descripción del sistema es muy larga: el máximo es ' + DESCRIPCION_MAX + ' caracteres.', 'warning');
                campoDescripcion.focus();
                return;
            }
            _wizState.data.descripcion = descripcion;   // solo espacios = vacía
            // Datos opcionales de la ficha: se guardan tal cual (el texto y el desplegable); el cuerpo lo arma ficha-logica.js al crear.
            const ficha = {};
            Object.keys(WIZ_CAMPOS_FICHA).forEach(function (k) {
                const c = document.getElementById(WIZ_CAMPOS_FICHA[k]);
                ficha[k] = c ? String(c.value || '').trim() : '';
            });
            _wizState.data.ficha = ficha;
            if (!descripcion && typeof showNotification === 'function') showNotification('Conviene completar la descripción del sistema ahora: los agentes la necesitan.', 'info');
        }
        if (_wizState.step < 2) _wizState.step++;
        renderWizardStep();
    }

    function renderWizardSummary() {
        const d = _wizState.data;
        const sumEl = document.getElementById('wizSummary');
        if (!sumEl) return;
        const rows = [];
        rows.push(['Nombre', escapeHtml(d.name)]);
        if (d.cliente) rows.push(['Cliente', escapeHtml(d.cliente)]);
        if (d.sistemaName) rows.push(['Sistema', escapeHtml(d.sistemaName)]);
        if (d.sistemaCode) rows.push(['Código', '<code>' + escapeHtml(d.sistemaCode) + '</code>']);
        if (d.gampCat) rows.push(['Categoría GAMP', escapeHtml(d.gampCat)]);
        if (d.tipoSistema) rows.push(['Tipo', escapeHtml(d.tipoSistema)]);
        const nDescripcion = contarDescripcion(d.descripcion);
        rows.push(['Descripción', nDescripcion ? nDescripcion + ' caracteres' : 'sin completar (conviene completarla ahora: los agentes la necesitan)']);
        const fichaAlta = d.ficha || {};
        Object.keys(WIZ_ROTULOS_FICHA).forEach(function (k) {
            if (!fichaAlta[k]) return;
            let txt = fichaAlta[k];
            const c = document.getElementById(WIZ_CAMPOS_FICHA[k]);
            if (c && c.tagName === 'SELECT' && c.selectedOptions && c.selectedOptions[0]) txt = c.selectedOptions[0].textContent;
            rows.push([WIZ_ROTULOS_FICHA[k], escapeHtml(txt)]);
        });
        rows.push(['Documentos iniciales', 'HLRA · VP · URS · RA · IRA (5 templates)']);
        sumEl.innerHTML = rows.map(([label, val]) =>
            '<div class="wiz-summary-row"><div class="wiz-summary-label">' + label + '</div><div class="wiz-summary-value">' + val + '</div></div>'
        ).join('');
    }

    async function wizardPickFolder() {
        const FS = VS.ProjectFolderFS;
        if (!FS || !FS.isSupported()) {
            alert('Tu navegador no soporta la selección de carpetas. Usá Chrome 86+.');
            return;
        }
        const nameInput = document.getElementById('wizProjectName');
        const projectName = (nameInput && nameInput.value.trim()) || 'nuevo-proyecto';
        try {
            const btn = document.getElementById('wizFolderBtn');
            if (btn) { btn.disabled = true; btn.textContent = 'Seleccionando…'; }
            // Usamos un projectId temporal — el handle real se guardará en createNew()
            const result = await FS.pickAndSetup('__pending__', projectName);
            _wizState.folderHandle = result.handle;
            _wizState.folderName   = result.folderName;
            const nameEl    = document.getElementById('wizFolderName');
            const previewEl = document.getElementById('wizFolderPreview');
            if (nameEl)    nameEl.textContent = result.folderName;
            if (nameEl)    nameEl.style.cssText = 'font-size:12px;color:var(--sv-bien);font-weight:600;font-style:normal;';
            if (previewEl) previewEl.textContent = result.folderName + '/ai-docs · fuente · fotos · exports';
            if (btn) { btn.disabled = false; btn.textContent = '✓ ' + result.folderName; btn.style.color = 'var(--sv-bien)'; }
        } catch (e) {
            const btn = document.getElementById('wizFolderBtn');
            if (btn) { btn.disabled = false; btn.textContent = 'Elegir carpeta'; }
            if (e.name !== 'AbortError') alert('Error al seleccionar carpeta: ' + e.message);
        }
    }

    async function wizardConfirm() {
        if (!_wizState) return;
        const btn = document.getElementById('wizBtnConfirm');
        btn.disabled = true;
        btn.textContent = 'Creando...';
        try {
            const d = _wizState.data;
            const systemInfo = {
                empresa: '', cliente: d.cliente, nombreSistema: d.sistemaName,
                codigoSistema: d.sistemaCode || ('SYS-' + Date.now().toString().slice(-6)),
                // Proveedor y versión se copian también al formulario (los pide la exportación); ningún otro dato de la ficha.
                versionSistema: (d.ficha && d.ficha.version) || '', categoriaGamp: d.gampCat, tipoSistema: d.tipoSistema,
                proveedor: (d.ficha && d.ficha.proveedor) || '', revisor: '', aprobador: '', auditor: '',
                fechaInicio: '', fechaCierre: '', notasProyecto: ''
            };
            await VS.projects.createNew({
                name: d.name,
                systemInfo,
                folderHandle: _wizState.folderHandle || null,
                storagePath:  _wizState.folderName   || null,
                descripcionSistema: d.descripcion || '',
                fichaAlta: d.ficha || null,
            });
            // createNew() recarga la página; no llegamos acá normalmente.
        } catch (e) {
            alert('Error creando proyecto: ' + e.message);
            btn.disabled = false;
            btn.textContent = '✓ Crear proyecto';
        }
    }

    // ── Editar proyecto activo ────────────────────────────────────────

    // Logo del Cliente/Sponsor en los PDF: el NOMBRE ya existe (epCliente, projects.cliente
    // -- no hay un campo "partner" separado, ver _api_project_set_branding). Solo el logo es
    // nuevo. Vive en el servidor (projects.partner_logo), no en el snapshot local -- Firmas
    // lo necesita también y no tiene acceso al IndexedDB del browser. `undefined` en
    // _epPartnerLogoBase64 = "todavía no se tocó nada en este modal, mandar lo que ya había";
    // string vacío/null = "se sacó el logo".
    let _epPartnerLogoBase64 = undefined;

    function epRemovePartnerLogo() {
        _epPartnerLogoBase64 = null;
        document.getElementById('epPartnerLogoPreview').style.display = 'none';
        document.getElementById('epPartnerLogoFile').value = '';
    }
    global.epRemovePartnerLogo = epRemovePartnerLogo;

    // Marca blanca del proyecto (sin ningun logo; solo un nombre en texto). Vive en el servidor (projects.marca_blanca / marca_blanca_nombre).
    // `_epMarcaBlancaInicial` = lo que habia guardado al abrir el modal (null = todavia no se leyo del servidor: no se manda nada).
    let _epMarcaBlancaInicial = null;

    // Con la casilla activa el campo de logo queda deshabilitado (el logo guardado no se borra).
    function _aplicarMarcaBlancaEnModal() {
        const activa = !!document.getElementById('epMarcaBlanca').checked;
        const archivo = document.getElementById('epPartnerLogoFile');
        const quitar = document.getElementById('epPartnerLogoQuitar');
        archivo.disabled = activa;
        if (quitar) quitar.disabled = activa;
        document.getElementById('epMarcaBlancaNombre').disabled = !activa;
        document.getElementById('epMarcaBlancaAviso').style.display = activa ? 'block' : 'none';
    }

    function _updatePartnerNamePreview() {
        const val = document.getElementById('epCliente').value.trim();
        document.getElementById('epPartnerNamePreview').textContent = val || 'Cliente / Sponsor';
    }

    function _wirePartnerLogoInput() {
        const fileInput = document.getElementById('epPartnerLogoFile');
        const clienteInput = document.getElementById('epCliente');
        if (fileInput && !fileInput.dataset.wired) {
            fileInput.dataset.wired = '1';
            fileInput.addEventListener('change', function () {
                const file = fileInput.files && fileInput.files[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = function (e) {
                    _epPartnerLogoBase64 = e.target.result;
                    const img = document.getElementById('epPartnerLogoImg');
                    img.src = _epPartnerLogoBase64;
                    document.getElementById('epPartnerLogoPreview').style.display = 'block';
                };
                reader.readAsDataURL(file);
            });
        }
        const casilla = document.getElementById('epMarcaBlanca');
        if (casilla && !casilla.dataset.wired) {
            casilla.dataset.wired = '1';
            casilla.addEventListener('change', _aplicarMarcaBlancaEnModal);
        }
        if (clienteInput && !clienteInput.dataset.wiredPreview) {
            clienteInput.dataset.wiredPreview = '1';
            clienteInput.addEventListener('input', _updatePartnerNamePreview);
        }
    }

    // Estado del cuadro de edición: la descripción como estaba al abrir (para mandar solo si cambió) y si la categoría
    // viene de una decisión (entonces no se escribe desde acá, aunque alguien habilite el desplegable).
    let _epDescripcionInicial = '';
    let _epDescripcionLeida = false;
    let _epCategoriaDecidida = false;

    function _fraseVaciaDescripcion(n) {
        return n === 0 && _epDescripcionInicial ? 'Si la dejás vacía, se mantiene la descripción guardada' : '';
    }

    async function openEditProject() {
        // El analista no edita datos del proyecto (el servidor lo rechaza igual).
        if (document.body.dataset.rol === 'analyst') {
            if (typeof global.showNotification === 'function') global.showNotification('Tu rol no permite editar los datos del proyecto.', 'warning');
            return;
        }
        const modal = document.getElementById('modalEditProject');
        if (!modal) return;
        // Datos VIVOS del proyecto: con el navegador lleno la copia de disco puede estar vieja y, al guardar, se escribiria sobre
        // lo vivo. Orden: estado vivo de la pantalla -> copia en memoria -> disco (ultimo recurso).
        let snap = null;
        try { if (typeof global.estadoVivoDelProyecto === 'function') snap = global.estadoVivoDelProyecto(); } catch (_) { snap = null; }
        if (!snap) {
            const _idE = VS.projects.getActiveId ? VS.projects.getActiveId() : null;
            const _memE = (_storage() && _storage().getCopiaMem && _idE) ? _storage().getCopiaMem(_idE) : null;
            try { snap = JSON.parse(_memE || localStorage.getItem('vscTestsData_v3') || '{}'); } catch (_) { snap = {}; }
        }
        const si       = (snap && snap.systemInfo) || {};
        const projName = document.querySelector('.proj-chip-name');

        document.getElementById('epName').value        = (projName && projName.textContent !== '—') ? projName.textContent : '';
        document.getElementById('epCliente').value     = si.cliente        || '';
        document.getElementById('epSistemaCode').value = si.codigoSistema  || '';
        document.getElementById('epSistemaName').value = si.nombreSistema  || '';
        document.getElementById('epGampCat').value     = si.categoriaGamp  || '';
        _mostrarCategoriaAnteriorEnModal(si.categoriaGamp);
        document.getElementById('epTipoSistema').value = si.tipoSistema    || '';
        document.getElementById('epEmpresa').value     = si.empresa        || '';
        document.getElementById('epProveedor').value   = si.proveedor      || '';
        document.getElementById('epVersion').value     = si.versionSistema || '';

        // Categoría: editable salvo que el servidor diga que viene de una decisión (se vuelve a ver más abajo).
        _epCategoriaDecidida = false;
        document.getElementById('epGampCat').disabled = false;
        const _leyendaCat = document.getElementById('epGampCatLeyenda');
        if (_leyendaCat) { _leyendaCat.textContent = ''; _leyendaCat.hidden = true; }
        // Descripción del sistema: se lee del servidor (404 = todavía no tiene)
        _epDescripcionInicial = '';
        _epDescripcionLeida = false;
        const _areaDesc = document.getElementById('epDescripcion');
        if (_areaDesc) { _areaDesc.value = ''; _areaDesc.disabled = true; }
        enlazarContadorDescripcion('epDescripcion', 'epDescripcionContador', _fraseVaciaDescripcion);
        const _idDesc = VS.projects.getActiveId ? VS.projects.getActiveId() : null;
        if (_idDesc && _storage() && typeof _storage().agentes === 'function') {
            let rd = null;
            try { rd = await _storage().agentes(_idDesc, 'GET', '/descripcion'); } catch (_) { rd = null; }
            if (rd && rd.status === 200 && rd.data && rd.data.ok) {
                _epDescripcionInicial = typeof rd.data.descripcion === 'string' ? rd.data.descripcion.trim() : '';
                _epDescripcionLeida = true;
            } else if (rd && rd.status === 404) {
                _epDescripcionLeida = true;   // el proyecto todavía no tiene descripción
            }
        }
        if (_areaDesc) { _areaDesc.value = _epDescripcionInicial; _areaDesc.disabled = !_epDescripcionLeida; }
        actualizarContadorDescripcion('epDescripcion', 'epDescripcionContador', _fraseVaciaDescripcion);
        const _contDesc = document.getElementById('epDescripcionContador');
        if (!_epDescripcionLeida && _contDesc) _contDesc.textContent = 'No se pudo leer la descripción ahora; por eso no se puede cambiar desde acá.';

        _wirePartnerLogoInput();
        _updatePartnerNamePreview();
        _epPartnerLogoBase64 = undefined;
        document.getElementById('epPartnerLogoFile').value = '';
        document.getElementById('epPartnerLogoPreview').style.display = 'none';
        _epMarcaBlancaInicial = null;
        document.getElementById('epMarcaBlanca').checked = false;
        document.getElementById('epMarcaBlancaNombre').value = '';
        _aplicarMarcaBlancaEnModal();
        const activeId = VS.projects.getActiveId ? VS.projects.getActiveId() : null;
        if (activeId) {
            try {
                const resp = await fetch(`/api/projects/${encodeURIComponent(activeId)}`, { credentials: 'include' });
                const data = await resp.json();
                if (data && data.ok && data.project) {
                    // OJO: el nombre (epCliente) NO se pisa acá con lo que devuelva el
                    // servidor -- se deja el valor local (localStorage), que es lo que ya
                    // mostraba este modal antes de este cambio. Mezclar "fuente local para
                    // mostrar" con "fuente servidor para guardar" en el mismo campo es
                    // exactamente la ambigüedad de dominancia que hay que evitar; el logo en
                    // cambio no tiene equivalente local, ahí no hay con qué chocar.
                    // Arranca en el valor ya guardado (no undefined): si el usuario no toca
                    // el input de logo, el guardado reenvía este mismo valor sin pisarlo.
                    _epPartnerLogoBase64 = data.project.partner_logo || null;
                    _epMarcaBlancaInicial = { marca_blanca: data.project.marca_blanca === true, marca_blanca_nombre: typeof data.project.marca_blanca_nombre === 'string' ? data.project.marca_blanca_nombre : '' };
                    document.getElementById('epMarcaBlanca').checked = _epMarcaBlancaInicial.marca_blanca;
                    document.getElementById('epMarcaBlancaNombre').value = _epMarcaBlancaInicial.marca_blanca_nombre;
                    _aplicarMarcaBlancaEnModal();
                    _aplicarCategoriaDecididaEnModal(data.project);
                    if (data.project.partner_logo) {
                        document.getElementById('epPartnerLogoImg').src = data.project.partner_logo;
                        document.getElementById('epPartnerLogoPreview').style.display = 'block';
                    }
                }
            } catch (e) { console.warn('[editProject] no se pudo leer el logo del cliente:', e); }
        }

        modal.style.display = 'flex';
    }

    /** Una categoría guardada como texto libre (de antes del desplegable) que no es opción: se agrega como una opción más,
     *  «<valor> (valor anterior)», elegida, para que el desplegable no la muestre vacía ni el guardado la borre. */
    function _quitarCategoriaAnteriorDelModal(sel) {
        Array.from(sel.querySelectorAll('option[data-valor-anterior]')).forEach(function (o) { o.remove(); });
    }
    function _mostrarCategoriaAnteriorEnModal(guardada) {
        const sel = document.getElementById('epGampCat');
        if (!sel) return;
        _quitarCategoriaAnteriorDelModal(sel);   // el desplegable se reusa entre aperturas
        const valor = typeof guardada === 'string' ? guardada.trim() : '';
        if (!valor || Array.from(sel.options).some(function (o) { return o.value === valor; })) return;
        const op = document.createElement('option');
        op.value = valor;
        op.textContent = valor + ' (valor anterior)';
        op.setAttribute('data-valor-anterior', '1');
        sel.appendChild(op);
        sel.value = valor;
    }

    /** Con una decisión registrada (gamp_origen) la categoría la fija el servidor: desplegable bloqueado y con su leyenda.
     *  Una categoría heredada que no es opción del desplegable no se borra ni se cambia: se muestra como texto en la leyenda. */
    function _aplicarCategoriaDecididaEnModal(p) {
        const sel = document.getElementById('epGampCat'), leyenda = document.getElementById('epGampCatLeyenda');
        if (!sel || !p || p.gamp_origen === null || p.gamp_origen === undefined || p.gamp_origen === '') return;
        _epCategoriaDecidida = true;
        sel.disabled = true;
        _quitarCategoriaAnteriorDelModal(sel);   // con decisión manda el servidor: no se ofrece el valor anterior
        const vigente = typeof p.gamp_category === 'string' ? p.gamp_category.trim() : '';
        let texto = '';
        if (vigente) {
            if (Array.from(sel.options).some(function (o) { return o.value === vigente; })) sel.value = vigente;
            else texto = 'Categoría registrada en el servidor: ' + vigente;
        }
        if (!texto) {
            const d = p.gamp_decidida_en ? new Date(p.gamp_decidida_en) : null;
            const fecha = d && !isNaN(d.getTime()) ? d.toLocaleDateString('es-AR', { day: 'numeric', month: 'numeric' }) : '';
            texto = 'Definida por decisión' + (fecha ? ' del ' + fecha : '') + '; se cambia desde el panel de Agentes';
        }
        if (leyenda) { leyenda.textContent = texto; leyenda.hidden = false; }
    }

    function closeEditProject() {
        const modal = document.getElementById('modalEditProject');
        if (modal) modal.style.display = 'none';
    }

    async function saveEditProject() {
        // Otra pestana cambio de proyecto o modifico este: guardar aca escribiria estos datos bajo el proyecto de la otra.
        if (VS.projects.pestanaDesactualizada && VS.projects.pestanaDesactualizada()) {
            if (typeof showNotification === 'function') showNotification('Este proyecto se modificó en otra pestaña. Recargá esta pestaña para seguir trabajando.', 'warning');
            return;
        }
        const _areaDescripcion = document.getElementById('epDescripcion');
        if (_areaDescripcion && contarDescripcion(_areaDescripcion.value) > DESCRIPCION_MAX) {
            if (typeof showNotification === 'function') showNotification('La descripción del sistema es muy larga: el máximo es ' + DESCRIPCION_MAX + ' caracteres.', 'warning');
            _areaDescripcion.focus();
            return;
        }
        // Navegador sin lugar: lo vivo esta en la copia en memoria (la de disco esta vieja); se parte de esa.
        const _id0 = VS.projects.getActiveId ? VS.projects.getActiveId() : null;
        const _mem = (_storage() && _storage().getCopiaMem && _id0) ? _storage().getCopiaMem(_id0) : null;
        const snap = JSON.parse(_mem || localStorage.getItem('vscTestsData_v3') || '{}');
        if (!snap.systemInfo) snap.systemInfo = {};
        const si = snap.systemInfo;
        si.cliente        = document.getElementById('epCliente').value.trim();
        si.codigoSistema  = document.getElementById('epSistemaCode').value.trim();
        si.nombreSistema  = document.getElementById('epSistemaName').value.trim();
        if (!_epCategoriaDecidida) si.categoriaGamp = document.getElementById('epGampCat').value;   // con una decisión manda el servidor: acá no se escribe
        si.tipoSistema    = document.getElementById('epTipoSistema').value;
        si.empresa        = document.getElementById('epEmpresa').value.trim();
        si.proveedor      = document.getElementById('epProveedor').value.trim();
        si.versionSistema = document.getElementById('epVersion').value.trim();
        snap.lastSaved    = new Date().toISOString();
        {
            const texto = JSON.stringify(snap);
            // Con espacio se guarda (y se descarta la copia en memoria); sin espacio queda en memoria para que la edicion suba igual.
            const guardada = typeof global.guardarLocalLiberando === 'function'
                ? global.guardarLocalLiberando('vscTestsData_v3', texto)
                : (() => { try { localStorage.setItem('vscTestsData_v3', texto); return true; } catch (_) { return false; } })();
            if (!guardada && _id0 && _storage() && _storage().setCopiaMem) _storage().setCopiaMem(_id0, texto);
        }

        // Actualizar nombre del proyecto en IndexedDB
        const newName = document.getElementById('epName').value.trim();
        const activeId = VS.projects.getActiveId ? VS.projects.getActiveId() : null;
        try {
            await VS.projects.saveCurrentToActive();
            if (activeId && newName) {
                const entry = await VS.projects.get(activeId);
                if (entry) { entry.name = newName; await VS.projects._dbPut && VS.projects._dbPut(entry); }
            }
        } catch (e) { console.warn('[editProject] saveCurrentToActive falló:', e); }

        // Empuja `cliente` + el logo al servidor de inmediato (antes solo llegaba con "Subir
        // al servidor") -- es la fuente que usan el render de PDF y Firmas. No hay campo
        // "partner" separado: es el mismo Cliente/Sponsor de arriba, con logo opcional.
        if (activeId) {
            const cliente = si.cliente; // ya trimeado arriba
            try {
                const body = { cliente: cliente };
                if (_epPartnerLogoBase64 !== undefined) body.partner_logo = _epPartnerLogoBase64 || '';
                const resp = await fetch(`/api/projects/${encodeURIComponent(activeId)}/branding`, {
                    method: 'POST', credentials: 'include',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
                const data = await resp.json();
                if (!data.ok) console.warn('[editProject] no se pudo guardar cliente/logo:', data.error);
            } catch (e) { console.warn('[editProject] error guardando cliente/logo:', e); }
            // Marca blanca: solo si cambio respecto de lo que habia guardado (el servidor valida y audita; un rechazo se avisa).
            if (_epMarcaBlancaInicial) {
                const nueva = { marca_blanca: !!document.getElementById('epMarcaBlanca').checked, marca_blanca_nombre: document.getElementById('epMarcaBlancaNombre').value.trim() };
                if (nueva.marca_blanca !== _epMarcaBlancaInicial.marca_blanca || nueva.marca_blanca_nombre !== _epMarcaBlancaInicial.marca_blanca_nombre) {
                    try {
                        const resp = await fetch(`/api/projects/${encodeURIComponent(activeId)}/marca-blanca`, {
                            method: 'POST', credentials: 'include',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify(nueva),
                        });
                        const data = await resp.json().catch(() => ({}));
                        if (!resp.ok || !data.ok) {
                            if (typeof showNotification === 'function') showNotification('No se pudo guardar la marca blanca: ' + (data.error || 'error ' + resp.status), 'error');
                        }
                    } catch (e) {
                        console.warn('[editProject] error guardando la marca blanca:', e);
                        if (typeof showNotification === 'function') showNotification('No se pudo guardar la marca blanca (sin conexión con el servidor).', 'error');
                    }
                }
            }
        }

        // Descripción del sistema: solo si cambió. Vacía o con solo espacios no se manda (igual que el panel: no deja
        // guardarla vacía), así que una descripción guardada nunca se borra sin querer. Si falla, el cuadro sigue abierto.
        if (activeId && _epDescripcionLeida && _areaDescripcion) {
            const nueva = _areaDescripcion.value.trim();
            if (nueva && nueva !== _epDescripcionInicial) {
                let rp = null;
                try { rp = await _storage().agentes(activeId, 'PUT', '/descripcion', { descripcion_sistema: nueva }); } catch (_) { rp = null; }
                if (!(rp && rp.status === 200 && rp.data && rp.data.ok)) {
                    const motivo = rp && rp.status === 403 ? 'No tenés permiso para cambiarla.'
                        : rp && rp.status === 400 && rp.data && typeof rp.data.error === 'string' ? rp.data.error
                        : 'Probá de nuevo.';
                    if (typeof showNotification === 'function') showNotification('No se pudo guardar la descripción del sistema. ' + motivo, 'error', 7000);
                    return;
                }
                _epDescripcionInicial = nueva;
                if (global.AgentsPanel && typeof global.AgentsPanel.refresh === 'function') global.AgentsPanel.refresh();
            }
        }

        closeEditProject();
        if (typeof refreshActiveProjectChip === 'function') setTimeout(refreshActiveProjectChip, 100);
        if (typeof showNotification === 'function') showNotification('Proyecto actualizado', 'success');
        // Refrescar chips del header
        if (typeof updateSystemInfoChips === 'function') updateSystemInfoChips();
        else if (typeof refreshChips === 'function') refreshChips();
    }

    // Globals para los onclick del HTML
    global.openEditProject  = openEditProject;
    async function epForceSyncServer(btn) {
        if (!VS.projects.forceSyncToServer) {
            alert('Función no disponible en esta versión.');
            return;
        }
        const orig = btn.textContent;
        btn.disabled = true;
        btn.textContent = 'Subiendo…';
        try {
            const result = await VS.projects.forceSyncToServer();
            btn.textContent = '✓ Subido';
            btn.style.color = 'var(--sv-bien)';
            setTimeout(() => { btn.textContent = orig; btn.style.color = ''; btn.disabled = false; }, 3000);
        } catch (e) {
            btn.textContent = '✗ Error: ' + e.message;
            btn.style.color = 'var(--sv-error)';
            setTimeout(() => { btn.textContent = orig; btn.style.color = ''; btn.disabled = false; }, 4000);
        }
    }

    global.closeEditProject = closeEditProject;
    global.saveEditProject  = saveEditProject;
    global.epForceSyncServer = epForceSyncServer;
    global.wizardPickFolder = wizardPickFolder;
    global.wizardCancel = wizardCancel;
    global.wizardBack = wizardBack;
    global.wizardNext = wizardNext;
    global.wizardConfirm = wizardConfirm;

    async function handleProjectDuplicate(id) {
        const entry = await VS.projects.get(id);
        if (!entry) return;
        const name = prompt('Nombre del proyecto duplicado:', entry.name + ' (copia)');
        if (!name) return;
        try {
            await VS.projects.duplicate(id, { name });
            await refresh();
            alert('Proyecto duplicado: ' + name);
        } catch (e) { alert('Error duplicando: ' + e.message); }
    }

    async function handleProjectRename(id) {
        const entry = await VS.projects.get(id);
        if (!entry) return;
        const name = prompt('Nuevo nombre del proyecto:', entry.name);
        if (!name || name === entry.name) return;
        try {
            await VS.projects.rename(id, name);
            await refresh();
            refreshActiveProjectChip();
        } catch (e) { alert('Error renombrando: ' + e.message); }
    }

    async function handleProjectArchive(id, archived) {
        try { await VS.projects.archive(id, archived); await refresh(); }
        catch (e) { alert('Error: ' + e.message); }
    }

    async function handleProjectDelete(id) {
        const entry = await VS.projects.get(id);
        if (!entry) return;
        const stats = entry.stats || {};
        const msg = 'Eliminar definitivamente el proyecto "' + entry.name + '"?\n\n' +
                    'Tests: ' + (stats.tests || 0) + ' | Evidencias: ' + (stats.evidences || 0) + '\n\n' +
                    'Esto NO se puede deshacer.';
        if (!confirm(msg)) return;
        try { await VS.projects.deleteProject(id); await refresh(); }
        catch (e) { alert('Error eliminando: ' + e.message); }
    }

    async function handleProjectExport(id) {
        if (!confirm('Este archivo lleva los datos del proyecto (pruebas, documentos y los datos de cada evidencia), pero NO las imágenes de las evidencias.\n\n' +
                     'Al importarlo en otro lugar, esas evidencias quedarán sin imagen (pendientes de volver a capturar).\n\n¿Exportar igual?')) return;
        try { await VS.projects.exportProject(id); }
        catch (e) { alert('Error exportando: ' + e.message); }
    }

    function handleProjectImport() {
        const input = document.getElementById('projImportInput');
        if (input) input.click();
    }

    async function handleProjectImportFile(file) {
        if (!file) return;
        try {
            const text = await file.text();
            const data = JSON.parse(text);
            const entry = await VS.projects.importProject(data);
            await refresh();
            const r = entry._resultadoImportacion || {};
            const lineas = [];
            if (r.subido === false) lineas.push('Importado en este navegador, no se pudo subir al servidor' + (r.motivo ? ' (' + r.motivo + ')' : '') + ': no se verá desde otros navegadores hasta que se suba.');
            else lineas.push('Proyecto importado: "' + entry.name + '". Podés abrirlo desde la grilla.');
            if (r.subido !== false && r.documentosSinSubir) lineas.push(r.documentosSinSubir + ' documento(s) no se pudieron subir al servidor; se reintentan al abrir el proyecto.');
            if (r.evidenciasSinImagen) lineas.push(r.evidenciasSinImagen + ' evidencia(s) quedaron sin imagen: el archivo no incluye imágenes. Figuran como pendientes con su descripción.');
            alert(lineas.join('\n\n'));
        } catch (e) { alert('Error importando: ' + e.message); }
    }

    // ============== CHIP TOP-BAR ==============
    async function refreshActiveProjectChip() {
        const chip = document.getElementById('activeProjectChip');
        if (!chip) return;
        try {
            const active = await VS.projects.getActive();
            const label = chip.querySelector('.proj-chip-name');
            if (active) {
                if (label) label.textContent = active.name;
                chip.style.display = '';
                chip.title = 'Proyecto activo: ' + active.name + '\nClick para cambiar de proyecto';
            } else {
                if (label) label.textContent = 'Sin proyecto';
                chip.style.display = '';
                chip.title = 'Sin proyecto activo - click para crear o abrir uno';
            }
        } catch (e) { console.warn('[projects-ui] chip refresh fallo:', e); }
    }

    // ============== EXPORTS ==============
    VS.projectsUI = { openProjectsModal, closeProjectsModal, refresh, refreshActiveProjectChip };

    global.openProjectsModal = openProjectsModal;
    global.closeProjectsModal = closeProjectsModal;
    global.handleProjectSwitch = handleProjectSwitch;
    global.handleProjectNew = handleProjectNew;
    global.handleProjectDuplicate = handleProjectDuplicate;
    global.handleProjectRename = handleProjectRename;
    global.handleProjectArchive = handleProjectArchive;
    global.handleProjectDelete = handleProjectDelete;
    global.handleProjectDownload = handleProjectDownload;
    global.handleProjectExport = handleProjectExport;
    global.handleProjectImport = handleProjectImport;
    global.handleProjectImportFile = handleProjectImportFile;
    global.refreshActiveProjectChip = refreshActiveProjectChip;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            setTimeout(refreshActiveProjectChip, 200);
        });
    } else {
        setTimeout(refreshActiveProjectChip, 200);
    }

})(window);
