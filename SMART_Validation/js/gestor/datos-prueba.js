/* js/gestor/datos-prueba.js: mudado tal cual desde js/logica-modular.js (etapa 2, ordenar el gestor). Sin cambios de conducta. */
'use strict';

// ====================================================================
// Datos de prueba (usuario / rol / TC ref) — memorización en localStorage
// para autocompletar entre capturas y persistir entre sesiones.
// ====================================================================

const TEST_DATA_STORAGE_KEY = 'drp_test_data_recent';
const TEST_DATA_MAX_RECENT = 10;       // máximo de valores recordados por campo
const TEST_DATA_LAST_CONTEXT_KEY = 'drp_test_data_last_ctx';

/** Lee la lista de últimos N valores de un campo desde localStorage. */
function getRecentTestDataValues(field) {
    try {
        const raw = localStorage.getItem(TEST_DATA_STORAGE_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed[field]) ? parsed[field] : [];
    } catch (e) {
        return [];
    }
}

/** Agrega un valor a la lista de recientes (lo mueve al frente, sin duplicados). */
function addRecentTestDataValue(field, value) {
    const v = (value || '').trim();
    if (!v) return;
    let store = {};
    try {
        const raw = localStorage.getItem(TEST_DATA_STORAGE_KEY);
        store = raw ? JSON.parse(raw) : {};
    } catch (e) {
        store = {};
    }
    if (!Array.isArray(store[field])) store[field] = [];
    // Sacar si ya existía (case-insensitive) y reinsertar al frente
    store[field] = store[field].filter(x => x.toLowerCase() !== v.toLowerCase());
    store[field].unshift(v);
    if (store[field].length > TEST_DATA_MAX_RECENT) {
        store[field] = store[field].slice(0, TEST_DATA_MAX_RECENT);
    }
    try { localStorage.setItem(TEST_DATA_STORAGE_KEY, JSON.stringify(store)); } catch (e) { /* quota */ }
}

/** Llamado al guardar una evidencia: memoriza usuario/rol/criterio + sticky context. */
function rememberTestUserRoleUsage(usuarioPrueba, rolPrueba, criterioRef) {
    addRecentTestDataValue('usuarios', usuarioPrueba);
    addRecentTestDataValue('roles', rolPrueba);
    addRecentTestDataValue('criterios', criterioRef);
    // Guardar el contexto actual (sticky) para pre-poblar en próxima captura del MISMO test.
    try {
        localStorage.setItem(TEST_DATA_LAST_CONTEXT_KEY, JSON.stringify({
            usuarioPrueba: usuarioPrueba || '',
            rolPrueba: rolPrueba || '',
            criterioRef: criterioRef || ''
        }));
    } catch (e) { /* quota */ }
}

/** Devuelve el último contexto usado (para pre-poblar inputs al abrir el modal). */
function getLastTestDataContext() {
    try {
        const raw = localStorage.getItem(TEST_DATA_LAST_CONTEXT_KEY);
        const parsed = raw ? JSON.parse(raw) : {};
        return {
            usuarioPrueba: parsed.usuarioPrueba || '',
            rolPrueba: parsed.rolPrueba || '',
            criterioRef: parsed.criterioRef || ''
        };
    } catch (e) {
        return { usuarioPrueba: '', rolPrueba: '', criterioRef: '' };
    }
}

/** Refresca el contenido de los <datalist> con los valores recientes. */
function refreshTestDataDatalists() {
    const usuarios = getRecentTestDataValues('usuarios');
    const roles = getRecentTestDataValues('roles');
    const criteriosRecientes = getRecentTestDataValues('criterios');
    const tcIds = getRecentTestDataValues('tcIds');

    // Si el test activo viene de un protocolo (PIQ/POQ/PPQ), enriquecemos
    // el datalist de criterioRef con sus referencias oficiales — quedan primero,
    // y los recientes después, deduplicando.
    // - IQ: criterios consolidados como strings completos (los del array).
    // - OQ: "Paso 1", "Paso 2", ..., "Paso N", "Criterio aceptación" como
    //   etiquetas estructuradas que apuntan al procedimiento.
    let criterios = criteriosRecientes;
    const activeTest = activeTestId ? tests.find(t => t.id === activeTestId) : null;
    const g = activeTest && activeTest.protocolGuidance;
    if (g) {
        const oficiales = [];
        const isOq = g.schemaModo === 'procedimiento'
            || (Array.isArray(g.procedimiento) && g.procedimiento.length > 0);
        if (isOq && Array.isArray(g.procedimiento) && g.procedimiento.length > 0) {
            // OQ: etiquetas "Paso N" por cada paso + "Criterio aceptación"
            g.procedimiento.forEach((p, i) => {
                const num = p.paso != null ? p.paso : (i + 1);
                oficiales.push('Paso ' + num);
            });
            if (g.criterioAceptacion) oficiales.push('Criterio aceptación');
        } else if (Array.isArray(g.criterios) && g.criterios.length > 0) {
            // IQ: los criterios consolidados completos
            g.criterios.forEach(c => { if (c) oficiales.push(c); });
        }

        if (oficiales.length > 0) {
            const seen = new Set();
            criterios = [];
            oficiales.forEach(c => {
                const k = String(c).trim();
                if (k && !seen.has(k)) { seen.add(k); criterios.push(c); }
            });
            criteriosRecientes.forEach(c => {
                const k = String(c || '').trim();
                if (k && !seen.has(k)) { seen.add(k); criterios.push(c); }
            });
        }
    }

    function fill(datalistId, values) {
        const dl = document.getElementById(datalistId);
        if (!dl) return;
        dl.innerHTML = values.map(v => `<option value="${escUsuario(v)}">`).join('');
    }
    fill('dlUsuariosPrueba', usuarios);
    fill('dlRolesPrueba', roles);
    fill('dlCriteriosRef', criterios);
    fill('dlTcIds', tcIds);
}

// Exponer para debugging desde consola
window.getRecentTestDataValues = getRecentTestDataValues;
window.refreshTestDataDatalists = refreshTestDataDatalists;
