/* js/gestor/dialogos.js: mudado tal cual desde js/logica-modular.js (etapa 2, ordenar el gestor). Sin cambios de conducta. */
'use strict';

/* ====================================================================
   FUNCIONES DE MODALES
   ==================================================================== */

/**
 * Resultado general que se propone al finalizar una prueba (solo precarga; decide la persona).
 * Devuelve '' (sin elegir) si no hay evidencias o alguna no tiene resultado.
 */
function resultadoGeneralPropuesto(evidencias) {
    const evs = (evidencias || []).filter(e => !e.isEmpty);
    const res = evs.map(e => e.resultado || '');
    if (res.some(r => r === 'NO PASA')) return 'NO PASA';
    if (res.some(r => r === 'PASA CON OBSERVACIONES')) return 'PASA CON OBSERVACIONES';
    if (evs.length > 0 && res.every(r => r === 'NO APLICA')) return 'NO APLICA';
    if (evs.length > 0 && res.every(r => r === 'PASA')) return 'PASA';
    return '';
}

/**
 * Mostrar modal
 */
function showModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.add('active');

        // Si es el modal de nueva prueba, actualizar select de grupos + limpiar inputs + refrescar datalists
        if (modalId === 'modalNewTest') {
            updateGroupSelects();
            const nameInput = document.getElementById('newTestName');
            const tcIdInput = document.getElementById('newTestTcId');
            if (nameInput) nameInput.value = '';
            if (tcIdInput) tcIdInput.value = '';
            if (typeof refreshTestDataDatalists === 'function') refreshTestDataDatalists();
        }

        // Focus en primer input si existe
        const firstInput = modal.querySelector('input, textarea');
        if (firstInput) {
            setTimeout(() => firstInput.focus(), 100);
        }
    }

    if (modalId === 'modalFinalizeTest') {
        if (typeof initFinalizarPruebaHandlers === 'function') {
            initFinalizarPruebaHandlers();

            if (activeTestId) {
                const test = tests.find(t => t.id === activeTestId);
                if (test) {
                    // Cargar conclusion guardada si existe
                    if (test.conclusion) {
                        document.getElementById('testConclusion').value = test.conclusion;
                        initFinalizarPruebaHandlers();
                    }
                    // Propuesta del resultado general (la persona la confirma o la cambia):
                    // NO PASA si alguna evidencia lo es; si no, PASA CON OBSERVACIONES si alguna lo es;
                    // NO APLICA si todas lo son; PASA solo si hay evidencias y todas dicen PASA.
                    // Sin evidencias o con alguna sin resultado queda sin elegir.
                    const computed = resultadoGeneralPropuesto(test.evidences);
                    const sel = document.getElementById('testResultado');
                    if (sel) sel.value = computed;
                }
            }
        }
    }

    // Si es el modal de exportar proyecto, pre-llenar y inicializar contadores
    if (modalId === 'modalExportProject') {
        // Pre-llenar desde datos guardados previamente
        prefillProjectExportModal();

        // Agregar listeners para contadores
        const projectMarcoReg = document.getElementById('projectMarcoReg');
        const projectAlcance = document.getElementById('projectAlcance');
        const projectConclusion = document.getElementById('projectConclusion');

        if (projectMarcoReg) {
            projectMarcoReg.removeEventListener('input', updateProjectCharCounters);
            projectMarcoReg.addEventListener('input', updateProjectCharCounters);
        }
        if (projectAlcance) {
            projectAlcance.removeEventListener('input', updateProjectCharCounters);
            projectAlcance.addEventListener('input', updateProjectCharCounters);
        }

        // Actualizar contadores con valores pre-llenados
        updateProjectCharCounters();
    }
}

/**
 * Cerrar modal
 */
function closeModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.remove('active');

        // Resetear el scope del modal de finalizar (puede haber quedado en kind=protocol)
        if (modalId === 'modalFinalizeProject') {
            pendingFinalize = null;
            window.pendingFinalize = null;
            const h3 = modal.querySelector('h3');
            if (h3 && h3.textContent.startsWith('Finalizar protocolo:')) {
                h3.textContent = 'Finalizar proyecto';
            }
        }

        // No limpiar el modal de exportar proyecto (los datos se persisten)
        if (modalId === 'modalExportProject') return;

        // Limpiar inputs si es necesario
        const inputs = modal.querySelectorAll('input[type="text"], textarea');
        inputs.forEach(input => {
            if (!input.id.includes('system') && !input.id.includes('ejecutor')) {
                input.value = '';
            }
        });
    }
}

