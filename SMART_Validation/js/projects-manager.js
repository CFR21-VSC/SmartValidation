/* ====================================================================
   PROJECTS MANAGER — gestor de multi-proyecto (DRP Validation Suite)

   Permite tener múltiples proyectos almacenados simultáneamente y
   switchear entre ellos sin perder datos. Cada proyecto guarda un
   "snapshot" completo (systemInfo + protocols + groups + tests +
   packageDocs + projectData + executor) que se hidrata en memoria
   cuando se abre.

   Arquitectura:
     - El proyecto ACTIVO vive replicado en localStorage `vscTestsData_v3`
       (igual que hoy). Así el resto del código (loadFromStorage,
       saveToStorage) no necesita cambios.
     - El catálogo de proyectos vive en IndexedDB `GestorEvidenciasProjectsDB`
       store `projects` con sus snapshots completos.
     - Las imágenes (IndexedDB `images` store) son COMPARTIDAS entre todos
       los proyectos. testIds son globalmente únicos → no colisionan.
     - Switch entre proyectos = save current → write target snapshot →
       window.location.reload(). Sencillo y bulletproof.

   API:
     VS.projects.bootstrap()                  → en DOMContentLoaded
     VS.projects.listAll({ archived })        → array
     VS.projects.get(id)                      → entry | null
     VS.projects.getActiveId() / setActiveId  → activo actual
     VS.projects.getActive()                  → entry activo
     VS.projects.saveCurrentToActive()        → snapshot in-memory → DB
     VS.projects.switchTo(id)                 → guarda current y abre target (reloads)
     VS.projects.createNew({name, blank})     → nuevo (reloads)
     VS.projects.duplicate(id, {name})        → clona (reloads al nuevo)
     VS.projects.rename(id, name)
     VS.projects.archive(id, archived)        → toggle archivado
     VS.projects.deleteProject(id)            → borrar + cleanup imágenes
     VS.projects.exportProject(id)            → descarga JSON
     VS.projects.importProject(data)          → importa desde JSON (reloads)
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    VS.projects = VS.projects || {};

    const DB_NAME = 'GestorEvidenciasProjectsDB';
    const DB_VERSION = 1;
    const STORE = 'projects';
    const ACTIVE_ID_KEY = 'vscActiveProjectId';
    const SNAPSHOT_KEY = 'vscTestsData_v3'; // matchea localStorage del gestor

    // ====================================================================
    // INDEXEDDB
    // ====================================================================
    function openDB() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open(DB_NAME, DB_VERSION);
            let cerrada = false, aviso = null;
            req.onerror = () => { clearTimeout(aviso); reject(req.error); };
            // Otra pestaña con la base abierta en una versión anterior impide actualizarla: antes la espera era infinita y sin
            // aviso. Ahora se avisa y, si no se libera en 10 s, se rechaza con un mensaje claro (si abre más tarde, se cierra).
            req.onblocked = () => {
                console.warn('[projects] la base local está bloqueada por otra pestaña');
                if (aviso) return;
                aviso = setTimeout(() => { cerrada = true; reject(new Error('La base local está bloqueada por otra pestaña del gestor abierta con una versión anterior: cerrala y reintentá.')); }, 10000);
            };
            req.onsuccess = () => {
                clearTimeout(aviso);
                if (cerrada) { try { req.result.close(); } catch (_) {} return; }
                resolve(req.result);
            };
            req.onupgradeneeded = (e) => {
                const db = e.target.result;
                if (!db.objectStoreNames.contains(STORE)) {
                    const s = db.createObjectStore(STORE, { keyPath: 'id' });
                    s.createIndex('byArchived', 'archived', { unique: false });
                    s.createIndex('byLastOpened', 'lastOpenedAt', { unique: false });
                }
            };
        });
    }

    async function dbGet(id) {
        const db = await openDB();
        try {
            return await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readonly');
                const r = tx.objectStore(STORE).get(id);
                r.onsuccess = () => res(r.result || null);
                r.onerror = () => rej(r.error);
            });
        } finally { db.close(); }
    }

    async function dbPut(entry) {
        const db = await openDB();
        try {
            await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readwrite');
                tx.objectStore(STORE).put(entry);
                tx.oncomplete = () => res();
                tx.onerror = () => rej(tx.error);
            });
        } finally { db.close(); }
        return entry;
    }

    async function dbDelete(id) {
        const db = await openDB();
        try {
            await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readwrite');
                tx.objectStore(STORE).delete(id);
                tx.oncomplete = () => res();
                tx.onerror = () => rej(tx.error);
            });
        } finally { db.close(); }
    }

    async function dbListAll() {
        const db = await openDB();
        try {
            return await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readonly');
                const items = [];
                const cur = tx.objectStore(STORE).openCursor();
                cur.onsuccess = (e) => {
                    const c = e.target.result;
                    if (c) { items.push(c.value); c.continue(); }
                    else res(items);
                };
                cur.onerror = () => rej(cur.error);
            });
        } finally { db.close(); }
    }

    // ====================================================================
    // SNAPSHOT helpers (localStorage)
    // ====================================================================
    // Longitud del texto del que salio cada snapshot leido (el que ya estaba serializado): evita volver a serializarlo solo para medirlo.
    const _largoSerializado = new WeakMap();
    function readCurrentSnapshot() {
        try {
            // Navegador sin lugar: lo vivo esta en memoria (ligado al proyecto activo) y es lo que se sube; la de disco esta vieja.
            const S = global.VS && global.VS.Storage;
            const mem = S && S.getCopiaMem ? S.getCopiaMem(getActiveId()) : null;
            if (mem) { const o = JSON.parse(mem); if (o && typeof o === 'object') _largoSerializado.set(o, mem.length); return o; }
            const s = localStorage.getItem(SNAPSHOT_KEY);
            if (!s) return null;
            const o = JSON.parse(s);
            if (o && typeof o === 'object') _largoSerializado.set(o, s.length);
            return o;
        } catch (e) { return null; }
    }

    function writeSnapshot(snap) {
        // La copia de trabajo cambia por este camino (entre o falle): la copia en memoria deja de valer.
        try { if (global.VS && global.VS.Storage && global.VS.Storage.clearCopiaMem) global.VS.Storage.clearCopiaMem(); } catch (_) {}
        if (snap == null) {
            localStorage.removeItem(SNAPSHOT_KEY);
        } else {
            // Sin lugar en el navegador: se liberan copias de resguardo viejas antes de fallar (ver guardarLocalLiberando)
            const texto = JSON.stringify(snap);
            if (typeof global.guardarLocalLiberando === 'function') {
                if (!global.guardarLocalLiberando(SNAPSHOT_KEY, texto)) throw new DOMException('Sin lugar en el navegador', 'QuotaExceededError');
            } else {
                localStorage.setItem(SNAPSHOT_KEY, texto);
            }
        }
    }

    function getActiveId() {
        return localStorage.getItem(ACTIVE_ID_KEY) || null;
    }
    // Proyecto que esta pestana tiene abierto. El id activo vive en localStorage y es COMPARTIDO entre pestanas: si otra
    // pestana abre o crea otro proyecto, el id cambia sin que esta se entere, y al guardar escribiria SU contenido bajo
    // el proyecto de la otra. Se detecta comparando contra lo que esta misma pestana fijo (03-H2).
    let _idPropio = localStorage.getItem(ACTIVE_ID_KEY) || null;
    let _avisoDesactualizada = false;
    let _datosAjenos = false;   // otra pestana modifico ESTE proyecto (copia de trabajo o revision): esta copia quedo atrasada
    // Esta pagina ya escribio la copia de trabajo y el id del proyecto DESTINO y esta por recargarse: lo que tiene en memoria
    // (y cualquier guardado o subida diferida que arranque ahora) sigue siendo del proyecto ORIGEN. Hasta la recarga nada se
    // guarda ni se sube: hacerlo escribiria el contenido del origen bajo el id del destino.
    let _enCambio = false;
    function setActiveId(id) {
        try { if (global.VS && global.VS.Storage && global.VS.Storage.clearCopiaMem) global.VS.Storage.clearCopiaMem(); } catch (_) {}   // cambio de proyecto
        _idPropio = id || null;
        if (id) localStorage.setItem(ACTIVE_ID_KEY, id);
        else localStorage.removeItem(ACTIVE_ID_KEY);
    }
    /** true si otra pestana cambio el proyecto activo: esta pestana no debe guardar hasta recargarse. */
    function pestanaDesactualizada() {
        return _enCambio || _datosAjenos || (localStorage.getItem(ACTIVE_ID_KEY) || null) !== _idPropio;
    }
    function _avisarDesactualizada() {
        if (_avisoDesactualizada || _enCambio || !pestanaDesactualizada()) return;
        _avisoDesactualizada = true;
        try {
            const d = document.createElement('div');
            d.id = 'avisoProyectoCambiado';
            d.setAttribute('role', 'alert');
            d.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483000;background:#b3261e;color:#fff;padding:10px 16px;font:14px/1.4 sans-serif;text-align:center';
            d.appendChild(document.createTextNode(_datosAjenos && (localStorage.getItem(ACTIVE_ID_KEY) || null) === _idPropio
                ? 'Este proyecto se modificó en otra pestaña. Recargá esta pestaña para seguir trabajando. '
                : 'Se abrió otro proyecto en otra pestaña. Esta pestaña no guarda cambios para no mezclar proyectos: recargala para seguir. '));
            const b = document.createElement('button');
            b.textContent = 'Recargar';
            b.style.cssText = 'margin-left:8px;padding:4px 12px;cursor:pointer';
            b.onclick = () => { try { global.onbeforeunload = null; } catch (_) {} location.reload(); };
            d.appendChild(b);
            document.body.appendChild(d);
        } catch (_) {}
    }
    global.addEventListener('storage', (e) => {
        if (e.key === ACTIVE_ID_KEY) { _avisarDesactualizada(); return; }
        // El evento llega solo a las OTRAS pestanas: nunca se marca a si misma. Si otra pestana toco la copia de trabajo o la
        // revision de este proyecto, lo que hay en pantalla quedo atrasado y subirlo pisaria lo de la otra.
        if (e.key === 'vscTestsData_v3' || (_idPropio && e.key === '_serverRev_' + _idPropio)) { _datosAjenos = true; _avisarDesactualizada(); }
    });

    // ====================================================================
    // DERIVADOS — stats a partir del snapshot
    // ====================================================================
    function computeStats(snapshot) {
        if (!snapshot) return { tests: 0, evidences: 0, protocols: 0, packageDocs: 0, sizeKB: 0 };
        const tests = snapshot.tests || [];
        const evidences = tests.reduce((s, t) =>
            s + (t.evidences || []).filter(e => e && !e.isEmpty).length, 0);
        let sizeKB = 0;
        try {
            const largo = _largoSerializado.get(snapshot);
            sizeKB = Math.round((largo !== undefined ? largo : JSON.stringify(snapshot).length) / 1024);
        } catch (e) {}
        return {
            tests: tests.length,
            evidences,
            protocols: (snapshot.protocols || []).length,
            packageDocs: (snapshot.packageDocs || []).length,
            sizeKB
        };
    }

    function refreshFromSnapshot(entry, snapshot) {
        const si = (snapshot && snapshot.systemInfo) || {};
        return Object.assign({}, entry, {
            cliente: si.cliente || entry.cliente || '',
            sistemaCode: si.codigoSistema || entry.sistemaCode || '',
            sistemaName: si.nombreSistema || entry.sistemaName || '',
            gampCat: si.categoriaGamp || entry.gampCat || '',
            stats: computeStats(snapshot)
        });
    }

    // ====================================================================
    // OPERACIONES PRINCIPALES
    // ====================================================================

    /** Snapshot del estado actual → entry del proyecto activo. */
    async function saveCurrentToActive() {
        const id = getActiveId();
        if (!id) return null;
        if (pestanaDesactualizada()) { _avisarDesactualizada(); return null; }   // otra pestana cambio de proyecto: no mezclar
        const snapshot = readCurrentSnapshot();
        let entry = await dbGet(id);
        if (!entry) return null;
        // Mientras se esperaba, esta pagina pudo pasar a otro proyecto: el contenido capturado ya no corresponde al id activo.
        if (getActiveId() !== id || pestanaDesactualizada()) return null;
        entry.snapshot = snapshot;
        entry.lastOpenedAt = new Date().toISOString();
        entry = refreshFromSnapshot(entry, snapshot);
        await dbPut(entry);
        // Write-through: non-blocking backup to server SQLite. Si falla (sin red,
        // server caído), lo encolamos para reintentar -- ver _enqueuePendingSync
        // en logica-modular.js (ambos scripts ya están cargados para cuando esto
        // se invoca en runtime, sin importar el orden de los <script> tags).
        if (global.VS && global.VS.Storage) {
            // La subida en vivo usa la revisión vigente al momento de enviar (ver syncSnapshot, que las
            // serializa). baseRev se captura acá solo para el reintento encolado si falla.
            const baseRev = global.VS.Storage.getBaseRev(id);
            const _sync = global.VS.Storage.syncProject
                ? global.VS.Storage.syncProject(id, snapshot, entry.name, { contentProjectId: id })   // id capturado junto con el contenido
                : global.VS.Storage.syncSnapshot(id, snapshot, entry.name, undefined, id);
            _sync.then((r) => {
                // 409 = copia atrasada: no se encola (reintentar no sirve; hay que bajar la del servidor).
                if (r && r.status === 409) return;
                // El servidor no lo acepto (400/413/422) o falta sesion/permiso (401/403): se avisa una sola vez por motivo.
                // Lo rechazado no se encola (reintentar no sirve); lo demas si.
                const clase = (!(r && r.data && r.data.ok) && global._avisarFalloGuardado) ? global._avisarFalloGuardado(r) : null;
                if (clase === 'rechazo') return;
                // Con base de diferencias el próximo guardado reenvía lo pendiente solo: no hace falta encolar.
                if (!(r && r.data && r.data.ok) && global.VS.Storage.hasDeltaBase && global.VS.Storage.hasDeltaBase(id)) return;
                if (!(r && r.data && r.data.ok) && global._enqueuePendingSync) {
                    global._enqueuePendingSync('snapshot', `snapshot:${id}`, { projectId: id, contentProjectId: id, snapshot, projectName: entry.name, baseRev });
                }
            }).catch(() => {
                if (global._enqueuePendingSync) {
                    global._enqueuePendingSync('snapshot', `snapshot:${id}`, { projectId: id, contentProjectId: id, snapshot, projectName: entry.name, baseRev });
                }
            });
        }
        return entry;
    }

    /** Informa a la pagina (logica-modular.js) el resultado de VS.Docs.pull: rescates, conflictos y fallos. */
    function _informarPull(projectId, rep) {
        try { if (rep && typeof global._vsHandleDocsPull === 'function') global._vsHandleDocsPull(projectId, rep); }
        catch (e) { console.warn('[projects] informe de sincronizacion de documentos fallo:', e); }
    }

    /** Deja en snapshot.packageDocs los documentos del proyecto.
     *  Los documentos viajan SOLO por la API de documentos (el snapshot del servidor trae un indice sin contenido):
     *  sin copia local salen de VS.Docs.list + get (maximo 4 pedidos a la vez); con copia local, VS.Docs.pull
     *  (servidor gana si cambio, la copia local distinta se rescata, lo que solo existe local se sube).
     *  tope: milisegundos maximos de espera (si el servidor no responde se sigue con lo local). */
    async function _rehydratePackageDocs(projectId, snapshot, local, tope) {
        const D = global.VS && global.VS.Docs;
        const entries = JSON.parse(JSON.stringify(Array.isArray(local) ? local : []));
        if (!D) { snapshot.packageDocs = entries; return null; }
        let timer = null;
        const trabajo = D.pull(projectId, entries);
        const espera = tope ? new Promise((res) => { timer = setTimeout(() => res('tope'), tope); }) : null;
        const rep = await (espera ? Promise.race([trabajo, espera]) : trabajo).catch((e) => { console.warn('[projects] pull de documentos fallo:', e); return null; });
        if (timer) clearTimeout(timer);
        if (rep === 'tope' || rep === null) {
            // Sin respuesta a tiempo: se sigue con las copias locales. El pull que quedo en vuelo trabaja sobre `entries`
            // (una copia) y no toca lo que se muestra.
            if (rep === 'tope') trabajo.catch(() => {});
            snapshot.packageDocs = Array.isArray(local) ? local : [];
            if (typeof global.showNotification === 'function') {
                global.showNotification('Sin conexión con el servidor: se muestran las copias locales de los documentos.', 'warning');
            }
            return null;
        }
        snapshot.packageDocs = entries;
        _informarPull(projectId, rep);
        const falloLista = (rep.failed || []).some((f) => f.code === '*');
        if (falloLista && typeof global.showNotification === 'function') {
            global.showNotification('Sin conexión con el servidor: se muestran las copias locales de los documentos.', 'warning');
        }
        return rep;
    }

    /** Descarga el snapshot de un proyecto desde el servidor y lo hidrata en IndexedDB. */
    async function downloadFromServer(id, opts) {
        if (!global.VS || !global.VS.Storage) throw new Error('Storage no disponible');
        const snapshot = await global.VS.Storage.getSnapshot(id);
        if (!snapshot) throw new Error('Proyecto no disponible en el servidor');
        const existing = await dbGet(id);
        const local = existing && existing.snapshot && Array.isArray(existing.snapshot.packageDocs) ? existing.snapshot.packageDocs : [];
        if (opts && opts.skipDocs) {
            // Solo interesa el resto del snapshot (pruebas, carpetas, protocolos): los documentos locales quedan como estan.
            snapshot.packageDocs = JSON.parse(JSON.stringify(local));
        } else {
            await _rehydratePackageDocs(id, snapshot, local);
        }
        const si = (snapshot.systemInfo) || {};
        const entry = existing || {
            id,
            name: si.nombreSistema || si.projectName || 'Proyecto restaurado',
            cliente: si.cliente || '',
            sistemaCode: si.codigoSistema || '',
            sistemaName: si.nombreSistema || '',
            gampCat: si.categoriaGamp || '',
            createdAt: new Date().toISOString(),
            archived: false,
        };
        entry.snapshot = snapshot;
        // Revisión del servidor de la que viene esta copia (se adopta como base recién al aplicarla: switchTo).
        entry.serverRev = global.VS.Storage.takeLastRev(id) || 0;
        entry.baseSnapshot = JSON.parse(JSON.stringify(snapshot));
        entry.lastOpenedAt = new Date().toISOString();
        const updated = refreshFromSnapshot(entry, snapshot);
        await dbPut(updated);
        // Registrar cuándo bajamos del server → el banner "hay cambios" compara contra esto
        try { localStorage.setItem(`_serverSyncFrom_${id}`, String(Date.now() / 1000)); } catch (_) {}
        return updated;
    }

    /** Carga el snapshot del proyecto target en localStorage y recarga la página. */
    async function switchTo(id) {
        const currentId = getActiveId();
        if (currentId && currentId !== id) {
            try { await saveCurrentToActive(); }
            catch (e) { console.warn('[projects] save current falló:', e); }
        }
        let target = await dbGet(id);
        // Si no está en IndexedDB local, intentar recuperarlo del servidor
        if (!target && global.VS && global.VS.Storage) {
            try { target = await downloadFromServer(id); }
            catch (e) { console.warn('[projects] downloadFromServer falló:', e); }
        }
        if (!target) throw new Error('Proyecto no encontrado: ' + id);
        // Desde aca la copia de trabajo y el id son los del destino pero la memoria de esta pagina sigue siendo la del origen.
        _enCambio = true;
        try {
            writeSnapshot(target.snapshot || null);
            setActiveId(id);
        } catch (e) { _enCambio = false; throw e; }
        if (global.VS && global.VS.Storage && global.VS.Storage.setLastProject) global.VS.Storage.setLastProject(id);
        // La copia local pasa a ser la del servidor: su revisión es la nueva base para las subidas.
        if (global.VS && global.VS.Storage && target.serverRev &&
            Number(target.serverRev) > global.VS.Storage.getBaseRev(id) + 1e-9) {
            global.VS.Storage.adoptRev(id, Number(target.serverRev), target.baseSnapshot);
        }
        target.lastOpenedAt = new Date().toISOString();
        try { await dbPut(target); } catch (e) { console.warn('[projects] no se pudo registrar la apertura:', e); }
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('SUITE_PROJECT_OPEN', 'project', id, {
                name: target.name, cliente: target.cliente, sistemaCode: target.sistemaCode
            }, 'Abrir proyecto: ' + target.name);
        }
        // Reload garantiza que TODA la app re-inicialice con los nuevos datos
        window.location.reload();
    }

    /** Crea un nuevo proyecto con packageDocs vacío.
     *  Los documentos se generan via AI Generator. */
    async function createNew(opts) {
        opts = opts || {};
        const name = (opts.name || '').trim() || 'Proyecto sin nombre';
        const currentId = getActiveId();
        if (currentId) {
            try { await saveCurrentToActive(); }
            catch (e) { console.warn('[projects] save current falló:', e); }
        }

        const seedDocs = [];

        const id = 'proj_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8);
        const blankSnapshot = {
            version: '3.0',
            storageMethod: 'indexeddb',
            systemInfo: opts.systemInfo || {
                empresa: '', cliente: '', nombreSistema: '', codigoSistema: '',
                versionSistema: '', categoriaGamp: '', tipoSistema: '', proveedor: '',
                revisor: '', aprobador: '', auditor: '',
                fechaInicio: '', fechaCierre: '', notasProyecto: ''
            },
            executor: '',
            protocols: [],
            groups: [],
            tests: [],
            projectData: { finalized: false, conclusion: '', resultado: '' },
            packageDocs: seedDocs,
            lastSaved: new Date().toISOString()
        };
        let entry = {
            id, name,
            cliente: '', sistemaCode: '', sistemaName: '', gampCat: '',
            createdAt: new Date().toISOString(),
            lastOpenedAt: new Date().toISOString(),
            archived: false,
            storagePath: opts.storagePath || null,
            hasFolderHandle: !!opts.folderHandle,
            snapshot: blankSnapshot,
            stats: computeStats(blankSnapshot)
        };
        entry = refreshFromSnapshot(entry, blankSnapshot);
        await dbPut(entry);

        // Si el usuario eligió una carpeta, guardamos el handle con el ID real del proyecto
        // (antes del reload, porque los handles de FS API viven en IndexedDB, no localStorage).
        if (opts.folderHandle && global.ValidationSuite && global.ValidationSuite.ProjectFolderFS) {
            try {
                await global.ValidationSuite.ProjectFolderFS.saveHandle(id, opts.folderHandle);
                // El handle temporal __pending__ ya no sirve, lo borramos
                await global.ValidationSuite.ProjectFolderFS.clearHandle('__pending__');
            } catch (e) {
                console.warn('[projects] No se pudo guardar el folder handle:', e);
            }
        }

        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('SUITE_PROJECT_CREATE', 'project', id, { name }, 'Nuevo proyecto: ' + name);
        }
        // Sincronizar al servidor antes del reload para que aparezca en todos los navegadores
        if (global.VS && global.VS.Storage) {
            try { await global.VS.Storage.syncSnapshot(id, blankSnapshot, name); } catch (_) {}
            // Descripción del sistema (la usan los agentes): viaja solo por PUT /descripcion, nunca en el snapshot ni en el
            // registro del proyecto. Vacía (o solo espacios) no se manda. Si el servidor no la guarda, el proyecto queda creado
            // y se deja una marca (solo el valor «1», sin texto) para avisarlo después de recargar.
            const descripcion = typeof opts.descripcionSistema === 'string' ? opts.descripcionSistema.trim() : '';
            if (descripcion && typeof global.VS.Storage.agentes === 'function') {
                let r = null;
                try { r = await global.VS.Storage.agentes(id, 'PUT', '/descripcion', { descripcion_sistema: descripcion }); } catch (_) { r = null; }
                if (!(r && r.status === 200)) {
                    try { sessionStorage.setItem('smartValidation.avisoDescripcion', '1'); } catch (_) {}
                }
            }
        }
        // Ficha del sistema: primeros datos del alta (revision 1). Sin ningun dato no se hace ninguna llamada. Si falla, el proyecto
        // queda creado y se deja una marca (solo «1», sin texto) para avisarlo despues de recargar. El cuerpo lo arma ficha-logica.js,
        // la misma funcion que usa el dialogo nativo.
        if (opts.fichaAlta && global.VS && global.VS.Storage && typeof global.VS.Storage.ficha === 'function') {
            let r = null;
            try {
                const L = await import('/ui/ficha-logica.js');
                const cuerpo = L.armarFichaDeAlta(opts.fichaAlta);
                if (cuerpo) {
                    r = await global.VS.Storage.ficha(id, 'POST', '', cuerpo);
                    if (!(r && r.status === 200)) {
                        try { sessionStorage.setItem('smartValidation.avisoFicha', '1'); } catch (_) {}
                    }
                }
            } catch (_) {
                try { sessionStorage.setItem('smartValidation.avisoFicha', '1'); } catch (_) {}
            }
        }
        // Switch al nuevo proyecto (ver _enCambio)
        _enCambio = true;
        try { writeSnapshot(blankSnapshot); setActiveId(id); } catch (e) { _enCambio = false; throw e; }
        window.location.reload();
    }

    /** Duplica un proyecto existente (mantiene contenido, nuevo id + nombre). */
    async function duplicate(id, opts) {
        opts = opts || {};
        const src = await dbGet(id);
        if (!src) throw new Error('Proyecto no encontrado');
        const newId = 'proj_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8);
        const newName = (opts.name || src.name + ' (copia)').trim();
        const copy = Object.assign({}, src, {
            id: newId,
            name: newName,
            createdAt: new Date().toISOString(),
            lastOpenedAt: new Date().toISOString(),
            archived: false,
            // Snapshot se duplica tal cual; testIds quedan iguales (puede causar
            // colisión de imágenes si se editan ambos proyectos a la vez, pero
            // como NO se pueden editar dos a la vez (es modelo single-active),
            // este caso solo surge si el usuario abre la copia y modifica algo.
            // Para esa fase, generamos nuevos testIds al duplicar.
            snapshot: regenerateTestIds(src.snapshot)
        });
        await dbPut(copy);
        if (global.VS && global.VS.Storage && copy.snapshot) {
            try { await global.VS.Storage.syncSnapshot(newId, copy.snapshot, copy.name); } catch (_) {}
        }
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('SUITE_PROJECT_DUPLICATE', 'project', newId, {
                sourceId: id, sourceName: src.name, newName
            }, 'Duplicar proyecto: ' + src.name + ' → ' + newName);
        }
        return copy;
    }

    /** Re-asigna testIds en el snapshot para evitar conflictos de imágenes. */
    function regenerateTestIds(snapshot) {
        if (!snapshot || !snapshot.tests) return snapshot;
        const copy = JSON.parse(JSON.stringify(snapshot));
        copy.tests = copy.tests.map(t => Object.assign({}, t, {
            id: 'test_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8)
        }));
        return copy;
    }

    async function rename(id, name) {
        const entry = await dbGet(id);
        if (!entry) throw new Error('Proyecto no encontrado');
        entry.name = String(name || '').trim() || entry.name;
        await dbPut(entry);
        return entry;
    }

    async function archive(id, archived) {
        const entry = await dbGet(id);
        if (!entry) throw new Error('Proyecto no encontrado');
        entry.archived = !!archived;
        await dbPut(entry);
        return entry;
    }

    /** Borrado de proyecto. Si era el activo, queda sin activo y se vacía localStorage. */
    async function deleteProject(id) {
        const entry = await dbGet(id);
        if (!entry) return;
        const wasActive = (getActiveId() === id);
        // (Imágenes huérfanas quedan en el `images` store — cleanup futuro.)
        await dbDelete(id);
        if (wasActive) {
            writeSnapshot(null);
            setActiveId(null);
        }
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('SUITE_PROJECT_DELETE', 'project', id, {
                name: entry.name, wasActive
            }, 'Eliminar proyecto: ' + entry.name);
        }
    }

    /** Descarga el proyecto como JSON portable. */
    // Nombre de archivo seguro SIN perder letras: se quitan los acentos (a, e, i, o, u, n quedan como letras base) en vez de
    // convertirlos en guiones bajos, y se agrega el final del id del proyecto para distinguir dos proyectos de nombre parecido.
    function _nombreArchivoProyecto(entry) {
        const marcas = new RegExp('[' + String.fromCharCode(0x300) + '-' + String.fromCharCode(0x36f) + ']', 'g');
        const base = String(entry.name || 'proyecto').normalize('NFD').replace(marcas, '')
            .replace(/[^\w\-]+/g, '_').replace(/^_+|_+$/g, '').substring(0, 60) || 'proyecto';
        const sufijo = String(entry.id || '').replace(/[^A-Za-z0-9]/g, '').slice(-6);
        return sufijo ? base + '-' + sufijo : base;
    }
    /** Evidencias del snapshot que tienen imagen (en este navegador o en el servidor): lo que NO viaja en el archivo. */
    function _contarEvidenciasConImagen(snapshot) {
        let n = 0;
        ((snapshot && snapshot.tests) || []).forEach(t => (t.evidences || []).forEach(e => { if (e && !e.isEmpty && (e.hasImage || e.image)) n++; }));
        return n;
    }

    async function exportProject(id) {
        // Lo VIVO primero: la copia de IndexedDB puede ir atrasada respecto de lo que hay en pantalla.
        if (id && id === getActiveId()) {
            try { await saveCurrentToActive(); } catch (e) { console.warn('[projects] no se pudo guardar lo vivo antes de exportar:', e); }
        }
        const entry = await dbGet(id);
        if (!entry) throw new Error('Proyecto no encontrado');
        const payload = {
            version: '1.0',
            type: 'drp-assurance-project',
            exportedAt: new Date().toISOString(),
            alcance: { incluye: ['datos del proyecto', 'pruebas', 'evidencias (datos)', 'documentos'], no_incluye: ['imagenes de las evidencias'],
                       evidencias_con_imagen: _contarEvidenciasConImagen(entry.snapshot) },
            project: {
                id: entry.id,
                name: entry.name,
                cliente: entry.cliente, sistemaCode: entry.sistemaCode,
                sistemaName: entry.sistemaName, gampCat: entry.gampCat,
                createdAt: entry.createdAt,
                snapshot: entry.snapshot
            }
        };
        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        const safeName = _nombreArchivoProyecto(entry);
        a.href = url;
        a.download = `Proyecto_${safeName}_${new Date().toISOString().split('T')[0]}.json`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 100);
        return entry;
    }

    /** Importa desde JSON (formato exportado arriba). Crea nuevo id, no pisa nada. */
    async function importProject(data) {
        if (!data || data.type !== 'drp-assurance-project' || !data.project) {
            throw new Error('Archivo JSON no es un proyecto DRP exportado.');
        }
        const src = data.project;
        const newId = 'proj_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8);
        const entry = {
            id: newId,
            name: src.name + ' (importado)',
            cliente: src.cliente || '',
            sistemaCode: src.sistemaCode || '',
            sistemaName: src.sistemaName || '',
            gampCat: src.gampCat || '',
            createdAt: new Date().toISOString(),
            lastOpenedAt: new Date().toISOString(),
            archived: false,
            snapshot: regenerateTestIds(src.snapshot),
            stats: computeStats(src.snapshot)
        };
        // Las imagenes NO viajan en este archivo y los ids de las pruebas se regeneran: una evidencia que figuraba con imagen
        // no puede quedar marcada como si la tuviera. Pasa a «pendiente» (con su descripcion y la nota de que la imagen no vino).
        const sinImagen = _marcarImagenesNoIncluidas(entry.snapshot);
        await dbPut(entry);
        // Sincronizar al servidor para que sea visible desde todos los navegadores
        const resultado = { evidenciasSinImagen: sinImagen, subido: null, documentosSinSubir: 0, motivo: '' };
        if (global.VS && global.VS.Storage && entry.snapshot) {
            resultado.subido = false;
            try {
                const r = await global.VS.Storage.syncSnapshot(newId, entry.snapshot, entry.name);
                resultado.subido = !!(r && r.data && r.data.ok);
                if (!resultado.subido) resultado.motivo = r ? ('el servidor respondio ' + r.status) : 'sin conexion con el servidor';
            } catch (e) { resultado.motivo = (e && e.message) || 'sin conexion con el servidor'; }
            // Los documentos viajan por la API de documentos; los que no suban ahora se suben al abrir el proyecto.
            if (global.VS.Docs && Array.isArray(entry.snapshot.packageDocs)) {
                try {
                    const rd = await global.VS.Docs.syncPackage(newId, entry.snapshot.packageDocs);
                    await dbPut(entry);
                    if (rd) resultado.documentosSinSubir = (rd.failed || []).length + (rd.conflicts || []).length + (rd.skipped || []).length;
                } catch (e) {
                    resultado.documentosSinSubir = entry.snapshot.packageDocs.length;
                    if (!resultado.motivo) resultado.motivo = (e && e.message) || 'no se pudieron subir los documentos';
                }
            }
        }
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('SUITE_PROJECT_IMPORT', 'project', newId, {
                name: entry.name, sourceName: src.name
            }, 'Importar proyecto: ' + entry.name);
        }
        // Resultado de ESTA importacion para quien la pidio (no se guarda con el proyecto).
        return Object.assign({}, entry, { _resultadoImportacion: resultado });
    }

    /** Evidencias con imagen en el snapshot importado: la imagen no vino, asi que quedan como pendientes. Devuelve cuantas. */
    function _marcarImagenesNoIncluidas(snapshot) {
        let n = 0;
        const nota = ' (imagen no incluida en el archivo importado)';
        ((snapshot && snapshot.tests) || []).forEach(t => (t.evidences || []).forEach(e => {
            if (!e || e.isEmpty || !(e.hasImage || e.image)) return;
            n++;
            e.hasImage = false;
            delete e.image;
            e.isEmpty = true;
            e.imagenNoIncluida = true;
            const d = String(e.description || '').trim();
            if (d.indexOf(nota) < 0) e.description = (d && d !== 'Evidencia pendiente' ? d : 'Evidencia') + nota;
        }));
        return n;
    }

    // ====================================================================
    // BOOTSTRAP — migrar datos existentes al modelo multi-proyecto
    // ====================================================================
    async function bootstrap() {
        try {
            const activeId = getActiveId();
            if (activeId) {
                let proj = await dbGet(activeId);
                if (proj) {
                    // Proyecto normal — reescribir snapshot en localStorage para que
                    // loadFromStorage() lea datos frescos desde IndexedDB (no localStorage stale)
                    if (proj.snapshot) {
                        // Documentos: con copia local se compara con el servidor (tope de 8 s; sin respuesta se sigue con lo local).
                        try {
                            await _rehydratePackageDocs(activeId, proj.snapshot, proj.snapshot.packageDocs, 8000);
                            proj = refreshFromSnapshot(proj, proj.snapshot);
                            await dbPut(proj);
                        } catch (e) { console.warn('[projects] sincronizacion de documentos al abrir fallo:', e); }
                    }
                    if (proj.snapshot) writeSnapshot(proj.snapshot);
                    return proj;
                }
                // IndexedDB vacía para este activeId — intentar recuperar snapshot del servidor
                if (global.VS && global.VS.Storage) {
                    try {
                        const snapshot = await global.VS.Storage.getSnapshot(activeId);
                        if (snapshot) {
                            await _rehydratePackageDocs(activeId, snapshot, []);
                            const sysInfo = snapshot.systemInfo || {};
                            let entry = {
                                id: activeId,
                                name: sysInfo.projectName || sysInfo.nombre || sysInfo.nombreSistema || 'Proyecto restaurado',
                                cliente: sysInfo.client || sysInfo.cliente || '',
                                sistemaCode: sysInfo.systemCode || sysInfo.codigoSistema || '',
                                sistemaName: sysInfo.systemName || sysInfo.nombreSistema || '',
                                gampCat: sysInfo.gampCategory || sysInfo.categoriaGamp || '',
                                createdAt: new Date().toISOString(),
                                lastOpenedAt: new Date().toISOString(),
                                archived: false,
                                snapshot,
                                stats: computeStats(snapshot),
                            };
                            entry = refreshFromSnapshot(entry, snapshot);
                            entry.serverRev = global.VS.Storage.takeLastRev(activeId) || 0;
                            await dbPut(entry);
                            writeSnapshot(snapshot);
                            global.VS.Storage.adoptRev(activeId);
                            console.info('[projects] Proyecto restaurado desde servidor:', activeId);
                            return entry;
                        }
                    } catch (e) {
                        console.warn('[projects] No se pudo recuperar snapshot del servidor:', e);
                    }
                }
                setActiveId(null); // stale
            }
            // No hay proyecto activo. Si hay snapshot en localStorage, migrar.
            const snapshot = readCurrentSnapshot();
            const hasData = snapshot && (
                (snapshot.tests || []).length > 0 ||
                (snapshot.packageDocs || []).length > 0 ||
                (snapshot.protocols || []).length > 0
            );
            // Restos de datos en este navegador sin proyecto activo: si el servidor ya tiene proyectos, NO se
            // crea un "Proyecto inicial" nuevo (se subía al servidor y ocultaba al real). Se resguarda la copia
            // y se deja que el usuario elija el proyecto del servidor.
            let _servidorConProyectos = false;
            if (hasData && global.VS && global.VS.Storage && typeof global.VS.Storage.listProjectsStrict === 'function') {
                try {
                    const sr = await global.VS.Storage.listProjectsStrict();
                    _servidorConProyectos = !!(sr.ok && (sr.projects || []).length > 0);
                } catch (_) {}
            }
            if (hasData && _servidorConProyectos) {
                try {
                    // Se conserva una sola copia de resguardo: las anteriores llenaban el almacenamiento del navegador
                    const viejas = [];
                    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k && k.indexOf('_copiaHuerfana_') === 0) viejas.push(k); }
                    viejas.forEach((k) => localStorage.removeItem(k));
                    localStorage.setItem('_copiaHuerfana_' + Date.now(), JSON.stringify(snapshot));
                } catch (_) {}
                writeSnapshot(null);
                console.info('[projects] Datos locales sin proyecto activo resguardados; se consulta el servidor');
            }
            if (hasData && !_servidorConProyectos) {
                const sistemaName = (snapshot.systemInfo && snapshot.systemInfo.nombreSistema) || '';
                const baseName = sistemaName ? `Proyecto inicial — ${sistemaName}` : 'Proyecto inicial';
                const id = 'proj_initial_' + Date.now();
                let entry = {
                    id,
                    name: baseName,
                    cliente: '', sistemaCode: '', sistemaName: '', gampCat: '',
                    createdAt: new Date().toISOString(),
                    lastOpenedAt: new Date().toISOString(),
                    archived: false,
                    snapshot,
                    stats: computeStats(snapshot)
                };
                entry = refreshFromSnapshot(entry, snapshot);
                await dbPut(entry);
                setActiveId(id);
                console.info('[projects] Proyecto inicial creado por migración:', baseName);
                return entry;
            }
            // Sin datos locales — consultar el servidor por proyectos existentes (cross-browser sync)
            if (global.VS && global.VS.Storage) {
                try {
                    const serverProjects = await global.VS.Storage.listProjects();
                    if (serverProjects && serverProjects.length > 0) {
                        const real = serverProjects
                            .slice()
                            .sort((a, b) => (b.updated_at || b.last_opened_at || 0) - (a.updated_at || a.last_opened_at || 0));
                        // Con más de un proyecto real no se adivina por fecha de modificación (puede ser otro distinto
                        // del que se está validando): se abre el último que ESTE usuario abrió en cualquier navegador
                        // (lo registra el servidor); si no hay ninguno, elige desde el selector de proyectos.
                        const elegido = real.length === 1 ? real[0] : real.find(p => p.last_opened_by_me);
                        if (!elegido) {
                            console.info('[projects] Auto-sync omitido: hay ' + real.length + ' proyectos en el servidor, se elige manualmente');
                        } else {
                            try {
                                const entry = await downloadFromServer(elegido.id);
                                setActiveId(entry.id);
                                writeSnapshot(entry.snapshot);
                                // La copia local ES la del servidor: se adopta su revisión + snapshot como base de
                                // diferencias. Sin esto el navegador quedaba con revisión 0 y todos sus guardados
                                // eran rechazados por el servidor (409) como "copia desactualizada".
                                if (entry.serverRev) global.VS.Storage.adoptRev(entry.id, entry.serverRev, entry.baseSnapshot);
                                console.info('[projects] Auto-sync: proyecto descargado del servidor:', entry.name);
                                return entry;
                            } catch (e) {
                                console.warn('[projects] Auto-sync downloadFromServer falló:', e);
                            }
                        }
                    }
                } catch (e) {
                    console.warn('[projects] Auto-sync listProjects falló:', e);
                }
            }
            return null;
        } catch (e) {
            console.error('[projects] bootstrap falló:', e);
            return null;
        }
    }

    async function getActive() {
        const id = getActiveId();
        if (!id) return null;
        return await dbGet(id);
    }

    // ====================================================================
    // EXPORTS
    // ====================================================================
    /** Sube el snapshot actual al servidor y devuelve {ok, name} o lanza error. */
    async function forceSyncToServer() {
        const id = getActiveId();
        if (!id) throw new Error('No hay proyecto activo');
        const entry = await saveCurrentToActive();
        if (!entry) throw new Error('No se pudo guardar localmente');
        if (!global.VS || !global.VS.Storage) throw new Error('Servidor no disponible');
        const snapshot = entry.snapshot || (readCurrentSnapshot && readCurrentSnapshot()) || {};
        const r = await global.VS.Storage.syncSnapshot(id, snapshot, entry.name);
        if (r && r.status === 409) throw new Error('El servidor tiene una versión más nueva del proyecto: actualizá desde el servidor antes de subir');
        if (!r || !r.data || !r.data.ok) throw new Error('El servidor rechazó el snapshot');
        return { ok: true, name: entry.name };
    }

    VS.projects.bootstrap = bootstrap;
    VS.projects.listAll = async function ({ archived } = {}) {
        const all = await dbListAll();
        if (typeof archived === 'boolean') {
            return all.filter(p => !!p.archived === archived);
        }
        return all;
    };
    VS.projects.get = dbGet;
    VS.projects.getActiveId = getActiveId;
    VS.projects.getActive = getActive;
    VS.projects.saveCurrentToActive = saveCurrentToActive;
    VS.projects.pestanaDesactualizada = pestanaDesactualizada;
    VS.projects.switchTo = switchTo;
    VS.projects.createNew = createNew;
    VS.projects.duplicate = duplicate;
    VS.projects.rename = rename;
    VS.projects.archive = archive;
    VS.projects.deleteProject = deleteProject;
    VS.projects.downloadFromServer = downloadFromServer;
    VS.projects.forceSyncToServer = forceSyncToServer;
    VS.projects.exportProject = exportProject;
    VS.projects.importProject = importProject;
    VS.projects.computeStats = computeStats;

})(window);
