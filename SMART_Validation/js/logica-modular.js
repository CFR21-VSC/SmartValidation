/* ====================================================================
   GESTOR DE EVIDENCIAS v3.0 - LÓGICA MODULAR
   Sistema de Validación Computerizada
   Desarrollo incremental - Mantener funcionalidades existentes
   ==================================================================== */

'use strict';

/* ====================================================================
   MÓDULO 0: INDEXEDDB - ALMACENAMIENTO DE IMÁGENES
   ==================================================================== */

/**
 * Configuración de IndexedDB
 */
const DB_NAME = 'GestorEvidenciasDB';
const DB_VERSION = 3;  // v3: Agregado pendingSync store
const IMAGES_STORE = 'images';
const PENDING_SYNC_STORE = 'pendingSync';

let db = null;

/**
 * Inicializar IndexedDB
 */
function initIndexedDB() {
    return new Promise((resolve, reject) => {
        const request = indexedDB.open(DB_NAME, DB_VERSION);

        request.onerror = () => {
    // //             console.error('❌ Error abriendo IndexedDB:', request.error);
            reject(request.error);
        };

        request.onsuccess = () => {
            db = request.result;
    // //             console.log('✅ IndexedDB inicializado correctamente');
            resolve(db);
        };

        request.onupgradeneeded = (event) => {
            // console.log('🔧 Creando estructura de IndexedDB...');
            const db = event.target.result;

            // Crear store para imágenes
            if (!db.objectStoreNames.contains(IMAGES_STORE)) {
                const imageStore = db.createObjectStore(IMAGES_STORE, { keyPath: 'id' });
    // //                 console.log('✓ Store "images" creado');
            }

            // Crear store para audit trail (v2)
            if (!db.objectStoreNames.contains('auditTrail')) {
                const auditStore = db.createObjectStore('auditTrail', { keyPath: 'id' });
                auditStore.createIndex('timestamp', 'timestamp', { unique: false });
                auditStore.createIndex('action', 'action', { unique: false });
                auditStore.createIndex('entityType', 'entityType', { unique: false });
                auditStore.createIndex('user', 'user', { unique: false });
            }

            // Cola de subidas que fallaron hacia el servidor (v3). keyPath 'key' es
            // estable por recurso (ej. "evidence:test_1_evidence_ev_abc") -- un put()
            // posterior con el mismo key pisa la versión vieja en vez de acumular
            // duplicados, así siempre reintentamos el dato más reciente.
            if (!db.objectStoreNames.contains(PENDING_SYNC_STORE)) {
                db.createObjectStore(PENDING_SYNC_STORE, { keyPath: 'key' });
            }

        };
    });
}

/**
 * Guardar imagen en IndexedDB
 * @param {string} id - ID único de la evidencia (ej: "test_123_evidence_1")
 * @param {string} imageData - Base64 de la imagen
 * @returns {Promise}
 */
function _evidenceCompoundId(imageId) {
    const projId = (window.ValidationSuite && window.ValidationSuite.projects
        && window.ValidationSuite.projects.getActiveId()) || 'noproj';
    return (projId + '_' + imageId).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300);
}

// Contenido que ESTE navegador dejo escrito en IndexedDB por id (solo las escrituras que terminaron bien). saveToStorage lo usa
// para no reescribir en cada guardado las imagenes que no cambiaron. Cualquier escritura fallida, borrado o cambio de proyecto invalida.
const _imagenEscrita = new Map();   // id -> data URI escrita
let _imagenEscritaProy = null;
function _imagenesClavesEnDB() {
    return new Promise((resolve) => {
        if (!db) { resolve(new Set()); return; }
        try {
            const r = db.transaction([IMAGES_STORE], 'readonly').objectStore(IMAGES_STORE).getAllKeys();
            r.onsuccess = () => resolve(new Set(r.result || []));
            r.onerror = () => resolve(new Set());
        } catch (_) { resolve(new Set()); }
    });
}

function saveImageToDB(id, imageData, { upload = true } = {}) {
    // upload=false cuando la imagen YA viene del servidor (evitar re-upload redundante).
    // La subida arranca YA y desde memoria: no depende de que IndexedDB escriba bien. Si IndexedDB falla, la imagen
    // queda retenida en memoria (y en la bandeja de salida) hasta que el servidor la confirme. Es fire-and-forget:
    // no se espera la red para resolver (con fotos de varios MB en una red lenta bloquearía el re-render).
    if (upload && window.VS && window.VS.Storage) _subirEvidencia(id, imageData);
    return new Promise((resolve, reject) => {
        if (!db) {
            reject(new Error('IndexedDB no inicializado'));
            return;
        }

        const transaction = db.transaction([IMAGES_STORE], 'readwrite');
        const store = transaction.objectStore(IMAGES_STORE);

        _imagenEscrita.delete(id);   // hasta que la escritura termine bien no se da por escrita
        const request = store.put({ id, data: imageData });

        if (typeof imageData === 'string') transaction.oncomplete = () => { _imagenEscrita.set(id, imageData); };
        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
    });
}

// ── Subida directa de cada imagen, confirmada con la huella (paso 1.5) ────────
// Una imagen está "confirmada" solo cuando el servidor devolvió la misma huella (SHA-256) que calculó el navegador sobre
// los bytes que envió. Lo que no está confirmado se ve (insignia en la evidencia y bandeja de salida) y se reintenta con
// espera creciente: nunca se pierde en silencio. El estado vive en memoria, aparte de la evidencia (no cambia el snapshot).
//   estado: 'subiendo' | 'pendiente' (sin enviar, se reintenta solo) | 'error' (el servidor la rechazó: no se reintenta).
//   Una imagen confirmada no tiene entrada.
const _estadoImagenes = new Map();       // imageId -> { estado, motivo, intentos, proximo, agotado }
window._estadoImagenes = _estadoImagenes;
const _evidMemoria = new Map();          // 'evidence:<id>' -> entrada de la cola que no se pudo guardar en IndexedDB (se retiene en memoria)
const _seqSubida = new Map();            // imageId -> número de la última subida pedida (la vieja no pisa a la nueva)
const _cadenaSubida = new Map();         // imageId -> promesa de la subida en curso (las de un mismo id van en orden)
let _persistPedido = false;

function _setEstadoImagen(id, estado, extra) {
    if (!estado) _estadoImagenes.delete(id);
    else _estadoImagenes.set(id, Object.assign({ estado }, extra || {}));
    try { _actualizarInsignias(); } catch (_) {}
    try { _repintarBandeja(); } catch (_) {}
}

// Texto claro (sin jerga) del motivo por el que una imagen no está confirmada. r = respuesta de putEvidence (o null).
function _motivoSubida(r) {
    if (!r) return 'no hay conexión con el servidor';
    const d = r.data || {};
    const st = Number(r.status) || 0;
    if (d.reason === 'huella_distinta' || d.reason === 'huella_no_coincide') return 'la imagen llegó distinta de como se envió';
    if (d.reason === 'finalizado') return 'la prueba está finalizada; reabrila para modificar su evidencia';
    if (d.reason === 'tope_proyecto') return 'el proyecto llegó al límite de almacenamiento de imágenes';
    if (d.reason === 'tipo_no_admitido' || d.reason === 'imagen_ilegible' || st === 415) return 'el archivo no es una imagen válida (PNG, JPEG o WebP)';
    if (d.reason === 'sin_acceso' || st === 403 || st === 404) return 'no tenés permiso para subir imágenes en este proyecto';
    if (st === 413) return 'la imagen es demasiado grande';
    if (st === 429) return 'demasiados pedidos seguidos';
    if (st >= 500) return 'el servidor no pudo guardar la imagen (error ' + st + ')';
    if (d.error) return String(d.error).slice(0, 200);
    return 'el servidor no aceptó la imagen (error ' + (st || '?') + ')';
}

// Aplica a la imagen el resultado de subirla. Devuelve 'ok' | 'rechazo' | 'reintentar' (ver _clasificarEscrituraEvidencia).
function _aplicarResultadoSubida(id, projId, r, extra) {
    const c = _clasificarEscrituraEvidencia(r);
    if (c === 'ok') {
        _setEstadoImagen(id, null);
        // Ya está confirmado en el servidor -- si una lectura posterior en esta misma sesión la busca, que no la dé por
        // "sabida ausente" (ver caché en getImageFromDB) por un inventario corrido antes de esta subida.
        if (projId) _markServerImageKnownPresent(projId, id);
    } else if (c === 'rechazo') {
        // El servidor dijo que no (prueba finalizada, sin permiso, tope...): reintentar no sirve; se ve y se avisa una sola vez.
        _setEstadoImagen(id, 'error', { motivo: _motivoSubida(r), projId });
        _avisarRechazoEvidencia(r);
    } else {
        _setEstadoImagen(id, 'pendiente', Object.assign({ motivo: _motivoSubida(r), projId }, extra || {}));
    }
    return c;
}

// Guarda la imagen en la cola de reintentos (IndexedDB); si IndexedDB no escribe, se retiene en memoria.
async function _encolarEvidencia(id, payload, motivo) {
    const key = `evidence:${id}`;
    const entry = { key, kind: 'evidence', payload, createdAt: Date.now(), motivo: motivo || '' };
    const guardada = await _pendingSyncPut(entry);
    if (guardada) _evidMemoria.delete(key); else _evidMemoria.set(key, entry);
    await _refreshPendingSyncIndicator();
}

async function _quitarDeLaCola(id) {
    const key = `evidence:${id}`;
    _evidMemoria.delete(key);
    await _pendingSyncDelete(key);
}

function _subirEvidencia(id, imageData) {
    const St = window.VS && window.VS.Storage;
    const projId = (window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId()) || null;
    if (!St || !projId || !id || !imageData) return Promise.resolve();
    if (!_persistPedido) {   // una sola vez: pedir al navegador que no borre las copias locales cuando le falte espacio
        _persistPedido = true;
        try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {}); } catch (_) {}
    }
    const seq = (_seqSubida.get(id) || 0) + 1;
    _seqSubida.set(id, seq);
    _setEstadoImagen(id, 'subiendo', { projId });
    const vigente = () => _seqSubida.get(id) === seq;
    const previa = _cadenaSubida.get(id) || Promise.resolve();
    const mia = previa.then(async () => {
        if (!vigente()) return;   // llegó una más nueva de este mismo id: la vieja no se sube (queda la última)
        let prep = null;
        try { prep = await St.prepararEvidencia(imageData); } catch (_) { prep = null; }
        if (!vigente()) return;
        const payload = { rawImageId: id, imageData: prep ? prep.dataUri : imageData, projId, sha: prep ? prep.sha256 : null };
        // La imagen lleva el id del proyecto con el que se pidio la subida. Si esta pagina ya paso a otro proyecto, no se
        // sube ahora (quedaria bajo el proyecto equivocado o la pagina se esta recargando): sale de la bandeja con su propio id.
        const _pmI = window.ValidationSuite && window.ValidationSuite.projects;
        if (_pmI && (_pmI.getActiveId() !== projId || (_pmI.pestanaDesactualizada && _pmI.pestanaDesactualizada()))) {
            await _encolarEvidencia(id, payload, 'cambio de proyecto');
            return;
        }
        let r = null;
        try { r = await St.putEvidence(id, payload.imageData, projId); } catch (_) { r = null; }
        if (!vigente()) return;   // se reemplazó mientras se subía: manda la nueva
        const c = _aplicarResultadoSubida(id, projId, r);
        if (c === 'ok') {
            await _quitarDeLaCola(id);
            await _refreshPendingSyncIndicator();
        } else if (c === 'reintentar') {
            await _encolarEvidencia(id, payload, _motivoSubida(r));
        } else {
            await _quitarDeLaCola(id);   // rechazada: no se reintenta (un reintento viejo no debe pisar nada)
            await _refreshPendingSyncIndicator();
        }
    }).catch(() => {});
    _cadenaSubida.set(id, mia);
    mia.then(() => { if (_cadenaSubida.get(id) === mia) _cadenaSubida.delete(id); });
    return mia;
}

// ── Caché de "qué existe en el servidor" por proyecto ────────────────────────
// reconciliarImagenes ya trae el inventario COMPLETO de imágenes del proyecto
// (una sola vez, al abrir). Si una clave no está ahí, pegarle al servidor por esa
// clave puntual más tarde (con sus reintentos de 1s) es trabajo en vano -- ya
// sabemos la respuesta. Esto es lo que generaba los 404 repetidos en cada sesión
// para fotos que realmente se perdieron antes de los fixes de uid.
const _knownServerImageIds = new Map();   // projectId -> Set<localId> (confirmados presentes)
const _knownServerInventoryFresh = new Set(); // projectIds con inventario completo ya corrido esta sesión

function _markServerImageInventory(projectId, localIds) {
    _knownServerImageIds.set(projectId, new Set(localIds));
    _knownServerInventoryFresh.add(projectId);
}

function _markServerImageKnownPresent(projectId, localId) {
    if (!projectId) return;
    let set = _knownServerImageIds.get(projectId);
    if (!set) { set = new Set(); _knownServerImageIds.set(projectId, set); }
    set.add(localId);
}

function _isConfirmedMissingOnServer(projectId, localId) {
    if (!projectId || !_knownServerInventoryFresh.has(projectId)) return false;  // no lo sabemos -> no asumir
    const known = _knownServerImageIds.get(projectId);
    return !known || !known.has(localId);
}

/**
 * Obtener imagen desde IndexedDB
 * @param {string} id - ID de la evidencia
 * @returns {Promise<string>} - Base64 de la imagen
 */
async function getImageFromDB(id, { serverFallback = true } = {}) {
    // 1. Intentar IndexedDB local (rápido, sin red)
    const localData = await new Promise((resolve, reject) => {
        if (!db) { resolve(null); return; }
        const req = db.transaction([IMAGES_STORE], 'readonly').objectStore(IMAGES_STORE).get(id);
        req.onsuccess = () => resolve(req.result ? req.result.data : null);
        req.onerror  = () => resolve(null);
    });
    if (localData) return localData;
    if (!serverFallback) return null;

    const _projIdForCache = (window.ValidationSuite && window.ValidationSuite.projects
        && window.ValidationSuite.projects.getActiveId()) || null;
    if (_isConfirmedMissingOnServer(_projIdForCache, id)) return null;

    // 2. Fallback: recuperar del servidor (R2 es fuente de verdad para multi-sesión).
    // NO cachear en IndexedDB — evita que una imagen vieja tape una nueva del servidor.
    try {
        if (window.VS && window.VS.Storage) {
            const serverData = await window.VS.Storage.fetchEvidence(id);
            if (serverData) return serverData;
        }
    } catch (_) {}
    return null;
}

/**
 * Eliminar imagen de IndexedDB
 * @param {string} id - ID de la evidencia
 * @returns {Promise}
 */
// La imagen se borró: lo que quedaba por subir de ella ya no corresponde (ni la cola, ni el estado, ni la copia en memoria).
function _descartarSubidaPendiente(id) {
    _seqSubida.set(id, (_seqSubida.get(id) || 0) + 1);   // una subida en vuelo ya no se aplica
    _setEstadoImagen(id, null);
    _quitarDeLaCola(id).then(() => _refreshPendingSyncIndicator()).catch(() => {});
}

function deleteImageFromDB(id) {
    try { _descartarSubidaPendiente(id); } catch (_) {}
    return new Promise((resolve, reject) => {
        if (!db) {
            reject(new Error('IndexedDB no inicializado'));
            return;
        }

        const transaction = db.transaction([IMAGES_STORE], 'readwrite');
        const store = transaction.objectStore(IMAGES_STORE);

        _imagenEscrita.delete(id);
        const request = store.delete(id);

        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
    });
}

/**
 * Limpiar TODAS las imágenes de IndexedDB
 * @returns {Promise}
 */
function clearAllImagesFromDB() {
    return new Promise((resolve, reject) => {
        if (!db) {
            reject(new Error('IndexedDB no inicializado'));
            return;
        }

        const transaction = db.transaction([IMAGES_STORE], 'readwrite');
        const store = transaction.objectStore(IMAGES_STORE);

        _imagenEscrita.clear();
        const request = store.clear();

        request.onsuccess = () => {
            // console.log('🗑️ Todas las imágenes eliminadas de IndexedDB');
            resolve();
        };
        request.onerror = () => reject(request.error);
    });
}

/**
 * Obtener estadísticas de uso de IndexedDB
 * @returns {Promise<object>}
 */
async function getDBStats() {
    if (!db) return { count: 0, estimatedSize: 0 };

    return new Promise((resolve, reject) => {
        const transaction = db.transaction([IMAGES_STORE], 'readonly');
        const store = transaction.objectStore(IMAGES_STORE);

        const countRequest = store.count();

        countRequest.onsuccess = () => {
            // Estimar tamaño (aproximado)
            if (navigator.storage && navigator.storage.estimate) {
                navigator.storage.estimate().then(estimate => {
                    resolve({
                        count: countRequest.result,
                        usage: estimate.usage,
                        quota: estimate.quota,
                        usagePercent: ((estimate.usage / estimate.quota) * 100).toFixed(2)
                    });
                });
            } else {
                resolve({
                    count: countRequest.result,
                    estimatedSize: 'N/A'
                });
            }
        };

        countRequest.onerror = () => reject(countRequest.error);
    });
}

// ── Cola de reintentos para subidas que fallaron ─────────────────────────────
// Las subidas al servidor (foto, snapshot completo, ejecución de un test) son
// fire-and-forget: si en el momento de guardar no hay red o el server no
// responde, el error se tragaba en silencio y ese cambio quedaba SOLO en este
// dispositivo para siempre, sin ningún aviso. Esta cola persiste en IndexedDB
// (sobrevive a un reload/cierre de pestaña) lo que no pudo subir, y un reintento
// periódico + al reconectar lo vuelve a intentar hasta que el server lo confirma.
function _pendingSyncPut(entry) {
    // Resuelve true si quedó guardada en IndexedDB y false si no se pudo (las imágenes se retienen entonces en memoria).
    return new Promise((resolve) => {
        if (!db) { resolve(false); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readwrite');
            tx.objectStore(PENDING_SYNC_STORE).put(entry);
            tx.oncomplete = () => resolve(true);
            tx.onerror = () => resolve(false);
            tx.onabort = () => resolve(false);
        } catch (_) { resolve(false); }
    });
}

function _pendingSyncDelete(key) {
    return new Promise((resolve) => {
        if (!db) { resolve(); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readwrite');
            tx.objectStore(PENDING_SYNC_STORE).delete(key);
            tx.oncomplete = () => resolve();
            tx.onerror = () => resolve();
        } catch (_) { resolve(); }
    });
}

function _pendingSyncAll() {
    return new Promise((resolve) => {
        if (!db) { resolve([]); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readonly');
            const req = tx.objectStore(PENDING_SYNC_STORE).getAll();
            req.onsuccess = () => resolve(req.result || []);
            req.onerror = () => resolve([]);
        } catch (_) { resolve([]); }
    });
}

// Lectura sin payload: para saber QUE hay y en que estado (indicador, reconciliacion, orden de envio) no hace falta
// retener el base64 de cada imagen ni el snapshot completo. Cada elemento lleva solo sus campos propios y payload.rawImageId.
function _pendingSyncLivianos() {
    return new Promise((resolve) => {
        if (!db) { resolve([]); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readonly');
            const out = [];
            const req = tx.objectStore(PENDING_SYNC_STORE).openCursor();
            req.onsuccess = () => {
                const cur = req.result;
                if (!cur) { resolve(out); return; }
                const v = cur.value || {};
                const liv = { _liviano: true };
                Object.keys(v).forEach((k) => { if (k !== 'payload') liv[k] = v[k]; });
                if (v.payload && typeof v.payload === 'object') liv.payload = { rawImageId: v.payload.rawImageId };
                out.push(liv);
                cur.continue();
            };
            req.onerror = () => resolve([]);
        } catch (_) { resolve([]); }
    });
}
// ¿Sigue en la cola esta clave? (solo mira la clave, no trae el contenido)
function _pendingSyncHas(key) {
    return new Promise((resolve) => {
        if (!db) { resolve(false); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readonly');
            const req = tx.objectStore(PENDING_SYNC_STORE).getKey(key);
            req.onsuccess = () => resolve(req.result !== undefined);
            req.onerror = () => resolve(false);
        } catch (_) { resolve(false); }
    });
}
// Trae UN elemento completo (con su payload).
function _pendingSyncGet(key) {
    return new Promise((resolve) => {
        if (!db) { resolve(null); return; }
        try {
            const tx = db.transaction([PENDING_SYNC_STORE], 'readonly');
            const req = tx.objectStore(PENDING_SYNC_STORE).get(key);
            req.onsuccess = () => resolve(req.result || null);
            req.onerror = () => resolve(null);
        } catch (_) { resolve(null); }
    });
}

// Imágenes sin confirmar (pendientes, rechazadas o en la cola de reintentos) y cambios de otro tipo sin sincronizar.
let _idsEvidenciaEnCola = new Set();   // ids de imagen que están en la cola (IndexedDB o memoria); lo usa beforeunload
let _otrosEnCola = 0;
function _evidenciasSinConfirmar() {
    const ids = new Set(_idsEvidenciaEnCola);
    _estadoImagenes.forEach((e, id) => { if (e.estado === 'pendiente' || e.estado === 'error') ids.add(id); });
    return ids;
}
function _hayImagenesSubiendoOPendientes() {
    for (const e of _estadoImagenes.values()) if (e.estado === 'subiendo' || e.estado === 'pendiente') return true;
    return _idsEvidenciaEnCola.size > 0;
}

let _habiaPendientes = false;      // para mostrar "Todo enviado" un momento cuando lo pendiente llega a cero
let _timerTodoEnviado = null;
function _sinConexionAhora() {
    return navigator.onLine === false || !!(window.VS && window.VS.Storage && window.VS.Storage.conexion && window.VS.Storage.conexion() === 'caida');
}
function _updatePendingSyncIndicator(count, soloImagenes) {
    const existing = document.getElementById('_pendingSyncIndicator');
    if (!count || count <= 0) {
        const panel = document.getElementById('_bandejaSalida');
        if (panel) panel.remove();
        if (_habiaPendientes) {
            // Lo pendiente llegó al servidor: se ve ("todo enviado") unos segundos y después se va.
            _habiaPendientes = false;
            let el0 = existing;
            if (!el0) { el0 = _crearIndicadorPendientes(); }
            el0.textContent = 'Todo enviado al servidor';
            el0.dataset.estado = 'enviado';
            el0.title = 'Los cambios que estaban pendientes ya llegaron al servidor.';
            clearTimeout(_timerTodoEnviado);
            _timerTodoEnviado = setTimeout(() => {
                const e = document.getElementById('_pendingSyncIndicator');
                if (e && e.dataset.estado === 'enviado') e.remove();
            }, 5000);
            return;
        }
        if (existing && existing.dataset.estado !== 'enviado') existing.remove();
        return;
    }
    _habiaPendientes = true;
    clearTimeout(_timerTodoEnviado);
    const el = existing || _crearIndicadorPendientes();
    el.dataset.estado = 'pendiente';
    const sinRed = _sinConexionAhora();
    el.textContent = (sinRed ? 'Sin conexión: ' : '') + (soloImagenes ? `${count} imagen(es) sin enviar al servidor` : `${count} cambio(s) sin enviar`);
    el.title = sinRed
        ? 'No hay conexión con el servidor. Lo pendiente está guardado en este navegador y se envía solo al volver la conexión. Tocá para ver el detalle.'
        : 'Hay cambios guardados en este dispositivo que todavía no llegaron al servidor. Se reintenta solo, no cierres el navegador sin conexión. Tocá para ver el detalle.';
}
function _crearIndicadorPendientes() {
    const el = document.createElement('div');
    el.id = '_pendingSyncIndicator';
    el.style.cssText = 'position:fixed;bottom:20px;right:calc(20px + var(--ap-ancho-ocupado, 0px));background:var(--sv-atencion);color:var(--sv-superficie);padding:8px 14px;border-radius:20px;font-size:13px;font-weight:600;z-index:99985;cursor:pointer;box-shadow:0 2px 10px color-mix(in srgb, var(--sv-marino) 35%, transparent);';
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.addEventListener('click', () => _alternarBandeja());
    el.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); _alternarBandeja(); } });
    document.body.appendChild(el);
    return el;
}

// Etiqueta de una imagen para la bandeja: "TC - nombre de la prueba - paso N" (se muestra siempre con textContent).
function _etiquetaImagen(id) {
    try {
        for (const t of (typeof tests !== 'undefined' && Array.isArray(tests) ? tests : [])) {
            for (const ev of (t.evidences || [])) {
                if (ev && ev.uid && `${t.id}_evidence_${ev.uid}` === id) {
                    return [t.tcId, t.name].filter(Boolean).join(' - ') + ' - paso ' + (ev.step != null ? ev.step : '?');
                }
            }
        }
    } catch (_) {}
    return 'Imagen ' + id;
}

function _textoEstadoImagen(e) {
    if (!e) return '';
    if (e.estado === 'subiendo') return 'Subiendo...';
    if (e.estado === 'faltante') return 'Falta la imagen: ' + (e.motivo || 'no está en ningún lado') + '.';
    if (e.estado === 'error') return 'No se pudo subir: ' + (e.motivo || 'el servidor la rechazó');
    if (e.agotado) return 'Sin enviar: ' + (e.motivo || 'sin conexión') + '. Se vuelve a intentar al abrir la página de nuevo.';
    return 'Sin enviar: ' + (e.motivo || 'sin conexión') + '. Se reintenta solo.';
}

// Insignia de cada evidencia con imagen sin confirmar (renderEvidenceItem deja el contenedor vacío; acá se llena).
function _actualizarInsignias() {
    document.querySelectorAll('[data-evid-estado]').forEach((el) => {
        const e = _estadoImagenes.get(el.getAttribute('data-evid-estado'));
        if (!e) { el.hidden = true; el.textContent = ''; delete el.dataset.estado; return; }
        el.hidden = false;
        el.textContent = _textoEstadoImagen(e);
        el.dataset.estado = e.estado;
    });
}

function _alternarBandeja() {
    const panel = document.getElementById('_bandejaSalida');
    if (panel) { panel.remove(); return; }
    _repintarBandeja(true);
}

// Bandeja de salida: lista de lo que todavía no llegó al servidor, con el motivo y un botón para reintentar ya.
function _repintarBandeja(abrir) {
    let panel = document.getElementById('_bandejaSalida');
    if (!panel && !abrir) return;
    if (!document.body) return;
    if (!panel) {
        panel = document.createElement('div');
        panel.id = '_bandejaSalida';
        panel.setAttribute('role', 'dialog');
        panel.setAttribute('aria-label', 'Bandeja de salida: imágenes sin enviar');
        panel.style.cssText = 'position:fixed;bottom:64px;right:calc(20px + var(--ap-ancho-ocupado, 0px));width:min(440px,calc(100vw - 40px));max-height:60vh;overflow:auto;background:var(--sv-superficie);color:var(--sv-texto);border:1px solid var(--sv-linea);border-top:3px solid var(--sv-dorado);border-radius:8px;padding:12px 14px;font-size:13px;z-index:99986;box-shadow:0 6px 24px color-mix(in srgb, var(--sv-marino) 35%, transparent);';
        document.body.appendChild(panel);
    }
    panel.textContent = '';
    const titulo = document.createElement('div');
    titulo.style.cssText = 'font-weight:700;font-size:14px;margin-bottom:8px;';
    titulo.textContent = 'Imágenes sin enviar al servidor';
    panel.appendChild(titulo);
    const ids = [..._evidenciasSinConfirmar()];
    _estadoImagenes.forEach((e, id) => { if (e.estado === 'subiendo' && !ids.includes(id)) ids.push(id); });
    if (!ids.length) {
        const vacio = document.createElement('div');
        vacio.textContent = _otrosEnCola > 0
            ? 'No hay imágenes sin enviar. Quedan otros cambios sin sincronizar; se reintentan solos.'
            : 'No hay imágenes sin enviar.';
        panel.appendChild(vacio);
    }
    ids.forEach((id) => {
        const e = _estadoImagenes.get(id) || { estado: 'pendiente', motivo: 'sin conexión' };
        const fila = document.createElement('div');
        fila.className = 'bandeja-fila';
        fila.style.cssText = 'padding:6px 0;border-top:1px solid var(--sv-linea);';
        const nombre = document.createElement('div');
        nombre.style.fontWeight = '600';
        nombre.textContent = _etiquetaImagen(id);
        const est = document.createElement('div');
        est.style.cssText = 'color:var(--sv-texto-suave);';
        est.textContent = _textoEstadoImagen(e);
        fila.appendChild(nombre); fila.appendChild(est);
        panel.appendChild(fila);
    });
    const pie = document.createElement('div');
    pie.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;margin-top:10px;';
    const hayReintentables = ids.some(id => { const e = _estadoImagenes.get(id); return !e || e.estado === 'pendiente'; });
    if (hayReintentables) {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = 'Reintentar ahora';
        b.addEventListener('click', () => { _flushPendingSyncQueue(true).catch(() => {}); });
        pie.appendChild(b);
    }
    const c = document.createElement('button');
    c.type = 'button'; c.textContent = 'Cerrar';
    c.addEventListener('click', () => panel.remove());
    pie.appendChild(c);
    panel.appendChild(pie);
}

async function _refreshPendingSyncIndicator() {
    const all = await _pendingSyncLivianos();
    // La cola de IndexedDB más lo que se retiene en memoria (cuando IndexedDB no escribe).
    const enCola = all.filter(i => i.kind === 'evidence');
    _evidMemoria.forEach((e, k) => { if (!enCola.some(i => i.key === k)) enCola.push(e); });
    _idsEvidenciaEnCola = new Set(enCola.map(i => (i.payload && i.payload.rawImageId) || String(i.key).replace(/^evidence:/, '')));
    _otrosEnCola = all.filter(i => i.kind !== 'evidence').length;
    // Tras recargar la página la cola vuelve con lo que quedó sin enviar: se muestra con su último motivo.
    enCola.forEach((i) => {
        const id = (i.payload && i.payload.rawImageId) || String(i.key).replace(/^evidence:/, '');
        const e = _estadoImagenes.get(id);
        if (!e) _estadoImagenes.set(id, { estado: 'pendiente', motivo: i.motivo || 'sin conexión', agotado: !!i.agotado });
        else if (e.estado === 'pendiente') { e.agotado = !!i.agotado; if (!e.motivo && i.motivo) e.motivo = i.motivo; }
    });
    const sinConfirmar = _evidenciasSinConfirmar().size;
    _updatePendingSyncIndicator(sinConfirmar + _otrosEnCola, _otrosEnCola === 0);
    try { _actualizarInsignias(); } catch (_) {}
    try { _repintarBandeja(); } catch (_) {}
    return all;
}

/* ====================================================================
   SINCRONIZACION DE DOCUMENTOS (VS.Docs, js/doc-store.js)
   Los documentos del paquete viajan solo por la API de documentos. Cada entrada de
   packageDocs lleva serverRev/serverCode/serverHash; lo que no se pudo subir sigue
   guardado en este navegador (localStorage/IndexedDB) y se reintenta en el proximo guardado.
   ==================================================================== */
const _vsAvisosDoc = new Set();   // "proyecto|codigo|causa": un aviso por documento y causa, no uno por autoguardado

function _vsAvisoDoc(pid, code, causa, mensaje, tipo, alHacerClic) {
    const k = pid + '|' + code + '|' + causa;
    if (_vsAvisosDoc.has(k)) return;
    _vsAvisosDoc.add(k);
    showNotification(mensaje, tipo || 'warning', 7000, alHacerClic);
}
function _vsLimpiarAvisosDoc(pid, code) {
    Array.from(_vsAvisosDoc).forEach(k => { if (k.startsWith(pid + '|' + code + '|')) _vsAvisosDoc.delete(k); });
}

/** Descarga la copia local de un documento como archivo (Blob, sin HTML). Devuelve el nombre del archivo. */
function _vsDescargarRescate(code, data) {
    const d = new Date();
    const p2 = (n) => String(n).padStart(2, '0');
    const sello = `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}-${p2(d.getHours())}${p2(d.getMinutes())}`;
    const nombre = `rescate-${String(code).replace(/[^\w.\-]+/g, '_').substring(0, 80)}-${sello}.json`;
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url; a.download = nombre;
    document.body.appendChild(a); a.click();
    setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 100);
    return nombre;
}

/** Resultado de VS.Docs.pull: rescates (una sola vez por proyecto+codigo+contenido), conflictos y fallos. */
window._vsHandleDocsPull = function (pid, rep) {
    if (!rep) return;
    (rep.rescued || []).forEach((r) => {
        const clave = '_docRescate_' + pid + '|' + r.code + '|' + window.VS.Docs.hash(r.data);
        try { if (localStorage.getItem(clave)) return; } catch (_) {}
        const nombre = _vsDescargarRescate(r.code, r.data);
        try { localStorage.setItem(clave, new Date().toISOString()); } catch (_) {}
        showNotification(r.reason === 'borrada'
            ? `«${r.code}» fue borrado del servidor por otra persona y tenías cambios sin guardar. Tu copia quedó descargada como ${nombre}.`
            : `Tu copia local de «${r.code}» era distinta de la del servidor. Se usa la del servidor; tu copia quedó descargada como ${nombre}.`,
            'warning', 12000);
    });
    (rep.conflicts || []).forEach((code) => _vsAvisoConflicto(pid, code));
    (rep.failed || []).forEach((f) => {
        if (f.code === '*' || f.reason === 'unauthorized') return;
        _vsAvisoDoc(pid, f.code, f.reason || 'error', `No se pudo traer o guardar «${f.code}»: ${_vsMotivoTexto(f.reason)}`, 'error');
    });
    _vsActualizarSinGuardar();
};

/** El proyecto activo ya se sabe cerrado: finalizado en la copia local o rechazado por el servidor como cerrado (estado, VSR sellado). */
function _proyectoCerradoConocido() {
    if (projectData && projectData.finalized) return true;
    try {
        const pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        return !!(pid && window.VS && window.VS.Storage && window.VS.Storage.estaCerrado && window.VS.Storage.estaCerrado(pid));
    } catch (_) { return false; }
}

/** Descarta la copia local (con respaldo) y trae la versión del servidor del proyecto. Lo usan el aviso de copia atrasada y el de proyecto cerrado.
 *  Devuelve true solo si la versión del servidor quedó traída; false si no (o si la persona prefirió no descartar su copia sin respaldo). */
async function _vsTraerVersionServidor(pid, btn, etiqueta) {
    const restaurar = () => { btn.textContent = etiqueta; btn.disabled = false; };
    btn.textContent = 'Actualizando…'; btn.disabled = true;
    try {
        // Respaldo de la copia local antes de reemplazarla (por si hubiera algo que rescatar). Nunca se descarta en silencio:
        // si ya hay un respaldo anterior se avisa que se reemplaza, y si no se puede guardar el nuevo se pregunta.
        const clave = '_localBackup_' + pid;
        let previo = null;
        try { previo = localStorage.getItem(clave); } catch (_) {}
        if (previo && !confirm('Ya hay un respaldo anterior de la copia de este navegador. Se va a reemplazar por la copia actual. ¿Continuar?')) { restaurar(); return false; }
        let respaldado = false;
        try {
            localStorage.setItem(clave, JSON.stringify({ at: new Date().toISOString(), snapshot: JSON.parse((window.VS.Storage.getCopiaMem && window.VS.Storage.getCopiaMem(pid)) || localStorage.getItem('vscTestsData_v3') || 'null') }));
            respaldado = true;
        } catch (_) {}
        if (!respaldado && !confirm('No se pudo guardar un respaldo de la copia de este navegador (no hay lugar). Si seguís, esa copia se descarta SIN respaldo y se reemplaza por la del servidor. ¿Descartarla igual?')) { restaurar(); return false; }
        await window.ValidationSuite.projects.downloadFromServer(pid);
        // La base de sincronizacion de esta copia ya no sirve y ocupa lugar que hace falta para la nueva.
        try { window.VS.Storage.liberarBase(pid); } catch (_) {}
        await window.ValidationSuite.projects.switchTo(pid);
        return true;
    } catch (e) {
        const sinLugar = e && (e.name === 'QuotaExceededError' || /sin lugar/i.test(String(e.message)));
        alert(sinLugar
            ? 'No se pudo actualizar: el navegador no tiene lugar para guardar la versión del servidor (el proyecto es grande). No se perdió nada del servidor. Liberá espacio (cerrá otras pestañas de la aplicación, borrá datos del sitio en el navegador o usá otro navegador) y volvé a intentar.'
            : 'Error al actualizar: ' + e.message);
        restaurar();
        return false;
    }
}

/** Textos para el usuario por `reason` (nunca se decide por el texto que manda el servidor). */
function _vsMotivoTexto(reason) {
    switch (reason) {
        case 'aprobado': return 'Está aprobado y sellado en Omega. No se puede modificar.';
        case 'proyecto_cerrado_datos': return 'El proyecto está cerrado y no admite cambios: lo último que cambiaste en esta pantalla no se guardó en el servidor. La corrección se documenta por adenda, fuera de este proyecto.';
        case 'proyecto_cerrado': return 'El proyecto está cerrado y no admite cambios. La corrección se documenta por adenda, fuera de este proyecto.';
        case 'too_large': return 'Es demasiado grande para el servidor.';
        case 'type_mismatch': return 'El tipo del documento no coincide con el del documento que ya existe en el servidor con ese código.';
        case 'invalid_code': return 'El código del documento no es válido.';
        case 'code_taken': return 'Otro documento del proyecto ya usa ese código.';
        case 'multi_disabled': return 'El proyecto no admite más de un documento de este tipo.';
        case 'multi_firmas': return 'Hay varios documentos de este tipo y uno ya está en Omega: hay que resolverlo allá.';
        case 'ambiguous': return 'Hay varios documentos de este tipo y no se sabe a cuál corresponde.';
        case 'network': return 'No hay conexión con el servidor.';
        case 'timeout': return 'El servidor tardó demasiado en responder.';
        case 'firmas_sin_dato': return 'No se pudo confirmar con Omega si está aprobado.';
        case 'unauthorized': return 'La sesión venció.';
        case 'conflict': return 'Otra persona lo guardó mientras lo editabas.';
        case 'not_found': return 'Otra persona lo borró del servidor.';
        default: return 'El servidor no pudo guardarlo.';
    }
}

/** Aviso de conflicto: una vez por documento; al hacer clic abre la ventana para resolverlo. */
function _vsAvisoConflicto(pid, code) {
    _vsAvisoDoc(pid, code, 'conflict',
        `Otra persona guardó «${code}» mientras lo editabas. Tu versión sigue en este navegador y no se subió. Hacé clic acá para decidir qué hacer.`,
        'error', () => window.vsAbrirConflicto(pid, _vsEntradaPorCodigo(code)));
}

function _vsEntradaPorCodigo(code) {
    return packageDocs.find(e => e && e.type !== 'PEOPLE' && (e.code === code || e.serverCode === code)) || null;
}

/** Avisos del guardado de documentos (evento vs:docs-sync de VS.Docs.syncPackage). */
window.addEventListener('vs:docs-sync', (ev) => {
    const d = ev.detail || {};
    const pid = d.projectId;
    (d.saved || []).forEach((code) => _vsLimpiarAvisosDoc(pid, code));
    (d.conflicts || []).forEach((code) => _vsAvisoConflicto(pid, code));
    (d.failed || []).forEach((f) => {
        if (f.reason === 'unauthorized') return;   // la pagina va al ingreso; lo local queda sin subir
        if (f.first === false) return;             // el aviso sale una sola vez; el estado se ve en la lista
        const permanente = window.VS.Docs.PERMANENTES.indexOf(f.reason) >= 0;
        _vsAvisoDoc(pid, f.code, f.reason || 'error',
            `No se pudo guardar «${f.code}» en el servidor. ${_vsMotivoTexto(f.reason)} ` +
            (permanente ? 'No se reintenta hasta que lo modifiques. ' : 'Se reintenta solo más tarde. ') + 'Hacé clic acá para ver qué documentos faltan guardar.',
            permanente ? 'error' : 'warning', () => window.vsAbrirSinGuardar());
    });
    _vsActualizarSinGuardar();
});

/* --------------------------------------------------------------------
   Lista de documentos sin guardar + ventana para resolver un conflicto
   (una sola implementacion; el editor la usa tambien)
   -------------------------------------------------------------------- */
function _vsProyectoActivo() {
    const pm = window.ValidationSuite && window.ValidationSuite.projects;
    const pid = pm && pm.getActiveId();
    return pid || null;
}

/** Boton fijo "N documentos sin guardar": aparece mientras haya algo que el servidor no tiene. */
function _vsActualizarSinGuardar() {
    try {
        const pid = _vsProyectoActivo();
        const lista = (pid && window.VS && window.VS.Docs) ? window.VS.Docs.pending(packageDocs) : [];
        let btn = document.getElementById('docsSinGuardarBtn');
        try { _vsProgramarReintento(); } catch (_) {}
        if (!lista.length) { if (btn) btn.remove(); return; }
        if (!btn) {
            btn = document.createElement('button');
            btn.type = 'button';
            btn.id = 'docsSinGuardarBtn';
            btn.className = 'docs-sin-guardar-pill';
            btn.addEventListener('click', () => window.vsAbrirSinGuardar());
            document.body.appendChild(btn);
        }
        const txt = lista.length === 1 ? '1 documento sin guardar en el servidor' : `${lista.length} documentos sin guardar en el servidor`;
        btn.textContent = txt;
        btn.title = 'Ver qué documentos no se guardaron y por qué';
    } catch (_) { /* el indicador es una ayuda: nunca debe romper el guardado */ }
}

/** Reintento automatico de los fallos transitorios a la hora que le toca a cada uno (1, 2, 5, 10 min). */
let _vsTimerReintento = null;
function _vsProgramarReintento() {
    clearTimeout(_vsTimerReintento);
    let min = Infinity;
    packageDocs.forEach(e => { if (e && e.retry && e.retry.nextAt) min = Math.min(min, e.retry.nextAt); });
    if (min === Infinity) return;
    _vsTimerReintento = setTimeout(() => { _syncDocsToServer(); }, Math.max(1000, min - Date.now() + 500));
}

function _vsFechaHora(v) {
    if (!v) return '';
    // El servidor manda segundos desde 1970 (SQLite) o texto ISO.
    const num = Number(v);
    const d = (typeof v === 'number' || (v !== '' && isFinite(num) && String(v).trim() !== ''))
        ? new Date(num < 1e11 ? num * 1000 : num)
        : new Date(String(v).replace(' ', 'T') + (/[zZ]|[+-]\d\d:?\d\d$/.test(String(v)) ? '' : 'Z'));
    if (isNaN(d.getTime())) return String(v);
    const p2 = (n) => String(n).padStart(2, '0');
    return `${p2(d.getDate())}/${p2(d.getMonth() + 1)}/${d.getFullYear()} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
}

/** Ventana modal con los nodos que le pasen (nunca innerHTML con datos). Devuelve una promesa con el valor del boton
 *  elegido; Escape elige `porEscape`. Foco al primer boton al abrir y de vuelta al elemento anterior al cerrar. */
function _vsVentana(cfg) {
    return new Promise((resolve) => {
        const previo = document.activeElement;
        const themeMatch = document.body.className.match(/body-theme-(project|validation|evidence|compare|book)/);
        const overlay = document.createElement('div');
        overlay.className = 'drp-dialog-overlay';
        const dlg = document.createElement('div');
        dlg.className = 'drp-dialog drp-dialog-docs' + (themeMatch ? ` drp-dialog-theme-${themeMatch[1]}` : '');
        dlg.setAttribute('role', 'dialog');
        dlg.setAttribute('aria-modal', 'true');
        const idT = '_vsVentanaTitulo' + Date.now();
        dlg.setAttribute('aria-labelledby', idT);
        const tit = document.createElement('div');
        tit.className = 'drp-dialog-title'; tit.id = idT; tit.textContent = cfg.titulo;
        dlg.appendChild(tit);
        const cuerpo = document.createElement('div');
        cuerpo.className = 'drp-dialog-message drp-dialog-docs-cuerpo';
        (cfg.nodos || []).forEach(n => cuerpo.appendChild(n));
        dlg.appendChild(cuerpo);
        const acc = document.createElement('div');
        acc.className = 'drp-dialog-actions' + (cfg.columna ? ' drp-dialog-actions-col' : '');
        const botones = [];
        (cfg.botones || []).forEach(b => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = b.clase || 'drp-dialog-btn-cancel';
            btn.textContent = b.texto;
            if (b.id) btn.id = b.id;
            btn.addEventListener('click', () => cerrar(b.valor));
            acc.appendChild(btn);
            botones.push(btn);
        });
        dlg.appendChild(acc);
        overlay.appendChild(dlg);

        function cerrar(valor) {
            document.removeEventListener('keydown', teclas, true);
            overlay.remove();
            try { if (previo && typeof previo.focus === 'function' && document.contains(previo)) previo.focus(); } catch (_) {}
            resolve(valor);
        }
        function teclas(e) {
            // Solo la ventana de arriba atiende el teclado (por ejemplo, no cuando encima hay una confirmacion).
            const overlays = document.querySelectorAll('.drp-dialog-overlay');
            if (overlays[overlays.length - 1] !== overlay) return;
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cerrar(cfg.porEscape); return; }
            if (e.key === 'Tab') {   // el foco no se escapa de la ventana
                const foc = Array.from(dlg.querySelectorAll('button'));
                if (!foc.length) return;
                const i = foc.indexOf(document.activeElement);
                if (e.shiftKey && i <= 0) { e.preventDefault(); foc[foc.length - 1].focus(); }
                else if (!e.shiftKey && i === foc.length - 1) { e.preventDefault(); foc[0].focus(); }
            }
        }
        document.addEventListener('keydown', teclas, true);
        document.body.appendChild(overlay);
        (cfg.foco != null && botones[cfg.foco] ? botones[cfg.foco] : botones[0]).focus();
    });
}

function _vsParrafo(txt, clase) {
    const p = document.createElement('p');
    p.className = clase || 'drp-dialog-docs-parrafo';
    p.textContent = txt;
    return p;
}

/**
 * Ventana para resolver un documento en conflicto, aprobado en Firmas o borrado en el servidor.
 * opts.local: contenido local si no es el de la entrada (el editor pasa lo que tiene en pantalla).
 * Devuelve {resolved: 'server'|'mine'|'recreate'|'deleted'|'later'}.
 */
window.vsAbrirConflicto = async function (pid, entry, opts) {
    opts = opts || {};
    const D = window.VS && window.VS.Docs;
    if (!D || !pid || !entry) return { resolved: 'later' };
    const local = opts.local !== undefined ? opts.local : entry.data;
    const work = opts.local !== undefined ? Object.assign({}, entry, { data: local }) : entry;
    const copiarMarcas = () => {
        if (work === entry) return;
        entry.data = local;
        ['serverRev', 'serverCode', 'serverHash', 'code'].forEach(k => { entry[k] = work[k]; });
        delete entry.conflict; delete entry.blocked; delete entry.retry;
    };
    const terminar = async (resolved, aviso) => {
        _vsLimpiarAvisosDoc(pid, entry.code);
        try { await saveToStorage(); } catch (_) {}
        try { renderPackagePanel(); } catch (_) {}
        try { if (typeof vsPopulateProjectDocs === 'function') vsPopulateProjectDocs(); } catch (_) {}
        _vsActualizarSinGuardar();
        if (aviso) showNotification(aviso, 'success', 6000);
        return { resolved };
    };
    const codigo = entry.code;
    let info = await D.inspect(pid, work);
    let forzado = null;      // 'aprobado' | 'borrado' cuando el servidor lo acaba de informar
    let novedad = '';

    for (;;) {
        const borrado = forzado === 'borrado' || (!info.ok && info.reason === 'not_found');
        const aprobado = forzado === 'aprobado' || (!borrado && entry.blocked && entry.blocked.reason === 'aprobado' && entry.blocked.hash === D.hash(local));
        const c = entry.conflict || {};
        const quien = info.ok ? info.updatedBy : c.updatedBy;
        const cuando = info.ok ? info.updatedAt : c.updatedAt;
        const nodos = [];
        const titulo = work.title || entry.title || '';
        nodos.push(_vsParrafo(`«${codigo}»` + (titulo ? ` · ${titulo}` : ''), 'drp-dialog-docs-doc'));
        if (novedad) nodos.push(_vsParrafo(novedad, 'drp-dialog-docs-novedad'));
        let botones, tituloVentana;
        if (borrado) {
            tituloVentana = 'El documento fue borrado del servidor';
            nodos.push(_vsParrafo('Otra persona borró este documento del servidor mientras lo editabas. Tu versión sigue en este navegador.'));
            botones = [
                { texto: 'Volver a crearlo con mi versión', valor: 'recreate', clase: 'drp-dialog-btn-ok' },
                { texto: 'Aceptar el borrado', valor: 'accept-delete', clase: 'drp-dialog-btn-danger' },
                { texto: 'Decidir después', valor: 'later', clase: 'drp-dialog-btn-cancel' },
            ];
            nodos.push(_vsParrafo('Si aceptás el borrado, tu versión se descarga antes como archivo de rescate y el documento se quita de este proyecto.'));
        } else if (aprobado) {
            tituloVentana = 'El documento está aprobado';
            nodos.push(_vsParrafo('Este documento está aprobado y sellado en Omega. No se puede modificar. Tu versión sigue en este navegador: podés descargarla para no perderla.'));
            if (quien || cuando) nodos.push(_vsParrafo(`Versión del servidor: guardada${quien ? ' por ' + quien : ''}${cuando ? ' el ' + _vsFechaHora(cuando) : ''}.`));
            botones = [
                { texto: 'Descargar lo que escribí', valor: 'descargar', clase: 'drp-dialog-btn-ok' },
                { texto: 'Quedarme con la versión del servidor', valor: 'server', clase: 'drp-dialog-btn-cancel' },
                { texto: 'Decidir después', valor: 'later', clase: 'drp-dialog-btn-cancel' },
            ];
            nodos.push(_vsParrafo('Si te quedás con la del servidor, tu versión se descarga antes como archivo de rescate.'));
        } else {
            tituloVentana = 'Otra persona guardó este documento';
            nodos.push(_vsParrafo('Otra persona guardó este documento mientras lo editabas. Tu versión todavía no se subió.'));
            nodos.push(_vsParrafo(quien || cuando
                ? `Versión del servidor: guardada${quien ? ' por ' + quien : ''}${cuando ? ' el ' + _vsFechaHora(cuando) : ''}.`
                : 'No se pudo consultar quién la guardó ni cuándo.'));
            botones = [
                { texto: 'Quedarme con la versión del servidor', valor: 'server', clase: 'drp-dialog-btn-ok' },
                { texto: 'Guardar la mía encima', valor: 'mine', clase: 'drp-dialog-btn-danger' },
                { texto: 'Decidir después', valor: 'later', clase: 'drp-dialog-btn-cancel' },
            ];
            nodos.push(_vsParrafo('Si te quedás con la del servidor, tu versión se descarga antes como archivo de rescate. Si guardás la tuya encima, se reemplaza la del servidor.'));
        }
        novedad = '';
        const eleccion = await _vsVentana({ titulo: tituloVentana, nodos, botones, columna: true, porEscape: 'later' });

        if (eleccion === 'later') {
            // El documento queda marcado en conflicto (visible en la lista) y el sistema no lo sube solo.
            if (work !== entry) {
                entry.data = local;
                if (!aprobado && !borrado) entry.conflict = { currentRev: info.ok ? info.rev : c.currentRev, at: Date.now(), hash: D.hash(local), updatedBy: quien, updatedAt: cuando };
                if (borrado) entry.conflict = { currentRev: null, deleted: true, at: Date.now(), hash: D.hash(local) };
                try { await saveToStorage(); } catch (_) {}
            }
            _vsActualizarSinGuardar();
            return { resolved: 'later' };
        }
        if (eleccion === 'descargar') {
            novedad = `Tu versión quedó descargada como ${_vsDescargarRescate(codigo, local)}.`;
            continue;
        }
        if (eleccion === 'server') {
            const nombre = _vsDescargarRescate(codigo, local);
            const r = await D.adoptServer(pid, entry);
            if (!r.ok) {
                showNotification(`No se pudo traer la versión del servidor de «${codigo}»: ${_vsMotivoTexto(r.reason)} Tu versión quedó descargada como ${nombre}.`, 'error', 9000);
                info = await D.inspect(pid, work);
                continue;
            }
            return terminar('server', `Te quedaste con la versión del servidor de «${codigo}». Tu versión quedó descargada como ${nombre}.`);
        }
        if (eleccion === 'accept-delete') {
            const nombre = _vsDescargarRescate(codigo, local);
            const i = packageDocs.indexOf(entry);
            if (i >= 0) packageDocs.splice(i, 1);
            return terminar('deleted', `Se aceptó el borrado de «${codigo}». Tu versión quedó descargada como ${nombre}.`);
        }
        if (eleccion === 'mine') {
            const ok = await drpConfirm(
                `Vas a reemplazar la versión del servidor de «${escapeHtml(codigo)}»` +
                `${quien ? ' (guardada por ' + escapeHtml(quien) + ')' : ''} con la tuya. Lo que guardó la otra persona se pierde de este documento. ¿Querés continuar?`,
                'Guardar la tuya encima', 'warning');
            if (!ok) { continue; }
            const r = await D.overwrite(pid, work, { shownRev: info.ok ? info.rev : undefined });
            if (r.ok) { copiarMarcas(); return terminar('mine', `Se guardó tu versión de «${codigo}» en el servidor.`); }
            if (r.reason === 'changed') {
                info = Object.assign({ ok: true }, { rev: r.rev, updatedBy: r.updatedBy, updatedAt: r.updatedAt });
                if (work !== entry) { entry.conflict = work.conflict; }
                novedad = 'Mientras decidías, otra persona volvió a guardar este documento. Revisá los datos y elegí de nuevo; no se guardó nada.';
                continue;
            }
            if (r.reason === 'aprobado') { forzado = 'aprobado'; if (work !== entry) { entry.blocked = work.blocked; } info = await D.inspect(pid, work); novedad = ''; continue; }
            if (r.reason === 'not_found') { forzado = 'borrado'; info = r; continue; }
            showNotification(`No se guardó «${codigo}»: ${_vsMotivoTexto(r.reason)} Tu versión sigue en este navegador.`, 'error', 9000);
            continue;
        }
        if (eleccion === 'recreate') {
            const r = await D.recreate(pid, work);
            if (r.ok) { copiarMarcas(); return terminar('recreate', `Se volvió a crear «${codigo}» en el servidor con tu versión.`); }
            showNotification(`No se pudo volver a crear «${codigo}»: ${_vsMotivoTexto(r.reason)} Tu versión sigue en este navegador.`, 'error', 9000);
            continue;
        }
        return { resolved: 'later' };
    }
};

/** Lista de documentos que el servidor todavia no tiene, con el motivo de cada uno. */
window.vsAbrirSinGuardar = async function () {
    const D = window.VS && window.VS.Docs;
    const pid = _vsProyectoActivo();
    if (!D || !pid) return;
    for (;;) {
        const lista = D.pending(packageDocs);
        const nodos = [];
        if (!lista.length) {
            nodos.push(_vsParrafo('Todos los documentos están guardados en el servidor.'));
        } else {
            nodos.push(_vsParrafo('Estos documentos tienen cambios que solo están en este navegador. Mientras no se guarden, otra persona no los ve.'));
            const ul = document.createElement('ul');
            ul.className = 'docs-sin-guardar-lista';
            lista.forEach((it, i) => {
                const li = document.createElement('li');
                li.className = 'docs-sin-guardar-item';
                const cod = document.createElement('strong');
                cod.className = 'docs-sin-guardar-codigo';
                cod.textContent = it.code + (it.title ? ' · ' + it.title : '');
                li.appendChild(cod);
                const motivo = document.createElement('span');
                motivo.className = 'docs-sin-guardar-motivo';
                let txt;
                if (it.state === 'conflict') txt = it.deleted ? _vsMotivoTexto('not_found') + ' Falta decidir qué hacer.' : 'Otra persona lo guardó mientras lo editabas. Falta decidir qué hacer.';
                else if (it.state === 'blocked') txt = _vsMotivoTexto(it.reason) + ' No se reintenta hasta que lo modifiques.';
                else if (it.state === 'retry') txt = _vsMotivoTexto(it.reason) + ' Se reintenta a las ' + _vsFechaHora(it.nextAt).slice(11) + '.';
                else txt = 'Todavía no se subió.';
                motivo.textContent = txt;
                li.appendChild(motivo);
                const bd = document.createElement('button');
                bd.type = 'button';
                bd.className = 'drp-dialog-btn-cancel docs-sin-guardar-descargar';
                bd.textContent = 'Descargar lo escrito';
                bd.setAttribute('aria-label', 'Descargar lo escrito de ' + it.code);
                bd.addEventListener('click', () => {
                    const nombre = _vsDescargarRescate(it.code, it.entry.data);
                    showNotification('Lo escrito de «' + it.code + '» quedó descargado como ' + nombre + '.', 'info', 6000);
                });
                li.appendChild(bd);
                if (it.state === 'conflict' || (it.state === 'blocked' && it.reason === 'aprobado')) {
                    const b = document.createElement('button');
                    b.type = 'button';
                    b.className = 'drp-dialog-btn-cancel docs-sin-guardar-resolver';
                    b.textContent = 'Resolver';
                    b.setAttribute('aria-label', 'Resolver ' + it.code);
                    b.dataset.idx = String(i);
                    li.appendChild(b);
                }
                ul.appendChild(li);
            });
            nodos.push(ul);
        }
        // Los botones "Resolver" de cada fila cierran la ventana con su indice.
        let resolverIdx = null;
        nodos.forEach(n => n.querySelectorAll && n.querySelectorAll('.docs-sin-guardar-resolver').forEach(b => {
            b.addEventListener('click', () => { resolverIdx = parseInt(b.dataset.idx, 10); const x = document.getElementById('docsSinGuardarCerrar'); if (x) x.click(); });
        }));
        const botones = [];
        if (lista.some(it => it.state === 'blocked' || it.state === 'retry')) botones.push({ texto: 'Reintentar ahora', valor: 'reintentar', clase: 'drp-dialog-btn-ok' });
        botones.push({ texto: 'Cerrar', valor: 'cerrar', clase: 'drp-dialog-btn-cancel', id: 'docsSinGuardarCerrar' });
        const v = await _vsVentana({ titulo: 'Documentos sin guardar en el servidor', nodos, botones, porEscape: 'cerrar' });
        if (v === 'reintentar') {
            D.retryNow(packageDocs);
            await _syncDocsToServer();
            continue;
        }
        if (resolverIdx !== null && lista[resolverIdx]) {
            await window.vsAbrirConflicto(pid, lista[resolverIdx].entry);
            continue;
        }
        return;
    }
};

/** Documentos con cambios que el servidor todavia no tiene (proyecto activo). */
function _vsDocsSinGuardar() {
    try {
        const pm = window.ValidationSuite && window.ValidationSuite.projects;
        const pid = pm && pm.getActiveId();
        if (!pid || !window.VS || !window.VS.Docs) return [];
        return packageDocs.filter(e => e && e.type !== 'PEOPLE' && e.data && window.VS.Docs.isDirty(e));
    } catch (_) { return []; }
}
// Unico dialogo nativo permitido: solo si hay documentos sin subir y la sesion sigue vigente
// (con la sesion vencida se va al ingreso y lo local queda guardado en este navegador).
window.addEventListener('beforeunload', (ev) => {
    if (window.VS && window.VS.Docs && window.VS.Docs.sessionExpired) return;
    // Imágenes subiéndose o sin enviar al servidor (en memoria o en la cola): avisar antes de cerrar.
    const _imgSinEnviar = _hayImagenesSubiendoOPendientes();
    if (_vsDocsSinGuardar().length === 0 && !_imgSinEnviar) return;
    ev.preventDefault();
    ev.returnValue = '';
});

// ¿La clasica esta a la vista (pestana visible y, dentro del marco, iframe mostrado)? Si no, los sondeos se saltean
// y se retoman con una consulta inmediata al volver (ver SVVista en embed-mode.js).
function _svVisible() {
    return !window.SVVista || window.SVVista.visible();
}

/** Trae del servidor lo que cambio en los documentos (sondeo de 15 s, sin banner). `infoPrevia` = respuesta de /rev ya pedida en este ciclo. */
const _vsDocsSigVista = {};
async function _vsPollDocs(pid, infoPrevia) {
    const D = window.VS && window.VS.Docs, St = window.VS && window.VS.Storage;
    if (!D || !St || typeof St.getRevInfo !== 'function') return;
    const info = infoPrevia !== undefined ? infoPrevia : await St.getRevInfo(pid);
    if (!info || _vsDocsSigVista[pid] === info.docsSig) return;
    const rep = await D.pull(pid, packageDocs);
    if ((rep.failed || []).some(f => f.code === '*')) return;      // sin respuesta: se reintenta en el proximo sondeo
    _vsDocsSigVista[pid] = info.docsSig;
    window._vsHandleDocsPull(pid, rep);
    const cambio = rep.updated.length || rep.removed.length || rep.adopted.length || rep.uploaded.length || rep.conflicts.length;
    if (!cambio) return;
    try { renderPackagePanel(); } catch (_) {}
    try { if (typeof vsPopulateProjectDocs === 'function') vsPopulateProjectDocs(); } catch (_) {}
    saveToStorage().catch(() => {});
}

function _enqueuePendingSync(kind, key, payload) {
    _pendingSyncPut({ key, kind, payload, createdAt: Date.now() }).then(_refreshPendingSyncIndicator);
}
window._enqueuePendingSync = _enqueuePendingSync;

// Respuesta del servidor a una escritura de evidencia (subir, reemplazar, borrar):
//  'ok' = confirmada; 'rechazo' = el servidor dijo que no (4xx que no es 401/408/429: reintentar no sirve);
//  'reintentar' = sin red, 5xx, 401, 408 o 429 (puede salir bien mas tarde).
function _clasificarEscrituraEvidencia(r) {
    if (!r) return 'reintentar';
    if (r.data && r.data.ok) return 'ok';
    const st = Number(r.status) || 0;
    // La imagen llegó distinta de como se envió (corte o proxy en el camino): no es un rechazo, se vuelve a intentar.
    if (r.data && r.data.reason === 'huella_no_coincide') return 'reintentar';
    if (st >= 400 && st < 500 && st !== 401 && st !== 408 && st !== 429) return 'rechazo';
    return 'reintentar';
}
function _mensajeRechazoEvidencia(r) {
    const d = (r && r.data) || {};
    if (d.reason === 'finalizado') return 'No se pudo cambiar la evidencia porque la prueba está finalizada. Reabrila para modificarla.';
    return d.error ? String(d.error) : ('El servidor rechazó el cambio de la evidencia (HTTP ' + ((r && r.status) || '?') + ').');
}
const _avisosEvidenciaDados = new Set();
function _avisarRechazoEvidencia(r) {
    const msg = _mensajeRechazoEvidencia(r);
    if (_avisosEvidenciaDados.has(msg)) return;
    _avisosEvidenciaDados.add(msg);
    showNotification(msg, 'error', 9000);
}

// Reintentos de subida de imagenes: espera creciente (20 s x 2^intentos, tope 30 min) y tope de intentos.
const _EVID_MAX_INTENTOS = 8;
async function _retryEvidenceUpload(payload) {
    if (!window.VS || !window.VS.Storage) return 'reintentar';
    const id = payload.rawImageId;
    // Si en este momento se está subiendo una versión más nueva de la misma imagen, la de la cola queda para después.
    if (_cadenaSubida.has(id)) return 'saltar';
    // Mientras dura el reintento, una subida nueva de esta misma imagen espera su turno (la nueva siempre queda última).
    let terminar; const turno = new Promise((ok) => { terminar = ok; });
    _cadenaSubida.set(id, turno);
    try {
        _setEstadoImagen(id, 'subiendo', { projId: payload.projId });
        const r = await window.VS.Storage.putEvidence(id, payload.imageData, payload.projId).catch(() => null);
        const c = _aplicarResultadoSubida(id, payload.projId, r);
        return c;
    } finally {
        terminar();
        if (_cadenaSubida.get(id) === turno) _cadenaSubida.delete(id);
    }
}

// Respuesta del servidor a un guardado del proyecto (completo o por diferencias):
//  'ok'; 'conflicto' (409: la copia quedo atrasada, el aviso de conflicto pide bajar la del servidor: no se reintenta);
//  'rechazo' (400/413/422: el servidor dijo que no, reintentar no sirve); 'sesion' (401/403: falta iniciar sesion o permiso:
//  el cambio se conserva); 'reintentar' (sin red, 5xx, o una pestana atrasada que no sube).
function _clasificarGuardadoProyecto(r) {
    if (!r) return 'reintentar';
    if (r.data && r.data.ok) return 'ok';
    if (r.data && r.data.stale) return 'reintentar';
    const st = Number(r.status) || 0;
    if (st === 409) return 'conflicto';
    if (st === 401 || st === 403) return 'sesion';
    if (st === 400 || st === 413 || st === 422) return 'rechazo';
    return 'reintentar';
}
function _motivoRechazoGuardado(r) {
    const d = (r && r.data) || {};
    if (Array.isArray(d.violations) && d.violations.length) return d.violations.join('; ');
    if (d.error) return String(d.error);
    if (d.message) return String(d.message);
    return 'HTTP ' + ((r && r.status) || '?');
}
const _avisosGuardadoDados = new Set();
// Avisa una sola vez por motivo cuando el servidor no acepta un guardado. Devuelve la clase de la respuesta.
function _avisarFalloGuardado(r) {
    const c = _clasificarGuardadoProyecto(r);
    let msg = null;
    if (c === 'rechazo') msg = 'El servidor no aceptó el guardado: ' + _motivoRechazoGuardado(r);
    else if (c === 'sesion') msg = 'El servidor no autorizó el guardado (HTTP ' + r.status + '). Iniciá sesión de nuevo o pedí acceso a este proyecto. Tus cambios siguen en este navegador y se reintentan solos.';
    if (msg && !_avisosGuardadoDados.has(msg)) { _avisosGuardadoDados.add(msg); showNotification(msg, 'error', 9000); }
    return c;
}
window._avisarFalloGuardado = _avisarFalloGuardado;
window._clasificarGuardadoProyecto = _clasificarGuardadoProyecto;

async function _retrySnapshotSync(payload) {
    if (!window.VS || !window.VS.Storage) return 'reintentar';
    // Si después de encolar esto ya se subió una copia propia más nueva, la encolada quedó obsoleta.
    if ((payload.baseRev || 0) < window.VS.Storage.getBaseRev(payload.projectId)) return 'ok';
    const r = await window.VS.Storage.syncSnapshot(payload.projectId, payload.snapshot, payload.projectName, payload.baseRev || 0, payload.contentProjectId).catch(() => null);
    return _avisarFalloGuardado(r);   // 409: se descarta (el aviso de conflicto pide bajar la del servidor)
}

// Respuesta del servidor a un envío de la ejecución de una prueba:
//  'ok'; 'finalizado' (409 con ese motivo: la prueba o el proyecto está finalizado, reintentar nunca va a servir);
//  'reintentar' (sin red, 5xx, 401, o cualquier otra cosa que pueda salir bien más tarde).
function _clasificarEnvioEjecucion(status, data) {
    const st = Number(status) || 0;
    if (st >= 200 && st < 300) return 'ok';
    if (st === 409 && data && data.reason === 'finalizado') return 'finalizado';
    return 'reintentar';
}

// ¿Lo que se quiso enviar (cuerpo JSON) trae contenido distinto del que tiene el servidor? Ignora fechas, tamaños y el
// resto de lo que se normaliza solo; compara resultado, conclusión, evidencias y los textos que escribe la persona.
function _ejecucionRechazadaDifiere(cuerpo, exec) {
    let b;
    try { b = typeof cuerpo === 'string' ? JSON.parse(cuerpo) : cuerpo; } catch (_) { return true; }
    if (!b || typeof b !== 'object') return true;
    const s = exec || {};
    const t = (v) => String(v == null ? '' : v).trim();
    if (t(b.status) !== t(s.status) || t(b.notes) !== t(s.notes)) return true;
    const ids = (a) => (Array.isArray(a) ? a.map(String) : []).sort().join('|');
    if (ids(b.evidence_ids) !== ids(s.evidence_ids)) return true;
    const metas = (o) => { try { const x = JSON.parse(o || ''); return Array.isArray(x && x.evidences) ? x.evidences : []; } catch (_) { return []; } };
    const mb = metas(b.observations), ms = metas(s.observations);
    if (mb.length !== ms.length) return true;
    const clave = (m) => String((m && (m.uid || m.step)) == null ? '' : (m.uid || m.step));
    const desc = (v) => { const x = t(v); return x === 'Evidencia pendiente' ? '' : x; };
    for (const m of mb) {
        const o = ms.find((x) => clave(x) === clave(m));
        if (!o) return true;
        if (desc(m.description) !== desc(o.description)) return true;
        for (const c of ['resultado', 'observacion', 'operacion', 'usuarioPrueba', 'rolPrueba', 'criterioRef']) {
            if (t(m[c]) !== t(o[c])) return true;
        }
    }
    return false;
}

// Envía la ejecución de una prueba. Devuelve { clase, data } (ver _clasificarEnvioEjecucion); sin respuesta, 'reintentar'.
async function _enviarEjecucion(projId, testId, cuerpo) {
    try {
        const resp = await fetch(
            `/api/projects/${encodeURIComponent(projId)}/executions/${encodeURIComponent(testId)}`,
            { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: cuerpo }
        );
        let data = null;
        if (!resp.ok) { try { data = await resp.json(); } catch (_) { data = null; } }
        return { clase: _clasificarEnvioEjecucion(resp.status, data), data };
    } catch (_) { return { clase: 'reintentar', data: null }; }
}

// Lo que el servidor tiene de las ejecuciones de un proyecto (una consulta para varios rechazos seguidos). Con tope de tiempo:
// una consulta colgada no debe frenar el vaciado de la cola; al vencer cuenta como «no se pudo consultar» y se reintenta.
let _ejecucionesServidorCache = null;   // { projId, ts, promesa }
let _topeConsultaEjecucionesMs = 10000;
function _ejecucionesDelServidor(projId) {
    const c = _ejecucionesServidorCache;
    if (c && c.projId === projId && Date.now() - c.ts < 3000) return c.promesa;
    const promesa = (async () => {
        const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
        const reloj = setTimeout(() => { if (ctl) ctl.abort(); }, _topeConsultaEjecucionesMs);
        try {
            const r = await fetch(`/api/projects/${encodeURIComponent(projId)}/executions?since=0`, { credentials: 'include', signal: ctl ? ctl.signal : undefined });
            if (!r.ok) throw new Error('sin respuesta');
            const d = await r.json();
            if (!d || !d.ok || !Array.isArray(d.executions)) throw new Error('respuesta inválida');
            return d.executions;
        } finally { clearTimeout(reloj); }
    })();
    _ejecucionesServidorCache = { projId, ts: Date.now(), promesa };
    promesa.catch(() => { if (_ejecucionesServidorCache && _ejecucionesServidorCache.promesa === promesa) _ejecucionesServidorCache = null; });
    return promesa;
}

// Aviso único (por tanda) de los cambios que el servidor no aceptó por estar finalizada la prueba.
const _rechazosFinalizada = { total: 0, conCopia: 0, alFinalizar: 0, timer: null };
function _avisarRechazosFinalizada(conCopia, alFinalizar) {
    const R = _rechazosFinalizada;
    R.total++;
    if (conCopia) R.conCopia++;
    if (alFinalizar) R.alFinalizar++;
    clearTimeout(R.timer);
    R.timer = setTimeout(() => {
        const n = R.total, k = R.conCopia, f = R.alFinalizar;
        R.total = 0; R.conCopia = 0; R.alFinalizar = 0; R.timer = null;
        let msg = n === 1
            ? 'Un cambio no se pudo enviar porque la prueba está finalizada. Se dejó la versión del servidor.'
            : n + ' cambios no se pudieron enviar porque las pruebas están finalizadas. Se dejó la versión del servidor.';
        if (f > 0) msg += ' La finalización que intentaste no se registró: ya estaba finalizado en el servidor (la prueba, su carpeta, su protocolo o el proyecto).';
        if (k > 0) msg += (k === 1 ? ' Lo que habías escrito distinto quedó guardado en este navegador.' : ' Lo que habías escrito distinto en ' + k + ' de ellas quedó guardado en este navegador.');
        showNotification(msg, 'info', 12000);
    }, 1500);
}

// Copia rechazada: «_ejecucionesRechazadas_<proyecto>» = { <prueba>: [ { at, cuerpo, imagenesLocales } ] }. Cada rechazo suma una
// entrada (no pisa la anterior). Tope de 20 entradas por proyecto: si ya hay 20 se descarta la más vieja antes de sumar.
// Devuelve true si quedó escrita y false si el navegador no la pudo guardar (sin lugar).
const _TOPE_COPIAS_RECHAZADAS = 20;
function _guardarEjecucionRechazada(projId, testId, cuerpo, imagenesLocales) {
    try {
        const clave = '_ejecucionesRechazadas_' + projId;
        let previo = {};
        try { previo = JSON.parse(localStorage.getItem(clave) || '{}') || {}; } catch (_) { previo = {}; }
        const lista = {};
        Object.keys(previo).forEach((t) => {
            const v = previo[t];
            lista[t] = Array.isArray(v) ? v.slice() : (v && typeof v === 'object' ? [v] : []);
        });
        const contar = () => Object.keys(lista).reduce((n, t) => n + lista[t].length, 0);
        while (contar() >= _TOPE_COPIAS_RECHAZADAS) {
            let mejorT = null, mejorAt = null;
            Object.keys(lista).forEach((t) => { if (lista[t].length) { const at = String(lista[t][0].at || ''); if (mejorT === null || at < mejorAt) { mejorT = t; mejorAt = at; } } });
            if (mejorT === null) break;
            lista[mejorT].shift();
        }
        Object.keys(lista).forEach((t) => { if (!lista[t].length) delete lista[t]; });
        (lista[testId] = lista[testId] || []).push({
            at: new Date().toISOString(),
            cuerpo: typeof cuerpo === 'string' ? cuerpo : JSON.stringify(cuerpo),
            imagenesLocales: Array.isArray(imagenesLocales) ? imagenesLocales : []
        });
        localStorage.setItem(clave, JSON.stringify(lista));
        return true;
    } catch (_) { return false; }
}

// Identidades (uid o paso) de las evidencias que el servidor tiene para una ejecución.
function _idsEvidenciaServidor(exec, projId) {
    const ids = new Set();
    if (!exec || !Array.isArray(exec.evidence_ids)) return null;
    const pref = projId + '_';
    for (const cid of exec.evidence_ids) {
        const local = String(cid).startsWith(pref) ? String(cid).slice(pref.length) : String(cid);
        const m = local.match(/_evidence_(.+)$/);
        if (m) ids.add(m[1]);
    }
    return ids;
}

// Evidencias de la copia local que el servidor no tiene. Cuando pasa a mandar el servidor se sueltan de la prueba; las que traen imagen
// (en memoria o ya en IndexedDB) se anotan con su clave de IndexedDB para que sigan recuperables: la imagen nunca se borra.
function _evidenciasLocalesSinServidor(test, exec, projId) {
    const ids = _idsEvidenciaServidor(exec, projId);
    if (!ids) return [];
    const out = [];
    for (const ev of (test.evidences || [])) {
        if (!ev || ev.isEmpty) continue;
        if (ids.has(ev.uid) || ids.has(String(ev.step))) continue;
        out.push({ ev, key: evidenceImageKey(test, ev), conImagen: !!(ev.image || ev.hasImage) });
    }
    return out;
}

// El servidor dijo que la prueba (o el proyecto) está finalizada: este cambio no se va a poder enviar nunca. Se guarda aparte lo
// que habías escrito si difiere de lo del servidor, la copia local pasa a ser la del servidor, y se avisa una vez. Devuelve true si
// quedó resuelto (el cambio sale de la cola) y false si todavía no se puede dar por resuelto: no se pudo consultar al servidor, o hay
// contenido distinto que no se pudo resguardar (nunca sale de la cola un cambio con contenido propio sin su copia guardada).
let _avisoSinResguardoDado = false;
async function _resolverEjecucionFinalizada(projId, testId, cuerpo, alFinalizar) {
    let lista;
    try { lista = await _ejecucionesDelServidor(projId); } catch (_) { return false; }
    const exec = lista.find((e) => e && e.test_id === testId) || null;
    // El servidor puede rechazar por estar finalizada la carpeta, el protocolo o el proyecto (o el snapshot) mientras la fila de la
    // prueba no está finalizada: solo una fila finalizada reemplaza lo local; si no, lo local de cierre se deja como está.
    const servidorFinal = !!(exec && exec.finalized);
    const act = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
    const test = (act === projId && typeof tests !== 'undefined') ? tests.find((t) => t.id === testId) : null;
    const soltadas = (servidorFinal && test) ? _evidenciasLocalesSinServidor(test, exec, projId) : [];
    const claves = soltadas.filter((x) => x.conImagen).map((x) => x.key);
    const difiere = _ejecucionRechazadaDifiere(cuerpo, exec);
    let guardada = false;
    if (difiere || claves.length) {
        // Una imagen que solo estaba en memoria se asegura en el almacenamiento local antes de soltar la evidencia.
        let imagenesAseguradas = true;
        for (const x of soltadas) {
            if (x.ev.image && typeof saveImageToDB === 'function') { try { await saveImageToDB(x.key, x.ev.image, { upload: false }); } catch (_) { imagenesAseguradas = false; } }
        }
        // Si una imagen solo en memoria no quedó escrita, no se suelta la evidencia ni se da por resuelto el cambio.
        guardada = imagenesAseguradas && _guardarEjecucionRechazada(projId, testId, cuerpo, claves);
        if (!guardada) {
            if (!_avisoSinResguardoDado) {
                _avisoSinResguardoDado = true;
                showNotification('No se pudo resguardar en este navegador lo que habías escrito en una prueba finalizada (falta lugar). El cambio sigue pendiente y no se pierde: liberá espacio del navegador y se reintenta solo.', 'error', 12000);
            }
            return false;
        }
    }
    // La copia en pantalla pasa a ser la del servidor (solo si ese proyecto es el abierto y la fila del servidor está finalizada).
    try {
        if (test && servidorFinal && _aplicarEjecucionServidor(test, exec, projId, true)) {
            if (typeof renderTests === 'function') renderTests();
            if (activeTestId === testId && typeof renderWorkArea === 'function') renderWorkArea();
            saveToStorage().catch(() => {});
        }
    } catch (_) {}
    _avisoSinResguardoDado = false;   // resuelto: un fallo posterior vuelve a avisar
    _avisarRechazosFinalizada(guardada, alFinalizar);
    return true;
}

async function _retryExecutionSync(payload) {
    const r = await _enviarEjecucion(payload.projId, payload.testId, payload.body);
    if (r.clase === 'ok') return true;
    if (r.clase === 'finalizado') return await _resolverEjecucionFinalizada(payload.projId, payload.testId, payload.body);
    return false;
}

let _flushingPendingSync = false;
let _flushOtraVez = false;      // llego un pedido de vaciado (p. ej. volvio la conexion) mientras se estaba vaciando: se repite al terminar
let _reabrirAgotados = true;   // la primera pasada de cada sesion vuelve a intentar lo que se habia dado por agotado
// Vacia la bandeja de salida. Con varias pestanas abiertas solo una la vacia a la vez (candado de la pagina); el servidor
// ademas es idempotente, asi que un envio repetido nunca duplica nada.
async function _flushPendingSyncQueue(ignorarEspera) {
    if (_flushingPendingSync) { if (ignorarEspera) _flushOtraVez = true; return; }
    if (navigator.onLine === false) return;  // ni intentar si el browser ya sabe que no hay red
    _flushingPendingSync = true;
    try {
        if (navigator.locks && navigator.locks.request) {
            await navigator.locks.request('vs-bandeja-salida', { ifAvailable: true }, async (lock) => {
                if (lock) await _vaciarBandeja(ignorarEspera);
            });
        } else {
            await _vaciarBandeja(ignorarEspera);
        }
    } finally {
        _flushingPendingSync = false;
    }
    if (_flushOtraVez) {
        _flushOtraVez = false;
        await _flushPendingSyncQueue(true);
    }
}
async function _vaciarBandeja(ignorarEspera) {
    {
        // Solo los campos propios de cada elemento (sin imagen ni snapshot); el contenido se trae unicamente del que se va a enviar.
        const items = (await _pendingSyncLivianos()).sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0));   // en el orden en que se hicieron
        // Las imágenes que IndexedDB no pudo guardar se reintentan desde memoria, igual que las de la cola.
        _evidMemoria.forEach((e, k) => { if (!items.some(i => i.key === k)) items.push(e); });
        const reabrir = _reabrirAgotados; _reabrirAgotados = false;
        for (const cabecera of items) {
            let item = cabecera;
            let ok = false;
            if (item.kind === 'evidence') {
                if (item.agotado && !reabrir) continue;
                if (!ignorarEspera && item.nextAt && item.nextAt > Date.now() && !(item.agotado && reabrir)) continue;
                // ¿Sigue pendiente? Si mientras tanto se confirmó una versión más nueva o se borró la imagen, no se sube la vieja.
                if (cabecera._liviano) {
                    const completo = (await _pendingSyncGet(item.key)) || (_evidMemoria.has(item.key) ? _evidMemoria.get(item.key) : null);
                    if (!completo) continue;
                    item = completo;
                } else if (!_evidMemoria.has(item.key) && !(await _pendingSyncHas(item.key))) continue;
                let c = 'reintentar';
                try { c = await _retryEvidenceUpload(item.payload); } catch (_) { c = 'reintentar'; }
                if (c === 'saltar') continue;
                if (c === 'ok' || c === 'rechazo') { await _quitarDeLaCola(item.payload.rawImageId); continue; }
                item.attempts = (item.agotado && reabrir ? 0 : (item.attempts || 0)) + 1;
                item.agotado = false;
                if (item.attempts >= _EVID_MAX_INTENTOS) {
                    item.agotado = true; item.nextAt = 0;
                    if (!_avisosEvidenciaDados.has('agotado')) {
                        _avisosEvidenciaDados.add('agotado');
                        showNotification('Hay evidencias que no se pudieron subir al servidor. Siguen guardadas en este navegador; se vuelve a intentar al abrir la página de nuevo.', 'error', 9000);
                    }
                } else {
                    item.nextAt = Date.now() + Math.min(20000 * Math.pow(2, item.attempts), 30 * 60 * 1000);
                }
                const est = _estadoImagenes.get(item.payload.rawImageId);
                if (est) { est.intentos = item.attempts; est.proximo = item.nextAt; est.agotado = !!item.agotado; item.motivo = est.motivo || item.motivo || ''; }
                if (await _pendingSyncPut(item)) _evidMemoria.delete(item.key); else _evidMemoria.set(item.key, item);
                // Sin conexion: no tiene sentido probar con el resto, que sigue en orden y se envia al volver (vs:reconectado).
                if (window.VS && window.VS.Storage && window.VS.Storage.conexion && window.VS.Storage.conexion() === 'caida') break;
                continue;
            }
            if (item.kind === 'snapshot') {
                // Espera creciente entre reintentos (20 s x 2^intentos, tope 5 min); la reconexion la salta.
                if (!ignorarEspera && item.nextAt && item.nextAt > Date.now()) continue;
                if (cabecera._liviano) { item = await _pendingSyncGet(item.key); if (!item) continue; }
                let c = 'reintentar';
                try { c = await _retrySnapshotSync(item.payload); } catch (_) { c = 'reintentar'; }
                if (c === 'ok' || c === 'conflicto' || c === 'rechazo') { await _pendingSyncDelete(item.key); continue; }
                item.attempts = (item.attempts || 0) + 1;
                item.nextAt = Date.now() + Math.min(20000 * Math.pow(2, item.attempts), 5 * 60 * 1000);
                // Si mientras tanto se encolo una copia mas nueva con la misma clave, no se la pisa con la vieja.
                const vigente = await _pendingSyncGet(item.key);
                if (vigente && vigente.createdAt === item.createdAt) await _pendingSyncPut(item);
                continue;
            }
            if (cabecera._liviano) { item = await _pendingSyncGet(item.key); if (!item) continue; }
            try {
                if (item.kind === 'execution') ok = await _retryExecutionSync(item.payload);
            } catch (_) { ok = false; }
            if (ok) await _pendingSyncDelete(item.key);
        }
        await _refreshPendingSyncIndicator();
    }
}

// Reconexion efectiva (paso 1.6): al volver la red del navegador, al responder el servidor tras haber estado caido (lo avisa
// storage-server con vs:reconectado, tambien cuando el servidor reinicia) o al abrir el proyecto, lo pendiente se envia solo,
// completo y en orden, sin esperar ninguna espera creciente, y se ve en el indicador ("N cambios sin enviar" -> "Todo enviado").
function _alReconectar() {
    _reabrirAgotados = true;                       // lo que se habia dado por agotado vuelve a intentarse
    _avisosEvidenciaDados.delete('agotado');
    _flushPendingSyncQueue(true).catch(() => {})
        .then(() => {
            const pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
            if (pid) return reconciliarImagenes(pid);
        }).catch(() => {});
}
window.addEventListener('vs:reconectado', _alReconectar);
['vs:sin-conexion', 'vs:reconectado', 'offline', 'online'].forEach((n) => window.addEventListener(n, () => { _refreshPendingSyncIndicator().catch(() => {}); }));
window.addEventListener('online', () => {
    _reabrirAgotados = true;
    if (window.VS && window.VS.Storage && window.VS.Storage.sondearAhora) window.VS.Storage.sondearAhora().catch(() => {});
    _flushPendingSyncQueue(true).catch(() => {});
});
// Volvio la red: lo que quedo esperando por falta de conexion se reintenta ya (sin esperar el turno creciente).
window.addEventListener('online', () => {
    let hubo = false;
    packageDocs.forEach(e => { if (e && e.retry && e.retry.reason === 'network') { delete e.retry; hubo = true; } });
    if (hubo) _syncDocsToServer().catch(() => {});
});
setTimeout(() => _flushPendingSyncQueue().catch(() => {}), 4000);  // por si quedó algo de una sesión anterior
setInterval(() => _flushPendingSyncQueue().catch(() => {}), 20000);

// ── Sync granular de ejecuciones de tests ────────────────────────────────────
// Cada test case tiene su propia fila en test_executions → múltiples usuarios
// pueden editar tests distintos en paralelo sin pisarse (no hay last-write-wins).

let _execPollLastTs = 0;   // timestamp del último poll exitoso

/**
 * Envía el estado de ejecución de UN test al servidor.
 * Fire-and-forget — nunca bloquea la UI.
 */
async function _syncTestExecution(projId, test, opciones) {
    if (!projId || !test) return;
    // Una prueba finalizada no se reenvía sola (autoguardado, abrirla en pantalla): el servidor no admite cambios y lo rechazaría
    // para siempre. Solo se envía cuando es la propia finalización (`opciones.alFinalizar`).
    if (test.finalized && !(opciones && opciones.alFinalizar)) return;
    const evidenceIds = (test.evidences || [])
        .filter(e => !e.isEmpty && (e.hasImage || e.image))
        .map(e => `${projId}_${evidenceImageKey(test, e)}`);
    const evidenceMeta = (test.evidences || [])
        .filter(e => !e.isEmpty)
        .map(e => {
            if (!e.uid && !_pruebaCongelada(test)) e.uid = _generateEvidenceUid();  // compat: evidencia vieja sin uid
            return {
                uid: e.uid,
                step: e.step,
                description: e.description,
                resultado: e.resultado,
                size: e.size,
                dimensions: e.dimensions,
                captureTimestamp: e.captureTimestamp,
                timestamp: e.timestamp,
                executor: e.executor,
                observacion: e.observacion || '',
                operacion: e.operacion || '',
                usuarioPrueba: e.usuarioPrueba || '',
                rolPrueba: e.rolPrueba || '',
                criterioRef: e.criterioRef || ''
            };
        });
    const body = JSON.stringify({
        status: test.resultado || '',
        notes: test.conclusion || '',
        finalized: test.finalized ? 1 : 0,
        evidence_ids: evidenceIds,
        observations: JSON.stringify({ evidences: evidenceMeta })
    });
    for (let attempt = 0; attempt < 3; attempt++) {
        const r = await _enviarEjecucion(projId, test.id, body);
        if (r.clase === 'ok') return;
        // Finalizada: reintentar no sirve. No entra en la cola; se deja la versión del servidor y se avisa.
        if (r.clase === 'finalizado') {
            if (await _resolverEjecucionFinalizada(projId, test.id, body, !!(opciones && opciones.alFinalizar))) return;
            break;
        }
        if (attempt < 2) await new Promise(r2 => setTimeout(r2, 1200 * (attempt + 1)));
    }
    // Los 3 intentos fallaron (sin red, server caído, etc.) -- encolar para
    // reintentar más tarde en vez de perder este resultado en silencio.
    _enqueuePendingSync('execution', `execution:${projId}:${test.id}`, { projId, testId: test.id, body });
}

/**
 * Aplica a UNA prueba local lo que el servidor tiene de su ejecución. Devuelve true si cambió algo.
 * `forzar`: la prueba está en pantalla pero igual se reemplaza (la del servidor manda), y se sueltan las evidencias que el servidor no tiene.
 */
function _aplicarEjecucionServidor(test, exec, projId2, forzar) {
    let changed = false;
    const isActiveTest = !forzar && test.id === activeTestId;
    // Con `forzar` solo manda una fila del servidor finalizada, y nunca se baja la marca de finalizada de la copia local.
    if (forzar && !exec.finalized) return false;
        // No pisar campos de TEXTO en edición activa del usuario local (resultado,
        // observaciones, finalizado). Las evidencias (fotos agregadas/borradas por el
        // OTRO usuario) sí se sincronizan igual más abajo aunque sea la prueba activa —
        // si no, dos personas mirando la misma prueba nunca se ven las fotos entre sí
        // hasta que una de las dos cierra y reabre la prueba.
        if (!isActiveTest) {
            if (exec.status !== undefined && test.resultado !== exec.status) {
                test.resultado = exec.status;
                changed = true;
            }
            if (exec.notes !== undefined && test.conclusion !== exec.notes) {
                test.conclusion = exec.notes;
                changed = true;
            }
            if (exec.finalized !== undefined) {
                const fin = !!exec.finalized;
                if (test.finalized !== fin && !(forzar && !fin)) { test.finalized = fin; changed = true; }
            }
        }
        // Decodificar metadata de evidencias desde observations (enviado por _syncTestExecution)
        let remoteEvidenceMeta = null;
        if (exec.observations) {
            try {
                const obs = JSON.parse(exec.observations);
                if (obs && Array.isArray(obs.evidences)) remoteEvidenceMeta = obs.evidences;
            } catch (_) {}
        }
        // Merge evidence_ids: sincronizar slots (agrega nuevos, elimina los borrados)
        //
        // 2026-10-07: antes esto emparejaba evidencias remoto<->local por NÚMERO DE
        // STEP -- si otra sesión reordenaba/borraba evidencias entre dos polls, el
        // step dejaba de identificar la misma evidencia físicamente y el merge mezclaba
        // metadata de una con la imagen de otra. Ahora empareja por `evidence.uid`
        // (identidad estable, nunca cambia). Compat con mensajes viejos (pestaña sin
        // este fix todavía abierta, sin uid): si el id remoto es puramente numérico se
        // sigue interpretando como step y se empareja contra `String(e.step)` -- no
        // rompe una pestaña vieja durante el rollout, simplemente no se beneficia de la
        // identidad estable hasta que recargue.
        if (Array.isArray(exec.evidence_ids)) {
            if (!test.evidences) test.evidences = [];
            const projPrefix = projId2 + '_';

            // Construir set de identidades (uid, o step como fallback) que existen en el servidor
            const remoteIds = new Set();
            for (const cid of exec.evidence_ids) {
                const localId = cid.startsWith(projPrefix) ? cid.slice(projPrefix.length) : cid;
                const idMatch = localId.match(/_evidence_(.+)$/);
                if (idMatch) remoteIds.add(idMatch[1]);
            }
            const findLocal = (id) => test.evidences.find(e => e.uid === id || String(e.step) === id);

            // Agregar/actualizar slots nuevos
            for (const cid of exec.evidence_ids) {
                const localId = cid.startsWith(projPrefix) ? cid.slice(projPrefix.length) : cid;
                const idMatch = localId.match(/_evidence_(.+)$/);
                if (!idMatch) continue;
                const remoteId = idMatch[1];
                const meta = remoteEvidenceMeta && remoteEvidenceMeta.find(m => (m.uid || String(m.step)) === remoteId);
                const step = meta ? meta.step : (/^\d+$/.test(remoteId) ? parseInt(remoteId, 10) : undefined);
                let ev = findLocal(remoteId);
                if (!ev) {
                    ev = { uid: (meta && meta.uid) || (/^\d+$/.test(remoteId) ? undefined : remoteId),
                           step, isEmpty: false, hasImage: true,
                           description: meta && meta.description || undefined,
                           resultado: meta && meta.resultado || undefined,
                           size: meta && meta.size || undefined,
                           dimensions: meta && meta.dimensions || undefined,
                           captureTimestamp: meta && meta.captureTimestamp || undefined,
                           timestamp: meta && meta.timestamp || undefined,
                           executor: meta && meta.executor || undefined,
                           observacion: meta && meta.observacion || undefined,
                           operacion: meta && meta.operacion || undefined,
                           usuarioPrueba: meta && meta.usuarioPrueba || undefined,
                           rolPrueba: meta && meta.rolPrueba || undefined,
                           criterioRef: meta && meta.criterioRef || undefined };
                    test.evidences.push(ev);
                    changed = true;
                } else {
                    if (!ev.uid && meta && meta.uid) { ev.uid = meta.uid; changed = true; }
                    if (!ev.hasImage) { ev.isEmpty = false; ev.hasImage = true; changed = true; }
                    if (meta) {
                        // Si el captureTimestamp cambió → imagen reemplazada → invalidar cache local
                        if (meta.captureTimestamp && ev.captureTimestamp && meta.captureTimestamp !== ev.captureTimestamp && ev.image) {
                            const _staleId = evidenceImageKey(test, ev);
                            ev.image = null;
                            ev._imgLoading = false;
                            ev._imgFailed = false;
                            deleteImageFromDB(_staleId).catch(() => {});
                            changed = true;
                        }
                        // Sobreescribir metadata con valores reales del servidor
                        const _defDesc = ['Evidencia pendiente', ''];
                        if (meta.description && (_defDesc.includes(ev.description || '') || meta.description !== ev.description)) { ev.description = meta.description; changed = true; }
                        if (meta.resultado && meta.resultado !== ev.resultado) { ev.resultado = meta.resultado; changed = true; }
                        if (meta.size && meta.size !== ev.size) { ev.size = meta.size; changed = true; }
                        if (meta.dimensions && meta.dimensions !== ev.dimensions) { ev.dimensions = meta.dimensions; changed = true; }
                        if (meta.captureTimestamp && meta.captureTimestamp !== ev.captureTimestamp) { ev.captureTimestamp = meta.captureTimestamp; changed = true; }
                        if (meta.timestamp && meta.timestamp !== ev.timestamp) { ev.timestamp = meta.timestamp; changed = true; }
                        if (meta.executor && meta.executor !== ev.executor) { ev.executor = meta.executor; changed = true; }
                        // Campos de texto editables — sincronización bidireccional
                        if (meta.observacion !== undefined && meta.observacion !== (ev.observacion || '')) { ev.observacion = meta.observacion; changed = true; }
                        if (meta.operacion !== undefined && meta.operacion !== (ev.operacion || '')) { ev.operacion = meta.operacion; changed = true; }
                        if (meta.usuarioPrueba !== undefined && meta.usuarioPrueba !== (ev.usuarioPrueba || '')) { ev.usuarioPrueba = meta.usuarioPrueba; changed = true; }
                        if (meta.rolPrueba !== undefined && meta.rolPrueba !== (ev.rolPrueba || '')) { ev.rolPrueba = meta.rolPrueba; changed = true; }
                        if (meta.criterioRef !== undefined && meta.criterioRef !== (ev.criterioRef || '')) { ev.criterioRef = meta.criterioRef; changed = true; }
                    }
                }
            }

            // Eliminar slots que ya no existen en el servidor (el otro usuario los borró)
            // Solo si el slot no tiene imagen descargada localmente
            const before = test.evidences.length;
            test.evidences = test.evidences.filter(ev => {
                if (remoteIds.has(ev.uid) || remoteIds.has(String(ev.step))) return true; // sigue existiendo en servidor
                // Con `forzar` (prueba finalizada) manda el servidor: lo local que él no tiene se suelta (la copia rechazada se guarda aparte).
                if (forzar) return !!ev.isEmpty;
                if (ev.isEmpty) return true;               // placeholder local — no tocar
                if (!ev.hasImage) return true;              // imagen capturada localmente — no tocar
                // Slot del servidor eliminado — limpiar también IndexedDB y memoria
                ev.image = null;
                deleteImageFromDB(evidenceImageKey(test, ev)).catch(() => {});
                return false;
            });
            if (test.evidences.length !== before) changed = true;
        }

    return changed;
}

/**
 * Poll cada 5s — descarga solo los tests actualizados desde la última vez.
 * Merge no-destructivo: nunca toca el test que el usuario está editando ahora.
 */
async function _pollTestExecutions() {
    const projId = window.ValidationSuite && window.ValidationSuite.projects &&
                   window.ValidationSuite.projects.getActiveId();
    if (!projId || !tests || !tests.length) return;
    try {
        const r = await fetch(
            `/api/projects/${encodeURIComponent(projId)}/executions?since=${_execPollLastTs}`,
            { credentials: 'include' }
        );
        if (!r.ok) return;
        const data = await r.json();
        if (!data.ok || !data.executions || !data.executions.length) {
            if (data.server_ts) _execPollLastTs = data.server_ts;
            return;
        }
        let changed = false;
        const projId2 = projId;  // capturar para cierre dentro del loop
        for (const exec of data.executions) {
            const test = tests.find(t => t.id === exec.test_id);
            if (!test) continue;
            if (_aplicarEjecucionServidor(test, exec, projId2, false)) changed = true;
        }
        _execPollLastTs = data.server_ts || _execPollLastTs;
        if (changed) {
            // Actualizar sidebar (badges de estado) sin interrumpir la edición activa
            if (typeof renderTests === 'function') renderTests();
            // Cargar imágenes en background para el test activo (si fue afectado)
            if (activeTestId) {
                const activeTest = tests.find(t => t.id === activeTestId);
                if (activeTest) {
                    const missingImgs = (activeTest.evidences || []).filter(ev =>
                        ev.hasImage && !ev.image && !ev.isEmpty
                    );
                    if (missingImgs.length && window.VS && window.VS.Storage) {
                        Promise.all(missingImgs.map(ev =>
                            fetchEvidenceFromServer(activeTest, ev)
                                .then(d => { if (d) ev.image = d; }).catch(() => {})
                        )).then(() => {
                            if (typeof renderWorkArea === 'function') renderWorkArea();
                        });
                    }
                }
            }
        }
    } catch (_) {}
}

// ── Reconciliación de imágenes al abrir el proyecto (paso 1.6) ────────────────────────────────────────────
// Reemplaza a la subida masiva única (con sus banderas _imgSynced_*) y a la bajada incremental. Compara las evidencias del
// proyecto (las que dicen las pruebas) con el índice del servidor y, SIEMPRE por huella:
//   (a) está en el servidor: si la copia de este navegador es la misma (su huella es la guardada o la que se recibió) no hace
//       nada; si es distinta, gana el servidor (salvo que esa imagen tenga una subida pendiente: la cola va primero);
//   (b) falta en el servidor y hay copia local (clave estable; las antiguas por paso se ignoran): la sube (de a 3), con el estado, la espera y la bandeja de siempre;
//   (c) no está en ningún lado: queda marcada "falta la imagen" y se avisa UNA vez con un resumen;
//   (d) está en el servidor pero ninguna prueba la nombra: se ignora (la reconciliación del servidor la lista).
// Si el servidor no responde no se descarta ni se avisa nada: se vuelve a correr al reconectar (vs:reconectado).
const _reconciliando = new Map();            // projectId -> promesa en curso (una sola corrida por proyecto)
window._imagenesFaltantes = window._imagenesFaltantes || new Set();

function reconciliarImagenes(projectId) {
    if (!projectId || !window.VS || !window.VS.Storage) return Promise.resolve(null);
    if (_reconciliando.has(projectId)) return _reconciliando.get(projectId);
    const correr = async () => {
        try { return await _reconciliarImagenes(projectId); }
        catch (e) { console.warn('[Reconciliar] Error:', e); return null; }
    };
    // Con varias pestañas del mismo proyecto abiertas, solo una reconcilia a la vez (las demás lo ven después por el índice).
    const p = (navigator.locks && navigator.locks.request)
        ? navigator.locks.request('vs-reconciliar-' + projectId, { ifAvailable: true }, (lock) => lock ? correr() : null)
        : correr();
    const q = Promise.resolve(p).finally(() => _reconciliando.delete(projectId));
    _reconciliando.set(projectId, q);
    return q;
}

async function _reconciliarImagenes(projectId) {
    const St = window.VS.Storage;
    // Con la pagina en pleno cambio de proyecto (o desactualizada) lo que hay en memoria NO es del proyecto activo: no se sube nada.
    const activo = () => {
        const pm = window.ValidationSuite && window.ValidationSuite.projects;
        if (!pm || (pm.pestanaDesactualizada && pm.pestanaDesactualizada())) return null;
        return pm.getActiveId();
    };
    if (activo() !== projectId) return null;
    const indice = St.fetchEvidenceIndex ? await St.fetchEvidenceIndex(projectId) : null;
    if (!indice) return { sinServidor: true };                       // sin respuesta: no se descarta nada, sin avisos
    const pref = projectId.replace(/[^a-zA-Z0-9_-]/g, '_') + '_';
    const aCompuesto = (localId) => (pref + localId).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300);
    const aLocal = (cid) => cid.startsWith(pref) ? cid.slice(pref.length) : cid;
    // Este inventario es COMPLETO: sirve para no pedir por clave una imagen que sabemos ausente (getImageFromDB).
    _markServerImageInventory(projectId, Object.keys(indice).map(aLocal));
    // Las evidencias que nombran las pruebas del proyecto abierto (no un volcado de todo IndexedDB).
    const claves = [];
    const vistas = new Set();
    for (const t of (typeof tests !== 'undefined' && Array.isArray(tests) ? tests : [])) {
        for (const ev of (t.evidences || [])) {
            if (!ev || ev.isEmpty || !(ev.hasImage || ev.image)) continue;
            const key = evidenceImageKey(t, ev);
            if (!vistas.has(key)) { vistas.add(key); claves.push({ key, ev, t }); }
        }
    }
    // Lo que ya tiene un envío en curso o en la cola va primero y no se toca acá.
    const cola = new Set((await _pendingSyncLivianos()).filter(i => i.kind === 'evidence').map(i => (i.payload && i.payload.rawImageId) || String(i.key).replace(/^evidence:/, '')));
    _evidMemoria.forEach((e, k) => cola.add((e.payload && e.payload.rawImageId) || String(k).replace(/^evidence:/, '')));
    const ocupada = (key) => cola.has(key) || _cadenaSubida.has(key) || ['subiendo', 'pendiente', 'error'].includes((_estadoImagenes.get(key) || {}).estado);
    const huellaDe = async (uri) => { try { const prep = await St.prepararEvidencia(uri); return prep && prep.sha256; } catch (_) { return null; } };

    const subir = [], bajar = [];
    let faltan = 0;
    for (const { key, ev, t } of claves) {
        if (activo() !== projectId) return null;                    // cambió de proyecto mientras tanto
        if (ocupada(key)) continue;
        const srv = indice[aCompuesto(key)];
        let local = await getImageFromDB(key, { serverFallback: false });
        if (!local && typeof ev.image === 'string' && ev.image.startsWith('data:')) local = ev.image;   // solo en memoria
        // Las claves antiguas por paso (<prueba>_evidence_<paso>) NO se usan para subir: son globales al navegador y podrían
        // traer la imagen de otro proyecto. Si no hay copia con la clave estable, la evidencia queda como "falta la imagen".
        if (srv) {
            if (!local) { bajar.push(key); continue; }
            const h = await huellaDe(local);
            if (h && h !== srv.sha256 && h !== srv.orig_sha256) bajar.push(key);   // distinta: gana el servidor
            window._imagenesFaltantes.delete(key);
            if (_estadoImagenes.get(key) && _estadoImagenes.get(key).estado === 'faltante') _setEstadoImagen(key, null);
        } else if (local) {
            subir.push({ key, local });
        } else {
            faltan++;
            window._imagenesFaltantes.add(key);
            _setEstadoImagen(key, 'faltante', { motivo: 'la imagen no está en este navegador ni en el servidor', projId: projectId });
        }
    }
    // (b) subir lo que falta, de a 3 (el mismo cupo que el resto de las subidas de imágenes)
    let subidas = 0, sinConfirmar = 0;
    let i = 0;
    const trabajador = async () => {
        while (i < subir.length) {
            const { key, local } = subir[i++];
            if (activo() !== projectId) return;
            await _subirEvidencia(key, local);
            const e = _estadoImagenes.get(key);
            if (!e) subidas++; else sinConfirmar++;                 // sin estado = confirmada
        }
    };
    await Promise.all([trabajador(), trabajador(), trabajador()]);
    // (a) bajar las que faltan o difieren, en lotes de 12 por pedido
    let bajadas = 0;
    const LOTE = 12;
    for (let j = 0; j < bajar.length; j += LOTE) {
        const grupo = bajar.slice(j, j + LOTE).map(aCompuesto);
        let res = St.fetchEvidenceBatchByCompoundIds ? await St.fetchEvidenceBatchByCompoundIds(projectId, grupo).catch(() => null) : null;
        if (!res) {
            res = {};
            for (const cid of grupo) res[cid] = await St.fetchEvidenceByCompoundId(projectId, cid).catch(() => null);
        }
        for (const cid of grupo) {
            const data = res[cid];
            if (!data) continue;
            const local = aLocal(cid);
            if (ocupada(local)) continue;                           // mientras bajaba, se subió o se cambió: no se pisa
            await saveImageToDB(local, data, { upload: false }).catch(() => {});
            for (const t of tests) for (const ev of (t.evidences || [])) if (ev && ev.image && evidenceImageKey(t, ev) === local) ev.image = data;
            bajadas++;
        }
    }
    if (bajadas > 0) {
        if (typeof renderWorkArea === 'function') renderWorkArea();
        else if (typeof renderTests === 'function') renderTests();
    }
    if (subidas || faltan || sinConfirmar) {
        const partes = [];
        if (subidas) partes.push(`${subidas} imagen(es) enviada(s) al servidor`);
        if (faltan) partes.push(`${faltan} evidencia(s) sin imagen (no está en este navegador ni en el servidor)`);
        if (sinConfirmar) partes.push(`${sinConfirmar} sin enviar todavía (se reintenta sola)`);
        showNotification('Imágenes del proyecto: ' + partes.join('; ') + '.', faltan ? 'warning' : 'info', 7000);
    }
    return { subidas, bajadas, faltan, sinConfirmar };
}

/* ====================================================================
   VARIABLES GLOBALES
   ==================================================================== */

// Arrays de datos principales - JERARQUÍA DE 3 NIVELES
let protocols = [];  // Nivel 1: Protocolos (IQ, OQ, PQ)
let groups = [];     // Nivel 2: Carpetas (dentro de protocolos)
let tests = [];      // Nivel 3: Pruebas (dentro de carpetas)

// PAQUETE DOCUMENTAL — multi-doc state (Fase B)
// Almacena los JSONs completos de los docs del paquete (URS, RA, IRA,
// PIQ, IIQ, POQ, IOQ, MTR, etc.) para permitir trazabilidad cruzada.
// Cada entrada: { type, code, version, title, data, fileName, loadedAt, derivedRefs }
let packageDocs = [];

// IDs activos
let activeTestId = null;
let activeProtocolId = null;

// Información del sistema (PROYECTO = nivel 0)
let systemInfo = {
    // Empresa & contexto
    empresa: '',
    cliente: '',
    // Sistema validado
    nombreSistema: '',
    codigoSistema: '',
    versionSistema: '',
    categoriaGamp: '',
    tipoSistema: '',
    proveedor: '',
    // Personas (revisor/aprobador/auditor; ejecutor va en variable separada)
    revisor: '',
    aprobador: '',
    auditor: '',
    // Período
    fechaInicio: '',
    fechaCierre: '',
    notasProyecto: ''
};

// Datos del proyecto
let projectData = {
    finalized: false,
    conclusion: '',
    resultado: ''
};

// Ejecutor
let executor = '';

// Imagen pendiente de procesar
let pendingImage = {
    data: null,
    size: null,
    dimensions: null,
    captureTimestamp: null
};

// Índice de inserción (para insertar ANTES)
let insertBeforeIndex = null;

let fabricCanvas = null;
let currentEditingIndex = null;
let editorHistory = [];
let editorHistoryIndex = -1;
let currentDrawColor = '#000000';

/* ====================================================================
   INICIALIZACIÓN
   ==================================================================== */

document.addEventListener('DOMContentLoaded', async function () {
    // console.log('🚀 Sistema inicializando...');

    // ── Bootstrap multi-proyecto ──
    // Hidrata el localStorage `vscTestsData_v3` desde el proyecto activo (si lo hay)
    // ANTES de loadFromStorage(). Si es la primera vez con multi-proyecto, migra
    // los datos existentes a un "Proyecto inicial" sin perder nada.
    if (window.ValidationSuite && window.ValidationSuite.projects) {
        try { await window.ValidationSuite.projects.bootstrap(); }
        catch (e) { console.warn('[projects] bootstrap falló:', e); }
    }

    // Inicializar IndexedDB PRIMERO
    try {
        await initIndexedDB();
    // //         console.log('✅ IndexedDB listo');

        // Mostrar estadísticas de uso
        const stats = await getDBStats();
        // console.log('📊 Uso de almacenamiento:', {
        //     imágenes: stats.count,
        //     uso: `${(stats.usage / 1024 / 1024).toFixed(2)} MB`,
        //     cuota: `${(stats.quota / 1024 / 1024).toFixed(2)} MB`,
        //     porcentaje: `${stats.usagePercent}%`
        // });
    } catch (error) {
    // //         console.error('❌ Error inicializando IndexedDB:', error);
        showNotification('Advertencia: IndexedDB no disponible. Capacidad limitada.', 'warning');
    }

    // Cargar datos guardados
    await loadFromStorage();
    if (_crearEspejoFicha()) window.SVFichaEspejo.activo.traer();   // sin esperar: si la ficha no responde, queda el comportamiento de siempre

    // Bulk sync: subir imágenes locales al servidor (primera vez por proyecto)
    // Se ejecuta en background para no bloquear la UI
    setTimeout(async () => {
        try {
            const _pmR = window.ValidationSuite && window.ValidationSuite.projects;
            const projId = _pmR && _pmR.getActiveId && !(_pmR.pestanaDesactualizada && _pmR.pestanaDesactualizada())
                ? _pmR.getActiveId() : null;
            if (projId) {
                // Reconciliar las imágenes del proyecto con el servidor (sube lo que falta, baja lo que difiere; por huella)
                await reconciliarImagenes(projId);
            }
            // Las imágenes ya NO se precargan todas en memoria al arrancar: cada evidencia se trae al
            // mostrarla (renderWorkArea) y las exportaciones (PDF, AEX, sesión) las piden al momento.
            if (typeof renderWorkArea === 'function') renderWorkArea();
        } catch (_) {}
    }, 3000);

    // Inicializar UI
    initUI();

    // Sincronizar campos del sistema
    syncSystemFields();

    // Renderizar lista de tests
    renderTests();

    // Fase B.2 — Renderizar panel del paquete documental si hay docs cargados
    if (typeof renderPackagePanel === 'function') {
        renderPackagePanel();
    }

    // Auto-save cada 30 segundos (con la clasica oculta no se guarda a ciegas: cada accion ya guarda)
    setInterval(() => { if (_svVisible()) saveToStorage(); }, 30000);

    // Poll de ejecuciones: detectar cambios de otros usuarios cada 5s
    // Llamada inmediata para que Federico vea los datos de Lucas desde el primer render
    if (_svVisible()) _pollTestExecutions();
    setInterval(() => { if (_svVisible()) _pollTestExecutions(); }, 5000);

    // Merge estructural sin reload: cubre el caso común (la sesión que subió el snapshot
    // más nuevo agregó protocolos/carpetas/tests) sin pedirle al usuario que haga clic en
    // "Actualizar" y pierda el estado de la pantalla. Si en cambio detecta que algo que
    // tenemos localmente ya NO está en el remoto (lo borraron en la otra sesión), no toca
    // nada — ese caso sigue el camino viejo del banner manual, que es más seguro que borrar
    // algo de debajo del usuario sin que lo vea venir.
    function _planStructuralMerge(remoteSnapshot) {
        const idsOf = (arr) => new Set((arr || []).map(x => x && x.id).filter(Boolean));
        const localProtocolIds = idsOf(protocols);
        const localGroupIds = idsOf(groups);
        const localTestIds = idsOf(tests);
        const remoteProtocolIds = idsOf(remoteSnapshot.protocols);
        const remoteGroupIds = idsOf(remoteSnapshot.groups);
        const remoteTestIds = idsOf(remoteSnapshot.tests);

        const hasRemovals =
            [...localProtocolIds].some(id => !remoteProtocolIds.has(id)) ||
            [...localGroupIds].some(id => !remoteGroupIds.has(id)) ||
            [...localTestIds].some(id => !remoteTestIds.has(id));
        if (hasRemovals) return null;

        return {
            addedProtocols: (remoteSnapshot.protocols || []).filter(p => !localProtocolIds.has(p.id)),
            addedGroups: (remoteSnapshot.groups || []).filter(g => !localGroupIds.has(g.id)),
            addedTests: (remoteSnapshot.tests || []).filter(t => !localTestIds.has(t.id))
        };
    }

    function _applyStructuralMerge(plan) {
        plan.addedProtocols.forEach(p => protocols.push(p));
        plan.addedGroups.forEach(g => groups.push(g));
        plan.addedTests.forEach(t => {
            if (!Array.isArray(t.evidences)) t.evidences = [];
            tests.push(t);
        });
        if (typeof renderTests === 'function') renderTests();
    }

    // Cross-browser sync: detectar proyectos en el servidor que este browser no tiene activos,
    // o cambios estructurales (nombres de prueba, carpetas, altas/bajas) del MISMO proyecto
    // subidos por otro usuario. Antes esto corría UNA SOLA VEZ, 2s después de cargar la
    // página — si las dos cuentas ya tenían la pestaña abierta cuando una editaba un nombre
    // o carpeta, la otra nunca se enteraba sin recargar. Ahora se repite cada 15s (además del
    // primer chequeo a los 2s) para que la colaboración funcione con ambas pestañas abiertas.
    async function _checkServerProjectUpdates() {
        try {
            if (!window.ValidationSuite || !window.ValidationSuite.projects || !window.VS || !window.VS.Storage) return;
            const localId = window.ValidationSuite.projects.getActiveId();
            // Documentos: si cambio algo en el servidor (docsSig), se traen sin banner. Aparte del resto del proyecto.
            // Un solo /rev por ciclo: la misma respuesta sirve para los documentos (docsSig) y para el proyecto (rev).
            let revInfo = null;
            if (localId) {
                try { revInfo = await window.VS.Storage.getRevInfo(localId); } catch (_) { revInfo = null; }
                try { await _vsPollDocs(localId, revInfo); } catch (e) { console.warn('[docs] sondeo de documentos fallo:', e); }
            }
            // Con base de diferencias: sincronización completa en ambos sentidos (sube lo pendiente y
            // baja lo que otras sesiones cambiaron), sin listar proyectos ni bajar el snapshot entero.
            if (localId && window.VS.Storage.hasDeltaBase && window.VS.Storage.hasDeltaBase(localId)) {
                const srvRev0 = revInfo ? revInfo.rev : null;
                const hayNuevo = srvRev0 !== null && srvRev0 > window.VS.Storage.getBaseRev(localId) + 0.001;
                let snapLocal = null;
                const _duenoCopia = window.ValidationSuite.projects.getActiveId();   // a quien pertenece la copia de trabajo, tomado al leerla
                try { snapLocal = JSON.parse(window.VS.Storage.getCopiaMem(localId) || localStorage.getItem('vscTestsData_v3') || 'null'); } catch (_) {}
                // El id se capturo antes de esperar a la red: si la pagina cambio de proyecto mientras tanto, la copia de trabajo
                // ya es la del destino y NO se sube bajo el id de origen.
                const _pmS = window.ValidationSuite.projects;
                if (_pmS.getActiveId() !== localId || (_pmS.pestanaDesactualizada && _pmS.pestanaDesactualizada())) return;
                if (snapLocal) await window.VS.Storage.syncProject(localId, snapLocal, undefined, { force: hayNuevo, contentProjectId: _duenoCopia });
                return;
            }
            // Consulta liviana: si la revisión del servidor es la que ya tenemos, no hay nada que
            // bajar ni que listar (antes se listaban todos los proyectos cada 15 s).
            if (localId && window.VS.Storage.getRev) {
                const srvRev = revInfo ? revInfo.rev : null;
                if (srvRev !== null && srvRev > 0 && srvRev <= window.VS.Storage.getBaseRev(localId) + 0.001) return;
            }
            const serverList = await window.VS.Storage.listProjects();
            if (!serverList || !serverList.length) return;
            const real = serverList.slice();
            if (!real.length) return;
            // Si el browser no tiene proyecto, o tiene un proyecto distinto al más reciente del servidor
            real.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
            const newest = real[0];
            if (localId && localId === newest.id) {
                // Mismo proyecto — ver si el server tiene versión más nueva.
                // _serverSyncFrom_ solo se actualiza cuando BAJAMOS del server (no al subir),
                // así que un upload propio no confunde la comparación.
                const lastSyncFrom = parseFloat(localStorage.getItem(`_serverSyncFrom_${localId}`)) || 0;
                const serverUpdated = newest.updated_at || 0;
                if (serverUpdated > lastSyncFrom + 5) {  // 5s de tolerancia
                    // Descargar imágenes nuevas en background sin recargar
                    const imageSyncPromise = reconciliarImagenes(localId).catch(() => {});
                    // Intentar mergear los cambios estructurales (altas de protocolo/
                    // carpeta/test) sin pedirle al usuario que recargue la página.
                    let plan = null;
                    try {
                        const entry = await window.ValidationSuite.projects.downloadFromServer(localId, { skipDocs: true });
                        if (entry && entry.snapshot) plan = _planStructuralMerge(entry.snapshot);
                    } catch (e) {
                        console.warn('[cross-browser sync] descarga para merge falló:', e);
                    }
                    if (plan) {
                        const added = plan.addedProtocols.length + plan.addedGroups.length + plan.addedTests.length;
                        if (added > 0) {
                            _applyStructuralMerge(plan);
                            showNotification(`${added} elemento(s) nuevo(s) del proyecto sincronizados`);
                        }
                        await imageSyncPromise;
                        localStorage.setItem(`_serverSyncFrom_${localId}`, String(serverUpdated));
                        if (added > 0) saveToStorage().catch(() => {});
                        return;
                    }
                    imageSyncPromise.then(() => localStorage.setItem(`_serverSyncFrom_${localId}`, String(serverUpdated)));
                    // Fallback: hubo borrados u otro cambio que no podemos auto-mergear con
                    // seguridad (ver _planStructuralMerge) -> banner manual, como antes.
                    if (!document.getElementById('_serverUpdateBanner')) {
                        const ub = document.createElement('div');
                        ub.id = '_serverUpdateBanner';
                        ub.style.cssText = 'position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:var(--sv-marino);color:var(--sv-superficie);padding:12px 20px;border-radius:8px;display:flex;align-items:center;gap:14px;z-index:99990;box-shadow:0 8px 24px color-mix(in srgb, var(--sv-marino) 35%, transparent);font-size:13px;max-width:92vw;';
                        ub.innerHTML = `<span>Hay cambios nuevos del proyecto en el servidor.</span>
                            <button id="_btnReloadUpdate" style="background:var(--sv-superficie);color:var(--sv-marino);border:none;border-radius:6px;padding:7px 16px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap;">Actualizar</button>
                            <button id="_btnDismissUpdate" style="background:none;border:none;color:var(--sv-sobre-marino);font-size:16px;cursor:pointer;line-height:1;padding:0 4px;">✕</button>`;
                        document.body.appendChild(ub);
                        document.getElementById('_btnDismissUpdate').onclick = () => ub.remove();
                        document.getElementById('_btnReloadUpdate').onclick = async () => {
                            ub.querySelector('#_btnReloadUpdate').textContent = 'Actualizando…';
                            ub.querySelector('#_btnReloadUpdate').disabled = true;
                            try {
                                await window.ValidationSuite.projects.switchTo(localId);
                                reconciliarImagenes(localId).catch(() => {});
                            } catch (e) {
                                alert('Error al actualizar: ' + e.message);
                                ub.remove();
                            }
                        };
                    }
                }
                return;
            }
            // Este banner ofrece CAMBIAR de proyecto -- solo tiene sentido si el browser
            // todavía no eligió uno a propósito (recién abierto). Si ya
            // hay un proyecto real activo, no hay que insistir con otro solo porque alguien
            // lo tocó más recientemente en otro lado -- eso no significa que haga falta
            // abandonar en lo que se está trabajando. El merge/banner de "este MISMO
            // proyecto tiene cambios" (arriba) sigue andando igual, sin esto.
            if (localId) return;

            // Mostrar banner persistente (idempotente: sin esto, al pasar a chequeo periódico
            // se apilaría un banner nuevo en cada tick mientras la condición siga siendo cierta)
            if (document.getElementById('_serverSyncBanner')) return;
            const banner = document.createElement('div');
            banner.id = '_serverSyncBanner';
            banner.style.cssText = 'position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:var(--sv-marino);color:var(--sv-superficie);padding:12px 20px;border-radius:8px;display:flex;align-items:center;gap:14px;z-index:99990;box-shadow:0 8px 24px color-mix(in srgb, var(--sv-marino) 35%, transparent);font-size:13px;max-width:92vw;';
            const _varios = real.length > 1;
            const _nombre = escUsuario(newest.name || '');
            banner.innerHTML = (_varios
                ? `<span>El servidor tiene <strong>${real.length} proyectos</strong>. Elegí cuál abrir.</span>`
                : `<span>El servidor tiene el proyecto <strong>${_nombre}</strong> disponible.</span>`) +
                `<button id="_btnLoadServer" style="background:var(--sv-superficie);color:var(--sv-marino);border:none;border-radius:6px;padding:7px 16px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap;">${_varios ? 'Elegir proyecto' : 'Cargar proyecto'}</button>
                <button id="_btnDismissServer" style="background:none;border:none;color:var(--sv-sobre-marino);font-size:16px;cursor:pointer;line-height:1;padding:0 4px;">✕</button>`;
            document.body.appendChild(banner);
            document.getElementById('_btnDismissServer').onclick = () => banner.remove();
            document.getElementById('_btnLoadServer').onclick = async () => {
                if (_varios && typeof window.openProjectsModal === 'function') { banner.remove(); window.openProjectsModal(); return; }
                banner.querySelector('#_btnLoadServer').textContent = 'Cargando…';
                banner.querySelector('#_btnLoadServer').disabled = true;
                try {
                    await window.ValidationSuite.projects.switchTo(newest.id);
                    // Descargar imágenes de evidencia del servidor a IndexedDB local
                    reconciliarImagenes(newest.id).catch(() => {});
                } catch (e) {
                    alert('Error al cargar el proyecto: ' + e.message);
                    banner.remove();
                }
            };
        } catch (e) {
            console.warn('[cross-browser sync]', e);
        }
    }
    // Cambios de otras sesiones (y elementos que el servidor rechazó por conflicto): se aplican a lo
    // que se ve en pantalla. Gana siempre la versión del servidor para ese elemento.
    function _applyServerChangesToLive(detail) {
        const pid = detail && detail.projectId;
        const act = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (!pid || pid !== act) return;
        const sc = detail.serverChanges || {};
        const conflicts = detail.conflicts || [];
        let n = 0;
        const reemplazar = (lista, srv, esTest) => {
            const i = lista.findIndex(e => e && e.id === srv.id);
            if (i >= 0) {
                if (esTest) {
                    // conservar en memoria las imágenes ya cargadas de las evidencias que siguen siendo las mismas
                    const imgs = {};
                    (lista[i].evidences || []).forEach(e => { if (e.uid && e.image) imgs[e.uid] = e.image; });
                    (srv.evidences || []).forEach(e => { if (e.uid && imgs[e.uid] && !e.image) { e.image = imgs[e.uid]; delete e.hasImage; } });
                }
                lista[i] = srv;
            } else {
                if (esTest && !Array.isArray(srv.evidences)) srv.evidences = [];
                lista.push(srv);
            }
            n++;
        };
        (sc.protocols || []).forEach(p => reemplazar(protocols, p, false));
        (sc.groups || []).forEach(g => reemplazar(groups, g, false));
        (sc.tests || []).forEach(t => reemplazar(tests, t, true));
        const quitar = (lista, ids) => (ids || []).forEach(id => {
            const i = lista.findIndex(e => e && String(e.id) === String(id));
            if (i >= 0) { lista.splice(i, 1); n++; }
        });
        quitar(tests, (sc.removed || {}).tests); quitar(groups, (sc.removed || {}).groups); quitar(protocols, (sc.removed || {}).protocols);
        if (activeTestId && !tests.some(t => t.id === activeTestId)) activeTestId = null;
        const meta = sc.meta || {};
        if (meta.projectData) { Object.keys(projectData).forEach(k => delete projectData[k]); Object.assign(projectData, meta.projectData); n++; }
        if (typeof meta.executor === 'string') {
            executor = meta.executor;
            const ej = document.getElementById('ejecutor'); if (ej) ej.value = meta.executor;
            n++;
        }
        // Datos del sistema (el resto de las claves meta que sincroniza el servidor): a los
        // datos vivos y al formulario; si no, la pantalla seguia mostrando lo viejo y el siguiente delta lo revertia.
        if (meta.systemInfo && typeof meta.systemInfo === 'object') {
            const si = meta.systemInfo;
            ['empresa', 'cliente', 'nombreSistema', 'codigoSistema', 'versionSistema', 'categoriaGamp', 'tipoSistema', 'proveedor',
             'revisor', 'aprobador', 'auditor', 'fechaInicio', 'fechaCierre', 'notasProyecto'].forEach((k) => {
                const el = document.getElementById(k); if (el) el.value = si[k] || '';
            });
            systemInfo = si;
            n++;
        }
        if (n > 0 || conflicts.length) {
            try { renderTests(); } catch (_) {}
            try { if (typeof renderWorkArea === 'function') renderWorkArea(); } catch (_) {}
            saveToStorage().catch(() => {});
            reconciliarImagenes(pid).catch(() => {});
        }
        if (conflicts.length) {
            showNotification(`⚠ ${conflicts.length} elemento(s) fueron modificados en otra sesión: se conservó la versión del servidor`, 'error');
        } else if (n > 0) {
            showNotification(`${n} cambio(s) de otra sesión sincronizados`);
        }
    }
    window.addEventListener('vs:sync-rejected', (ev) => {
        const v = ((ev.detail && ev.detail.violations) || []).join('; ');
        const ahora = Date.now();
        if (window._lastSyncRejected && window._lastSyncRejected.v === v && ahora - window._lastSyncRejected.t < 60000) return;
        window._lastSyncRejected = { v, t: ahora };
        _avisosGuardadoDados.add('El servidor no aceptó el guardado: ' + v);   // el mismo motivo no se repite con el aviso general
        showNotification('El servidor rechazó el cambio: ' + v, 'error');
    });
    // El servidor no acepta cambios de datos de proyecto ni reaperturas en un proyecto cerrado: un solo aviso por proyecto y sesion;
    // el almacenamiento deja de intentar (no hay bucle de reintentos ni un aviso por cada guardado).
    const _cerradosAvisados = new Set();
    window.addEventListener('vs:proyecto-cerrado', (ev) => {
        const pid = ev && ev.detail && ev.detail.projectId;
        if (!pid || _cerradosAvisados.has(pid) || document.getElementById('_proyectoCerradoBanner')) return;
        _cerradosAvisados.add(pid);
        // Lo rechazado queda solo en esta copia: se ofrece traer la version del servidor (descarta lo local rechazado, como en un conflicto).
        const cb = document.createElement('div');
        cb.id = '_proyectoCerradoBanner';
        cb.style.cssText = 'position:fixed;top:16px;left:50%;transform:translateX(-50%);background:var(--sv-error);color:var(--sv-superficie);padding:14px 22px;border-radius:8px;display:flex;align-items:center;gap:16px;z-index:99995;box-shadow:0 4px 18px color-mix(in srgb, var(--sv-marino) 45%, transparent);font-size:13px;max-width:92vw;';
        const msg = document.createElement('span'); msg.textContent = _vsMotivoTexto('proyecto_cerrado_datos');
        const btn = document.createElement('button');
        btn.id = '_btnCerradoTraer'; btn.textContent = 'Traer la versión del servidor';
        btn.style.cssText = 'background:var(--sv-superficie);color:var(--sv-error);border:none;border-radius:5px;padding:8px 16px;font-size:13px;font-weight:700;cursor:pointer;white-space:nowrap;';
        btn.onclick = async () => { if (await _vsTraerVersionServidor(pid, btn, 'Traer la versión del servidor')) { _cerradosAvisados.delete(pid); cb.remove(); } };   // el aviso se va solo si la versión del servidor se trajo
        cb.appendChild(msg); cb.appendChild(btn);
        document.body.appendChild(cb);
    });
    window.addEventListener('vs:server-changes', (ev) => {
        try { _applyServerChangesToLive(ev.detail); } catch (e) { console.warn('[sync] no se pudo aplicar cambios del servidor:', e); }
    });

    // Un guardado se cortó por tiempo y el reintento chocó (409): se relee el servidor para ver si ya tenía lo guardado.
    // Mientras se comprueba no se habla de conflicto; si el servidor difiere, sale el aviso de conflicto de abajo.
    window.addEventListener('vs:guardado-verificando', () => {
        showNotification('El servidor tardó en responder; verificando…', 'info', 6000);
    });

    // El servidor rechazó una subida porque la copia de este navegador (IndexedDB/localStorage) está
    // atrasada: se avisa y se ofrece bajar la versión del servidor. Nada se pisa en silencio.
    window.addEventListener('vs:snapshot-conflict', (ev) => {
        const pid = ev && ev.detail && ev.detail.projectId;
        if (!pid || document.getElementById('_snapshotConflictBanner')) return;
        const cb = document.createElement('div');
        cb.id = '_snapshotConflictBanner';
        cb.style.cssText = 'position:fixed;top:16px;left:50%;transform:translateX(-50%);background:var(--sv-error);color:var(--sv-superficie);padding:14px 22px;border-radius:8px;display:flex;align-items:center;gap:16px;z-index:99995;box-shadow:0 4px 18px color-mix(in srgb, var(--sv-marino) 45%, transparent);font-size:13px;max-width:92vw;';
        cb.innerHTML = '<span><strong>Esta copia está desactualizada.</strong> El servidor tiene una versión más nueva del proyecto y tus últimos cambios en este navegador <strong>no se guardaron</strong>. No edites más: actualizá desde el servidor.</span>' +
            '<button id="_btnConflictReload" style="background:var(--sv-superficie);color:var(--sv-error);border:none;border-radius:5px;padding:8px 16px;font-size:13px;font-weight:700;cursor:pointer;white-space:nowrap;">Actualizar desde el servidor</button>';
        document.body.appendChild(cb);
        document.getElementById('_btnConflictReload').onclick = () => _vsTraerVersionServidor(pid, document.getElementById('_btnConflictReload'), 'Actualizar desde el servidor');
    });

    setTimeout(() => { if (_svVisible()) _checkServerProjectUpdates(); }, 2000);
    setInterval(() => { if (_svVisible()) _checkServerProjectUpdates(); }, 15000);
    // Al volver a mostrar la clasica (pestana o iframe) se consulta enseguida, sin esperar al proximo ciclo.
    if (window.SVVista) window.SVVista.alVolver(() => { _pollTestExecutions(); _checkServerProjectUpdates(); });

    // Forzar sync al servidor cuando el usuario oculta la tab (cambia de navegador/pestaña)
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden' &&
            window.ValidationSuite && window.ValidationSuite.projects &&
            window.ValidationSuite.projects.getActiveId()) {
            window.ValidationSuite.projects.saveCurrentToActive().catch(() => {});
        }
    });

    // Llamar a initExportModalHandlers cuando se inicializa la app
    initExportModalHandlers();

    // También inicializar cuando se abre el modal
    const originalShowModal = showModal;
    showModal = function (modalId) {
        originalShowModal(modalId);
        if (modalId === 'modalExportSummary') {
            initExportModalHandlers();
        }
    };

    // //     console.log('✅ Sistema listo');
});

/* ====================================================================
   FUNCIONES DE ALMACENAMIENTO
   ==================================================================== */

/**
 * Migrar datos de v2.5 a v3.0
 * @param {Object} oldData - Datos en formato v2.5
 */
function migrateFromV2ToV3(oldData) {
    // //     console.log('Iniciando migración v2.5 → v3.0');

    // Agregar systemInfo vacío si no existe
    if (!oldData.systemInfo) {
        oldData.systemInfo = {
            empresa: '',
            nombreSistema: '',
            codigoSistema: '',
            proveedor: '',
            revisor: '',
            aprobador: ''
        };
    } else {
        // Asegurar campos nuevos en systemInfo existente
        if (!oldData.systemInfo.revisor) oldData.systemInfo.revisor = '';
        if (!oldData.systemInfo.aprobador) oldData.systemInfo.aprobador = '';
    }

    // Agregar protocols vacío (NUEVO en v3.0)
    if (!oldData.protocols) {
        oldData.protocols = [];
    // //         console.log('✓ protocols agregado (vacío - usuario deberá crear)');
    }

    // Actualizar versión
    oldData.version = '3.0';

    // Mantener executor (ya existía)
    if (!oldData.executor) {
        oldData.executor = '';
    }

    // Mantener groups (ya existían - ahora pueden tener protocolId)
    if (!oldData.groups) {
        oldData.groups = [];
    }

    // Mantener tests (ya existían)
    if (!oldData.tests) {
        oldData.tests = [];
    }

    // Mantener projectData (ya existía)
    if (!oldData.projectData) {
        oldData.projectData = {
            finalized: false,
            conclusion: '',
            resultado: ''
        };
    }

    // Guardar datos migrados en nueva key
    localStorage.setItem('vscTestsData_v3', JSON.stringify(oldData));

    // //     console.log('✓ Migración completada exitosamente');
    // //     console.log('✓ Sesión guardada como v3.0');

    showNotification('Sesión migrada a v3.0 correctamente');

    return oldData;
}

function _scheduleProjectSnapshotSync() {
    if (window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId()) {
        clearTimeout(window._projectSnapshotSyncTO);
        const _idProgramado = window.ValidationSuite.projects.getActiveId();   // el contenido de este guardado es de ESTE proyecto
        window._projectSnapshotSyncTO = setTimeout(() => {
            if (window.ValidationSuite.projects.getActiveId() !== _idProgramado) return;
            window.ValidationSuite.projects.saveCurrentToActive()
                .then(() => {
                    if (typeof window.refreshActiveProjectChip === 'function') {
                        window.refreshActiveProjectChip();
                    }
                })
                .catch(e => console.warn('[projects] saveCurrentToActive falló:', e));
        }, 800);
    }
}

/** Sube los documentos con cambios (VS.Docs.syncPackage sobre el arreglo vivo). Si algo cambio de marcas
 *  (guardado o conflicto), vuelve a escribir vscTestsData_v3 SIN disparar otra sincronizacion. */
async function _syncDocsToServer() {
    try {
        const pm = window.ValidationSuite && window.ValidationSuite.projects;
        const pid = pm && pm.getActiveId();
        if (!pid || !window.VS || !window.VS.Docs) return;
        // Otra pestana cambio de proyecto o modifico este: el id activo y la copia ya no son los de esta pestana.
        if (pm.pestanaDesactualizada && pm.pestanaDesactualizada()) return;
        const res = await window.VS.Docs.syncPackage(pid, packageDocs);
        _vsActualizarSinGuardar();
        _vsProgramarReintento();
        if (res && ((res.saved || []).length || (res.conflicts || []).length || (res.failed || []).length)) {
            // Se parte de lo que haya AHORA en localStorage (otro guardado pudo escribir mientras tanto) y solo se reemplazan los documentos.
            const raw = (window.VS.Storage.getCopiaMem && window.VS.Storage.getCopiaMem(pid)) || localStorage.getItem('vscTestsData_v3');
            if (raw) {
                const d = JSON.parse(raw);
                d.packageDocs = packageDocs;
                guardarLocalLiberando('vscTestsData_v3', JSON.stringify(d));
                _scheduleProjectSnapshotSync();
            }
        }
    } catch (e) {
        console.warn('[docs] sincronizacion de documentos fallo:', e);
    }
}

/**
 * Guarda una clave en el navegador. Si el navegador no tiene mas lugar, libera copias de resguardo viejas
 * (los datos de trabajo viven en el servidor) y reintenta. Devuelve true si quedo guardada.
 * Orden de liberacion (ver VS.Storage.guardarLiberando): copias automaticas, bases de sincronizacion de otros proyectos y
 * resguardos de otros proyectos. Nunca las copias de datos sin proyecto (_copiaHuerfana_) ni el resguardo del proyecto activo.
 */
function guardarLocalLiberando(clave, valor) {
    let activo = null;
    try { activo = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId(); } catch (_) {}
    const S = window.VS && window.VS.Storage;
    // Una sola implementacion (VS.Storage.guardarLiberando): la misma que usan la revision y la base de sincronizacion.
    const ok = S && S.guardarLiberando
        ? S.guardarLiberando(clave, valor, activo)
        : (() => { try { localStorage.setItem(clave, valor); return true; } catch (e) { if (e && (e.name === 'QuotaExceededError' || e.code === 22)) return false; throw e; } })();
    // La revision persistida nunca puede ser mas nueva que esta copia: el almacen de revisiones lo necesita saber.
    if (clave === 'vscTestsData_v3' && activo && S && S.copiaLocalGuardada) S.copiaLocalGuardada(activo, ok);
    // Cualquier guardado exitoso de la copia de trabajo deja sin efecto la copia en memoria (la de disco ya es la vigente).
    if (clave === 'vscTestsData_v3' && ok && S && S.clearCopiaMem) S.clearCopiaMem();
    return ok;
}

/**
 * Estado VIVO del proyecto tal como se guardaria en este momento (el mismo objeto que serializa saveToStorage), armado a
 * partir de lo que hay en pantalla. Es sincrona y pura: no espera imagenes, no escribe nada (ni localStorage ni servidor).
 * Los lectores que arman documentos regulados (informe PDF, dictamen, exportacion) deben usar ESTA funcion y no la copia
 * de disco, que puede estar vieja (navegador sin lugar) o tener un guardado pendiente.
 * Lo unico que queda fuera es lo asincronico de saveToStorage: volcar las imagenes a IndexedDB (las evidencias salen con
 * hasImage, igual que en disco) y los pasos posteriores (escribir, subir, backups).
 * Nota: comparte referencias con las variables vivas (protocols, groups, projectData...); quien la modifique debe copiarla.
 */
function estadoVivoDelProyecto() {
    const testsWithoutImages = tests.map(test => ({
        ...test,
        evidences: test.evidences.map(evidence => {
            // Copiar evidencia SIN la propiedad 'image'
            // Y sin el estado de carga de la imagen en pantalla (_imgLoading, _imgFailed, _imgAuto): no es contenido, y si viajara
            // al guardar, abrir una prueba finalizada parecería un cambio y el servidor lo rechazaría.
            const { image, _imgLoading, _imgFailed, _imgAuto, ...evidenceWithoutImage } = evidence;
            return {
                ...evidenceWithoutImage,
                hasImage: (!!image || !!evidence.hasImage) && !evidence.isEmpty  // Flag para saber si tiene imagen en IndexedDB (aunque no esté cargada en memoria)
            };
        })
    }));

    const data = {
        version: '3.0',
        storageMethod: 'indexeddb',  // Flag para identificar que usa IndexedDB
        systemInfo: {
            empresa: document.getElementById('empresa').value.trim(),
            cliente: document.getElementById('cliente')?.value.trim() || '',
            nombreSistema: document.getElementById('nombreSistema').value.trim(),
            codigoSistema: document.getElementById('codigoSistema').value.trim(),
            versionSistema: document.getElementById('versionSistema')?.value.trim() || '',
            categoriaGamp: document.getElementById('categoriaGamp')?.value.trim() || '',
            tipoSistema: document.getElementById('tipoSistema')?.value.trim() || '',
            proveedor: document.getElementById('proveedor').value.trim(),
            revisor: document.getElementById('revisor')?.value.trim() || '',
            aprobador: document.getElementById('aprobador')?.value.trim() || '',
            auditor: document.getElementById('auditor')?.value.trim() || '',
            fechaInicio: document.getElementById('fechaInicio')?.value.trim() || '',
            fechaCierre: document.getElementById('fechaCierre')?.value.trim() || '',
            notasProyecto: document.getElementById('notasProyecto')?.value.trim() || ''
        },
        executor: document.getElementById('ejecutor').value.trim(),
        protocols: protocols,
        groups: groups,
        tests: testsWithoutImages,  // Tests SIN imágenes
        projectData: projectData,
        packageDocs: packageDocs,  // Fase B.1 — paquete documental multi-doc
        lastSaved: new Date().toISOString()
    };
    return data;
}

/**
 * Guardar todos los datos en localStorage
 */
async function saveToStorage(opciones) {
    // Otra pestana abrio otro proyecto: guardar aca pisaria sus datos locales (clave compartida) y su proyecto en el servidor.
    try {
        if (window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.pestanaDesactualizada
            && window.ValidationSuite.projects.pestanaDesactualizada()) return;
    } catch (_) {}
    try {
        // console.log('💾 Guardando sesión...');

        // =======================
        // PASO 1: Extraer y guardar imágenes en IndexedDB
        // =======================
        let imageCount = 0;
        const imagePromises = [];

        // Solo se escribe lo nuevo o cambiado desde la ultima escritura que termino bien (ver _imagenEscrita).
        let _proyEscritura = null;
        try { _proyEscritura = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId(); } catch (_) {}
        if (_imagenEscritaProy !== _proyEscritura) { _imagenEscrita.clear(); _imagenEscritaProy = _proyEscritura; }
        // Ante la duda se escribe: si IndexedDB ya no tiene la clave (otra pestana la borro, el navegador la libero) se reescribe.
        const _clavesEnDB = _imagenEscrita.size ? await _imagenesClavesEnDB() : null;
        const _idsVistos = new Set();

        for (const test of tests) {
            for (const evidence of test.evidences) {
                // Solo guardar imágenes que existen
                if (evidence.image && !evidence.isEmpty) {
                    _sellarHashOriginal(evidence);
                    // ID único y ESTABLE: testId_evidenceUid (nunca cambia aunque se
                    // reordene/borre otra evidencia, a diferencia del step -- ver nota junto
                    // a evidenceImageKey)
                    const imageId = evidenceImageKey(test, evidence);
                    _idsVistos.add(imageId);
                    imageCount++;
                    if (_clavesEnDB && _clavesEnDB.has(imageId) && _imagenEscrita.get(imageId) === evidence.image) continue;   // ya escrita igual

                    // Guardar imagen en IndexedDB (async)
                    imagePromises.push(
                        saveImageToDB(imageId, evidence.image, { upload: false })
                            .catch(err => {
    // //                                 console.error(`Error guardando imagen ${imageId}:`, err);
                            })
                    );
                }
            }
        }

        // Esperar a que todas las imágenes se guarden
        await Promise.all(imagePromises);
        // Mientras se esperaba, esta pagina pudo pasar a otro proyecto (switchTo ya escribio el id y la copia del destino):
        // lo que hay en memoria es del proyecto anterior y no se escribe ni se sube bajo el id nuevo.
        try {
            const _pm = window.ValidationSuite && window.ValidationSuite.projects;
            const _ahora = (_pm && _pm.getActiveId()) || null;
            if ((_proyEscritura || null) !== _ahora || (_pm && _pm.pestanaDesactualizada && _pm.pestanaDesactualizada())) return false;
        } catch (_) {}
        // No se retiene el contenido de imagenes que ya no estan cargadas en memoria.
        Array.from(_imagenEscrita.keys()).forEach((k) => { if (!_idsVistos.has(k)) _imagenEscrita.delete(k); });
    // //         console.log(`✓ ${imageCount} imágenes guardadas en IndexedDB`);

        // =======================
        // PASO 2: Armar el estado a guardar (misma funcion que usan los informes)
        // =======================
        const data = estadoVivoDelProyecto();

        const jsonString = JSON.stringify(data);

        // =======================
        // PASO 3: Guardar metadata en localStorage
        // =======================
        // Si el navegador se queda sin lugar se liberan copias viejas y se reintenta. Si aun asi no entra, se avisa
        // una sola vez y el guardado en el servidor sigue igual: antes se cortaba aca y el trabajo no llegaba al servidor.
        const _guardadoLocal = guardarLocalLiberando('vscTestsData_v3', jsonString);
        if (!_guardadoLocal) {
            // Sin lugar en el navegador: lo vivo se sube desde memoria (la copia de disco quedo vieja y NO se debe subir).
            try {
                const _pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
                // Si otra pestana cambio de proyecto mientras se esperaban las imagenes, el id activo ya no es el de estos datos.
                const _otra = window.ValidationSuite.projects.pestanaDesactualizada && window.ValidationSuite.projects.pestanaDesactualizada();
                if (_pid && !_otra && window.VS && window.VS.Storage && window.VS.Storage.setCopiaMem) window.VS.Storage.setCopiaMem(_pid, jsonString);
            } catch (_) {}
            if (!window._avisoSinLugarLocal) {
                window._avisoSinLugarLocal = true;
                showNotification('El navegador se quedó sin lugar para la copia local. Tu trabajo se sigue guardando en el servidor; al recargar la página la copia de este navegador estará desactualizada y habrá que actualizarla desde el servidor.', 'warning');
            }
        }

        // =======================
        // PASO 4: Auto-backup (cada 5 guardados)
        // =======================
        if (!window._saveCount) window._saveCount = 0;
        window._saveCount++;
        if (_guardadoLocal && window._saveCount % 5 === 0) {
            createAutoBackup();
        }

        // Actualizar indicador de almacenamiento
        updateStorageIndicator();

        // Si hay sesion movil activa, refrescar el snapshot del servidor
        if (typeof mobileSyncToken !== 'undefined' && mobileSyncToken) {
            refreshMobileSyncSession().catch(() => { /* silencioso */ });
        }

        // Sync con multi-proyecto: si hay proyecto activo, replicar el snapshot
        // al entry de IndexedDB (con stats derivados). Throttle suave para no
        // sobrecargar — el writeback es barato pero mejor agruparlo.
        _scheduleProjectSnapshotSync();

        updateDesviosBadge();

        // Sync granular: enviar ejecución del test activo al servidor (fire-and-forget)
        // `sinEjecucion`: solo se eligió otra prueba en pantalla, no hay nada de ella que enviar.
        if (activeTestId && !(opciones && opciones.sinEjecucion) && window.ValidationSuite && window.ValidationSuite.projects) {
            const _execProjId = window.ValidationSuite.projects.getActiveId();
            const _execTest   = tests.find(t => t.id === activeTestId);
            if (_execProjId && _execTest) {
                _syncTestExecution(_execProjId, _execTest).catch(() => {});
            }
        }

        await _syncDocsToServer();

        return true;
    } catch (error) {
    // //         console.error('❌ Error guardando datos:', error);

        // Detectar si es QuotaExceededError
        if (error.name === 'QuotaExceededError' || error.code === 22) {
            showNotification('⚠ LÍMITE DE ALMACENAMIENTO EXCEDIDO - Exporta a JSON como backup', 'error');
        } else {
            showNotification('Error al guardar datos: ' + error.message, 'error');
        }

        return false;
    }
}

/**
 * Cargar datos desde localStorage
 */
async function loadFromStorage() {
    try {
        // console.log('📂 Cargando sesión...');

        // Intentar cargar v3.0 primero
        let data = localStorage.getItem('vscTestsData_v3');

        // Si no existe, intentar cargar v2.5 y migrar
        if (!data) {
            const oldData = localStorage.getItem('vscTestsData');
            if (oldData) {
    // //                 console.log('Detectada sesión v2.5 - Migrando a v3.0...');
                data = oldData;
            } else {
    // //                 console.log('No hay datos guardados');
                return false;
            }
        }

        const parsed = JSON.parse(data);

        // MIGRACIÓN AUTOMÁTICA de v2.5 a v3.0
        if (!parsed.version || parsed.version === '2.5') {
    // //             console.warn('Migrando desde v2.5 a v3.0...');
            migrateFromV2ToV3(parsed);
        }

        // Validar versión
        if (parsed.version !== '3.0') {
    // //             console.warn('Versión de datos no compatible:', parsed.version);
        }

        // Cargar información del sistema
        if (parsed.systemInfo) {
            // Helper inline para escribir solo si el elemento existe
            const setSysVal = (id, val) => {
                const el = document.getElementById(id);
                if (el) el.value = val || '';
            };
            setSysVal('empresa', parsed.systemInfo.empresa);
            setSysVal('cliente', parsed.systemInfo.cliente);
            setSysVal('nombreSistema', parsed.systemInfo.nombreSistema);
            setSysVal('codigoSistema', parsed.systemInfo.codigoSistema);
            setSysVal('versionSistema', parsed.systemInfo.versionSistema);
            setSysVal('categoriaGamp', parsed.systemInfo.categoriaGamp);
            setSysVal('tipoSistema', parsed.systemInfo.tipoSistema);
            setSysVal('proveedor', parsed.systemInfo.proveedor);
            setSysVal('revisor', parsed.systemInfo.revisor);
            setSysVal('aprobador', parsed.systemInfo.aprobador);
            setSysVal('auditor', parsed.systemInfo.auditor);
            setSysVal('fechaInicio', parsed.systemInfo.fechaInicio);
            setSysVal('fechaCierre', parsed.systemInfo.fechaCierre);
            setSysVal('notasProyecto', parsed.systemInfo.notasProyecto);
            systemInfo = parsed.systemInfo;
            _reaplicarCategoriaDelServidor();   // la copia local puede traer la categoría vieja: manda la del servidor
        }

        // Cargar ejecutor
        if (parsed.executor) {
            document.getElementById('ejecutor').value = parsed.executor;
            executor = parsed.executor;
        }

        // Cargar protocolos (NUEVO - con fallback)
        protocols = parsed.protocols || [];

        // Cargar grupos
        groups = parsed.groups || [];

        // =======================
        // CARGAR TESTS CON IMÁGENES DESDE INDEXEDDB
        // =======================
        tests = parsed.tests || [];

        // Las imágenes NO se cargan acá: cada evidencia conserva hasImage y su imagen se trae de IndexedDB
        // (o del servidor) cuando se muestra o se exporta (renderWorkArea, loadEvidenceImage, precargar...).
        // Antes se metían TODAS en memoria al abrir el proyecto (base64: ~1,3 veces su tamaño en disco).

        // Cargar datos del proyecto
        projectData = parsed.projectData || {
            finalized: false,
            conclusion: '',
            resultado: ''
        };

        // Restaurar paquete documental (Fase B.1) — mutación in-place para
        // preservar la referencia de window.packageDocs.
        packageDocs.length = 0;
        if (Array.isArray(parsed.packageDocs)) {
            parsed.packageDocs.forEach(d => packageDocs.push(d));
        }

        // Cargar estado del ecosistema desde el servidor en background
        setTimeout(refreshServerDocStatus, 900);


    // //         console.log('✅ Sesión cargada:', {
    //         version: parsed.version || 'v2.5',
    //         protocols: protocols.length,
    //         tests: tests.length,
    //         groups: groups.length,
    //         evidencias: tests.reduce((sum, t) => sum + t.evidences.length, 0),
    //         lastSaved: parsed.lastSaved
    //     });

        return true;
    } catch (error) {
    // //         console.error('❌ Error cargando datos:', error);
        showNotification('Error al cargar datos guardados: ' + error.message, 'error');
        return false;
    }
}


// Guardado diferido de los campos del panel de sistema (un solo temporizador). Antes de exportar un informe o confirmar un
// dictamen se vacia con vsVaciarGuardadoPendiente(), para que lo subido al servidor y lo que sale en el documento coincidan.
let _guardadoDiferidoTimer = null;
async function vsVaciarGuardadoPendiente() {
    if (_guardadoDiferidoTimer === null) return;
    clearTimeout(_guardadoDiferidoTimer);
    _guardadoDiferidoTimer = null;
    try { await saveToStorage(); } catch (_) {}
}
window.vsVaciarGuardadoPendiente = vsVaciarGuardadoPendiente;
window.estadoVivoDelProyecto = estadoVivoDelProyecto;

// ── Categoría GAMP decidida en el servidor ──────────────────────────────────────────────────────────
// Cuando el proyecto tiene una decisión de categoría (panel de Agentes), manda el servidor: la ficha del sistema muestra
// esa categoría, queda bloqueada y una leyenda explica por qué. Sin decisión, el selector es del usuario como siempre.
let _categoriaDelServidor = null;   // {categoria, origen, en} de la última categoría decidida que se aplicó en esta página

/**
 * Pone en la pantalla la categoría que tiene el servidor. `categoria` null o vacío no toca el valor (solo el bloqueo y la leyenda).
 * `info`: {origen, decidida_por, decidida_en}. Con origen: selector bloqueado y leyenda «Definida por decisión del dd/mm…»; sin origen: habilitado.
 * Una categoría heredada que no es opción del selector no se borra ni se cambia: se muestra como texto en la leyenda.
 * Guarda solo si el valor cambió (así que repetirla no genera un ciclo de guardados); `opciones.guardar === false` no guarda nunca.
 */
function aplicarCategoriaGampDelServidor(categoria, info, opciones) {
    const sel = document.getElementById('categoriaGamp');
    const leyenda = document.getElementById('categoriaGampLeyenda');
    const origen = info && info.origen ? String(info.origen) : null;
    const valor = typeof categoria === 'string' ? categoria.trim() : '';
    let en = info && info.decidida_en ? info.decidida_en : null;
    if (origen && !en && _categoriaDelServidor && _categoriaDelServidor.origen === origen) en = _categoriaDelServidor.en;
    let cambio = false, texto = '';
    if (valor) {
        const esOpcion = !!sel && Array.from(sel.options).some(function (o) { return o.value === valor; });
        if (esOpcion) {
            cambio = systemInfo.categoriaGamp !== valor || sel.value !== valor;
            systemInfo.categoriaGamp = valor;
            sel.value = valor;
        } else {
            texto = 'Categoría registrada en el servidor: ' + valor;
        }
    }
    if (sel) sel.disabled = !!origen;
    if (origen && !texto) {
        const d = en ? new Date(en) : null;
        const fecha = d && !isNaN(d.getTime()) ? d.toLocaleDateString('es-AR', { day: 'numeric', month: 'numeric' }) : '';
        texto = 'Definida por decisión' + (fecha ? ' del ' + fecha : '') + '; se cambia desde el panel de Agentes';
    }
    if (leyenda) { leyenda.textContent = texto; leyenda.hidden = !texto; }
    _categoriaDelServidor = origen && valor ? { categoria: valor, origen: origen, en: en } : null;
    if (cambio) {
        if (typeof updateSystemInfoChips === 'function') { try { updateSystemInfoChips(); } catch (_) {} }
        if (!(opciones && opciones.guardar === false)) saveToStorage().catch(function () {});
    }
}
window.aplicarCategoriaGampDelServidor = aplicarCategoriaGampDelServidor;

/** Después de cargar la copia local (que puede traer la categoría vieja): vuelve a poner la del servidor, sin guardar durante la carga. */
function _reaplicarCategoriaDelServidor() {
    const c = _categoriaDelServidor;
    if (c) aplicarCategoriaGampDelServidor(c.categoria, { origen: c.origen, decidida_en: c.en }, { guardar: false });
}

/**
 * Proveedor y versión del formulario son el espejo de la ficha del proyecto (js/ficha-espejo.js): la ficha guardada es la
 * verdad. Sin ficha guardada, sin permiso o sin red el formulario sigue como siempre.
 */
function _crearEspejoFicha() {
    const E = window.SVFichaEspejo;
    if (!E || typeof E.crear !== 'function') return null;
    const espejo = E.crear({
        proyectoActivo: _vsProyectoActivo,
        ficha: (pid, metodo, sub, cuerpo) => {
            const st = window.VS && window.VS.Storage;
            return st && typeof st.ficha === 'function' ? st.ficha(pid, metodo, sub, cuerpo) : null;
        },
        leer: (id) => { const el = document.getElementById(id); return el ? el.value : ''; },
        escribir: (id, v) => { const el = document.getElementById(id); if (el) el.value = v; systemInfo[id] = v; },
        guardar: () => saveToStorage(),
        avisar: (t) => { if (typeof showNotification === 'function') showNotification(t, 'warning'); }
    });
    E.activo = espejo;
    return espejo;
}

/**
 * Sincronizar campos del sistema en tiempo real
 */
function syncSystemFields() {
    // 'ejecutor' va en variable global aparte (executor). El resto en systemInfo.
    const fields = [
        'empresa', 'cliente',
        'nombreSistema', 'codigoSistema', 'versionSistema', 'categoriaGamp', 'tipoSistema', 'proveedor',
        'ejecutor', 'revisor', 'aprobador', 'auditor',
        'fechaInicio', 'fechaCierre', 'notasProyecto'
    ];

    fields.forEach(fieldId => {
        const input = document.getElementById(fieldId);
        if (!input) return;
        // Para selects usar 'change'; para inputs 'input'
        const ev = (input.tagName === 'SELECT') ? 'change' : 'input';
        input.addEventListener(ev, function () {
            if (fieldId === 'ejecutor') {
                executor = this.value.trim();
            } else {
                systemInfo[fieldId] = this.value.trim();
            }
            clearTimeout(_guardadoDiferidoTimer);
            _guardadoDiferidoTimer = setTimeout(() => { _guardadoDiferidoTimer = null; saveToStorage(); }, 2000);
        });
    });

    // Los campos que son espejo de la ficha se guardan en ella al salir del campo (no en cada tecla).
    const espejo = window.SVFichaEspejo && window.SVFichaEspejo.activo;
    if (espejo) {
        espejo.pares.forEach(p => {
            const input = document.getElementById(p.id);
            if (!input) return;
            input.addEventListener('focus', () => espejo.alEntrar(p.id));
            input.addEventListener('change', () => espejo.alCambiar(p.id));
        });
    }
}

/**
 * Limpiar cache y reiniciar
 */
async function clearCache() {
    // Mostrar modal obligatorio
    const modal = document.getElementById('modalClearCache');
    if (!modal) {
    // //         console.error('Modal de limpieza no encontrado');
        return;
    }

    modal.style.display = 'flex';

    // Deshabilitar ESC
    const originalOnKeyDown = document.onkeydown;
    document.onkeydown = function (e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            return false;
        }
    };

    window.restoreKeyboard = function () {
        document.onkeydown = originalOnKeyDown;
    };
}

/**
 * Exportar sesión como archivo JSON
 */
async function exportSessionJSON() {
    const _precargadas = [];   // lo que cargo la precarga de esta exportacion: se suelta al terminar
    try {
        // Validar campos obligatorios
        if (!validateSystemInfo()) {
            return;
        }

        // Pedir nombre de archivo al usuario
        // Naming: SESION-{code}-{fecha}. No lleva el prefijo AEX: este archivo es la sesión completa (con las imágenes a tamaño
        // completo), no el anexo de evidencias en PDF. Al cargarlo se acepta cualquier nombre (los AEX-*.json viejos siguen valiendo).
        const dateStr = window.ValidationSuite.aexCustodia.fechaLocal();
        const code = (systemInfo.codigoSistema || 'backup').replace(/[^A-Za-z0-9._-]/g, '_');
        const defaultName = `SESION-${code}-${dateStr}`;
        const customName = prompt('Nombre del archivo (sin extensión .json):', defaultName);

        if (!customName || customName.trim() === '') {
            showNotification('Exportación cancelada', 'error');
            return;
        }

        // Forzar la descarga de evidencias que existen en el servidor pero todavía no se
        // bajaron a memoria -- antes de este fix, esta función solo miraba evidence.image
        // (memoria) o, como mucho, el <img> ya renderizado en el DOM: una evidencia real que
        // el usuario nunca hubiera scrolleado en esta sesión quedaba afuera del JSON
        // descargado en silencio, aunque existiera en el servidor.
        await precargarImagenesEvidenciaFaltantes(tests, _precargadas);

        // CRÍTICO: Recolectar imágenes desde el DOM antes de exportar
        const testsWithImages = tests.map(test => {
            return {
                ...test,
                evidences: test.evidences.map(evidence => {
                    // Si la evidencia ya tiene imagen válida, usarla
                    if (evidence.image && evidence.image.startsWith('data:image')) {
                        return evidence;
                    }

                    // Si no, buscar la imagen en el DOM renderizado
                    const workArea = document.getElementById('workArea');
                    const imgElements = workArea.querySelectorAll('img');

                    for (let img of imgElements) {
                        const stepAttr = img.getAttribute('data-step');
                        const testAttr = img.getAttribute('data-test');

                        if (stepAttr == evidence.step && testAttr == test.id) {
                            if (img.src && img.src.startsWith('data:image')) {
    // //                                 console.log(`✓ Recuperando imagen desde DOM: Test ${test.name} - Paso ${evidence.step}`);
                                return {
                                    ...evidence,
                                    image: img.src
                                };
                            }
                        }
                    }

                    // Si no se encontró en el DOM, advertir
                    if (!evidence.isEmpty) {
    // //                         console.warn(`⚠ Imagen faltante: Test ${test.name} - Paso ${evidence.step}`);
                    }

                    return evidence;
                })
            };
        });

        const data = {
            version: '3.0',
            exportDate: new Date().toISOString(),
            systemInfo: systemInfo,
            executor: executor,
            protocols: protocols,
            groups: groups,
            tests: testsWithImages, // ← Usar versión con imágenes desde DOM
            projectData: projectData,
            packageDocs: packageDocs  // Fase B.1 — paquete documental multi-doc
        };

        const jsonString = JSON.stringify(data, null, 2);
        const blob = new Blob([jsonString], { type: 'application/json' });
        const url = URL.createObjectURL(blob);

        const a = document.createElement('a');
        a.href = url;
        a.download = `${customName.trim()}.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);

        // Calcular estadísticas del export
        const sizeMB = (blob.size / 1024 / 1024).toFixed(2);
        let evidenceCount = 0;
        let imagesCount = 0;

        testsWithImages.forEach(test => {
            evidenceCount += test.evidences.filter(e => !e.isEmpty).length;
            imagesCount += test.evidences.filter(e => !e.isEmpty && e.image && e.image.startsWith('data:image')).length;
        });

        showNotification(`✓ JSON exportado: ${sizeMB} MB | ${imagesCount}/${evidenceCount} evidencias con imágenes`);

    // //         console.log('JSON EXPORTADO:');
    // //         console.log('- Tamaño:', sizeMB, 'MB');
    // //         console.log('- Evidencias totales:', evidenceCount);
    // //         console.log('- Con imágenes:', imagesCount);
    // //         console.log('- Sin imágenes:', evidenceCount - imagesCount);

        if (imagesCount < evidenceCount) {
    // //             console.warn(`⚠ ${evidenceCount - imagesCount} evidencias exportadas SIN imagen`);
        }

    } catch (error) {
    // //         console.error('Error exportando JSON:', error);
        showNotification('Error al exportar sesión', 'error');
    } finally {
        liberarImagenesPrecargadas(_precargadas);
    }
}

/* ====================================================================
   PAQUETE DOCUMENTAL — helpers (Fase B.1)

   `packageDocs[]` almacena los JSONs completos de docs del paquete
   (URS, RA, IRA, PIQ, IIQ, POQ, IOQ, MTR, ...). Cada entrada permite
   trazabilidad cruzada sin necesidad de recargar archivos.

   Funciones expuestas:
   - addPackageDoc(data, opts)    : agrega/reemplaza un doc al paquete
   - removePackageDoc(code)       : remueve un doc por su code
   - getPackageDoc(code)          : busca por code
   - getPackageDocsByType(type)   : todos los docs de un tipo (ej. 'URS')
   - clearPackage()               : reset
   - packageDocSummary()          : array compacto {type, code, version, itemsCount}

   Notas:
   - Los docs se guardan completos en memoria; persistencia via saveToStorage
     (localStorage). Para un paquete típico (8-10 docs × ~50KB) el peso es
     manejable.
   - `derivedRefs` se computa con VS.crossRef.deriveFromDoc si está disponible,
     permitiendo lookups de trazabilidad sin escanear el JSON crudo cada vez.
   ==================================================================== */

/**
 * Agrega o reemplaza un documento en el paquete. Si ya existe un doc
 * con el mismo `code`, se reemplaza (versión nueva sobreescribe).
 *
 * @param {object} data — JSON del doc (debe tener type, document.code, document.version)
 * @param {object} [opts]
 * @param {string} [opts.fileName] — nombre del archivo origen (para UI/auditoría)
 * @returns {object} la entrada agregada al packageDocs
 */
function addPackageDoc(data, opts) {
    opts = opts || {};
    if (!data || !data.type) {
        throw new Error('addPackageDoc: el JSON no tiene campo "type"');
    }
    const code = data.document?.code || data.package?.code || data.type;
    const version = data.document?.version || '';
    const title = data.document?.titleEs || data.document?.headerTitle || data.document?.titleEn || code;

    // Calcular refs derivadas si cross-reference está disponible
    let derivedRefs = null;
    try {
        if (window.ValidationSuite && window.ValidationSuite.crossRef
            && typeof window.ValidationSuite.crossRef.deriveFromDoc === 'function') {
            derivedRefs = window.ValidationSuite.crossRef.deriveFromDoc(data);
        }
    } catch (e) { /* silencioso — derivedRefs queda null */ }

    const entry = {
        type: data.type,
        code: code,
        version: version,
        title: title,
        data: data,
        fileName: opts.fileName || '',
        loadedAt: new Date().toISOString(),
        derivedRefs: derivedRefs
    };

    // Reemplazar si existe con mismo code, agregar si no
    const idx = packageDocs.findIndex(d => d.code === code);
    if (idx >= 0) {
        // Es el mismo documento: conserva lo que sabe del servidor (version esperada, codigo y huella).
        const previa = packageDocs[idx];
        ['serverRev', 'serverCode', 'serverHash'].forEach(k => { if (previa[k] !== undefined) entry[k] = previa[k]; });
        packageDocs[idx] = entry;
    } else {
        packageDocs.push(entry);
    }
    // Actualizar dossier en vivo si está abierto
    renderDossierView();
    return entry;
}

/** Remueve un doc por su code. Devuelve true si se removió. */
function removePackageDoc(code) {
    const idx = packageDocs.findIndex(d => d.code === code);
    if (idx < 0) return false;
    packageDocs.splice(idx, 1);
    return true;
}

/** Busca un doc por su code. Devuelve la entrada completa o null. */
function getPackageDoc(code) {
    return packageDocs.find(d => d.code === code) || null;
}

/** Devuelve todos los docs de un tipo dado (ej. 'URS', 'PIQ', 'IIQ'). */
function getPackageDocsByType(type) {
    return packageDocs.filter(d => d.type === type);
}

/** Vacía el paquete in-place (preserva la referencia para window.packageDocs).
 *  No toca protocols/groups/tests (esos son del runtime de ejecución). */
function clearPackage() {
    packageDocs.length = 0;
}

/** Resumen compacto del paquete para UI/debug. */
function packageDocSummary() {
    return packageDocs.map(d => ({
        type: d.type,
        code: d.code,
        version: d.version,
        title: d.title,
        fileName: d.fileName,
        itemsCount: d.derivedRefs
            ? (d.derivedRefs.URS || []).length + (d.derivedRefs.RA || []).length + (d.derivedRefs.IRA || []).length
            : null
    }));
}

// Exponer en window para debug desde consola
window.packageDocs = packageDocs;
window.addPackageDoc = addPackageDoc;
window.removePackageDoc = removePackageDoc;
window.getPackageDoc = getPackageDoc;
window.getPackageDocsByType = getPackageDocsByType;
window.clearPackage = clearPackage;
window.packageDocSummary = packageDocSummary;

// Dossier en Vivo — exponer para botones del HTML
window.openDossierPanel       = openDossierPanel;
window.closeDossierPanel      = closeDossierPanel;
window.refreshServerDocStatus = refreshServerDocStatus;
window.renderDossierView      = renderDossierView;

// ====================================================================
// LOCK HELPERS — bloqueo en cascada para multi-protocolo
//
// Un test/grupo está bloqueado si CUALQUIERA de estos es true:
//   - projectData.finalized        (todo el proyecto cerrado)
//   - protocol.finalized           (su protocolo cerrado)
//   - group.finalized              (su carpeta cerrada)
//   - test.finalized               (la prueba ya cerrada)
// ====================================================================
function getProtocolOfGroup(grp) {
    if (!grp) return null;
    return protocols.find(p => p.id === grp.protocolId) || null;
}
function isTestLocked(test) {
    if (!test) return false;
    if (projectData && projectData.finalized) return true;
    if (test.finalized) return true;
    const grp = groups.find(g => g.id === test.groupId);
    if (grp && grp.finalized) return true;
    const proto = getProtocolOfGroup(grp);
    return !!(proto && proto.finalized);
}
function lockReasonForTest(test) {
    if (!test) return '';
    if (projectData && projectData.finalized) return 'proyecto finalizado';
    if (test.finalized) return 'prueba finalizada';
    const grp = groups.find(g => g.id === test.groupId);
    if (grp && grp.finalized) return 'carpeta finalizada';
    const proto = getProtocolOfGroup(grp);
    if (proto && proto.finalized) return 'protocolo finalizado';
    return '';
}
window.isTestLocked = isTestLocked;
window.lockReasonForTest = lockReasonForTest;

/**
 * SMART LOADER — punto de entrada único para el paquete documental.
 *
 * Procesa N archivos JSON y enruta cada uno según su tipo:
 *   - Protocolos (PIQ/POQ/PPQ) → agrega al paquete + candidato a ACTIVAR runtime
 *   - Informes (IIQ/IOQ/IPQ)   → agrega al paquete (alimenta trazabilidad ejecutada)
 *   - Referencias (URS/RA/IRA/HLRA/VP/RRM/MTR/FRS/DS/AEX...) → solo paquete
 *   - Sesión gestor (sin type, con tests+version) → RESTAURAR estado completo
 *
 * Reglas de activación:
 *   - 0 protocolos en upload     → modo referencia (paquete cargado, sin runtime)
 *   - 1 protocolo nuevo          → activa auto (preguntando si pisa runtime existente)
 *   - 2+ protocolos              → activa el primero, los demás quedan en paquete
 *
 * Preservación de trabajo en curso (Opción C):
 *   Si hay runtime con tests/evidencias capturadas Y el protocolo nuevo es
 *   distinto, pregunta antes de pisar. Si el usuario rechaza, agrega el doc
 *   al paquete sin tocar runtime.
 */
async function loadPackageFiles(fileList) {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);

    let okCount = 0;
    let failCount = 0;
    const errors = [];
    const protocolCandidates = []; // [{ data, fileName }]
    const sessionCandidates = [];  // [{ data, fileName }]
    const refCount = { upstream: 0, informe: 0, otros: 0 };

    const PROTOCOL_TYPES = ['PIQ', 'POQ', 'PPQ'];
    const INFORME_TYPES = ['IIQ', 'IOQ', 'IPQ'];

    // Tipos que admite el paquete: los 20 del ciclo y los anexos AEX, EVRA, EVPROT, EVIR.
    // Copia de ORDEN_CICLO + ORDEN_ANEXOS de ui/orden-documentos.js (modulo ES: el clasico no lo puede importar). Mantener iguales.
    const TIPOS_PAQUETE = [
        'HLRA', 'VP', 'URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR', 'PIQ', 'IIQ', 'RIQ',
        'POQ', 'IOQ', 'NCR', 'ROQ', 'PPQ', 'IPQ', 'RPQ', 'VSR', 'AEX', 'EVRA', 'EVPROT', 'EVIR'
    ];

    // PASO 1 — Parse + categorizar todos los archivos
    for (const file of files) {
        try {
            const text = await file.text();
            const data = JSON.parse(text);

            // Sin type pero con tests + version → es una sesión gestor exportada
            if (!data.type && data.tests && data.version) {
                sessionCandidates.push({ data, fileName: file.name });
                okCount++;
                continue;
            }

            if (!data.type) {
                failCount++;
                errors.push(`${file.name}: sin campo "type" y no parece sesión gestor`);
                continue;
            }

            if (TIPOS_PAQUETE.indexOf(data.type) < 0) {
                failCount++;
                errors.push(`${file.name}: tipo «${data.type}» no reconocido`);
                showNotification(`No se cargó ${file.name}: el tipo de documento «${data.type}» no es de los que admite el paquete.`, 'error', 7000);
                continue;
            }

            // Agregar al paquete
            addPackageDoc(data, { fileName: file.name });
            okCount++;

            // Categorizar para enrutamiento posterior
            if (PROTOCOL_TYPES.indexOf(data.type) >= 0) {
                protocolCandidates.push({ data, fileName: file.name });
            } else if (INFORME_TYPES.indexOf(data.type) >= 0) {
                refCount.informe++;
            } else {
                refCount.upstream++;
            }
        } catch (e) {
            failCount++;
            errors.push(`${file.name}: ${e.message}`);
        }
    }

    renderPackagePanel();

    // PASO 2 — Si hay sesión gestor entre los archivos, RESTAURAR
    if (sessionCandidates.length > 0) {
        if (sessionCandidates.length > 1) {
            showNotification('Múltiples sesiones detectadas. Solo se restaurará la primera: ' + sessionCandidates[0].fileName, 'warning');
        }
        await restoreSessionData(sessionCandidates[0].data);
        showNotification(`✓ Sesión restaurada desde ${sessionCandidates[0].fileName}` + (okCount > 1 ? ` (${okCount - 1} doc(s) adicionales al paquete)` : ''));
        return;
    }

    // PASO 3 — Si hay candidatos a protocolo, decidir activación
    if (protocolCandidates.length > 0) {
        // Orden estable: PIQ < POQ < PPQ (fase del ciclo de validación)
        const phaseOrder = { PIQ: 1, POQ: 2, PPQ: 3 };
        protocolCandidates.sort((a, b) => (phaseOrder[a.data.type] || 99) - (phaseOrder[b.data.type] || 99));

        const elegido = protocolCandidates[0];
        const elegidoCode = elegido.data.document?.code || '';

        // ¿Hay runtime activo distinto del que vamos a activar?
        const hasActiveWork = tests.length > 0 || protocols.length > 0;
        const sameAsActive = protocols.some(p => p.code === elegidoCode);

        if (hasActiveWork && !sameAsActive) {
            // Auto-merge si el nuevo protocolo pertenece al mismo paquete que el runtime activo
            const elegidoPkgCode = elegido.data.package && elegido.data.package.code;
            const samePkg = elegidoPkgCode && systemInfo.codigoSistema && elegidoPkgCode === systemInfo.codigoSistema;
            const newTypeAlreadyActive = protocols.some(p => p.type === elegido.data.type);

            if (samePkg && !newTypeAlreadyActive) {
                // Mismo paquete, fase diferente (ej. POQ mientras PIQ está activo) → merge sin preguntar
                await importProtocolJSON(elegido.data, { merge: true, skipConfirm: true });
                let mergedExtra = 0;
                if (protocolCandidates.length > 1) {
                    for (const extra of protocolCandidates.slice(1)) {
                        const pkg = extra.data.package && extra.data.package.code;
                        if (!elegidoPkgCode || pkg === elegidoPkgCode) {
                            try {
                                await importProtocolJSON(extra.data, { merge: true, skipConfirm: true });
                                mergedExtra++;
                            } catch (e) {
                                console.warn('[loadPackage] merge falló para', extra.data.document?.code, e);
                            }
                        }
                    }
                }
                await saveToStorage();
                const activeCodes = protocols.map(p => p.code).join(', ');
                showNotification(`Protocolo ${elegidoCode} agregado al suite. Protocolos activos: ${activeCodes}.`);
                return;
            }

            const totalEv = tests.reduce((s, t) => s + (Array.isArray(t.evidences) ? t.evidences.filter(e => !e.isEmpty).length : 0), 0);
            const proceed = await drpConfirm(
                `Hay un runtime activo con ${tests.length} test(s)` + (totalEv > 0 ? ` y ${totalEv} evidencia(s) capturada(s)` : '') + `. ¿Sobrescribir con ${escUsuario(elegidoCode)}?\n\nSi cancelás, ${escUsuario(elegidoCode)} se agrega al paquete sin tocar el runtime actual.`,
                'Activar protocolo nuevo?', 'warning'
            );
            if (!proceed) {
                await saveToStorage();
                const extras = protocolCandidates.length > 1 ? ` (+ ${protocolCandidates.length - 1} protocolo(s) más en paquete)` : '';
                showNotification(`Paquete actualizado. Runtime preservado. ${elegidoCode}${extras} agregado al paquete sin activar.`);
                return;
            }
        }

        // Activar el primer protocolo (replace si había runtime previo)
        await importProtocolJSON(elegido.data, { skipConfirm: true });

        // Si hay protocolos adicionales del MISMO paquete, agregarlos en paralelo (merge).
        // Definimos "mismo paquete" por package.code coincidente.
        let mergedCount = 0;
        const elegidoPkg = elegido.data.package && elegido.data.package.code;
        if (protocolCandidates.length > 1) {
            const extrasMismoPaquete = protocolCandidates.slice(1).filter(c => {
                const pkg = c.data.package && c.data.package.code;
                return elegidoPkg ? pkg === elegidoPkg : true;
            });
            for (const extra of extrasMismoPaquete) {
                try {
                    await importProtocolJSON(extra.data, { merge: true, skipConfirm: true });
                    mergedCount++;
                } catch (e) {
                    console.warn('[loadPackage] merge falló para', extra.data.document?.code, e);
                }
            }
        }

        const extraNoMerged = protocolCandidates.length - 1 - mergedCount;
        const sumario = [
            `Paquete cargado: ${okCount} doc(s)`,
            mergedCount > 0
                ? `${1 + mergedCount} protocolo(s) activos: ${protocols.map(p => p.code).join(', ')}`
                : `Protocolo activo: ${elegidoCode}`,
            (extraNoMerged > 0 ? `+ ${extraNoMerged} protocolo(s) de otro paquete en paquete sin activar` : null),
            (refCount.informe > 0 ? `${refCount.informe} informe(s) para trazabilidad` : null)
        ].filter(Boolean).join(' · ');
        showNotification(sumario);
        return;
    }

    // PASO 4 — Solo refs cargadas (sin protocolos, sin sesiones)
    await saveToStorage();

    const partes = [];
    if (refCount.upstream > 0) partes.push(`${refCount.upstream} doc(s) upstream`);
    if (refCount.informe > 0) partes.push(`${refCount.informe} informe(s)`);
    if (refCount.otros > 0) partes.push(`${refCount.otros} otro(s)`);

    if (partes.length > 0) {
        showNotification(`Paquete documental cargado: ${partes.join(' + ')}. Modo referencia (sin protocolo activo).`);
    } else if (failCount === 0) {
        showNotification(`Paquete: ${okCount} doc(s) cargado(s).`);
    }

    if (failCount > 0) {
        showNotification(`${failCount} archivo(s) con error. Ver consola.`, 'warning');
        errors.forEach(e => console.warn('[loadPackage]', e));
    }
}

/**
 * Restaura una sesión gestor desde data parseada (no archivo). Reutiliza
 * la lógica de importSessionJSON pero sobre data ya parsed.
 */
async function restoreSessionData(data) {
    if (!data || !data.tests) return;

    systemInfo = data.systemInfo || systemInfo;
    executor = data.executor || executor;
    protocols = data.protocols || [];
    groups = data.groups || [];
    tests = data.tests || [];
    projectData = data.projectData || { finalized: false, conclusion: '', resultado: '' };

    // Restaurar packageDocs de la sesión (si trae)
    if (Array.isArray(data.packageDocs)) {
        // No reseteamos packageDocs porque puede haber docs cargados en
        // este mismo batch que queremos preservar. Solo agregamos los que
        // no estén ya.
        data.packageDocs.forEach(d => {
            if (!packageDocs.find(x => x.code === d.code)) {
                packageDocs.push(d);
            }
        });
    }

    // UI sync — usa helper que tolera campos opcionales del sys-panel
    activeProtocolId = null;
    activeTestId = null;
    const setSysVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
    setSysVal('empresa', systemInfo.empresa);
    setSysVal('cliente', systemInfo.cliente);
    setSysVal('nombreSistema', systemInfo.nombreSistema);
    setSysVal('codigoSistema', systemInfo.codigoSistema);
    setSysVal('versionSistema', systemInfo.versionSistema);
    setSysVal('categoriaGamp', systemInfo.categoriaGamp);
    setSysVal('tipoSistema', systemInfo.tipoSistema);
    setSysVal('proveedor', systemInfo.proveedor);
    setSysVal('revisor', systemInfo.revisor);
    setSysVal('aprobador', systemInfo.aprobador);
    setSysVal('auditor', systemInfo.auditor);
    setSysVal('fechaInicio', systemInfo.fechaInicio);
    setSysVal('fechaCierre', systemInfo.fechaCierre);
    setSysVal('notasProyecto', systemInfo.notasProyecto);
    setSysVal('ejecutor', executor);
    _reaplicarCategoriaDelServidor();   // la copia que se restaura puede traer la categoría vieja: manda la del servidor

    await saveToStorage();
    renderTests();
    renderWorkArea();
    renderPackagePanel();
}

/**
 * Renderiza el panel "Paquete del Sistema" en el sidebar. Lista cada doc
 * con type, code, version e items derivables. Cada entrada tiene botón
 * para removerla individualmente.
 */
function renderPackagePanel() {
    // Conmuta visibilidad de las opciones del menú Libro (Tomos I/II/III)
    // según haya o no paquete cargado. Definida en book-preview.js.
    if (typeof updateBookMenuVisibility === 'function') updateBookMenuVisibility();

    const panel = document.getElementById('packagePanel');
    const list = document.getElementById('packageList');
    if (!panel || !list) return;

    if (packageDocs.length === 0) {
        panel.style.display = 'none';
        list.innerHTML = '';
        return;
    }

    panel.style.display = 'block';

    // Ordenar por tipo según jerarquía estándar (URS upstream → IIQ/IOQ downstream)
    const ORDER = ['HLRA', 'VP', 'URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR', 'PIQ', 'IIQ', 'RIQ', 'POQ', 'IOQ', 'NCR', 'ROQ', 'PPQ', 'IPQ', 'RPQ', 'VSR', 'AEX', 'EVRA', 'EVPROT', 'EVIR'];
    const sorted = packageDocs.slice().sort((a, b) => {
        const ai = ORDER.indexOf(a.type); const bi = ORDER.indexOf(b.type);
        return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
    });

    const COLOR_BY_TYPE = {
        HLRA: '#5a5a5a', VP: '#5a5a5a', URS: '#1F3C56', FRS: '#1F3C56', DS: '#1F3C56',
        RA: '#B85F0F', IRA: '#B85F0F', RRM: '#B85F0F', MTR: '#7B1F1F',
        PIQ: '#1E7E34', IIQ: '#1E7E34', POQ: '#3F6688', IOQ: '#3F6688',
        PPQ: '#7B1F1F', IPQ: '#7B1F1F'
    };

    list.innerHTML = sorted.map(d => {
        const c = COLOR_BY_TYPE[d.type] || '#5a5a5a';
        const refsLine = d.derivedRefs
            ? [
                (d.derivedRefs.URS || []).length > 0 ? `${(d.derivedRefs.URS).length} URS` : '',
                (d.derivedRefs.RA || []).length > 0 ? `${(d.derivedRefs.RA).length} RA` : '',
                (d.derivedRefs.IRA || []).length > 0 ? `${(d.derivedRefs.IRA).length} IRA` : ''
              ].filter(Boolean).join(' · ')
            : '';
        const versionTag = d.version ? ` v${d.version}` : '';
        return `
            <div style="display:flex; align-items:center; justify-content:space-between; padding:5px 0; border-bottom:1px solid #f0f0f0; gap:6px;">
                <div style="flex:1; min-width:0; overflow:hidden;">
                    <div style="display:flex; align-items:center; gap:6px;">
                        <span style="display:inline-block; background:${c}; color:#fff; font-size:9px; font-weight:700; padding:2px 5px; border-radius:3px; letter-spacing:0.4px;">${escapeHtml(d.type)}</span>
                        <span style="font-weight:600; color:#1F3C56; font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(d.code || '—')}${escapeHtml(versionTag)}</span>
                    </div>
                    ${refsLine ? `<div style="font-size:10px; color:#5a5a5a; font-style:italic; margin-top:2px;">${refsLine}</div>` : ''}
                </div>
                <div style="display:flex; gap:2px; flex-shrink:0;">
                    ${d.type === 'PEOPLE' ? `<span title="El personal se arma solo con las firmas de Omega y los involucrados del proyecto; este registro escrito a mano ya no se usa." style="font-size:10px; color:#5a5a5a; font-style:italic;">generado automáticamente</span>` : `<button onclick="openProjectDocEditor('${escapeJsAttr(d.code)}')" title="Editar este doc en la Suite Validación" style="background:none; border:none; color:#1E7E34; font-size:13px; cursor:pointer; padding:2px 5px; line-height:1; border-radius:3px;" onmouseover="this.style.background='#E8F5E9'" onmouseout="this.style.background='none'" aria-label="Editar documento">Editar</button>`}
                    ${d.type === 'PEOPLE' ? '' : `<button onclick="quitarDocDelPanel('${escapeJsAttr(d.code)}')" title="Remover este doc del paquete" style="background:none; border:none; color:#999; font-size:14px; cursor:pointer; padding:0 4px; line-height:1; border-radius:3px;" onmouseover="this.style.background='#FDECEA'; this.style.color='#A52A2A'" onmouseout="this.style.background='none'; this.style.color='#999'">×</button>`}
                </div>
            </div>
        `;
    }).join('');
}

// ── Dossier en Vivo ──────────────────────────────────────────────────────────

const TOMOS_CONFIG = [
    { num: 'I',   title: 'Planificación y Requisitos', color: 'var(--sv-marino)',
      docs: ['HLRA','VP','URS','FRS','DS'] },
    { num: 'II',  title: 'Análisis de Riesgos',        color: 'var(--sv-marino)',
      docs: ['RA','IRA','RRM','MTR'] },    { num: 'III', title: 'Calificación IQ',            color: 'var(--sv-marino)',
      docs: ['PIQ','IIQ','RIQ'] },
    { num: 'IV',  title: 'Calificación OQ',            color: 'var(--sv-marino)',
      docs: ['POQ','IOQ','NCR','ROQ'] },
    { num: 'V',   title: 'Calificación PQ',            color: 'var(--sv-marino)',
      docs: ['PPQ','IPQ','RPQ'] },
    { num: 'VI',  title: 'Cierre y Sumario',           color: 'var(--sv-marino)',
      docs: ['VSR'] },
    { num: 'VII', title: 'Anexos y planillas',         color: 'var(--sv-marino)',
      docs: ['AEX','EVRA','EVPROT','EVIR'] },
];

const DOC_LABELS = {
    HLRA:'High Level Risk Assessment', VP:'Plan de Validación',
    URS:'User Requirements Spec.', FRS:'Functional Requirements Spec.',
    DS:'Design Specification', RA:'Risk Analysis (FMEA)',
    IRA:'Impact & Risk Analysis', RRM:'Risk Reduction Measures',
    MTR:'Master Test Report', PIQ:'Protocolo IQ', IIQ:'Informe IQ',
    RIQ:'Reporte / Decisión IQ', POQ:'Protocolo OQ', IOQ:'Informe OQ',
    ROQ:'Reporte / Decisión OQ', PPQ:'Protocolo PQ', IPQ:'Informe PQ',
    RPQ:'Reporte / Decisión PQ', NCR:'Non-Conformance Report',
    VSR:'Validation Summary Report',
};

const DOSSIER_STATUS_CFG = {
    pendiente:   { label:'Pendiente',   bg:'var(--sv-fondo)', border:'var(--sv-linea)', color:'var(--sv-texto-suave)', dot:'○' },
    local:       { label:'Local',       bg:'var(--sv-neutro-fondo)', border:'var(--sv-linea)', color:'var(--sv-neutro)', dot:'◉' },
    publicado:   { label:'Borrador',    bg:'var(--sv-atencion-fondo)', border:'var(--sv-linea)', color:'var(--sv-atencion)', dot:'◎' },
    en_revision: { label:'En revisión', bg:'var(--sv-neutro-fondo)', border:'var(--sv-marino-2)', color:'var(--sv-marino-2)', dot:'◑' },
    aprobado:    { label:'Aprobado',    bg:'var(--sv-bien-fondo)', border:'var(--sv-bien)', color:'var(--sv-bien)', dot:'●' },
};

let _serverDocs       = {};   // { 'URS': { status, version, updated_at }, … }
let _dossierTimer     = null;
let _lastDossierFetch = 0;

function _getDossierStatus(type) {
    const local  = packageDocs.find(d => d.type === type);
    const server = _serverDocs[type];
    if (!local && !server) return 'pendiente';
    if (local && !server)  return 'local';
    const s = server.status;
    if (s === 'approved')                   return 'aprobado';
    if (s === 'for_review' || s === 'reviewed') return 'en_revision';
    return 'publicado';  // draft
}

function renderDossierView() {
    const el = document.getElementById('dossierTomos');
    if (!el) return;

    const projId = localStorage.getItem('vscActiveProjectId') || '';
    const fetchedAt = _lastDossierFetch
        ? new Date(_lastDossierFetch).toLocaleTimeString('es-AR', {hour:'2-digit', minute:'2-digit', second:'2-digit'})
        : '—';

    let totalAll = 0, nAprobado = 0, nRevision = 0, nLocal = 0, nPendiente = 0;

    const tomoBlocks = TOMOS_CONFIG.map(tomo => {
        let tomoDone = 0;
        const cells = tomo.docs.map(type => {
            const st  = _getDossierStatus(type);
            const cfg = DOSSIER_STATUS_CFG[st];
            totalAll++;
            if (st === 'aprobado')    { nAprobado++;  tomoDone++; }
            else if (st === 'en_revision') nRevision++;
            else if (st === 'local')  nLocal++;
            else                      nPendiente++;
            const server = _serverDocs[type];
            const verTag = server ? ` v${escUsuario(server.version || 1)}` : '';
            return `<div title="${DOC_LABELS[type] || type}${verTag}" style="
                background:${cfg.bg}; border:1px solid ${cfg.border};
                border-radius:6px; padding:8px 10px;
                display:flex; flex-direction:column; gap:3px; min-width:0;">
              <div style="display:flex; align-items:center; gap:5px;">
                <span style="color:${cfg.color}; font-size:16px; line-height:1;">${cfg.dot}</span>
                <span style="font-weight:700; font-size:13px; color:${cfg.color}; letter-spacing:0.5px;">${type}</span>
                ${verTag ? `<span style="font-size:12px; color:var(--sv-texto-suave); margin-left:auto;">${verTag}</span>` : ''}
              </div>
              <div style="font-size:13px; color:var(--sv-texto); overflow-wrap:anywhere;">${DOC_LABELS[type] || ''}</div>
              <div style="font-size:12px; font-weight:600; color:${cfg.color};">${cfg.label}</div>
            </div>`;
        }).join('');

        const pct = Math.round(tomoDone / tomo.docs.length * 100);
        const pctColor = pct === 100 ? 'var(--sv-bien)' : tomo.color;

        return `<div style="margin-bottom:22px;">
          <div style="display:flex; align-items:center; gap:10px; margin-bottom:10px; flex-wrap:wrap;">
            <div style="background:var(--sv-marino); color:var(--sv-superficie); font-size:12px; font-weight:600;
              padding:3px 10px; border-radius:4px; letter-spacing:0.5px; white-space:nowrap;">
              FASE ${tomo.num}
            </div>
            <span style="font-weight:600; font-size:13px; color:var(--sv-marino);">${tomo.title}</span>
            <span style="margin-left:auto; font-size:12px; color:${pctColor}; font-weight:600; white-space:nowrap;">
              ${tomoDone}/${tomo.docs.length} aprobados
            </span>
            <div style="width:80px; height:6px; background:var(--sv-linea); border-radius:3px; overflow:hidden; flex-shrink:0;">
              <div style="width:${pct}%; height:100%; background:${pctColor}; border-radius:3px; transition:width 0.5s;"></div>
            </div>
          </div>
          <div style="display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:6px;">${cells}</div>
        </div>`;
    }).join('');

    const mkBadge = (dot, n, color, lbl) =>
        `<div style="display:flex; align-items:center; gap:4px;">
           <span style="color:${color}; font-size:16px;">${dot}</span>
           <strong style="color:${color};">${n}</strong>
           <span style="color:var(--sv-texto-suave); font-size:12px;">${lbl}</span>
         </div>`;

    const summary = `
      <div style="display:flex; gap:14px; align-items:center; flex-wrap:wrap;
        padding:10px 16px; background:var(--sv-fondo); border-radius:8px; border:1px solid var(--sv-linea); margin-bottom:20px;">
        <span style="font-weight:700; color:var(--sv-marino);">Progreso del dossier</span>
        ${mkBadge('●', nAprobado,  'var(--sv-bien)', 'Aprobados')}
        ${mkBadge('◑', nRevision,  'var(--sv-atencion)', 'En revisión')}
        ${mkBadge('◉', nLocal,     'var(--sv-neutro)', 'Solo local')}
        ${mkBadge('○', nPendiente, 'var(--sv-texto-suave)',    'Pendientes')}
        <span style="margin-left:auto; font-size:12px; color:var(--sv-texto-suave);">
          actualizado ${fetchedAt}
          <button onclick="refreshServerDocStatus()" style="margin-left:8px;
            background:none; border:none; color:var(--sv-marino-2); cursor:pointer; font-size:12px; padding:0 2px;
            text-decoration:underline;">↻ actualizar</button>
        </span>
      </div>`;

    el.innerHTML = summary + tomoBlocks;
}

async function refreshServerDocStatus() {
    const projId = localStorage.getItem('vscActiveProjectId');
    if (!projId) {
        renderDossierView();
        return;
    }
    try {
        const r = await fetch(`/api/projects/${encodeURIComponent(projId)}/documents`);
        if (!r.ok) return;
        const json = await r.json();
        if (json.ok && Array.isArray(json.documents)) {
            _serverDocs = {};
            json.documents.forEach(d => {
                _serverDocs[d.doc_type] = { status: d.status, version: d.version, updated_at: d.updated_at };
            });
            _lastDossierFetch = Date.now();
            renderDossierView();
        }
    } catch (_) { /* offline / no auth — silent */ }
}

function openDossierPanel() {
    const m = document.getElementById('modalDossier');
    if (!m) return;
    m.style.display = 'flex';
    renderDossierView();
    if (!_dossierTimer) _dossierTimer = setInterval(refreshServerDocStatus, 60000);
    if (Date.now() - _lastDossierFetch > 30000) refreshServerDocStatus();
}

function closeDossierPanel() {
    const m = document.getElementById('modalDossier');
    if (m) m.style.display = 'none';
    clearInterval(_dossierTimer);
    _dossierTimer = null;
}

// ─────────────────────────────────────────────────────────────────────────────

/** Wrapper para remover desde el botón del sidebar y refrescar UI. */
async function removePackageDocAndRefresh(code) {
    // Capturar el tipo antes de remover (para limpiar Suite Evidencias después)
    const removedDoc = getPackageDoc(code);
    const removedType = removedDoc ? (removedDoc.type || '').toUpperCase() : null;
    if (!removedDoc) return { ok: false, error: 'No se encontró el documento «' + code + '» en el paquete.' };

    // Si el servidor ya lo tiene, primero se borra ahí; si falla, no se quita de la copia local.
    const pm = window.ValidationSuite && window.ValidationSuite.projects;
    const pid = pm && pm.getActiveId();
    if (removedDoc.serverRev !== undefined && pid && window.VS && window.VS.Docs) {
        const r = await window.VS.Docs.remove(pid, removedDoc);
        if (!r || !r.ok) return { ok: false, error: (r && r.error) || 'No se pudo borrar el documento en el servidor.' };
    }

    if (!removePackageDoc(code)) return { ok: true };
    renderPackagePanel();
    if (typeof vsOnPackageDocRemoved === 'function') vsOnPackageDocRemoved(code);

    // Limpiar protocolos huérfanos en Suite Evidencias: mismo tipo y sin grupos asignados
    if (removedType && Array.isArray(protocols)) {
        const orphans = protocols.filter(p =>
            (p.type || '').toUpperCase() === removedType &&
            !groups.some(g => g.protocolId === p.id)
        );
        if (orphans.length) {
            orphans.forEach(p => {
                protocols.splice(protocols.indexOf(p), 1);
            });
            if (typeof renderTests === 'function') renderTests();
        }
    }

    await saveToStorage();
    return { ok: true };
}

/** Boton "quitar" del panel del paquete: si el servidor no deja borrar, lo avisa. */
async function quitarDocDelPanel(code) {
    const r = await removePackageDocAndRefresh(code);
    if (r && !r.ok) showNotification('No se quitó «' + code + '»: ' + (r.error || 'el servidor no respondió.'), 'error', 7000);
}
window.quitarDocDelPanel = quitarDocDelPanel;

window.loadPackageFiles = loadPackageFiles;
window.renderPackagePanel = renderPackagePanel;
window.removePackageDocAndRefresh = removePackageDocAndRefresh;

/* ====================================================================
   AEX BUILDER (Fase C) — construye el JSON AEX desde el state del gestor
   y lo dispara contra el renderer del suite (ValidationSuite.renderDocument).

   Mapping conceptual:
   - systemInfo + protocols[]  → package + document.code + extras
   - tests[] + evidences[]     → sección "aex-registro-tc"
   - packageDocs (URS/RA/IRA)  → enriquecer trazabilidad cruzada
   - matrizAprobaciones        → desde protocols/projectData o defaults
   - Validations: usar VS.tracer para resolver trazabilidad por TC

   El AEX resultante es un JSON v2.0 (con trazabilidad cross-doc) listo
   para VS.renderDocument().
   ==================================================================== */

/**
 * Resolver el resultado de la captura: el campo `resultado` per-evidencia
 * existe en el gestor (PASS/PASA/FAIL/NO PASA/OBS/PASA CON OBSERVACIONES/NA).
 * Normalizar a las etiquetas del AEX.
 */
function normalizeDictamen(estado) {
    const e = String(estado || '').toUpperCase().trim();
    if (e === 'PASS' || e === 'PASA') return 'PASS';
    if (e === 'FAIL' || e === 'NO PASA' || e === 'NOK') return 'FAIL';
    if (e === 'OBS' || e === 'PASS_OBS' || e === 'PASA CON OBSERVACIONES') return 'OBS';
    if (e === 'NA' || e === 'N/A' || e === 'NO APLICA') return 'NA';
    return estado || '';
}

/**
 * Construye el objeto AEX (schema v1.0 con trazabilidad v2.0) desde el
 * estado actual del gestor. Toma:
 *   - protocols[], groups[], tests[]: estructura del runtime
 *   - tests[i].evidences[]: imágenes + metadata por TC
 *   - packageDocs[]: docs del paquete para trazabilidad cross-doc (opcional)
 *   - systemInfo, executor, projectData: contexto general
 *
 * Devuelve un objeto compatible con VS.renderDocument({type: 'AEX'}).
 */
/**
 * Fuerza la descarga de cualquier evidencia con hasImage=true e image=null (existe en el
 * servidor/R2 pero todavía no se bajó a memoria -- normalmente carga al scrollear/abrir esa
 * evidencia puntual en la UI, ver el lazy-load de renderWorkArea). Usada antes de cualquier
 * operación que necesite TODAS las imágenes completas: AEX, guardar sesión, etc. -- sin esto,
 * cada una lee ev.image tal cual está en memoria en ese momento y cualquier evidencia no vista
 * todavía en esta sesión queda faltante en silencio, aunque exista en el servidor.
 * En lotes de 20 (no todas juntas) -- a la escala de la que se habló (700-1200 evidencias),
 * un solo Promise.all dispararía esa misma cantidad de fetches concurrentes de una, sin
 * ningún beneficio real ya que el browser igual serializa por su límite de conexiones por
 * origen. Muta los objetos evidence en el lugar; no devuelve nada.
 */
async function precargarImagenesEvidenciaFaltantes(testsAEvaluar, registro) {
    // `registro` (opcional, arreglo): recibe lo que ESTA precarga puso en memoria, para soltarlo al terminar la exportacion
    // (liberarImagenesPrecargadas). Sin el, el comportamiento es el de siempre.
    const pendientes = [];
    (testsAEvaluar || []).forEach(t => {
        (t.evidences || []).forEach(ev => {
            // Mismo chequeo que usa renderWorkArea para decidir si hay que bajar la imagen --
            // evidencias de tabla/texto no tienen hasImage, así que no se intenta fetch inútil.
            if (!ev.isEmpty && ev.hasImage && !ev.image) {
                pendientes.push({ ev, test: t });
            }
        });
    });
    if (pendientes.length === 0) return;

    showNotification(`Descargando ${pendientes.length} imagen(es) de evidencia todavía no cargadas...`);
    const LOTE = 20;
    for (let i = 0; i < pendientes.length; i += LOTE) {
        const lote = pendientes.slice(i, i + LOTE);
        const datos = await Promise.all(lote.map(p => loadEvidenceImage(p.test, p.ev).catch(() => null)));
        datos.forEach((data, j) => {
            if (!data) return;
            const { ev, test } = lote[j];
            if (Array.isArray(registro)) registro.push({ ev, imageId: evidenceImageKey(test, ev), data, previo: ev.image });
            ev.image = data;
        });
    }
}
window.precargarImagenesEvidenciaFaltantes = precargarImagenesEvidenciaFaltantes;

/**
 * Suelta de la memoria las imagenes que cargo una precarga (ev.image vuelve a su estado previo). No suelta las que el usuario
 * cambio mientras tanto (ev.image ya no es lo que cargo la precarga) ni las que todavia no tienen copia confirmada fuera de
 * memoria (subiendo, pendientes, rechazadas o retenidas en memoria). Las imagenes que ya estaban cargadas nunca estan en el registro.
 */
function liberarImagenesPrecargadas(registro) {
    if (!Array.isArray(registro)) return 0;
    let n = 0;
    for (const r of registro) {
        try {
            if (!r || !r.ev || r.ev.image !== r.data) continue;
            const est = _estadoImagenes.get(r.imageId);
            if (est && (est.estado === 'subiendo' || est.estado === 'pendiente' || est.estado === 'error')) continue;
            if (_evidMemoria.has('evidence:' + r.imageId) || _cadenaSubida.has(r.imageId)) continue;
            if (r.previo === undefined) delete r.ev.image; else r.ev.image = r.previo;
            n++;
        } catch (_) { /* ante la duda queda en memoria */ }
    }
    registro.length = 0;
    return n;
}
window.liberarImagenesPrecargadas = liberarImagenesPrecargadas;

/**
 * Cada anexo/PDF cierra UN solo protocolo (uno de IQ, otro de OQ): si hay más de un protocolo con pruebas, se pregunta cuál.
 * Devuelve el id del protocolo elegido, o null si se cancela. Con un único protocolo no pregunta.
 */
function elegirProtocolo(titulo) {
    const _protoDe = (t) => { const g = groups.find(x => x.id === t.groupId); return g ? g.protocolId : null; };
    const lista = protocols.filter(p => tests.some(t => _protoDe(t) === p.id));
    if (lista.length <= 1) return Promise.resolve(lista.length === 1 ? lista[0].id : (activeProtocolId || null));
    return new Promise((resolve) => {
        const ov = document.createElement('div');
        ov.style.cssText = 'position:fixed;inset:0;background:color-mix(in srgb, var(--sv-marino) 55%, transparent);z-index:100000;display:flex;align-items:center;justify-content:center;';
        const card = document.createElement('div');
        card.style.cssText = 'background:var(--sv-superficie);border:1px solid var(--sv-linea);border-radius:8px;padding:26px 28px;max-width:520px;width:92vw;box-shadow:0 16px 40px color-mix(in srgb, var(--sv-marino) 28%, transparent);font-family:var(--sv-fuente);';
        const h = document.createElement('div'); h.textContent = titulo || '¿De qué protocolo?';
        h.style.cssText = 'font-size:18px;font-weight:600;color:var(--sv-marino);margin-bottom:6px;';
        const sub = document.createElement('div'); sub.textContent = 'Cada documento cierra un solo protocolo.';
        sub.style.cssText = 'font-size:13px;color:var(--sv-texto-suave);margin-bottom:16px;';
        card.appendChild(h); card.appendChild(sub);
        const cerrar = (v) => { ov.remove(); resolve(v); };
        lista.forEach((p) => {
            const ts = tests.filter(t => _protoDe(t) === p.id);
            const ev = ts.reduce((n, t) => n + (t.evidences || []).filter(e => !e.isEmpty).length, 0);
            const b = document.createElement('button');
            b.textContent = p.code + ' · ' + ts.length + ' pruebas · ' + ev + ' evidencias' + (p.finalized ? ' · finalizado' : '');
            b.style.cssText = 'display:block;width:100%;text-align:left;padding:12px 14px;margin:0 0 8px;border:2px solid ' + (p.id === activeProtocolId ? 'var(--sv-dorado)' : 'var(--sv-linea)') + ';border-radius:6px;background:var(--sv-superficie);font-size:14px;font-weight:600;color:var(--sv-marino);cursor:pointer;';
            b.onclick = () => cerrar(p.id);
            card.appendChild(b);
        });
        const c = document.createElement('button'); c.textContent = 'Cancelar';
        c.style.cssText = 'margin-top:6px;padding:8px 16px;border:none;background:none;color:var(--sv-texto-suave);font-size:13px;cursor:pointer;text-decoration:underline;';
        c.onclick = () => cerrar(null); card.appendChild(c); ov.appendChild(card); document.body.appendChild(ov);
    });
}
window.elegirProtocolo = elegirProtocolo;
window.setProtocoloActivo = (id) => { activeProtocolId = id; };
window.getProtocoloActivo = () => activeProtocolId;

async function buildAexFromGestor() {
    const precargadas = [];   // lo que cargo la precarga de este armado: el AEX ya lleva sus propias copias; en memoria viva se suelta al terminar
    try { return await _buildAexFromGestor(precargadas); }
    finally { liberarImagenesPrecargadas(precargadas); }
}
async function _buildAexFromGestor(precargadas) {
    const VS = window.ValidationSuite;
    const ahora = new Date();
    // Fecha LOCAL (toISOString da la de UTC: de noche en Argentina ya es "mañana") y en texto "2 noviembre 2026", que el
    // formateador de la portada entiende; "02/11/2026" lo leía como mm/dd y emitía "11 de febrero".
    const _pad2 = (n) => String(n).padStart(2, '0');
    const _MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
    const fechaCorta = ahora.getFullYear() + '-' + _pad2(ahora.getMonth() + 1) + '-' + _pad2(ahora.getDate()); // YYYY-MM-DD
    const fechaLarga = ahora.getDate() + ' ' + _MESES[ahora.getMonth()] + ' ' + ahora.getFullYear();
    const sysCode = (systemInfo.codigoSistema || 'SIS-001').toUpperCase();
    let aexCode = 'AEX-' + sysCode;   // con más de un protocolo lleva el sufijo -IQ / -OQ / -PQ (se completa al conocer el protocolo)

    // === Protocolo origen (si hay) — toma el activo o el primero ===
    const protocolRef = protocols.find(p => p.id === activeProtocolId) || protocols[0] || null;
    const protocolCode = protocolRef ? protocolRef.code : '';
    const protocolType = protocolRef ? protocolRef.type : '';
    const protocolVersion = protocolRef && protocolRef.protocolMeta ? protocolRef.protocolMeta.version : '';
    // Protocolos que realmente aportan evidencia a este AEX (el gestor puede tener IQ y OQ juntos): se citan todos, no solo el activo.
    const _protoDeTest = (t) => { const g = groups.find(x => x.id === t.groupId); return g ? g.protocolId : null; };
    const _verProto = (p) => p.code + (p.protocolMeta && p.protocolMeta.version ? ' v' + p.protocolMeta.version : '');
    // El AEX cierra UN solo protocolo: solo sus pruebas y solo ese protocolo en portada, resumen y trazabilidad.
    const testsAlcance = protocolRef ? tests.filter(t => _protoDeTest(t) === protocolRef.id) : tests;
    const protosCit = protocolRef ? [protocolRef] : [];
    if (protocols.length > 1 && protocolRef) {
        const suf = ({ PIQ: 'IQ', POQ: 'OQ', PPQ: 'PQ' })[protocolRef.type];
        if (suf) aexCode = 'AEX-' + sysCode + '-' + suf;
    }
    const protocolosTxt = protosCit.map(_verProto).join(' · ') || protocolCode;
    const protocolTiposTxt = protosCit.map(p => p.type).join(' + ') || protocolType || '—';
    const informesTxt = protosCit.map(p => p.code.replace(/^P/, 'I')).join(' · ') || '—';
    const informeTiposTxt = protosCit.map(p => 'I' + String(p.type || 'PIQ').charAt(1) + 'Q').join(' / ') || 'IIQ';
    const todosFinalizados = protosCit.length > 0 && protosCit.every(p => p.finalized);

    // === Contar evidencias e identificar TCs con captura ===
    const testsConEvidencia = testsAlcance.filter(t => Array.isArray(t.evidences) && t.evidences.some(ev => !ev.isEmpty));
    // Código de cada prueba: su tcId o, sin él, un código de reserva único (mismo que usa el informe de pruebas ejecutadas)
    const _codigosCaso = window.ValidationSuite.aexCustodia.codigosDeCasos(testsAlcance);
    const _codigoCaso = (t) => _codigosCaso.get(t) || String(t.tcId || '').trim();
    const totalEvidencias = testsAlcance.reduce((sum, t) => sum + (Array.isArray(t.evidences) ? t.evidences.filter(ev => !ev.isEmpty).length : 0), 0);

    await precargarImagenesEvidenciaFaltantes(testsConEvidencia, precargadas);

    // Huella de cada evidencia: SHA-256 de los bytes EXACTOS de la imagen guardada (la que se sube al servidor), calculada al
    // exportar: siempre refleja la imagen vigente (si se edita o se reemplaza, cambia) y sirve igual para evidencias viejas
    // (el original sin reducir no se conserva, asi que no hay nada que verificar contra el). Se coteja con el indice del
    // servidor (sha256 de lo que guarda, u orig_sha256 de lo que recibio) y el resultado queda en hashVerificado.
    const huellaGuardada = new Map();
    for (const t of testsConEvidencia) {
        for (const ev of (t.evidences || [])) {
            if (ev.isEmpty || !ev.image) continue;
            const h = await sha256DeDataUri(ev.image);
            if (h) huellaGuardada.set(ev, h);
        }
    }
    let _indiceServidor = null;
    try {
        const pidAex = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (pidAex && window.VS && window.VS.Storage && window.VS.Storage.fetchEvidenceIndex && huellaGuardada.size) {
            _indiceServidor = { pid: pidAex, idx: await window.VS.Storage.fetchEvidenceIndex(pidAex) };
        }
    } catch (_) { _indiceServidor = null; }
    const _verificarConServidor = (t, ev, h) => {
        if (!_indiceServidor || !_indiceServidor.idx || !h) return null;
        const cid = (_indiceServidor.pid + '_' + evidenceImageKey(t, ev)).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300);
        const e = _indiceServidor.idx[cid];
        if (!e) return null;   // el servidor aun no tiene esa imagen
        const coincide = h === e.sha256 || h === e.orig_sha256;
        if (!coincide) console.warn('[AEX] la huella local de ' + cid + ' no coincide con la del servidor');
        return coincide;
    };

    // La huella canónica de la evidencia es la de lo GUARDADO en el servidor (sha256 del índice). Si la copia local es la que
    // se subió (su huella es la recibida, o ya la guardada), el anexo declara la del servidor; si no hay índice, la local.
    const _huellaCanonica = (t, ev, h) => {
        if (!_indiceServidor || !_indiceServidor.idx || !h) return h;
        const cid = (_indiceServidor.pid + '_' + evidenceImageKey(t, ev)).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300);
        const e = _indiceServidor.idx[cid];
        return e && e.sha256 && (h === e.sha256 || h === e.orig_sha256) ? e.sha256 : h;
    };

    // Registro de custodia (core/aex-custodia.js): miniaturas para la hoja de contactos y la historia de la auditoría del servidor.
    const miniaturasAex = new Map();
    for (const t of testsConEvidencia) {
        for (const ev of (t.evidences || [])) {
            if (ev.isEmpty || !ev.image) continue;
            const m = await miniaturaDeEvidencia(ev.image);
            if (m) miniaturasAex.set(ev, m);
        }
    }
    let _historiaSrv = null;
    try {
        const pidHis = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (pidHis && window.VS && window.VS.Storage && window.VS.Storage.fetchEvidenceHistoria) _historiaSrv = await window.VS.Storage.fetchEvidenceHistoria(pidHis);
    } catch (_) { _historiaSrv = null; }

    // === Helper: trazabilidad del TC vía VS.tracer + packageDocs ===
    function getTcTrazabilidad(test) {
        const g = test.protocolGuidance || {};
        const out = {
            urs: Array.isArray(g.ursVinculados) ? g.ursVinculados.filter(Boolean) : [],
            ra: g.raVinculado || '',
            ira: g.componente || '',
            componente: g.componenteDesc || ''
        };
        // Si hay packageDocs cargado, enriquecer con datos formales via tracer
        if (VS && VS.tracer && Array.isArray(packageDocs) && packageDocs.length > 0 && test.tcId) {
            try {
                const trace = VS.tracer.traceFromTcId(test.tcId, packageDocs);
                if (trace && trace.found) {
                    // Si el tracer encontró URS items enriquecidos, no los duplicamos en out
                    // (la traz queda como lista de IDs, el panel pdf-side podría enriquecer
                    // si se le pasa info — pero acá mantenemos solo IDs para el bloque inline).
                    if (!out.componente && trace.upstream.ira[0] && trace.upstream.ira[0].componente) {
                        out.componente = trace.upstream.ira[0].componente;
                    }
                }
            } catch (e) { /* silencioso */ }
        }
        return out;
    }

    // === Construir el array de tests para sección aex-registro-tc ===
    const aexTests = testsConEvidencia.map(t => {
        const g = t.protocolGuidance || {};
        const evidencias = (t.evidences || []).filter(ev => !ev.isEmpty).map(ev => ({
            step: ev.step,
            descripcion: ev.description || ev.title || '',
            image: ev.image,
            usuarioPrueba: ev.usuarioPrueba || '',
            rolPrueba: ev.rolPrueba || '',
            operacion: ev.operacion || '',
            criterioRef: ev.criterioRef || '',
            testCaseRef: ev.testCaseRef || t.tcId || '',
            timestamp: ev.captureTimestamp || ev.timestamp || '',
            captureTimestamp: ev.captureTimestamp || '',
            ejecutor: ev.executor || executor || '',
            dictamen: normalizeDictamen(ev.resultado),
            observacion: ev.observacion || ev.observaciones || '',
            originalFileName: (ev.exif && ev.exif.originalFileName) || ev.originalFileName || '',
            relativePath: (ev.exif && ev.exif.relativePath) || ev.relativePath || '',
            dimensions: ev.dimensions || ((ev.exif && ev.exif.dimensions) ? ev.exif.dimensions : null),
            cameraMake: (ev.exif && ev.exif.cameraMake) || ev.cameraMake || null,
            cameraModel: (ev.exif && ev.exif.cameraModel) || ev.cameraModel || null,
            size: ev.size || ((ev.exif && ev.exif.size) ? ev.exif.size : null),
            hash: _huellaCanonica(t, ev, huellaGuardada.get(ev)) || null,
            hashTipo: 'guardada',
            hashVerificado: _verificarConServidor(t, ev, huellaGuardada.get(ev))
        }));

        return {
            tcId: _codigoCaso(t),
            titulo: t.name || '',
            grupo: ((groups.find(gr => gr.id === t.groupId) || {}).name) || g.grupo || '',
            tipoTC: g.tipoTC || '',
            trazabilidad: getTcTrazabilidad(t),
            procedimientoResumen: g.objetivo || '',
            procedimiento: Array.isArray(g.procedimiento) ? g.procedimiento : [],
            criterioAceptacion: g.criterioAceptacion || (Array.isArray(g.criterios) ? g.criterios.join('. ') : ''),
            resultado: {
                estado: normalizeDictamen(t.resultado),
                ejecutor: executor || '',
                fecha: t.finalizedDate ? new Date(t.finalizedDate).toLocaleDateString('es-AR') : '',
                firma: '',
                criterioObservado: t.conclusion || ''
            },
            evidencias: evidencias
        };
    });

    // === trazabilidad v2.0: recibeDe (protocolo + URS) y alimentaA ===
    const trazRecibeDe = [];
    protosCit.forEach(p => {
        const tcsDelProto = testsConEvidencia.filter(t => _protoDeTest(t) === p.id).map(t => _codigoCaso(t));
        trazRecibeDe.push({
            tipo: p.type,
            code: p.code,
            version: p.protocolMeta ? p.protocolMeta.version : '',
            fechaCongelado: '',
            items: tcsDelProto,
            itemsCount: tcsDelProto.length,
            estado: p.finalized ? 'finalizado' : 'en ejecución',
            _auto: true
        });
    });
    // URS derivados desde TCs
    const ursSet = new Set();
    aexTests.forEach(t => (t.trazabilidad.urs || []).forEach(u => { if (u && u !== '—') ursSet.add(u); }));
    if (ursSet.size > 0) {
        const ursDoc = (packageDocs || []).find(d => d.type === 'URS');
        trazRecibeDe.push({
            tipo: 'URS',
            code: ursDoc ? ursDoc.code : ('URS-' + sysCode),
            version: ursDoc ? ursDoc.version : '',
            fechaCongelado: '',
            items: Array.from(ursSet).sort(),
            itemsCount: ursSet.size,
            estado: 'aprobado',
            _auto: true
        });
    }

    // === Registro de custodia (inventario, controles, historia, huella del conjunto) ===
    const _AC = window.ValidationSuite.aexCustodia;
    const _pidCust = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
    const _cidDe = (t, ev) => (_pidCust ? (_pidCust + '_' + evidenceImageKey(t, ev)).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300) : evidenceImageKey(t, ev));
    const custodiaAex = _AC.construir({
        pruebas: testsAlcance.map(t => ({
            testId: t.id,
            tcId: _codigoCaso(t),
            nombre: t.name || '',
            resultado: typeof _pdfResultadoTexto === 'function' ? _pdfResultadoTexto(t.resultado) : String(t.resultado || ''),
            pasos: (((t.protocolGuidance || {}).procedimiento) || []).map((p, i) => { const n = parseInt(p && p.paso, 10); return isFinite(n) ? n : i + 1; }),
            criterios: (() => {
                const g = t.protocolGuidance || {};
                const l = (Array.isArray(g.criterios) ? g.criterios : []).map(c => String(c || '').trim()).filter(Boolean);
                return l.length ? l : (String(g.criterioAceptacion || '').trim() ? [String(g.criterioAceptacion).trim()] : []);
            })(),
            evidencias: (t.evidences || []).filter(ev => !ev.isEmpty).map(ev => ({
                cid: _cidDe(t, ev), criterioRef: ev.criterioRef || '', image: ev.image, miniatura: miniaturasAex.get(ev) || null,
                hash: _huellaCanonica(t, ev, huellaGuardada.get(ev)) || null, hashVerificado: _verificarConServidor(t, ev, huellaGuardada.get(ev)),
                sourceType: ev.sourceType, exif: ev.exif, dimensions: ev.dimensions
            }))
        })),
        indice: _indiceServidor && _indiceServidor.idx ? _indiceServidor.idx : null,
        historia: _historiaSrv,
        informeCodigo: informesTxt === '—' ? '' : informesTxt
    });
    custodiaAex.manifiesto.huella = await _AC.huellaManifiesto(
        custodiaAex.evidencias.filter(e => e.hash).map(e => ({ id: e.id, hash: e.hash })), sha256DeTexto);
    delete custodiaAex.manifiestoTexto;

    // === Estructurar el JSON AEX ===
    return {
        schemaVersion: '1.0',
        type: 'AEX',
        package: {
            code: sysCode,
            systemName: systemInfo.nombreSistema || sysCode,
            systemVersion: '',
            systemSubtitle: '',
            client: systemInfo.empresa || 'EMPRESA',
            qmsLabel: 'Sistema de Gestión de Calidad GxP',
            year: ahora.getFullYear()
        },
        document: {
            code: aexCode,
            titleEs: 'ANEXO DE EVIDENCIAS (AEX) — REGISTRO DE CUSTODIA E INTEGRIDAD',
            titleEn: 'EVIDENCE ANNEX (AEX) — CUSTODY AND INTEGRITY RECORD',
            headerTitle: 'Anexo de evidencias (AEX)',
            version: '1.0',
            issueDate: fechaLarga,
            status: projectData.finalized ? 'Aprobado' : (todosFinalizados ? 'Emitido' : 'Borrador'),
            processOwner: executor || '',
            gampCategory: '',
            normativeFramework: 'ANMAT 4159/2023 | 21 CFR Part 11 | EU Annex 11 | FDA CSA 2022',
            extras: {
                'Protocolo origen': protocolosTxt,
                'Tipo de Protocolo': protocolTiposTxt,
                'Informe asociado': informesTxt,
                'Tests con evidencia': testsConEvidencia.length + ' / ' + testsAlcance.length,
                'Evidencias totales': String(totalEvidencias)
            }
        },
        controlCambios: [
            {
                version: '1.0',
                fecha: fechaCorta + 'T12:00:00',
                autor: executor || 'Process Owner',
                descripcion: 'Emisión inicial — registro de evidencia capturada vía Gestor de Evidencias.'
            }
        ],
        matrizAprobaciones: [
            { rol: 'Ejecutor (Validador)', nombre: executor || '', iniciales: '', fecha: fechaCorta + 'T12:00:00' },
            { rol: 'Revisor (Process Owner)', nombre: systemInfo.revisor || '', iniciales: '', fecha: '' },
            { rol: 'Aprobador (Gerente QA)', nombre: systemInfo.aprobador || '', iniciales: '', fecha: '' }
        ],
        trazabilidad: {
            schemaVersion: '2.0',
            recibeDe: trazRecibeDe,
            alimentaA: (protosCit.length ? protosCit : [{ type: 'PIQ', code: '' }]).map(p => (
                { tipo: 'I' + String(p.type || 'PIQ').charAt(1) + 'Q', codeEsperado: p.code ? p.code.replace(/^P/, 'I') : '—', relacion: 'integra-evidencia-al-informe' }
            ))
        },
        secciones: [
            // El AEX es el registro de custodia: no repite acción, esperado, obtenido ni dictamen del informe (core/aex-custodia.js).
            { tipo: 'aex-custodia', custodia: custodiaAex },
            // Solo datos (imágenes, huellas, resultados) para el Tomo III, el Libro y la actualización del informe: no se dibuja.
            {
                tipo: 'aex-registro-tc',
                titulo: 'DATOS DE EJECUCIÓN POR TEST CASE',
                agruparPorGrupo: true,
                tests: aexTests
            }
        ]
    };
}

/**
 * Handler del botón "Exportar AEX (suite)". Construye el AEX desde el state
 * del gestor y dispara VS.renderDocument() para generar el PDF.
 */
/* ====================================================================
   MERGE INFORME (Fase D) — al exportar AEX, actualiza también el informe
   correspondiente (IIQ/IOQ/IPQ) con los resultados reales de ejecución.

   El informe YA EXISTE como copia del protocolo (PIQ/POQ/PPQ) -- nunca se
   reconstruye desde cero acá, solo se le pisan los campos de RESULTADO
   (estado, ejecutor, fecha, firma, criterioObservado, evidenciasGestor,
   hallazgos) en cada TC que matchea por tcId. Todo lo redactado del
   protocolo (objetivo, criterios, precondiciones, etc.) queda intacto.

   Recorre TODAS las secciones del documento que tengan `tcs` (matriz-tc,
   tabla-test-case, resumen-ejecucion-*, hallazgos-consolidados) -- están
   intencionalmente duplicadas en el schema (ver claude-desktop-skills/
   ioq-generator.md: "el array tcs se repite en 4 secciones... NO sacarlo"),
   cada una necesita su propia copia actualizada.

   Se guarda de verdad (POST al servidor) para que Firmas y cualquier
   "Ver PDF" reflejen el progreso real apenas se ejecuta AEX -- no es una
   vista previa que se descarta.
   ==================================================================== */
const PROTOCOL_TO_INFORME = { PIQ: 'IIQ', POQ: 'IOQ', PPQ: 'IPQ' };

/**
 * Mergea los resultados (misma forma que aexTests) dentro de un documento
 * informe ya cargado. Muta y devuelve `informeData`. `mergedCount` cuenta
 * cuántas ENTRADAS de TC se actualizaron (una por sección, se repite).
 */
function mergeExecutionResultsIntoInforme(informeData, aexTests) {
    const byTcId = {};
    aexTests.forEach(t => { byTcId[t.tcId] = t; });

    let mergedCount = 0;
    const tcIdsAfectados = new Set();
    // Id del hallazgo automatico de cada caso: unico dentro del informe (antes, los digitos finales del tcId: TC-OQ-AUTH daba NC-000 y TC-IQ-001 / TC-OQ-001 chocaban)
    const _idsNc = window.ValidationSuite.aexCustodia.idsHallazgosAutomaticos(
        [].concat(...(informeData.secciones || []).map(sec => (Array.isArray(sec.tcs) ? sec.tcs : []).map(tc => tc.tcId))));
    (informeData.secciones || []).forEach(sec => {
        if (!Array.isArray(sec.tcs)) return;
        sec.tcs.forEach(tc => {
            const aex = byTcId[tc.tcId];
            if (!aex) return;
            tc.estado = aex.resultado.estado;
            tc.ejecutor = aex.resultado.ejecutor;
            tc.fechaEjecucion = aex.resultado.fecha;
            tc.firma = aex.resultado.firma || tc.firma;
            tc.criterioObservado = aex.resultado.criterioObservado;
            tc.evidenciasGestor = aex.evidencias.map(ev => ({
                descripcion: ev.descripcion,
                timestamp: ev.timestamp,
                usuarioPrueba: ev.usuarioPrueba,
                rolPrueba: ev.rolPrueba,
                criterioRef: ev.criterioRef || undefined,
            }));

            // Hallazgo a NIVEL TC (no por evidencia individual), id determinístico
            // por tcId -- así re-correr el merge actualiza el mismo hallazgo en vez
            // de duplicarlo, y si el TC pasa a PASS en una re-ejecución, se retira
            // solo el hallazgo AUTO-generado (nunca uno que el DRP haya agregado
            // a mano con otro id).
            const ncId = _idsNc.get(String(tc.tcId).trim()) || 'NC-' + String(tc.tcId);
            const yaExiste = Array.isArray(tc.hallazgos) ? tc.hallazgos.find(h => h.id === ncId) : null;
            if (aex.resultado.estado === 'FAIL' || aex.resultado.estado === 'OBS') {
                const severidad = aex.resultado.estado === 'FAIL' ? 'Mayor' : 'Menor';
                if (yaExiste) {
                    yaExiste.severidad = severidad;
                    yaExiste.descripcion = aex.resultado.criterioObservado || '';
                    // `accion` (CAPA) nunca se pisa -- es redacción humana, no dato del gestor.
                } else {
                    tc.hallazgos = (tc.hallazgos || []).concat([{
                        id: ncId, severidad, descripcion: aex.resultado.criterioObservado || '', accion: '',
                    }]);
                }
            } else if (yaExiste) {
                tc.hallazgos = tc.hallazgos.filter(h => h.id !== ncId);
            }

            mergedCount++;
            tcIdsAfectados.add(tc.tcId);
        });
    });

    // Cualquier TC del gestor que no matcheó NINGUNA sección del informe (tcId con
    // typo, TC de un protocolo distinto, etc.) se reporta -- antes se perdía en
    // silencio, sin ningún aviso de que ese resultado no se aplicó.
    const tcIdsSinMatch = aexTests
        .map(t => t.tcId)
        .filter(tcId => !tcIdsAfectados.has(tcId));

    return { mergedCount, tcCount: tcIdsAfectados.size, tcIdsSinMatch };
}

/**
 * Punto de entrada: dado el protocolo activo y los aexTests ya compilados,
 * actualiza (si existe) el informe correspondiente en el servidor. No hace
 * nada si no hay protocolo activo reconocido, si no hay TCs con evidencia,
 * o si el informe todavía no fue creado (nunca se auto-crea acá -- nace
 * como copia del protocolo, eso es responsabilidad de /gxp-generate).
 */
async function actualizarInformeDesdeGestor(protocolType, aexTests) {
    const informeType = PROTOCOL_TO_INFORME[protocolType];
    if (!informeType || !aexTests || aexTests.length === 0) return null;

    // window.ValidationSuite (motor de render/proyectos) y window.VS (storage-server.js,
    // write-through al servidor) son DOS globals DISTINTOS en este codebase -- Storage
    // vive en VS, no en ValidationSuite. Ver saveToStorage() más arriba para el mismo
    // patrón ya establecido (`window.VS && window.VS.Storage`).
    const VSuite = window.ValidationSuite;
    const projectId = VSuite && VSuite.projects && VSuite.projects.getActiveId && VSuite.projects.getActiveId();
    const Storage = window.VS && window.VS.Storage;
    if (!projectId || !Storage || typeof Storage.getDocument !== 'function') return null;

    let existing;
    try {
        existing = await Storage.getDocument(projectId, informeType);
    } catch (e) {
        console.warn('[actualizarInformeDesdeGestor] no se pudo leer el informe existente:', e);
        return null;
    }
    if (!existing || !existing.json_data) {
        // No existe todavía -- no se auto-crea, se lo avisa al usuario para que lo genere primero.
        return { skipped: true, reason: 'no_existe', informeType };
    }

    let informeData;
    try {
        informeData = typeof existing.json_data === 'string' ? JSON.parse(existing.json_data) : existing.json_data;
    } catch (e) {
        console.warn('[actualizarInformeDesdeGestor] json_data del informe existente es inválido:', e);
        return { skipped: true, reason: 'json_invalido', informeType };
    }

    const { mergedCount, tcCount, tcIdsSinMatch } = mergeExecutionResultsIntoInforme(informeData, aexTests);
    if (mergedCount === 0) {
        return { skipped: true, reason: 'sin_matches', informeType };
    }

    const saved = await Storage.saveDocument(projectId, informeType, informeData, existing.status || 'draft');
    if (!saved) {
        return { skipped: true, reason: 'error_guardado', informeType };
    }
    return { skipped: false, informeType, tcCount, tcIdsSinMatch };
}

/**
 * Punto de entrada de UI, independiente de "Exportar AEX" (pedido del usuario,
 * 2026-09-21: "a veces no saco el AEX, podemos hacerlo sin el AEX?"). Compila
 * `testsConEvidencia` de la MISMA forma que exportarAex(), pero no genera ni
 * descarga ningún PDF -- solo actualiza el informe (IIQ/IOQ/IPQ) correspondiente
 * al protocolo activo. Devuelve el resultado de actualizarInformeDesdeGestor
 * (o null si no hay nada para actualizar) y muestra su propia notificación.
 */
async function actualizarInformeDesdeEjecucion(aexPrearmado) {
    // Si el AEX ya se armó (exportarAex) se reutiliza: antes se armaba dos veces, con dos cargas de todas las imágenes.
    const aexJson = (aexPrearmado && aexPrearmado.secciones) ? aexPrearmado : await buildAexFromGestor();
    let testsConEvidencia = (aexJson.secciones.find(s => s.tipo === 'aex-registro-tc') || {}).tests || [];
    if (testsConEvidencia.length === 0) {
        showNotification('No hay tests con evidencias capturadas todavía.', 'warning');
        return null;
    }
    const protocolRef = protocols.find(p => p.id === activeProtocolId) || protocols[0] || null;
    const protocolType = protocolRef ? protocolRef.type : '';

    // Filtrar a solo los TCs del protocolo activo -- buildAexFromGestor() junta TCs de
    // TODOS los protocolos cargados en el Gestor (modo merge: PIQ + POQ + PPQ conviven en
    // el mismo runtime), pero acá solo interesa actualizar el informe de un protocolo a la
    // vez. Sin este filtro, un TC de OTRO protocolo con evidencia real (que nunca va a
    // matchear tcIds contra este informe) queda mezclado en testsConEvidencia y puede
    // reportar "ningún TC matchea" aunque sí hubiera uno válido para este informe,
    // simplemente perdido entre ruido de otro protocolo (hallazgo H-3 del testing E2E).
    // Solo se excluye un TC si declara pertenecer a OTRO protocolo -- uno creado a mano
    // (vía "+ nueva prueba") no trae protocolSource, y no hay forma de saber a qué
    // protocolo pertenece, así que no se descarta por las dudas.
    if (protocolType) {
        const tipoPorTcId = {};
        tests.forEach(t => {
            if (t.protocolSource && t.protocolSource.type) tipoPorTcId[t.tcId] = t.protocolSource.type;
        });
        testsConEvidencia = testsConEvidencia.filter(t => {
            const tipo = tipoPorTcId[t.tcId];
            return !tipo || tipo === protocolType;
        });
        if (testsConEvidencia.length === 0) {
            showNotification(
                `Hay TCs con evidencia capturada, pero ninguno pertenece al protocolo activo (${protocolType}) -- revisá si es el protocolo correcto o si el TC ejecutado es de otro protocolo cargado en el Gestor.`,
                'warning'
            );
            return null;
        }
    }

    let resultado;
    try {
        resultado = await actualizarInformeDesdeGestor(protocolType, testsConEvidencia);
    } catch (e) {
        console.error('[actualizarInformeDesdeEjecucion] error:', e);
        showNotification('Error actualizando el informe: ' + e.message, 'error');
        return null;
    }
    if (resultado && !resultado.skipped) {
        showNotification(`Informe ${resultado.informeType} actualizado con ${resultado.tcCount} TC(s) ejecutados.`);
        if (resultado.tcIdsSinMatch && resultado.tcIdsSinMatch.length > 0) {
            showNotification(
                `${resultado.tcIdsSinMatch.length} TC(s) del gestor no matchearon ningún TC del informe -- revisá el tcId: ${resultado.tcIdsSinMatch.join(', ')}`,
                'warning'
            );
        }
    } else if (resultado && resultado.reason === 'no_existe') {
        showNotification(`No se actualizó el informe ${resultado.informeType} porque todavía no existe -- generalo primero.`, 'warning');
    } else if (resultado && resultado.reason === 'error_guardado') {
        showNotification(`No se pudo guardar el informe ${resultado.informeType} actualizado.`, 'error');
    } else if (resultado && resultado.reason === 'sin_matches') {
        showNotification(`Ningún TC ejecutado matchea con el informe ${resultado.informeType} -- revisá los tcId.`, 'warning');
    } else if (!resultado) {
        showNotification('No se pudo determinar el proyecto/protocolo activo para actualizar el informe.', 'warning');
    }
    return resultado;
}
window.actualizarInformeDesdeEjecucion = actualizarInformeDesdeEjecucion;

async function exportarAex() {
    try {
        if (!validateSystemInfo()) return;
        // Un AEX por protocolo: se elige cuál (IQ u OQ) y se arma solo con sus pruebas.
        const _pidAex = await elegirProtocolo('¿De qué protocolo es el AEX?');
        if (!_pidAex) return;
        activeProtocolId = _pidAex;

        // Pruebas sin carpeta no entran al AEX: se avisa antes de armarlo.
        if (typeof _pdfAvisarPruebasSinCarpeta === 'function' && !await _pdfAvisarPruebasSinCarpeta(tests, groups)) return;

        const VS = window.ValidationSuite;
        if (!VS || typeof VS.renderDocument !== 'function') {
            showNotification('Validation Suite no está cargada. No se puede generar AEX.', 'error');
            return;
        }

        const aexJson = await buildAexFromGestor();
        const testsConEvidencia = (aexJson.secciones.find(s => s.tipo === 'aex-registro-tc') || {}).tests || [];

        if (testsConEvidencia.length === 0) {
            const proceed = await drpConfirm(
                'No hay tests con evidencias capturadas. ¿Generar el AEX vacío de todos modos (como registro estructural)?',
                'AEX sin evidencias', 'warning'
            );
            if (!proceed) return;
        }

        // Actualizar el informe (IIQ/IOQ/IPQ) correspondiente con los mismos resultados
        // que se están compilando para el AEX -- si de paso ya estás exportando el AEX,
        // el informe se refresca solo, sin que haga falta apretar el botón aparte.
        if (testsConEvidencia.length > 0) {
            try {
                // El informe (IIQ/IOQ) ya puede estar redactado y en revisión: actualizarlo es una decisión, no un efecto colateral.
                const actualizar = await drpConfirm(
                    '¿Actualizar también el informe (IIQ/IOQ) del proyecto con los resultados de este AEX? Si el informe ya fue redactado o enviado a firmas, conviene responder que no.',
                    'Actualizar informe', 'warning'
                );
                if (actualizar) await actualizarInformeDesdeEjecucion(aexJson);
            } catch (e) {
                console.warn('[exportarAex] actualizarInformeDesdeEjecucion falló, el AEX se genera igual:', e);
            }
        }

        const sysCode = (systemInfo.codigoSistema || 'SIS-001').toUpperCase();
        const fileName = ((aexJson.document && aexJson.document.code) || ('AEX-' + sysCode)) + '-' + window.ValidationSuite.aexCustodia.fechaLocal() + '.pdf';

        showNotification('Generando AEX vía Validation Suite...');
        aexJson._partnerBranding = typeof VS.fetchPartnerBranding === 'function'
            ? await VS.fetchPartnerBranding() : null;
        const pdfAex = await VS.renderDocument(aexJson, { download: true, fileName: fileName });
        showNotification('AEX generado: ' + fileName);
        // El AEX sale del sistema y no se guarda: solo queda el registro (quién, cuándo, cuántas evidencias, SHA-256 del PDF).
        registrarAexGenerado(aexJson, pdfAex).then((r) => {
            if (!r || r.ok !== true) showNotification('El AEX se generó, pero no se pudo dejar el registro de auditoría en el servidor.', 'error');
        });
    } catch (e) {
        console.error('[exportarAex] error:', e);
        showNotification('Error generando AEX: ' + e.message, 'error');
    }
}

/**
 * Registra en la auditoría del servidor el AEX recién generado. Calcula el SHA-256 de los bytes del PDF que se entregan.
 * El servidor toma el usuario de la sesión: acá solo se mandan datos del documento. Devuelve {ok} o null si falla.
 */
async function registrarAexGenerado(aexJson, pdfBlob) {
    try {
        const VSS = window.VS && window.VS.Storage;
        const pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (!VSS || typeof VSS.registrarAex !== 'function' || !pid || !pdfBlob || typeof pdfBlob.arrayBuffer !== 'function') return null;
        const h = new Uint8Array(await window.crypto.subtle.digest('SHA-256', await pdfBlob.arrayBuffer()));
        const sec = (aexJson.secciones || []).find(s => s.tipo === 'aex-registro-tc') || {};
        const tcs = sec.tests || [];
        const r = await VSS.registrarAex(pid, {
            codigo: String((aexJson.document && aexJson.document.code) || 'AEX').replace(/[^A-Za-z0-9._ -]/g, '_').slice(0, 64),
            protocolo: String((protocols.find(p => p.id === activeProtocolId) || {}).code || '').replace(/[^A-Za-z0-9._ -]/g, '_').slice(0, 64),
            evidencias: tcs.reduce((n, t) => n + (t.evidencias || []).length, 0),
            pruebas: tcs.length,
            pdf_sha256: Array.from(h).map(x => x.toString(16).padStart(2, '0')).join(''),
            pdf_bytes: Math.max(1, pdfBlob.size),
            ancho_max: AEX_MINIATURA_LADO,      // el anexo solo incrusta miniaturas de la hoja de contactos
            calidad: AEX_MINIATURA_CALIDAD
        });
        return r && r.data ? r.data : null;
    } catch (e) { console.warn('[aex] registro de auditoría:', e); return null; }
}
window.registrarAexGenerado = registrarAexGenerado;
window.buildAexFromGestor = buildAexFromGestor;
window.mergeExecutionResultsIntoInforme = mergeExecutionResultsIntoInforme;
window.actualizarInformeDesdeGestor = actualizarInformeDesdeGestor;
window.exportarAex = exportarAex;

/**
 * Importar protocolo (PIQ / POQ / PPQ) y transformarlo a estructura del gestor.
 *
 * Mapping:
 *   data.document.code/version/type  →  protocols[].{ code, name, type, protocolMeta }
 *   tabla-test-case.tcs[].grupo      →  groups[] (uno por grupo único)
 *   tabla-test-case.tcs[]            →  tests[] con protocolGuidance + protocolSource opcionales
 *
 * Los campos opcionales (protocolGuidance, protocolSource) son aditivos:
 * tests cargados desde sesiones gestor antiguas siguen funcionando sin ellos.
 */

/**
 * Importa las fotos reales desde un JSON de evidencias v3.0 (DRP_Evidencias_*.json)
 * sin tocar los packageDocs del proyecto activo.
 * Reemplaza protocols/groups/tests del runtime con los del archivo.
 */
async function mergeEvidencePhotos(file) {
    let raw;
    try {
        raw = JSON.parse(await file.text());
    } catch (e) {
        showNotification('Archivo inválido — no es un JSON de evidencias.', 'error');
        return;
    }
    if (!raw.protocols || !raw.groups || !raw.tests) {
        showNotification('El archivo no tiene formato de evidencias v3.0 (protocols/groups/tests).', 'error');
        return;
    }
    const totalPhotos = (raw.tests || []).reduce((s, t) =>
        s + (t.evidences || []).filter(ev => ev.image && !ev.isEmpty).length, 0);

    const ok = await drpConfirm(
        `Cargar ${raw.tests.length} tests con ${totalPhotos} foto(s) del archivo "${escUsuario(file.name)}"?\n\nLos documentos del paquete (packageDocs) no se modifican.`,
        'Cargar evidencias reales', 'info'
    );
    if (!ok) return;

    protocols = raw.protocols || [];
    groups = raw.groups || [];
    tests = raw.tests || [];

    await saveToStorage();
    showNotification(`✓ ${raw.tests.length} tests y ${totalPhotos} fotos cargados.`, 'success');
    setTimeout(() => typeof renderTests === 'function' && renderTests(), 400);
}

async function importProtocolJSON(data, opts) {
    opts = opts || {};
    try {
        const code = data.document?.code || data.package?.code || 'PROTO';
        const version = data.document?.version || '1.0';
        const titulo = data.document?.titleEs || data.document?.headerTitle || code;

        // Modo merge: agregar el protocolo al runtime sin resetear los anteriores.
        // Útil para cargar PIQ + POQ + PPQ del mismo paquete en paralelo.
        const merge = opts.merge === true;

        // Extraer TCs de todas las secciones tabla-test-case (docs multi-modulo)
        const tablaTCs = (data.secciones || []).filter(s => s.tipo === 'tabla-test-case');
        const tcs = tablaTCs.flatMap(s => Array.isArray(s.tcs) ? s.tcs : []);
        // schemaModo: 'criterios' (IQ) | 'procedimiento' (OQ). Si no se declara
        // a nivel sección, detectamos por la forma del primer TC.
        const schemaModo = (tablaTCs[0] && tablaTCs[0].schemaModo)
            || (tcs[0] && Array.isArray(tcs[0].procedimiento) && tcs[0].procedimiento.length > 0 ? 'procedimiento' : 'criterios');

        if (tcs.length === 0) {
            showNotification('El protocolo no contiene Test Cases (sección tabla-test-case)', 'error');
            return;
        }

        // Validación merge: no duplicar protocolos por code
        if (merge && protocols.some(p => p.code === code)) {
            showNotification(`Protocolo ${code} ya está cargado en el runtime — se omite duplicado.`, 'warning');
            return;
        }

        // Confirmación de sobrescritura (skip si el caller ya preguntó o si es merge)
        if (!opts.skipConfirm && !merge && (tests.length > 0 || groups.length > 0 || protocols.length > 0)) {
            if (!await drpConfirm(
                `Esto reemplazara TODO el contenido actual con el protocolo ${escUsuario(code)} v${escUsuario(version)} (${tcs.length} Test Cases).`,
                'Cargar protocolo?', 'warning'
            )) return;
        }

        // Reset estado SOLO si no es merge
        if (!merge) {
            protocols = [];
            groups = [];
            tests = [];
            activeProtocolId = null;
            activeTestId = null;
        }

        // SystemInfo desde el package: solo en modo replace, o si está vacío en modo merge.
        // En merge no sobrescribimos: asumimos que todos los protocolos del paquete
        // comparten el mismo package.code y ya está poblado del primero.
        if (data.package && (!merge || !systemInfo.codigoSistema)) {
            systemInfo = {
                empresa: data.package.client || '',
                nombreSistema: data.package.systemName || '',
                codigoSistema: data.package.code || '',
                proveedor: '',
                revisor: '',
                aprobador: ''
            };
            const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
            setVal('empresa', systemInfo.empresa);
            setVal('nombreSistema', systemInfo.nombreSistema);
            setVal('codigoSistema', systemInfo.codigoSistema);
            setVal('proveedor', '');
            setVal('revisor', '');
            setVal('aprobador', '');
        } else if (merge && data.package && data.package.code && data.package.code !== systemInfo.codigoSistema) {
            // Aviso: el protocolo nuevo pertenece a otro paquete que el activo.
            console.warn(`[importProtocol/merge] paquete del nuevo protocolo (${data.package.code}) difiere del runtime activo (${systemInfo.codigoSistema})`);
        }

        // Crear el protocolo
        const protocol = {
            id: 'protocol_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9),
            name: titulo,
            code: code,
            type: data.type, // 'PIQ' | 'POQ' | 'PPQ'
            collapsed: false,
            finalized: false,
            conclusion: '',
            resultado: '',
            protocolMeta: {
                version: version,
                schemaVersion: data.schemaVersion || '1.0',
                issueDate: data.document?.issueDate || '',
                gampCategory: data.document?.gampCategory || '',
                normativeFramework: data.document?.normativeFramework || ''
            }
        };
        protocols.push(protocol);
        // En merge, no robamos el "activo" al protocolo que ya estaba; solo lo seteamos
        // si no hay ninguno todavía. En replace, este es el nuevo activo.
        if (!activeProtocolId) activeProtocolId = protocol.id;

        // Grupos a partir de tc.grupo únicos (preserva orden de aparición)
        const groupMap = {};
        let groupSeq = 0;
        const baseTs = Date.now();
        tcs.forEach(tc => {
            const grupoName = tc.grupo || 'Sin grupo';
            if (!groupMap[grupoName]) {
                const newGroup = {
                    id: 'group_' + baseTs + '_' + (groupSeq++) + '_' + Math.random().toString(36).substr(2, 9),
                    name: grupoName,
                    protocolId: protocol.id,
                    collapsed: false
                };
                groups.push(newGroup);
                groupMap[grupoName] = newGroup.id;
            }
        });

        // protocolSource común a todos los tests
        const protocolSource = {
            code: code,
            version: version,
            type: data.type,
            schemaVersion: data.schemaVersion || '1.0',
            schemaModo: schemaModo
        };

        // Crear tests
        tcs.forEach((tc, idx) => {
            const groupId = groupMap[tc.grupo || 'Sin grupo'];
            const newTest = {
                id: 'test_' + baseTs + '_' + idx + '_' + Math.random().toString(36).substr(2, 9),
                name: tc.titulo || tc.tcId,
                tcId: tc.tcId || '',
                groupId: groupId,
                evidences: [],
                finalized: false,
                conclusion: '',
                resultado: '',
                // ═══ Campos opcionales (protocolo-aware) ═══
                // Schema-aware: criterios[] para IQ, procedimiento[]+criterioAceptacion para OQ.
                // Ambos sets pueden coexistir si el JSON los trae, pero el render del panel
                // prioriza la forma del schemaModo declarado.
                protocolGuidance: {
                    schemaModo: schemaModo,
                    objetivo: tc.objetivo || '',
                    precondiciones: Array.isArray(tc.precondiciones) ? tc.precondiciones : [],
                    // IQ
                    criterios: Array.isArray(tc.criterios) ? tc.criterios : [],
                    evidenciaEsperada: tc.evidenciaEsperada || '',
                    // OQ
                    procedimiento: Array.isArray(tc.procedimiento) ? tc.procedimiento : [],
                    criterioAceptacion: tc.criterioAceptacion || '',
                    tipoTC: tc.tipoTC || '',
                    nivel: tc.nivel || '',
                    grupoFuncional: tc.grupoFuncional || '',
                    // Común
                    profundidad: tc.profundidad || '',
                    componente: tc.componente || '',
                    componenteDesc: tc.componenteDesc || '',
                    raScore: typeof tc.raScore === 'number' ? tc.raScore : null,
                    ursVinculados: Array.isArray(tc.ursVinculados) ? tc.ursVinculados : [],
                    raVinculado: tc.raVinculado || ''
                },
                protocolSource: protocolSource
            };
            tests.push(newTest);

            // Memorizar tcId para el datalist
            if (newTest.tcId) addRecentTestDataValue('tcIds', newTest.tcId);
        });

        // ProjectData fresh
        projectData = { finalized: false, conclusion: '', resultado: '' };

        // Agregar al paquete documental (Fase B.1) — el protocolo recién cargado
        // queda disponible para trazabilidad cruzada con otros docs del paquete.
        // El protocolo "runtime" (tests/groups/protocols) se ejecuta; el doc
        // crudo guardado en packageDocs es lectura para el motor de trazabilidad.
        try { addPackageDoc(data, { fileName: code + '.json' }); } catch (e) { /* silencioso */ }

        // Persistir ANTES de cualquier interacción del usuario que pueda recargar.
        // Sin await acá había una ventana donde recargar la página perdía el
        // import (saveToStorage es async por IndexedDB; aunque no hay imágenes
        // a guardar en un import inicial, el await garantiza que localStorage
        // termine de escribirse antes de continuar).
        await saveToStorage();

        // Refrescar UI
        renderTests();
        renderWorkArea();
        if (typeof updateGroupSelects === 'function') updateGroupSelects();
        if (typeof refreshTestDataDatalists === 'function') refreshTestDataDatalists();
        if (typeof renderPackagePanel === 'function') renderPackagePanel();

        const grupoCount = Object.keys(groupMap).length;
        showNotification(
            `✓ Protocolo cargado: ${code} v${version} — ${tcs.length} TCs en ${grupoCount} grupo(s)`
        );
    } catch (error) {
        showNotification('Error al cargar protocolo: ' + error.message, 'error');
    }
}

/**
 * Importar sesión desde archivo JSON
 */
// Campos de "datos del sistema" que lee estadoVivoDelProyecto(): al importar una sesión se repueblan TODOS; los que el archivo no
// trae quedan vacíos (no se heredan del proyecto que estaba abierto).
const _SESION_CAMPOS_SISTEMA = ['empresa', 'cliente', 'nombreSistema', 'codigoSistema', 'versionSistema', 'categoriaGamp',
    'tipoSistema', 'proveedor', 'revisor', 'aprobador', 'auditor', 'fechaInicio', 'fechaCierre', 'notasProyecto'];

/** Valida la forma de un archivo de sesión. Devuelve null si está bien, o el texto claro del problema. */
function _sesionValidarForma(data) {
    const esObj = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);
    if (!esObj(data)) return 'el archivo no es una sesión del gestor (se esperaba un objeto JSON)';
    if (!data.version) return 'falta «version»: no parece una sesión exportada por este gestor';
    if (!Array.isArray(data.tests)) return '«tests» debe ser una lista de pruebas';
    for (const [i, t] of data.tests.entries()) {
        if (!esObj(t)) return 'la prueba n.º ' + (i + 1) + ' no es válida';
        if (t.id === undefined || t.id === null || t.id === '') return 'la prueba n.º ' + (i + 1) + ' no tiene id';
        if (t.evidences !== undefined && !Array.isArray(t.evidences)) return 'las evidencias de la prueba «' + String(t.name || t.id) + '» no son una lista';
        if (Array.isArray(t.evidences) && t.evidences.some(ev => !esObj(ev))) return 'la prueba «' + String(t.name || t.id) + '» tiene una evidencia que no es válida';
    }
    for (const k of ['protocols', 'groups', 'packageDocs']) {
        if (data[k] !== undefined && data[k] !== null && !Array.isArray(data[k])) return '«' + k + '» debe ser una lista';
    }
    if (data.packageDocs && data.packageDocs.some(d => !esObj(d))) return '«packageDocs» tiene un elemento que no es válido';
    if (data.systemInfo !== undefined && data.systemInfo !== null && !esObj(data.systemInfo)) return '«systemInfo» debe ser un objeto';
    return null;
}

/** Los documentos importados vienen de otro proyecto: sus marcas de revisión/huella del servidor no valen acá. */
function _sesionLimpiarMarcasServidor(docs) {
    return (docs || []).map(d => {
        const c = Object.assign({}, d);
        ['serverRev', 'serverCode', 'serverHash'].forEach(k => { delete c[k]; });
        return c;
    });
}

function importSessionJSON(file) {
    // console.log('🔄 IMPORTANDO JSON:', file.name, file.size, 'bytes');

    const reader = new FileReader();

    reader.onload = async function (e) {
        // console.log('📖 FileReader onload ejecutado');
        try {
            const data = JSON.parse(e.target.result);

            // ═══ AUTODETECCIÓN DE PROTOCOLO (PIQ / POQ / PPQ) ═══
            // Si el JSON declara type de protocolo, lo transformamos a estructura del gestor
            // (protocolos/grupos/tests) preservando guidance + source como metadata.
            if (data.type === 'PIQ' || data.type === 'POQ' || data.type === 'PPQ') {
                return await importProtocolJSON(data);
            }

            // Validar estructura de sesión del gestor
            const problema = _sesionValidarForma(data);
            if (problema) throw new Error('Archivo JSON inválido: ' + problema);

            // ¿Es de este proyecto? Si el código del sistema del archivo difiere del abierto, se pide confirmación explícita.
            const codigoAbierto = ((document.getElementById('codigoSistema') || {}).value || '').trim();
            const codigoArchivo = String((data.systemInfo && data.systemInfo.codigoSistema) || '').trim();
            if (codigoAbierto && codigoAbierto.toLowerCase() !== codigoArchivo.toLowerCase()) {
                const ok = await drpConfirm(
                    'El archivo es del sistema <strong>' + (codigoArchivo ? escUsuario(codigoArchivo) : '(sin código)') +
                    '</strong> y el proyecto abierto es <strong>' + escUsuario(codigoAbierto) + '</strong>. ' +
                    'Si continuás, el contenido del proyecto abierto se reemplaza por el del archivo.',
                    'El archivo es de otro sistema', 'warning', { okLabel: 'Importar igual' });
                if (!ok) return;
            }

            // Confirmar sobrescritura
            if (tests.length > 0 || groups.length > 0 || protocols.length > 0) {
    // //                 console.log('⚠ Hay datos existentes, solicitando confirmación...');
                if (!await drpConfirm('Esto reemplazara TODO el contenido actual.', 'Sobrescribir datos?', 'warning')) {
    // //                     console.log('❌ Usuario canceló la importación');
                    return;
                }
            }

            // console.log('📥 Cargando datos en memoria...');

            // Cargar datos
            systemInfo = Object.assign({}, data.systemInfo || {});
            _SESION_CAMPOS_SISTEMA.forEach(k => { if (systemInfo[k] === undefined || systemInfo[k] === null) systemInfo[k] = ''; });
            executor = data.executor || '';
            protocols = data.protocols || [];
            groups = data.groups || [];
            tests = data.tests.map(t => Array.isArray(t.evidences) ? t : Object.assign({}, t, { evidences: [] }));
            projectData = data.projectData || {
                finalized: false,
                conclusion: '',
                resultado: ''
            };

            // Restaurar paquete documental (Fase B.1) — mutación in-place
            packageDocs.length = 0;
            if (Array.isArray(data.packageDocs)) {
                _sesionLimpiarMarcasServidor(data.packageDocs).forEach(d => packageDocs.push(d));
            }


    // //             console.log('✓ Datos cargados en variables globales:', {
    //             protocols: protocols.length,
    //             groups: groups.length,
    //             tests: tests.length
    //         });

            // Resetear IDs activos
            activeProtocolId = null;
            activeTestId = null;

            // Actualizar UI
            _SESION_CAMPOS_SISTEMA.forEach(k => {
                const el = document.getElementById(k);
                if (el) el.value = String(systemInfo[k] === undefined || systemInfo[k] === null ? '' : systemInfo[k]);
            });
            document.getElementById('ejecutor').value = executor || '';

            // console.log('🖊 Campos UI actualizados');

            // Guardar en localStorage
            // console.log('💾 Guardando en localStorage...');
            saveToStorage();

            // Renderizar
            // console.log('🎨 Renderizando UI...');
            renderTests();
            renderWorkArea();

            // Calcular total de evidencias
            const totalEvidencias = tests.reduce((sum, t) => sum + t.evidences.length, 0);

            showNotification(`✓ Sesión importada: ${protocols.length} protocolos, ${groups.length} carpetas, ${tests.length} pruebas, ${totalEvidencias} evidencias`);

    // //             console.log('✅ JSON IMPORTADO EXITOSAMENTE:');
    // //             console.log('- Protocolos:', protocols.length);
    // //             console.log('- Carpetas:', groups.length);
    // //             console.log('- Pruebas:', tests.length);
    // //             console.log('- Evidencias:', totalEvidencias);
        } catch (error) {
    // //             console.error('❌ Error importando JSON:', error);
            showNotification('Error al importar: ' + error.message, 'error');
        }
    };

    reader.onerror = function (error) {
    // //         console.error('❌ FileReader error:', error);
        showNotification('Error al leer el archivo', 'error');
    };

    // console.log('📂 Iniciando lectura del archivo...');
    reader.readAsText(file);
}

/* ====================================================================
   INICIALIZACIÓN DE UI
   ==================================================================== */

/**
 * Inicializar elementos de interfaz
 */
function initUI() {
    // Botones padre/hijo (acordeón)
    initParentButtons();

    // Event listeners de botones principales
    initButtonListeners();

    // Event listeners de modales
    initModalListeners();

    // Captura de Ctrl+V
    initPasteListener();

    // Drag & Drop global
    initDragDropGlobal();

    // Split-button dropdowns (toolbar estilo Windows)
    initSplitButtons();

    // Búsqueda en sidebar
    initSidebarSearch();

    // Indicador de almacenamiento
    updateStorageIndicator();

    // Documentos asociados
    initAssociatedDocs();

    // Renderizar UI inicial
    renderTests();
    renderWorkArea();

    // //     console.log('UI inicializada - Tests y workspace renderizados');
}

/**
 * Inicializar split-buttons con dropdowns estilo Windows
 * Usa position:fixed para evitar clipping del toolbar overflow
 */
function initSplitButtons() {
    const allDropdowns = document.querySelectorAll('.tb-dropdown');

    // Mover dropdowns al body para evitar clipping por overflow del toolbar
    allDropdowns.forEach(dd => document.body.appendChild(dd));

    function closeAllDropdowns() {
        allDropdowns.forEach(dd => {
            dd.classList.remove('active');
        });
        document.querySelectorAll('.tb-split.open').forEach(s => s.classList.remove('open'));
    }

    function positionDropdown(dropdown, triggerEl) {
        const rect = triggerEl.getBoundingClientRect();
        const split = triggerEl.closest('.tb-split');
        const splitRect = split.getBoundingClientRect();

        // Posicionar debajo del split-button, alineado a la izquierda
        let left = splitRect.left;
        let top = splitRect.bottom + 3;

        // Si se sale de la pantalla por la derecha, alinear al borde derecho del boton
        dropdown.style.left = '0px';
        dropdown.style.top = '0px';
        dropdown.classList.add('active');

        const ddRect = dropdown.getBoundingClientRect();
        if (left + ddRect.width > window.innerWidth - 8) {
            left = splitRect.right - ddRect.width;
        }
        if (left < 4) left = 4;

        dropdown.classList.remove('active');

        // Si se sale por abajo, mover hacia arriba
        if (top + ddRect.height > window.innerHeight - 8) {
            top = splitRect.top - ddRect.height - 3;
            if (top < 4) top = 4;
        }

        dropdown.style.left = left + 'px';
        dropdown.style.top = top + 'px';
    }

    function toggleDropdown(triggerEl, e) {
        e.stopPropagation();
        const dropId = triggerEl.getAttribute('data-dropdown');
        const dropdown = document.getElementById(dropId);
        const split = triggerEl.closest('.tb-split');
        const isOpen = dropdown.classList.contains('active');

        closeAllDropdowns();

        if (!isOpen) {
            positionDropdown(dropdown, triggerEl);
            dropdown.classList.add('active');
            split.classList.add('open');
        }
    }

    // Flechas toggle dropdown
    document.querySelectorAll('.tb-split-arrow').forEach(arrow => {
        arrow.addEventListener('click', (e) => toggleDropdown(arrow, e));
    });

    // Botones principales que tambien abren dropdown
    document.querySelectorAll('.tb-split-main[data-dropdown]').forEach(main => {
        main.addEventListener('click', (e) => toggleDropdown(main, e));
    });

    // Cerrar dropdown al hacer click en un item
    allDropdowns.forEach(dd => {
        dd.querySelectorAll('button').forEach(btn => {
            btn.addEventListener('click', () => closeAllDropdowns());
        });
    });

    // Cerrar al hacer click fuera
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.tb-split') && !e.target.closest('.tb-dropdown')) {
            closeAllDropdowns();
        }
    });

    // Cerrar con Escape
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') closeAllDropdowns();
    });

    // Reposicionar al hacer scroll en el toolbar
    document.querySelector('.app-toolbar')?.addEventListener('scroll', closeAllDropdowns);
}

/**
 * Búsqueda en sidebar — filtra protocolos/carpetas/pruebas en tiempo real
 */
function initSidebarSearch() {
    const searchInput = document.getElementById('sidebarSearch');
    if (!searchInput) return;

    let debounceTimer;
    searchInput.addEventListener('input', () => {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
            renderTests();
        }, 200);
    });
}

/**
 * Obtener query de búsqueda actual del sidebar
 */
function getSidebarSearchQuery() {
    const input = document.getElementById('sidebarSearch');
    return input ? input.value.trim().toLowerCase() : '';
}

/**
 * Verificar si un test/grupo/protocolo coincide con la búsqueda
 */
function matchesSearch(name, query) {
    if (!query) return true;
    return name.toLowerCase().includes(query);
}

/**
 * Filtro avanzado para tests — soporta búsqueda por:
 * - Nombre del test (substring)
 * - tcId (TC-IQ-001, TC-OQ-036, etc.)
 * - URS vinculados (URS-044, URS-NF-001)
 * - RA vinculado (RA-021, RA-024)
 * - Componente IRA (COMP-SW-01, COMP-INF-03)
 *
 * Si el query empieza con URS-, RA-, COMP- o TC-, hace match exacto
 * (case-insensitive) contra esos campos. Si no, hace match parcial al
 * nombre. Eso permite filtrar el sidebar a "todos los TCs que tocan
 * URS-044" con una sola query.
 */
function matchesTestFilter(test, query) {
    if (!query) return true;
    if (!test) return false;

    const q = String(query).trim().toUpperCase();

    // Detectar query con shape de ID
    const isIdQuery = /^(URS|RA|COMP|TC)-/.test(q);

    if (isIdQuery) {
        // Match contra tcId
        if (test.tcId && String(test.tcId).toUpperCase() === q) return true;

        const g = test.protocolGuidance;
        if (g) {
            // URS vinculados
            if (Array.isArray(g.ursVinculados)) {
                if (g.ursVinculados.some(u => String(u).toUpperCase() === q)) return true;
            }
            // RA vinculado
            if (g.raVinculado && String(g.raVinculado).toUpperCase() === q) return true;
            // IRA componente
            if (g.componente && String(g.componente).toUpperCase() === q) return true;
        }

        // Si es ID query y no hubo match → falla (no caer a match por nombre)
        return false;
    }

    // Query normal: match parcial contra el nombre + tcId como bonus
    const lower = String(query).trim().toLowerCase();
    if (String(test.name || '').toLowerCase().includes(lower)) return true;
    if (test.tcId && String(test.tcId).toLowerCase().includes(lower)) return true;
    return false;
}
window.matchesTestFilter = matchesTestFilter;

/**
 * Actualizar indicador de almacenamiento en el sidebar
 */
async function updateStorageIndicator() {
    try {
        const stats = await getDBStats();
        const container = document.getElementById('storageIndicator');

        if (!container) {
            // Crear indicador si no existe
            const statsDiv = document.querySelector('.sb-stats');
            if (!statsDiv) return;

            const indicator = document.createElement('div');
            indicator.id = 'storageIndicator';
            indicator.style.cssText = 'padding: 4px 12px; font-size: 12px; color: var(--sv-texto-suave);';
            statsDiv.parentNode.insertBefore(indicator, statsDiv.nextSibling);
        }

        const el = document.getElementById('storageIndicator');
        if (!el) return;

        const usageMB = (stats.usage / 1024 / 1024).toFixed(1);
        const percent = stats.usagePercent || 0;
        const barColor = percent > 80 ? 'var(--sv-error)' : percent > 50 ? 'var(--sv-atencion)' : 'var(--sv-bien)';

        el.innerHTML = `
            <div style="display:flex;align-items:center;gap:6px;" title="Copias de imágenes guardadas en este navegador, de todos los proyectos que se abrieron en él. No es la cantidad de evidencias del proyecto abierto.">
                <div style="flex:1;height:4px;background:var(--sv-linea);border-radius:2px;overflow:hidden;">
                    <div style="width:${Math.min(percent, 100)}%;height:100%;background:${barColor};border-radius:2px;"></div>
                </div>
                <span>Copias en este navegador: ${usageMB} MB (${stats.count} img)</span>
            </div>`;

        if (percent > 80) {
            showNotification(`Almacenamiento al ${percent}% - Considera limpiar datos antiguos`, 'warning');
        }
    } catch (e) { /* silenciar si IndexedDB no disponible */ }
}

/**
 * Validación de nombre único
 */
function isNameUnique(name, collection, excludeId) {
    const normalized = name.trim().toLowerCase();
    return !collection.some(item => item.id !== excludeId && item.name.trim().toLowerCase() === normalized);
}

/**
 * Auto-backup: guardar copia de seguridad en localStorage con timestamp
 */
function createAutoBackup() {
    try {
        const data = {
            version: '3.0',
            timestamp: new Date().toISOString(),
            systemInfo: {
                empresa: document.getElementById('empresa')?.value || '',
                nombreSistema: document.getElementById('nombreSistema')?.value || '',
                codigoSistema: document.getElementById('codigoSistema')?.value || '',
                proveedor: document.getElementById('proveedor')?.value || ''
            },
            executor: document.getElementById('ejecutor')?.value || '',
            protocols: protocols,
            groups: groups,
            tests: tests.map(t => ({
                ...t,
                evidences: t.evidences.map(e => {
                    const copy = { ...e };
                    delete copy.image;
                    delete copy._imgLoading; delete copy._imgFailed; delete copy._imgAuto;
                    if (copy.hasImage === undefined && e.image) copy.hasImage = true;
                    return copy;
                })
            })),
            projectData: projectData
        };

        // Rotar backups: mantener últimos 3
        const backupKeys = [];
        for (let i = 0; i < localStorage.length; i++) {
            const key = localStorage.key(i);
            if (key && key.startsWith('vscBackup_')) backupKeys.push(key);
        }
        backupKeys.sort();
        while (backupKeys.length >= 3) {
            localStorage.removeItem(backupKeys.shift());
        }

        const backupKey = 'vscBackup_' + Date.now();
        localStorage.setItem(backupKey, JSON.stringify(data));
    } catch (e) { /* silenciar si quota exceeded */ }
}

/**
 * Restaurar desde backup
 */
function showRestoreBackupModal() {
    const backupKeys = [];
    for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key && key.startsWith('vscBackup_')) backupKeys.push(key);
    }
    backupKeys.sort().reverse();

    if (backupKeys.length === 0) {
        showNotification('No hay backups disponibles', 'warning');
        return;
    }

    let html = `<div style="padding: 20px;">
        <h3 style="margin-bottom: 15px;">Restaurar desde Backup</h3>
        <p style="margin-bottom: 15px; color: var(--sv-texto-suave); font-size: 13px;">Se reemplazarán los datos actuales. Las imágenes en IndexedDB se conservan.</p>
        <div style="display: flex; flex-direction: column; gap: 8px;">`;

    backupKeys.forEach(key => {
        const ts = parseInt(key.replace('vscBackup_', ''));
        const date = new Date(ts);
        const label = date.toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });
        try {
            const data = JSON.parse(localStorage.getItem(key));
            const testCount = data.tests ? data.tests.length : 0;
            html += `<button onclick="restoreBackup('${escapeJsAttr(key)}')" style="padding: 12px; border: 1px solid var(--sv-linea); background: var(--sv-superficie); color: var(--sv-texto); font-family: inherit; font-size: 13px; border-radius: 6px; cursor: pointer; text-align: left;">
                <strong>${label}</strong><br>
                <span style="color: var(--sv-texto-suave); font-size: 12px;">${testCount} pruebas | ${escUsuario(data.systemInfo?.nombreSistema || 'Sin nombre')}</span>
            </button>`;
        } catch (e) { /* skip corrupt */ }
    });

    html += `</div></div>`;

    const modal = document.createElement('div');
    modal.className = 'modal active';
    modal.id = 'customModal';
    modal.innerHTML = `<div class="modal-content">${html}</div>`;
    modal.onclick = (e) => { if (e.target === modal) closeCustomModal(); };
    document.body.appendChild(modal);
}

async function restoreBackup(backupKey) {
    if (!await drpConfirm('Se reemplazaran los datos actuales.', 'Restaurar backup?', 'warning')) return;

    try {
        const data = JSON.parse(localStorage.getItem(backupKey));
        if (!data) throw new Error('Backup vacío');

        localStorage.setItem('vscTestsData_v3', JSON.stringify(data));
        closeCustomModal();
        location.reload();
    } catch (e) {
        showNotification('Error al restaurar backup: ' + e.message, 'error');
    }
}

/**
 * Reordenar carpetas dentro de un protocolo (arriba/abajo)
 */

/* ====================================================================
   EXPORTAR RAW DATA — ZIP con estructura de carpetas trazable
   ==================================================================== */

function downloadZipIndex() {
    if (!window._lastZipIndex) {
        showNotification('Exportá el ZIP primero para generar el índice', 'warning');
        return;
    }
    const blob = new Blob([window._lastZipIndex], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Indice_Trazabilidad_${window.ValidationSuite.aexCustodia.fechaLocal()}.txt`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { document.body.removeChild(a); URL.revokeObjectURL(url); }, 2000);
    showNotification('Índice de trazabilidad descargado');
}

function openZipExportModal() {
    // Pre-llenar nombre del archivo
    const projectName = document.getElementById('projectName')?.value || 'Proyecto';
    const protocol = document.getElementById('protocolCode')?.value || '';
    const sanitized = (projectName + (protocol ? '_' + protocol : '')).replace(/[^a-zA-Z0-9_\- ]/g, '_').substring(0, 50);
    document.getElementById('zipFileName').value = `RawData_${sanitized}_${window.ValidationSuite.aexCustodia.fechaLocal()}`;

    // Llenar opciones de carpeta
    updateZipScopeOptions();

    // Reset UI
    document.getElementById('zipProgress').style.display = 'none';
    document.getElementById('btnExportZip').disabled = false;

    showModal('modalExportZip');
}

function updateZipScopeOptions() {
    const scope = document.getElementById('zipScope').value;
    const folderSelectDiv = document.getElementById('zipFolderSelect');
    const folderSelect = document.getElementById('zipFolderChoice');

    if (scope === 'folder') {
        folderSelectDiv.style.display = 'block';
        folderSelect.innerHTML = '';
        groups.forEach(g => {
            const protocol = protocols.find(p => p.id === g.protocolId);
            const opt = document.createElement('option');
            opt.value = g.id;
            opt.textContent = `${protocol ? protocol.code + ' - ' : ''}${g.name}`;
            folderSelect.appendChild(opt);
        });
    } else {
        folderSelectDiv.style.display = 'none';
    }
}

async function executeZipExport() {
    if (typeof JSZip === 'undefined') {
        showNotification('JSZip no esta cargado. Verifica tu conexion a internet.', 'error');
        return;
    }

    const fileName = document.getElementById('zipFileName')?.value.trim() || 'RawData_Export';
    const scope = document.getElementById('zipScope').value;
    const includeMetadata = document.getElementById('zipIncludeMetadata').checked;
    const includeIndex = document.getElementById('zipIncludeIndex').checked;
    const folderId = document.getElementById('zipFolderChoice')?.value;

    // Alcance «carpeta» sin carpeta elegida: no se exporta todo en silencio.
    if (scope === 'folder' && (!folderId || !groups.some(g => g.id === folderId))) {
        showNotification('Elegi la carpeta a exportar: con alcance «carpeta» hay que seleccionar una. No se exporto nada.', 'warning');
        return;
    }

    // Show progress
    const progressDiv = document.getElementById('zipProgress');
    const progressBar = document.getElementById('zipProgressBar');
    const progressText = document.getElementById('zipProgressText');
    progressDiv.style.display = 'block';
    document.getElementById('btnExportZip').disabled = true;

    try {
        const zip = new JSZip();

        // Determinar qué tests exportar
        let testsToExport = [];
        let folderMap = {};

        if (scope === 'folder' && folderId) {
            const group = groups.find(g => g.id === folderId);
            const protocol = protocols.find(p => p.id === group?.protocolId);
            testsToExport = tests.filter(t => t.groupId === folderId);
            if (group) folderMap[folderId] = { group, protocol };
        } else {
            testsToExport = [...tests];
            groups.forEach(g => {
                const protocol = protocols.find(p => p.id === g.protocolId);
                folderMap[g.id] = { group: g, protocol };
            });
        }

        // Contar total de imágenes para progreso
        let totalImages = 0;
        testsToExport.forEach(t => {
            t.evidences.forEach(e => {
                if (!e.isEmpty && (e.image || e.hasImage)) totalImages++;
            });
        });

        if (totalImages === 0) {
            showNotification('No hay imagenes para exportar', 'warning');
            progressDiv.style.display = 'none';
            document.getElementById('btnExportZip').disabled = false;
            return;
        }

        let processed = 0;
        const faltantes = [];                       // evidencias cuya imagen no se pudo obtener: se declaran, no se pierden en silencio
        const rutasUsadas = new Set();              // rutas ya escritas (en minuscula: Windows no distingue mayusculas al extraer)
        const codigos = (window.ValidationSuite && window.ValidationSuite.aexCustodia && window.ValidationSuite.aexCustodia.codigosDeCasos)
            ? window.ValidationSuite.aexCustodia.codigosDeCasos(testsToExport) : new Map();
        const fechaLegible = (f) => {
            if (!f) return '—';
            const d = new Date(f);
            return isNaN(d.getTime()) ? '—' : d.toLocaleString('es-AR');
        };
        let indexContent = [];
        indexContent.push('═══════════════════════════════════════════════════════════════');
        indexContent.push('  INDICE DE TRAZABILIDAD - RAW DATA');
        indexContent.push(`  Proyecto: ${document.getElementById('projectName')?.value || 'N/A'}`);
        indexContent.push(`  Fecha de exportacion: ${new Date().toLocaleString('es-AR')}`);
        indexContent.push(`  Total imagenes: ${totalImages}`);
        indexContent.push('═══════════════════════════════════════════════════════════════');
        indexContent.push('');

        // Procesar cada test
        for (const test of testsToExport) {
            const groupInfo = folderMap[test.groupId];
            const protocolCode = groupInfo?.protocol?.code || 'SinProtocolo';
            const folderName = groupInfo?.group?.name || 'Sin_Carpeta';

            // Sanitizar nombres para paths de archivo
            const safeProt = protocolCode.replace(/[^a-zA-Z0-9_\- ]/g, '_');
            const safeFolder = folderName.replace(/[^a-zA-Z0-9_\- ]/g, '_').substring(0, 40);
            const safeTest = test.name.replace(/[^a-zA-Z0-9_\- ]/g, '_').substring(0, 40);

            // Ruta unica por prueba: si otra ya ocupa la ruta (mismo nombre saneado o mismos primeros 40 caracteres),
            // se agrega el codigo del caso (o el de reserva «TEST-xxxxxx»); si aun asi choca, un contador.
            let basePath = `${safeProt}/${safeFolder}/${safeTest}`;
            if (rutasUsadas.has(basePath.toLowerCase())) {
                const cod = String(codigos.get(test) || test.tcId || ('TEST-' + String(test.id == null ? '' : test.id).replace(/[^A-Za-z0-9]/g, '').slice(-6).toUpperCase())).replace(/[^a-zA-Z0-9_\- ]/g, '_');
                basePath = `${safeProt}/${safeFolder}/${safeTest}__${cod}`;
                for (let k = 2; rutasUsadas.has(basePath.toLowerCase()); k++) basePath = `${safeProt}/${safeFolder}/${safeTest}__${cod}_${k}`;
            }
            rutasUsadas.add(basePath.toLowerCase());

            indexContent.push(`CARPETA: ${basePath}`);

            const testMetadata = {
                testName: test.name,
                testId: test.id,
                protocol: protocolCode,
                folder: folderName,
                finalized: test.finalized || false,
                resultado: test.resultado || '',
                conclusion: test.conclusion || '',
                evidences: []
            };

            // Carga y conversion a PNG de las imagenes de esta prueba, de a 4 en paralelo; el resultado se
            // consume despues en el orden original, asi nombres, rutas y faltantes salen igual que en serie.
            const aProcesar = test.evidences.filter(ev => !ev.isEmpty);
            const cargadas = new Array(aProcesar.length);
            let sigCarga = 0;
            const cargar = async () => {
                while (sigCarga < aProcesar.length) {
                    const idx = sigCarga++;
                    const evidence = aProcesar[idx];
                    // Obtener imagen (puede estar en memoria o en IndexedDB)
                    let imageData = evidence.image;
                    let motivoFalta = '';
                    if (!imageData && evidence.hasImage) {
                        try {
                            imageData = await loadEvidenceImage(test, evidence);
                        } catch (e) { motivoFalta = (e && e.message) || String(e); }
                    }
                    if (imageData) {
                        try {
                            imageData = await imagenAPng(imageData);   // el ZIP entrega PNG aunque el servidor guarde WebP sin pérdida
                        } catch (e) { imageData = null; motivoFalta = 'no se pudo convertir la imagen a PNG: ' + ((e && e.message) || e); }
                    }
                    cargadas[idx] = { imageData, motivoFalta };
                }
            };
            await Promise.all([cargar(), cargar(), cargar(), cargar()]);

            for (let idxEv = 0; idxEv < aProcesar.length; idxEv++) {
                const evidence = aProcesar[idxEv];
                const { imageData, motivoFalta } = cargadas[idxEv];
                cargadas[idxEv] = null;

                if (!imageData) {
                    faltantes.push({
                        caso: test.tcId || codigos.get(test) || test.name || test.id || '',
                        prueba: test.name || '',
                        paso: evidence.step == null ? '' : evidence.step,
                        id: evidence.id || evidence.cid || '',
                        descripcion: evidence.description || '',
                        motivo: motivoFalta || 'la imagen no esta disponible (ni en este navegador ni en el servidor)'
                    });
                    continue;
                }

                const stepStr = String(evidence.step).padStart(3, '0');
                const desc = (evidence.description || 'sin_descripcion').replace(/[^a-zA-Z0-9_\- ]/g, '_').substring(0, 30);
                let imgFileName = `PASO_${stepStr}_${desc}.png`;
                // Mismo paso y descripcion en la misma prueba: nunca se pisa; el repetido lleva un numero.
                for (let k = 2; rutasUsadas.has(`${basePath}/${imgFileName}`.toLowerCase()); k++) imgFileName = `PASO_${stepStr}_${desc}_${k}.png`;
                rutasUsadas.add(`${basePath}/${imgFileName}`.toLowerCase());

                // Convertir base64 a binario
                const base64Content = imageData.replace(/^data:image\/\w+;base64,/, '');
                zip.file(`${basePath}/${imgFileName}`, base64Content, { base64: true, compression: 'STORE' });   // PNG ya comprimido: sin DEFLATE (mismos bytes)

                // Metadata de evidencia
                const evidMeta = {
                    step: evidence.step,
                    file: imgFileName,
                    description: evidence.description || '',
                    operacion: evidence.operacion || '',
                    resultado: evidence.resultado || 'Sin resultado',
                    usuarioPrueba: evidence.usuarioPrueba || '',
                    rolPrueba: evidence.rolPrueba || '',
                    testCaseRef: evidence.testCaseRef || '',
                    criterioRef: evidence.criterioRef || '',
                    executor: evidence.executor || test.executor || '',
                    timestamp: evidence.captureTimestamp || evidence.timestamp || '',
                    dimensions: evidence.dimensions || null,
                    size: evidence.size || null
                };
                testMetadata.evidences.push(evidMeta);

                const fecha = evidence.captureTimestamp || evidence.timestamp;
                const fechaStr = fechaLegible(fecha);
                indexContent.push(`    Archivo: ${imgFileName}`);
                let lineaInfo = `       Operacion: ${evidence.operacion || 'N/A'} | Resultado: ${evidence.resultado || 'Sin resultado'} | ${fechaStr === '—' ? 'Fecha' : (evidence.captureTimestamp ? 'Fecha de captura' : 'Fecha de carga')}: ${fechaStr}`;
                if (evidence.usuarioPrueba || evidence.rolPrueba || evidence.testCaseRef) {
                    const datosLinea = [];
                    if (evidence.usuarioPrueba) datosLinea.push(`Usuario: ${evidence.usuarioPrueba}`);
                    if (evidence.rolPrueba) datosLinea.push(`Rol: ${evidence.rolPrueba}`);
                    if (evidence.testCaseRef) datosLinea.push(`TC: ${evidence.testCaseRef}`);
                    lineaInfo += `\n       ${datosLinea.join(' | ')}`;
                }
                indexContent.push(lineaInfo);

                processed++;
                const pct = Math.round((processed / totalImages) * 100);
                progressBar.style.width = pct + '%';
                progressText.textContent = `Procesando ${processed}/${totalImages} imagenes...`;

                // Yield para no bloquear UI
                if (processed % 5 === 0) await new Promise(r => setTimeout(r, 0));
            }

            // Guardar metadata JSON por test
            if (includeMetadata && testMetadata.evidences.length > 0) {
                zip.file(`${basePath}/_metadata.json`, JSON.stringify(testMetadata, null, 2));
            }

            indexContent.push('');
        }

        // Faltantes: se declaran dentro del ZIP con caso, paso, identificador y motivo.
        if (faltantes.length > 0) {
            const lineas = [
                'IMAGENES QUE NO SE PUDIERON INCLUIR EN ESTE ZIP',
                `Proyecto: ${document.getElementById('projectName')?.value || 'N/A'}`,
                `Fecha de exportacion: ${new Date().toLocaleString('es-AR')}`,
                `Incluidas: ${processed} de ${totalImages}. Faltan: ${faltantes.length}.`,
                ''
            ];
            faltantes.forEach((f, i) => {
                lineas.push(`${i + 1}. Caso: ${f.caso}${f.prueba && f.prueba !== f.caso ? ' (' + f.prueba + ')' : ''} | Paso: ${f.paso === '' ? 'sin paso' : f.paso} | Identificador: ${f.id || 'sin identificador'}`);
                if (f.descripcion) lineas.push(`   Descripcion: ${f.descripcion}`);
                lineas.push(`   Motivo: ${f.motivo}`);
            });
            zip.file('FALTANTES.txt', lineas.join('\r\n'));
        }

        // Guardar indice en memoria para descarga separada si el usuario quiere
        if (includeIndex) {
            indexContent.push('═══════════════════════════════════════════════════════════════');
            indexContent.push(`  Exportado: ${new Date().toLocaleString('es-AR')}`);
            indexContent.push(`  Imagenes exportadas: ${processed} de ${totalImages}${faltantes.length ? '; faltan ' + faltantes.length + ' (ver FALTANTES.txt)' : ''}`);
            indexContent.push('═══════════════════════════════════════════════════════════════');
            window._lastZipIndex = indexContent.join('\r\n');
        }

        progressText.textContent = 'Generando archivo ZIP...';
        progressBar.style.width = '100%';

        // ZIP de imágenes PNG (+ _metadata.json por prueba y, solo si hay imágenes faltantes, FALTANTES.txt)
        const blob = await zip.generateAsync({
            type: 'blob',
            compression: 'DEFLATE',
            compressionOptions: { level: 6 },
            mimeType: 'application/zip'
        });

        const safeName = fileName.replace(/[^a-zA-Z0-9_\- ]/g, '_');
        const sizeMB = (blob.size / 1024 / 1024).toFixed(1);
        const resumenImg = faltantes.length
            ? `${processed} de ${totalImages} imagenes; faltan ${faltantes.length} (ver FALTANTES.txt)`
            : `${processed} imagenes`;
        const tipoAviso = faltantes.length ? 'warning' : 'success';

        // showSaveFilePicker: escribe directo al disco sin MOTW
        if (window.showSaveFilePicker) {
            try {
                const handle = await window.showSaveFilePicker({
                    suggestedName: `${safeName}.zip`,
                    types: [{ description: 'Archivo ZIP', accept: { 'application/zip': ['.zip'] } }]
                });
                const writable = await handle.createWritable();
                await writable.write(blob);
                await writable.close();
                showNotification(`ZIP guardado (${sizeMB} MB, ${resumenImg}). Sin bloqueo de Windows.`, tipoAviso, faltantes.length ? 12000 : undefined);
                closeModal('modalExportZip');
                return;
            } catch (pickerErr) {
                if (pickerErr.name === 'AbortError') {
                    showNotification('Exportación cancelada', 'warning');
                    progressDiv.style.display = 'none';
                    document.getElementById('btnExportZip').disabled = false;
                    return;
                }
            }
        }

        // Fallback clasico
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${safeName}.zip`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { document.body.removeChild(a); URL.revokeObjectURL(url); }, 3000);
        showNotification(`ZIP exportado (${sizeMB} MB, ${resumenImg}).`, tipoAviso, faltantes.length ? 12000 : 8000);

        closeModal('modalExportZip');

    } catch (err) {
        console.error('Error en export ZIP:', err);
        showNotification('Error al generar ZIP: ' + err.message, 'error');
    } finally {
        progressDiv.style.display = 'none';
        document.getElementById('btnExportZip').disabled = false;
    }
}

/* ====================================================================
   DOCUMENTOS ASOCIADOS — Adjuntar docs no ejecutables al proyecto
   ==================================================================== */

function openAssociatedDocsModal() {
    renderAssociatedDocsList();
    showModal('modalAssociatedDocs');
}

function initAssociatedDocs() {
    const input = document.getElementById('uploadAssocDocInput');
    if (!input) return;

    input.addEventListener('change', async (e) => {
        const files = Array.from(e.target.files);
        if (files.length === 0) return;

        for (const file of files) {
            if (file.size > 50 * 1024 * 1024) {
                showNotification(`${file.name} excede 50MB, omitido`, 'error');
                continue;
            }

            const arrayBuffer = await file.arrayBuffer();

            const doc = {
                id: `assoc_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`,
                name: file.name,
                type: file.type || 'application/octet-stream',
                size: file.size,
                data: arrayBuffer,  // binario puro en IndexedDB
                addedDate: new Date().toISOString(),
                category: detectDocCategory(file.name)
            };

            await saveDocToDB(doc);
            renderAssociatedDocsList();
            showNotification(`Documento adjuntado: ${file.name}`);
        }
        input.value = '';
    });
}

function detectDocCategory(filename) {
    const lower = filename.toLowerCase();
    if (lower.includes('manual')) return 'Manual';
    if (lower.includes('politica') || lower.includes('policy')) return 'Politica';
    if (lower.includes('plan')) return 'Plan';
    if (lower.includes('procedimiento') || lower.includes('sop')) return 'Procedimiento';
    if (lower.includes('especificacion') || lower.includes('spec') || lower.includes('urs') || lower.includes('req')) return 'Especificacion';
    if (lower.includes('riesgo') || lower.includes('risk')) return 'Analisis de Riesgo';
    if (lower.includes('diseno') || lower.includes('design')) return 'Documento de Diseno';
    return 'Documento General';
}

// --- IndexedDB SEPARADA para documentos asociados (evita conflictos de version) ---

const DOCS_DB_NAME = 'GestorEvidencias_DocsDB';
const DOCS_DB_VERSION = 1;
const DOCS_STORE = 'associatedDocs';
let docsDb = null;

function initDocsDB() {
    return new Promise((resolve, reject) => {
        const req = indexedDB.open(DOCS_DB_NAME, DOCS_DB_VERSION);
        req.onerror = () => reject(req.error);
        req.onsuccess = () => { docsDb = req.result; resolve(docsDb); };
        req.onupgradeneeded = (e) => {
            const d = e.target.result;
            if (!d.objectStoreNames.contains(DOCS_STORE)) {
                d.createObjectStore(DOCS_STORE, { keyPath: 'id' });
            }
        };
    });
}

async function getDocsDB() {
    if (docsDb) return docsDb;
    return await initDocsDB();
}

async function saveDocToDB(doc) {
    const d = await getDocsDB();
    return new Promise((resolve, reject) => {
        const tx = d.transaction(DOCS_STORE, 'readwrite');
        tx.objectStore(DOCS_STORE).put(doc);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
    });
}

async function getAssociatedDocs() {
    try {
        const d = await getDocsDB();
        return new Promise((resolve, reject) => {
            const tx = d.transaction(DOCS_STORE, 'readonly');
            const req = tx.objectStore(DOCS_STORE).getAll();
            req.onsuccess = () => resolve(req.result || []);
            req.onerror = () => reject(req.error);
        });
    } catch (e) { return []; }
}

async function getAssociatedDocById(docId) {
    try {
        const d = await getDocsDB();
        return new Promise((resolve, reject) => {
            const tx = d.transaction(DOCS_STORE, 'readonly');
            const req = tx.objectStore(DOCS_STORE).get(docId);
            req.onsuccess = () => resolve(req.result || null);
            req.onerror = () => reject(req.error);
        });
    } catch (e) { return null; }
}

async function removeAssociatedDoc(docId) {
    const d = await getDocsDB();
    return new Promise((resolve, reject) => {
        const tx = d.transaction(DOCS_STORE, 'readwrite');
        tx.objectStore(DOCS_STORE).delete(docId);
        tx.oncomplete = () => {
            renderAssociatedDocsList();
            showNotification('Documento eliminado');
            resolve();
        };
        tx.onerror = () => reject(tx.error);
    });
}

async function updateDocCategory(docId, category) {
    const doc = await getAssociatedDocById(docId);
    if (doc) {
        doc.category = category;
        await saveDocToDB(doc);
    }
}

async function renderAssociatedDocsList() {
    const container = document.getElementById('associatedDocsList');
    if (!container) return;

    const docs = await getAssociatedDocs();

    if (docs.length === 0) {
        container.innerHTML = '<p style="text-align: center; color: var(--vsc-gris); font-size: 12px; padding: 20px;">No hay documentos asociados</p>';
        return;
    }

    const formatSize = (bytes) => {
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    };

    const categories = ['Manual', 'Politica', 'Plan', 'Procedimiento', 'Especificacion', 'Analisis de Riesgo', 'Documento de Diseno', 'Documento General'];

    container.innerHTML = docs.map(doc => `
        <div style="display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--vsc-gris-claro); border-radius: 6px; margin-bottom: 6px; background: white;">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--vsc-azul)" stroke-width="2" style="flex-shrink: 0;"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
            <div style="flex: 1; min-width: 0;">
                <div style="font-size: 12px; font-weight: 600; color: var(--vsc-texto); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(doc.name)}</div>
                <div style="font-size: 10px; color: var(--vsc-gris);">${formatSize(doc.size)} | ${new Date(doc.addedDate).toLocaleDateString('es-AR')}</div>
            </div>
            <select onchange="updateDocCategory('${escapeJsAttr(doc.id)}', this.value)" style="font-size: 11px; padding: 2px 4px; border: 1px solid var(--vsc-gris-claro); border-radius: 4px; color: var(--vsc-azul); background: var(--vsc-gris-claro);">
                ${categories.map(c => `<option value="${escUsuario(c)}" ${doc.category === c ? 'selected' : ''}>${escUsuario(c)}</option>`).join('')}
            </select>
            <button onclick="removeAssociatedDoc('${escapeJsAttr(doc.id)}')" style="background: none; border: none; cursor: pointer; color: var(--vsc-gris); padding: 4px;" title="Eliminar">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
            </button>
        </div>
    `).join('');
}

function moveGroupUp(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    const siblings = groups.filter(g => g.protocolId === group.protocolId);
    const idx = siblings.indexOf(group);
    if (idx <= 0) return;

    const globalIdx = groups.indexOf(group);
    const prevSibling = siblings[idx - 1];
    const prevGlobalIdx = groups.indexOf(prevSibling);

    groups.splice(globalIdx, 1);
    groups.splice(prevGlobalIdx, 0, group);

    renderTests();
    saveToStorage();
}

function moveGroupDown(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    const siblings = groups.filter(g => g.protocolId === group.protocolId);
    const idx = siblings.indexOf(group);
    if (idx >= siblings.length - 1) return;

    const globalIdx = groups.indexOf(group);
    const nextSibling = siblings[idx + 1];
    const nextGlobalIdx = groups.indexOf(nextSibling);

    groups.splice(globalIdx, 1);
    groups.splice(nextGlobalIdx, 0, group);

    renderTests();
    saveToStorage();
}

/**
 * Reordenar pruebas dentro de una carpeta (arriba/abajo)
 */
function moveTestUp(testId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    const siblings = tests.filter(t => t.groupId === test.groupId);
    const idx = siblings.indexOf(test);
    if (idx <= 0) return;

    const globalIdx = tests.indexOf(test);
    const prevSibling = siblings[idx - 1];
    const prevGlobalIdx = tests.indexOf(prevSibling);

    tests.splice(globalIdx, 1);
    tests.splice(prevGlobalIdx, 0, test);

    renderTests();
    saveToStorage();
}

function moveTestDown(testId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    const siblings = tests.filter(t => t.groupId === test.groupId);
    const idx = siblings.indexOf(test);
    if (idx >= siblings.length - 1) return;

    const globalIdx = tests.indexOf(test);
    const nextSibling = siblings[idx + 1];
    const nextGlobalIdx = tests.indexOf(nextSibling);

    tests.splice(globalIdx, 1);
    tests.splice(nextGlobalIdx, 0, test);

    renderTests();
    saveToStorage();
}

/**
 * Inicializar botones padre/hijo (acordeón)
 */
function initParentButtons() {
    const parentButtons = document.querySelectorAll('.parent-btn');

    parentButtons.forEach(btn => {
        btn.addEventListener('click', function () {
            const group = this.dataset.group;
            const submenu = document.getElementById(`submenu-${group}`);

            // Toggle active en botón
            this.classList.toggle('active');

            // Toggle active en submenu
            if (submenu) {
                submenu.classList.toggle('active');
            }

            // Cerrar otros submenus
            parentButtons.forEach(other => {
                if (other !== this) {
                    other.classList.remove('active');
                    const otherGroup = other.dataset.group;
                    const otherSubmenu = document.getElementById(`submenu-${otherGroup}`);
                    if (otherSubmenu) {
                        otherSubmenu.classList.remove('active');
                    }
                }
            });
        });
    });

    // //     console.log('Botones padre/hijo inicializados');
}

/**
 * Inicializar listeners de botones principales
 */
function initButtonListeners() {
    // GESTIÓN
    const btnNuevoProtocolo = document.getElementById('btnNuevoProtocolo');
    if (btnNuevoProtocolo) {
        btnNuevoProtocolo.addEventListener('click', () => showModal('modalNewProtocol'));
    }

    const btnNuevaPrueba = document.getElementById('btnNuevaPrueba');
    if (btnNuevaPrueba) {
        btnNuevaPrueba.addEventListener('click', () => showModal('modalNewTest'));
    }

    const btnNuevaCarpeta = document.getElementById('btnNuevaCarpeta');
    if (btnNuevaCarpeta) {
        btnNuevaCarpeta.addEventListener('click', () => showModal('modalNewGroup'));
    }

    const btnCargarSesion = document.getElementById('btnCargarSesion');
    if (btnCargarSesion) {
        btnCargarSesion.addEventListener('click', () => {
            document.getElementById('loadSessionInput').click();
        });
    }

    // CAPTURA
    const btnSubirImagen = document.getElementById('btnSubirImagen');
    if (btnSubirImagen) {
        btnSubirImagen.addEventListener('click', () => {
            document.getElementById('uploadImageInput').click();
        });
    }

    const btnSubirCarpeta = document.getElementById('btnSubirCarpeta');
    if (btnSubirCarpeta) {
        btnSubirCarpeta.addEventListener('click', () => {
            document.getElementById('uploadFolderInput').click();
        });
    }

    const btnInsertarTabla = document.getElementById('btnInsertarTabla');
    if (btnInsertarTabla) {
        btnInsertarTabla.addEventListener('click', () => showModal('modalAddTable'));
    }

    const btnEvidenciaVacia = document.getElementById('btnEvidenciaVacia');
    if (btnEvidenciaVacia) {
        btnEvidenciaVacia.addEventListener('click', (e) => createEmptyEvidence(e));
    }

    // GESTIÓN - REORDENAR
    const btnReordenarEvidencias = document.getElementById('btnReordenarEvidencias');
    if (btnReordenarEvidencias) {
        btnReordenarEvidencias.addEventListener('click', (e) => activarModoReordenar(e));
    }

    // EXPORTACIÓN
    const btnExportarPDF = document.getElementById('btnExportarPDF');
    if (btnExportarPDF) {
        btnExportarPDF.addEventListener('click', () => showModal('modalExportSummary'));
    }

    const btnConfirmExportPDF = document.getElementById('btnConfirmExportPDF');
    if (btnConfirmExportPDF) {
        btnConfirmExportPDF.addEventListener('click', async function () {
            const exportType = document.querySelector('input[name="exportType"]:checked');

            if (!exportType) {
                drpAlert('Seleccioná un tipo de exportación', 'Exportación', 'warning');
                return;
            }

            // Validar conclusión si es necesario
            const validation = validateConclusionBeforeExport();
            if (!validation.valid) return;

            const typeValue = exportType.value;

            // EVIDENCIA INDIVIDUAL
            if (typeValue === 'evidence') {
                if (!activeTestId) {
                    drpAlert('No hay ningun test activo', 'Sin prueba', 'warning');
                    return;
                }

                const selectedEvidence = document.querySelector('.evidence-item.selected');
                if (!selectedEvidence) {
                    drpAlert('Seleccioná una evidencia primero', 'Sin selección', 'warning');
                    return;
                }

                const step = parseInt(selectedEvidence.dataset.step);
                closeModal('modalExportSummary');

                // Llamar a la función de exportación de evidencia individual
                await exportEvidence(step, activeTestId);
            }

            // PRUEBA COMPLETA
            else if (typeValue === 'test') {
                // Obtener prueba seleccionada del dropdown
                const testSelector = document.getElementById('testSelector');
                const selectedTestId = testSelector?.value;

                if (!selectedTestId) {
                    drpAlert('Seleccioná una prueba para exportar', 'Exportación', 'warning');
                    return;
                }

                const selectedTest = tests.find(t => t.id === selectedTestId);
                if (!selectedTest) {
                    drpAlert('Prueba no encontrada', 'Error', 'error');
                    return;
                }

                closeModal('modalExportSummary');

                // Llamar a la función de exportación de test completo
                await exportTest(selectedTestId, validation.conclusion);
            }

            // CARPETA COMPLETA
            else if (typeValue === 'folder') {
                // Obtener carpeta seleccionada del dropdown
                const folderSelector = document.getElementById('folderSelector');
                const selectedFolderId = folderSelector?.value;

                if (!selectedFolderId) {
                    drpAlert('Seleccioná una carpeta para exportar', 'Exportación', 'warning');
                    return;
                }

                const selectedGroup = groups.find(g => g.id === selectedFolderId);
                if (!selectedGroup) {
                    drpAlert('Carpeta no encontrada', 'Error', 'error');
                    return;
                }

                closeModal('modalExportSummary');
                await exportFolder(selectedFolderId, validation.conclusion);
            }

            // PROYECTO COMPLETO
            else if (typeValue === 'project') {
                closeModal('modalExportSummary');
                await exportProject();
            }
        });
    }

    const btnExportarExcel = document.getElementById('btnExportarExcel');
    if (btnExportarExcel) {
        btnExportarExcel.addEventListener('click', (e) => exportToExcel(e));
    }

    const btnGuardarSesion = document.getElementById('btnGuardarSesion');
    if (btnGuardarSesion) {
        btnGuardarSesion.addEventListener('click', () => {
            if (saveToStorage()) {
                showNotification('Sesión guardada correctamente');
            }
        });
    }

    const btnExportarJSON = document.getElementById('btnExportarJSON');
    if (btnExportarJSON) {
        btnExportarJSON.addEventListener('click', (e) => exportSessionJSON(e));
    }

    const btnImportarJSON = document.getElementById('btnImportarJSON');
    if (btnImportarJSON) {
        btnImportarJSON.addEventListener('click', () => {
            document.getElementById('importJSONInput').click();
        });
    }

    // Fase C — Exportar AEX (modo suite)
    const btnExportarAex = document.getElementById('btnExportarAex');
    if (btnExportarAex) {
        btnExportarAex.addEventListener('click', (e) => exportarAex(e));
    }

    // Fase D — Actualizar Informe desde ejecución, sin pasar por Exportar AEX
    const btnActualizarInforme = document.getElementById('btnActualizarInforme');
    if (btnActualizarInforme) {
        btnActualizarInforme.addEventListener('click', () => actualizarInformeDesdeEjecucion());
    }

    // Fase B.2 — Cargar paquete documental completo (multi-file picker)
    const btnCargarPaquete = document.getElementById('btnCargarPaquete');
    if (btnCargarPaquete) {
        btnCargarPaquete.addEventListener('click', () => {
            document.getElementById('loadPackageInput').click();
        });
    }

    const btnClearPackage = document.getElementById('btnClearPackage');
    if (btnClearPackage) {
        btnClearPackage.addEventListener('click', async () => {
            if (packageDocs.length === 0) return;
            const ok = await drpConfirm(
                `Esto vaciará el paquete documental (${packageDocs.length} doc${packageDocs.length > 1 ? 's' : ''}). Los tests/evidencias del runtime NO se tocan.`,
                'Vaciar paquete?', 'warning'
            );
            if (!ok) return;
            clearPackage();
            renderPackagePanel();
            await saveToStorage();
            showNotification('Paquete documental vaciado');
        });
    }

    const btnLimpiarCache = document.getElementById('btnLimpiarCache');
    if (btnLimpiarCache) {
        btnLimpiarCache.addEventListener('click', (e) => clearCache(e));
    }

    // Botones de Audit Trail
    const btnViewAuditTrail = document.getElementById('btnViewAuditTrail');
    if (btnViewAuditTrail && typeof window.AuditTrail !== 'undefined') {
        btnViewAuditTrail.addEventListener('click', () => {
            window.AuditTrail.showAuditTrailViewer();
        });
    }

    const btnExportAuditJSON = document.getElementById('btnExportAuditJSON');
    if (btnExportAuditJSON && typeof window.AuditTrail !== 'undefined') {
        btnExportAuditJSON.addEventListener('click', async () => {
            const success = await window.AuditTrail.downloadAuditTrailJSON();
            if (success) {
                showNotification('Audit Trail JSON exportado correctamente', 'success');
            }
        });
    }

    const btnExportAuditPDF = document.getElementById('btnExportAuditPDF');
    if (btnExportAuditPDF && typeof window.AuditTrail !== 'undefined') {
        btnExportAuditPDF.addEventListener('click', async () => {
            const success = await window.AuditTrail.exportAuditTrailPDF();
            if (success) {
                showNotification('Audit Trail PDF exportado correctamente', 'success');
            }
        });
    }

    const btnVerifyAudit = document.getElementById('btnVerifyAudit');
    if (btnVerifyAudit && typeof window.AuditTrail !== 'undefined') {
        btnVerifyAudit.addEventListener('click', async () => {
            const result = await window.AuditTrail.verifyAuditTrailIntegrity();

            if (result.valid) {
                drpAlert(`${result.message}\n\nTotal de entradas: ${result.totalEntries}`, 'Integridad verificada', 'success');
            } else {
                drpAlert(`${result.message}\n\nTotal de entradas: ${result.totalEntries}\nEntradas comprometidas: ${result.tamperedEntries.length}`, 'Manipulación detectada', 'error');
                console.error('Entradas con problemas:', result.tamperedEntries);
            }
        });
    }

    const btnToggleSidebar = document.getElementById('btnToggleSidebar');
    if (btnToggleSidebar) {
        btnToggleSidebar.addEventListener('click', () => {
            document.querySelector('.left-panel').classList.toggle('collapsed');
        });
    }

    // FINALIZACIÓN
    const btnFinalizarPrueba = document.getElementById('btnFinalizarPrueba');
    if (btnFinalizarPrueba) {
        btnFinalizarPrueba.addEventListener('click', () => showModal('modalFinalizeTest'));
    }

    const btnFinalizarCarpeta = document.getElementById('btnFinalizarCarpeta');
    if (btnFinalizarCarpeta) {
        btnFinalizarCarpeta.addEventListener('click', () => {
            if (projectData.finalized) {
                showNotification('El proyecto ya está finalizado', 'error');
                return;
            }
            const test = tests.find(t => t.id === activeTestId);
            if (!test || !test.groupId) {
                showNotification('Selecciona una prueba de una carpeta', 'error');
                return;
            }
            const grp = groups.find(g => g.id === test.groupId);
            if (grp && grp.finalized) {
                showNotification(`La carpeta "${grp.name}" ya está finalizada`, 'error');
                return;
            }
            showModal('modalFinalizeFolder');
        });
    }

    const btnFinalizarProyecto = document.getElementById('btnFinalizarProyecto');
    if (btnFinalizarProyecto) {
        btnFinalizarProyecto.addEventListener('click', () => {
            if (projectData.finalized) {
                showNotification('El proyecto ya está finalizado', 'error');
                return;
            }
            showModal('modalFinalizeProject');
        });
    }

    // //     console.log('Event listeners de botones inicializados');
}

// Manejar cambio de tipo de exportación (mostrar/ocultar selectores)
const exportTypeRadios = document.querySelectorAll('input[name="exportType"]');
exportTypeRadios.forEach(radio => {
    radio.addEventListener('change', function () {
        const testSelectorContainer = document.getElementById('testSelectorContainer');
        const folderSelectorContainer = document.getElementById('folderSelectorContainer');

        if (this.value === 'test') {
            // Mostrar selector de pruebas
            if (testSelectorContainer) {
                testSelectorContainer.style.display = 'block';
                populateTestSelector();
            }
            if (folderSelectorContainer) {
                folderSelectorContainer.style.display = 'none';
            }
        } else if (this.value === 'folder') {
            // Mostrar selector de carpetas
            if (folderSelectorContainer) {
                folderSelectorContainer.style.display = 'block';
                populateFolderSelector();
            }
            if (testSelectorContainer) {
                testSelectorContainer.style.display = 'none';
            }
        } else {
            // Ocultar todos los selectores
            if (testSelectorContainer) {
                testSelectorContainer.style.display = 'none';
            }
            if (folderSelectorContainer) {
                folderSelectorContainer.style.display = 'none';
            }
        }
    });
});

/**
 * Inicializar listeners de modales
 */
function initModalListeners() {
    // Botones de cancelar (cerrar modales)
    const cancelButtons = document.querySelectorAll('.btn-cancel[data-close]');
    cancelButtons.forEach(btn => {
        const modalId = btn.dataset.close;
        btn.addEventListener('click', () => closeModal(modalId));
    });

    // Botones de confirmación
    const btnConfirmNewProtocol = document.getElementById('btnConfirmNewProtocol');
    if (btnConfirmNewProtocol) {
        btnConfirmNewProtocol.addEventListener('click', (e) => addProtocol(e));
    }

    const btnConfirmNewTest = document.getElementById('btnConfirmNewTest');
    if (btnConfirmNewTest) {
        btnConfirmNewTest.addEventListener('click', (e) => addTest(e));
    }

    const btnSaveEditedTest = document.getElementById('btnSaveEditedTest');
    if (btnSaveEditedTest) {
        btnSaveEditedTest.addEventListener('click', (e) => saveEditedTest(e));
    }

    const btnConfirmNewGroup = document.getElementById('btnConfirmNewGroup');
    if (btnConfirmNewGroup) {
        btnConfirmNewGroup.addEventListener('click', (e) => addGroup(e));
    }

    const btnConfirmEvidence = document.getElementById('btnConfirmEvidence');
    if (btnConfirmEvidence) {
        btnConfirmEvidence.addEventListener('click', (e) => confirmEvidence(e));
    }

    const btnSaveEditedEvidence = document.getElementById('btnSaveEditedEvidence');
    if (btnSaveEditedEvidence) {
        btnSaveEditedEvidence.addEventListener('click', (e) => saveEditedEvidence(e));
    }

    const btnConfirmAddTable = document.getElementById('btnConfirmAddTable');
    if (btnConfirmAddTable) {
        btnConfirmAddTable.addEventListener('click', (e) => addTable(e));
    }

    const btnConfirmImageEditor = document.getElementById('btnConfirmImageEditor');
    if (btnConfirmImageEditor) {
        btnConfirmImageEditor.addEventListener('click', (e) => confirmImageEditor(e));
    }

    const btnConfirmFinalizeTest = document.getElementById('btnConfirmFinalizeTest');
    if (btnConfirmFinalizeTest) {
        btnConfirmFinalizeTest.addEventListener('click', (e) => finalizeTest(e));
    }

    const btnConfirmFinalizeFolder = document.getElementById('btnConfirmFinalizeFolder');
    if (btnConfirmFinalizeFolder) {
        btnConfirmFinalizeFolder.addEventListener('click', (e) => finalizeFolder(e));
    }

    const btnConfirmFinalizeProject = document.getElementById('btnConfirmFinalizeProject');
    if (btnConfirmFinalizeProject) {
        btnConfirmFinalizeProject.addEventListener('click', (e) => finalizeProject(e));
    }

    // Editor de tabla avanzado
    const btnSaveTableChanges = document.getElementById('btnSaveTableChanges');
    if (btnSaveTableChanges) {
        btnSaveTableChanges.addEventListener('click', (e) => saveTableChanges(e));
    }

    // Toggle header en editor de tabla
    const editTableHasHeader = document.getElementById('editTableHasHeader');
    if (editTableHasHeader) {
        editTableHasHeader.addEventListener('change', function () {
            if (currentEditingTableData) {
                currentEditingTableData.hasHeader = this.checked;

                // Si se activa header y la primera fila está vacía, agregar nombres por defecto
                if (this.checked && currentEditingTableData.data[0]) {
                    const cols = currentEditingTableData.data[0].length;
                    for (let c = 0; c < cols; c++) {
                        if (!currentEditingTableData.data[0][c]) {
                            currentEditingTableData.data[0][c] = `Columna ${c + 1}`;
                        }
                    }
                }

                renderEditingTable();
            }
        });
    }

    // SELECCIÓN DE EVIDENCIAS PARA EXPORTACIÓN
    document.addEventListener('click', (e) => {
        if (e.target.closest('.evidence-item')) {
            const evidenceItem = e.target.closest('.evidence-item');

            // Remover selección previa
            document.querySelectorAll('.evidence-item').forEach(item => {
                item.classList.remove('selected');
            });

            // Agregar selección actual
            evidenceItem.classList.add('selected');

            // Guardar step en el elemento
            const img = evidenceItem.querySelector('.evidence-image');
            if (img) {
                evidenceItem.dataset.step = img.dataset.step;
            }
        }
    });

    // Enter para confirmar en modales
    document.getElementById('newTestName')?.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') addTest();
    });

    document.getElementById('newGroupName')?.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') addGroup();
    });

    document.getElementById('evidenceDescription')?.addEventListener('keypress', (e) => {
        if (e.key === 'Enter' && e.ctrlKey) confirmEvidence();
    });


    // Click fuera del modal para cerrar
    const modals = document.querySelectorAll('.modal');
    modals.forEach(modal => {
        modal.addEventListener('click', function (e) {
            if (e.target === this) {
                this.classList.remove('active');
            }
        });
    });

    // //     console.log('Event listeners de modales inicializados');
}

/**
 * Inicializar captura de Ctrl+V
 */
function initPasteListener() {
    document.addEventListener('paste', function (e) {
        if (!activeTestId) return;
        const items = e.clipboardData.items;
        for (let i = 0; i < items.length; i++) {
            if (items[i].type.indexOf('image') !== -1) {
                const blob = items[i].getAsFile();
                handlePaste(blob);
                e.preventDefault();
                break;
            }
        }
    });

    // F9 — capturar siguiente paso vacío desde el stream activo
    // (Ctrl+Shift+C no se usa porque Chrome lo intercepta para DevTools)
    // Espacio también captura con sesión activa si el foco no está en un campo/botón (ver capturaTeclaDecision)
    document.addEventListener('keydown', function(e) {
        capturaManejarTecla(e, false);
    });
}

/**
 * Inicializar drag & drop global
 */
function initDragDropGlobal() {
    const dropZone = document.getElementById('dropZone');

    // Mostrar overlay al arrastrar archivos
    document.addEventListener('dragenter', function (e) {
        if (e.dataTransfer.types.includes('Files') && activeTestId) {
            dropZone.classList.add('active');
        }
    });

    // Ocultar overlay al salir
    dropZone.addEventListener('dragleave', function (e) {
        if (e.target === this) {
            this.classList.remove('active');
        }
    });

    // Prevenir comportamiento por defecto
    dropZone.addEventListener('dragover', function (e) {
        e.preventDefault();
    });

    // Manejar drop
    dropZone.addEventListener('drop', function (e) {
        e.preventDefault();
        this.classList.remove('active');

        if (!activeTestId) {
            showNotification('Selecciona una prueba primero', 'error');
            return;
        }
        const _bloqueoDrop = _motivoBloqueoPrueba(tests.find(t => t.id === activeTestId));
        if (_bloqueoDrop) {
            showNotification(_bloqueoDrop, 'error');
            return;
        }

        const files = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith('image/'));

        if (files.length === 0) {
            showNotification('No se detectaron imágenes', 'error');
            return;
        }

        if (files.length === 1) {
            // Una sola imagen - procesamiento directo
            handleImageUpload(files[0]);
        } else {
            // Múltiples imágenes - modal de importación
            handleMultipleImages(files);
        }
    });

    // //     console.log('Drag & drop global inicializado');
}

window.drpBuildAexFromGestor = buildAexFromGestor;

/* ====================================================================
   MÓDULO 0: GESTIÓN DE PROTOCOLOS (NIVEL 1)
   ==================================================================== */

/**
 * Crear nuevo protocolo
 */
function addProtocol() {
    const protocolName = document.getElementById('newProtocolName').value.trim();
    const protocolCode = document.getElementById('newProtocolCode').value.trim();
    const protocolType = document.getElementById('newProtocolType').value;

    if (!protocolName) {
        showNotification('Ingresa un nombre para el protocolo', 'error');
        return;
    }

    if (!protocolCode) {
        showNotification('Ingresa un código para el protocolo', 'error');
        return;
    }

    if (!isNameUnique(protocolName, protocols)) {
        showNotification('Ya existe un protocolo con ese nombre', 'warning');
    }

    const newProtocol = {
        id: 'protocol_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9),
        name: protocolName,
        code: protocolCode,
        type: protocolType,
        collapsed: false,
        finalized: false,
        conclusion: '',
        resultado: ''
    };

    protocols.push(newProtocol);
    renderTests();
    closeModal('modalNewProtocol');

    // Seleccionar automáticamente el nuevo protocolo
    activeProtocolId = newProtocol.id;

    showNotification('Protocolo creado: ' + protocolName);
    saveToStorage();
}

/**
 * Eliminar protocolo
 */
async function deleteProtocol(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;

    const groupsInProtocol = groups.filter(g => g.protocolId === protocolId);

    // Verificar si algún grupo tiene pruebas
    const groupsWithTests = groupsInProtocol.filter(g => tests.some(t => t.groupId === g.id));
    if (groupsWithTests.length > 0) {
        const total = groupsWithTests.reduce((n, g) => n + tests.filter(t => t.groupId === g.id).length, 0);
        showNotification(`No se puede eliminar: hay ${total} prueba(s) cargada(s). Eliminá las pruebas primero.`, 'error');
        return;
    }

    const msg = groupsInProtocol.length > 0
        ? `Se eliminará el protocolo "${escUsuario(protocol.name)}" y sus ${groupsInProtocol.length} carpeta(s) vacía(s).`
        : `Se eliminará el protocolo "${escUsuario(protocol.name)}".`;
    if (!await drpConfirm(msg, 'Eliminar protocolo?', 'danger')) return;

    // Cascade: eliminar grupos vacíos del protocolo
    if (groupsInProtocol.length > 0) {
        const groupIds = new Set(groupsInProtocol.map(g => g.id));
        groups = groups.filter(g => !groupIds.has(g.id));
    }

    protocols = protocols.filter(p => p.id !== protocolId);

    if (activeProtocolId === protocolId) {
        activeProtocolId = null;
    }

    renderTests();
    showNotification('Protocolo eliminado');
    saveToStorage();
}

/**
 * Editar nombre de protocolo
 */
function editProtocolName(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;

    const newName = prompt('Nuevo nombre del protocolo:', protocol.name);

    if (newName && newName.trim() !== '') {
        protocol.name = newName.trim();
        renderTests();
        showNotification('Nombre actualizado');
        saveToStorage();
    }
}

/**
 * Editar código de protocolo
 */
function editProtocolCode(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;

    const newCode = prompt('Nuevo código del protocolo:', protocol.code);
    if (newCode && newCode.trim() !== '') {
        protocol.code = newCode.trim();
        renderTests();
        showNotification('Código actualizado');
        saveToStorage();
    }
}

/**
 * Editar tipo de protocolo (IQ/OQ/PQ)
 */
function editProtocolType(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;

    let html = `<div style="padding: 20px;">
        <h3 style="margin-bottom: 15px;">Cambiar tipo de "${escUsuario(protocol.name)}"</h3>
        <p style="margin-bottom: 15px; color: var(--vsc-gris); font-size: 12px;">Tipo actual: <strong>${escUsuario(protocol.type)}</strong></p>
        <div style="display: flex; flex-direction: column; gap: 8px;">`;

    ['IQ', 'OQ', 'PQ'].forEach(type => {
        const isActive = protocol.type === type ? 'background: rgba(194,224,59,0.2); border-color: var(--vsc-verde); font-weight: 700;' : '';
        html += `<button onclick="confirmProtocolType('${escapeJsAttr(protocolId)}', '${type}')" style="padding: 12px; border: 1px solid var(--vsc-gris); background: white; border-radius: 6px; cursor: pointer; font-size: 13px; ${isActive}">${type} - ${type === 'IQ' ? 'Calificación de Instalación' : type === 'OQ' ? 'Calificación Operacional' : 'Calificación de Desempeño'}</button>`;
    });

    html += `</div></div>`;

    const modal = document.createElement('div');
    modal.className = 'modal active';
    modal.id = 'customModal';
    modal.innerHTML = `<div class="modal-content">${html}</div>`;
    modal.onclick = (e) => { if (e.target === modal) closeCustomModal(); };
    document.body.appendChild(modal);
}

function confirmProtocolType(protocolId, newType) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;
    protocol.type = newType;
    closeCustomModal();
    renderTests();
    showNotification(`Tipo cambiado a ${newType}`);
    saveToStorage();
}

/**
 * Duplicar prueba completa con todas sus evidencias
 */
async function duplicateTest(testId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    const newId = 'test_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);

    // Clonar evidencias (sin imagen en memoria, se copia desde IndexedDB)
    const clonedEvidences = [];
    for (let i = 0; i < test.evidences.length; i++) {
        const ev = test.evidences[i];
        // uid SIEMPRE nuevo acá -- es una evidencia físicamente distinta, nunca puede
        // heredar la identidad de almacenamiento del original (ver nota junto a
        // evidenceImageKey). El `uid:` explícito después del spread gana por orden de
        // propiedades, no importa qué traiga `...ev`.
        const cloned = {
            ...ev,
            step: i + 1,
            timestamp: new Date().toISOString(),
            uid: _generateEvidenceUid(),
        };

        // Copiar imagen si existe -- loadEvidenceImage ya resuelve sola la clave vieja/nueva
        // del ORIGINAL (y de paso lo auto-repara si todavía estaba en el esquema viejo).
        if (ev.hasImage || ev.image) {
            try {
                const imageData = await loadEvidenceImage(test, ev);
                if (imageData) {
                    await saveImageToDB(`${newId}_evidence_${cloned.uid}`, imageData);
                    cloned.hasImage = true;
                }
            } catch (e) {
                // Si falla la copia de imagen, continuar sin ella
            }
        }
        clonedEvidences.push(cloned);
    }

    const newTest = {
        id: newId,
        name: test.name + ' (copia)',
        groupId: test.groupId,
        evidences: clonedEvidences,
        finalized: false,
        conclusion: '',
        resultado: ''
    };

    tests.push(newTest);
    renderTests();
    selectTest(newId);
    saveToStorage();
    showNotification(`Prueba duplicada: ${newTest.name} (${clonedEvidences.length} evidencias)`);
}

/**
 * Mover evidencia a otra prueba
 */
function showMoveEvidenceModal(evidenceIndex) {
    const sourceTest = tests.find(t => t.id === activeTestId);
    if (!sourceTest) return;

    const evidence = sourceTest.evidences[evidenceIndex];
    if (!evidence) return;

    const availableTests = tests.filter(t => t.id !== activeTestId && !t.finalized);

    if (availableTests.length === 0) {
        showNotification('No hay otras pruebas disponibles (no finalizadas)', 'error');
        return;
    }

    let html = `<div style="padding: 20px;">
        <h3 style="margin-bottom: 10px;">Mover evidencia #${escUsuario(String(evidence.step).padStart(3, '0'))}</h3>
        <p style="margin-bottom: 15px; color: var(--vsc-gris); font-size: 12px;">Desde: <strong>${escUsuario(sourceTest.name)}</strong></p>
        <p style="margin-bottom: 15px; font-size: 12px;">Selecciona la prueba destino:</p>
        <div style="display: flex; flex-direction: column; gap: 8px; max-height: 300px; overflow-y: auto;">`;

    availableTests.forEach(t => {
        const folder = groups.find(g => g.id === t.groupId);
        const folderName = folder ? folder.name + ' / ' : '';
        html += `<button onclick="moveEvidenceToTest(${numSeguro(evidenceIndex)}, '${escapeJsAttr(t.id)}'); closeCustomModal();" style="padding: 10px 12px; border: 1px solid var(--vsc-gris); background: white; border-radius: 6px; cursor: pointer; text-align: left; font-size: 12px;">
            <span style="color: var(--vsc-gris); font-size: 11px;">${escUsuario(folderName)}</span>${escUsuario(t.name)}
            <span style="color: var(--vsc-gris); font-size: 11px;"> (${t.evidences.filter(e => !e.isEmpty).length} ev.)</span>
        </button>`;
    });

    html += `</div></div>`;

    const modal = document.createElement('div');
    modal.className = 'modal active';
    modal.id = 'customModal';
    modal.innerHTML = `<div class="modal-content">${html}</div>`;
    modal.onclick = (e) => { if (e.target === modal) closeCustomModal(); };
    document.body.appendChild(modal);
}

async function moveEvidenceToTest(evidenceIndex, targetTestId) {
    const sourceTest = tests.find(t => t.id === activeTestId);
    const targetTest = tests.find(t => t.id === targetTestId);
    if (!sourceTest || !targetTest) return;

    const evidence = sourceTest.evidences[evidenceIndex];
    if (!evidence) return;

    // El origen se renumera más abajo tras sacar esta evidencia -- reparar primero
    // cualquier evidencia de sourceTest sin uid (ver nota junto a
    // ensureTestEvidenceUidsMigrated).
    await ensureTestEvidenceUidsMigrated(sourceTest);

    // Mover imagen -- el uid de la evidencia no cambia (misma evidencia), pero la clave de
    // storage incluye el test.id, así que cambiar de test SÍ cambia la clave física (mismo
    // motivo por el que esto ya necesitaba migración antes, ahora por test.id en vez de
    // por step -- el step puede quedar igual o no, ya no importa para la imagen).
    if (evidence.hasImage || evidence.image) {
        try {
            const oldImageId = evidenceImageKey(sourceTest, evidence);
            const imageData = await loadEvidenceImage(sourceTest, evidence);
            if (imageData) {
                const newImageId = `${targetTest.id}_evidence_${evidence.uid}`;
                await saveImageToDB(newImageId, imageData);
                await deleteImageFromDB(oldImageId);
            }
        } catch (e) { /* continuar */ }
    }

    // Agregar al destino con step correcto
    evidence.step = targetTest.evidences.length + 1;
    targetTest.evidences.push(evidence);

    // Remover del origen y renumerar
    sourceTest.evidences.splice(evidenceIndex, 1);
    sourceTest.evidences.forEach((e, i) => e.step = i + 1);

    renderWorkArea();
    renderTests();
    saveToStorage();
    showNotification(`Evidencia movida a "${targetTest.name}"`);
}

/**
 * Toggle collapse/expand de protocolo
 */
function toggleProtocol(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) return;

    protocol.collapsed = !protocol.collapsed;
    renderTests();
}

/**
 * Seleccionar protocolo activo
 */
function selectProtocol(protocolId) {
    activeProtocolId = protocolId;
    showNotification('Protocolo activo: ' + protocols.find(p => p.id === protocolId)?.name);
}

/* ====================================================================
   MÓDULO 1: GESTIÓN DE PRUEBAS
   ==================================================================== */

/**
 * Crear nueva prueba
 */
// FUNCIÓN 1: addTest (línea ~1358)
// Reemplazar la función completa addTest con esta versión con logs
async function addTest() {
    const testName = document.getElementById('newTestName').value.trim();
    const groupId = document.getElementById('testGroup').value;
    // tcId opcional — si se completa, todas las evidencias de este test heredan testCaseRef = tcId
    const tcId = (document.getElementById('newTestTcId')?.value || '').trim();

    if (!testName) {
        showNotification('Ingresa un nombre para la prueba', 'error');
        return;
    }

    if (!isNameUnique(testName, tests)) {
        showNotification('Ya existe una prueba con ese nombre', 'warning');
    }

    const newTest = {
        id: 'test_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9),
        name: testName,
        tcId: tcId,                  // ← TC formal asociado (PIQ/POQ). Vacío si no aplica.
        groupId: groupId || null,
        evidences: [],
        finalized: false,
        conclusion: '',
        resultado: ''
    };

    // Memorizar tcId para autocompletado en futuros tests
    if (tcId) addRecentTestDataValue('tcIds', tcId);

    // //     console.log('Nuevo test:', newTest);
    // //     console.log('Tests en grupo antes:', tests.filter(t => t.groupId === groupId).length);

    tests.push(newTest);

    // //     console.log('Tests en grupo después:', tests.filter(t => t.groupId === groupId).length);

    renderTests();
    closeModal('modalNewTest');

    // Seleccionar automáticamente el nuevo test
    selectTest(newTest.id);

    showNotification('Prueba creada: ' + testName);
    saveToStorage();
}


/**
 * Eliminar prueba
 */
async function deleteTest(testId) {
    const test = tests.find(t => t.id === testId);

    if (!test) return;

    const evidenceCount = test.evidences.length;
    const confirmMsg = evidenceCount > 0
        ? `Se eliminara "${escUsuario(test.name)}" con ${evidenceCount} evidencia(s).`
        : `Se eliminara "${escUsuario(test.name)}".`;

    if (!await drpConfirm(confirmMsg, 'Eliminar prueba?', 'danger')) return;

    // Eliminar del array
    tests = tests.filter(t => t.id !== testId);

    // Si era el test activo, limpiar
    if (activeTestId === testId) {
        activeTestId = null;
        renderWorkArea();
    }

    renderTests();
    showNotification('Prueba eliminada');
    saveToStorage();
}

/**
 * Seleccionar prueba activa
 */
function selectTest(testId) {
    activeTestId = testId;
    renderTests(); // Re-renderizar para mostrar activo
    renderWorkArea();
    saveToStorage({ sinEjecucion: true });

    // 2026-10-08: reparar en segundo plano las evidencias de este test que todavía no
    // tengan uid (datos de antes del fix) -- sin bloquear la apertura. Si algo cambió
    // (imágenes migradas), re-renderizar para que se vea la foto correcta sin recargar.
    const test = tests.find(t => t.id === testId);
    if (test) {
        ensureTestEvidenceUidsMigrated(test).then(() => {
            if (activeTestId === testId) renderWorkArea();
        }).catch(() => {});
    }
}

/**
 * Editar nombre de prueba
 */
function editTestName(testId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    // Pre-poblar el modal con valores actuales
    const nameInput = document.getElementById('editTestName');
    const tcIdInput = document.getElementById('editTestTcId');
    if (nameInput) nameInput.value = test.name || '';
    if (tcIdInput) tcIdInput.value = test.tcId || '';

    // Recordar qué test estamos editando
    window.editingTestId = testId;

    if (typeof refreshTestDataDatalists === 'function') refreshTestDataDatalists();
    showModal('modalEditTest');
}

function saveEditedTest() {
    const testId = window.editingTestId;
    if (!testId) { closeModal('modalEditTest'); return; }
    const test = tests.find(t => t.id === testId);
    if (!test) { closeModal('modalEditTest'); return; }

    const newName = (document.getElementById('editTestName')?.value || '').trim();
    const newTcId = (document.getElementById('editTestTcId')?.value || '').trim();

    if (!newName) {
        showNotification('El nombre no puede estar vacío', 'error');
        return;
    }

    const tcIdChanged = newTcId !== (test.tcId || '');
    test.name = newName;
    test.tcId = newTcId;

    // Si el TC cambió, sincronizar testCaseRef en evidencias del test que NO tengan
    // un valor distinto previamente cargado (backwards-compat con flujo viejo).
    if (tcIdChanged && newTcId) {
        (test.evidences || []).forEach(ev => {
            if (!ev.testCaseRef) ev.testCaseRef = newTcId;
        });
    }

    if (newTcId) addRecentTestDataValue('tcIds', newTcId);

    closeModal('modalEditTest');
    renderTests();
    if (activeTestId === testId) renderWorkArea();
    showNotification('Prueba actualizada');
    saveToStorage();
    window.editingTestId = null;
}

/**
 * Mover prueba a otra carpeta
 */
function moveTestToGroup(testId, newGroupId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    test.groupId = newGroupId || null;
    renderTests();
    showNotification('Prueba movida');
    saveToStorage();
}

/* ====================================================================
   MÓDULO 2: GESTIÓN DE CARPETAS
   ==================================================================== */

/**
 * Crear nueva carpeta/grupo
 */
function addGroup() {
    const groupName = document.getElementById('newGroupName').value.trim();

    if (!groupName) {
        showNotification('Ingresa un nombre para la carpeta', 'error');
        return;
    }

    if (!isNameUnique(groupName, groups)) {
        showNotification('Ya existe una carpeta con ese nombre', 'warning');
    }

    // CRÍTICO: Vincular al protocolo activo
    if (!activeProtocolId) {
        showNotification('Selecciona un protocolo primero', 'error');
        return;
    }

    const newGroup = {
        id: 'group_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9),
        name: groupName,
        protocolId: activeProtocolId,  // ← VINCULACIÓN AL PROTOCOLO
        collapsed: false
    };

    groups.push(newGroup);
    renderTests();
    closeModal('modalNewGroup');

    // Actualizar select de grupos en modal de nueva prueba
    updateGroupSelects();

    const protocol = protocols.find(p => p.id === activeProtocolId);
    showNotification(`Carpeta creada en ${protocol.code}: ${groupName}`);
    saveToStorage();
}

/**
 * Eliminar carpeta/grupo
 */
async function deleteGroup(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    // Validar que no tenga tests asignados
    const testsInGroup = tests.filter(t => t.groupId === groupId);

    if (testsInGroup.length > 0) {
        showNotification(`No se puede eliminar: tiene ${testsInGroup.length} prueba(s) asignada(s)`, 'error');
        return;
    }

    if (!await drpConfirm(`Se eliminara la carpeta "${escUsuario(group.name)}".`, 'Eliminar carpeta?', 'danger')) return;

    groups = groups.filter(g => g.id !== groupId);
    renderTests();
    updateGroupSelects();
    showNotification('Carpeta eliminada');
    saveToStorage();
}

/**
 * Editar nombre de carpeta
 */
function editGroupName(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    const newName = prompt('Nuevo nombre de la carpeta:', group.name);

    if (newName && newName.trim() !== '') {
        group.name = newName.trim();
        renderTests();
        updateGroupSelects();
        showNotification('Nombre actualizado');
        saveToStorage();
    }
}

/**
 * Mover carpeta a otro protocolo
 */
function moveFolderToProtocol(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    if (protocols.length === 0) {
        showNotification('No hay protocolos disponibles', 'error');
        return;
    }

    let options = 'Selecciona protocolo:\n';
    options += '0. Sin protocolo (raíz)\n';
    protocols.forEach((p, idx) => {
        options += `${idx + 1}. ${p.name}\n`;
    });

    const choice = prompt(options + '\nNúmero:');
    if (choice === null) return;

    const index = parseInt(choice);

    if (index === 0) {
        group.protocolId = null;
        showNotification(`Carpeta movida a raíz`);
    } else if (index > 0 && index <= protocols.length) {
        const targetProtocol = protocols[index - 1];
        group.protocolId = targetProtocol.id;
        showNotification(`Carpeta movida a "${targetProtocol.name}"`);
    } else {
        showNotification('Opción inválida', 'error');
        return;
    }

    renderTests();
    saveToStorage();
}

/**
 * Toggle collapse/expand de carpeta
 */
function toggleGroup(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group) return;

    group.collapsed = !group.collapsed;
    renderTests();
}

/**
 * Actualizar selects de grupos en modales
 */
function updateGroupSelects() {
    const select = document.getElementById('testGroup');
    if (!select) return;

    // Limpiar opciones actuales (excepto la primera "Sin carpeta")
    select.innerHTML = '<option value="">Sin carpeta</option>';

    // Agregar grupos
    groups.forEach(group => {
        const option = document.createElement('option');
        option.value = group.id;
        option.textContent = group.name;
        select.appendChild(option);
    });
}

/* ====================================================================
   RENDERIZADO
   ==================================================================== */

/**
 * Renderizar lista de tests en sidebar
 */
function renderTests() {
    const container = document.getElementById('testsList');
    if (!container) {
    // //         console.error('ERROR: No se encontró contenedor #testsList');
        return;
    }

    // //     console.log('=== RENDERIZANDO TESTS ===');
    // //     console.log('Total protocols:', protocols.length);
    // //     console.log('Total tests:', tests.length);
    // //     console.log('Total groups:', groups.length);

    container.innerHTML = '';

    // JERARQUÍA COMPLETA: PROTOCOLOS → CARPETAS → PRUEBAS

    // Obtener query de búsqueda (necesaria para filtrar también las pruebas sueltas)
    const searchQuery = getSidebarSearchQuery();

    // Pruebas sueltas — sin carpeta o cuya carpeta ya no existe. Se renderizan
    // al tope del sidebar para que el usuario nunca pierda de vista una prueba
    // recién creada con "Sin carpeta". Sin esta sección, los tests huérfanos
    // quedan invisibles en el árbol protocolo→carpeta→prueba.
    const orphanTests = tests.filter(t => !t.groupId || !groups.find(g => g.id === t.groupId));
    let orphanRendered = false;
    if (orphanTests.length > 0) {
        const orphanSection = createOrphanTestsSection(orphanTests, searchQuery);
        if (orphanSection) {
            container.appendChild(orphanSection);
            orphanRendered = true;
        }
    }

    if (protocols.length === 0) {
        // Sin protocolos: aviso al final (no reemplaza las pruebas sueltas si las hay)
        const msg = document.createElement('p');
        msg.className = 'ej-arbol-vacio';
        msg.innerHTML = 'No hay protocolos creados<br><strong>Crea un Protocolo (IQ/OQ/PQ) primero</strong>';
        container.appendChild(msg);
        // Stats al cierre
        const statProtocols = document.getElementById('statProtocols');
        const statTests = document.getElementById('statTests');
        const statEvidences = document.getElementById('statEvidences');
        if (statProtocols) statProtocols.textContent = protocols.length + ' Protocolos';
        if (statTests) statTests.textContent = tests.length + ' Pruebas';
        if (statEvidences) statEvidences.textContent = tests.reduce((sum, t) => sum + t.evidences.filter(e => !e.isEmpty).length, 0) + ' Evidencias';
        return;
    }

    // Renderizar cada PROTOCOLO (filtrado por búsqueda)
    let hasVisibleContent = orphanRendered;
    protocols.forEach(protocol => {
        // Si hay búsqueda, verificar si el protocolo o algún hijo coincide
        if (searchQuery) {
            const protocolMatches = matchesSearch(protocol.name, searchQuery) || matchesSearch(protocol.code, searchQuery);
            const groupsInP = groups.filter(g => g.protocolId === protocol.id);
            const hasMatchingGroup = groupsInP.some(g => matchesSearch(g.name, searchQuery));
            const hasMatchingTest = tests.some(t => {
                const inProtocol = groupsInP.some(g => g.id === t.groupId);
                return inProtocol && matchesTestFilter(t, searchQuery);
            });

            if (!protocolMatches && !hasMatchingGroup && !hasMatchingTest) return;
        }

        const protocolElement = createProtocolElement(protocol, searchQuery);
        container.appendChild(protocolElement);
        hasVisibleContent = true;
    });

    if (searchQuery && !hasVisibleContent) {
        container.innerHTML = `<p class="ej-arbol-vacio">Sin resultados para "<strong>${escapeHtml(searchQuery)}</strong>"</p>`;
    }

    // Actualizar stats
    const statProtocols = document.getElementById('statProtocols');
    const statTests = document.getElementById('statTests');
    const statEvidences = document.getElementById('statEvidences');
    if (statProtocols) statProtocols.textContent = protocols.length + ' Protocolos';
    if (statTests) statTests.textContent = tests.length + ' Pruebas';
    if (statEvidences) statEvidences.textContent = tests.reduce((sum, t) => sum + t.evidences.filter(e => !e.isEmpty).length, 0) + ' Evidencias';
}

/**
 * Sección "Pruebas sueltas" — tests sin carpeta o con carpeta inexistente.
 * Se renderiza como un nodo nivel-1 al tope del sidebar, con look ámbar para
 * distinguirla de los protocolos azules. Usa createTestElement para que los
 * tests adentro funcionen igual (click → selectTest, menú contextual, etc.).
 */
function createOrphanTestsSection(orphanTests, searchQuery) {
    let filtered = orphanTests;
    if (searchQuery) {
        filtered = filtered.filter(t => matchesTestFilter(t, searchQuery));
        if (filtered.length === 0) return null;
    }

    const wrapper = document.createElement('div');
    wrapper.className = 'protocol-item';

    const header = document.createElement('div');
    header.className = 'protocol-header';
    header.classList.add('ej-sueltas');
    header.innerHTML = `
        <span class="protocol-icon">📋</span>
        <span class="protocol-type">[SUELTAS]</span>
        <span class="protocol-name">Pruebas sueltas</span>
        <span class="protocol-code">${filtered.length}</span>
    `;
    wrapper.appendChild(header);

    const content = document.createElement('div');
    content.className = 'protocol-content';
    filtered.forEach(test => content.appendChild(createTestElement(test)));
    wrapper.appendChild(content);

    return wrapper;
}

/**
 * Crear elemento HTML de PROTOCOLO (Nivel 1)
 */
function createProtocolElement(protocol, searchQuery) {
    const protocolDiv = document.createElement('div');
    protocolDiv.className = 'protocol-item';

    // Header del protocolo
    const header = document.createElement('div');
    header.className = 'protocol-header' + (protocol.id === activeProtocolId ? ' active' : '') + (protocol.finalized ? ' finalized' : '');

    const icon = (protocol.collapsed && !searchQuery) ? '▶' : '▼';
    // Sin tipo o sin codigo (protocolos importados o antiguos) no se muestra el chip vacio ni "[undefined]".
    const typeChip = protocol.type ? `<span class="protocol-type">${escapeHtml(`[${protocol.type}]`)}</span>` : '';
    const codeChip = protocol.code ? `<span class="protocol-code">${escapeHtml(protocol.code)}</span>` : '';
    const finalizedBadge = protocol.finalized
        ? `<span class="protocol-finalized-badge" title="Protocolo finalizado el ${protocol.finalizedDate ? new Date(protocol.finalizedDate).toLocaleDateString('es-AR') : ''}">FINALIZADO</span>`
        : '';

    header.innerHTML = `
        <span class="protocol-icon" onclick="toggleProtocol('${escapeJsAttr(protocol.id)}')">${icon}</span>
        ${typeChip}
        <span class="protocol-name" onclick="selectProtocol('${escapeJsAttr(protocol.id)}')">${escapeHtml(protocol.name)}</span>
        ${codeChip}
        ${finalizedBadge}
        <button class="test-menu-btn" onclick="showProtocolContextMenu(event, '${escapeJsAttr(protocol.id)}')">⋮</button>
    `;

    protocolDiv.appendChild(header);

    // Contenido del protocolo (carpetas + pruebas) — expandir si hay búsqueda
    if (!protocol.collapsed || searchQuery) {
        const content = document.createElement('div');
        content.className = 'protocol-content';

        // Filtrar carpetas de este protocolo
        let groupsInProtocol = groups.filter(g => g.protocolId === protocol.id);

        // Filtrar por búsqueda
        if (searchQuery) {
            groupsInProtocol = groupsInProtocol.filter(g => {
                if (matchesSearch(g.name, searchQuery)) return true;
                return tests.some(t => t.groupId === g.id && matchesTestFilter(t, searchQuery));
            });
        }

        if (groupsInProtocol.length === 0 && !searchQuery) {
            content.innerHTML = `
                <p class="ej-arbol-vacio">
                    Sin carpetas - Crea una carpeta para empezar
                </p>
            `;
        } else {
            // Renderizar cada carpeta dentro del protocolo
            groupsInProtocol.forEach(group => {
                content.appendChild(createGroupElement(group, searchQuery));
            });
        }

        protocolDiv.appendChild(content);
    }

    return protocolDiv;
}

/**
 * Crear elemento HTML de carpeta
 */
// FUNCIÓN 2: createGroupElement (línea ~1711)
// Reemplazar la función completa createGroupElement con esta versión con logs
function createGroupElement(group, searchQuery) {
    const groupDiv = document.createElement('div');
    groupDiv.className = 'group-item';

    // Header de carpeta — siempre mostrar menú contextual (incluso finalizadas, para reabrir)
    const header = document.createElement('div');
    header.className = 'group-header' + (group.finalized ? ' finalized' : '');
    const folderFinTag = group.finalized ? ' <span class="ej-fin-tag">[FINALIZADA]</span>' : '';
    header.innerHTML = `
        <span>${(group.collapsed && !searchQuery) ? '▶' : '▼'}</span>
        <span>${escapeHtml(group.name)}${folderFinTag}</span>
        <button class="test-menu-btn" onclick="showGroupContextMenu(event, '${escapeJsAttr(group.id)}')">⋮</button>
    `;

    header.addEventListener('click', (e) => {
        if (e.target.classList.contains('test-menu-btn')) return;
        toggleGroup(group.id);
    });

    groupDiv.appendChild(header);

    // Contenido (tests de la carpeta) — expandir si hay búsqueda
    if (!group.collapsed || searchQuery) {
        const content = document.createElement('div');
        content.className = 'group-content';

        let testsInGroup = tests.filter(t => t.groupId === group.id);

        // Filtrar por búsqueda (soporta IDs: URS-NNN, RA-NNN, COMP-NN, TC-NNN)
        if (searchQuery) {
            testsInGroup = testsInGroup.filter(t => matchesTestFilter(t, searchQuery));
        }

        if (testsInGroup.length === 0 && !searchQuery) {
            content.innerHTML = '<p class="ej-arbol-vacio">Sin pruebas</p>';
        } else {
            testsInGroup.forEach(test => {
                content.appendChild(createTestElement(test));
            });
        }

        groupDiv.appendChild(content);
    }

    return groupDiv;
}

/**
 * Crear elemento HTML de test
 */
function createTestElement(test) {
    const testDiv = document.createElement('div');
    testDiv.className = 'test-item' + (test.id === activeTestId ? ' active' : '');

    const evidenceCount = test.evidences.filter(e => !e.isEmpty).length;
    const finalized = test.finalized ? ' [FINALIZADO]' : '';
    // Si el test tiene un TC formal asociado, mostrarlo como prefijo en azul.
    const tcBadge = test.tcId
        ? `<span class="test-item-tcid">[${escapeHtml(test.tcId)}]</span> `
        : '';

    testDiv.innerHTML = `
        <div class="test-item-header">
            <span class="test-item-icon" aria-hidden="true"></span>
            <span>${tcBadge}${escapeHtml(test.name)}${finalized}</span>
            <span class="test-item-count">${evidenceCount}</span>
        </div>
        <button class="test-menu-btn" onclick="showTestContextMenu(event, '${escapeJsAttr(test.id)}')">⋮</button>
    `;

    // Click para seleccionar
    testDiv.addEventListener('click', (e) => {
        if (e.target.classList.contains('test-menu-btn')) return;
        selectTest(test.id);
    });

    return testDiv;
}

/**
 * Mostrar menú contextual de test
 */
function showTestContextMenu(event, testId) {
    event.stopPropagation();

    // Eliminar menús existentes
    const existingMenu = document.querySelector('.context-menu');
    if (existingMenu) existingMenu.remove();

    // Crear menú
    const menu = document.createElement('div');
    menu.className = 'context-menu active';

    const test = tests.find(t => t.id === testId);
    const parentGrp = test ? groups.find(g => g.id === test.groupId) : null;
    const parentProto = getProtocolOfGroup(parentGrp);
    const protoLocked = !!(parentProto && parentProto.finalized);
    const isLocked = projectData.finalized || protoLocked || (parentGrp && parentGrp.finalized);
    let items = '';

    if (isLocked) {
        const reason = projectData.finalized ? 'proyecto' : protoLocked ? 'protocolo' : 'carpeta';
        items = `<button disabled>Bloqueado (${reason} finalizado)</button>`;
    } else if (test && test.finalized) {
        items = `
            <button onclick="duplicateTest('${escapeJsAttr(testId)}')">Duplicar prueba</button>
            <button onclick="moveTestUp('${escapeJsAttr(testId)}')">Subir</button>
            <button onclick="moveTestDown('${escapeJsAttr(testId)}')">Bajar</button>
        `;
    } else {
        items = `
            <button onclick="editTestName('${escapeJsAttr(testId)}')">Editar (nombre + TC)</button>
            <button onclick="showMoveTestModal('${escapeJsAttr(testId)}')">Mover a carpeta</button>
            <button onclick="duplicateTest('${escapeJsAttr(testId)}')">Duplicar prueba</button>
            <button onclick="moveTestUp('${escapeJsAttr(testId)}')">Subir</button>
            <button onclick="moveTestDown('${escapeJsAttr(testId)}')">Bajar</button>
            <button onclick="deleteTest('${escapeJsAttr(testId)}')" style="color:var(--vsc-rojo);">Eliminar</button>
        `;
    }

    menu.innerHTML = items;

    // Posicionar
    menu.style.position = 'absolute';
    menu.style.left = event.pageX + 'px';
    menu.style.top = event.pageY + 'px';

    document.body.appendChild(menu);

    // Cerrar al hacer click fuera
    setTimeout(() => {
        document.addEventListener('click', function closeMenu() {
            menu.remove();
            document.removeEventListener('click', closeMenu);
        });
    }, 100);
}

/**
 * Mostrar menú contextual de carpeta
 */
/**
 * Mostrar menú contextual de protocolo
 */
function showProtocolContextMenu(event, protocolId) {
    event.stopPropagation();

    // Eliminar menús existentes
    const existingMenu = document.querySelector('.context-menu');
    if (existingMenu) existingMenu.remove();

    // Crear menú
    const menu = document.createElement('div');
    menu.className = 'context-menu active';

    const proto = protocols.find(p => p.id === protocolId);
    const isFinalized = !!(proto && proto.finalized);
    const projectLocked = _proyectoCerradoConocido();

    let items = '';

    // Opciones de edición — bloqueadas si el protocolo o el proyecto está finalizado
    if (!isFinalized && !projectLocked) {
        items += `<button onclick="editProtocolName('${escapeJsAttr(protocolId)}')">Renombrar</button>`;
        items += `<button onclick="editProtocolCode('${escapeJsAttr(protocolId)}')">Editar código</button>`;
        items += `<button onclick="editProtocolType('${escapeJsAttr(protocolId)}')">Cambiar tipo</button>`;
        items += `<hr class="ctx-sep">`;
    }

    // Acciones de ciclo de vida del protocolo
    if (!isFinalized && !projectLocked) {
        items += `<button onclick="finalizeProtocol('${escapeJsAttr(protocolId)}')" style="color:#1E7E34;font-weight:600;">Finalizar protocolo</button>`;
    } else if (isFinalized && !projectLocked) {
        items += `<button onclick="reopenProtocol('${escapeJsAttr(protocolId)}')" style="color:#B85F0F;">Reabrir protocolo</button>`;
    } else if (projectLocked) {
        items += `<button disabled style="color:var(--vsc-gris);">Proyecto finalizado — sin acciones</button>`;
    }

    // Eliminar — solo si no está finalizado
    if (!isFinalized && !projectLocked) {
        items += `<hr class="ctx-sep">`;
        items += `<button onclick="deleteProtocol('${escapeJsAttr(protocolId)}')" style="color:var(--vsc-rojo);">Eliminar</button>`;
    }

    menu.innerHTML = items;

    // Posicionar
    menu.style.position = 'absolute';
    menu.style.left = event.pageX + 'px';
    menu.style.top = event.pageY + 'px';

    document.body.appendChild(menu);

    // Cerrar al hacer click fuera
    setTimeout(() => {
        document.addEventListener('click', function closeMenu() {
            menu.remove();
            document.removeEventListener('click', closeMenu);
        });
    }, 100);
}

/**
 * Mostrar menú contextual de carpeta
 */
function showGroupContextMenu(event, groupId) {
    event.stopPropagation();

    // Eliminar menús existentes
    const existingMenu = document.querySelector('.context-menu');
    if (existingMenu) existingMenu.remove();

    // Crear menú
    const menu = document.createElement('div');
    menu.className = 'context-menu active';

    const grp = groups.find(g => g.id === groupId);
    const grpProto = getProtocolOfGroup(grp);
    const protoLocked = !!(grpProto && grpProto.finalized);
    const grpLocked = _proyectoCerradoConocido() || protoLocked;
    const grpFinalized = grp && grp.finalized;
    const lockReason = (projectData && projectData.finalized) ? 'proyecto' : protoLocked ? 'protocolo' : '';

    let items = '';

    if (grpFinalized && !grpLocked) {
        items += `<button onclick="reopenFolder('${escapeJsAttr(groupId)}')">Reabrir carpeta</button>`;
    }

    if (!grpFinalized && !grpLocked) {
        items += `
            <button onclick="editGroupName('${escapeJsAttr(groupId)}')">Renombrar</button>
            <button onclick="moveFolderToProtocol('${escapeJsAttr(groupId)}')">Mover a Protocolo</button>
            <button onclick="moveGroupUp('${escapeJsAttr(groupId)}')">Subir</button>
            <button onclick="moveGroupDown('${escapeJsAttr(groupId)}')">Bajar</button>
            <button onclick="deleteGroup('${escapeJsAttr(groupId)}')" style="color:var(--vsc-rojo);">Eliminar</button>
        `;
    }

    if (grpLocked) {
        items = `<button disabled>Bloqueado (${lockReason} finalizado)</button>`;
        if (!grpFinalized) {
            // Caso raro pero posible
        }
    }

    menu.innerHTML = items;

    // Posicionar
    menu.style.position = 'absolute';
    menu.style.left = event.pageX + 'px';
    menu.style.top = event.pageY + 'px';

    document.body.appendChild(menu);

    // Cerrar al hacer click fuera
    setTimeout(() => {
        document.addEventListener('click', function closeMenu() {
            menu.remove();
            document.removeEventListener('click', closeMenu);
        });
    }, 100);
}

/**
 * Mostrar modal para mover test a otra carpeta
 */
function showMoveTestModal(testId) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;

    let html = `<div style="padding: 20px;">
        <h3 style="margin-bottom: 20px;">Mover "${escUsuario(test.name)}" a:</h3>
        <div style="display: flex; flex-direction: column; gap: 10px;">
            <button onclick="moveTestToGroup('${escapeJsAttr(testId)}', null); closeCustomModal();" style="padding: 12px; border: 1px solid var(--vsc-gris); background: white; border-radius: 6px; cursor: pointer;">
                Sin carpeta
            </button>`;

    groups.forEach(group => {
        html += `
            <button onclick="moveTestToGroup('${escapeJsAttr(testId)}', '${escapeJsAttr(group.id)}'); closeCustomModal();" style="padding: 12px; border: 1px solid var(--vsc-gris); background: white; border-radius: 6px; cursor: pointer;">
                ${escUsuario(group.name)}
            </button>`;
    });

    html += `</div></div>`;

    // Crear modal temporal
    const modal = document.createElement('div');
    modal.className = 'modal active';
    modal.id = 'customModal';
    modal.innerHTML = `<div class="modal-content">${html}</div>`;
    modal.onclick = (e) => {
        if (e.target === modal) closeCustomModal();
    };

    document.body.appendChild(modal);
}

/**
 * Cerrar modal custom
 */
function closeCustomModal() {
    const modal = document.getElementById('customModal');
    if (modal) modal.remove();
}

/**
 * Renderizar área de trabajo
 */
function renderWorkArea() {
    const container = document.getElementById('workArea');
    if (!container) return;

    // Si no hay test activo
    if (!activeTestId) {
        container.innerHTML = `
            <div class="empty-state">
                <p>Selecciona una prueba del árbol para comenzar</p>
                <p>o creá un protocolo o una prueba con los botones de arriba</p>
            </div>
        `;
        return;
    }

    const test = tests.find(t => t.id === activeTestId);

    if (!test) {
        activeTestId = null;
        renderWorkArea();
        return;
    }

    // Header del test
    let html = `
        <div class="ej-cabecera">
            <div class="ej-cabecera-fila">
                <div>
                    <h2 class="ej-cabecera-titulo">${escUsuario(test.name)}</h2>
                    <div class="ej-cabecera-datos">
                        <span>Evidencias: ${test.evidences.filter(e => !e.isEmpty).length}</span>
                        <span>Estado: ${test.finalized ? 'FINALIZADO' : 'En progreso'}</span>
                    </div>
                </div>
                ${test.finalized ? (() => {
                    const parentGrp = groups.find(g => g.id === test.groupId);
                    const parentProto = getProtocolOfGroup(parentGrp);
                    const protoLocked = !!(parentProto && parentProto.finalized);
                    const grpLocked = !!(parentGrp && parentGrp.finalized);
                    const projLocked = _proyectoCerradoConocido();
                    const locked = projLocked || protoLocked || grpLocked;
                    const reason = projLocked ? 'proyecto' : protoLocked ? 'protocolo' : grpLocked ? 'carpeta' : '';
                    return locked
                        ? `<span class="ej-cerrada">Cerrada (${reason} finalizado)</span>`
                        : `<button class="ej-reabrir" onclick="reopenTest()">Reabrir prueba</button>`;
                })() : ''}
            </div>
        </div>
    `;

    // Panel de guía del protocolo (solo si el test viene de PIQ/POQ/PPQ)
    if (test.protocolGuidance) {
        html += renderProtocolGuidancePanel(test.protocolGuidance, test.protocolSource);
    }

    // Fase B.4 — Panel de trazabilidad (solo si hay packageDocs cargado Y el test tiene tcId)
    if (test.tcId && Array.isArray(packageDocs) && packageDocs.length > 0
        && window.ValidationSuite && window.ValidationSuite.tracer) {
        html += renderTraceabilityPanel(test.tcId);
    }

    // Calcular isLocked antes de renderizar evidencias (necesario para el toolbar)
    const isLocked = !!(projectData && projectData.finalized) ||
        !!(groups.find(g => g.id === test.groupId) && groups.find(g => g.id === test.groupId).finalized) ||
        test.finalized;

    // Evidencias
    // Auto-inicializar con un slot vacío al abrir un TC sin evidencias
    if (test.evidences.length === 0 && !isLocked) {
        test.evidences.push(createEvidenceSlot({
            step: 1,
            description: 'Evidencia pendiente',
            operacion: '',
            resultado: '',
            timestamp: null,
            captureTimestamp: null,
            size: null,
            dimensions: null,
            testName: test.name,
            executor: typeof executor !== 'undefined' ? executor : '',
            isEmpty: true,
            hasImage: false,
            image: null
        }));
        // Solo en memoria: abrir la prueba no es un cambio, no se guarda ni se envía hasta que la persona haga algo.
    }

    if (test.evidences.length === 0) {
        html += `
            <div class="empty-state">
                <p>No hay evidencias en esta prueba</p>
                <p>Presiona Ctrl+V para pegar un screenshot</p>
                <p>o usa el menú CAPTURA para agregar imágenes</p>
            </div>
        `;
    } else {
        // Toolbar de asignación en batch (solo si hay al menos una evidencia con imagen y el test no está bloqueado)
        const hasImages = test.evidences.some(e => !e.isEmpty && e.image);
        if (!isLocked && hasImages) {
            html += `
    <div class="batch-toolbar">
        <span class="batch-label">Marcar todos:</span>
        <button class="batch-btn batch-pasa" onclick="batchSetResultado('PASA', false)">✓ PASA</button>
        <button class="batch-btn batch-nopasa" onclick="batchSetResultado('NO PASA', false)">✗ NO PASA</button>
        <button class="batch-btn batch-obs" onclick="batchSetResultado('PASA CON OBSERVACIONES', false)">⚠ CON OBS</button>
        <button class="batch-btn batch-na" onclick="batchSetResultado('NO APLICA', false)">— NO APLICA</button>
        <span class="batch-sep">|</span>
        <span class="batch-label">Solo sin resultado:</span>
        <button class="batch-btn batch-pasa" onclick="batchSetResultado('PASA', true)" title="Marcar PASA solo los pasos que todavía no tienen resultado">✓ PASA</button>
        <button class="batch-btn batch-nopasa" onclick="batchSetResultado('NO PASA', true)" title="Marcar NO PASA solo los pasos que todavía no tienen resultado">✗ NO PASA</button>
    </div>`;
        }

        test.evidences.forEach((evidence, index) => {
            html += renderEvidenceItem(evidence, index, test);
        });
    }

    // Botón para agregar pasos extra (siempre visible al final)
    if (!isLocked) {
        html += `
            <div class="ej-extra">
                <button class="ej-extra-btn" onclick="addExtraEvidenceStep()">
                    ＋ Agregar evidencia extra
                </button>
            </div>
        `;
    }

    container.innerHTML = html;
}

/**
 * Panel read-only con la guía del protocolo (objetivo, precondiciones,
 * criterios, evidencia esperada). Solo se renderiza cuando el test fue
 * cargado desde un PIQ/POQ/PPQ (presencia de test.protocolGuidance).
 *
 * Decisión arquitectural: este panel NO permite edición. El protocolo
 * es la fuente de verdad y se autora aguas arriba (en el JSON del PIQ),
 * no en el gestor. Mantener inmutabilidad acá garantiza trazabilidad
 * limpia entre PIQ ejecutado y IIQ generado.
 */
function renderProtocolGuidancePanel(g, src) {
    if (!g) return '';

    // Detectar schema: procedimiento (OQ) vs criterios (IQ).
    // Prioriza marker explícito; cae a inspección del contenido.
    const isOq = (g.schemaModo === 'procedimiento')
        || (Array.isArray(g.procedimiento) && g.procedimiento.length > 0);

    // Badge POSITIVO/NEGATIVO en el header (solo si está declarado)
    let tipoBadge = '';
    if (g.tipoTC) {
        const t = String(g.tipoTC).toUpperCase();
        if (t === 'POSITIVO') {
            tipoBadge = `<span style="background:var(--sv-bien-fondo);color:var(--sv-bien);padding:2px 8px;border-radius:10px;font-size:13px;font-weight:700;letter-spacing:0.3px;margin-left:8px;">POSITIVO</span>`;
        } else if (t === 'NEGATIVO') {
            tipoBadge = `<span style="background:var(--sv-error-fondo);color:var(--sv-error);padding:2px 8px;border-radius:10px;font-size:13px;font-weight:700;letter-spacing:0.3px;margin-left:8px;">NEGATIVO</span>`;
        }
    }

    const sourceTag = src
        ? `<span style="font-size:13px;color:var(--sv-texto-suave);font-style:italic;font-weight:500;">${escUsuario(src.type || '')} ${escUsuario(src.code || '')} v${escUsuario(src.version || '')}</span>`
        : '';

    const blocks = [];

    if (g.objetivo) {
        blocks.push(`
            <div style="margin-bottom:10px;">
                <strong style="color:var(--sv-marino);display:block;margin-bottom:3px;">Objetivo</strong>
                <div style="color:var(--sv-texto);">${escapeHtml(g.objetivo)}</div>
            </div>
        `);
    }

    if (Array.isArray(g.precondiciones) && g.precondiciones.length > 0) {
        const items = g.precondiciones.map(p => `<li>${escapeHtml(p)}</li>`).join('');
        blocks.push(`
            <div style="margin-bottom:10px;">
                <strong style="color:var(--sv-marino);display:block;margin-bottom:3px;">Precondiciones</strong>
                <ul style="margin:0;padding-left:20px;color:var(--sv-texto);">${items}</ul>
            </div>
        `);
    }

    // ═══ Cuerpo del TC: procedimiento (OQ) o criterios (IQ) ═══
    if (isOq && Array.isArray(g.procedimiento) && g.procedimiento.length > 0) {
        // Tabla numerada: Paso | Instrucción | Resultado esperado
        const rows = g.procedimiento.map((p, i) => {
            const num = p.paso != null ? p.paso : (i + 1);
            return `
                <tr style="border-bottom:1px solid var(--sv-linea);">
                    <td style="padding:6px 8px;font-weight:700;color:var(--sv-marino);width:36px;text-align:center;vertical-align:top;background:var(--sv-superficie);">${escapeHtml(String(num))}</td>
                    <td style="padding:6px 8px;color:var(--sv-texto);vertical-align:top;background:var(--sv-superficie);">${escapeHtml(p.instruccion || '')}</td>
                    <td style="padding:6px 8px;color:var(--sv-texto);vertical-align:top;background:var(--sv-superficie);font-style:italic;">${escapeHtml(p.resultadoEsperado || '')}</td>
                </tr>`;
        }).join('');
        blocks.push(`
            <div style="margin-bottom:10px;">
                <strong style="color:var(--sv-marino);display:block;margin-bottom:6px;">Procedimiento</strong>
                <table style="width:100%;border-collapse:collapse;border:1px solid var(--sv-linea);font-size:13px;background:var(--sv-superficie);border-radius:3px;overflow:hidden;">
                    <thead>
                        <tr style="background:var(--sv-neutro-fondo);">
                            <th style="padding:5px 8px;text-align:center;font-weight:700;color:var(--sv-marino);border-bottom:1px solid var(--sv-linea);width:36px;">Paso</th>
                            <th style="padding:5px 8px;text-align:left;font-weight:700;color:var(--sv-marino);border-bottom:1px solid var(--sv-linea);">Instrucción</th>
                            <th style="padding:5px 8px;text-align:left;font-weight:700;color:var(--sv-marino);border-bottom:1px solid var(--sv-linea);">Resultado esperado</th>
                        </tr>
                    </thead>
                    <tbody>${rows}</tbody>
                </table>
            </div>
        `);

        if (g.criterioAceptacion) {
            blocks.push(`
                <div style="margin-bottom:10px;background:var(--sv-atencion-fondo);border-left:3px solid var(--sv-dorado);padding:8px 12px;border-radius:3px;">
                    <strong style="color:var(--sv-marino);display:block;margin-bottom:3px;">Criterio de aceptación</strong>
                    <div style="color:var(--sv-texto);">${escapeHtml(g.criterioAceptacion)}</div>
                </div>
            `);
        }
    } else {
        // IQ legacy: criterios consolidados
        if (Array.isArray(g.criterios) && g.criterios.length > 0) {
            const items = g.criterios.map((c, i) => `<li><strong style="color:var(--sv-marino);">${i + 1}.</strong> ${escapeHtml(c)}</li>`).join('');
            blocks.push(`
                <div style="margin-bottom:10px;">
                    <strong style="color:var(--sv-marino);display:block;margin-bottom:3px;">Criterios de aceptación</strong>
                    <ol style="margin:0;padding-left:22px;color:var(--sv-texto);list-style:none;">${items}</ol>
                </div>
            `);
        }

        if (g.evidenciaEsperada) {
            blocks.push(`
                <div style="margin-bottom:10px;background:var(--sv-atencion-fondo);border-left:3px solid var(--sv-dorado);padding:8px 12px;border-radius:3px;">
                    <strong style="color:var(--sv-marino);display:block;margin-bottom:3px;">Evidencia esperada</strong>
                    <div style="color:var(--sv-texto);">${escapeHtml(g.evidenciaEsperada)}</div>
                </div>
            `);
        }
    }

    // Metadatos compactos al pie — adaptan IQ vs OQ
    const meta = [];
    if (g.nivel) {
        const nivColor = { 'CRÍTICO': 'var(--sv-error)', 'CRITICO': 'var(--sv-error)', 'ALTO': 'var(--sv-error)', 'MEDIO': 'var(--sv-atencion)', 'BAJO': 'var(--sv-bien)' }[String(g.nivel).toUpperCase()] || 'var(--sv-marino)';
        meta.push(`Nivel: <strong style="color:${nivColor};">${escapeHtml(g.nivel)}</strong>`);
    }
    if (g.profundidad) meta.push(`Profundidad: <strong>${escapeHtml(g.profundidad)}</strong>`);
    if (!isOq && g.componente) meta.push(`Componente: <strong>${escapeHtml(g.componente)}</strong>`);
    if (g.grupoFuncional && isOq) meta.push(`Grupo func.: <strong>${escapeHtml(g.grupoFuncional)}</strong>`);
    if (g.raVinculado) meta.push(`RA: <strong>${escapeHtml(g.raVinculado)}</strong>`);
    if (Array.isArray(g.ursVinculados) && g.ursVinculados.length > 0) {
        meta.push(`URS: <strong>${escapeHtml(g.ursVinculados.join(', '))}</strong>`);
    }
    if (typeof g.raScore === 'number' && g.raScore > 0) {
        meta.push(`${isOq ? 'RPN' : 'RA Score'}: <strong>${g.raScore}</strong>`);
    }

    const metaHtml = meta.length > 0
        ? `<div style="font-size:13px;color:var(--sv-texto-suave);border-top:1px solid var(--sv-linea);padding-top:8px;margin-top:6px;">${meta.join(' &nbsp;·&nbsp; ')}</div>`
        : '';

    if (blocks.length === 0 && metaHtml === '') return '';

    return `
        <div style="background:var(--sv-fondo);border:1px solid var(--sv-linea);border-left:4px solid var(--sv-marino);padding:14px 18px;border-radius:4px;margin-bottom:18px;font-size:13px;line-height:1.5;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;border-bottom:1px solid var(--sv-linea);padding-bottom:8px;">
                <strong style="color:var(--sv-marino);font-size:13px;letter-spacing:0.3px;">GUÍA DEL PROTOCOLO (read-only)${tipoBadge}</strong>
                ${sourceTag}
            </div>
            ${blocks.join('')}
            ${metaHtml}
        </div>
    `;
}

/**
 * Panel de TRAZABILIDAD del test activo (Fase B.4).
 *
 * Usa VS.tracer.traceFromTcId() para obtener la cadena upstream + TCs
 * relacionados + estado de ejecución. Se renderiza debajo del panel
 * "GUÍA DEL PROTOCOLO" cuando hay docs en el paquete.
 *
 * Si el TC no se encuentra en packageDocs (porque el doc del paquete no
 * incluye este TC), devuelve string vacío — no se muestra el panel.
 */
function renderTraceabilityPanel(tcId) {
    if (!tcId || !window.ValidationSuite || !window.ValidationSuite.tracer) return '';

    let trace;
    try {
        trace = window.ValidationSuite.tracer.traceFromTcId(tcId, packageDocs);
    } catch (e) {
        return '';
    }
    if (!trace || !trace.found) return '';

    // Helper para colorear estado
    function estadoStyle(estado) {
        const e = String(estado || '').toUpperCase();
        if (e === 'PASS' || e === 'PASA') return { color: 'var(--sv-bien)', bg: 'var(--sv-bien-fondo)', label: 'PASS' };
        if (e === 'FAIL' || e === 'NO PASA') return { color: 'var(--sv-error)', bg: 'var(--sv-error-fondo)', label: 'FAIL' };
        if (e === 'OBS' || e === 'PASS_OBS') return { color: 'var(--sv-atencion)', bg: 'var(--sv-atencion-fondo)', label: 'OBS' };
        if (e === 'NA' || e === 'N/A') return { color: 'var(--sv-neutro)', bg: 'var(--sv-neutro-fondo)', label: 'N/A' };
        return { color: 'var(--sv-neutro)', bg: 'var(--sv-neutro-fondo)', label: estado || 'pendiente' };
    }

    function badge(text, color) {
        return `<span style="background:${color};color:var(--sv-superficie);font-size:13px;font-weight:700;padding:2px 6px;border-radius:3px;letter-spacing:0.3px;">${escapeHtml(text)}</span>`;
    }

    const TYPE_COLORS = {
        PIQ: 'var(--sv-bien)', IIQ: 'var(--sv-bien)', POQ: 'var(--sv-marino-2)', IOQ: 'var(--sv-marino-2)',
        PPQ: 'var(--sv-error)', IPQ: 'var(--sv-error)'
    };

    const blocks = [];

    // ────── UPSTREAM ──────
    const upstreamItems = [];

    // Helper para resolver el nombre formal del doc upstream desde packageDocs.
    // Aún cuando el item no está enriquecido (no se encontró el item específico),
    // si el DOCUMENTO TIPO existe en el paquete, mostramos su code+version como
    // referencia formal — el auditor sabe contra qué doc se trazó.
    function lookupDocFormalName(tipo) {
        // tipo: 'URS' | 'RA' | 'IRA'
        const docs = (Array.isArray(packageDocs) ? packageDocs : []).filter(d => d.type === tipo);
        if (docs.length === 0) return null;
        const d = docs[0];
        return { code: d.code, version: d.version, title: d.title };
    }

    function docRefLine(tipo, srcDoc) {
        const formal = srcDoc || lookupDocFormalName(tipo);
        if (formal && formal.code) {
            return `<div style="font-size:13px; color:var(--sv-texto-suave); margin-top:2px;">Origen: <strong style="color:var(--sv-marino-2);">${escUsuario(formal.code)}</strong>${formal.version ? ` v${escUsuario(formal.version)}` : ''}</div>`;
        }
        return `<div style="font-size:13px; color:var(--sv-error); margin-top:2px; font-style:italic;">⚠ Documento ${tipo} no presente en el paquete cargado</div>`;
    }

    trace.upstream.urs.forEach(u => {
        const enriched = u && u.descripcion;
        const prioColor = u.prioridad === 'CRÍTICO' ? 'var(--sv-error)'
                       : u.prioridad === 'ALTO' ? 'var(--sv-error)'
                       : u.prioridad === 'MEDIO' ? 'var(--sv-atencion)'
                       : u.prioridad === 'BAJO' ? 'var(--sv-bien)' : 'var(--sv-texto-suave)';
        upstreamItems.push(`
            <div style="margin-bottom:6px; padding:6px 8px; background:var(--sv-superficie); border-left:3px solid var(--sv-marino); border-radius:2px;">
                <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                    ${badge('URS', 'var(--sv-marino)')}
                    <strong style="color:var(--sv-marino); font-size:13px;">${escapeHtml(u.id || u)}</strong>
                    ${u.prioridad ? `<span style="font-size:13px; font-weight:700; color:${prioColor};">${escUsuario(u.prioridad)}</span>` : ''}
                </div>
                ${enriched ? `<div style="font-size:13px; color:var(--sv-texto); margin-top:3px; line-height:1.4;">${escapeHtml(u.descripcion)}</div>` : ''}
                ${docRefLine('URS', u.sourceDoc)}
            </div>
        `);
    });

    trace.upstream.ra.forEach(r => {
        const enriched = r && r.enriched !== false && (r.descripcion || r.modo || r.causa);
        upstreamItems.push(`
            <div style="margin-bottom:6px; padding:6px 8px; background:var(--sv-superficie); border-left:3px solid var(--sv-atencion); border-radius:2px;">
                <div style="display:flex; align-items:center; gap:6px;">
                    ${badge('RA', 'var(--sv-atencion)')}
                    <strong style="color:var(--sv-marino); font-size:13px;">${escapeHtml(r.id || r)}</strong>
                    ${r.rpn ? `<span style="font-size:13px; color:var(--sv-atencion); font-weight:700;">RPN ${escUsuario(r.rpn)}</span>` : ''}
                </div>
                ${enriched && r.descripcion ? `<div style="font-size:13px; color:var(--sv-texto); margin-top:3px;">${escapeHtml(r.descripcion)}</div>` : ''}
                ${docRefLine('RA', r.sourceDoc)}
            </div>
        `);
    });

    trace.upstream.ira.forEach(c => {
        const enriched = c && c.componente;
        upstreamItems.push(`
            <div style="margin-bottom:6px; padding:6px 8px; background:var(--sv-superficie); border-left:3px solid var(--sv-atencion); border-radius:2px;">
                <div style="display:flex; align-items:center; gap:6px;">
                    ${badge('IRA', 'var(--sv-atencion)')}
                    <strong style="color:var(--sv-marino); font-size:13px;">${escapeHtml(c.id || c)}</strong>
                    ${c.componente ? `<span style="font-size:13px; color:var(--sv-texto);">— ${escapeHtml(c.componente)}</span>` : ''}
                    ${c.iraScore ? `<span style="font-size:13px; color:var(--sv-atencion); font-weight:700;">IRA ${escUsuario(c.iraScore)}</span>` : ''}
                </div>
                ${enriched && c.verificacion ? `<div style="font-size:13px; color:var(--sv-texto); margin-top:3px; font-style:italic;">${escapeHtml(c.verificacion)}</div>` : ''}
                ${docRefLine('IRA', c.sourceDoc)}
            </div>
        `);
    });

    if (upstreamItems.length > 0) {
        blocks.push(`
            <div style="margin-bottom:10px;">
                <div style="font-size:13px; font-weight:700; color:var(--sv-marino); letter-spacing:0.5px; margin-bottom:4px;">UPSTREAM — Origen del requisito</div>
                ${upstreamItems.join('')}
            </div>
        `);
    }

    // EJECUCIÓN — omitido del panel de trazabilidad del protocolo.
    // Los resultados de ejecución pertenecen al Informe (IIQ/IOQ/IPQ) y se ven
    // al abrir ese documento. Mostrarlos en el protocolo (PIQ/POQ/PPQ) es
    // contradictorio con el flujo GxP: primero se ejecuta, luego se registra.

    // ────── TCs RELACIONADOS ──────
    if (trace.related && trace.related.length > 0) {
        const items = trace.related.map(r => {
            const est = estadoStyle(r.estado);
            const typeColor = TYPE_COLORS[String(r.sourceDoc.type)] || 'var(--sv-texto-suave)';
            return `
                <div style="display:flex; align-items:center; gap:6px; padding:4px 0; font-size:13px;">
                    ${badge(r.sourceDoc.type, typeColor)}
                    <strong style="color:var(--sv-marino);">${escUsuario(r.tcId)}</strong>
                    <span style="color:${est.color}; font-weight:700; font-size:13px;">${escUsuario(est.label)}</span>
                    <span style="color:var(--sv-texto-suave); flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escUsuario(r.titulo)}</span>
                    <span style="font-size:13px; color:var(--sv-texto-suave); font-style:italic;">comparte ${r.sharedUrs ? escUsuario(r.sharedUrs.join(',')) : ''}</span>
                </div>
            `;
        }).join('');
        blocks.push(`
            <div style="margin-bottom:6px;">
                <div style="font-size:13px; font-weight:700; color:var(--sv-marino); letter-spacing:0.5px; margin-bottom:4px;">TCs RELACIONADOS — Validan los mismos URS en otros protocolos</div>
                ${items}
            </div>
        `);
    }

    if (blocks.length === 0) return '';

    // Source info — qué doc del paquete tiene este TC
    const src = trace.sourceDoc;
    const srcInfo = src
        ? `<span style="font-size:13px; color:var(--sv-texto-suave); font-style:italic;">${escUsuario(src.type || '')} ${escUsuario(src.code || '')} v${escUsuario(src.version || '')}</span>`
        : '';

    return `
        <div style="background:var(--sv-fondo); border:1px solid var(--sv-linea); border-left:4px solid var(--sv-marino-2); padding:14px 18px; border-radius:4px; margin-bottom:18px; font-size:13px; line-height:1.5;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px; border-bottom:1px solid var(--sv-linea); padding-bottom:8px;">
                <strong style="color:var(--sv-marino); font-size:13px; letter-spacing:0.3px;">TRAZABILIDAD CRUZADA</strong>
                ${srcInfo}
            </div>
            ${blocks.join('')}
        </div>
    `;
}

/**
 * Abrir la evidencia en tamaño completo (modal overlay).
 * Se invoca desde el onclick del thumbnail.
 */
function openEvidenceFullsize(testId, step) {
    const test = tests.find(t => t.id === testId);
    if (!test) return;
    const evidence = test.evidences.find(e => e.step === step);
    if (!evidence || !evidence.image) return;

    // Cerrar cualquier modal previo
    const existing = document.getElementById('evidenceFullsizeModal');
    if (existing) existing.remove();

    // Metadata legible: timestamp + descripcion + EXIF (camara, GPS, archivo)
    const meta = [];
    if (evidence.description) meta.push(escapeHtml(evidence.description));
    if (evidence.captureTimestamp || evidence.timestamp) {
        // Sin fecha de captura, `timestamp` es la de carga al sistema: no se rotula «Captura»
        meta.push((evidence.captureTimestamp ? 'Captura: ' : 'Carga: ') + formatDateTime24h(evidence.captureTimestamp || evidence.timestamp));
    }
    if (evidence.dimensions) meta.push('Dimensiones: ' + escapeHtml(evidence.dimensions));
    if (evidence.size) meta.push('Tamaño: ' + escapeHtml(evidence.size));
    if (evidence.exif && evidence.exif.cameraModel) {
        const cam = (evidence.exif.cameraMake || '') + ' ' + evidence.exif.cameraModel;
        meta.push('Cámara: ' + escapeHtml(cam.trim()));
    }
    if (evidence.exif && evidence.exif.gpsLatitude && evidence.exif.gpsLongitude) {
        meta.push('GPS ' + escUsuario(evidence.exif.gpsLatitude) + ', ' + escUsuario(evidence.exif.gpsLongitude));
    }
    if (evidence.sourceType === 'mobile-camera') {
        meta.push('Captura desde móvil');
    }

    const overlay = document.createElement('div');
    overlay.id = 'evidenceFullsizeModal';
    overlay.className = 'evidence-fullsize-modal';
    overlay.innerHTML = `
        <button class="evidence-fullsize-close" onclick="closeEvidenceFullsize()" aria-label="Cerrar">×</button>
        <img src="${escapeHtml(evidence.image)}" alt="Evidencia paso ${escUsuario(step)}">
        ${meta.length ? `<div class="evidence-fullsize-meta">${meta.join(' &nbsp;·&nbsp; ')}</div>` : ''}
    `;
    overlay.addEventListener('click', (e) => {
        // Click fuera de la imagen cierra
        if (e.target === overlay) closeEvidenceFullsize();
    });
    // Cerrar con ESC
    overlay._escHandler = (e) => { if (e.key === 'Escape') closeEvidenceFullsize(); };
    document.addEventListener('keydown', overlay._escHandler);

    document.body.appendChild(overlay);
}

function closeEvidenceFullsize() {
    const overlay = document.getElementById('evidenceFullsizeModal');
    if (!overlay) return;
    if (overlay._escHandler) document.removeEventListener('keydown', overlay._escHandler);
    overlay.remove();
}

/**
 * Renderizar item de evidencia
 */
function renderEvidenceItem(evidence, index, test) {
    const isPlaceholder = evidence.isEmpty;
    const isTable = evidence.type === 'table';
    const stepNumber = escUsuario(String(evidence.step).padStart(3, '0'));
    // Un resultado que nadie cargó se muestra «Sin resultado»; nunca se supone PASA (mismo texto que el PDF).
    const resultado = typeof _pdfResultadoTexto === 'function' ? _pdfResultadoTexto(evidence.resultado) : (evidence.resultado || 'Sin resultado');
    const pasoNum = numSeguro(evidence.step);   // para onclick="f(${pasoNum})": nunca lleva codigo

    // Mapear resultado a clase CSS
    let resultadoClass = 'sin-resultado';
    if (resultado === 'NO PASA' || resultado === 'NOK') {
        resultadoClass = 'no-pasa';
    } else if (resultado === 'PASA CON OBSERVACIONES') {
        resultadoClass = 'pasa-con-observaciones';
    } else if (resultado === 'NO APLICA') {
        resultadoClass = 'no-aplica';
    } else if (resultado === 'PASA' || resultado === 'OK') {
        resultadoClass = 'pasa';
    }

    if (isPlaceholder) {
        const descHtml = evidence.description && evidence.description !== 'Evidencia pendiente'
            ? `<p class="ej-ph-desc">${escUsuario(evidence.description)}</p>`
            : '';
        return `
            <div class="evidence-item" data-step="${escUsuario(evidence.step)}">
                <div class="evidence-header">
                    <div class="evidence-step">Paso #${stepNumber} - PENDIENTE</div>
                    <div class="evidence-actions ej-acciones-pend">
                        <button class="capture-now-btn" onclick="captureForStep(${pasoNum})" title="Capturar pantalla y asignar a este paso">Capturar</button>
                        <button class="capture-cd-btn" onclick="captureForStep(${pasoNum}, true)" title="3 segundos para cambiar de ventana, luego captura automática">Capturar en 3 s</button>
                        <button class="ej-eliminar" onclick="deleteEvidence(${index})">Eliminar</button>
                    </div>
                </div>
                <div class="evidence-placeholder"
                     data-index="${index}"
                     ondrop="handleDropOnPlaceholder(event, ${index})"
                     ondragover="event.preventDefault(); event.currentTarget.classList.add('drag-over')"
                     ondragleave="event.currentTarget.classList.remove('drag-over')"
                     onclick="handleClickPlaceholder(${index})">
                    <div class="placeholder-icon" aria-hidden="true"></div>
                    <div class="placeholder-text">
                        ${descHtml}
                        <p>Arrastrá, pegá (Ctrl+V) o usá los botones de captura</p>
                    </div>
                </div>
            </div>
        `;
    }

    if (isTable) {
        // Renderizar tabla
        return `
            <div class="evidence-item evidence-table" data-table-index="${index}">
                <div class="evidence-header">
                    <div class="evidence-step">Paso #${stepNumber} - TABLA</div>
                    <div class="evidence-actions">
                        <button onclick="saveTableInline(${index})" title="Guardar cambios de tabla" style="background: var(--vsc-verde); color: var(--vsc-azul); font-weight: 700;">Guardar</button>
                        <button onclick="editTable(${index})" title="Editar en modal">Editor</button>
                        <button onclick="deleteTable(${index})" title="Eliminar tabla" aria-label="Eliminar tabla">Eliminar</button>
                    </div>
                </div>
                <div class="table-container" id="tableContainer_${index}" style="margin: 10px 0; overflow-x: auto;">
                    ${sanitizarHtmlTabla(evidence.tableHTML)}
                </div>
                <div class="evidence-metadata">
                    <span style="font-weight: 700; color: var(--vsc-azul);">${escUsuario(evidence.title)}</span>
                    <span>${escUsuario(evidence.rows)} filas × ${escUsuario(evidence.cols)} columnas</span>
                    <span>${formatDateTime24h(evidence.timestamp)}</span>
                    <span>Ejecutor: ${escUsuario(evidence.executor || 'N/A')}</span>
                </div>
            </div>
        `;
    }

    // Evidencia conocida en servidor pero imagen aún no descargada localmente
    if (!evidence.isEmpty && evidence.hasImage && !evidence.image) {
        if (evidence._imgFailed) {
            // Fetch ya intentado y falló — mostrar estado degradado con botones reintentar/eliminar
            return `
                <div class="evidence-item">
                    <div class="evidence-header">
                        <div class="evidence-step">Paso #${stepNumber}</div>
                        <div class="evidence-actions">
                            <button onclick="(function(){var t=tests.find(t=>t.id==='${escapeJsAttr(test.id)}');var ev=t&&t.evidences.find(e=>e.step===${pasoNum});if(ev){ev._imgFailed=false;ev._imgLoading=false;}renderWorkArea();})()" >Reintentar</button>
                            ${_pruebaCongelada(test) ? '' : `<button onclick="deleteEvidence(${index})">Eliminar</button>`}
                        </div>
                    </div>
                    <div class="evidence-placeholder" style="background:var(--vsc-gris-claro,#f0f2f5);display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:140px;gap:8px;">
                        <div style="font-size:13px;color:var(--vsc-azul-medio,#4a6fa5);font-weight:600;">Imagen no disponible en servidor</div>
                        ${evidence.description && evidence.description !== 'Evidencia pendiente' ? `<div style="font-size:12px;color:var(--vsc-texto,#555)">${escUsuario(evidence.description)}</div>` : ''}
                    </div>
                </div>
            `;
        }
        if (!evidence._imgLoading) {
            evidence._imgLoading = true;
            // Timeout de 45 s (antes 12: ante un 429 el cliente espera el Retry-After y se rendía antes de reintentar)
            const _failTimer = setTimeout(() => {
                if (evidence._imgLoading) {
                    evidence._imgLoading = false;
                    _imagenFallo(evidence);
                }
            }, 45000);
            // Copia local primero (IndexedDB) y el servidor solo si falta. reconciliarImagenes mantiene esa
            // copia al día comparando huellas SHA-256 contra el índice del servidor, así que ya no hace falta
            // consultar al servidor por CADA evidencia que se muestra: con la carga bajo demanda eso superaba el
            // límite de 200 solicitudes por minuto (429) y dejaba sin guardar todo lo que venía después.
            const _fetchPromise = loadEvidenceImage(test, evidence);
            _fetchPromise.then(data => {
                clearTimeout(_failTimer);
                evidence._imgLoading = false;
                if (data) {
                    evidence.image = data;
                    if (typeof renderWorkArea === 'function') renderWorkArea();
                } else {
                    _imagenFallo(evidence);
                }
            }).catch(() => {
                clearTimeout(_failTimer);
                evidence._imgLoading = false;
                _imagenFallo(evidence);
            });
        }
        return `
            <div class="evidence-item">
                <div class="evidence-header">
                    <div class="evidence-step">Paso #${stepNumber}</div>
                    <div class="evidence-actions">
                        <button onclick="deleteEvidence(${index})">Eliminar</button>
                    </div>
                </div>
                <div class="evidence-placeholder" style="background:var(--vsc-gris-claro,#f0f2f5);display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:160px;gap:8px;">
                    <div style="font-size:13px;color:var(--vsc-azul-medio,#4a6fa5);font-weight:600;">Cargando imagen del servidor…</div>
                    ${evidence.description && evidence.description !== 'Evidencia pendiente' ? `<div style="font-size:12px;color:var(--vsc-texto,#333)">${escUsuario(evidence.description)}</div>` : ''}
                </div>
            </div>
        `;
    }

    // Renderizar evidencia normal (imagen)
    return `
        <div class="evidence-item">
            <div class="evidence-header">
                <div class="evidence-step">Paso #${stepNumber}</div>
                <div class="evidence-actions ej-acciones-paso">
                    <button onclick="moveEvidenceUp(${index})"  title="Mover arriba" aria-label="Mover paso arriba">↑</button>
                    <button onclick="moveEvidenceDown(${index})"  title="Mover abajo" aria-label="Mover paso abajo">↓</button>
                    <button onclick="rotateEvidence(${index})" title="Rotar 90°">↻ Rotar</button>
                    <button onclick="openImageEditor(${index})" >Editar imagen</button>
                    <button onclick="replaceEvidenceImage(${index})" >Cambiar imagen</button>
                    <button onclick="editEvidence(${index})" >Editar</button>
                    <button onclick="showInsertBeforeModal(${index})" >Insertar antes</button>
                    <button onclick="duplicateEvidence(${index})" >Duplicar</button>
                    <button onclick="showMoveEvidenceModal(${index})" >Mover a prueba</button>
                    <button onclick="openCompareModal(${pasoNum})" title="Comparar con otro paso">⇄ Comparar</button>
                    <button class="ej-eliminar" onclick="deleteEvidence(${index})" >Eliminar</button>
                </div>
            </div>
            <img src="${escapeHtml(evidence.image)}"
                 alt="Evidencia ${stepNumber}"
                 class="evidence-image"
                 data-step="${escUsuario(evidence.step)}"
                 data-test="${escUsuario(test.id)}"
                 onclick="openEvidenceFullsize('${escapeJsAttr(test.id)}', ${pasoNum})"
                 title="Click para ver tamaño completo">
            <div class="evidence-description">${escUsuario(evidence.description || 'Sin descripción')}</div>
            <div class="evidencia-estado" data-evid-estado="${escUsuario(evidenceImageKey(test, evidence))}" role="status" ${_estadoImagenes.has(evidenceImageKey(test, evidence)) ? '' : 'hidden'} style="font-size:12px;font-weight:600;color:var(--sv-atencion);margin:4px 0;">${escUsuario(_textoEstadoImagen(_estadoImagenes.get(evidenceImageKey(test, evidence))))}</div>
            <div class="evidence-metadata">
                <span class="evidence-resultado ${resultadoClass}">${escUsuario(resultado)}</span>
                ${evidence.captureTimestamp
                    ? `<span class="ej-meta-captura" title="Momento de la captura de pantalla">Captura: ${formatDateTime24h(evidence.captureTimestamp)}</span>`
                    : evidence.timestamp
                        ? `<span title="Momento en que se cargó al sistema">Carga: ${formatDateTime24h(evidence.timestamp)}</span>`
                        : ''}
                <span>Tamaño: ${escUsuario(evidence.size || 'N/A')}</span>
                <span>Dimensiones: ${escUsuario(evidence.dimensions || 'N/A')}</span>
                <span>Usuario: ${escUsuario(evidence.executor || 'N/A')}</span>
            </div>
            ${evidence.exif ? `
                <div class="evidence-metadata" style="border-top: 1px solid var(--vsc-gris-claro); padding-top: 8px; margin-top: 8px; flex-wrap: wrap;">
                    ${evidence.sourceType === 'mobile-camera' ?
                `<span style="grid-column: 1 / -1; color: var(--vsc-azul-medio); font-weight: 600;">Captura desde móvil</span>` : ''}
                    ${evidence.exif.originalFileName ?
                `<span style="grid-column: 1 / -1;"><strong>Archivo:</strong> ${escUsuario(evidence.exif.originalFileName)}</span>` : ''}
                    ${evidence.exif.relativePath ?
                `<span style="grid-column: 1 / -1;"><strong>Ruta:</strong> ${escUsuario(evidence.exif.relativePath)}</span>` : ''}
                    ${evidence.exif.captureDate ?
                `<span style="grid-column: 1 / -1;"><strong>Fecha captura EXIF:</strong> ${formatDateTime24h(evidence.exif.captureDate)}</span>` : ''}
                    ${evidence.exif.cameraModel ?
                `<span style="grid-column: 1 / -1;"><strong>Cámara:</strong> ${escUsuario(((evidence.exif.cameraMake || '') + ' ' + evidence.exif.cameraModel).trim())}</span>` : ''}
                    ${(evidence.exif.gpsLatitude != null && evidence.exif.gpsLongitude != null) ?
                `<span style="grid-column: 1 / -1;"><strong>GPS:</strong> ${escapeHtml(String(evidence.exif.gpsLatitude))}${evidence.exif.gpsLatitudeRef ? ' ' + escUsuario(evidence.exif.gpsLatitudeRef) : ''}, ${escapeHtml(String(evidence.exif.gpsLongitude))}${evidence.exif.gpsLongitudeRef ? ' ' + escUsuario(evidence.exif.gpsLongitudeRef) : ''}</span>` : ''}
                </div>
            ` : ''}
        </div>
    `;
}

/* ====================================================================
   MÓDULO 2.1: COMPARACIÓN DE EVIDENCIAS
   ==================================================================== */

function openCompareModal(stepA) {
    if (!activeTestId) return;
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const withImg = test.evidences.filter(e => !e.isEmpty && e.image && e.step !== stepA);
    if (withImg.length === 0) { showNotification('No hay otros pasos capturados para comparar', 'info'); return; }
    if (withImg.length === 1) { renderCompareModal(stepA, withImg[0].step); return; }
    // Mostrar picker
    const overlay = document.createElement('div');
    overlay.id = 'compare-picker-overlay';
    overlay.innerHTML = `
        <div class="cmp-picker-box">
            <div class="cmp-picker-title">Comparar Paso #${escUsuario(String(stepA).padStart(3,'0'))} con:</div>
            <div class="cmp-picker-list">
                ${withImg.map(ev => `
                    <div class="cmp-picker-item" onclick="renderCompareModal(${numSeguro(stepA)}, ${numSeguro(ev.step)}); document.getElementById('compare-picker-overlay').remove();">
                        <img src="${escapeHtml(ev.image)}" class="cmp-thumb">
                        <span>Paso #${escUsuario(String(ev.step).padStart(3,'0'))}<br><small>${escUsuario(ev.description || '')}</small></span>
                    </div>`).join('')}
            </div>
            <button onclick="document.getElementById('compare-picker-overlay').remove()" class="cmp-cancel-btn">Cancelar</button>
        </div>`;
    document.body.appendChild(overlay);
}

function renderCompareModal(stepA, stepB) {
    const existing = document.getElementById('compare-picker-overlay');
    if (existing) existing.remove();
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const evA = test.evidences.find(e => e.step === stepA);
    const evB = test.evidences.find(e => e.step === stepB);
    if (!evA || !evB) return;
    const modal = document.createElement('div');
    modal.id = 'compare-modal';
    modal.innerHTML = `
        <div class="cmp-header">
            <span class="cmp-title">COMPARACIÓN — Paso #${escUsuario(String(stepA).padStart(3,'0'))} vs Paso #${escUsuario(String(stepB).padStart(3,'0'))}</span>
            <button class="cmp-close" onclick="document.getElementById('compare-modal').remove()">✕</button>
        </div>
        <div class="cmp-body">
            <div class="cmp-side">
                <div class="cmp-side-label">Paso #${escUsuario(String(stepA).padStart(3,'0'))}</div>
                <div class="cmp-side-desc">${escUsuario(evA.description || '')}</div>
                <img src="${escapeHtml(evA.image)}" class="cmp-img">
            </div>
            <div class="cmp-divider"></div>
            <div class="cmp-side">
                <div class="cmp-side-label">Paso #${escUsuario(String(stepB).padStart(3,'0'))}</div>
                <div class="cmp-side-desc">${escUsuario(evB.description || '')}</div>
                <img src="${escapeHtml(evB.image)}" class="cmp-img">
            </div>
        </div>`;
    document.body.appendChild(modal);
    modal._escHandler = e => { if (e.key === 'Escape') { document.removeEventListener('keydown', modal._escHandler); modal.remove(); } };
    document.addEventListener('keydown', modal._escHandler);
    modal.addEventListener('click', e => { if (e.target === modal) { document.removeEventListener('keydown', modal._escHandler); modal.remove(); } });
}

/* ====================================================================
   MÓDULO 3: CAPTURA DE EVIDENCIAS
   ==================================================================== */

/**
 * Manejar paste de imagen (Ctrl+V)
 */
function handlePaste(blob) {
    if (!activeTestId) {
        showNotification('Selecciona una prueba primero', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);

    // Bloquear si está finalizado (la prueba, su carpeta, su protocolo o el proyecto)
    const _bloqueo = _motivoBloqueoPrueba(test);
    if (_bloqueo) {
        showNotification(_bloqueo, 'error');
        return;
    }

    // Convertir blob a File para poder extraer EXIF (si existe)
    const file = new File([blob], 'pasted-image.png', { type: blob.type });

    // Intentar extraer EXIF (screenshots no tendrán EXIF, imágenes de archivo sí)
    extractEXIFMetadata(file, (exifData) => {
        const reader = new FileReader();
        reader.onload = function (e) {
            const img = new Image();
            img.onload = function () {
                compressImage(img, (compressedDataURL, compressedSize) => {
                    const imageData = {
                        data: compressedDataURL,
                        size: formatBytes(compressedSize),
                        dimensions: `${img.width}x${img.height}`,
                        captureTimestamp: exifData.captureDate || '',   // sin fecha de captura en el archivo: queda vacía (la de carga va en `timestamp`)
                        exif: exifData.captureDate ? {
                            originalFileName: exifData.originalFileName,
                            captureDate: exifData.captureDate,
                            cameraMake: exifData.cameraMake,
                            cameraModel: exifData.cameraModel,
                            fileSize: exifData.fileSize,
                            mimeType: exifData.mimeType
                        } : null
                    };

                    // === SMART PASTE: buscar primera evidencia vacía ===
                    const emptyIndex = test.evidences.findIndex(ev => ev.isEmpty === true);

                    if (emptyIndex !== -1) {
                        // Llenar slot vacío directamente — sin modal
                        smartFillEmptyEvidence(test, emptyIndex, imageData);
                    } else {
                        // Sin slots vacíos — flujo normal con modal
                        pendingImage = imageData;
                        showDescriptionModal();
                    }
                }, 'paste');
            };
            img.src = e.target.result;
        };
        reader.readAsDataURL(file);
    });
}

/**
 * Smart Paste: llena una evidencia vacía directamente sin modal
 * Usa la descripción/operación preseteada del placeholder
 */
async function smartFillEmptyEvidence(test, emptyIndex, imageData) {
    const evidence = test.evidences[emptyIndex];

    // Llenar con la imagen
    evidence.image = imageData.data;
    evidence.size = imageData.size;
    evidence.dimensions = imageData.dimensions;
    evidence.captureTimestamp = imageData.captureTimestamp;
    evidence.timestamp = imageData.captureTimestamp || new Date().toISOString();
    evidence.isEmpty = false;
    evidence.exif = imageData.exif;

    // Mantener descripción/operación preseteada, o poner default
    if (!evidence.description || evidence.description === 'Evidencia pendiente') {
        evidence.description = `Paso ${String(evidence.step).padStart(3, '0')}`;
    }
    // 'OK' es el valor viejo de PASA; un resultado vacío queda vacío (nadie lo cargó).
    if (evidence.resultado === 'OK') {
        evidence.resultado = 'PASA';
    }

    // Guardar imagen en IndexedDB
    const imageId = evidenceImageKey(test, evidence);
    try {
        await saveImageToDB(imageId, imageData.data);
    } catch (e) { /* silenciar */ }

    // Renderizar y guardar
    renderWorkArea();
    renderTests();
    saveToStorage();

    // Sync granular: subir estado de evidencias al servidor para otros navegadores
    const _sfProjId = window.ValidationSuite && window.ValidationSuite.projects &&
                      window.ValidationSuite.projects.getActiveId();
    if (_sfProjId) _syncTestExecution(_sfProjId, test).catch(() => {});

    // Contar cuántas vacías quedan
    const remaining = test.evidences.filter(ev => ev.isEmpty).length;
    const stepLabel = String(evidence.step).padStart(3, '0');

    if (remaining > 0) {
        showNotification(`Paso #${stepLabel} capturado — ${remaining} restante${remaining > 1 ? 's' : ''} (Ctrl+V para siguiente)`, 'info');
    } else {
        showNotification(`Paso #${stepLabel} capturado — Todas las evidencias completas`, 'info');
    }

    // Auto-scroll a la siguiente evidencia vacía
    setTimeout(() => {
        const nextEmpty = test.evidences.findIndex(ev => ev.isEmpty === true);
        if (nextEmpty !== -1) {
            const el = document.querySelector(`[data-evidence-index="${nextEmpty}"]`) ||
                        document.querySelectorAll('.evidence-item, .evidence-placeholder-container')[nextEmpty];
            if (el) {
                el.scrollIntoView({ behavior: 'smooth', block: 'center' });
                el.style.outline = '2px solid var(--vsc-verde)';
                setTimeout(() => { el.style.outline = ''; }, 2000);
            }
        }
    }, 100);
}

// ====================================================================
// CAPTURA DE PANTALLA — Screen Capture API
// ====================================================================

let captureSession = { stream: null, video: null, active: false, windowName: '' };
let autoCaptureWorker = null;
let autoCaptureIntervalSecs = 5;
let autoCaptureCountdownRemaining = 0;
let pipWindow = null;
// Web Worker inline — el worker corre en thread separado y no se throttlea cuando la pestaña pierde foco
const _AUTO_CAPTURE_WORKER_SRC = `let iv=null;self.onmessage=function(e){if(e.data==='start'){iv=setInterval(function(){self.postMessage('tick');},1000);}else if(e.data==='stop'){clearInterval(iv);}};`;

// --- Preferencias del capturador (recordadas en este navegador) y atajos de teclado ---
const CAPTURA_PREF_NOTA = 'sv_captura_pedir_nota';
const CAPTURA_PREF_AVISOS = 'sv_captura_avisos';
const CAPTURA_PREF_BANNER_MIN = 'sv_captura_banner_min';
const CAPTURA_PREF_FLOTANTE_AUTO = 'sv_captura_flotante_auto'; // abrir la barra flotante al iniciar la sesión (sí por defecto)
let _captureDesdePip = false; // la captura en curso la pidió la ventana flotante (la nota se pide allí)
let _captureBusy = false; // hay una captura en curso: se ignoran pedidos simultaneos

/** Lee una preferencia sí/no. Por defecto "sí" (comportamiento anterior). */
function capturaPref(clave) {
    try { return localStorage.getItem(clave) !== '0'; } catch (_) { return true; }
}
function capturaSetPref(clave, valor) {
    try { localStorage.setItem(clave, valor ? '1' : '0'); } catch (_) { /* sin almacenamiento: queda el valor por defecto */ }
    _syncCapturaToggles();
}
/** Aviso de captura: los de éxito/info respetan "Mostrar avisos"; los errores y advertencias se muestran siempre. */
function capturaAviso(mensaje, tipo, duracion) {
    if (tipo === 'error' || tipo === 'warning' || capturaPref(CAPTURA_PREF_AVISOS)) showNotification(mensaje, tipo || 'info', duracion);
}

/** true si el elemento es un campo, selector, botón, enlace o editable (ahí Espacio no debe capturar). */
function capturaEsCampo(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON', 'A', 'SUMMARY', 'OPTION'].includes(tag)) return true;
    if (el.isContentEditable) return true;
    const rol = el.getAttribute ? String(el.getAttribute('role') || '').toLowerCase() : '';
    return ['button', 'textbox', 'combobox', 'listbox', 'checkbox', 'radio', 'switch', 'tab', 'menuitem', 'option', 'link', 'slider', 'spinbutton', 'searchbox'].includes(rol);
}

/**
 * Decide qué hace una tecla (función pura, sin tocar el DOM).
 * ev: {key, repeat, ctrlKey, altKey, metaKey, shiftKey, isComposing, target}
 * ctx: {sesion, prueba, ocupado, enFlotante}
 * Devuelve {capturar, prevenir}: capturar = disparar captura; prevenir = quitarle su acción normal a la tecla.
 */
function capturaTeclaDecision(ev, ctx) {
    const nada = { capturar: false, prevenir: false };
    if (!ev) return nada;
    if (ev.key === 'F9') return { capturar: !ev.repeat && !ctx.ocupado, prevenir: true };
    if (ev.key !== ' ' && ev.key !== 'Spacebar') return nada;
    if (ev.ctrlKey || ev.altKey || ev.metaKey || ev.shiftKey || ev.isComposing) return nada;
    if (!ctx.sesion) return nada;
    if (ctx.enFlotante) {
        // En la ventana flotante no hay texto que escribir: Espacio siempre captura (salvo un campo, si algún día lo hubiera)
        const t = String((ev.target && ev.target.tagName) || '').toUpperCase();
        if (['INPUT', 'TEXTAREA', 'SELECT'].includes(t) || (ev.target && ev.target.isContentEditable)) return nada;
    } else {
        if (!ctx.prueba) return nada;
        if (capturaEsCampo(ev.target)) return nada;
    }
    // Mantener apretada la tecla o tocarla durante una captura en curso: no captura de nuevo, pero tampoco desplaza la página
    return { capturar: !ev.repeat && !ctx.ocupado, prevenir: true };
}

/** Manejador común de teclado para la página principal y la ventana flotante. Devuelve true si capturó. */
function capturaManejarTecla(e, enFlotante) {
    const d = capturaTeclaDecision(e, {
        sesion: !!(captureSession.active && captureSession.stream),
        prueba: !!(activeTestId && tests.some(t => t.id === activeTestId)),
        ocupado: _captureBusy,
        enFlotante: !!enFlotante
    });
    if (d.prevenir) e.preventDefault();
    if (d.capturar) { _captureDesdePip = !!enFlotante; captureNextEmpty(); return true; }
    return false;
}

/**
 * Inicia una sesión de captura. Muestra el picker del browser UNA sola vez.
 * Las capturas siguientes son instantáneas (stream persiste).
 * El video element se adjunta oculto al DOM para evitar que el browser lo throttlee.
 */
async function ensureCaptureSession() {
    if (captureSession.active) {
        // Verificar que el track siga vivo
        if (captureSession.stream && captureSession.stream.getVideoTracks()[0].readyState === 'live') {
            return true;
        }
        // Track muerto — limpiar y reabrir
        stopCaptureSession(true);
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
        showNotification('Tu browser no soporta captura de pantalla. Usá Chrome o Edge.', 'error');
        return false;
    }
    // La ventana flotante se pide ANTES del selector de pantalla, dentro del mismo gesto del usuario (después la
    // activación ya se gastó y el navegador la rechaza). Si el selector se cancela, se cierra.
    let abrioFlotante = false;
    if (capturaPref(CAPTURA_PREF_FLOTANTE_AUTO) && capturaFlotanteSoporte() && !(pipWindow && !pipWindow.closed)) {
        abrioFlotante = await llevarAFlotante(true);
    }
    try {
        const stream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 5 }, audio: false });
        const video = document.createElement('video');
        video.srcObject = stream;
        video.muted = true;
        // Adjuntar al DOM oculto — evita que Chrome pause el video por estar fuera del viewport
        video.style.cssText = 'position:fixed;top:-1px;left:-1px;width:1px;height:1px;opacity:0;pointer-events:none;';
        document.body.appendChild(video);
        await new Promise(res => { video.onloadedmetadata = res; setTimeout(res, 3000); });
        await video.play();
        stream.getVideoTracks()[0].addEventListener('ended', () => stopCaptureSession(false));
        captureSession = {
            stream, video, active: true,
            windowName: stream.getVideoTracks()[0].label || 'Ventana seleccionada'
        };
        updateCaptureSessionBanner();
        capturaAviso('Sesión iniciada — Espacio o F9 para capturar el siguiente paso', 'success');
        if (!capturaFlotanteSoporte()) showNotification(CAPTURA_AYUDA_SIN_SOPORTE, 'warning', 8000);
        return true;
    } catch (err) {
        if (abrioFlotante && pipWindow && !pipWindow.closed) { try { pipWindow.close(); } catch (_) {} }
        if (err.name !== 'AbortError' && err.name !== 'NotAllowedError') {
            showNotification('No se pudo iniciar la captura: ' + err.message, 'error');
        }
        return false;
    }
}

/** Graba un frame del stream. Usa ImageCapture API si está disponible (más confiable). */
async function grabFrame() {
    if (!captureSession.active || !captureSession.stream) return null;
    const track = captureSession.stream.getVideoTracks()[0];
    if (!track || track.readyState !== 'live') return null;

    // ImageCapture API — más confiable en Chrome (no depende del estado del video element)
    if (typeof ImageCapture !== 'undefined') {
        try {
            const ic = new ImageCapture(track);
            const bitmap = await ic.grabFrame();
            const c = document.createElement('canvas');
            c.width = bitmap.width; c.height = bitmap.height;
            c.getContext('2d').drawImage(bitmap, 0, 0);
            bitmap.close && bitmap.close();
            return { dataURL: c.toDataURL('image/jpeg', 0.85), width: bitmap.width, height: bitmap.height };
        } catch (_) { /* fallback al video */ }
    }

    // Fallback: video element
    const v = captureSession.video;
    if (!v || !v.videoWidth) return null;
    const c = document.createElement('canvas');
    c.width = v.videoWidth; c.height = v.videoHeight;
    c.getContext('2d').drawImage(v, 0, 0);
    return { dataURL: c.toDataURL('image/jpeg', 0.85), width: v.videoWidth, height: v.videoHeight };
}

/** Detiene la sesión y limpia el stream. silent=true no muestra notificación. */
function stopCaptureSession(silent) {
    if (autoCaptureWorker) stopAutoCapture();
    if (pipWindow && !pipWindow.closed) { pipWindow.close(); pipWindow = null; }
    if (captureSession.stream) captureSession.stream.getTracks().forEach(t => t.stop());
    if (captureSession.video && captureSession.video.parentNode) {
        captureSession.video.parentNode.removeChild(captureSession.video);
    }
    captureSession = { stream: null, video: null, active: false, windowName: '' };
    updateCaptureSessionBanner();
    if (!silent) capturaAviso('Sesión de captura finalizada');
}

/**
 * Muestra un overlay flotante para que el usuario escriba una nota rápida de 1 línea.
 * Retorna una Promise<string> con la nota ingresada, o '' si el usuario saltó o se agotó
 * el tiempo sin haber escrito nada.
 */
function showQuickNoteInput(stepNumber) {
    return new Promise(resolve => {
        const overlay = document.createElement('div');
        overlay.id = 'quick-note-overlay';
        overlay.innerHTML = `
            <div class="qno-box">
                <div class="qno-header">
                    <span class="qno-title">Paso #${escUsuario(String(stepNumber).padStart(3,'0'))} — Nota rápida</span>
                    <span class="qno-timer-chip" id="qno-timer">6s</span>
                </div>
                <input type="text" id="qno-input" maxlength="180"
                       placeholder="Observación... (Enter guardar · Esc saltar)">
                <div class="qno-actions">
                    <button class="qno-btn-skip" id="qno-skip">Saltar</button>
                    <button class="qno-btn-save" id="qno-save">Guardar</button>
                </div>
            </div>`;
        // Atajo para ocultar este cuadro en las próximas capturas (se puede volver a activar en el banner o la flotante)
        const never = document.createElement('button');
        never.type = 'button'; never.id = 'qno-never'; never.className = 'qno-btn-never';
        never.textContent = 'No pedir más nota';
        overlay.querySelector('.qno-actions').prepend(never);
        document.body.appendChild(overlay);
        const input = document.getElementById('qno-input');
        input.focus();
        let remaining = 6;
        const iv = setInterval(() => {
            remaining--;
            const chip = document.getElementById('qno-timer');
            if (chip) {
                chip.textContent = remaining + 's';
                if (remaining <= 2) chip.classList.add('urgent');
            }
            if (remaining <= 0) done(input.value.trim());
        }, 1000);
        function done(val) {
            clearInterval(iv);
            const el = document.getElementById('quick-note-overlay');
            if (el) el.remove();
            resolve(val);
        }
        document.getElementById('qno-save').addEventListener('click', () => done(input.value.trim()));
        document.getElementById('qno-skip').addEventListener('click', () => done(''));
        never.addEventListener('click', () => { capturaSetPref(CAPTURA_PREF_NOTA, false); done(input.value.trim()); });
        input.addEventListener('keydown', e => {
            if (e.key === 'Enter') done(input.value.trim());
            if (e.key === 'Escape') done('');
        });
    });
}

/**
 * Captura el paso `stepNumber` del test activo.
 * Si no hay sesión abierta, abre el picker primero.
 * Si withCountdown=true, muestra 3...2...1 antes de capturar.
 */
async function captureForStep(stepNumber, withCountdown) {
    if (_captureBusy) return; // ya hay una captura en curso (Espacio/F9 repetidos, ráfaga, clic doble)
    _captureBusy = true;
    try { await _captureForStepImpl(stepNumber, withCountdown); }
    finally { _captureBusy = false; _captureDesdePip = false; _syncPipWindow(); }
}

async function _captureForStepImpl(stepNumber, withCountdown) {
    if (!activeTestId) { showNotification('Seleccioná una prueba primero', 'warning'); return; }
    // Detectar si ya había sesión activa ANTES de abrir el picker
    const track0 = captureSession.stream?.getVideoTracks()[0];
    const sessionWasActive = captureSession.active && !!track0 && track0.readyState === 'live';
    // Si la sesión ya estaba activa y hay countdown, mostrarlo ANTES de capturar
    if (withCountdown && sessionWasActive) await runCaptureCountdown(3);
    const ok = await ensureCaptureSession();
    if (!ok) return;
    if (!sessionWasActive) {
        // Sesión recién iniciada: el picker acaba de cerrarse y el SMART está en primer plano.
        // No capturar todavía — dar al usuario la oportunidad de cambiar de ventana.
        if (withCountdown) {
            // Botón ⏱: usar el countdown para que el usuario cambie de ventana y luego capturar
            await runCaptureCountdown(3);
        } else {
            // F9: la notificación de ensureCaptureSession ya indica "F9 para capturar"
            return;
        }
    }
    const frame = await grabFrame();
    if (!frame) { showNotification('No se pudo capturar el frame. Intentá de nuevo.', 'error'); return; }
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const evIdx = test.evidences.findIndex(e => e.step === stepNumber);
    if (evIdx === -1) return;
    const sizeBytes = Math.round(frame.dataURL.length * 0.75);
    await smartFillEmptyEvidence(test, evIdx, {
        data: frame.dataURL,
        size: (typeof formatBytes === 'function' ? formatBytes(sizeBytes) : Math.round(sizeBytes / 1024) + ' KB'),
        dimensions: frame.width + 'x' + frame.height,
        captureTimestamp: new Date().toISOString(),
        exif: null
    });
    _syncPipWindow();
    playShutterSound();
    flashPipWindow();
    // Solo en modo manual (no durante ráfaga automática)
    if (!autoCaptureWorker && capturaPref(CAPTURA_PREF_NOTA)) {
        const note = (_captureDesdePip && pipWindow && !pipWindow.closed)
            ? await showPipNoteInput(stepNumber)
            : await showQuickNoteInput(stepNumber);
        if (note) {
            const updatedTest = tests.find(t => t.id === activeTestId);
            if (updatedTest) {
                const ev = updatedTest.evidences.find(e => e.step === stepNumber);
                const defaultDescs = ['Evidencia pendiente', 'Paso ' + String(stepNumber).padStart(3,'0'), ''];
                if (ev && (defaultDescs.includes(ev.description || ''))) {
                    ev.description = note;
                    saveToStorage();
                    renderWorkArea();
                }
            }
        }
    }
}

/** F9 / botón manual: captura el siguiente paso vacío, o crea uno nuevo si todos están llenos. */
async function captureNextEmpty() {
    if (!activeTestId || _captureBusy) { if (!_captureBusy) _captureDesdePip = false; return; }
    const test = tests.find(t => t.id === activeTestId);
    if (!test) { _captureDesdePip = false; return; }
    let nextEmpty = test.evidences.find(e => e.isEmpty);
    if (!nextEmpty) {
        addExtraEvidenceStep(true);
        nextEmpty = test.evidences.find(e => e.isEmpty);
    }
    if (nextEmpty) await captureForStep(nextEmpty.step);
}

/** Agrega un paso de evidencia extra al final del test activo. */
function addExtraEvidenceStep(desdeCaptura) {
    if (!activeTestId) return;
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const maxStep = test.evidences.reduce((m, e) => Math.max(m, e.step), 0);
    const newStep = maxStep + 1;
    test.evidences.push(createEvidenceSlot({
        step: newStep,
        description: 'Evidencia adicional',
        operacion: '',
        resultado: '',
        timestamp: new Date().toISOString(),
        captureTimestamp: null,
        size: null,
        dimensions: null,
        testName: test.name,
        executor: executor || '',
        isEmpty: true,
        hasImage: false,
        image: null
    }));
    renderWorkArea();
    saveToStorage();
    setTimeout(() => {
        const items = document.querySelectorAll('.evidence-item');
        if (items.length) items[items.length - 1].scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 150);
    const msgPaso = 'Paso adicional agregado — paso #' + String(newStep).padStart(3, '0');
    if (desdeCaptura) capturaAviso(msgPaso); else showNotification(msgPaso);
}

/** Muestra cuenta regresiva visual N...1, luego resuelve. */
function runCaptureCountdown(seconds) {
    return new Promise(resolve => {
        let remaining = seconds;
        const overlay = document.createElement('div');
        overlay.id = 'capture-countdown-overlay';
        overlay.innerHTML = '<div class="cco-inner"><div class="cco-num" id="cco-num">' + remaining + '</div>' +
            '<div class="cco-msg">Cambiá a la ventana que querés capturar</div></div>';
        document.body.appendChild(overlay);
        const iv = setInterval(() => {
            remaining--;
            const el = document.getElementById('cco-num');
            if (el) el.textContent = remaining;
            if (remaining <= 0) { clearInterval(iv); overlay.remove(); resolve(); }
        }, 1000);
    });
}

/** Agrega (una sola vez) al banner: interruptores de nota/avisos, botón de minimizar y el rótulo del atajo. */
function _ensureBannerExtras(banner) {
    const cap = banner.querySelector('.csb-capture-now');
    if (cap) { cap.textContent = 'Capturar (Espacio)'; cap.title = 'Capturar ahora (también Espacio o F9)'; }
    if (!document.getElementById('csb-toggles')) {
        const mk = (id, texto) => {
            const b = document.createElement('button');
            b.type = 'button'; b.id = id; b.className = 'csb-toggle'; b.textContent = texto;
            return b;
        };
        const grupo = document.createElement('span');
        grupo.id = 'csb-toggles'; grupo.className = 'csb-section';
        const nota = mk('csb-nota', 'Nota');
        nota.title = 'Pedir una nota después de cada captura';
        nota.addEventListener('click', () => capturaSetPref(CAPTURA_PREF_NOTA, !capturaPref(CAPTURA_PREF_NOTA)));
        const avisos = mk('csb-avisos', 'Avisos');
        avisos.title = 'Mostrar avisos de captura (los errores se muestran siempre)';
        avisos.addEventListener('click', () => capturaSetPref(CAPTURA_PREF_AVISOS, !capturaPref(CAPTURA_PREF_AVISOS)));
        const flot = mk('csb-flot-auto', 'Flotante auto');
        flot.title = 'Abrir la barra flotante al iniciar la sesión de captura';
        flot.addEventListener('click', () => capturaSetPref(CAPTURA_PREF_FLOTANTE_AUTO, !capturaPref(CAPTURA_PREF_FLOTANTE_AUTO)));
        grupo.append(nota, avisos, flot);
        const pip = banner.querySelector('.csb-pip');
        banner.insertBefore(grupo, pip || null);
        // El botón de llevar la barra a la otra ventana va primero (es lo principal de la sesión) y una línea de ayuda debajo
        if (pip) banner.insertBefore(pip, banner.querySelector('#csb-manual'));
        const ayuda = document.createElement('div');
        ayuda.id = 'csb-ayuda'; ayuda.className = 'csb-ayuda'; ayuda.setAttribute('role', 'status'); ayuda.hidden = true;
        banner.appendChild(ayuda);
        const min = mk('csb-min', 'Minimizar');
        min.addEventListener('click', () => {
            const ahora = !banner.classList.contains('csb-minimizado');
            try { localStorage.setItem(CAPTURA_PREF_BANNER_MIN, ahora ? '1' : '0'); } catch (_) {}
            _syncCapturaToggles();
        });
        banner.insertBefore(min, banner.querySelector('.csb-stop') || null);
    }
    _syncCapturaToggles();
}

/** Refleja las preferencias (nota, avisos, banner minimizado) en el banner y en la ventana flotante. */
function _syncCapturaToggles() {
    const nota = capturaPref(CAPTURA_PREF_NOTA), avisos = capturaPref(CAPTURA_PREF_AVISOS);
    const pinta = (doc, id, rotulo, on) => {
        const b = doc.getElementById(id);
        if (!b) return;
        b.textContent = rotulo + ': ' + (on ? 'sí' : 'no');
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
    };
    pinta(document, 'csb-nota', 'Nota', nota);
    pinta(document, 'csb-avisos', 'Avisos', avisos);
    pinta(document, 'csb-flot-auto', 'Flotante auto', capturaPref(CAPTURA_PREF_FLOTANTE_AUTO));
    const banner = document.getElementById('capture-session-banner');
    if (banner) {
        let min = false;
        try { min = localStorage.getItem(CAPTURA_PREF_BANNER_MIN) === '1'; } catch (_) {}
        banner.classList.toggle('csb-minimizado', min);
        const bm = document.getElementById('csb-min');
        if (bm) { bm.textContent = min ? 'Expandir' : 'Minimizar'; bm.setAttribute('aria-expanded', min ? 'false' : 'true'); }
    }
    if (pipWindow && !pipWindow.closed) {
        pinta(pipWindow.document, 'pip-btn-nota', 'Nota', nota);
        pinta(pipWindow.document, 'pip-btn-avisos', 'Avisos', avisos);
    }
}

/** Actualiza el banner de sesión activa en la UI y sincroniza la ventana PiP si está abierta. */
function updateCaptureSessionBanner() {
    const banner = document.getElementById('capture-session-banner');
    if (!banner) return;
    if (!captureSession.active) { banner.style.display = 'none'; return; }
    banner.style.display = 'flex';
    _ensureBannerExtras(banner);
    // Barra llevada a la otra ventana: acá queda solo una tira con el botón para traerla de vuelta
    const llevada = capturaFlotanteAbierta(), soporte = capturaFlotanteSoporte();
    banner.classList.toggle('csb-llevada', llevada);
    const botonPip = banner.querySelector('.csb-pip');
    if (botonPip) {
        botonPip.textContent = llevada ? 'Traer de vuelta' : 'Llevar a la otra ventana';
        botonPip.disabled = !soporte;
        botonPip.title = !soporte ? CAPTURA_AYUDA_SIN_SOPORTE
            : (llevada ? 'Volver a mostrar la barra en Alfa' : 'Llevar esta barra a una ventana que flota sobre las demás, para capturar desde otra pantalla');
    }
    const ayuda = document.getElementById('csb-ayuda');
    if (ayuda) {
        ayuda.textContent = llevada ? 'La barra está en la ventana flotante.' : (soporte ? CAPTURA_AYUDA_LLEVAR : CAPTURA_AYUDA_SIN_SOPORTE);
        ayuda.hidden = false;
    }
    const nameEl = document.getElementById('capture-window-name');
    if (nameEl) nameEl.textContent = captureSession.windowName;
    const manualEl = document.getElementById('csb-manual');
    const autoEl = document.getElementById('csb-auto');
    if (autoCaptureWorker) {
        if (manualEl) manualEl.style.display = 'none';
        if (autoEl) autoEl.style.display = 'inline-flex';
        const iv = document.getElementById('csb-interval-val');
        const cd = document.getElementById('csb-countdown');
        if (iv) iv.textContent = autoCaptureIntervalSecs;
        if (cd) cd.textContent = autoCaptureCountdownRemaining;
    } else {
        if (manualEl) manualEl.style.display = 'inline-flex';
        if (autoEl) autoEl.style.display = 'none';
    }
    _syncPipWindow();
}

/** Sincroniza el contenido de la ventana flotante PiP con el estado actual. */
/** Sonido de obturador sintético via Web Audio API. */
function playShutterSound() {
    try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        [0, 0.045].forEach((t, i) => {
            const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.055), ctx.sampleRate);
            const data = buf.getChannelData(0);
            for (let j = 0; j < data.length; j++) {
                data[j] = (Math.random() * 2 - 1) * Math.pow(1 - j / data.length, 2);
            }
            const src = ctx.createBufferSource();
            src.buffer = buf;
            const gain = ctx.createGain();
            gain.gain.setValueAtTime(i === 0 ? 0.45 : 0.28, ctx.currentTime + t);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + t + 0.055);
            src.connect(gain);
            gain.connect(ctx.destination);
            src.start(ctx.currentTime + t);
        });
        setTimeout(() => ctx.close(), 600);
    } catch(e) {}
}

/**
 * Nota rápida DENTRO de la ventana flotante: un campo de una línea reemplaza la barra.
 * Enter = guardar, Escape o vacío = sin nota, mismo límite de 6 s que el cuadro de la página principal.
 * Devuelve Promise<string>. El texto se lee con .value y se escribe con textContent.
 */
function showPipNoteInput(stepNumber) {
    return new Promise(resolve => {
        const pd = pipWindow.document;
        const barra = pd.getElementById('pip-barra'), fila = pd.getElementById('pip-nota-fila');
        const input = pd.getElementById('pip-nota-input'), timer = pd.getElementById('pip-nota-timer');
        if (!barra || !fila || !input) { resolve(''); return; }
        input.value = '';
        pd.getElementById('pip-nota-titulo').textContent = 'Nota paso ' + String(stepNumber).padStart(3, '0');
        barra.hidden = true; fila.hidden = false;
        let restante = 6, cerrado = false;
        timer.textContent = restante + 's';
        const iv = setInterval(() => {
            restante--; timer.textContent = restante + 's';
            if (restante <= 0) done(input.value.trim());
        }, 1000);
        function done(val) {
            if (cerrado) return;
            cerrado = true;
            clearInterval(iv);
            input.removeEventListener('keydown', onKey);
            fila.hidden = true; barra.hidden = false;
            try { const b = pd.getElementById('pip-btn-capture'); if (b) b.focus(); } catch (_) {}
            resolve(val);
        }
        function onKey(e) {
            if (e.key === 'Enter') { e.preventDefault(); done(input.value.trim()); }
            else if (e.key === 'Escape') { e.preventDefault(); done(''); }
        }
        input.addEventListener('keydown', onKey);
        pd.getElementById('pip-nota-skip').onclick = () => done('');
        input.focus();
    });
}

/** Flash en la ventana PiP para confirmar que la captura se guardó (el color sale de --sv-bien, declarado en la flotante). */
function flashPipWindow() {
    if (!pipWindow || pipWindow.closed) return;
    const body = pipWindow.document.body;
    body.classList.add('flash');
    setTimeout(() => { body.classList.remove('flash'); }, 380);
    // Devolver el foco a la flotante para que Espacio siga capturando (el navegador puede ignorarlo sin gesto del usuario)
    try { pipWindow.focus(); } catch (_) {}
}

/** Sincroniza el contenido de la ventana flotante PiP con el estado actual. */
function _syncPipWindow() {
    if (!pipWindow || pipWindow.closed) return;
    const pd = pipWindow.document;
    const test = tests.find(t => t.id === activeTestId);
    const nextEmpty = test ? test.evidences.find(e => e.isEmpty) : null;
    const total = test ? test.evidences.length : 0;
    const maxStep = test ? test.evidences.reduce((m, e) => Math.max(m, e.step), 0) : 0;
    const paso = nextEmpty ? nextEmpty.step : maxStep + 1;
    const pasoEl = pd.getElementById('pip-paso');
    if (pasoEl) {
        pasoEl.textContent = !test ? 'Sin prueba' : 'Paso ' + String(paso).padStart(3, '0') + (nextEmpty ? ' / ' + total : ' (extra)');
        pasoEl.title = captureSession.windowName || 'Sesión activa';
    }
    const btnCapture = pd.getElementById('pip-btn-capture');
    const btnStopAuto = pd.getElementById('pip-btn-stop-auto');
    const btnNota = pd.getElementById('pip-btn-nota');
    const cdEl = pd.getElementById('pip-cd');
    if (autoCaptureWorker) {
        if (cdEl) { cdEl.hidden = false; cdEl.textContent = autoCaptureCountdownRemaining + 's'; }
        if (btnStopAuto) btnStopAuto.hidden = false;
        if (btnNota) btnNota.hidden = true;
    } else {
        if (cdEl) cdEl.hidden = true;
        if (btnStopAuto) btnStopAuto.hidden = true;
        if (btnNota) btnNota.hidden = false;
    }
    if (btnCapture) btnCapture.setAttribute('aria-busy', _captureBusy ? 'true' : 'false');
    _syncCapturaToggles();
}

/** Estilos de la ventana flotante (es otro documento: se declaran acá las mismas variables --sv-* de ui/tokens.css). */
const _PIP_ESTILOS = `
    :root{--sv-marino:#0b2341;--sv-marino-2:#17365e;--sv-dorado:#c8921a;--sv-superficie:#ffffff;
          --sv-sobre-marino:#dbe4f0;--sv-sobre-marino-suave:#9db0c8;--sv-bien:#17623c;--sv-error:#a3321f;
          --sv-fuente:"IBM Plex Sans","Segoe UI",system-ui,sans-serif;}
    *{box-sizing:border-box;margin:0;padding:0;font-family:var(--sv-fuente);}
    html,body{height:100%;}
    body{background:var(--sv-marino);color:var(--sv-sobre-marino);display:flex;flex-direction:column;
         justify-content:center;gap:5px;padding:5px 8px;user-select:none;transition:background .08s;overflow:hidden;}
    body.flash{background:var(--sv-bien);}
    .fila{display:flex;align-items:center;gap:8px;min-height:0;}
    #pip-btn-capture{flex:1;height:32px;font-size:14px;font-weight:600;background:var(--sv-dorado);
         color:var(--sv-marino);border:2px solid var(--sv-dorado);border-radius:6px;cursor:pointer;white-space:nowrap;}
    #pip-btn-capture:hover{background:var(--sv-superficie);border-color:var(--sv-superficie);}
    #pip-paso{font-size:13px;font-weight:600;color:var(--sv-sobre-marino);white-space:nowrap;}
    #pip-cd{font-size:13px;font-weight:600;color:var(--sv-dorado);}
    .chico{flex:1;height:22px;font-size:13px;font-weight:500;background:transparent;color:var(--sv-sobre-marino);
         border:1px solid var(--sv-sobre-marino-suave);border-radius:5px;cursor:pointer;white-space:nowrap;padding:0 4px;}
    .chico:hover{background:var(--sv-marino-2);color:var(--sv-superficie);}
    .chico[aria-pressed="true"]{border-color:var(--sv-sobre-marino);}
    .chico[aria-pressed="false"]{opacity:.8;}
    button:focus-visible{outline:2px solid var(--sv-superficie);outline-offset:2px;}
    #pip-nota-fila{display:flex;flex-direction:column;gap:4px;}
    #pip-nota-titulo{flex:1;font-size:13px;font-weight:600;color:var(--sv-sobre-marino);}
    #pip-nota-timer{font-size:13px;font-weight:600;color:var(--sv-dorado);}
    #pip-nota-skip{flex:0 0 auto;padding:0 8px;}
    #pip-nota-input{width:100%;height:28px;font-size:13px;padding:0 8px;border-radius:5px;border:1px solid var(--sv-sobre-marino-suave);
         background:var(--sv-superficie);color:var(--sv-marino);user-select:text;}
    [hidden]{display:none !important;}
`;

// --- Ventana flotante (Document Picture-in-Picture) ---
// El navegador solo deja abrirla desde el documento de nivel superior. La clasica corre a veces dentro de un iframe
// (marco nuevo, app.html): ahi le pide al marco que la abra (mensaje del mismo origen) y el marco se la entrega con
// SVCaptura.adoptarFlotante. Fuera del marco la abre ella misma. Los clics de la barra los atiende siempre la clasica.
const CAPTURA_MOTIVOS_FLOTANTE = ['sin-soporte', 'sin-gesto', 'clasica', 'error', 'sin-respuesta'];
const CAPTURA_AYUDA_SIN_SOPORTE = 'Tu navegador no permite la barra flotante. Usá Chrome o Edge, o la ráfaga automática.';
const CAPTURA_AYUDA_LLEVAR = "Para capturar desde otra ventana, tocá 'Llevar a la otra ventana'";

function capturaFlotanteSoporte() {
    return 'documentPictureInPicture' in window;
}
function capturaEnMarco() {
    try { return window.parent !== window; } catch (_) { return false; }
}
function capturaFlotanteAbierta() {
    return !!(pipWindow && !pipWindow.closed);
}

/** Pide al marco (documento de nivel superior) que abra la flotante. Resuelve {ok, motivo}. */
function _pedirFlotanteAlMarco() {
    return new Promise(resolve => {
        let reloj = null;
        const alMensaje = (e) => {
            if (e.origin !== window.location.origin || e.source !== window.parent) return;
            const d = e.data;
            if (!d || d.sv !== 'captura-flotante-resultado') return;
            window.removeEventListener('message', alMensaje);
            clearTimeout(reloj);
            resolve({ ok: d.ok === true, motivo: CAPTURA_MOTIVOS_FLOTANTE.includes(d.motivo) ? d.motivo : 'error' });
        };
        window.addEventListener('message', alMensaje);
        reloj = setTimeout(() => { window.removeEventListener('message', alMensaje); resolve({ ok: false, motivo: 'sin-respuesta' }); }, 4000);
        try { window.parent.postMessage({ sv: 'captura-flotante', accion: 'abrir' }, window.location.origin); }
        catch (_) { window.removeEventListener('message', alMensaje); clearTimeout(reloj); resolve({ ok: false, motivo: 'error' }); }
    });
}

/**
 * Lleva la barra a la ventana flotante. automatico=true: intento al iniciar la sesión (si no se puede, deja la
 * ayuda de una línea en la barra en vez de un aviso). Devuelve true si la flotante quedó abierta.
 */
async function llevarAFlotante(automatico) {
    if (!capturaFlotanteSoporte()) {
        if (!automatico) showNotification(CAPTURA_AYUDA_SIN_SOPORTE, 'warning');
        return false;
    }
    if (capturaFlotanteAbierta()) { try { pipWindow.focus(); } catch (_) {} return true; }
    let r;
    try {
        if (capturaEnMarco()) r = await _pedirFlotanteAlMarco();
        else { adoptarFlotante(await window.documentPictureInPicture.requestWindow({ width: 260, height: 70 })); r = { ok: true, motivo: '' }; }
    } catch (e) {
        r = { ok: false, motivo: e && e.name === 'NotAllowedError' ? 'sin-gesto' : 'error' };
    }
    const abierta = r.ok && capturaFlotanteAbierta();
    if (!abierta) {
        if (!automatico) showNotification('No se pudo abrir la barra flotante (' + (r.motivo || 'error') + '). Probá de nuevo con el botón.', 'warning');
    }
    updateCaptureSessionBanner();
    return abierta;
}

/** Botón del banner: lleva la barra a la otra ventana, o la trae de vuelta si ya está allá. */
async function openCapturePiP() {
    if (capturaFlotanteAbierta()) { try { pipWindow.close(); } catch (_) {} pipWindow = null; updateCaptureSessionBanner(); return; }
    if (!captureSession.active) {
        // Antes de iniciar la sesión no hay nada que llevar: se inicia (selector de pantalla) y la flotante se abre en el mismo gesto
        showNotification('Abrí una sesión de captura primero', 'warning');
        return;
    }
    await llevarAFlotante(false);
}

/** Dibuja la barra dentro de la ventana flotante recibida y engancha sus botones. Devuelve true si la adoptó. */
function adoptarFlotante(pip) {
    // Solo se adopta la ventana flotante real del navegador (la que figura en documentPictureInPicture.window)
    let real = null;
    try { real = (capturaEnMarco() ? window.parent : window).documentPictureInPicture.window; } catch (_) { real = null; }
    if (!pip || pip.closed || !real || real !== pip) return false;
    if (pipWindow === pip) return true;

    const estilo = pip.document.createElement('style');
    estilo.textContent = _PIP_ESTILOS;
    pip.document.head.appendChild(estilo);

    // Plantilla fija, sin datos del usuario (el nombre de la ventana y los pasos se escriben con textContent)
    pip.document.body.innerHTML = `
        <div id="pip-barra">
        <div class="fila">
            <button id="pip-btn-capture" type="button" title="Capturar ahora (Espacio o F9)">Capturar (Espacio)</button>
            <span id="pip-cd" hidden></span>
            <span id="pip-paso"></span>
        </div>
        <div class="fila">
            <button id="pip-btn-nota" class="chico" type="button" title="Pedir una nota después de cada captura"></button>
            <button id="pip-btn-stop-auto" class="chico" type="button" hidden>Parar</button>
            <button id="pip-btn-avisos" class="chico" type="button" title="Mostrar avisos de captura (los errores se muestran siempre)"></button>
            <button id="pip-btn-close" class="chico" type="button" title="Terminar la sesión de captura">Terminar</button>
        </div>
        </div>
        <div id="pip-nota-fila" hidden>
            <div class="fila">
                <span id="pip-nota-titulo"></span>
                <span id="pip-nota-timer"></span>
                <button id="pip-nota-skip" class="chico" type="button">Sin nota</button>
            </div>
            <input id="pip-nota-input" type="text" maxlength="180" placeholder="Nota (Enter guarda, Esc salta)">
        </div>
    `;

    // La captura la pidió la flotante: la nota se pide allí (no en la página principal, que queda detrás de la otra ventana)
    pip.document.getElementById('pip-btn-capture').addEventListener('click', () => { _captureDesdePip = true; captureNextEmpty(); });
    pip.document.getElementById('pip-btn-nota').addEventListener('click', () => capturaSetPref(CAPTURA_PREF_NOTA, !capturaPref(CAPTURA_PREF_NOTA)));
    pip.document.getElementById('pip-btn-avisos').addEventListener('click', () => capturaSetPref(CAPTURA_PREF_AVISOS, !capturaPref(CAPTURA_PREF_AVISOS)));
    pip.document.getElementById('pip-btn-stop-auto').addEventListener('click', () => stopAutoCapture());
    // Terminar: cierra la flotante y la sesión de captura (el compartir de pantalla se corta)
    pip.document.getElementById('pip-btn-close').addEventListener('click', () => stopCaptureSession());
    // Espacio / F9 con el foco en la flotante
    pip.document.addEventListener('keydown', (e) => { capturaManejarTecla(e, true); });
    // En un botón, Espacio hace clic al soltar: se anula para que no capture dos veces
    pip.document.addEventListener('keyup', (e) => { if (e.key === ' ') e.preventDefault(); });
    // Cerrada con su X (o por código): la barra vuelve a esta página y la sesión sigue
    pip.addEventListener('pagehide', () => { if (pipWindow === pip) pipWindow = null; updateCaptureSessionBanner(); });

    pipWindow = pip;
    _syncPipWindow();
    updateCaptureSessionBanner();
    return true;
}
// Lo usa el marco (ui/captura-flotante.js) para entregar la flotante que abrió desde el documento de nivel superior
window.SVCaptura = { adoptarFlotante: adoptarFlotante };

/** Inicia ráfaga: captura automática cada intervalSeconds segundos usando Web Worker (no se throttlea en background). */
function startAutoCapture(intervalSeconds) {
    autoCaptureIntervalSecs = intervalSeconds;
    autoCaptureCountdownRemaining = intervalSeconds;
    ensureCaptureSession().then(ok => {
        if (!ok) return;
        if (autoCaptureWorker) { autoCaptureWorker.postMessage('stop'); autoCaptureWorker.terminate(); }
        const blob = new Blob([_AUTO_CAPTURE_WORKER_SRC], { type: 'application/javascript' });
        const url = URL.createObjectURL(blob);
        autoCaptureWorker = new Worker(url);
        URL.revokeObjectURL(url);
        autoCaptureWorker.onmessage = async () => {
            autoCaptureCountdownRemaining--;
            updateCaptureSessionBanner();
            if (autoCaptureCountdownRemaining <= 0) {
                autoCaptureCountdownRemaining = autoCaptureIntervalSecs;
                const test = tests.find(t => t.id === activeTestId);
                if (!test) { stopAutoCapture(); return; }
                if (_captureBusy) return;
                let nextEmpty = test.evidences.find(e => e.isEmpty);
                if (!nextEmpty) {
                    addExtraEvidenceStep(true);
                    nextEmpty = test.evidences.find(e => e.isEmpty);
                }
                if (nextEmpty) await captureForStep(nextEmpty.step);
            }
        };
        autoCaptureWorker.postMessage('start');
        updateCaptureSessionBanner();
    });
}

/** Detiene ráfaga automática y vuelve a modo manual. */
function stopAutoCapture() {
    if (autoCaptureWorker) {
        autoCaptureWorker.postMessage('stop');
        autoCaptureWorker.terminate();
        autoCaptureWorker = null;
    }
    updateCaptureSessionBanner();
}

/**
 * SHA-256 (hex) de los bytes de un data URI (sin fetch: la política de seguridad del sitio no lo permite).
 * Devuelve null si no se puede calcular (formato no base64 o sin crypto.subtle).
 */
async function sha256DeDataUri(uri) {
    try {
        if (typeof uri !== 'string' || !uri.startsWith('data:') || !window.crypto || !window.crypto.subtle) return null;
        const i = uri.indexOf(',');
        if (i < 0 || !/;base64$/i.test(uri.slice(0, i))) return null;
        const bin = atob(uri.slice(i + 1));
        const bytes = new Uint8Array(bin.length);
        for (let k = 0; k < bin.length; k++) bytes[k] = bin.charCodeAt(k);
        const h = new Uint8Array(await window.crypto.subtle.digest('SHA-256', bytes));
        return Array.from(h).map(x => x.toString(16).padStart(2, '0')).join('');
    } catch (_) { return null; }
}
window.sha256DeDataUri = sha256DeDataUri;

/** SHA-256 (hex) de un texto (UTF-8). null si no hay crypto.subtle. */
async function sha256DeTexto(texto) {
    try {
        if (!window.crypto || !window.crypto.subtle) return null;
        const h = new Uint8Array(await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(String(texto))));
        return Array.from(h).map(x => x.toString(16).padStart(2, '0')).join('');
    } catch (_) { return null; }
}
window.sha256DeTexto = sha256DeTexto;

// Miniatura de una captura para la hoja de contactos del AEX (lado mayor 480 px, JPEG 0,70): el anexo ya no incrusta la captura grande
// (esa vive en el informe de pruebas), solo esto. Devuelve null si no se puede decodificar (el anexo cae a la captura completa).
const AEX_MINIATURA_LADO = 480;
const AEX_MINIATURA_CALIDAD = 0.70;
async function miniaturaDeEvidencia(dataUri) {
    try {
        if (typeof dataUri !== 'string' || !/^data:image\/(png|jpeg|jpg|webp)/i.test(dataUri)) return null;
        const i = dataUri.indexOf(',');
        const mime = dataUri.slice(5, dataUri.indexOf(';'));
        const bin = atob(dataUri.slice(i + 1)); const arr = new Uint8Array(bin.length);
        for (let k = 0; k < bin.length; k++) arr[k] = bin.charCodeAt(k);
        if (typeof createImageBitmap === 'function' && typeof OffscreenCanvas === 'function') {
            const bmp = await createImageBitmap(new Blob([arr], { type: mime }));
            const esc = Math.min(1, AEX_MINIATURA_LADO / Math.max(bmp.width, bmp.height));
            const w = Math.max(1, Math.round(bmp.width * esc)), h = Math.max(1, Math.round(bmp.height * esc));
            const oc = new OffscreenCanvas(w, h); const g = oc.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h); g.drawImage(bmp, 0, 0, w, h);
            bmp.close && bmp.close();
            const blob = await oc.convertToBlob({ type: 'image/jpeg', quality: AEX_MINIATURA_CALIDAD });
            return await new Promise((ok, mal) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = mal; r.readAsDataURL(blob); });
        }
        return await new Promise((resolve) => {
            const im = new Image();
            im.onload = () => {
                try {
                    const esc = Math.min(1, AEX_MINIATURA_LADO / Math.max(im.naturalWidth, im.naturalHeight));
                    const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(im.naturalWidth * esc)); c.height = Math.max(1, Math.round(im.naturalHeight * esc));
                    const g = c.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(im, 0, 0, c.width, c.height);
                    resolve(c.toDataURL('image/jpeg', AEX_MINIATURA_CALIDAD));
                } catch (_) { resolve(null); }
            };
            im.onerror = () => resolve(null);
            im.src = dataUri;
        });
    } catch (_) { return null; }
}
window.miniaturaDeEvidencia = miniaturaDeEvidencia;

// SHA-256 de la captura ORIGINAL (los bytes del archivo o del pegado, antes de la reducción de compressImage), por imagen
// guardada. saveToStorage lo copia a evidence.sha256Original, que viaja con la evidencia (sesión, snapshot, exportación).
const _hashOriginalPorImagen = new Map();
function _recordarHashOriginal(dataUriGuardada, hex) {
    if (!hex || typeof dataUriGuardada !== 'string') return;
    if (_hashOriginalPorImagen.size >= 400) _hashOriginalPorImagen.delete(_hashOriginalPorImagen.keys().next().value);
    _hashOriginalPorImagen.set(dataUriGuardada, hex);
}
function _sellarHashOriginal(evidence) {
    if (!evidence || !evidence.image) return;
    const h = _hashOriginalPorImagen.get(evidence.image);
    if (h) evidence.sha256Original = h;
}

/**
 * Comprimir imagen usando Canvas
 */
function compressImage(img, callback, sourceType = 'unknown') {
    // Huella de los bytes originales (img.src es el data URI del archivo tal como llegó), calculada en paralelo.
    const _huellaOrig = sha256DeDataUri(img && img.src);
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');

    // Detectar tipo de imagen
    const isLargePhoto = img.width > 2000 || img.height > 2000;
    const isScreenshot = sourceType === 'paste' || (!isLargePhoto);

    // Configuración según tipo
    let maxDimension, quality, label;

    if (isScreenshot) {
        // CAPTURAS DE PANTALLA: Máxima calidad, casi sin compresión
        maxDimension = 1920;
        quality = 0.95;  // Alta calidad (antes: 0.85)
        label = 'Captura de pantalla - ALTA CALIDAD';
    } else {
        // FOTOS DE ARCHIVO: Compresión ligera, buena calidad
        maxDimension = 1600;
        quality = 0.80;  // Buena calidad (antes: 0.60)
        label = 'Foto de archivo - Compresión ligera';
    }

    // Calcular dimensiones manteniendo aspect ratio
    let width = img.width;
    let height = img.height;
    const originalSize = `${width}x${height}`;

    if (width > maxDimension || height > maxDimension) {
        if (width > height) {
            height = Math.round((height / width) * maxDimension);
            width = maxDimension;
        } else {
            width = Math.round((width / height) * maxDimension);
            height = maxDimension;
        }
    }

    canvas.width = width;
    canvas.height = height;

    // Dibujar imagen redimensionada con suavizado MÁXIMO
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(img, 0, 0, width, height);

    // Capturas de pantalla: PNG SIN PÉRDIDA (con texto pesa menos que un JPEG de calidad 0,95 y no deja artefactos;
    // el servidor lo comprime una sola vez, sin pérdida, al recibirlo). Fotos, o un PNG demasiado grande: JPEG.
    const PNG_MAX_BYTES = 1.6 * 1024 * 1024;
    const entregar = (blob) => {
        const reader = new FileReader();
        reader.onload = function (e) {
            _huellaOrig.then((hex) => { _recordarHashOriginal(e.target.result, hex); callback(e.target.result, blob.size); });
        };
        reader.readAsDataURL(blob);
    };
    const comoJpeg = () => canvas.toBlob((blob) => entregar(blob), 'image/jpeg', quality);
    if (isScreenshot) {
        canvas.toBlob((blob) => {
            if (blob && blob.type === 'image/png' && blob.size <= PNG_MAX_BYTES) entregar(blob);
            else comoJpeg();
        }, 'image/png');
    } else {
        comoJpeg();
    }
}

/**
 * Formatear bytes a KB/MB
 */
function formatBytes(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

/**
 * Formatear fecha/hora en formato 24hs (DD/MM/AAAA HH:MM:SS)
 * @param {string|Date} dateInput - Fecha en formato ISO o Date object
 * @returns {string} - Fecha formateada
 */
function formatDateTime24h(dateInput) {
    if (!dateInput) return '\u2014';

    try {
        const date = dateInput instanceof Date ? dateInput : new Date(dateInput);
        if (isNaN(date.getTime())) return '\u2014';   // fecha invalida: nunca «NaN/NaN/NaN»

        const day = String(date.getDate()).padStart(2, '0');
        const month = String(date.getMonth() + 1).padStart(2, '0');
        const year = date.getFullYear();

        const hours = String(date.getHours()).padStart(2, '0');
        const minutes = String(date.getMinutes()).padStart(2, '0');
        const seconds = String(date.getSeconds()).padStart(2, '0');

        return `${day}/${month}/${year} ${hours}:${minutes}:${seconds}`;
    } catch (e) {
    // //         console.error('Error formateando fecha:', e);
        return '\u2014';
    }
}

/**
 * Mostrar modal de descripción
 */
function showDescriptionModal() {
    // Mostrar preview de la imagen
    const preview = document.getElementById('imagePreview');
    if (preview && pendingImage.data) {
        preview.innerHTML = `<img src="${escapeHtml(pendingImage.data)}" alt="Preview" style="width: 100%; display: block;">`;
    }

    // Mostrar metadatos del archivo si existen
    const metadataSection = document.getElementById('fileMetadataSection');
    if (pendingImage.exif) {
        metadataSection.style.display = 'block';

        // Nombre de archivo
        document.getElementById('metaFileName').textContent =
            pendingImage.exif.originalFileName || '-';

        // Ruta relativa (si existe)
        document.getElementById('metaFilePath').textContent =
            pendingImage.exif.relativePath || 'Archivo único (sin ruta)';

        // Fecha de captura EXIF
        document.getElementById('metaCaptureDate').textContent =
            pendingImage.exif.captureDate ? formatDateTime24h(pendingImage.exif.captureDate) : '-';

        // Cámara
        const camera = pendingImage.exif.cameraModel
            ? `${pendingImage.exif.cameraMake || ''} ${pendingImage.exif.cameraModel}`.trim()
            : '-';
        document.getElementById('metaCamera').textContent = camera;
    } else {
        // Ocultar sección si no hay metadatos
        metadataSection.style.display = 'none';
    }

    // Limpiar campos
    document.getElementById('evidenceDescription').value = '';
    document.getElementById('evidenceResultado').value = '';   // sin selección: hay que elegir el resultado

    // Datos de prueba: pre-poblar con últimos valores usados (sticky entre capturas)
    // — el validador suele hacer 5-10 capturas seguidas con el mismo usuario/rol.
    // El TC NO se pregunta acá: viene del test activo (test.tcId).
    const lastCtx = getLastTestDataContext();
    const usuarioInput = document.getElementById('evidenceUsuarioPrueba');
    const rolInput = document.getElementById('evidenceRolPrueba');
    const criterioInput = document.getElementById('evidenceCriterioRef');
    if (usuarioInput) usuarioInput.value = lastCtx.usuarioPrueba || '';
    if (rolInput) rolInput.value = lastCtx.rolPrueba || '';
    // criterio NO es sticky — cambia por captura, así que parto del campo vacío
    if (criterioInput) criterioInput.value = '';

    // Refrescar datalists con valores recientes
    refreshTestDataDatalists();

    // Mostrar modal
    showModal('modalDescription');
}

/**
 * Confirmar evidencia y guardarla
 */
async function confirmEvidence() {
    if (!activeTestId || !pendingImage.data) {
        showNotification('Error: No hay imagen pendiente', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);
    if (!test) {
        showNotification('Error: Prueba no encontrada', 'error');
        return;
    }
    // Si esto va a insertar ANTES de un paso existente, renumberSteps corre más abajo --
    // reparar primero cualquier evidencia de este test sin uid (ver nota junto a
    // ensureTestEvidenceUidsMigrated).
    if (insertBeforeIndex !== null) await ensureTestEvidenceUidsMigrated(test);

    // Bloquear si finalizado en cualquier nivel del cascade
    if (isTestLocked(test)) {
        showNotification(`No se pueden agregar evidencias — ${lockReasonForTest(test)}`, 'error');
        return;
    }

    const description = document.getElementById('evidenceDescription').value.trim();
    const operacion = document.getElementById('evidenceOperacion').value.trim();
    const resultado = document.getElementById('evidenceResultado').value;

    // Datos de prueba: usuario y rol cambian por captura, TC se hereda del test, criterio es manual.
    const usuarioPrueba = (document.getElementById('evidenceUsuarioPrueba')?.value || '').trim();
    const rolPrueba = (document.getElementById('evidenceRolPrueba')?.value || '').trim();
    const criterioRef = (document.getElementById('evidenceCriterioRef')?.value || '').trim();
    // TC asociado se deriva del test activo (configurado al crear/editar el test).
    const testCaseRef = (test.tcId || '').trim();

    if (!description) {
        drpAlert('La descripcion es obligatoria', 'Campo requerido', 'warning');
        return;
    }

    if (!operacion) {
        drpAlert('La operacion/funcion probada es obligatoria', 'Campo requerido', 'warning');
        return;
    }
    if (!resultado) {
        drpAlert('Elegí el resultado del paso: no se supone ninguno', 'Campo requerido', 'warning');
        return;
    }
    // Calcular siguiente paso
    const nextStep = test.evidences.length + 1;

    // Crear evidencia
    const evidence = createEvidenceSlot({
        step: insertBeforeIndex !== null ? insertBeforeIndex + 1 : nextStep,
        image: pendingImage.data,
        description: description,
        operacion: operacion,
        resultado: resultado,
        // Datos de prueba (opcionales — vacíos si no aplican, ej. tests de infraestructura)
        usuarioPrueba: usuarioPrueba,
        rolPrueba: rolPrueba,
        testCaseRef: testCaseRef,        // heredado del test (test.tcId) — puede estar vacío
        criterioRef: criterioRef,         // criterio/paso dentro del TC — manual por captura
        timestamp: new Date().toISOString(),
        captureTimestamp: pendingImage.captureTimestamp,
        size: pendingImage.size,
        dimensions: pendingImage.dimensions,
        testName: test.name,
        executor: executor || document.getElementById('ejecutor').value.trim(),
        isEmpty: false,
        // Metadatos EXIF (si existen)
        exif: pendingImage.exif || null
    });

    // Memorizar usuario/rol/criterio para autocompletado en próximas capturas
    rememberTestUserRoleUsage(usuarioPrueba, rolPrueba, criterioRef);

    // Insertar evidencia
    if (insertBeforeIndex !== null) {
        // Insertar ANTES de un paso específico
        test.evidences.splice(insertBeforeIndex, 0, evidence);
        renumberSteps(test);
        insertBeforeIndex = null;
    } else {
        // Agregar al final
        test.evidences.push(evidence);
    }

    // La imagen se guarda en el navegador y se sube al servidor ya (saveToStorage solo la guarda local, sin subir).
    // Si la subida falla queda en la cola de reintentos (saveImageToDB).
    try { saveImageToDB(evidenceImageKey(test, evidence), evidence.image).catch(() => {}); } catch (_) { /* queda local */ }

    // Limpiar pendingImage
    pendingImage = {
        data: null,
        size: null,
        dimensions: null,
        captureTimestamp: null
    };

    // Cerrar modal y renderizar
    closeModal('modalDescription');
    renderWorkArea();
    renderTests(); // Actualizar contador
    saveToStorage();

    showNotification('Evidencia agregada correctamente');
}

/**
 * Extraer metadatos EXIF de una imagen
 * @param {File} file - Archivo de imagen
 * @param {Function} callback - Callback con los metadatos extraídos
 */
function extractEXIFMetadata(file, callback) {
    const reader = new FileReader();

    reader.onload = function (e) {
        const img = new Image();

        img.onload = function () {
            // Extraer datos EXIF usando librería EXIF.js
            EXIF.getData(img, function () {
                const exifData = {
                    // Nombre original del archivo
                    originalFileName: file.name,

                    // Ruta relativa (solo disponible si se sube carpeta completa)
                    relativePath: file.webkitRelativePath || null,

                    // Fecha de captura original (si existe)
                    dateTimeOriginal: EXIF.getTag(this, 'DateTimeOriginal') || null,

                    // Fecha de digitalización
                    dateTimeDigitized: EXIF.getTag(this, 'DateTimeDigitized') || null,

                    // Modelo de cámara
                    cameraMake: EXIF.getTag(this, 'Make') || null,
                    cameraModel: EXIF.getTag(this, 'Model') || null,

                    // GPS (si existe)
                    gpsLatitude: EXIF.getTag(this, 'GPSLatitude') || null,
                    gpsLongitude: EXIF.getTag(this, 'GPSLongitude') || null,

                    // Orientación
                    orientation: EXIF.getTag(this, 'Orientation') || 1,

                    // Tamaño del archivo
                    fileSize: file.size,

                    // Tipo MIME
                    mimeType: file.type
                };

                // Convertir fecha EXIF (formato: "2024:12:25 14:30:00") a ISO
                if (exifData.dateTimeOriginal) {
                    try {
                        const exifDate = exifData.dateTimeOriginal.replace(/^(\d{4}):(\d{2}):(\d{2})/, '$1-$2-$3');
                        exifData.captureDate = new Date(exifDate).toISOString();
                    } catch (e) {
    // //                         console.warn('Error parseando fecha EXIF:', e);
                        exifData.captureDate = null;
                    }
                }

                // console.log('📋 Metadatos EXIF extraídos:', {
                //     archivo: exifData.originalFileName,
                //     ruta: exifData.relativePath || 'No disponible (archivo único)',
                //     fechaCaptura: exifData.captureDate || 'No disponible',
                //     camara: exifData.cameraModel || 'Desconocida'
                // });

                callback(exifData);
            });
        };

        img.src = e.target.result;
    };

    reader.readAsDataURL(file);
}

/**
 * Manejar upload de archivo de imagen
 */
function handleImageUpload(file) {
    if (!activeTestId) {
        showNotification('Selecciona una prueba primero', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);


    if (!file.type.startsWith('image/')) {
        showNotification('El archivo no es una imagen', 'error');
        return;
    }

    // //     console.log('Imagen cargada desde archivo:', file.name, file.size, 'bytes');

    // Extraer metadatos EXIF primero
    extractEXIFMetadata(file, (exifData) => {
        const reader = new FileReader();
        reader.onload = function (e) {
            const img = new Image();
            img.onload = function () {
                // Comprimir antes de guardar
                compressImage(img, (compressedDataURL, compressedSize) => {
                    // Guardar en pendingImage con metadatos EXIF
                    pendingImage = {
                        data: compressedDataURL,
                        size: formatBytes(compressedSize),
                        dimensions: `${img.width}x${img.height}`,
                        captureTimestamp: exifData.captureDate || '',   // sin fecha de captura en el archivo: queda vacía (la de carga va en `timestamp`)
                        // Metadatos EXIF
                        exif: {
                            originalFileName: exifData.originalFileName,
                            captureDate: exifData.captureDate,
                            cameraMake: exifData.cameraMake,
                            cameraModel: exifData.cameraModel,
                            fileSize: exifData.fileSize,
                            mimeType: exifData.mimeType
                        }
                    };

                    // Mostrar modal de descripción
                    showDescriptionModal();
                }, 'file');
            };
            img.src = e.target.result;
        };
        reader.readAsDataURL(file);
    });
}

/**
 * Manejar múltiples imágenes
 */
function handleMultipleImages(files) {
    if (!activeTestId) {
        showNotification('Selecciona una prueba primero', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;


    // console.log(`📁 Procesando ${files.length} imágenes...`);
    showNotification(`Cargando ${files.length} imágenes...`);

    let processedCount = 0;
    let errorCount = 0;

    function processNext(index) {
        if (index >= files.length) {
            // Todas procesadas
            renderWorkArea();
            saveToStorage();
            showNotification(`✓ ${processedCount} imágenes agregadas${errorCount > 0 ? ` (${errorCount} errores)` : ''}`);
    // //             console.log(`✓ Upload masivo completado: ${processedCount}/${files.length}`);
            return;
        }

        const file = files[index];

        // Validar que sea imagen
        if (!file.type.startsWith('image/')) {
    // //             console.warn(`Archivo omitido (no es imagen): ${file.name}`);
            errorCount++;
            processNext(index + 1);
            return;
        }

        // Extraer metadatos EXIF para cada imagen
        extractEXIFMetadata(file, (exifData) => {
            const reader = new FileReader();

            reader.onload = function (e) {
                const img = new Image();

                img.onload = function () {
                    compressImage(img, (compressedDataURL, compressedSize) => {
                        const evidence = createEvidenceSlot({
                            step: test.evidences.length + 1,
                            image: compressedDataURL,
                            description: `${file.name}`,
                            resultado: '',
                            timestamp: new Date().toISOString(),
                            captureTimestamp: exifData.captureDate || '',   // sin fecha de captura en el archivo: queda vacía (la de carga va en `timestamp`)
                            size: formatBytes(compressedSize),
                            dimensions: `${img.width}x${img.height}`,
                            testName: test.name,
                            executor: executor || document.getElementById('ejecutor').value.trim(),
                            isEmpty: false,
                            // Metadatos EXIF
                            exif: {
                                originalFileName: exifData.originalFileName,
                                relativePath: exifData.relativePath,
                                captureDate: exifData.captureDate,
                                cameraMake: exifData.cameraMake,
                                cameraModel: exifData.cameraModel
                            }
                        });

                        test.evidences.push(evidence);
                        processedCount++;

    // //                         console.log(`✓ Imagen ${processedCount}/${files.length}: ${file.name}${exifData.relativePath ? ` (${exifData.relativePath})` : ''}`);

                        // Procesar siguiente
                        processNext(index + 1);
                    }, 'file');
                };

                img.onerror = function () {
    // //                     console.error(`Error cargando imagen: ${file.name}`);
                    errorCount++;
                    processNext(index + 1);
                };

                img.src = e.target.result;
            };

            reader.readAsDataURL(file);
        });
    }

    // Iniciar procesamiento
    processNext(0);
}

/**
 * Renumerar pasos después de inserción/eliminación
 */
function renumberSteps(test) {
    test.evidences.forEach((evidence, index) => {
        evidence.step = index + 1;
    });
}

/* ====================================================================
   Identidad estable de evidencia (2026-10-07) -- hasta acá la clave de
   almacenamiento de cada foto (IndexedDB Y servidor) era
   `${test.id}_evidence_${evidence.step}` -- pero `step` es la POSICIÓN de la
   evidencia en el array, no un identificador. Cada borrado/reordenamiento
   llama a renumberSteps() y reescribe el step de TODAS las evidencias
   restantes sin mover la foto que ya está guardada bajo la clave vieja --
   resultado: la evidencia que pasa a tener el step de una borrada no
   encuentra nada ("no levanta"), y la que pasa a tener el step de otra
   encuentra la foto ajena ("se pisan"). Mismo problema en _pollTestExecutions
   (emparejaba por step entre sesiones).

   `evidence.uid` es la clave real ahora: se asigna UNA sola vez al crear la
   evidencia y nunca cambia, pase lo que pase con su step. Las 3 funciones de
   abajo son el único lugar que debe tocar la clave de almacenamiento --
   ningún otro call-site debe volver a interpolar `.step` en un ID de imagen.
   ==================================================================== */

/** ID estable, mismo estilo que los test.id ya existentes (`'test_' + Date.now() + ...`). */
function _generateEvidenceUid() {
    return 'ev_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
}

/**
 * Fábrica única para un objeto evidencia nuevo -- asigna `uid` siempre (nunca
 * se vuelve a tocar después), `step` lo sigue decidiendo cada caller como
 * hasta ahora (overrides.step). Reemplaza los ~9 sitios que armaban el
 * objeto a mano con un `step:` suelto.
 */
function createEvidenceSlot(overrides) {
    return Object.assign({ uid: _generateEvidenceUid() }, overrides);
}

/**
 * Clave de almacenamiento estable para la foto de esta evidencia. Si todavía
 * no tiene `uid` (evidencia serializada ANTES de este fix, cargada de
 * localStorage/IndexedDB/servidor), se lo asigna acá mismo -- lazy, sin
 * necesitar una migración masiva aparte: cualquier evidencia vieja queda
 * compatible la primera vez que se toca.
 */
// ¿La prueba no admite cambios? (ella, su carpeta, su protocolo o el proyecto están finalizados)
function _pruebaCongelada(test) {
    try {
        if (!test) return false;
        if (test.finalized) return true;
        if (typeof projectData !== 'undefined' && projectData && projectData.finalized) return true;
        const g = (typeof groups !== 'undefined' ? groups : []).find((x) => x.id === test.groupId);
        if (g && g.finalized) return true;
        const pr = g && typeof getProtocolOfGroup === 'function' ? getProtocolOfGroup(g) : null;
        return !!(pr && pr.finalized);
    } catch (_) { return false; }
}
// Mensaje de por qué una prueba no admite evidencias nuevas (ella, su carpeta, su protocolo o el proyecto finalizados), o null.
function _motivoBloqueoPrueba(test) {
    if (!test) return null;
    if (test.finalized) return 'Prueba finalizada — no se pueden agregar evidencias';
    const g = groups.find((x) => x.id === test.groupId);
    const pr = g ? getProtocolOfGroup(g) : null;
    if ((g && g.finalized) || (pr && pr.finalized) || (projectData && projectData.finalized)) {
        const razon = (projectData && projectData.finalized) ? 'proyecto' : (pr && pr.finalized) ? 'protocolo' : 'carpeta';
        return `Bloqueado: ${razon} finalizado`;
    }
    return null;
}
function evidenceImageKey(test, evidence) {
    // En una prueba finalizada (o de carpeta/protocolo/proyecto finalizado) no se le inventa uid a una evidencia vieja: sería un
    // cambio en algo que el servidor no admite que cambie. Se usa la clave de siempre (por paso), que es donde está la imagen.
    if (!evidence.uid && evidence.step != null && _pruebaCongelada(test)) return `${test.id}_evidence_${evidence.step}`;
    if (!evidence.uid) evidence.uid = _generateEvidenceUid();
    return `${test.id}_evidence_${evidence.uid}`;
}

// Imagen que no pudo bajarse: se muestra el estado «no disponible» y se reintenta sola hasta 3 veces (6, 12 y 18 s);
// después queda el botón «Reintentar». Antes quedaba fallida hasta recargar la página.
function _imagenFallo(evidence) {
    evidence._imgFailed = true;
    evidence._imgAuto = (evidence._imgAuto || 0) + 1;
    if (typeof renderWorkArea === 'function') renderWorkArea();
    if (evidence._imgAuto <= 3) {
        setTimeout(() => {
            if (evidence._imgFailed && !evidence.image) {
                evidence._imgFailed = false; evidence._imgLoading = false;
                if (typeof renderWorkArea === 'function') renderWorkArea();
            }
        }, 6000 * evidence._imgAuto);
    }
}

/**
 * Las evidencias se guardan en el servidor como WebP SIN PÉRDIDA (mismos píxeles que el PNG original,
 * verificado al subirlas). pdfMake solo lee PNG/JPEG y los .png del ZIP deben ser PNG: acá se reconvierte
 * a PNG en el navegador (exacto para capturas opacas).
 */
function imagenAPng(dataUri) {
    if (typeof dataUri !== 'string' || !dataUri.startsWith('data:image/webp')) return Promise.resolve(dataUri);
    return new Promise((resolve) => {
        const im = new Image();
        im.onload = () => {
            try {
                const c = document.createElement('canvas');
                c.width = im.naturalWidth; c.height = im.naturalHeight;
                c.getContext('2d').drawImage(im, 0, 0);
                resolve(c.toDataURL('image/png'));
            } catch (_) { resolve(dataUri); }
        };
        im.onerror = () => resolve(dataUri);
        im.src = dataUri;
    });
}
window.imagenAPng = imagenAPng;

// Todo PDF creado con pdfMake prepara antes sus imágenes: las WebP (pdfMake no las lee) y las PNG/JPEG pesadas pasan a JPEG liviano
// (máx. 1400 px de lado, calidad 0,82) y se procesan de a pocas por vez. Antes se convertían todas juntas a PNG sin comprimir:
// con cientos de capturas la pestaña se quedaba sin memoria (AEX de 120 MB que se colgaba). Los originales sin pérdida quedan en el servidor.
// Capturas del AEX (nodos marcados con `evidenciaAex` por la plantilla): TODAS pasan por la reducción, sea cual sea su peso.
// Parámetros elegidos con prueba de legibilidad (docs-privados/sdd-fase1/aex-legibilidad): el ancho es lo que decide si el texto
// chico de pantalla se lee (por debajo de 1600 px se vuelve ilegible), la calidad JPEG casi no. Por eso: lado mayor 1600 px,
// JPEG 0,70 y, si la imagen pesa más que el objetivo, 0,60 (piso: más abajo aparecen manchas en texto claro sobre fondo oscuro).
// Una captura que ya pesa <= objetivo y no supera el lado máximo entra tal cual (lo más fiel y ya liviano).
const AEX_IMG_LADO_MAX = 1600;
const AEX_IMG_CALIDAD = [0.70, 0.60];
const AEX_IMG_OBJETIVO_BYTES = 50 * 1024;
(function () {
    if (!window.pdfMake || typeof window.pdfMake.createPdf !== 'function' || window.pdfMake.__imgLiviana) return;
    const original = window.pdfMake.createPdf.bind(window.pdfMake);
    const MAX_LADO = 1400, CALIDAD = 0.82, UMBRAL_CHARS = 200000, DE_A = 6;
    const PERFIL_AEX = { lado: AEX_IMG_LADO_MAX, calidades: AEX_IMG_CALIDAD, objetivo: AEX_IMG_OBJETIVO_BYTES, aex: true };
    const PERFIL_GENERAL = { lado: MAX_LADO, calidades: [CALIDAD], objetivo: 0, aex: false };
    // Conversión a JPEG liviano. Camino rápido: createImageBitmap + OffscreenCanvas (decodifica y codifica fuera del hilo principal);
    // si el navegador no lo soporta, el camino clásico con <img> + canvas.
    const aJpegClasico = (dataUri, perfil) => new Promise((resolve) => {
        const esWebp = dataUri.startsWith('data:image/webp');
        const im = new Image();
        im.onload = () => {
            try {
                const lado = Math.max(im.naturalWidth, im.naturalHeight);
                const esc = Math.min(1, perfil.lado / lado);
                if (perfil.aex && esc === 1 && !esWebp && dataUri.length * 0.75 <= perfil.objetivo) { resolve(dataUri); return; }
                const c = document.createElement('canvas');
                c.width = Math.max(1, Math.round(im.naturalWidth * esc)); c.height = Math.max(1, Math.round(im.naturalHeight * esc));
                const g = c.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(im, 0, 0, c.width, c.height);
                let out = c.toDataURL('image/jpeg', perfil.calidades[0]);
                for (let i = 1; i < perfil.calidades.length && out.length * 0.75 > perfil.objetivo; i++) out = c.toDataURL('image/jpeg', perfil.calidades[i]);
                resolve(esWebp || esc < 1 || out.length < dataUri.length ? out : dataUri);
            } catch (_) { resolve(dataUri); }
        };
        im.onerror = () => resolve(null);    // el navegador no la puede decodificar: imagen ilegible (el PDF muestra un recuadro en su lugar)
        im.src = dataUri;
    });
    const uriABlob = (u) => {
        const i = u.indexOf(','); const mime = u.slice(5, u.indexOf(';'));
        const bin = atob(u.slice(i + 1)); const arr = new Uint8Array(bin.length);
        for (let k = 0; k < bin.length; k++) arr[k] = bin.charCodeAt(k);
        return new Blob([arr], { type: mime });
    };
    const aDataUri = (blob) => new Promise((ok, mal) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = mal; r.readAsDataURL(blob); });
    const rapido = typeof createImageBitmap === 'function' && typeof OffscreenCanvas === 'function';
    // Memoria entre exportaciones: la misma imagen (mismo texto) no se vuelve a convertir mientras no se recargue la página.
    const memoria = (window.__imgPdfMemoria = window.__imgPdfMemoria || new Map());
    const aJpegLiviano = async (dataUri, perfil = PERFIL_GENERAL) => {
        const clave = (perfil.aex ? 'aex:' : '') + dataUri.length + ':' + dataUri.slice(-64) + ':' + dataUri.slice(40, 104);
        const est = (window.__pdfStats = window.__pdfStats || { hits: 0, convertidas: 0, rapidas: 0 });
        if (memoria.has(clave)) { est.hits++; return memoria.get(clave); }
        est.convertidas++;
        let out = null;
        if (rapido) {
            try {
                const esWebp = dataUri.startsWith('data:image/webp');
                const blob = uriABlob(dataUri);   // sin fetch: la política de seguridad (CSP) del sitio no permite fetch de data:
                const bmp = await createImageBitmap(blob);
                const esc = Math.min(1, perfil.lado / Math.max(bmp.width, bmp.height));
                const w = Math.max(1, Math.round(bmp.width * esc)), h = Math.max(1, Math.round(bmp.height * esc));
                if (perfil.aex && esc === 1 && !esWebp && dataUri.length * 0.75 <= perfil.objetivo) {
                    bmp.close && bmp.close(); out = dataUri;   // ya es liviana y no supera el lado máximo: entra sin tocar
                } else {
                    const oc = new OffscreenCanvas(w, h); const g = oc.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h); g.drawImage(bmp, 0, 0, w, h);
                    bmp.close && bmp.close();
                    let salida = await aDataUri(await oc.convertToBlob({ type: 'image/jpeg', quality: perfil.calidades[0] }));
                    for (let i = 1; i < perfil.calidades.length && salida.length * 0.75 > perfil.objetivo; i++)
                        salida = await aDataUri(await oc.convertToBlob({ type: 'image/jpeg', quality: perfil.calidades[i] }));
                    out = (esWebp || esc < 1 || salida.length < dataUri.length) ? salida : dataUri;
                }
                est.rapidas++;
            } catch (_) { out = null; }
        }
        if (out === null) out = await aJpegClasico(dataUri, perfil);
        memoria.set(clave, out);
        return out;
    };
    const necesita = (v) => typeof v === 'string' && v.startsWith('data:image/') &&
        (v.startsWith('data:image/webp') || (v.length > UMBRAL_CHARS && !v.startsWith('data:image/svg') && !v.startsWith('data:image/gif')));
    // Recorrido seguro: sin repetir objetos (el documento puede tener referencias circulares) y con tope de profundidad.
    const reunir = (nodo, lista, visto = new WeakSet(), nivel = 0) => {
        if (!nodo || typeof nodo !== 'object' || nivel > 40 || visto.has(nodo)) return;
        visto.add(nodo);
        for (const k of Object.keys(nodo)) {
            const v = nodo[k];
            if (typeof v === 'string') {
                if (k === 'image' && nodo.evidenciaAex && v.startsWith('data:image/') && !v.startsWith('data:image/svg') && !v.startsWith('data:image/gif')) lista.push([nodo, k, PERFIL_AEX]);
                else if (necesita(v)) lista.push([nodo, k]);
            }
            else if (v && typeof v === 'object') { if (typeof Node !== 'undefined' && v instanceof Node) continue; reunir(v, lista, visto, nivel + 1); }
        }
    };
    // pdfMake solo incrusta PNG y JPEG: lo demas (o un archivo cuyo contenido no empieza como PNG/JPEG) dice «Invalid image» y no se genera nada.
    const legible = (v) => typeof v === 'string' && ((v.startsWith('data:image/png;base64,iVBOR')) || (/^data:image\/jpe?g;base64,\/9j\//.test(v)));
    // Todos los nodos de imagen del documento (en linea o por nombre en el diccionario `images`, cualquier tamano), para revisar al final
    // lo que quedo sin poder leerse.
    const reunirImagenes = (nodo, lista, dic, visto = new WeakSet(), nivel = 0) => {
        if (!nodo || typeof nodo !== 'object' || nivel > 40 || visto.has(nodo)) return;
        visto.add(nodo);
        for (const k of Object.keys(nodo)) {
            const v = nodo[k];
            if (k === 'image' && typeof v === 'string' && (v.startsWith('data:') || Object.prototype.hasOwnProperty.call(dic, v))) lista.push(nodo);
            else if (v && typeof v === 'object') { if (typeof Node !== 'undefined' && v instanceof Node) continue; reunirImagenes(v, lista, dic, visto, nivel + 1); }
        }
    };
    // Una imagen ilegible se cambia por un recuadro de texto con el identificador de la evidencia (la plantilla lo marca en `evidenciaId`).
    const reemplazarIlegible = (nodo) => {
        const id = nodo.evidenciaId ? String(nodo.evidenciaId) : '';
        delete nodo.image; delete nodo.fit; delete nodo.height; delete nodo.evidenciaAex;
        nodo.text = 'Imagen ilegible' + (id ? ' (' + id + ')' : '');
        nodo.fontSize = 10; nodo.italics = true; nodo.color = '#8a8f98'; nodo.alignment = 'center';
        if (!nodo.margin) nodo.margin = [0, 12, 0, 12];
        return id;
    };
    const prepararImagenes = async (def) => {
        const t0 = performance.now();
        const ilegibles = [];
        const lista = []; reunir(def, lista);
        // Indicador de avance (la primera exportación de la sesión prepara cientos de imágenes y la página parecía colgada)
        let aviso = null;
        if (lista.length > 20) {
            aviso = document.createElement('div');
            aviso.style.cssText = 'position:fixed;top:16px;right:calc(16px + var(--ap-ancho-ocupado, 0px));z-index:100001;background:var(--sv-marino);color:var(--sv-superficie);padding:12px 18px;border-radius:8px;font-size:13px;box-shadow:0 8px 24px color-mix(in srgb, var(--sv-marino) 35%, transparent);border-left:4px solid var(--sv-dorado);';
            aviso.textContent = 'Preparando imágenes del PDF… 0/' + lista.length;
            document.body.appendChild(aviso);
        }
        const cache = new Map();   // la misma imagen repetida en el documento se convierte una sola vez
        for (let i = 0; i < lista.length; i += DE_A) {
            await Promise.all(lista.slice(i, i + DE_A).map(async ([nodo, k, perfil]) => {
                const v = nodo[k]; const ck = (perfil ? 'aex:' : '') + v; if (!cache.has(ck)) cache.set(ck, aJpegLiviano(v, perfil));
                const conv = await cache.get(ck);
                if (conv) nodo[k] = conv;        // null = no se pudo decodificar: se deja para el recuadro «Imagen ilegible» de abajo
                else nodo[k] = 'data:,';
            }));
            if (aviso) aviso.textContent = 'Preparando imágenes del PDF… ' + Math.min(i + DE_A, lista.length) + '/' + lista.length;
            await new Promise((r) => setTimeout(r, 0));   // cede el hilo: la página no se congela
        }
        if (aviso) { aviso.textContent = 'Generando el PDF…'; setTimeout(() => aviso.remove(), 2500); }
        // Revision final: toda imagen en linea que pdfMake no pueda leer se reemplaza (si no, «Invalid image» corta toda la generacion)
        const dic = def.images || {};
        const todas = []; reunirImagenes(def, todas, dic);
        todas.forEach((nodo) => { const v = Object.prototype.hasOwnProperty.call(dic, nodo.image) ? dic[nodo.image] : nodo.image; if (!legible(v)) ilegibles.push(reemplazarIlegible(nodo)); });
        window.__pdfTiempos = { imagenes: lista.length, preparacionMs: Math.round(performance.now() - t0) };
        console.info('[pdf] ' + lista.length + ' imágenes preparadas en ' + Math.round((performance.now() - t0) / 1000) + ' s');
        return ilegibles;
    };
    const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    // Avisos visibles (nunca solo en la consola): drpAlert si esta, si no alert.
    const avisar = (html, titulo, tipo) => {
        if (typeof window.drpAlert === 'function') window.drpAlert(html, titulo, tipo);
        else if (typeof window.alert === 'function') window.alert(String(html).replace(/<[^>]*>/g, ' '));
    };
    const avisarIlegibles = (ilegibles) => {
        if (!ilegibles || !ilegibles.length) return;
        const n = ilegibles.length, ids = ilegibles.filter(Boolean);
        avisar((n === 1 ? '1 imagen no se pudo leer' : n + ' imágenes no se pudieron leer') + (ids.length ? ' (' + ids.map(esc).join(', ') + ')' : '') +
            ' y en el PDF ' + (n === 1 ? 'aparece' : 'aparecen') + ' como «Imagen ilegible». El PDF se generó igual.', 'Imágenes ilegibles en el PDF', 'warning');
    };
    // pdfMake reporta sus errores dentro de cadenas de promesas internas que nadie recoge: la consola los muestra y no se descarga nada.
    // Mientras dura una generacion se escuchan esos rechazos para convertirlos en un error de verdad (y en un aviso visible).
    const METODOS_CON_CALLBACK = { download: 1, getBuffer: 0, getBlob: 0, getBase64: 0, getDataUrl: 0 };
    const vigilar = (rechazar) => {
        const h = (ev) => { try { ev.preventDefault(); } catch (_) {} fin(); rechazar(ev.reason instanceof Error ? ev.reason : new Error(String(ev.reason && ev.reason.message || ev.reason))); };
        const fin = () => window.removeEventListener('unhandledrejection', h);
        window.addEventListener('unhandledrejection', h);
        return fin;
    };
    // Imágenes chicas que se repiten (el logo del encabezado en cada página): pdfMake las incrusta de nuevo en cada uso si van en línea
    // (un logo de 57 KB x 586 páginas = 32 MB). Declaradas una vez en `images` y referidas por nombre, se incrustan una sola vez.
    const nombrarRepetidas = (def) => {
        const dic = def.images = def.images || {}; const nombres = new Map();
        const nombrar = (nodo, visto = new WeakSet(), nivel = 0) => {
            if (!nodo || typeof nodo !== 'object' || nivel > 40 || visto.has(nodo)) return nodo;
            visto.add(nodo);
            for (const k of Object.keys(nodo)) {
                const v = nodo[k];
                if (k === 'image' && typeof v === 'string' && v.startsWith('data:image/') && v.length < UMBRAL_CHARS && !nodo.evidenciaAex) {
                    if (!nombres.has(v)) { const n = 'img_rep_' + nombres.size; nombres.set(v, n); dic[n] = v; }
                    nodo[k] = nombres.get(v);
                } else if (v && typeof v === 'object') { if (typeof Node !== 'undefined' && v instanceof Node) continue; nombrar(v, visto, nivel + 1); }
            }
            return nodo;
        };
        for (const campo of ['header', 'footer', 'background']) {
            const f = def[campo];
            if (typeof f === 'function') def[campo] = function () { return nombrar(f.apply(this, arguments)); };
            else if (f && typeof f === 'object') nombrar(f);
        }
        if (def.content) nombrar(def.content);
    };
    window.pdfMake.createPdf = function (def, ...resto) {
        try { nombrarRepetidas(def); } catch (e) { console.warn('[pdfMake] nombrado de imágenes repetidas:', e); }
        let ilegibles = [];
        const listo = prepararImagenes(def).then((l) => { ilegibles = l || []; }, (e) => console.warn('[pdfMake] preparación de imágenes:', e)).then(() => { window.__pdfT1 = performance.now(); return original(def, ...resto); });
        return new Proxy({}, {
            get: (_t, metodo) => (...args) => {
                const promesa = listo.then((doc) => {
                    if (!Object.prototype.hasOwnProperty.call(METODOS_CON_CALLBACK, metodo)) return doc[metodo](...args);
                    return new Promise((resolve, rechazar) => {
                        const pos = METODOS_CON_CALLBACK[metodo];
                        const delUsuario = args[pos];
                        const fin = vigilar(rechazar);
                        const nuevos = args.slice(); while (nuevos.length < pos) nuevos.push(undefined);
                        nuevos[pos] = function () { fin(); resolve(); return typeof delUsuario === 'function' ? delUsuario.apply(this, arguments) : undefined; };
                        try { doc[metodo](...nuevos); } catch (e) { fin(); rechazar(e); }
                    });
                }).then((r) => { const l = ilegibles; ilegibles = []; avisarIlegibles(l); return r; })
                  .catch((e) => { console.error('[pdfMake]', e); throw e; });
                // Quien llama y descarta el resultado (`createPdf(def).download(nombre)`) no veria nunca un fallo: si nadie recoge el rechazo
                // (ni con .catch ni con await) se le muestra el error en pantalla. Quien lo recoge (el Libro) decide que mostrar.
                let recogida = false;
                promesa.catch((e) => { setTimeout(() => { if (!recogida) avisar('No se pudo generar el PDF: ' + esc(e && e.message ? e.message : e), 'Error al generar el PDF', 'error'); }, 0); });
                return {
                    then: (a, b) => { recogida = true; return promesa.then(a, b); },
                    catch: (b) => { recogida = true; return promesa.catch(b); },
                    finally: (f) => { recogida = true; return promesa.finally(f); }
                };
            },
        });
    };
    window.pdfMake.__imgLiviana = true;
})();

/**
 * Lee la foto de una evidencia con fallback + auto-reparación: prueba la
 * clave nueva (por uid) primero; si no hay nada ahí, cae a la clave VIEJA
 * (por step, el esquema de antes de este fix) -- si la encuentra ahí, la
 * devuelve Y la re-guarda bajo la clave nueva (mismo patrón ya probado en
 * duplicateTest/moveEvidenceToTest) para que de acá en más deje de depender
 * del step, que puede volver a cambiar en cualquier borrado/reordenamiento.
 * No borra la clave vieja -- igual criterio que esos dos flujos existentes.
 */
async function loadEvidenceImage(test, evidence, { serverFallback = true } = {}) {
    const newKey = evidenceImageKey(test, evidence);
    let data = await getImageFromDB(newKey, { serverFallback });
    if (data) return data;

    if (evidence.step == null) return null;
    const oldKey = `${test.id}_evidence_${evidence.step}`;
    if (oldKey === newKey) return null;
    data = await getImageFromDB(oldKey, { serverFallback });
    if (data) {
        saveImageToDB(newKey, data).catch(() => {});
    }
    return data;
}

/**
 * Igual que loadEvidenceImage, pero SIN pasar por IndexedDB local -- para los dos lugares
 * que deliberadamente van directo a R2 (fuente de verdad) porque el disparador es "me
 * acabo de enterar por sync/poll que esto cambió en el servidor" y una copia local vieja
 * en IndexedDB taparía la versión nueva (ver comentario de getImageFromDB sobre por qué
 * esa función no cachea ahí a propósito). Con el mismo fallback a la clave vieja por step.
 */
async function fetchEvidenceFromServer(test, evidence) {
    if (!window.VS || !window.VS.Storage) return null;
    const newKey = evidenceImageKey(test, evidence);
    let data = await window.VS.Storage.fetchEvidence(newKey).catch(() => null);
    if (data) return data;
    if (evidence.step == null) return null;
    const oldKey = `${test.id}_evidence_${evidence.step}`;
    if (oldKey === newKey) return null;
    return window.VS.Storage.fetchEvidence(oldKey).catch(() => null);
}

/**
 * 2026-10-08 (reportado por el usuario: fotos borradas que "persisten", fotos nuevas que no
 * reemplazan a las viejas): loadEvidenceImage repara una evidencia recién cuando se LEE su
 * foto -- pero la gran mayoría de las evidencias existentes son de ANTES de este fix y
 * todavía no tienen `uid`. Mientras no lo tengan, siguen 100% expuestas al bug original: un
 * `step` reciclado por renumberSteps() puede traerle a una evidencia sin uid la foto de OTRA
 * evidencia sin uid que ocupó ese mismo número de paso antes. El fallback por step de
 * loadEvidenceImage protege la lectura individual, pero no alcanza si esa evidencia puntual
 * nunca llega a leerse antes de que algo la reordene.
 *
 * Esto repara TODAS las evidencias de un test de una vez (no una por una al leerlas) --
 * llamado al abrir el test (selectTest) y, de forma bloqueante, antes de cualquier operación
 * que llame a renumberSteps (deleteEvidence, duplicateEvidence, moveEvidence*), para que
 * ninguna reasignación de step pueda ocurrir mientras todavía haya evidencias sin uid.
 */
const _migratingTests = new Map();  // testId -> Promise (memoizado, no se repite por test)

async function migrateTestEvidenceUids(test) {
    if (_pruebaCongelada(test)) return;   // abrir una prueba finalizada no la modifica
    const pending = (test.evidences || []).filter(e => !e.isEmpty && !e.uid);
    if (pending.length === 0) return;
    const LOTE = 10;  // mismo criterio que precargarImagenesEvidenciaFaltantes -- no todas juntas
    let migrated = 0;
    for (let i = 0; i < pending.length; i += LOTE) {
        const lote = pending.slice(i, i + LOTE);
        await Promise.all(lote.map(async (ev) => {
            const oldKey = ev.step != null ? `${test.id}_evidence_${ev.step}` : null;
            // evidenceImageKey asigna el uid ahí mismo -- a partir de acá esta evidencia ya
            // no depende más de su step para identidad de almacenamiento.
            const newKey = evidenceImageKey(test, ev);
            if (!oldKey || oldKey === newKey || !(ev.hasImage || ev.image)) return;
            try {
                const data = await getImageFromDB(oldKey);
                if (data) {
                    await saveImageToDB(newKey, data);
                    migrated++;
                }
            } catch (e) { /* no bloquear la apertura del test por una foto puntual */ }
        }));
    }
    if (migrated > 0) await saveToStorage();
}

/** Memoiza la migración por test -- llamadas repetidas (ej. varias operaciones seguidas
 *  sobre el mismo test) reusan la misma promesa en vez de re-escanear el array de nuevo. */
function ensureTestEvidenceUidsMigrated(test) {
    if (!test) return Promise.resolve();
    if (!_migratingTests.has(test.id)) {
        _migratingTests.set(test.id, migrateTestEvidenceUids(test));
    }
    return _migratingTests.get(test.id);
}

/* ====================================================================
   MÓDULO 5: GESTIÓN DE TABLAS
   ==================================================================== */

/**
 * Insertar tabla en el área de trabajo
 */
function addTable() {
    if (!activeTestId) {
        showNotification('Selecciona una prueba primero', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);
    if (!test || test.finalized) {
        showNotification('No se puede agregar tabla', 'error');
        return;
    }

    // Obtener valores del modal
    const title = document.getElementById('tableTitle').value.trim();
    const rows = parseInt(document.getElementById('tableRows').value) || 3;
    const cols = parseInt(document.getElementById('tableCols').value) || 4;
    const hasHeader = document.getElementById('tableHasHeader').checked;
    const alternateRows = document.getElementById('tableAlternateRows').checked;
    const withBorders = document.getElementById('tableWithBorders').checked;

    // Validar
    if (rows < 1 || rows > 50) {
        showNotification('Filas debe estar entre 1 y 50', 'error');
        return;
    }

    if (cols < 2 || cols > 10) {
        showNotification('Columnas debe estar entre 2 y 10', 'error');
        return;
    }

    // Generar HTML de la tabla
    const tableHTML = generateTableHTML(title, rows, cols, hasHeader, alternateRows, withBorders);

    // Agregar como "evidencia" especial de tipo tabla
    // Crear estructura de datos inicial
    const initialData = [];
    for (let r = 0; r < rows; r++) {
        const row = [];
        for (let c = 0; c < cols; c++) {
            if (hasHeader && r === 0) {
                row.push(`Columna ${c + 1}`);
            } else {
                row.push('');
            }
        }
        initialData.push(row);
    }

    // Agregar como "evidencia" especial de tipo tabla
    const tableEvidence = createEvidenceSlot({
        step: test.evidences.length + 1,
        type: 'table',  // Identificador especial
        title: title || 'Tabla sin título',
        description: '',
        resultado: '',
        tableHTML: tableHTML,
        tableData: initialData,  // NUEVO: Datos estructurados
        rows: rows,
        cols: cols,
        hasHeader: hasHeader,
        timestamp: new Date().toISOString(),
        testName: test.name,
        executor: executor || document.getElementById('ejecutor').value.trim()
    });

    test.evidences.push(tableEvidence);

    closeModal('modalAddTable');
    renderWorkArea();
    saveToStorage();

    showNotification(`Tabla ${rows}x${cols} insertada`);
}

/**
 * Generar HTML de tabla con estilos
 */
function generateTableHTML(title, rows, cols, hasHeader, alternateRows, withBorders) {
    let html = '';

    // Título (si existe)
    if (title) {
        html += `<div style="margin-bottom: 10px; font-weight: 700; font-size: 14px; color: var(--vsc-azul);">${escUsuario(title)}</div>`;
    }

    // Estilos de la tabla
    const borderStyle = withBorders ? '1px solid var(--vsc-gris)' : 'none';
    const tableStyle = `
        width: 100%;
        border-collapse: collapse;
        margin-bottom: 20px;
        font-size: 11px;
    `.trim();

    html += `<table style="${tableStyle}" class="inserted-table">`;

    // Header (si está habilitado)
    if (hasHeader) {
        html += '<thead><tr>';
        for (let c = 0; c < cols; c++) {
            const headerStyle = `
                background: var(--vsc-azul);
                color: var(--vsc-blanco);
                padding: 10px;
                border: ${borderStyle};
                font-weight: 700;
                text-align: left;
            `.trim();
            html += `<th style="${headerStyle}" contenteditable="true">Columna ${c + 1}</th>`;
        }
        html += '</tr></thead>';
    }

    // Body (filas de datos)
    html += '<tbody>';
    for (let r = 0; r < rows; r++) {
        const rowBg = (alternateRows && r % 2 === 1) ? 'var(--vsc-gris-claro)' : 'transparent';
        html += `<tr style="background: ${rowBg};">`;

        for (let c = 0; c < cols; c++) {
            const cellStyle = `
                padding: 8px 10px;
                border: ${borderStyle};
                text-align: left;
            `.trim();
            html += `<td style="${cellStyle}" contenteditable="true">&nbsp;</td>`;
        }

        html += '</tr>';
    }
    html += '</tbody>';

    html += '</table>';

    return html;
}

/**
 * Editar tabla existente (abrir en modal)
 */
/* ====================================================================
   EDITOR AVANZADO DE TABLAS
   ==================================================================== */

let currentEditingTableIndex = null;
let currentEditingTableData = null;

/**
 * Abrir editor de tabla avanzado
 */
function editTable(index) {
    if (!activeTestId) return;

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || evidence.type !== 'table') {
        showNotification('No es una tabla', 'error');
        return;
    }

    // Guardar índice de la tabla que estamos editando
    currentEditingTableIndex = index;

    // Cargar datos actuales de la tabla
    currentEditingTableData = {
        title: evidence.title || '',
        description: evidence.description || '',
        resultado: evidence.resultado || '',
        rows: evidence.rows || 3,
        cols: evidence.cols || 4,
        hasHeader: evidence.hasHeader || false,
        data: evidence.tableData || extractTableData(evidence.tableHTML, evidence.rows, evidence.cols, evidence.hasHeader)
    };

    // Cargar valores en el modal
    document.getElementById('editTableTitle').value = currentEditingTableData.title;
    document.getElementById('editTableDescription').value = currentEditingTableData.description || '';
    document.getElementById('editTableResultado').value = currentEditingTableData.resultado;
    document.getElementById('editTableHasHeader').checked = currentEditingTableData.hasHeader;

    // Renderizar tabla en el preview
    renderEditingTable();

    // Mostrar modal
    showModal('modalEditTable');
}

/**
 * Extraer datos de tabla desde HTML (para retrocompatibilidad)
 */
function extractTableData(tableHTML, rows, cols, hasHeader) {
    const data = [];

    // Crear un elemento temporal para parsear el HTML
    const temp = document.createElement('div');
    temp.innerHTML = sanitizarHtmlTabla(tableHTML);

    const table = temp.querySelector('table');
    if (!table) {
        // Si no hay tabla, crear datos vacíos
        for (let r = 0; r < rows; r++) {
            const row = [];
            for (let c = 0; c < cols; c++) {
                row.push('');
            }
            data.push(row);
        }
        return data;
    }

    // Extraer datos de celdas
    const allRows = table.querySelectorAll('tr');
    const startRow = hasHeader ? 1 : 0; // Saltar header si existe

    for (let r = startRow; r < allRows.length; r++) {
        const cells = allRows[r].querySelectorAll('td, th');
        const rowData = [];
        for (let c = 0; c < cells.length; c++) {
            rowData.push(cells[c].textContent.trim() || '');
        }
        data.push(rowData);
    }

    return data;
}

/**
 * Renderizar tabla en modo edición
 */
function renderEditingTable() {
    if (!currentEditingTableData) return;

    const { data, hasHeader } = currentEditingTableData;
    const rows = data.length;
    const cols = data[0]?.length || 0;

    let html = '<table style="width: 100%; border-collapse: collapse;" class="editing-table">';

    // Header (si está habilitado)
    if (hasHeader) {
        html += '<thead><tr>';
        for (let c = 0; c < cols; c++) {
            const headerValue = data[0]?.[c] || `Columna ${c + 1}`;
            html += `
                <th style="background: var(--vsc-azul); color: white; padding: 10px; border: 1px solid var(--vsc-gris); font-weight: 700;">
                    <input type="text" 
                           value="${escUsuario(headerValue)}" 
                           onchange="updateEditingTableCell(0, ${c}, this.value)"
                           style="width: 100%; background: transparent; border: none; color: white; font-weight: 700; text-align: left;">
                </th>
            `;
        }
        html += '</tr></thead>';
    }

    // Body
    html += '<tbody>';
    const startRow = hasHeader ? 1 : 0;

    for (let r = startRow; r < rows; r++) {
        const rowBg = r % 2 === 0 ? 'white' : 'var(--vsc-gris-claro)';
        html += `<tr style="background: ${rowBg};">`;

        for (let c = 0; c < cols; c++) {
            const cellValue = data[r]?.[c] || '';
            html += `
                <td style="padding: 8px 10px; border: 1px solid var(--vsc-gris);">
                    <input type="text" 
                           value="${escUsuario(cellValue)}" 
                           onchange="updateEditingTableCell(${r}, ${c}, this.value)"
                           style="width: 100%; background: transparent; border: none;">
                </td>
            `;
        }

        html += '</tr>';
    }
    html += '</tbody>';
    html += '</table>';

    document.getElementById('editTablePreview').innerHTML = html;
}

/**
 * Actualizar valor de celda
 */
function updateEditingTableCell(row, col, value) {
    if (!currentEditingTableData || !currentEditingTableData.data[row]) return;
    currentEditingTableData.data[row][col] = value;
}

/**
 * Agregar fila a tabla en edición
 */
function addRowToEditingTable() {
    if (!currentEditingTableData) return;

    const cols = currentEditingTableData.data[0]?.length || 4;
    const newRow = new Array(cols).fill('');

    currentEditingTableData.data.push(newRow);
    currentEditingTableData.rows = currentEditingTableData.data.length;

    renderEditingTable();
    showNotification('Fila agregada');
}

/**
 * Quitar última fila
 */
function removeRowFromEditingTable() {
    if (!currentEditingTableData) return;

    const minRows = currentEditingTableData.hasHeader ? 2 : 1;

    if (currentEditingTableData.data.length <= minRows) {
        showNotification('No se puede quitar más filas', 'error');
        return;
    }

    currentEditingTableData.data.pop();
    currentEditingTableData.rows = currentEditingTableData.data.length;

    renderEditingTable();
    showNotification('Fila eliminada');
}

/**
 * Agregar columna a tabla en edición
 */
function addColumnToEditingTable() {
    if (!currentEditingTableData) return;

    if (currentEditingTableData.data[0]?.length >= 10) {
        showNotification('Máximo 10 columnas', 'error');
        return;
    }

    currentEditingTableData.data.forEach(row => {
        row.push('');
    });

    currentEditingTableData.cols = currentEditingTableData.data[0].length;

    renderEditingTable();
    showNotification('Columna agregada');
}

/**
 * Quitar última columna
 */
function removeColumnFromEditingTable() {
    if (!currentEditingTableData) return;

    if (currentEditingTableData.data[0]?.length <= 2) {
        showNotification('Mínimo 2 columnas', 'error');
        return;
    }

    currentEditingTableData.data.forEach(row => {
        row.pop();
    });

    currentEditingTableData.cols = currentEditingTableData.data[0].length;

    renderEditingTable();
    showNotification('Columna eliminada');
}

/**
 * Guardar cambios de tabla editada
 */
function saveTableChanges() {
    if (!activeTestId || currentEditingTableIndex === null) return;

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[currentEditingTableIndex];
    if (!evidence || evidence.type !== 'table') return;

    // Capturar valores actualizados del modal
    currentEditingTableData.title = document.getElementById('editTableTitle').value.trim();
    currentEditingTableData.description = document.getElementById('editTableDescription').value.trim();
    currentEditingTableData.resultado = document.getElementById('editTableResultado').value;
    currentEditingTableData.hasHeader = document.getElementById('editTableHasHeader').checked;

    // Actualizar evidencia con nuevos datos
    evidence.title = currentEditingTableData.title || 'Tabla sin título';
    evidence.description = currentEditingTableData.description;
    evidence.resultado = currentEditingTableData.resultado;
    evidence.rows = currentEditingTableData.data.length;
    evidence.cols = currentEditingTableData.data[0]?.length || 0;
    evidence.hasHeader = currentEditingTableData.hasHeader;
    evidence.tableData = JSON.parse(JSON.stringify(currentEditingTableData.data)); // Deep copy

    // Regenerar HTML para visualización
    evidence.tableHTML = generateTableHTMLFromData(
        currentEditingTableData.title,
        currentEditingTableData.data,
        currentEditingTableData.hasHeader
    );

    // Limpiar estado de edición
    currentEditingTableIndex = null;
    currentEditingTableData = null;

    closeModal('modalEditTable');
    renderWorkArea();
    saveToStorage();

    showNotification('Tabla actualizada correctamente');
}

/**
 * Generar HTML de tabla desde datos estructurados
 */
function generateTableHTMLFromData(title, data, hasHeader) {
    let html = '';

    // Título
    if (title) {
        html += `<div style="margin-bottom: 10px; font-weight: 700; font-size: 14px; color: var(--vsc-azul);">${escUsuario(title)}</div>`;
    }

    const tableStyle = `
        width: 100%;
        border-collapse: collapse;
        margin-bottom: 20px;
        font-size: 11px;
    `.trim();

    html += `<table style="${tableStyle}" class="inserted-table">`;

    const rows = data.length;
    const cols = data[0]?.length || 0;

    // Header
    if (hasHeader && data[0]) {
        html += '<thead><tr>';
        for (let c = 0; c < cols; c++) {
            const headerStyle = `
                background: var(--vsc-azul);
                color: var(--vsc-blanco);
                padding: 10px;
                border: 1px solid var(--vsc-gris);
                font-weight: 700;
                text-align: left;
            `.trim();
            html += `<th style="${headerStyle}" contenteditable="true">${escUsuario(data[0][c]) || `Columna ${c + 1}`}</th>`;
        }
        html += '</tr></thead>';
    }

    // Body
    html += '<tbody>';
    const startRow = hasHeader ? 1 : 0;

    for (let r = startRow; r < rows; r++) {
        const rowBg = r % 2 === 1 ? 'var(--vsc-gris-claro)' : 'transparent';
        html += `<tr style="background: ${rowBg};">`;

        for (let c = 0; c < cols; c++) {
            const cellStyle = `
                padding: 8px 10px;
                border: 1px solid var(--vsc-gris);
                text-align: left;
            `.trim();
            html += `<td style="${cellStyle}" contenteditable="true">${escUsuario(data[r][c]) || '&nbsp;'}</td>`;
        }

        html += '</tr>';
    }
    html += '</tbody>';
    html += '</table>';

    return html;
}
/**
 * Eliminar tabla
 */
async function deleteTable(index) {
    if (!activeTestId) return;

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || evidence.type !== 'table') return;

    if (!await drpConfirm(`Se eliminara la tabla "${escUsuario(evidence.title)}".`, 'Eliminar tabla?', 'danger')) return;

    // La tabla en sí no tiene foto, pero renumberSteps de abajo corre sobre TODAS las
    // evidencias del test -- reparar primero cualquier evidencia con foto sin uid.
    await ensureTestEvidenceUidsMigrated(test);
    test.evidences.splice(index, 1);
    renumberSteps(test);
    renderWorkArea();
    saveToStorage();

    showNotification('Tabla eliminada');
}

/**
 * Guardar cambios de tabla inline (contenteditable)
 */
function saveTableInline(index) {
    if (!activeTestId) return;

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || evidence.type !== 'table') return;

    // Capturar HTML actual del contenedor
    const tableContainer = document.getElementById(`tableContainer_${index}`);
    if (!tableContainer) {
        showNotification('No se pudo encontrar la tabla', 'error');
        return;
    }

    // Extraer datos actualizados desde el HTML editado
    const updatedHTML = tableContainer.innerHTML;
    const updatedData = extractTableDataFromEditedHTML(updatedHTML, evidence.hasHeader);

    if (!updatedData || updatedData.length === 0) {
        showNotification('No se pudieron extraer datos de la tabla', 'error');
        return;
    }

    // Actualizar evidencia
    evidence.tableData = updatedData;
    evidence.rows = updatedData.length;
    evidence.cols = updatedData[0]?.length || 0;
    evidence.tableHTML = updatedHTML; // Guardar HTML editado

    // Guardar en localStorage
    saveToStorage();

    showNotification(`Tabla guardada: ${evidence.rows}×${evidence.cols}`, 'success');

    // //     console.log('✅ Tabla guardada inline:', {
    //     rows: evidence.rows,
    //     cols: evidence.cols,
    //     data: evidence.tableData
    // });
}

/**
 * Extraer datos desde HTML contenteditable (tabla ya renderizada en DOM)
 */
function extractTableDataFromEditedHTML(tableHTML, hasHeader) {
    const data = [];
    const temp = document.createElement('div');
    temp.innerHTML = sanitizarHtmlTabla(tableHTML);

    const table = temp.querySelector('table');
    if (!table) {
    // //         console.error('❌ No se encontró <table> en el HTML');
        return data;
    }

    // EXTRAER HEADER (si existe)
    if (hasHeader) {
        const thead = table.querySelector('thead');
        if (thead) {
            const headerRow = thead.querySelector('tr');
            if (headerRow) {
                const headerCells = headerRow.querySelectorAll('th');
                const headerData = [];
                headerCells.forEach(cell => {
                    headerData.push(cell.textContent.trim() || '');
                });
                if (headerData.length > 0) {
                    data.push(headerData);
                }
            }
        }
    }

    // EXTRAER BODY
    const tbody = table.querySelector('tbody');
    if (tbody) {
        const bodyRows = tbody.querySelectorAll('tr');

        bodyRows.forEach(tr => {
            const cells = tr.querySelectorAll('td');
            const rowData = [];

            cells.forEach(cell => {
                rowData.push(cell.textContent.trim() || '');
            });

            if (rowData.length > 0) {
                data.push(rowData);
            }
        });
    }

    // //     console.log('✅ Datos extraídos desde HTML editado:', data.length, 'filas');
    return data;
}
/* ====================================================================
   MÓDULO 6: EDITOR DE IMÁGENES (Fabric.js)
   ==================================================================== */

/**
 * Abrir editor de imágenes
 */
function openImageEditor(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || evidence.type === 'table') {
        showNotification('Solo se pueden editar imágenes', 'error');
        return;
    }

    currentEditingIndex = index;

    // Mostrar modal
    showModal('modalImageEditor');

    // Inicializar canvas después de que el modal sea visible
    setTimeout(() => {
        initImageEditor(evidence.image);
    }, 100);
}

/**
 * Inicializar canvas de Fabric.js
 */
function initImageEditor(imageDataURL) {
    const canvasElement = document.getElementById('imageEditorCanvas');
    if (!canvasElement) {
    // //         console.error('Canvas element not found');
        return;
    }

    // Destruir canvas anterior si existe
    if (fabricCanvas) {
        fabricCanvas.dispose();
        fabricCanvas = null;
    }

    // Crear nuevo canvas
    fabricCanvas = new fabric.Canvas('imageEditorCanvas', {
        backgroundColor: '#f0f0f0',
        selection: true
    });

    // Cargar imagen de fondo
    fabric.Image.fromURL(imageDataURL, function (img) {
        // Ajustar tamaño del canvas a la imagen
        const maxWidth = 900;
        const maxHeight = 600;

        let scale = 1;
        if (img.width > maxWidth || img.height > maxHeight) {
            const scaleX = maxWidth / img.width;
            const scaleY = maxHeight / img.height;
            scale = Math.min(scaleX, scaleY);
        }

        fabricCanvas.setWidth(img.width * scale);
        fabricCanvas.setHeight(img.height * scale);

        img.scale(scale);
        img.selectable = false;
        img.evented = false;

        fabricCanvas.setBackgroundImage(img, fabricCanvas.renderAll.bind(fabricCanvas));

    // //         console.log('✓ Editor inicializado:', fabricCanvas.width, 'x', fabricCanvas.height);

        // CRÍTICO: Guardar estado inicial vacío en historial
        saveToHistory();
    });

    // Reset history
    editorHistory = [];
    editorHistoryIndex = -1;

    // Configurar event listeners de herramientas
    setupEditorToolListeners();

    // Configurar atajos de teclado
    setupKeyboardShortcuts();
}

/**
 * Configurar listeners de herramientas
 */
function setupEditorToolListeners() {
    const toolButtons = document.querySelectorAll('.tool-btn');

    toolButtons.forEach(btn => {
        // Remover listeners anteriores
        btn.replaceWith(btn.cloneNode(true));
    });

    // Re-seleccionar después de clonar
    document.querySelectorAll('.tool-btn').forEach(btn => {
        btn.addEventListener('click', function () {
            const tool = this.getAttribute('data-tool');

            // Remover clase active de todos
            document.querySelectorAll('.tool-btn').forEach(b => b.classList.remove('active'));

            switch (tool) {
                case 'rectangle':
                    this.classList.add('active');
                    enableRectangleTool();
                    break;
                case 'arrow':
                    this.classList.add('active');
                    enableArrowTool();
                    break;
                case 'circle':
                    this.classList.add('active');
                    enableCircleTool();
                    break;
                case 'text':
                    this.classList.add('active');
                    enableTextTool();
                    break;
                case 'undo':
                    undoAction();
                    break;
                case 'clear':
                    clearCanvas();
                    break;
            }
        });
    });
    // Listener para color picker
    const colorPicker = document.getElementById('drawColorPicker');
    if (colorPicker) {
        colorPicker.addEventListener('input', function () {
            currentDrawColor = this.value;
            // console.log('🎨 Color cambiado a:', currentDrawColor);
        });
    }

    // Listeners para botones de acceso rápido
    const quickColorBtns = document.querySelectorAll('.color-quick-btn');
    quickColorBtns.forEach(btn => {
        btn.addEventListener('click', function () {
            const color = this.getAttribute('data-color');
            currentDrawColor = color;
            if (colorPicker) {
                colorPicker.value = color;
            }
            // console.log('🎨 Color rápido seleccionado:', color);
        });
    });
}

/**
 * Configurar atajos de teclado para el editor
 */
/**
 * Configurar atajos de teclado para el editor
 */
function setupKeyboardShortcuts() {
    // Remover listener anterior si existe
    document.removeEventListener('keydown', handleEditorKeydown);

    // Agregar nuevo listener
    document.addEventListener('keydown', handleEditorKeydown);
}

function handleEditorKeydown(e) {
    // Solo funcionar si el modal está abierto
    const modal = document.getElementById('modalImageEditor');
    if (!modal || modal.style.display === 'none') return;

    // CTRL+Z - Deshacer
    if (e.ctrlKey && e.key === 'z' && !e.shiftKey) {
        e.preventDefault();
        undoAction();
    }

    // CTRL+Y o CTRL+SHIFT+Z - Rehacer
    if ((e.ctrlKey && e.key === 'y') || (e.ctrlKey && e.shiftKey && e.key === 'z')) {
        e.preventDefault();
        redoAction();
    }

    // DELETE - Eliminar objeto seleccionado (SOLO si NO está editando texto)
    if (e.key === 'Delete' && fabricCanvas) {
        const activeObject = fabricCanvas.getActiveObject();
        if (activeObject && activeObject.type !== 'i-text') {
            // Solo eliminar si NO es texto editable
            fabricCanvas.remove(activeObject);
            saveToHistory();
            showNotification('Elemento eliminado');
        } else if (activeObject && activeObject.type === 'i-text' && !activeObject.isEditing) {
            // Si es texto PERO NO está en modo edición, sí eliminarlo
            fabricCanvas.remove(activeObject);
            saveToHistory();
            showNotification('Texto eliminado');
        }
        // Si está editando texto (isEditing = true), dejar que DELETE funcione normal dentro del texto
    }
}

/**
 * Habilitar herramienta de rectángulo
 */
function enableRectangleTool() {
    if (!fabricCanvas) return;

    fabricCanvas.isDrawingMode = false;
    fabricCanvas.selection = true;

    let isDrawing = false;
    let rect = null;
    let startX, startY;

    fabricCanvas.off('mouse:down');
    fabricCanvas.off('mouse:move');
    fabricCanvas.off('mouse:up');

    fabricCanvas.on('mouse:down', function (o) {
        isDrawing = true;
        const pointer = fabricCanvas.getPointer(o.e);
        startX = pointer.x;
        startY = pointer.y;

        rect = new fabric.Rect({
            left: startX,
            top: startY,
            width: 0,
            height: 0,
            fill: 'transparent',
            stroke: currentDrawColor,
            strokeWidth: 3
        });

        fabricCanvas.add(rect);
    });

    fabricCanvas.on('mouse:move', function (o) {
        if (!isDrawing) return;

        const pointer = fabricCanvas.getPointer(o.e);

        if (pointer.x < startX) {
            rect.set({ left: pointer.x });
        }
        if (pointer.y < startY) {
            rect.set({ top: pointer.y });
        }

        rect.set({
            width: Math.abs(pointer.x - startX),
            height: Math.abs(pointer.y - startY)
        });

        fabricCanvas.renderAll();
    });

    fabricCanvas.on('mouse:up', function () {
        isDrawing = false;
        saveToHistory();
    });

    showNotification('Herramienta: Rectángulo activada');
}

/**
 * Habilitar herramienta de flecha
 */
function enableArrowTool() {
    if (!fabricCanvas) return;

    fabricCanvas.isDrawingMode = false;
    fabricCanvas.selection = true;

    let isDrawing = false;
    let line = null;
    let triangle = null;
    let startX, startY;

    fabricCanvas.off('mouse:down');
    fabricCanvas.off('mouse:move');
    fabricCanvas.off('mouse:up');

    fabricCanvas.on('mouse:down', function (o) {
        isDrawing = true;
        const pointer = fabricCanvas.getPointer(o.e);
        startX = pointer.x;
        startY = pointer.y;

        line = new fabric.Line([startX, startY, startX, startY], {
            stroke: currentDrawColor,
            strokeWidth: 3,
            selectable: false
        });

        fabricCanvas.add(line);
    });

    fabricCanvas.on('mouse:move', function (o) {
        if (!isDrawing) return;

        const pointer = fabricCanvas.getPointer(o.e);
        line.set({ x2: pointer.x, y2: pointer.y });

        fabricCanvas.renderAll();
    });

    fabricCanvas.on('mouse:up', function (o) {
        isDrawing = false;

        const pointer = fabricCanvas.getPointer(o.e);

        // Calcular ángulo para la punta de flecha
        const angle = Math.atan2(pointer.y - startY, pointer.x - startX);

        // Crear triángulo para la punta
        const arrowLength = 15;
        triangle = new fabric.Triangle({
            left: pointer.x,
            top: pointer.y,
            width: arrowLength,
            height: arrowLength,
            fill: currentDrawColor,
            angle: (angle * 180 / Math.PI) + 90,
            originX: 'center',
            originY: 'center',
            selectable: false
        });

        fabricCanvas.add(triangle);

        // Agrupar línea y triángulo
        const group = new fabric.Group([line, triangle], {
            selectable: true
        });

        fabricCanvas.remove(line, triangle);
        fabricCanvas.add(group);

        saveToHistory();
    });

    showNotification('Herramienta: Flecha activada');
}

/**
 * Habilitar herramienta de círculo
 */
function enableCircleTool() {
    if (!fabricCanvas) return;

    fabricCanvas.isDrawingMode = false;
    fabricCanvas.selection = true;

    let isDrawing = false;
    let circle = null;
    let startX, startY;

    fabricCanvas.off('mouse:down');
    fabricCanvas.off('mouse:move');
    fabricCanvas.off('mouse:up');

    fabricCanvas.on('mouse:down', function (o) {
        isDrawing = true;
        const pointer = fabricCanvas.getPointer(o.e);
        startX = pointer.x;
        startY = pointer.y;

        circle = new fabric.Circle({
            left: startX,
            top: startY,
            radius: 0,
            fill: 'transparent',
            stroke: currentDrawColor,
            strokeWidth: 3
        });

        fabricCanvas.add(circle);
    });

    fabricCanvas.on('mouse:move', function (o) {
        if (!isDrawing) return;

        const pointer = fabricCanvas.getPointer(o.e);
        const radius = Math.sqrt(Math.pow(pointer.x - startX, 2) + Math.pow(pointer.y - startY, 2));

        circle.set({ radius: radius });
        fabricCanvas.renderAll();
    });

    fabricCanvas.on('mouse:up', function () {
        isDrawing = false;
        saveToHistory();
    });

    showNotification('Herramienta: Círculo activada');
}


function enableTextTool() {
    if (!fabricCanvas) return;

    fabricCanvas.isDrawingMode = false;
    fabricCanvas.selection = true;


    fabricCanvas.off('mouse:down');
    fabricCanvas.off('mouse:move');
    fabricCanvas.off('mouse:up');


    fabricCanvas.once('mouse:down', function (o) {
        const pointer = fabricCanvas.getPointer(o.e);

        const text = new fabric.IText('Texto', {
            left: pointer.x,
            top: pointer.y,
            fontFamily: 'Arial',
            fontSize: 24,
            fill: currentDrawColor,
            fontWeight: 'bold',
            editable: true,
            selectable: true
        });

        fabricCanvas.add(text);
        fabricCanvas.setActiveObject(text);
        text.enterEditing();

        text.selectAll();

        saveToHistory();

        setTimeout(() => {
            enableTextTool();
        }, 100);
    });

    showNotification('Herramienta: Texto activada - Haz click para agregar');
}


function saveToHistory() {
    if (!fabricCanvas) return;

    const json = fabricCanvas.toJSON();


    editorHistory = editorHistory.slice(0, editorHistoryIndex + 1);


    editorHistory.push(JSON.stringify(json));
    editorHistoryIndex++;

    if (editorHistory.length > 20) {
        editorHistory.shift();
        editorHistoryIndex--;
    }
}


function undoAction() {
    if (!fabricCanvas) return;

    if (editorHistoryIndex > 0) {
        editorHistoryIndex--;
        const state = JSON.parse(editorHistory[editorHistoryIndex]);
        fabricCanvas.loadFromJSON(state, fabricCanvas.renderAll.bind(fabricCanvas));
        showNotification('Deshacer');
    } else {
        showNotification('No hay acciones para deshacer', 'error');
    }
}

function redoAction() {
    if (!fabricCanvas) return;

    if (editorHistoryIndex < editorHistory.length - 1) {
        editorHistoryIndex++;
        const state = JSON.parse(editorHistory[editorHistoryIndex]);
        fabricCanvas.loadFromJSON(state, fabricCanvas.renderAll.bind(fabricCanvas));
        showNotification('Rehacer');
    } else {
        showNotification('No hay acciones para rehacer', 'error');
    }
}

async function clearCanvas() {
    if (!fabricCanvas) return;

    if (!await drpConfirm('Se eliminaran todas las anotaciones del editor.', 'Limpiar anotaciones?', 'warning')) return;

    fabricCanvas.getObjects().forEach(obj => {
        fabricCanvas.remove(obj);
    });

    fabricCanvas.renderAll();
    saveToHistory();

    showNotification('Canvas limpiado');
}


// Reemplazo de la imagen de una evidencia ya cargada (editor, rotacion): primero la sube; si el servidor la RECHAZA
// (prueba o proyecto finalizado, sin permiso) no se cambia nada: queda la imagen anterior y se muestra el mensaje del
// servidor. Sin red o con error 5xx el cambio se aplica y la subida queda en la cola de reintentos (saveImageToDB).
async function _reemplazarImagenEvidencia(imageId, dataURL) {
    if (window.VS && window.VS.Storage) {
        const r = await window.VS.Storage.uploadEvidence(imageId, dataURL).catch(() => null);
        const c = _clasificarEscrituraEvidencia(r);
        if (c === 'rechazo') {
            showNotification(_mensajeRechazoEvidencia(r), 'error', 9000);
            return false;
        }
        await saveImageToDB(imageId, dataURL, { upload: c !== 'ok' }).catch(() => {});
        if (c === 'ok') {
            const pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
            if (pid) _markServerImageKnownPresent(pid, imageId);
        }
        return true;
    }
    await saveImageToDB(imageId, dataURL, { upload: false }).catch(() => {});
    return true;
}

async function confirmImageEditor() {
    if (!fabricCanvas || currentEditingIndex === null) return;

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[currentEditingIndex];
    if (!evidence) return;

    const dataURL = fabricCanvas.toDataURL({
        format: 'jpeg',
        quality: 0.9
    });

    // Subir imagen editada al servidor para sincronización multi-sesión.
    // saveToStorage() usa upload:false para evitar re-subir imágenes que
    // YA vienen del servidor; acá es una edición local nueva (se sube primero, ver _reemplazarImagenEvidencia).
    const _editImageId = evidenceImageKey(test, evidence);
    const _aceptada = await _reemplazarImagenEvidencia(_editImageId, dataURL);
    if (_aceptada) {
        evidence.image = dataURL;
        evidence.timestamp = new Date().toISOString();
    }

    if (!fabricCanvas) return;   // se cerro el editor mientras se subia
    fabricCanvas.dispose();
    fabricCanvas = null;
    currentEditingIndex = null;

    closeModal('modalImageEditor');

    renderWorkArea();
    if (!_aceptada) return;   // el servidor lo rechazo: queda la imagen anterior (ya se aviso)
    saveToStorage();

    showNotification('Imagen editada correctamente');
}

/* ====================================================================
   MÓDULO 4: EDICIÓN DE EVIDENCIAS
   ==================================================================== */

function editEvidence(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence) return;

    document.getElementById('editDescription').value = evidence.description || '';
    document.getElementById('editOperacion').value = evidence.operacion || '';
    document.getElementById('editResultado').value = evidence.resultado || '';

    // Datos de prueba (opcionales): usuario, rol, criterio. El TC NO se edita acá
    // — viene del test, se cambia editando la prueba si hace falta.
    const editUsuarioInput = document.getElementById('editUsuarioPrueba');
    const editRolInput = document.getElementById('editRolPrueba');
    const editCriterioInput = document.getElementById('editCriterioRef');
    if (editUsuarioInput) editUsuarioInput.value = evidence.usuarioPrueba || '';
    if (editRolInput) editRolInput.value = evidence.rolPrueba || '';
    if (editCriterioInput) editCriterioInput.value = evidence.criterioRef || '';

    // Refrescar datalists con valores recientes
    refreshTestDataDatalists();

    window.currentEditIndex = index;

    showModal('modalEditEvidence');
}

async function saveEditedEvidence() {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const index = window.currentEditIndex;
    const evidence = test.evidences[index];
    if (!evidence) return;

    const newDescription = document.getElementById('editDescription').value.trim();
    const newOperacion = document.getElementById('editOperacion').value.trim();
    const newResultado = document.getElementById('editResultado').value;

    // Datos de prueba (opcionales)
    const newUsuarioPrueba = (document.getElementById('editUsuarioPrueba')?.value || '').trim();
    const newRolPrueba = (document.getElementById('editRolPrueba')?.value || '').trim();
    const newCriterioRef = (document.getElementById('editCriterioRef')?.value || '').trim();

    if (!newDescription) {
        showNotification('La descripción no puede estar vacía', 'error');
        return;
    }

    if (!newOperacion) {
        showNotification('La operación probada no puede estar vacía', 'error');
        return;
    }

    // Actualizar evidencia (testCaseRef NO se toca acá — viene del test, no del modal)
    evidence.description = newDescription;
    evidence.operacion = newOperacion;
    evidence.resultado = newResultado;
    evidence.usuarioPrueba = newUsuarioPrueba;
    evidence.rolPrueba = newRolPrueba;
    evidence.criterioRef = newCriterioRef;
    // Backwards-compat: si la evidencia no tiene testCaseRef pero el test sí, heredarlo ahora.
    if (!evidence.testCaseRef && test.tcId) {
        evidence.testCaseRef = test.tcId;
    }

    // Memorizar para autocompletado
    rememberTestUserRoleUsage(newUsuarioPrueba, newRolPrueba, newCriterioRef);

    // Cerrar modal y actualizar
    closeModal('modalEditEvidence');
    renderWorkArea();
    saveToStorage();

    showNotification('Evidencia actualizada');
}

/**
 * Eliminar evidencia
 */
async function deleteEvidence(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence) return;
    if (_pruebaCongelada(test)) { showNotification('La prueba está finalizada: no se pueden borrar evidencias. Reabrila primero.', 'error'); return; }

    if (!await drpConfirm(`Se eliminara la evidencia paso #${String(evidence.step).padStart(3, '0')}.`, 'Eliminar evidencia?', 'danger')) {
        return;
    }

    // Reparar primero cualquier OTRA evidencia de este test sin uid -- renumberSteps corre
    // más abajo y afecta a todas las que queden, no solo a la que se está borrando (ver nota
    // junto a ensureTestEvidenceUidsMigrated).
    await ensureTestEvidenceUidsMigrated(test);

    // Borrar imagen del servidor (R2 + DB) y de IndexedDB antes de quitar del array.
    // Primero el servidor: si lo rechaza (prueba/proyecto finalizado, sin permiso) o no responde, NO se borra nada
    // del navegador ni de la pantalla y se muestra el mensaje del servidor. Solo se quita local con su confirmacion.
    if (!evidence.isEmpty && (evidence.image || evidence.hasImage)) {
        const imageId = evidenceImageKey(test, evidence);
        // Compat (2026-10-07): si esta evidencia es de antes del fix y nunca se auto-reparó
        // (nunca se leyó en esta sesión), la foto real puede seguir viviendo SOLO bajo la
        // clave vieja por step -- borrar también esa, o quedaría huérfana y un vecino que
        // más tarde herede ese mismo step (renumberSteps) podría "encontrarla" por el
        // fallback de loadEvidenceImage y mostrarla como propia -- el mismo bug original,
        // acotado a datos que todavía no pasaron por este fix.
        const ids = [imageId];
        if (evidence.step != null) {
            const legacyId = `${test.id}_evidence_${evidence.step}`;
            if (legacyId !== imageId) ids.push(legacyId);
        }
        if (window.VS && window.VS.Storage) {
            for (const id of ids) {
                const r = await window.VS.Storage.deleteEvidence(id).catch(() => ({ ok: false, error: 'No se pudo contactar con el servidor: la evidencia no se eliminó.' }));
                if (r && r.ok === false) {
                    showNotification(r.error || 'El servidor no permitió eliminar la evidencia.', 'error', 9000);
                    return;
                }
            }
        }
        for (const id of ids) deleteImageFromDB(id).catch(() => {});
    }

    // Eliminar del array en memoria
    test.evidences.splice(index, 1);

    // Renumerar pasos
    renumberSteps(test);

    // Sync: otros browsers ven el slot eliminado
    const _delProjId = window.ValidationSuite && window.ValidationSuite.projects &&
                       window.ValidationSuite.projects.getActiveId();
    if (_delProjId) _syncTestExecution(_delProjId, test).catch(() => {});

    // Actualizar
    renderWorkArea();
    renderTests();
    saveToStorage();

    showNotification('Evidencia eliminada');
}

/**
 * Duplicar evidencia
 */
async function duplicateEvidence(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence) return;

    // Crear copia -- uid SIEMPRE nuevo (evidencia físicamente distinta, ver nota junto a
    // evidenceImageKey). 2026-10-07: antes esta función no copiaba la imagen en absoluto
    // (a diferencia de duplicateTest/moveEvidenceToTest, que sí lo hacían) -- la "copia"
    // terminaba sin foto propia hasta que algo más la pisara.
    const duplicate = {
        ...evidence,
        step: test.evidences.length + 1,
        timestamp: new Date().toISOString(),
        description: evidence.description + ' (copia)',
        uid: _generateEvidenceUid(),
    };

    if (evidence.hasImage || evidence.image) {
        try {
            const imageData = await loadEvidenceImage(test, evidence);
            if (imageData) {
                await saveImageToDB(`${test.id}_evidence_${duplicate.uid}`, imageData);
                duplicate.hasImage = true;
            }
        } catch (e) { /* continuar sin imagen si falla la copia */ }
    }

    // Agregar al final
    test.evidences.push(duplicate);

    // Actualizar
    renderWorkArea();
    renderTests();
    saveToStorage();

    showNotification('Evidencia duplicada');
}

/**
 * Mover evidencia hacia ARRIBA
 */
async function moveEvidenceUp(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    // No se puede mover la primera hacia arriba
    if (index === 0) {
        showNotification('Ya está en la primera posición', 'error');
        return;
    }

    // El swap de abajo intercambia el step de dos evidencias -- si alguna no tiene uid
    // todavía, terminaría leyendo la foto de la otra por el step reciclado. Reparar primero.
    await ensureTestEvidenceUidsMigrated(test);

    // Intercambiar con la anterior
    const temp = test.evidences[index];
    test.evidences[index] = test.evidences[index - 1];
    test.evidences[index - 1] = temp;

    // Renumerar pasos
    renumberSteps(test);

    // Actualizar
    renderWorkArea();
    renderTests();
    saveToStorage();

    showNotification('Evidencia movida hacia arriba');
}

/**
 * Mover evidencia hacia ABAJO
 */
async function moveEvidenceDown(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    // No se puede mover la última hacia abajo
    if (index === test.evidences.length - 1) {
        showNotification('Ya está en la última posición', 'error');
        return;
    }

    // El swap de abajo intercambia el step de dos evidencias -- si alguna no tiene uid
    // todavía, terminaría leyendo la foto de la otra por el step reciclado. Reparar primero.
    await ensureTestEvidenceUidsMigrated(test);

    // Intercambiar con la siguiente
    const temp = test.evidences[index];
    test.evidences[index] = test.evidences[index + 1];
    test.evidences[index + 1] = temp;

    // Renumerar pasos
    renumberSteps(test);

    // Actualizar
    renderWorkArea();
    renderTests();
    saveToStorage();

    showNotification('Evidencia movida hacia abajo');
}

/**
 * Asignar resultado en batch a todas las evidencias con imagen
 * @param {string} resultado - 'PASA' | 'NO PASA' | 'PASA CON OBSERVACIONES' | 'NO APLICA'
 * @param {boolean} onlyEmpty - si true, solo aplica a las que aún tienen el resultado por defecto
 */
function batchSetResultado(resultado, onlyEmpty) {
    if (!activeTestId) return;
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const label = onlyEmpty ? 'los pasos sin resultado' : 'todos los pasos con imagen';
    if (!confirm('¿Marcar ' + label + ' como "' + resultado + '"?')) return;
    let count = 0;
    test.evidences.forEach(ev => {
        if (ev.isEmpty || !ev.image) return;
        if (onlyEmpty && ev.resultado && ev.resultado !== 'PASA') return;
        ev.resultado = resultado;
        count++;
    });
    saveToStorage();
    renderWorkArea();
    showNotification(count + ' paso(s) marcados como ' + resultado);
}

/**
 * Reemplazar imagen de evidencia existente
 */
function replaceEvidenceImage(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || evidence.type === 'table') {
        showNotification('Solo se pueden cambiar imágenes', 'error');
        return;
    }

    // Crear input temporal para seleccionar nueva imagen
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';

    input.onchange = function (e) {
        const file = e.target.files[0];
        if (!file) return;

        const reader = new FileReader();

        reader.onload = function (event) {
            const img = new Image();

            img.onload = function () {
                compressImage(img, (compressedDataURL, compressedSize) => {
                    // Actualizar evidencia existente
                    evidence.image = compressedDataURL;
                    evidence.size = formatBytes(compressedSize);
                    evidence.dimensions = `${img.width}x${img.height}`;
                    evidence.timestamp = new Date().toISOString();

                    // Actualizar UI
                    renderWorkArea();
                    saveToStorage();

                    showNotification('Imagen reemplazada correctamente');
                }, 'file');
            };

            img.src = event.target.result;
        };

        reader.readAsDataURL(file);
    };

    // Trigger file picker
    input.click();
}

/**
 * Mostrar modal para insertar ANTES
 */
function showInsertBeforeModal(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence) return;

    insertBeforeIndex = index;

    showNotification(`Próxima evidencia se insertará ANTES del paso #${String(evidence.step).padStart(3, '0')}`);
}

/**
 * Mover evidencia a otro test (placeholder - modal complejo)
 */
function moveEvidenceToTest(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence) return;

    // TODO: Modal de selección de test destino
    showNotification('Funcionalidad de mover entre tests en desarrollo');
}

/**
 * Crear evidencia vacía (placeholder)
 */
function createEmptyEvidence() {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) {
        showNotification('Selecciona una prueba primero', 'error');
        return;
    }

    const evidence = createEvidenceSlot({
        step: test.evidences.length + 1,
        image: null,
        description: 'Evidencia pendiente',
        resultado: '',
        timestamp: new Date().toISOString(),
        isEmpty: true,
        testName: test.name,
        executor: executor || document.getElementById('ejecutor').value.trim()
    });

    test.evidences.push(evidence);

    renderWorkArea();
    renderTests();
    saveToStorage();

    showNotification('Evidencia vacía creada - Arrastra una imagen para completarla');
}

/**
 * Manejar drop en placeholder vacío
 */
function handleDropOnPlaceholder(event, index) {
    event.preventDefault();
    event.currentTarget.classList.remove('drag-over');

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || !evidence.isEmpty) return;
    const _bloqueoSlot = _motivoBloqueoPrueba(test);
    if (_bloqueoSlot) { showNotification(_bloqueoSlot, 'error'); return; }

    const files = Array.from(event.dataTransfer.files).filter(f => f.type.startsWith('image/'));

    if (files.length === 0) {
        showNotification('No se detectó ninguna imagen', 'error');
        return;
    }

    const file = files[0];

    const reader = new FileReader();
    reader.onload = function (e) {
        const img = new Image();
        img.onload = function () {
            compressImage(img, async (compressedDataURL, compressedSize) => {
                evidence.image = compressedDataURL;
                evidence.size = formatBytes(compressedSize);
                evidence.dimensions = `${img.width}x${img.height}`;
                evidence.captureTimestamp = new Date().toISOString();
                evidence.isEmpty = false;
                if (evidence.resultado === 'OK') evidence.resultado = 'PASA';

                // Guardar en IndexedDB
                try {
                    await saveImageToDB(evidenceImageKey(test, evidence), compressedDataURL);
                } catch (err) { /* silenciar */ }

                renderWorkArea();
                renderTests();
                saveToStorage();

                const remaining = test.evidences.filter(ev => ev.isEmpty).length;
                showNotification(`Paso #${String(evidence.step).padStart(3, '0')} completado${remaining > 0 ? ` — ${remaining} restante${remaining > 1 ? 's' : ''}` : ' — Todas completas'}`);
            }, 'file');
        };
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
}

/**
 * Manejar click en placeholder para seleccionar archivo
 */
function handleClickPlaceholder(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    const evidence = test.evidences[index];
    if (!evidence || !evidence.isEmpty) return;

    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';

    input.onchange = function (e) {
        const file = e.target.files[0];
        if (!file) return;

        const reader = new FileReader();
        reader.onload = function (ev) {
            const img = new Image();
            img.onload = function () {
                compressImage(img, async (compressedDataURL, compressedSize) => {
                    evidence.image = compressedDataURL;
                    evidence.size = formatBytes(compressedSize);
                    evidence.dimensions = `${img.width}x${img.height}`;
                    evidence.captureTimestamp = new Date().toISOString();
                    evidence.isEmpty = false;
                    if (evidence.resultado === 'OK') evidence.resultado = 'PASA';

                    try {
                        await saveImageToDB(evidenceImageKey(test, evidence), compressedDataURL);
                    } catch (err) { /* silenciar */ }

                    renderWorkArea();
                    renderTests();
                    saveToStorage();

                    const remaining = test.evidences.filter(evx => evx.isEmpty).length;
                    showNotification(`Paso #${String(evidence.step).padStart(3, '0')} completado${remaining > 0 ? ` — ${remaining} restante${remaining > 1 ? 's' : ''}` : ' — Todas completas'}`);
                }, 'file');
            };
            img.src = ev.target.result;
        };
        reader.readAsDataURL(file);
    };

    input.click();
}

/* ====================================================================
   EVENT LISTENERS DE INPUTS DE ARCHIVOS
   ==================================================================== */

// Upload de imagen individual
document.getElementById('uploadImageInput')?.addEventListener('change', function (e) {
    const files = Array.from(e.target.files);
    if (files.length === 0) return;

    if (files.length === 1) {
        handleImageUpload(files[0]);
    } else {
        handleMultipleImages(files);
    }

    // Limpiar input
    this.value = '';
});

// Upload de carpeta completa
document.getElementById('uploadFolderInput')?.addEventListener('change', function (e) {
    const files = Array.from(e.target.files).filter(f => f.type.startsWith('image/'));

    if (files.length === 0) {
        showNotification('No se encontraron imágenes en la carpeta', 'error');
        return;
    }

    handleMultipleImages(files);

    // Limpiar input
    this.value = '';
});

// Agregar UN doc al paquete (versión single-file de Cargar Paquete).
// Usa loadPackageFiles para mantener consistencia: aplica el mismo filtro
// (URS/RA/IRA/PIQ/POQ/PPQ) y activa protocolos si corresponde. Útil cuando
// el usuario se olvidó de incluir un doc en la carga inicial multi-archivo.
//
// Si el JSON es una sesión gestor exportada (sin `type`, con `tests`+`version`)
// loadPackageFiles también la detecta y restaura — comportamiento idéntico
// al multi-file picker.
document.getElementById('importJSONInput')?.addEventListener('change', async function (e) {
    const file = e.target.files[0];
    if (file) {
        await loadPackageFiles([file]);
    }
    this.value = '';
});

// Cargar Sesión (mismo que importar JSON)
document.getElementById('loadSessionInput')?.addEventListener('change', function (e) {
    const file = e.target.files[0];
    if (file) {
        // console.log('🔵 CARGAR SESIÓN - Archivo seleccionado:', file.name);
        importSessionJSON(file);
    }
    this.value = '';
});

// Fase B.2 — Cargar paquete documental (multi-file)
document.getElementById('loadPackageInput')?.addEventListener('change', function (e) {
    const files = e.target.files;
    if (files && files.length > 0) {
        loadPackageFiles(files);
    }
    this.value = '';
});

/* ====================================================================
   MÓDULO 7: FINALIZACIÓN
   ==================================================================== */

/**
 * Finalizar prueba
 */
async function finalizeTest() {
    if (!activeTestId) {
        showNotification('Selecciona una prueba', 'error');
        return;
    }

    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;

    // Si la carpeta, el protocolo o el proyecto ya están finalizados, el servidor no va a aceptar esta finalización: se dice acá.
    if (!test.finalized && _motivoBloqueoPrueba(test)) {
        showNotification('No se puede finalizar la prueba: ' + _motivoBloqueoPrueba(test).replace(/^Bloqueado: /, 'el ').replace(/ finalizado$/, ' ya está finalizado') + '.', 'error');
        return;
    }
    if (test.evidences.filter(e => !e.isEmpty).length === 0) {
        showNotification('La prueba debe tener al menos 1 evidencia con imagen', 'error');
        return;
    }

    const conclusion = document.getElementById('testConclusion').value.trim();
    const resultado = document.getElementById('testResultado').value;

    if (!conclusion) {
        showNotification('Debes ingresar una conclusión', 'error');
        return;
    }
    if (!resultado) {
        showNotification('Elegí el resultado general de la prueba', 'error');
        return;
    }

    test.finalized = true;
    test.conclusion = conclusion;
    test.resultado = resultado;
    test.finalizedDate = new Date().toISOString();

    closeModal('modalFinalizeTest');
    renderWorkArea();
    renderTests();
    saveToStorage();

    // Sync granular: Federico ve el resultado en < 5 segundos via poll
    const _finProjId = window.ValidationSuite && window.ValidationSuite.projects &&
                       window.ValidationSuite.projects.getActiveId();
    if (_finProjId) _syncTestExecution(_finProjId, test, { alFinalizar: true }).catch(() => {});

    showNotification(`Prueba "${test.name}" finalizada`);
}

async function reopenTest() {
    const test = tests.find(t => t.id === activeTestId);
    if (!test || !test.finalized) return;
    if (_proyectoCerradoConocido()) { showNotification(_vsMotivoTexto('proyecto_cerrado'), 'error'); return; }

    // Bloquear si la carpeta ya está finalizada
    const parentGroup = groups.find(g => g.id === test.groupId);
    if (parentGroup && parentGroup.finalized) {
        showNotification(`No se puede reabrir: la carpeta "${parentGroup.name}" está finalizada`, 'error');
        return;
    }

    // Bloquear si el proyecto está finalizado
    if (projectData.finalized) {
        showNotification('No se puede reabrir: el proyecto está finalizado', 'error');
        return;
    }

    if (!await drpConfirm(`Se eliminara la conclusion de "${escUsuario(test.name)}".`, 'Reabrir prueba?', 'warning')) {
        return;
    }

    test.finalized = false;
    delete test.conclusion;
    delete test.resultado;
    delete test.finalizedDate;

    renderWorkArea();
    renderTests();
    saveToStorage();

    // Sync granular: otros browsers ven el estado limpio en < 5 segundos
    const _reopProjId = window.ValidationSuite && window.ValidationSuite.projects &&
                        window.ValidationSuite.projects.getActiveId();
    if (_reopProjId) _syncTestExecution(_reopProjId, test).catch(() => {});

    showNotification(`Prueba "${test.name}" reabierta`);
}

/**
 * Reabrir carpeta finalizada
 */
async function reopenFolder(groupId) {
    const group = groups.find(g => g.id === groupId);
    if (!group || !group.finalized) return;
    if (_proyectoCerradoConocido()) { showNotification(_vsMotivoTexto('proyecto_cerrado'), 'error'); return; }

    if (projectData.finalized) {
        showNotification('No se puede reabrir: el proyecto está finalizado', 'error');
        return;
    }

    if (!await drpConfirm(`Se eliminara la conclusion de "${escUsuario(group.name)}".\n\nLas pruebas permaneceran finalizadas (podes reabrirlas individualmente).`, 'Reabrir carpeta?', 'warning')) {
        return;
    }

    group.finalized = false;
    delete group.conclusion;
    delete group.resultado;
    delete group.finalizedDate;

    renderTests();
    renderWorkArea();
    saveToStorage();
    showNotification(`Carpeta "${group.name}" reabierta`);
}

/**
 * Finalizar carpeta
 */
function finalizeFolder() {
    // Obtener carpeta activa desde la prueba activa
    const test = tests.find(t => t.id === activeTestId);
    if (!test || !test.groupId) {
        showNotification('Selecciona una prueba de una carpeta', 'error');
        return;
    }

    const group = groups.find(g => g.id === test.groupId);
    if (!group) return;

    // Validar que todas las pruebas estén finalizadas
    const groupTests = tests.filter(t => t.groupId === group.id);
    const unfinalizedTests = groupTests.filter(t => !t.finalized);

    if (unfinalizedTests.length > 0) {
        showNotification(`Finaliza todas las pruebas primero (${unfinalizedTests.length} pendientes)`, 'error');
        return;
    }

    const conclusion = document.getElementById('folderConclusion').value.trim();
    const resultado = document.getElementById('folderResultado').value;

    if (!conclusion) {
        showNotification('Debes ingresar una conclusión', 'error');
        return;
    }

    group.finalized = true;
    group.conclusion = conclusion;
    group.resultado = resultado;
    group.finalizedDate = new Date().toISOString();

    closeModal('modalFinalizeFolder');
    renderTests();
    saveToStorage();

    showNotification(`Carpeta "${group.name}" finalizada`);
}

/**
 * Estado pendiente del modal de finalización: indica si confirmar dispara
 * finalizar proyecto o finalizar protocolo. Reseteado al cerrar.
 *   { kind: 'project' | 'protocol', protocolId?: string }
 */
let pendingFinalize = null;
window.pendingFinalize = null;

/**
 * Abre el modal de finalizar para un protocolo específico.
 * Valida que todas sus pruebas + carpetas estén finalizadas antes de abrir.
 */
function finalizeProtocol(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol) {
        showNotification('Protocolo no encontrado', 'error');
        return;
    }
    if (protocol.finalized) {
        showNotification(`El protocolo ${protocol.code} ya está finalizado`, 'error');
        return;
    }
    const groupsP = groups.filter(g => g.protocolId === protocolId);
    const testsP = tests.filter(t => groupsP.some(g => g.id === t.groupId));

    if (testsP.length === 0) {
        showNotification(`El protocolo ${protocol.code} no tiene pruebas`, 'error');
        return;
    }
    const unfTests = testsP.filter(t => !t.finalized);
    if (unfTests.length > 0) {
        showNotification(`Finaliza todas las pruebas del protocolo primero (${unfTests.length} pendientes)`, 'error');
        return;
    }
    const unfGroups = groupsP.filter(g => !g.finalized);
    if (unfGroups.length > 0) {
        showNotification(`Finaliza todas las carpetas del protocolo primero (${unfGroups.length} pendientes: ${unfGroups.map(g => g.name).join(', ')})`, 'error');
        return;
    }

    // Reusar el mismo modal del proyecto, pero cambiando el título y el scope
    pendingFinalize = { kind: 'protocol', protocolId: protocolId };
    window.pendingFinalize = pendingFinalize;

    // Personalizar título del modal si está disponible
    const modal = document.getElementById('modalFinalizeProject');
    if (modal) {
        const h3 = modal.querySelector('h3');
        if (h3) h3.textContent = `Finalizar protocolo: ${protocol.code}`;
        const conclusionInput = document.getElementById('projectConclusion');
        if (conclusionInput) conclusionInput.value = '';
        const resInput = document.getElementById('projectResultado');
        if (resInput) resInput.value = '';   // sin selección: hay que elegir el resultado
        modal.style.display = 'flex';
    }
}

/**
 * Reabre un protocolo finalizado. No cascadea a sus tests/grupos:
 * solo el protocolo queda reabierto. Tests y grupos ya finalizados
 * mantienen su estado individual.
 */
function reopenProtocol(protocolId) {
    const protocol = protocols.find(p => p.id === protocolId);
    if (!protocol || !protocol.finalized) {
        showNotification('El protocolo no está finalizado', 'error');
        return;
    }
    if (_proyectoCerradoConocido()) {
        showNotification('No se puede reabrir un protocolo: el proyecto está finalizado y no admite cambios.', 'error');
        return;
    }
    protocol.finalized = false;
    delete protocol.conclusion;
    delete protocol.resultado;
    delete protocol.finalizedDate;
    renderTests();
    if (typeof renderWorkArea === 'function') renderWorkArea();
    saveToStorage();
    showNotification(`Protocolo ${protocol.code} reabierto`);
}

window.finalizeProtocol = finalizeProtocol;
window.reopenProtocol = reopenProtocol;

/**
 * Finalizar proyecto
 */
function finalizeProject() {
    // Si el modal está siendo usado por el flow de protocolo, despachar a la función específica
    if (pendingFinalize && pendingFinalize.kind === 'protocol') {
        return finalizeProtocolFromModal();
    }

    // Validar que haya al menos 1 prueba
    if (tests.length === 0) {
        showNotification('El proyecto debe tener al menos 1 prueba', 'error');
        return;
    }

    // Validar que todas las pruebas estén finalizadas
    const unfinalizedTests = tests.filter(t => !t.finalized);
    if (unfinalizedTests.length > 0) {
        showNotification(`Finaliza todas las pruebas primero (${unfinalizedTests.length} pendientes)`, 'error');
        return;
    }

    // Validar que todas las carpetas estén finalizadas
    const unfinalizedGroups = groups.filter(g => !g.finalized);
    if (unfinalizedGroups.length > 0) {
        showNotification(`Finaliza todas las carpetas primero (${unfinalizedGroups.length} pendientes: ${unfinalizedGroups.map(g => g.name).join(', ')})`, 'error');
        return;
    }

    // Validar que todos los protocolos estén finalizados (multi-protocolo)
    const unfinalizedProtos = protocols.filter(p => !p.finalized);
    if (unfinalizedProtos.length > 0 && protocols.length > 1) {
        showNotification(`Finaliza todos los protocolos primero (${unfinalizedProtos.length} pendientes: ${unfinalizedProtos.map(p => p.code).join(', ')})`, 'error');
        return;
    }

    const conclusion = document.getElementById('projectConclusion').value.trim();
    const resultado = document.getElementById('projectResultado').value;

    if (!conclusion) {
        showNotification('Debes ingresar una conclusión', 'error');
        return;
    }
    if (!resultado) {
        showNotification('Elegí el resultado del protocolo', 'error');
        return;
    }

    projectData.finalized = true;
    projectData.conclusion = conclusion;
    projectData.resultado = resultado;
    projectData.finalizedDate = new Date().toISOString();

    closeModal('modalFinalizeProject');
    pendingFinalize = null;
    window.pendingFinalize = null;
    renderTests();
    saveToStorage();

    showNotification('PROYECTO FINALIZADO - Todo bloqueado');
}

/**
 * Variante de finalización despachada desde el modal cuando pendingFinalize
 * apunta a un protocolo. Toma los mismos inputs (conclusión + resultado) pero
 * marca solo el protocolo objetivo, sin tocar otros protocolos del paquete.
 */
function finalizeProtocolFromModal() {
    const scope = pendingFinalize;
    if (!scope || scope.kind !== 'protocol') return;
    const protocol = protocols.find(p => p.id === scope.protocolId);
    if (!protocol) {
        showNotification('Protocolo no encontrado en el modal', 'error');
        return;
    }
    const conclusion = (document.getElementById('projectConclusion') || {}).value;
    const resultado = (document.getElementById('projectResultado') || {}).value;
    if (!conclusion || !conclusion.trim()) {
        showNotification('Debes ingresar una conclusión', 'error');
        return;
    }
    if (!resultado) {
        showNotification('Elegí el resultado del protocolo', 'error');
        return;
    }
    protocol.finalized = true;
    protocol.conclusion = conclusion.trim();
    protocol.resultado = resultado || '';
    protocol.finalizedDate = new Date().toISOString();

    // Restaurar título del modal por si la próxima apertura es de proyecto
    const modal = document.getElementById('modalFinalizeProject');
    if (modal) {
        const h3 = modal.querySelector('h3');
        if (h3) h3.textContent = 'Finalizar proyecto';
    }
    closeModal('modalFinalizeProject');
    pendingFinalize = null;
    window.pendingFinalize = null;
    renderTests();
    if (typeof renderWorkArea === 'function') renderWorkArea();
    saveToStorage();
    showNotification(`Protocolo ${protocol.code} finalizado`);
}

/* ====================================================================
   FUNCIONES PLACEHOLDER (A IMPLEMENTAR EN PRÓXIMO MÓDULO)
   ==================================================================== */

/**
 * Validar campos obligatorios del sistema
 */
function validateSystemInfo() {
    const empresa = document.getElementById('empresa').value.trim();
    const nombreSistema = document.getElementById('nombreSistema').value.trim();
    const codigoSistema = document.getElementById('codigoSistema').value.trim();
    const proveedor = document.getElementById('proveedor').value.trim();
    const ejecutorVal = document.getElementById('ejecutor').value.trim();

    const missing = [];

    if (!empresa) missing.push('Empresa');
    if (!nombreSistema) missing.push('Nombre del Sistema');
    if (!codigoSistema) missing.push('Código del Sistema');
    if (!proveedor) missing.push('Proveedor');
    if (!ejecutorVal) missing.push('Ejecutor');

    if (missing.length > 0) {
        drpAlert('Campos faltantes:\n\n' + missing.map(m => '• ' + m).join('\n') + '\n\nCompletalos en «Contexto del sistema» (o en Editar proyecto) y volvé a exportar.', 'Campos obligatorios', 'warning');
        return false;
    }

    return true;
}

/**
 * Exportar a Excel - Matriz de Trazabilidad
 */
function exportToExcel() {
    // Validar campos obligatorios
    if (!validateSystemInfo()) {
        return;
    }

    const hasPackage = Array.isArray(packageDocs) && packageDocs.length > 0;
    if (tests.length === 0 && !hasPackage) {
        showNotification('No hay pruebas ni paquete documental para exportar', 'error');
        return;
    }

    // ════════════════════════════════════════════════════════════════════
    // PATH NUEVO: si hay paquete documental, generar libro multi-hoja
    // consumiendo el matrix-builder (source-of-truth unificado).
    // Si no hay paquete, cae al export legacy de 2 hojas (preservado).
    // ════════════════════════════════════════════════════════════════════
    const VS = window.ValidationSuite;
    if (hasPackage && VS && VS.matrixBuilder && typeof VS.matrixBuilder.build === 'function') {
        try {
            const matrix = VS.matrixBuilder.build({
                packageDocs: packageDocs,
                tests: tests,
                groups: groups,
                protocols: protocols,
                systemInfo: systemInfo,
                executor: executor,
                projectData: projectData
            });
            const wb = XLSX.utils.book_new();
            // Orden lógico: ejecutivo primero, detalle al final.
            const sheetOrder = [
                'Resumen Ejecutivo',
                'Trazabilidad URS-TC-RA',
                'Test Cases',
                'Pruebas Gestor',
                'Conclusiones',
                'Evidencias',
                'Hallazgos',
                'Manifest Paquete'
            ];
            sheetOrder.forEach(name => {
                const aoa = matrix.sheets[name];
                if (!aoa) return;
                const ws = XLSX.utils.aoa_to_sheet(aoa);
                XLSX.utils.book_append_sheet(wb, ws, name.substring(0, 31)); // Excel limit
            });
            const pkgCode = (packageDocs[0] && packageDocs[0].data && packageDocs[0].data.package && packageDocs[0].data.package.code)
                || systemInfo.codigoSistema
                || 'PKG';
            const filename = `Matriz_${pkgCode}_${window.ValidationSuite.aexCustodia.fechaLocal()}.xlsx`;
            XLSX.writeFile(wb, filename);
            const kpis = matrix.kpis;
            showNotification(`Excel exportado (${sheetOrder.length} hojas). TCs según los informes del paquete: ${kpis.totalTcsEjecutados} ejecutados · ${kpis.pass} PASS · ${kpis.fail} FAIL · ${kpis.obs} OBS · Estado: ${kpis.estadoGlobal}`);
            return;
        } catch (err) {
            console.error('matrix-builder export failed, fallback to legacy:', err);
            showNotification('Advertencia: export ampliado falló, generando export legacy', 'error');
            // continúa al path legacy abajo
        }
    }

    const data = [];

    // Headers
    data.push(['MATRIZ DE TRAZABILIDAD - ALFA']);
    data.push([]);
    data.push(['Empresa:', systemInfo.empresa || '']);
    data.push(['Sistema:', systemInfo.nombreSistema || '']);
    data.push(['Código:', systemInfo.codigoSistema || '']);
    data.push(['Ejecutor:', executor || '']);
    data.push(['Fecha Exportación:', new Date().toLocaleDateString('es-AR')]);
    data.push([]);

    // Headers de tabla
    data.push([
        'Protocolo',
        'Carpeta',
        'Prueba',
        'Total Evidencias',
        'PASA',
        'NO PASA',
        'PASA CON OBS',
        'NO APLICA',
        'Estado',
        'Resultado',
        'Fecha Finalización'
    ]);

    // Datos de pruebas
    tests.forEach(test => {
        const group = groups.find(g => g.id === test.groupId);
        const protocol = group ? protocols.find(p => p.id === group.protocolId) : null;

        // Contar resultados (los casilleros vacios no son evidencia)
        const evReales = test.evidences.filter(e => !e.isEmpty);
        const passCount = evReales.filter(e => e.resultado === 'PASA').length;
        const failCount = evReales.filter(e => e.resultado === 'NO PASA').length;
        const obsCount = evReales.filter(e => e.resultado === 'PASA CON OBSERVACIONES').length;
        const naCount = evReales.filter(e => e.resultado === 'NO APLICA').length;

        data.push([
            protocol ? protocol.name : 'Sin Protocolo',
            group ? group.name : 'Sin Carpeta',
            test.name,
            evReales.length,
            passCount,
            failCount,
            obsCount,
            naCount,
            test.finalized ? 'FINALIZADO' : 'En Proceso',
            test.resultado || '',
            test.finalizedDate ? (isNaN(new Date(test.finalizedDate).getTime()) ? '\u2014' : new Date(test.finalizedDate).toLocaleDateString('es-AR')) : ''
        ]);
    });

    // Resumen
    data.push([]);
    data.push(['RESUMEN']);
    data.push(['Total Protocolos:', protocols.length]);
    data.push(['Total Carpetas:', groups.length]);
    data.push(['Total Pruebas:', tests.length]);
    data.push(['Total Evidencias:', tests.reduce((sum, t) => sum + t.evidences.filter(e => !e.isEmpty).length, 0)]);
    data.push(['Pruebas Finalizadas:', tests.filter(t => t.finalized).length]);
    data.push(['Pruebas Pendientes:', tests.filter(t => !t.finalized).length]);

    // Crear workbook
    const ws = XLSX.utils.aoa_to_sheet(data);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Matriz Trazabilidad');

    // ==========================================
    // HOJA 2: DETALLE DE EVIDENCIAS
    // ==========================================
    const dataEvidencias = [];

    // Headers
    dataEvidencias.push(['DETALLE DE EVIDENCIAS']);
    dataEvidencias.push([]);
    dataEvidencias.push(['Empresa:', systemInfo.empresa || '']);
    dataEvidencias.push(['Sistema:', systemInfo.nombreSistema || '']);
    dataEvidencias.push(['Ejecutor:', executor || '']);
    dataEvidencias.push([]);

    // Headers de tabla
    dataEvidencias.push([
        'Protocolo',
        'Carpeta',
        'Prueba',
        'Paso',
        'Descripción',
        'Resultado',
        'Fecha/Hora Captura',
        'Fecha/Hora Guardado',
        'Ejecutor',
        'Tamaño',
        'Dimensiones',
        'Archivo Original',
        'Ruta Relativa',
        'Fecha Captura EXIF',
        'Cámara'
    ]);

    // Datos de evidencias
    tests.forEach(test => {
        const group = groups.find(g => g.id === test.groupId);
        const protocol = group ? protocols.find(p => p.id === group.protocolId) : null;

        test.evidences.forEach(evidence => {
            // Saltear evidencias vacías
            if (evidence.isEmpty) return;

            dataEvidencias.push([
                protocol ? protocol.name : 'Sin Protocolo',
                group ? group.name : 'Sin Carpeta',
                test.name,
                evidence.step,
                evidence.description || '',
                evidence.resultado || 'Sin resultado',
                evidence.captureTimestamp ? formatDateTime24h(evidence.captureTimestamp) : '',
                evidence.timestamp ? formatDateTime24h(evidence.timestamp) : '',
                evidence.executor || '',
                evidence.size || '',
                evidence.dimensions || '',
                evidence.exif?.originalFileName || '',
                evidence.exif?.relativePath || '',
                evidence.exif?.captureDate ? formatDateTime24h(evidence.exif.captureDate) : '',
                evidence.exif?.cameraModel ? `${evidence.exif.cameraMake || ''} ${evidence.exif.cameraModel}`.trim() : ''
            ]);
        });
    });

    const wsEvidencias = XLSX.utils.aoa_to_sheet(dataEvidencias);
    XLSX.utils.book_append_sheet(wb, wsEvidencias, 'Detalle Evidencias');

    // Exportar
    const filename = `Matriz_Trazabilidad_${systemInfo.codigoSistema || 'VSC'}_${window.ValidationSuite.aexCustodia.fechaLocal()}.xlsx`;
    XLSX.writeFile(wb, filename);

    showNotification('Excel exportado correctamente (2 hojas)');
}

/* ====================================================================
   ATAJOS DE TECLADO
   ==================================================================== */

document.addEventListener('keydown', function (e) {
    // Escape para cerrar modales
    if (e.key === 'Escape') {
        const activeModal = document.querySelector('.modal.active');
        if (activeModal) {
            activeModal.classList.remove('active');
        }
    }

    // Ctrl+S para guardar
    if (e.ctrlKey && e.key === 's') {
        e.preventDefault();
        saveToStorage();
        showNotification('Sesión guardada');
    }
});


/* ====================================================================
   PROTECCIÓN ANTI-PÉRDIDA DE DATOS
   ==================================================================== */

/**
 * Detectar cierre de ventana/pestaña
 */
// Sin warning nativo de beforeunload: los datos se persisten automáticamente
// en cada cambio (saveToStorage → localStorage + IndexedDB), así que cerrar
// la pestaña no implica pérdida. El popup negro del navegador molestaba más
// de lo que protegía.

/**
 * Borrar SOLO las imágenes (R2 + IndexedDB) sin tocar tests ni proyecto.
 * Pone todos los slots de evidencia en isEmpty=true para que se puedan recargar.
 */
async function clearEvidenceImagesOnly() {
    const projId = window.ValidationSuite && window.ValidationSuite.projects &&
                   window.ValidationSuite.projects.getActiveId();
    if (!projId) { showNotification('No hay proyecto activo', 'error'); return; }

    if (!await drpConfirm(
        'Se borrarán TODAS las imágenes de evidencia del servidor (R2) y de este navegador.\n' +
        'Los tests, conclusiones y resultados NO se borran.\n' +
        'Las imágenes deberán volver a cargarse.',
        'Borrar imágenes del servidor', 'danger'
    )) return;

    showNotification('Borrando imágenes del servidor…', 'info');

    // 1. Borrar de R2 + evidence_images + test_executions en el servidor. Si lo rechaza (proyecto o pruebas
    //    finalizadas, sin permiso) o no responde, no se toca nada del navegador y se muestra el mensaje del servidor.
    if (window.VS && window.VS.Storage) {
        const r = await window.VS.Storage.deleteAllEvidence(projId).catch(() => null);
        if (!r || !r.data || r.data.ok !== true) {
            showNotification((r && r.data && r.data.error) || 'No se pudo contactar con el servidor: las imágenes no se borraron.', 'error', 9000);
            return;
        }
    }

    // 2. Borrar de IndexedDB local
    if (db) await clearAllImagesFromDB().catch(() => {});

    // 3. Vaciar las imágenes en memoria (sin borrar la estructura de evidencias)
    for (const test of (tests || [])) {
        for (const ev of (test.evidences || [])) {
            ev.image = null;
            ev.hasImage = false;
            ev._imgLoading = false;
            ev._imgFailed = false;
            ev.captureTimestamp = null;
        }
    }

    renderWorkArea();
    renderTests();
    showNotification('Imágenes borradas. Podés volver a cargar fotos.', 'success');
}

/**
 * Confirmar limpieza de cache
 */
async function confirmClearCache(downloadBackup) {
    // Cerrar modal
    const modal = document.getElementById('modalClearCache');
    modal.style.display = 'none';
    window.restoreKeyboard();

    if (downloadBackup) {
        // Descargar backup primero
        showNotification('Descargando backup antes de limpiar...', 'info');
        await exportSessionJSON();

        // Esperar 2 segundos para que se descargue
        await new Promise(resolve => setTimeout(resolve, 2000));
    }

    // Ejecutar limpieza COMPLETA
    try {
        // 1. Limpiar TODO el localStorage (no solo items específicos)
        localStorage.clear();
    // //         console.log('✅ localStorage completamente limpiado');

        // 2. Limpiar IndexedDB (imágenes)
        if (db) {
            await clearAllImagesFromDB();
        }

        // 3. Resetear variables globales del sistema
        protocols = [];
        groups = [];
        tests = [];
        activeTestId = null;
        activeProtocolId = null;

        systemInfo = {
            empresa: '',
            nombreSistema: '',
            codigoSistema: '',
            fabricante: '',
            version: '',
            entorno: ''
        };

        projectData = {
            ejecutor: '',
            revisor: '',
            aprobador: '',
            version: ''
        };

        executor = '';

    // //         console.log('✅ Variables del sistema reseteadas');

        showNotification('Sistema limpiado completamente - Recargando...', 'success');

        setTimeout(() => {
            location.reload();
        }, 1500);
    } catch (error) {
    // //         console.error('❌ Error limpiando sistema:', error);
        showNotification('Error al limpiar sistema: ' + error.message, 'error');
    }
}

/**
 * Cancelar limpieza de cache
 */
function cancelClearCache() {
    const modal = document.getElementById('modalClearCache');
    modal.style.display = 'none';
    window.restoreKeyboard();
    showNotification('Limpieza cancelada', 'info');
}

function initExportModalHandlers() {
    const radioButtons = document.querySelectorAll('input[name="exportType"]');

    // Event listeners para mostrar/ocultar selector de carpetas
    radioButtons.forEach(radio => {
        radio.addEventListener('change', () => {
            toggleFolderSelector();
        });
    });

    // Inicializar
    toggleFolderSelector();
}

/**
 * Llenar selector de carpetas en modal de exportación
 */
/**
 * Poblar selector de pruebas en modal de exportación
 */
function populateTestSelector() {
    const testSelector = document.getElementById('testSelector');
    if (!testSelector) return;

    // Limpiar opciones existentes
    testSelector.innerHTML = '';

    // Obtener todas las pruebas
    if (tests.length === 0) {
        testSelector.innerHTML = '<option value="">No hay pruebas creadas</option>';
        return;
    }

    // Agrupar pruebas por carpeta para mejor UX
    const testsWithoutFolder = tests.filter(t => !t.groupId);
    const testsWithFolder = tests.filter(t => t.groupId);

    // Primero: prueba activa (si hay)
    if (activeTestId) {
        const activeTest = tests.find(t => t.id === activeTestId);
        if (activeTest) {
            const evidenceCount = activeTest.evidences.filter(e => !e.isEmpty).length;
            testSelector.innerHTML += `<option value="${escUsuario(activeTest.id)}" selected>${escUsuario(activeTest.name)} (${evidenceCount} evidencias) - Prueba actual</option>`;
        }
    }

    // Segundo: pruebas sin carpeta
    testsWithoutFolder.forEach(test => {
        if (test.id !== activeTestId) {
            const evidenceCount = test.evidences.filter(e => !e.isEmpty).length;
            testSelector.innerHTML += `<option value="${escUsuario(test.id)}">${escUsuario(test.name)} (${evidenceCount} evidencias)</option>`;
        }
    });

    // Tercero: pruebas agrupadas por carpeta
    const groupedByFolder = {};
    testsWithFolder.forEach(test => {
        if (!groupedByFolder[test.groupId]) {
            groupedByFolder[test.groupId] = [];
        }
        groupedByFolder[test.groupId].push(test);
    });

    Object.keys(groupedByFolder).forEach(groupId => {
        const group = groups.find(g => g.id === groupId);
        const groupTests = groupedByFolder[groupId];

        groupTests.forEach(test => {
            if (test.id !== activeTestId) {
                const evidenceCount = test.evidences.filter(e => !e.isEmpty).length;
                const groupName = group ? group.name : 'Sin carpeta';
                testSelector.innerHTML += `<option value="${escUsuario(test.id)}">${escUsuario(test.name)} (${evidenceCount} evidencias) - ${escUsuario(groupName)}</option>`;
            }
        });
    });
}

function populateFolderSelector() {
    const folderSelector = document.getElementById('folderSelector');
    if (!folderSelector) return;

    // Limpiar opciones existentes
    folderSelector.innerHTML = '';

    // Obtener carpetas con pruebas
    const foldersWithTests = groups.filter(g => {
        const testsInFolder = tests.filter(t => t.groupId === g.id);
        return testsInFolder.length > 0;
    });

    if (foldersWithTests.length === 0) {
        folderSelector.innerHTML = '<option value="">No hay carpetas con pruebas</option>';
        return;
    }

    // Agregar opción por defecto
    if (activeTestId) {
        const activeTest = tests.find(t => t.id === activeTestId);
        if (activeTest && activeTest.groupId) {
            const activeGroup = groups.find(g => g.id === activeTest.groupId);
            if (activeGroup) {
                folderSelector.innerHTML += `<option value="${escUsuario(activeGroup.id)}" selected>${escUsuario(activeGroup.name)} (carpeta actual)</option>`;
            }
        }
    }

    // Agregar todas las carpetas
    foldersWithTests.forEach(group => {
        const testsCount = tests.filter(t => t.groupId === group.id).length;
        const isActive = activeTestId && tests.find(t => t.id === activeTestId)?.groupId === group.id;

        if (!isActive) {
            folderSelector.innerHTML += `<option value="${escUsuario(group.id)}">${escUsuario(group.name)} (${testsCount} pruebas)</option>`;
        }
    });
}

/**
 * Mostrar/ocultar selector de carpeta según tipo de export
 */
function toggleFolderSelector() {
    const folderRadio = document.querySelector('input[name="exportType"][value="folder"]');
    const folderSelectorContainer = document.getElementById('folderSelectorContainer');

    if (!folderRadio || !folderSelectorContainer) return;

    if (folderRadio.checked) {
        folderSelectorContainer.style.display = 'block';
        populateFolderSelector();
    } else {
        folderSelectorContainer.style.display = 'none';
    }
}

/**
 * Validar conclusión antes de exportar
 */
function validateConclusionBeforeExport() {
    const selectedType = document.querySelector('input[name="exportType"]:checked');
    if (!selectedType) {
        drpAlert('Seleccioná un tipo de exportación', 'Exportación', 'warning');
        return { valid: false };
    }

    const typeValue = selectedType.value;

    // EVIDENCIA INDIVIDUAL - No requiere finalización
    if (typeValue === 'evidence') {
        return { valid: true };
    }

    // PRUEBA - Verificar que esté finalizada
    if (typeValue === 'test') {
        const testSelector = document.getElementById('testSelector');
        const selectedTestId = testSelector?.value;

        if (!selectedTestId) {
            drpAlert('Seleccioná una prueba para exportar', 'Exportación', 'warning');
            return { valid: false };
        }

        const test = tests.find(t => t.id === selectedTestId);
        if (!test) {
            drpAlert('Prueba no encontrada', 'Error', 'error');
            return { valid: false };
        }
        if (!test.finalized) {
            drpAlert('La prueba debe estar finalizada antes de exportar.\n\nUsa el botón "Finalizar prueba" en el panel CIERRE.', 'Prueba no finalizada', 'warning');
            return { valid: false };
        }
        return { valid: true, conclusion: test.conclusion };
    }

    // CARPETA - Verificar que todas las pruebas estén finalizadas
    if (typeValue === 'folder') {
        const folderSelector = document.getElementById('folderSelector');
        const selectedFolderId = folderSelector?.value;

        if (!selectedFolderId) {
            drpAlert('Seleccioná una carpeta para exportar', 'Exportación', 'warning');
            return { valid: false };
        }

        const selectedGroup = groups.find(g => g.id === selectedFolderId);
        if (!selectedGroup) {
            drpAlert('Carpeta no encontrada', 'Error', 'error');
            return { valid: false };
        }

        const testsInFolder = tests.filter(t => t.groupId === selectedFolderId);
        const unfinalizedTests = testsInFolder.filter(t => !t.finalized);

        if (unfinalizedTests.length > 0) {
            const testNames = unfinalizedTests.map(t => '• ' + escUsuario(t.name)).join('\n');
            drpAlert('Todas las pruebas deben estar finalizadas.\n\nPendientes:\n' + testNames, 'Pruebas sin finalizar', 'warning');
            return { valid: false };
        }

        if (!selectedGroup.finalized) {
            drpAlert('La carpeta debe estar finalizada antes de exportar.\n\nUsa el botón "Finalizar carpeta" en el panel CIERRE.', 'Carpeta no finalizada', 'warning');
            return { valid: false };
        }

        return { valid: true, conclusion: selectedGroup.conclusion };
    }

    // PROYECTO - Por implementar
    if (typeValue === 'project') {
        return { valid: true, conclusion: null };
    }

    return { valid: false };
}

/**
 * Inicializar contador de caracteres en modal de finalizar prueba
 */
function initFinalizarPruebaHandlers() {
    const conclusionTextarea = document.getElementById('testConclusion');
    const charCounter = document.getElementById('testConclusionCounter');
    const charWarning = document.getElementById('testConclusionWarning');

    if (!conclusionTextarea) return;

    function updateCharCounter() {
        const length = conclusionTextarea.value.length;
        charCounter.textContent = `${length} / 250 caracteres mínimo`;

        if (length < 250) {
            charCounter.style.color = 'var(--vsc-rojo)';
            charWarning.style.display = 'block';
        } else {
            charCounter.style.color = 'var(--vsc-verde)';
            charWarning.style.display = 'none';
        }
    }

    conclusionTextarea.addEventListener('input', updateCharCounter);
    updateCharCounter();
}

/* ====================================================================
   CAPTURA DESDE MOVIL — Sincronizacion via servidor LAN
   ==================================================================== */

let mobileSyncToken = null;
let mobileSyncPollInterval = null;
let mobileSyncIpCheckInterval = null;
let mobileSyncReceivedIds = new Set();
let mobileSyncStatusReceived = false;
let mobileSyncCurrentIp = null;

function _mobileProjectId() {
    return (window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId()) || '';
}

async function startMobileCapture() {
    if (!_mobileProjectId()) {
        showNotification('Abrí un proyecto antes de activar la captura desde móvil: las fotos se guardan en el proyecto', 'warning');
        return;
    }
    // Verificar que hay tests
    if (!tests || tests.length === 0) {
        showNotification('Creá al menos una prueba antes de activar la captura desde móvil', 'warning');
        return;
    }

    // Verificar que el server esta corriendo (debe responder a /sync/info)
    try {
        const infoResp = await fetch('/sync/info');
        if (!infoResp.ok) throw new Error('Server no responde');
    } catch (e) {
        showNotification('El servidor de sincronizacion no esta activo. Reinicia INICIAR.bat', 'error');
        return;
    }

    // Generar token corto y memorable
    const tokenChars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; // sin O,0,I,1
    let token = '';
    for (let i = 0; i < 6; i++) {
        token += tokenChars[Math.floor(Math.random() * tokenChars.length)];
    }

    // Construir sesion liviana (sin imagenes binarias para reducir el payload)
    const sessionLite = {
        systemInfo: {
            empresa: document.getElementById('empresa')?.value || '',
            nombreSistema: document.getElementById('nombreSistema')?.value || '',
            codigoSistema: document.getElementById('codigoSistema')?.value || ''
        },
        executor: document.getElementById('ejecutor')?.value || '',
        protocols: protocols.map(p => ({ id: p.id, code: p.code, name: p.name })),
        groups: groups.map(g => ({ id: g.id, name: g.name, protocolId: g.protocolId, finalized: g.finalized })),
        tests: tests.map(t => ({
            id: t.id,
            name: t.name,
            groupId: t.groupId,
            finalized: t.finalized,
            evidenceCount: t.evidences.filter(e => !e.isEmpty).length,
            // Incluir solo metadata de evidencias vacias para que el celu pueda llenarlas
            emptyEvidences: t.evidences
                .filter(e => e.isEmpty)
                .map(e => ({ step: e.step, description: e.description || '' }))
        }))
    };

    // Subir sesion al servidor
    let serverInfo;
    try {
        const resp = await fetch('/sync/session', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: token, session_data: sessionLite, project_id: _mobileProjectId() })
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        serverInfo = await resp.json();
    } catch (e) {
        showNotification('Error subiendo sesion al servidor: ' + e.message, 'error');
        return;
    }

    // Guardar estado — usar el token generado por el server, no el local
    mobileSyncToken = serverInfo.token;
    mobileSyncReceivedIds = new Set();
    mobileSyncStatusReceived = false;
    _mobileManuales = new Map();

    // Mostrar modal con QR
    const url = serverInfo.url_movil;
    mobileSyncUrlMovil = url;
    document.getElementById('mobileQrUrl').textContent = url;
    document.getElementById('mobileSessionToken').textContent = serverInfo.token;
    document.getElementById('mobilePhotosCount').textContent = '0';
    document.getElementById('mobileStatusText').textContent = 'Esperando conexión del móvil...';

    // Renderizar QR con la URL actual
    mobileSyncCurrentIp = serverInfo.ip;
    renderMobileQr(url);

    // Si el server detectó múltiples IPs, mostrar selector
    populateIpSelector(serverInfo.all_ips || [serverInfo.ip], serverInfo.ip);

    // Verificar cada 30s si la IP cambio - si cambio, regenerar el QR
    if (mobileSyncIpCheckInterval) clearInterval(mobileSyncIpCheckInterval);
    mobileSyncIpCheckInterval = setInterval(checkMobileSyncIpChanged, 30000);

    showModal('modalMobileCapture');

    // Iniciar polling
    mobileSyncPollInterval = setInterval(pollMobilePhotos, 3000);
    pollMobilePhotos(); // primer chequeo inmediato
}

function populateIpSelector(allIps, currentIp) {
    const container = document.getElementById('mobileIpSelectorContainer');
    const select = document.getElementById('mobileIpSelector');
    if (!container || !select) return;

    if (!allIps || allIps.length <= 1) {
        container.style.display = 'none';
        return;
    }

    container.style.display = 'block';
    select.innerHTML = allIps.map(ip => `
        <option value="${escUsuario(ip)}" ${ip === currentIp ? 'selected' : ''}>${escUsuario(ip)}${ip === currentIp ? ' (actual)' : ''}</option>
    `).join('');
}

// Direccion para el celular con otra IP: la misma que arma el servidor (pagina captura/, protocolo y puerto reales),
// cambiando solo el equipo. Antes apuntaba a la raiz con http y un puerto inventado, y el celular no podia entrar.
let mobileSyncUrlMovil = '';
function _mobileUrlConIp(ip) {
    try {
        const u = new URL(mobileSyncUrlMovil);
        u.hostname = ip;
        return u.toString();
    } catch (e) {
        const puerto = window.location.port ? ':' + window.location.port : '';
        return `${window.location.protocol}//${ip}${puerto}/captura/?mobile=${encodeURIComponent(mobileSyncToken)}`;
    }
}

function changeMobileSyncIp(newIp) {
    if (!mobileSyncToken || !newIp) return;
    const newUrl = _mobileUrlConIp(newIp);
    mobileSyncCurrentIp = newIp;
    renderMobileQr(newUrl);
    showNotification(`QR regenerado con IP: ${newIp}`, 'info', 4000);
}

/**
 * Renderiza un QR code en un elemento <img> usando qrcodejs (lib/qrcode.min.js).
 * Genera un data:image/png via canvas — compatible con CSP img-src 'self' data: blob:.
 * Compartido por los tres flujos QR: captura móvil, firma manuscrita, wizard.
 */
function _renderQrToImg(imgEl, url, size) {
    if (!imgEl || typeof QRCode === 'undefined') return;
    size = size || 256;
    try {
        const wrap = document.createElement('div');
        wrap.style.cssText = 'position:absolute;left:-9999px;top:-9999px;visibility:hidden;';
        document.body.appendChild(wrap);
        new QRCode(wrap, {
            text: url, width: size, height: size,
            colorDark: '#073e8b', colorLight: '#ffffff',
            correctLevel: QRCode.CorrectLevel.H
        });
        const canvas = wrap.querySelector('canvas');
        const imgTag = wrap.querySelector('img');
        if (canvas) {
            imgEl.src = canvas.toDataURL('image/png');
        } else if (imgTag && imgTag.src) {
            imgEl.src = imgTag.src;
        }
        document.body.removeChild(wrap);
    } catch (e) {
        console.warn('QR render error:', e);
    }
}

function renderMobileQr(url) {
    const qrImg = document.getElementById('mobileQrImage');
    if (!qrImg) return;
    document.getElementById('mobileQrUrl').textContent = url;
    _renderQrToImg(qrImg, url, 280);
}

async function checkMobileSyncIpChanged() {
    if (!mobileSyncToken) return;
    try {
        const resp = await fetch('/sync/info');
        if (!resp.ok) return;
        const info = await resp.json();
        if (info.ip && info.ip !== mobileSyncCurrentIp) {
            // IP cambio: re-subir la sesion al server (para que tenga el snapshot mas reciente)
            // y regenerar el QR con la IP nueva
            await refreshMobileSyncSession();
            const newUrl = _mobileUrlConIp(info.ip);
            mobileSyncCurrentIp = info.ip;
            renderMobileQr(newUrl);
            showNotification(`IP del servidor cambio. QR actualizado a ${info.ip}`, 'warning', 6000);
        }
    } catch (e) { /* silencio */ }
}

// Fotos del celular que la PC no pudo poner sola en su prueba (prueba finalizada o ya no existe): quedan a la vista
// para descartarlas; siguen guardadas en el servidor como pendientes.
let _mobileManuales = new Map();

function _mobileBlobADataUri(blob) {
    return new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(fr.result);
        fr.onerror = () => reject(fr.error);
        fr.readAsDataURL(blob);
    });
}

async function _mobileListarPendientes() {
    const pid = _mobileProjectId();
    if (!pid) return null;
    const resp = await fetch(`/api/projects/${encodeURIComponent(pid)}/mobile-photos?status=pending`, { credentials: 'same-origin' });
    if (!resp.ok) return { status: resp.status, photos: [] };
    const d = await resp.json();
    d.status = 200;
    return d;
}

async function _mobileResolver(photoId, accion, motivo) {
    const pid = _mobileProjectId();
    const resp = await fetch(`/api/projects/${encodeURIComponent(pid)}/mobile-photos/${encodeURIComponent(photoId)}/${accion}`, {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(motivo ? { motivo } : {})
    });
    let d = {};
    try { d = await resp.json(); } catch (_) { d = {}; }
    return { status: resp.status, data: d };
}

async function pollMobilePhotos() {
    if (!mobileSyncToken) return;

    try {
        const data = await _mobileListarPendientes();
        if (!data) return;
        if (data.status === 404 || data.status === 403) {
            stopMobileCapture(true);
            showNotification('Ya no tenés acceso a este proyecto: se cerró la captura móvil', 'warning');
            return;
        }
        if (data.status !== 200) return;

        // Detectar conexion del mobile apenas carga la pagina (antes de que haya fotos)
        if (data.mobile_connected && !mobileSyncStatusReceived) {
            mobileSyncStatusReceived = true;
            document.getElementById('mobileStatusText').textContent = 'Móvil conectado';
            const sp = document.querySelector('.spinner-mobile');
            if (sp) sp.style.display = 'none';
        }

        let anyNew = false;
        for (const photo of (data.photos || [])) {
            if (mobileSyncReceivedIds.has(photo.id) || _mobileManuales.has(photo.id)) continue;
            try {
                await processMobilePhoto(photo);
                const r = await _mobileResolver(photo.id, 'incorporate');
                if (r.status === 200 || r.status === 409) mobileSyncReceivedIds.add(photo.id);
                else throw new Error('no se pudo registrar la incorporación (' + r.status + ')');
                anyNew = true;
            } catch (photoErr) {
                console.error('Error procesando foto movil:', photo.id, photoErr);
                _mobileManuales.set(photo.id, { photo, motivo: photoErr && photoErr.message ? photoErr.message : 'error' });
            }
        }

        // Actualizar contador
        const cnt = document.getElementById('mobilePhotosCount');
        if (cnt) cnt.textContent = mobileSyncReceivedIds.size.toString();
        _mobilePintarManuales();

        // Refrescar area de trabajo si el test activo recibio fotos
        if (anyNew && activeTestId) {
            renderWorkArea();
        }
    } catch (e) {
        console.warn('Poll error:', e);
    }
}

function _mobilePintarManuales() {
    const box = document.getElementById('mobilePendingBox');
    if (!box) return;
    if (!_mobileManuales.size) { box.style.display = 'none'; box.innerHTML = ''; return; }
    box.style.display = 'block';
    box.innerHTML = '<strong>Fotos del celular sin incorporar</strong>' + Array.from(_mobileManuales.values()).map(({ photo, motivo }) => {
        const t = tests.find(x => String(x.id) === String(photo.testId));
        return `<div style="margin-top:6px;">${escUsuario(t ? t.name : 'Prueba ' + photo.testId)}: ${escUsuario(motivo)} `
            + `<button class="btn-cancel" style="padding:2px 8px;" onclick="descartarFotoMovil('${escapeJsAttr(photo.id)}')">Descartar</button></div>`;
    }).join('');
}

async function descartarFotoMovil(photoId) {
    const r = await _mobileResolver(photoId, 'discard', 'Descartada desde la PC');
    if (r.status === 200 || r.status === 409) {
        _mobileManuales.delete(photoId);
        _mobilePintarManuales();
        showNotification('Foto descartada');
    } else {
        showNotification('No se pudo descartar la foto: ' + ((r.data && r.data.error) || r.status), 'error');
    }
}

// Pasa a la evidencia lo que dice la foto. Autor y momento de recepción son los que registró el SERVIDOR (created_by /
// created_at); lo que declaró el celular se conserva aparte, rotulado como declarado. Lo que falta queda vacío: no se
// inventa fecha, cámara, nombre de archivo, tipo ni resultado. El tipo y la huella salen del contenido real recibido.
function _mobileAplicarFoto(ev, photo, prep) {
    const recibida = (typeof photo.created_at === 'number' && isFinite(photo.created_at)) ? new Date(photo.created_at * 1000).toISOString() : '';
    ev.image = prep.dataUri;
    ev.sha256Original = prep.sha256;          // huella propia de lo recibido (la foto del móvil no pasa por compressImage)
    ev.description = photo.description || ev.description || 'Foto desde movil';
    ev.operacion = photo.operacion || ev.operacion || '';
    ev.resultado = photo.resultado || '';
    ev.executor = (typeof photo.created_by === 'string' && photo.created_by) ? photo.created_by : (ev.executor || '');
    ev.captureTimestamp = '';
    ev.timestamp = recibida;
    ev.dimensions = photo.dimensions || ev.dimensions || '';
    ev.size = photo.size || ev.size || '';
    ev.sourceType = photo.sourceType || 'mobile-camera';
    ev.declaradoPorCelular = {
        executor: photo.executor || '',
        timestamp: photo.timestamp || '',
        captureDate: photo.captureDate || '',
        resultado: photo.resultado || ''
    };
    ev.exif = {
        originalFileName: photo.originalFileName || '',
        captureDate: photo.captureDate || '',
        cameraMake: photo.cameraMake || '',
        cameraModel: photo.cameraModel || '',
        gpsLatitude: photo.gpsLatitude || null,
        gpsLongitude: photo.gpsLongitude || null,
        gpsLatitudeRef: photo.gpsLatitudeRef || null,
        gpsLongitudeRef: photo.gpsLongitudeRef || null,
        orientation: photo.orientation || 1,
        fileSize: prep.original || photo.size || '',
        mimeType: prep.mime,
        source: 'mobile-sync'
    };
    ev.isEmpty = false;
}

async function processMobilePhoto(photo) {
    if (!photo.testId) throw new Error('la foto no tiene prueba');

    const test = tests.find(t => String(t.id) === String(photo.testId));
    if (!test) throw new Error('la prueba ya no existe en este proyecto');
    { const _bq = _motivoBloqueoPrueba(test); if (_bq) throw new Error(test.finalized ? 'la prueba está finalizada' : _bq.replace(/^Bloqueado: /, 'el ').replace(/ finalizado$/, ' está finalizado')); }

    // Ya incorporada antes (la PC se cortó entre guardar y avisar): solo falta avisar al servidor.
    if (test.evidences.some(e => e.uid === photo.uid && !e.isEmpty)) return;

    // La imagen ya está guardada en el servidor bajo el id de evidencia `mov_...`: se baja y la evidencia adopta ese mismo
    // id, así que no se vuelve a subir ni queda duplicada.
    const pid = _mobileProjectId();
    const rf = await fetch(`/api/projects/${encodeURIComponent(pid)}/evidence/${encodeURIComponent(photo.compound_id)}/file?v=${photo.sha256}`,
        { credentials: 'same-origin' });
    if (!rf.ok) throw new Error('no se pudo bajar la imagen (' + rf.status + ')');
    // La huella se calcula sobre lo que de verdad llegó (no se confía en lo declarado): si no coincide con la que guardó el
    // servidor, la foto NO se incorpora y queda a la vista como «sin incorporar».
    let prep = null;
    try { prep = await window.VS.Storage.prepararEvidencia(await rf.blob()); } catch (_) { prep = null; }
    if (!prep || !prep.sha256) throw new Error('no se pudo leer la imagen bajada');
    if (!/^image\//.test(prep.mime)) throw new Error('lo que se bajó no es una imagen reconocible (jpeg, png o webp)');
    if (!photo.sha256 || String(prep.sha256).toLowerCase() !== String(photo.sha256).toLowerCase()) {
        throw new Error('la foto llegó distinta de como se guardó (la huella no coincide): no se incorporó');
    }
    const imageData = prep.dataUri;

    // Buscar evidencia vacia correspondiente o crear nueva
    let targetEvidence = test.evidences.find(e => e.step === photo.step && e.isEmpty);
    if (!targetEvidence) {
        // Crear nueva evidencia al final (los pasos que no son número se ignoran)
        const pasos = test.evidences.map(e => e.step).filter(n => typeof n === 'number' && isFinite(n));
        const nextStep = pasos.length > 0 ? Math.max(...pasos) + 1 : 1;
        targetEvidence = createEvidenceSlot({
            step: nextStep,
            image: null,
            description: '',
            resultado: '',
            timestamp: '',
            isEmpty: false
        });
        test.evidences.push(targetEvidence);
    }
    targetEvidence.uid = photo.uid;
    _mobileAplicarFoto(targetEvidence, photo, prep);
    targetEvidence.isEmpty = false;

    // Guardar imagen en IndexedDB. La subida ya está hecha (la foto llegó guardada del celular): upload:false.
    const imageId = evidenceImageKey(test, targetEvidence);
    try {
        await saveImageToDB(imageId, imageData, { upload: false });
        if (typeof _markServerImageKnownPresent === 'function') _markServerImageKnownPresent(pid, imageId);
    } catch (e) {
        console.error('Error guardando imagen:', e);
    }

    // Persistir sesion (guarda metadata en localStorage; sincroniza activeTestId al servidor)
    await saveToStorage();

    // Sincronizar ESTE test al servidor independientemente de si es el activo.
    // saveToStorage solo sube el activeTestId; sin esto la evidencia no persiste
    // en el servidor si el usuario tiene otro test abierto.
    _syncTestExecution(pid, test).catch(() => {});

    // Re-renderizar si la prueba afectada esta activa
    if (activeTestId === test.id) {
        renderWorkArea();
    }

    showNotification(`Foto recibida: ${test.name} - Paso ${targetEvidence.step}`);

    // Mostrar panel de ultima foto en el modal de captura movil
    const lastPanel = document.getElementById('mobileLastPhoto');
    const lastText = document.getElementById('mobileLastPhotoText');
    if (lastPanel && lastText) {
        lastPanel.style.display = 'block';
        const time = new Date().toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        lastText.textContent = `${test.name} - Paso ${String(targetEvidence.step).padStart(3, '0')} (${time})`;
    }
}

// Aviso discreto: hay fotos del celular esperando en el proyecto (llegaron con la PC cerrada o desde otra PC).
let _mobileAvisoN = 0;
async function _mobileVigiaPendientes() {
    try {
        if (mobileSyncToken || (window.SVVista && !window.SVVista.visible())) return;
        const d = await _mobileListarPendientes();
        if (!d || d.status !== 200) return;
        const n = (d.photos || []).length;
        if (n > 0 && n !== _mobileAvisoN) {
            showNotification(`Hay ${n} foto${n > 1 ? 's' : ''} del celular esperando. Abrí "Captura desde móvil" para incorporarlas.`, 'info', 8000);
        }
        _mobileAvisoN = n;
    } catch (_) { /* silencio */ }
}
setTimeout(_mobileVigiaPendientes, 6000);
setInterval(_mobileVigiaPendientes, 60000);

async function refreshMobileSyncSession() {
    if (!mobileSyncToken) return;

    const sessionLite = {
        systemInfo: {
            empresa: document.getElementById('empresa')?.value || '',
            nombreSistema: document.getElementById('nombreSistema')?.value || '',
            codigoSistema: document.getElementById('codigoSistema')?.value || ''
        },
        executor: document.getElementById('ejecutor')?.value || '',
        protocols: protocols.map(p => ({ id: p.id, code: p.code, name: p.name })),
        groups: groups.map(g => ({ id: g.id, name: g.name, protocolId: g.protocolId, finalized: g.finalized })),
        tests: tests.map(t => ({
            id: t.id,
            name: t.name,
            groupId: t.groupId,
            finalized: t.finalized,
            evidenceCount: t.evidences.filter(e => !e.isEmpty).length,
            emptyEvidences: t.evidences
                .filter(e => e.isEmpty)
                .map(e => ({ step: e.step, description: e.description || '' }))
        }))
    };

    try {
        await fetch('/sync/session', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: mobileSyncToken, session_data: sessionLite, project_id: _mobileProjectId() })
        });
    } catch (e) { /* silencio */ }
}

// Sin handler de beforeunload — el cierre de la pestaña libera todos los
// intervals automáticamente, y mantener ANY listener de beforeunload en
// Chrome puede disparar el prompt nativo "¿Volver a cargar?" en algunos
// escenarios. Costo cero por quitarlo.

async function stopMobileCapture(silent) {
    if (mobileSyncPollInterval) {
        clearInterval(mobileSyncPollInterval);
        mobileSyncPollInterval = null;
    }
    if (mobileSyncIpCheckInterval) {
        clearInterval(mobileSyncIpCheckInterval);
        mobileSyncIpCheckInterval = null;
    }

    if (mobileSyncToken) {
        try {
            await fetch(`/sync/session/${mobileSyncToken}`, { method: 'DELETE' });
        } catch (e) { /* ignorar */ }
    }

    mobileSyncToken = null;
    mobileSyncReceivedIds = new Set();
    mobileSyncStatusReceived = false;

    closeModal('modalMobileCapture');

    // Refrescar el area de trabajo para mostrar cualquier foto que haya llegado
    // mientras el modal cubria la vista
    renderWorkArea();

    if (!silent) {
        showNotification('Sesión móvil cerrada');
    }
}

/* ====================================================================
   MODO MOVIL — Vista responsive para captura desde celular
   ==================================================================== */

let mobileViewToken = null;
let mobileViewSession = null;
let mobileViewSelectedTest = null;
let mobileViewPhotoQueue = [];
let mobileViewAutoSyncInterval = null;
let mobileViewLastSync = 0;
let mobileViewSessionHash = '';

function checkMobileMode() {
    const urlParams = new URLSearchParams(window.location.search);
    const token = urlParams.get('mobile');
    if (token) {
        mobileViewToken = token;
        initMobileView();
    }
}

async function initMobileView() {
    // Ocultar splash y suite inmediatamente (antes de cualquier await)
    const _splash = document.getElementById('splashScreen');
    if (_splash) _splash.classList.add('splash-removed');
    document.body.style.overflow = 'hidden';

    // Inyectar el contenedor movil con su propio CSS
    const overlay = document.createElement('div');
    overlay.id = 'mobileViewOverlay';
    overlay.innerHTML = `
        <style>
            #mobileViewOverlay {
                position: fixed; inset: 0; z-index: 100001;
                background: #F0F2F5; color: #213B50;
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                overflow-y: auto; -webkit-overflow-scrolling: touch;
            }
            #mobileViewOverlay * { box-sizing: border-box; }
            .mvHeader {
                background: #073e8b; color: white; padding: 16px;
                position: sticky; top: 0; z-index: 10;
                box-shadow: 0 2px 4px rgba(0,0,0,0.1);
                display: flex; align-items: center; gap: 12px;
            }
            .mvBack {
                background: rgba(255,255,255,0.15); border: none; color: white;
                width: 36px; height: 36px; border-radius: 50%; font-size: 20px;
                cursor: pointer; display: flex; align-items: center; justify-content: center;
            }
            .mvHeader h2 {
                margin: 0; font-size: 16px; flex: 1;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
            }
            .mvBody { padding: 14px; padding-bottom: 80px; }
            .mvSubtitle { font-size: 12px; color: #717D8A; margin: 0 0 14px; }
            .mvCard {
                background: white; border-radius: 10px; padding: 14px; margin-bottom: 10px;
                box-shadow: 0 1px 3px rgba(0,0,0,0.06);
                cursor: pointer; transition: all 0.15s;
                border-left: 4px solid #00b050;
            }
            .mvCard:active { transform: scale(0.98); background: #FAFBFC; }
            .mvCard.finalized { border-left-color: #717D8A; opacity: 0.7; }
            .mvCard h3 { margin: 0 0 6px; font-size: 14px; color: #073e8b; }
            .mvCard .mvMeta { font-size: 11px; color: #717D8A; }
            .mvBadge {
                display: inline-block; padding: 2px 8px; border-radius: 10px;
                font-size: 10px; font-weight: bold; margin-right: 4px;
            }
            .mvBadge.green { background: #d4f5dd; color: #00b050; }
            .mvBadge.gray { background: #E8ECF0; color: #717D8A; }
            .mvForm label {
                display: block; font-size: 11px; color: #073e8b; font-weight: 600;
                margin: 14px 0 6px; text-transform: uppercase; letter-spacing: 0.5px;
            }
            .mvForm input, .mvForm select, .mvForm textarea {
                width: 100%; padding: 12px; border: 1px solid #E8ECF0;
                border-radius: 8px; font-size: 14px; background: white;
                font-family: inherit; -webkit-appearance: none;
            }
            .mvForm textarea { resize: vertical; min-height: 70px; }
            .mvForm input:focus, .mvForm select:focus, .mvForm textarea:focus {
                outline: none; border-color: #073e8b;
            }
            .mvBtn {
                width: 100%; padding: 14px; border: none; border-radius: 8px;
                font-size: 15px; font-weight: 600; cursor: pointer;
                margin-top: 10px; -webkit-appearance: none;
            }
            .mvBtn.primary { background: #073e8b; color: white; }
            .mvBtn.success { background: #00b050; color: white; }
            .mvBtn.secondary { background: #E8ECF0; color: #213B50; }
            .mvBtn:active { transform: scale(0.98); }
            .mvPhotoPreview {
                width: 100%; max-height: 280px; object-fit: contain;
                border-radius: 8px; background: #E8ECF0; margin-top: 10px;
            }
            .mvCaptureLabel {
                display: block; padding: 22px 18px; border: 2px dashed #073e8b;
                border-radius: 12px; text-align: center; cursor: pointer;
                background: linear-gradient(180deg, #ffffff 0%, #f8fafd 100%);
                margin-top: 10px; transition: all 0.2s;
            }
            .mvCaptureLabel:active { background: #f0f4f8; transform: scale(0.98); }
            .mvCaptureLabel svg { display: block; margin: 0 auto 8px; }
            .mvCaptureLabel .mvCaptureTxt { font-size: 15px; font-weight: 700; color: #073e8b; }
            .mvCaptureLabel .mvCaptureSub { font-size: 12px; color: #717D8A; margin-top: 4px; }
            /* Variante "elegir de galería" — borde sólido gris para diferenciar de cámara */
            .mvCaptureLabel.mvCaptureAlt {
                border-style: solid; border-color: #AFBDC8;
            }
            .mvCaptureLabel.mvCaptureAlt svg { stroke: #586574; }
            .mvCaptureLabel.mvCaptureAlt .mvCaptureTxt { color: #586574; }
            .mvCaptureRow {
                display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 10px;
            }
            .mvCaptureRow .mvCaptureLabel { margin-top: 0; }
            .mvLoading {
                display: flex; align-items: center; justify-content: center;
                padding: 40px; flex-direction: column; gap: 10px;
            }
            .mvSpinner {
                width: 32px; height: 32px; border: 3px solid #E8ECF0;
                border-top-color: #073e8b; border-radius: 50%;
                animation: mvSpin 0.8s linear infinite;
            }
            @keyframes mvSpin { to { transform: rotate(360deg); } }
            .mvToast {
                position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%);
                background: #213B50; color: white; padding: 12px 20px;
                border-radius: 24px; font-size: 13px; z-index: 100000;
                box-shadow: 0 4px 12px rgba(0,0,0,0.2);
                animation: mvFade 0.3s;
            }
            .mvToast.success { background: #00b050; }
            .mvToast.error { background: #DC3545; }
            @keyframes mvFade { from { opacity: 0; transform: translate(-50%, 20px); } }
            .mvEmpty {
                text-align: center; padding: 60px 20px; color: #717D8A; font-size: 13px;
            }
            .mvQueueBar {
                display: none; align-items: center; justify-content: space-between;
                gap: 8px; margin-top: 8px;
            }
            .mvQueueNav {
                background: #E8ECF0; border: none; border-radius: 50%;
                width: 36px; height: 36px; font-size: 20px; cursor: pointer;
                display: flex; align-items: center; justify-content: center;
                flex-shrink: 0;
            }
            .mvQueueNav:active { transform: scale(0.92); }
            .mvQueueLabel { font-size: 13px; font-weight: 600; color: #213B50; flex: 1; text-align: center; }
            .mvRotateBtn {
                background: #E8ECF0; border: none; border-radius: 8px;
                padding: 8px 14px; font-size: 13px; font-weight: 600;
                cursor: pointer; color: #213B50; display: flex; align-items: center; gap: 6px;
                flex-shrink: 0;
            }
            .mvRotateBtn:active { transform: scale(0.95); }
        </style>
        <div id="mvContent">
            <div class="mvLoading">
                <div class="mvSpinner"></div>
                <div>Cargando sesion...</div>
            </div>
        </div>
    `;
    document.body.appendChild(overlay);
    // Remover placeholder de carga inline (index.html lo pone antes de que logica-modular cargue)
    const _ph = document.getElementById('_mobileLoadingPlaceholder');
    if (_ph) _ph.remove();

    // Cargar sesion del server
    try {
        const resp = await fetch(`/sync/session/${mobileViewToken}`);
        if (!resp.ok) {
            renderMobileError('Sesión no encontrada o expirada. Pedí un nuevo QR en la PC.');
            return;
        }
        const data = await resp.json();
        mobileViewSession = data.session_data;
        mobileViewSessionHash = JSON.stringify(mobileViewSession.tests || []).length + ':' + (mobileViewSession.tests || []).length;
        mobileViewLastSync = Date.now();
        renderMobileTestList();

        // Iniciar auto-sync cada 5s (solo refresca si cambia el hash)
        if (mobileViewAutoSyncInterval) clearInterval(mobileViewAutoSyncInterval);
        mobileViewAutoSyncInterval = setInterval(autoSyncMobileSession, 5000);
    } catch (e) {
        renderMobileError('Error de conexion: ' + e.message);
    }
}

let mobileViewConsecutiveErrors = 0;

async function autoSyncMobileSession() {
    if (!mobileViewToken) return;
    if (mobileViewSelectedTest) return;

    try {
        const resp = await fetch(`/sync/session/${mobileViewToken}`);
        if (!resp.ok) {
            mobileViewConsecutiveErrors++;
            updateMobileConnectionStatus(false);
            return;
        }
        mobileViewConsecutiveErrors = 0;
        const data = await resp.json();
        const newSession = data.session_data;
        const newHash = JSON.stringify(newSession.tests || []).length + ':' + (newSession.tests || []).length;

        if (newHash !== mobileViewSessionHash) {
            mobileViewSession = newSession;
            mobileViewSessionHash = newHash;
            mobileViewLastSync = Date.now();
            renderMobileTestList();
            showMobileToast('Sesión actualizada desde PC', 'success');
        } else {
            mobileViewLastSync = Date.now();
            updateMobileSyncIndicator();
        }
    } catch (e) {
        mobileViewConsecutiveErrors++;
        updateMobileConnectionStatus(false);
    }
}

function updateMobileConnectionStatus(ok) {
    const el = document.getElementById('mvSyncIndicator');
    if (!el) return;
    if (ok) {
        el.style.color = '#00b050';
        el.innerHTML = '<span style="width: 6px; height: 6px; border-radius: 50%; background: #00b050; display: inline-block;"></span> Sincronizado';
    } else {
        el.style.color = '#DC3545';
        if (mobileViewConsecutiveErrors >= 3) {
            el.innerHTML = `<span style="width: 6px; height: 6px; border-radius: 50%; background: #DC3545; display: inline-block;"></span> Sin conexion (${mobileViewConsecutiveErrors})`;
        } else {
            el.innerHTML = '<span style="width: 6px; height: 6px; border-radius: 50%; background: #ffc000; display: inline-block;"></span> Reintentando...';
        }
    }
}

function updateMobileSyncIndicator() {
    updateMobileConnectionStatus(true);
}

function renderMobileError(msg) {
    document.getElementById('mvContent').innerHTML = `
        <div class="mvHeader"><h2>Error</h2></div>
        <div class="mvBody">
            <div class="mvEmpty">${msg}</div>
        </div>
    `;
}

function renderMobileTestList() {
    if (!mobileViewSession) return;
    const groups = mobileViewSession.groups || [];
    const tests = mobileViewSession.tests || [];

    let html = `
        <div class="mvHeader">
            <h2>${escUsuario(mobileViewSession.systemInfo?.nombreSistema || 'Sistema')}</h2>
            <button class="mvBack" onclick="refreshMobileView()" title="Refrescar">&#x21bb;</button>
        </div>
        <div class="mvBody">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;">
                <p class="mvSubtitle" style="margin: 0;">${tests.length} prueba${tests.length !== 1 ? 's' : ''} disponibles</p>
                <span id="mvSyncIndicator" style="font-size: 10px; color: #00b050; display: flex; align-items: center; gap: 4px;">
                    <span style="width: 6px; height: 6px; border-radius: 50%; background: #00b050; display: inline-block;"></span>
                    Sincronizado
                </span>
            </div>
    `;

    if (tests.length === 0) {
        html += '<div class="mvEmpty">No hay pruebas en esta sesion</div>';
    } else {
        // Agrupar por carpeta
        groups.forEach(g => {
            const folderTests = tests.filter(t => t.groupId === g.id);
            if (folderTests.length === 0) return;
            html += `<div style="font-size: 11px; color: #717D8A; margin: 14px 0 8px; text-transform: uppercase; letter-spacing: 1px; font-weight: 600;">${escUsuario(g.name)}</div>`;
            folderTests.forEach(t => {
                const finalizedClass = t.finalized ? 'finalized' : '';
                const emptyCount = (t.emptyEvidences || []).length;
                html += `
                    <div class="mvCard ${finalizedClass}" onclick="openMobileTest('${escapeJsAttr(t.id)}')">
                        <h3>${escapeHtml(t.name)}</h3>
                        <div class="mvMeta">
                            <span class="mvBadge ${t.finalized ? 'gray' : 'green'}">${t.finalized ? 'Finalizada' : 'Activa'}</span>
                            <span>${t.evidenceCount} evidencia${t.evidenceCount !== 1 ? 's' : ''}</span>
                            ${emptyCount > 0 ? ` &middot; <span style="color: #ffc000;">${emptyCount} pendiente${emptyCount !== 1 ? 's' : ''}</span>` : ''}
                        </div>
                    </div>
                `;
            });
        });

        // Tests sin carpeta
        const noFolder = tests.filter(t => !t.groupId);
        if (noFolder.length > 0) {
            html += `<div style="font-size: 11px; color: #717D8A; margin: 14px 0 8px; text-transform: uppercase; letter-spacing: 1px; font-weight: 600;">Sin carpeta</div>`;
            noFolder.forEach(t => {
                const finalizedClass = t.finalized ? 'finalized' : '';
                html += `
                    <div class="mvCard ${finalizedClass}" onclick="openMobileTest('${escapeJsAttr(t.id)}')">
                        <h3>${escapeHtml(t.name)}</h3>
                        <div class="mvMeta">
                            <span class="mvBadge ${t.finalized ? 'gray' : 'green'}">${t.finalized ? 'Finalizada' : 'Activa'}</span>
                            <span>${t.evidenceCount} evidencia${t.evidenceCount !== 1 ? 's' : ''}</span>
                        </div>
                    </div>
                `;
            });
        }
    }
    html += '</div>';
    document.getElementById('mvContent').innerHTML = html;
}

async function refreshMobileView() {
    showMobileToast('Actualizando...', '');
    try {
        const resp = await fetch(`/sync/session/${mobileViewToken}`);
        if (!resp.ok) {
            showMobileToast('Sesión expirada', 'error');
            return;
        }
        const data = await resp.json();
        mobileViewSession = data.session_data;
        renderMobileTestList();
        showMobileToast('Sesión actualizada', 'success');
    } catch (e) {
        showMobileToast('Error: ' + e.message, 'error');
    }
}

function openMobileTest(testId) {
    const test = (mobileViewSession.tests || []).find(t => t.id === testId);
    if (!test) return;
    mobileViewSelectedTest = test;
    renderMobileCaptureView();
}

function renderMobileCaptureView() {
    const test = mobileViewSelectedTest;
    const empty = test.emptyEvidences || [];
    window._mvQueue    = [];
    window._mvQueueIdx = 0;

    const html = `
        <div class="mvHeader">
            <button class="mvBack" onclick="renderMobileTestList()">&larr;</button>
            <h2>${escapeHtml(test.name)}</h2>
        </div>
        <div class="mvBody">
            <p class="mvSubtitle">${test.evidenceCount} evidencia${test.evidenceCount !== 1 ? 's' : ''} cargada${test.evidenceCount !== 1 ? 's' : ''}${empty.length ? ` &middot; ${empty.length} pendiente${empty.length !== 1 ? 's' : ''}` : ''}</p>

            <form class="mvForm" onsubmit="event.preventDefault(); submitMobilePhoto();">
                <label>EVIDENCIA</label>
                <div class="mvCaptureRow">
                    <label for="mvPhotoInput" class="mvCaptureLabel">
                        <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#073e8b" stroke-width="2">
                            <path d="M23 19a2 2 0 01-2 2H3a2 2 0 01-2-2V8a2 2 0 012-2h4l2-3h6l2 3h4a2 2 0 012 2z"/>
                            <circle cx="12" cy="13" r="4"/>
                        </svg>
                        <div class="mvCaptureTxt">Tomar foto</div>
                        <div class="mvCaptureSub">Abre la cámara</div>
                    </label>
                    <label for="mvImageInput" class="mvCaptureLabel mvCaptureAlt">
                        <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#586574" stroke-width="2">
                            <rect x="3" y="3" width="18" height="18" rx="2"/>
                            <circle cx="8.5" cy="8.5" r="1.5"/>
                            <path d="M21 15l-5-5L5 21"/>
                        </svg>
                        <div class="mvCaptureTxt">Elegir imágenes</div>
                        <div class="mvCaptureSub">Podés elegir varias</div>
                    </label>
                </div>
                <!-- Cámara: capture="environment" fuerza la cámara trasera, siempre una foto -->
                <input type="file" id="mvPhotoInput" accept="image/*" capture="environment" onchange="handleMobilePhotoSelected(event)" style="display: none;">
                <!-- Galería: multiple permite seleccionar varias a la vez -->
                <input type="file" id="mvImageInput" accept="image/*" multiple onchange="handleMobilePhotoSelected(event)" style="display: none;">
                <img id="mvPhotoPreview" class="mvPhotoPreview" style="display: none;">
                <div id="mvQueueBar" class="mvQueueBar">
                    <button type="button" class="mvQueueNav" onclick="mvQueueNav(-1)">&#8249;</button>
                    <span id="mvQueueLabel" class="mvQueueLabel">1 / 1</span>
                    <button type="button" class="mvQueueNav" onclick="mvQueueNav(1)">&#8250;</button>
                    <button type="button" class="mvRotateBtn" onclick="rotateMobilePhoto()">&#8635; Rotar</button>
                </div>

                ${empty.length > 0 ? `
                    <label for="mvStepSelect">PASO PENDIENTE (opcional)</label>
                    <select id="mvStepSelect">
                        <option value="">Crear nuevo paso al final</option>
                        ${empty.map(e => `<option value="${escUsuario(e.step)}">Paso #${escUsuario(String(e.step).padStart(3, '0'))}${e.description ? ` - ${escapeHtml(e.description.substring(0, 40))}` : ''}</option>`).join('')}
                    </select>
                ` : ''}

                <label for="mvDescription">DESCRIPCION</label>
                <textarea id="mvDescription" placeholder="Que muestra esta evidencia..." rows="3"></textarea>

                <label for="mvOperacion">OPERACION (opcional)</label>
                <input type="text" id="mvOperacion" placeholder="Operación probada">

                <label for="mvResultado">RESULTADO</label>
                <select id="mvResultado">
                    <option value="PASA">PASA</option>
                    <option value="PASA CON OBSERVACIONES">PASA CON OBSERVACIONES</option>
                    <option value="NO PASA">NO PASA</option>
                    <option value="NO APLICA">NO APLICA</option>
                </select>

                <button type="submit" class="mvBtn success" id="mvSubmitBtn" disabled>Subir evidencia</button>
                <button type="button" class="mvBtn secondary" onclick="renderMobileTestList()">Volver</button>
            </form>
        </div>
    `;
    document.getElementById('mvContent').innerHTML = html;
}

// Comprime img (Image element) con rotación en grados (0, 90, 180, 270) y retorna dataUrl JPEG.
function compressWithRotation(img, rotation) {
    const maxDim = 1600, quality = 0.80;
    const swap = rotation === 90 || rotation === 270;
    let sw = img.naturalWidth  || img.width;
    let sh = img.naturalHeight || img.height;
    let dw = sw, dh = sh;
    if (dw > maxDim || dh > maxDim) {
        if (dw > dh) { dh = Math.round(dh / dw * maxDim); dw = maxDim; }
        else { dw = Math.round(dw / dh * maxDim); dh = maxDim; }
    }
    const canvas = document.createElement('canvas');
    canvas.width  = swap ? dh : dw;
    canvas.height = swap ? dw : dh;
    const ctx = canvas.getContext('2d');
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    if (rotation !== 0) {
        ctx.translate(canvas.width / 2, canvas.height / 2);
        ctx.rotate(rotation * Math.PI / 180);
        ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
    } else {
        ctx.drawImage(img, 0, 0, dw, dh);
    }
    return canvas.toDataURL('image/jpeg', quality);
}

// Actualiza el preview y los controles del queue bar según _mvQueueIdx actual.
function mvRenderQueuePreview() {
    const q   = window._mvQueue || [];
    const idx = window._mvQueueIdx || 0;
    const item = q[idx];
    if (!item || !item.dataUrl) return;

    const preview = document.getElementById('mvPhotoPreview');
    if (preview) { preview.src = item.dataUrl; preview.style.display = 'block'; }

    const bar = document.getElementById('mvQueueBar');
    if (bar) {
        bar.style.display = 'flex';
        const lbl = document.getElementById('mvQueueLabel');
        if (lbl) lbl.textContent = `${idx + 1} / ${q.length}`;
        const navBtns = bar.querySelectorAll('.mvQueueNav');
        navBtns.forEach(b => b.style.display = q.length > 1 ? '' : 'none');
    }

    const btn = document.getElementById('mvSubmitBtn');
    if (btn) {
        btn.disabled = false;
        btn.textContent = q.length > 1 ? `Subir ${q.length} evidencias` : 'Subir evidencia';
    }
}

// Navega entre imágenes del queue (-1 = anterior, +1 = siguiente).
function mvQueueNav(dir) {
    const q = window._mvQueue || [];
    window._mvQueueIdx = Math.max(0, Math.min(q.length - 1, (window._mvQueueIdx || 0) + dir));
    mvRenderQueuePreview();
}

// Rota 90° la imagen actual del queue y actualiza el preview.
function rotateMobilePhoto() {
    const q    = window._mvQueue || [];
    const item = q[window._mvQueueIdx || 0];
    if (!item || !item.img) return;
    item.rotation = ((item.rotation || 0) + 90) % 360;
    item.dataUrl  = compressWithRotation(item.img, item.rotation);
    mvRenderQueuePreview();
}

function rotateEvidence(index) {
    const test = tests.find(t => t.id === activeTestId);
    if (!test) return;
    const evidence = test.evidences[index];
    if (!evidence || evidence.isEmpty || !evidence.image) return;

    const img = new Image();
    img.onload = async function () {
        const currentRotation = evidence._rotation || 0;
        const newRotation = (currentRotation + 90) % 360;
        const newDataUrl = compressWithRotation(img, newRotation);
        if (!await _reemplazarImagenEvidencia(evidenceImageKey(test, evidence), newDataUrl)) return;   // rechazada: queda la anterior
        evidence.image = newDataUrl;
        evidence._rotation = newRotation;
        const swap = newRotation === 90 || newRotation === 270;
        const parts = (evidence.dimensions || '0x0').split('x');
        if (parts.length === 2) {
            evidence.dimensions = swap ? `${parts[1]}x${parts[0]}` : `${parts[0]}x${parts[1]}`;
        }
        saveToStorage();
        renderWorkArea();
    };
    img.src = evidence.image;
}

function handleMobilePhotoSelected(event) {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;

    // Diferenciar origen para trazabilidad GxP — un screenshot no es lo mismo que una foto.
    const sourceType = (event.target.id === 'mvImageInput') ? 'mobile-gallery' : 'mobile-camera';
    window._mvQueue    = new Array(files.length);
    window._mvQueueIdx = 0;

    showMobileToast(files.length > 1 ? `Procesando ${files.length} imágenes...` : 'Procesando imagen...', '');

    let processed = 0;

    files.forEach((file, idx) => {
        const reader = new FileReader();
        reader.onload = (e) => {
            const img = new Image();
            img.onload = () => {
                let exif = {
                    cameraMake: null, cameraModel: null,
                    dateTimeOriginal: null, captureDate: null,
                    gpsLatitude: null, gpsLongitude: null,
                    gpsLatitudeRef: null, gpsLongitudeRef: null,
                    orientation: 1,
                    originalFileName: file.name,
                    fileSize: file.size,
                    mimeType: file.type
                };

                const afterExif = () => {
                    const dataUrl = compressWithRotation(img, 0);
                    window._mvQueue[idx] = { img, dataUrl, meta: exif, sourceType, rotation: 0 };
                    processed++;
                    if (processed === files.length) {
                        window._mvQueueIdx = 0;
                        mvRenderQueuePreview();
                    }
                };

                if (typeof EXIF !== 'undefined' && EXIF.getData) {
                    // Timeout de seguridad: si EXIF.getData no llama de vuelta en 3s, continuamos igual
                    let exifDone = false;
                    const exifTimeout = setTimeout(() => {
                        if (!exifDone) { exifDone = true; afterExif(); }
                    }, 3000);
                    try {
                        EXIF.getData(img, function () {
                            if (exifDone) return;
                            exifDone = true;
                            clearTimeout(exifTimeout);
                            exif.cameraMake        = EXIF.getTag(this, 'Make')          || null;
                            exif.cameraModel       = EXIF.getTag(this, 'Model')         || null;
                            exif.dateTimeOriginal  = EXIF.getTag(this, 'DateTimeOriginal') || null;
                            exif.gpsLatitude       = EXIF.getTag(this, 'GPSLatitude')   || null;
                            exif.gpsLongitude      = EXIF.getTag(this, 'GPSLongitude')  || null;
                            exif.gpsLatitudeRef    = EXIF.getTag(this, 'GPSLatitudeRef') || null;
                            exif.gpsLongitudeRef   = EXIF.getTag(this, 'GPSLongitudeRef') || null;
                            exif.orientation       = EXIF.getTag(this, 'Orientation')   || 1;
                            if (exif.dateTimeOriginal) {
                                try {
                                    const norm = exif.dateTimeOriginal.replace(/^(\d{4}):(\d{2}):(\d{2})/, '$1-$2-$3');
                                    exif.captureDate = new Date(norm).toISOString();
                                } catch (_) {}
                            }
                            afterExif();
                        });
                    } catch (_) {
                        clearTimeout(exifTimeout);
                        if (!exifDone) { exifDone = true; afterExif(); }
                    }
                } else {
                    afterExif();
                }
            };
            img.src = e.target.result;
        };
        reader.readAsDataURL(file);
    });
}

async function submitMobilePhoto() {
    const q = (window._mvQueue || []).filter(Boolean);
    if (!q.length) {
        showMobileToast('Cargá una imagen primero', 'error');
        return;
    }

    const test = mobileViewSelectedTest;
    const stepSelect = document.getElementById('mvStepSelect');
    const selectedStep = stepSelect ? parseInt(stepSelect.value) : null;
    const description = document.getElementById('mvDescription').value.trim() || 'Foto desde movil';
    const operacion = document.getElementById('mvOperacion').value.trim();
    const resultado = document.getElementById('mvResultado').value;

    const submitBtn = document.getElementById('mvSubmitBtn');
    submitBtn.disabled = true;
    submitBtn.textContent = q.length > 1 ? `Subiendo ${q.length} fotos...` : 'Subiendo...';

    // Envío en paralelo — todas las fotos a la vez, sin abortar si alguna falla
    const results = await Promise.allSettled(q.map((item, i) => {
        const exif = item.meta || {};
        const payload = {
            token: mobileViewToken,
            id: `photo_${Date.now()}_${i}_${Math.random().toString(36).substr(2, 5)}`,
            testId: test.id,
            step: selectedStep || null,
            image: item.dataUrl,
            description,
            operacion,
            resultado,
            executor: (mobileViewSession && mobileViewSession.executor) || '',
            timestamp: exif.captureDate || new Date().toISOString(),
            dimensions: '',
            size: '',
            sourceType: item.sourceType || 'mobile-gallery',
            originalFileName: exif.originalFileName || '',
            cameraMake: exif.cameraMake || '',
            cameraModel: exif.cameraModel || '',
            captureDate: exif.captureDate || '',
            gpsLatitude: exif.gpsLatitude || null,
            gpsLongitude: exif.gpsLongitude || null,
            gpsLatitudeRef: exif.gpsLatitudeRef || null,
            gpsLongitudeRef: exif.gpsLongitudeRef || null,
            orientation: exif.orientation || 1
        };
        return fetch('/sync/photo', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        }).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r; });
    }));

    const uploaded = results.filter(r => r.status === 'fulfilled').length;
    const failed   = results.filter(r => r.status === 'rejected').length;

    if (failed > 0 && uploaded === 0) {
        showMobileToast(`Error al subir las fotos. Reintentá.`, 'error');
        submitBtn.disabled = false;
        submitBtn.textContent = 'Reintentar';
        return;
    }
    if (failed > 0) {
        showMobileToast(`${uploaded} subida${uploaded > 1 ? 's' : ''}, ${failed} fallida${failed > 1 ? 's' : ''}`, 'error');
    } else {
        showMobileToast(uploaded > 1 ? `${uploaded} fotos enviadas a la PC` : 'Foto enviada a la PC', 'success');
    }

    // Reset
    window._mvQueue    = [];
    window._mvQueueIdx = 0;
    const preview = document.getElementById('mvPhotoPreview');
    if (preview) preview.style.display = 'none';
    const qbar = document.getElementById('mvQueueBar');
    if (qbar) qbar.style.display = 'none';
    document.getElementById('mvPhotoInput').value = '';
    const mi = document.getElementById('mvImageInput');
    if (mi) mi.value = '';
    document.getElementById('mvDescription').value = '';
    document.getElementById('mvOperacion').value = '';
    if (stepSelect) stepSelect.value = '';
    submitBtn.disabled = true;
    submitBtn.textContent = 'Subir evidencia';

    test.evidenceCount = (test.evidenceCount || 0) + uploaded;
}

function showMobileToast(msg, type) {
    const toast = document.createElement('div');
    toast.className = `mvToast ${type || ''}`;
    toast.textContent = msg;
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 2500);
}

function escapeHtml(s) {
    if (typeof s !== 'string') return '';
    return s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Texto de usuario (puede venir como numero o vacio) listo para insertar en HTML: siempre se escapa.
function escUsuario(v) {
    return escapeHtml(v == null ? '' : String(v));
}

// Valor para usar DENTRO de una cadena JS entre comillas simples dentro de un atributo HTML:
// onclick="f('${escapeJsAttr(id)}')". Primero se escapa para JS y despues para HTML, porque el navegador decodifica
// el atributo antes de ejecutarlo (escapeHtml solo no alcanza: &#39; vuelve a ser una comilla dentro del JS).
function escapeJsAttr(v) {
    const js = (v == null ? '' : String(v))
        .replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/"/g, '\\x22')
        .replace(/\n/g, '\\n').replace(/\r/g, '\\r').replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029')
        .replace(/</g, '\\x3c').replace(/>/g, '\\x3e');
    return escapeHtml(js);
}

// Numero seguro para usar sin comillas dentro de un atributo onclick (un paso o un indice nunca debe llevar codigo).
function numSeguro(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n : 0;
}

// HTML de una tabla de evidencia (se edita en pantalla, por eso se conserva el formato): se quita todo lo que pueda
// ejecutar codigo (script, iframe, atributos on*, javascript:). El analisis se hace en un <template> inerte.
function sanitizarHtmlTabla(html) {
    if (typeof html !== 'string' || !html) return '';
    const tpl = document.createElement('template');
    tpl.innerHTML = html;
    tpl.content.querySelectorAll('script,style,iframe,frame,frameset,object,embed,link,meta,base,applet,svg,math,form,noscript,template,noembed,noframes,xmp,plaintext').forEach(n => Element.prototype.remove.call(n));   // por prototipo: en un <form>, un hijo name="remove" tapa el metodo
    // Los atributos se leen con los metodos del prototipo: en un <form>, un hijo con name="attributes" tapa la propiedad
    // `attributes` y el filtro no veia ningun atributo (los on* sobrevivian).
    const P = Element.prototype;
    tpl.content.querySelectorAll('*').forEach(el => {
        for (const nombre of P.getAttributeNames.call(el)) {
            const a = { name: nombre, value: P.getAttribute.call(el, nombre) };
            const n = a.name.toLowerCase();
            const v = String(a.value).replace(/[\u0000-\u0020]/g, '').toLowerCase();
            const esUrl = n === 'href' || n === 'src' || n === 'action' || n === 'formaction' || n === 'xlink:href';
            // form/formaction: un boton de la tabla podia enviar un formulario de la pagina a otro sitio
            if (n.startsWith('on') || n === 'srcdoc' || n === 'form' || n === 'formaction' || (esUrl && /^(javascript|vbscript|data:text)/.test(v))
                || (n === 'style' && /(expression|javascript|url\()/.test(v))) P.removeAttribute.call(el, a.name);
        }
    });
    const cont = document.createElement('div');
    cont.appendChild(tpl.content.cloneNode(true));
    return cont.innerHTML;
}

// Auto-detectar modo movil al cargar la pagina
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', checkMobileMode);
} else {
    checkMobileMode();
}