/* ====================================================================
   FUNCIONES DE NOTIFICACIONES
   ==================================================================== */

/**
 * Mostrar notificación
 * @param {string} message - Mensaje a mostrar
 * @param {string} type - Tipo: 'info', 'error', 'warning'
 */
function showNotification(message, type = 'info', duration = 3500, onClick) {
    const container = document.getElementById('notificationContainer');
    if (!container) return;

    const notification = document.createElement('div');
    notification.className = `notification notification-${type}`;
    notification.textContent = message;
    if (typeof onClick === 'function') {
        // Aviso con accion: se activa con clic o con Enter/Espacio.
        notification.classList.add('notification-accion');
        notification.setAttribute('role', 'button');
        notification.tabIndex = 0;
        const accion = () => { notification.remove(); onClick(); };
        notification.addEventListener('click', accion);
        notification.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); accion(); } });
    }

    container.appendChild(notification);

    setTimeout(() => {
        notification.style.opacity = '0';
        notification.style.transform = 'translateX(40px)';
        notification.style.transition = 'opacity 0.3s, transform 0.3s';
        setTimeout(() => {
            notification.remove();
        }, 300);
    }, duration);
}

function _drpEscHtml(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/**
 * Dialog custom estilizado — reemplazo de alert() nativo
 * Retorna Promise que se resuelve cuando el usuario cierra el dialog
 */
function drpAlert(message, title, type = 'info') {
    return new Promise(resolve => {
        const iconSvg = {
            info: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
            warning: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
            error: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
            success: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 11-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>'
        };

        // Detectar tema ambient activo para pintar el dialog en el color de la suite
        const themeMatch = document.body.className.match(/body-theme-(project|validation|evidence|compare|book)/);
        const themeClass = themeMatch ? ` drp-dialog-theme-${themeMatch[1]}` : '';

        const overlay = document.createElement('div');
        overlay.className = 'drp-dialog-overlay';
        overlay.innerHTML = `
            <div class="drp-dialog${themeClass}">
                <div class="drp-dialog-icon ${type}">${iconSvg[type] || iconSvg.info}</div>
                <div class="drp-dialog-title">${title || (type === 'error' ? 'Error' : type === 'warning' ? 'Advertencia' : 'Información')}</div>
                <div class="drp-dialog-message">${message}</div>
                <div class="drp-dialog-actions">
                    <button class="drp-dialog-btn-ok" id="drpDialogOk">Aceptar</button>
                </div>
            </div>
        `;

        document.body.appendChild(overlay);

        const okBtn = overlay.querySelector('#drpDialogOk');
        okBtn.focus();

        const close = () => { overlay.remove(); resolve(); };
        okBtn.addEventListener('click', close);
        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
        document.addEventListener('keydown', function esc(e) {
            if (e.key === 'Escape' || e.key === 'Enter') { document.removeEventListener('keydown', esc); close(); }
        });
    });
}

/**
 * Dialog custom estilizado — reemplazo de confirm() nativo
 * Retorna Promise<boolean>
 * opts (opcional): { okLabel, cancelLabel } cambian el texto de los botones. `message` se inserta como HTML: escapar lo que venga de datos.
 */
function drpConfirm(message, title, type = 'confirm', opts) {
    return new Promise(resolve => {
        const iconSvg = {
            confirm: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
            warning: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
            danger: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>'
        };

        const isDanger = type === 'danger';

        // Detectar tema activo del body para pintar el popup en el color de la
        // suite que lo dispara (project/validation/evidence/compare/book).
        // Si no hay tema activo, se renderiza neutro como antes.
        const themeMatch = document.body.className.match(/body-theme-(project|validation|evidence|compare|book)/);
        const themeClass = themeMatch ? ` drp-dialog-theme-${themeMatch[1]}` : '';

        const overlay = document.createElement('div');
        overlay.className = 'drp-dialog-overlay';
        overlay.innerHTML = `
            <div class="drp-dialog${themeClass}">
                <div class="drp-dialog-icon ${type}">${iconSvg[type] || iconSvg.confirm}</div>
                <div class="drp-dialog-title">${title || 'Confirmar accion'}</div>
                <div class="drp-dialog-message">${message}</div>
                <div class="drp-dialog-actions">
                    <button class="drp-dialog-btn-cancel" id="drpDialogCancel">${_drpEscHtml((opts && opts.cancelLabel) || 'Cancelar')}</button>
                    <button class="${isDanger ? 'drp-dialog-btn-danger' : 'drp-dialog-btn-ok'}" id="drpDialogOk">${_drpEscHtml((opts && opts.okLabel) || (isDanger ? 'Eliminar' : 'Confirmar'))}</button>
                </div>
            </div>
        `;

        document.body.appendChild(overlay);
        overlay.querySelector('#drpDialogOk').focus();

        const close = (result) => { overlay.remove(); resolve(result); };
        overlay.querySelector('#drpDialogOk').addEventListener('click', () => close(true));
        overlay.querySelector('#drpDialogCancel').addEventListener('click', () => close(false));
        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(false); });
        document.addEventListener('keydown', function esc(e) {
            if (e.key === 'Escape') { document.removeEventListener('keydown', esc); close(false); }
        });
    });
}

/**
 * drpPrompt — reemplazo themed del prompt() nativo.
 * Devuelve Promise<string|null> (null si el user cancela / cierra).
 * opts: { defaultValue, isPassword, placeholder, okLabel, cancelLabel }
 *
 * Lleva z-index 2147483646 (uno menos que MAX_SAFE_INTEGER) para garantizar
 * que aparece encima de cualquier modal abierto (el prompt nativo quedaba
 * atrás de modales con z-index alto).
 */
function drpPrompt(message, title, opts) {
    opts = opts || {};
    return new Promise(resolve => {
        const themeMatch = document.body.className.match(/body-theme-(project|validation|evidence|compare|book)/);
        const themeClass = themeMatch ? ' drp-dialog-theme-' + themeMatch[1] : '';
        const inputType = opts.isPassword ? 'password' : 'text';
        const defaultVal = String(opts.defaultValue == null ? '' : opts.defaultValue);
        const placeholder = opts.placeholder || '';
        const okLabel = opts.okLabel || 'Aceptar';
        const cancelLabel = opts.cancelLabel || 'Cancelar';

        const overlay = document.createElement('div');
        overlay.className = 'drp-dialog-overlay';
        overlay.style.zIndex = '2147483646';
        overlay.innerHTML =
            '<div class="drp-dialog' + themeClass + '">' +
              '<div class="drp-dialog-icon confirm">' +
                '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>' +
              '</div>' +
              '<div class="drp-dialog-title"></div>' +
              '<div class="drp-dialog-message"></div>' +
              '<input class="drp-dialog-input" type="' + inputType + '" autocomplete="off" />' +
              '<div class="drp-dialog-actions">' +
                '<button class="drp-dialog-btn-cancel"></button>' +
                '<button class="drp-dialog-btn-ok"></button>' +
              '</div>' +
            '</div>';
        overlay.querySelector('.drp-dialog-title').textContent = title || 'Ingresar valor';
        overlay.querySelector('.drp-dialog-message').textContent = message || '';
        const input = overlay.querySelector('.drp-dialog-input');
        input.value = defaultVal;
        if (placeholder) input.placeholder = placeholder;
        overlay.querySelector('.drp-dialog-btn-cancel').textContent = cancelLabel;
        overlay.querySelector('.drp-dialog-btn-ok').textContent = okLabel;

        document.body.appendChild(overlay);
        setTimeout(() => { input.focus(); input.select(); }, 30);

        const close = (result) => { overlay.remove(); resolve(result); };
        overlay.querySelector('.drp-dialog-btn-ok').addEventListener('click', () => close(input.value));
        overlay.querySelector('.drp-dialog-btn-cancel').addEventListener('click', () => close(null));
        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(null); });
        input.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); close(input.value); }
            else if (e.key === 'Escape') { e.preventDefault(); close(null); }
        });
    });
}
window.drpPrompt = drpPrompt;
