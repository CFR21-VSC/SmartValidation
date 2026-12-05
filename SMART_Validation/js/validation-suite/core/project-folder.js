/* ====================================================================
   VALIDATION SUITE — PROJECT FOLDER (Fase C, storage layer)
   "Carpeta virtual" del proyecto persistida en IndexedDB.

   Cada entrada representa un doc archivado con su firma:
     {
       id          : "{projectId}|{pkgCode}|{type}|{code}|{version}",
       projectId   : id del proyecto activo al archivar (las entradas sin projectId son
                     anteriores a este campo: no se muestran ni se exportan en ningun proyecto),
       pkgCode, type, code, version,
       content     : JSON completo del doc,
       hash        : SHA-256 del JSON con sangria de 2 espacios (el texto que se escribe en el ZIP),
       signedBy    : nombre del firmante,
       signedAt    : timestamp ISO,
       sizeBytes   : tamaño del JSON serializado
     }

   API:
     VS.projectFolder.saveDoc(pkgCode, doc, signedBy) → entry
     VS.projectFolder.listAll(pkgCode?)               → entries[]   (solo las del proyecto activo)
     VS.projectFolder.deleteEntry(id)                 → void        (solo si es del proyecto activo)
     VS.projectFolder.exportZip(pkgCode)              → { blob, fileName, manifest }
   El proyecto es el activo (VS.projects.getActiveId()); se puede forzar con opts/meta.projectId.

   Usa DB separada `ProjectFolderDB` para no mezclar con el storage del gestor.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    VS.projectFolder = VS.projectFolder || {};

    const DB_NAME = 'ProjectFolderDB';
    const DB_VERSION = 2;
    const STORE = 'archivedDocs';

    function openDB() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open(DB_NAME, DB_VERSION);
            req.onerror = () => reject(req.error);
            req.onsuccess = () => resolve(req.result);
            req.onupgradeneeded = (e) => {
                const db = e.target.result;
                let s;
                if (!db.objectStoreNames.contains(STORE)) {
                    s = db.createObjectStore(STORE, { keyPath: 'id' });
                    s.createIndex('byPkg', 'pkgCode', { unique: false });
                    s.createIndex('byType', ['pkgCode', 'type'], { unique: false });
                } else {
                    s = e.target.transaction.objectStore(STORE);
                }
                // Version 2: indice por proyecto. Los registros viejos (sin projectId) no entran al indice: nadie los lee.
                if (!s.indexNames.contains('byProject')) s.createIndex('byProject', 'projectId', { unique: false });
            };
        });
    }

    // SHA-256 de un texto (UTF-8) o de bytes. Sin crypto.subtle (http en red local) usa el de respaldo del gestor
    // (VS.Storage.sha256Bytes, js/storage-server.js). null = no hay forma de calcularlo: quien lo use lo declara.
    async function sha256Hex(datos) {
        const bytes = typeof datos === 'string' ? new TextEncoder().encode(datos) : datos;
        if (global.crypto && global.crypto.subtle) {
            try {
                const buf = await global.crypto.subtle.digest('SHA-256', bytes);
                return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
            } catch (e) {
                console.warn('[project-folder] SHA-256 falló:', e);
            }
        }
        const S = global.VS && global.VS.Storage;
        if (S && typeof S.sha256Bytes === 'function') {
            try { return await S.sha256Bytes(bytes); } catch (e) { console.warn('[project-folder] SHA-256 de respaldo falló:', e); }
        }
        return null;
    }
    const HUELLA_NO_DISPONIBLE = 'huella no disponible: este navegador no ofrece SHA-256 (crypto.subtle exige https o localhost)';

    /** Proyecto al que pertenece la carpeta: el indicado o el activo. null si no hay. */
    function proyectoActivoId(explicito) {
        if (explicito) return String(explicito);
        const P = global.ValidationSuite && global.ValidationSuite.projects;
        let id = null;
        try { id = P && typeof P.getActiveId === 'function' ? P.getActiveId() : null; } catch (e) { id = null; }
        return id ? String(id) : null;
    }

    function makeId(projectId, pkgCode, type, code, version) {
        return [projectId, pkgCode, type, code, version].join('|');
    }

    /** Guarda (o reemplaza) un doc en la carpeta del proyecto.
     *  signerMeta (opcional): { rol, signerId, iniciales, firmaImage, pinVerified }
     *  cuando proviene del modal PIN — habilita auditoría 21 CFR Part 11. */
    async function saveDoc(pkgCode, doc, signedBy, signerMeta) {
        if (!doc || !doc.type) throw new Error('Doc sin type — no se puede archivar.');
        const type = doc.type;
        const code = (doc.document && doc.document.code) || 'sin-codigo';
        const version = (doc.document && doc.document.version) || '1.0';
        const meta = signerMeta || {};
        const projectId = proyectoActivoId(meta.projectId);
        if (!projectId) throw new Error('No hay proyecto activo — no se puede archivar en la carpeta del proyecto.');
        // La huella es la del texto EXACTO que exportZip escribe en el ZIP (mismo JSON.stringify con sangria).
        const contentStr = JSON.stringify(doc, null, 2);
        const hash = await sha256Hex(contentStr);
        const id = makeId(projectId, pkgCode || 'PKG', type, code, version);

        const entry = {
            id,
            projectId,
            pkgCode: pkgCode || 'PKG',
            type,
            code,
            version,
            content: doc,
            hash,
            signedBy: signedBy || 'Sin identificar',
            signedAt: new Date().toISOString(),
            sizeBytes: new TextEncoder().encode(contentStr).length,
            // Metadata 21 CFR Part 11 (cuando la firma vino de openSignWithPinModal)
            signerRol: meta.rol || null,
            signerId: meta.signerId || null,
            signerIniciales: meta.iniciales || null,
            firmaImage: meta.firmaImage || null,
            pinVerified: !!meta.pinVerified
        };

        const db = await openDB();
        try {
            await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readwrite');
                tx.objectStore(STORE).put(entry);
                tx.oncomplete = () => res();
                tx.onerror = () => rej(tx.error);
            });
        } finally {
            db.close();
        }
        return entry;
    }

    /** Lista los entries del proyecto activo (o de `projectId`); opcionalmente filtrados por pkgCode.
     *  Sin proyecto: []. Los registros anteriores al campo projectId no pertenecen a ningun proyecto y no se devuelven. */
    async function listAll(pkgCode, projectId) {
        const pid = proyectoActivoId(projectId);
        if (!pid) return [];
        const db = await openDB();
        try {
            return await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE, 'readonly');
                const store = tx.objectStore(STORE);
                const items = [];
                const cursorReq = store.index('byProject').openCursor(IDBKeyRange.only(pid));
                cursorReq.onsuccess = (e) => {
                    const c = e.target.result;
                    if (c) { if (!pkgCode || c.value.pkgCode === pkgCode) items.push(c.value); c.continue(); }
                    else resolve(items);
                };
                cursorReq.onerror = () => reject(cursorReq.error);
            });
        } finally {
            db.close();
        }
    }

    async function getEntry(id, projectId) {
        const pid = proyectoActivoId(projectId);
        if (!pid) return null;
        const db = await openDB();
        try {
            return await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readonly');
                const req = tx.objectStore(STORE).get(id);
                req.onsuccess = () => res(req.result && req.result.projectId === pid ? req.result : null);
                req.onerror = () => rej(req.error);
            });
        } finally {
            db.close();
        }
    }

    async function deleteEntry(id, projectId) {
        const pid = proyectoActivoId(projectId);
        if (!pid) return;
        const db = await openDB();
        try {
            await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readwrite');
                const store = tx.objectStore(STORE);
                const g = store.get(id);
                // Solo se borra lo del proyecto: un id de otro proyecto (o de un registro viejo) no se toca.
                g.onsuccess = () => { if (g.result && g.result.projectId === pid) store.delete(id); };
                tx.oncomplete = () => res();
                tx.onerror = () => rej(tx.error);
            });
        } finally {
            db.close();
        }
    }

    async function clearAll(pkgCode, projectId) {
        const entries = await listAll(pkgCode, projectId);
        for (const e of entries) await deleteEntry(e.id, projectId);
        return entries.length;
    }

    /** Exporta la carpeta como ZIP descargable. */
    async function exportZip(pkgCode, projectId) {
        if (typeof JSZip === 'undefined') throw new Error('JSZip no está cargado.');
        const pid = proyectoActivoId(projectId);
        if (!pid) throw new Error('No hay proyecto activo — no se puede exportar la carpeta del proyecto.');
        const entries = await listAll(pkgCode, pid);
        if (entries.length === 0) {
            throw new Error('No hay docs archivados en este proyecto. Firmá al menos uno primero.');
        }

        const zip = new JSZip();
        const generated = new Date().toISOString();
        const manifest = {
            version: '1.0',
            projectId: pid,
            pkgCode: pkgCode || 'PKG',
            generated,
            totalEntries: entries.length,
            byType: {},
            huellas: { calculadas: 0, noDisponibles: 0 },
            entries: []
        };

        for (const e of entries) {
            const folder = `proyecto/${safeName(e.type)}/`;
            const baseName = `${safeName(e.code)}_v${safeName(e.version)}`;

            if (e.kind === 'attachment' && e.payload) {
                // Adjuntos binarios (PDF del Libro, ZIPs, etc.) — se guardan
                // con su filename original + sidecar JSON con metadata.
                const fileName = e.fileName ? safeFileName(e.fileName) : (baseName + '.bin');
                const attachPath = folder + fileName;
                const sigPath = folder + baseName + '.attachment.json';
                zip.file(attachPath, e.payload);
                // Huella sobre los bytes que se escriben (verificable); la del registro queda aparte.
                const hashAdj = await sha256Hex(e.payload);
                if (hashAdj) manifest.huellas.calculadas++; else manifest.huellas.noDisponibles++;
                zip.file(sigPath, JSON.stringify({
                    kind: 'attachment',
                    fileName,
                    mime: e.mime,
                    hash_sha256: hashAdj,
                    huella_estado: hashAdj ? 'calculada sobre el archivo del ZIP' : HUELLA_NO_DISPONIBLE,
                    hash_al_archivar: e.hash || null,
                    attachedBy: e.signedBy,
                    attachedAt: e.signedAt,
                    sizeBytes: e.sizeBytes,
                    note: e.note || ''
                }, null, 2));
                manifest.byType[e.type] = (manifest.byType[e.type] || 0) + 1;
                manifest.entries.push({
                    id: e.id,
                    type: e.type, code: e.code, version: e.version,
                    kind: 'attachment',
                    fileName,
                    mime: e.mime,
                    hash: hashAdj,
                    signedBy: e.signedBy, signedAt: e.signedAt,
                    sizeBytes: e.sizeBytes,
                    paths: { attachment: attachPath, metadata: sigPath }
                });
                continue;
            }

            const docPath = folder + baseName + '.json';
            const sigPath = folder + baseName + '.signature.json';

            // El archivo del ZIP ES el texto sobre el que se calcula la huella publicada: recalcular el SHA-256 del
            // archivo extraido da exactamente `hash_sha256`.
            const texto = JSON.stringify(e.content, null, 2);
            const hashDoc = await sha256Hex(texto);
            if (hashDoc) manifest.huellas.calculadas++; else manifest.huellas.noDisponibles++;
            zip.file(docPath, texto);
            zip.file(sigPath, JSON.stringify({
                hash_sha256: hashDoc,
                huella_estado: hashDoc ? 'calculada sobre el archivo del ZIP' : HUELLA_NO_DISPONIBLE,
                hash_al_archivar: e.hash || null,
                coincide_con_el_archivado: !!(hashDoc && e.hash && hashDoc === e.hash),
                algorithm: 'SHA-256',
                signedBy: e.signedBy,
                signedAt: e.signedAt,
                doc: { type: e.type, code: e.code, version: e.version },
                sizeBytes: new TextEncoder().encode(texto).length,
                verification: 'Recomputar SHA-256 sobre `' + docPath + '` y comparar contra `hash_sha256`.'
            }, null, 2));

            manifest.byType[e.type] = (manifest.byType[e.type] || 0) + 1;
            manifest.entries.push({
                id: e.id,
                type: e.type, code: e.code, version: e.version,
                hash: hashDoc,
                signedBy: e.signedBy, signedAt: e.signedAt,
                sizeBytes: new TextEncoder().encode(texto).length,
                paths: { document: docPath, signature: sigPath }
            });
        }

        zip.file('MANIFEST.json', JSON.stringify(manifest, null, 2));
        zip.file('README.txt', buildReadme(manifest));

        const blob = await zip.generateAsync({
            type: 'blob', compression: 'DEFLATE', compressionOptions: { level: 6 }
        });
        const fileName = `Proyecto_${safeName(pkgCode || 'PKG')}_${generated.split('T')[0]}.zip`;

        // Auto-descarga
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 100);

        return { blob, fileName, manifest };
    }

    function buildReadme(m) {
        const tipos = Object.entries(m.byType).map(([t, n]) => `  · ${t} (${n})`).join('\n');
        return [
            'CARPETA DEL PROYECTO — ARCHIVO FIRMADO',
            '═══════════════════════════════════════',
            '',
            `Paquete : ${m.pkgCode}`,
            `Proyecto: ${m.projectId}`,
            `Generado: ${m.generated}`,
            `Total   : ${m.totalEntries} doc(s) firmado(s)`,
            '',
            'TIPOS ARCHIVADOS',
            '----------------',
            tipos,
            '',
            'ESTRUCTURA DEL ZIP',
            '------------------',
            '  README.txt',
            '  MANIFEST.json',
            '  proyecto/',
            '    {TYPE}/',
            '      {CODE}_v{VERSION}.json           — doc archivado',
            '      {CODE}_v{VERSION}.signature.json — firma + hash SHA-256',
            '',
            'PROPÓSITO',
            '---------',
            'Snapshot firmado del paquete documental. Cada doc archivado tiene',
            'un hash SHA-256 que permite verificar integridad post-extracción.',
            'Es el "archivo regulatorio" del proyecto — equivalente a un repo',
            'documental controlado para auditoría GxP.',
            '',
            'VERIFICACIÓN',
            '------------',
            '  Linux/Mac : sha256sum proyecto/{TYPE}/{CODE}_v{VERSION}.json',
            '  Windows   : certutil -hashfile proyecto\\{TYPE}\\{CODE}_v{VERSION}.json SHA256',
            '',
            'Comparar el output contra `hash_sha256` en el sidecar .signature.json.',
            m.huellas && m.huellas.noDisponibles
                ? `ATENCION: huella no disponible en ${m.huellas.noDisponibles} archivo(s) (este navegador no pudo calcular SHA-256); esos archivos no se pueden verificar.`
                : '',
            '',
            '— DRP Assurance Validation Suite —'
        ].join('\n');
    }

    function safeName(s) {
        const n = String(s || '')
            .replace(/[<>:"/\\|?*\x00-\x1f]/g, '_')
            .replace(/\s+/g, '_')
            .replace(/_{2,}/g, '_')
            .replace(/^_+|_+$/g, '')
            .substring(0, 80);
        // vacio o solo puntos («.», «..») no pueden ser un componente de ruta dentro del ZIP
        return (n === '' || /^\.+$/.test(n)) ? '_' : n;
    }

    /** Nombre de archivo de un adjunto para el ZIP: sin separadores de ruta (se queda con el ultimo tramo), sin caracteres
     *  invalidos, nunca vacio ni de solo puntos, y conservando la extension si hay que acortarlo. */
    function safeFileName(s) {
        let n = String(s == null ? '' : s).split(/[\\/]/).pop()
            .replace(/[<>:"|?*\x00-\x1f]/g, '_')
            .replace(/^\s+|[\s.]+$/g, '');
        if (n === '' || /^\.+$/.test(n)) return 'adjunto.bin';
        if (n.length > 120) {
            const m = /(\.[A-Za-z0-9]{1,10})$/.exec(n);
            const ext = m ? m[1] : '';
            n = n.slice(0, 120 - ext.length) + ext;
        }
        return n;
    }

    /** Adjunta un Blob arbitrario (PDF, ZIP, etc.) a la carpeta del proyecto.
     *  Reutiliza el mismo store, marcando kind='attachment' para distinguirlo
     *  de los docs firmados (kind ausente / 'doc'). El blob se guarda como
     *  Uint8Array para evitar problemas de re-hidratación cross-browser. */
    async function attachBlob(pkgCode, blob, meta) {
        if (!blob) throw new Error('Falta el Blob.');
        meta = meta || {};
        const fileName = meta.fileName || 'adjunto.bin';
        const mime = blob.type || 'application/octet-stream';
        const buf = new Uint8Array(await blob.arrayBuffer());
        const projectId = proyectoActivoId(meta.projectId);
        if (!projectId) throw new Error('No hay proyecto activo — no se puede adjuntar a la carpeta del proyecto.');
        // Huella de los bytes del adjunto (antes era la de un texto armado con el nombre y la fecha: no se podia comprobar).
        const hash = await sha256Hex(buf);
        const type = meta.type || 'ATTACHMENT';
        const code = meta.code || fileName;
        const version = meta.version || new Date().toISOString().slice(0, 16);
        const id = makeId(projectId, pkgCode || 'PKG', type, code, version);

        const entry = {
            id,
            projectId,
            pkgCode: pkgCode || 'PKG',
            type,
            code,
            version,
            kind: 'attachment',
            fileName,
            mime,
            payload: buf,
            hash,
            signedBy: meta.attachedBy || 'Sin identificar',
            signedAt: new Date().toISOString(),
            sizeBytes: buf.length,
            note: meta.note || ''
        };

        const db = await openDB();
        try {
            await new Promise((res, rej) => {
                const tx = db.transaction(STORE, 'readwrite');
                tx.objectStore(STORE).put(entry);
                tx.oncomplete = () => res();
                tx.onerror = () => rej(tx.error);
            });
        } finally {
            db.close();
        }
        return entry;
    }

    VS.projectFolder.saveDoc = saveDoc;
    VS.projectFolder.attachBlob = attachBlob;
    VS.projectFolder.listAll = listAll;
    VS.projectFolder.getEntry = getEntry;
    VS.projectFolder.deleteEntry = deleteEntry;
    VS.projectFolder.clearAll = clearAll;
    VS.projectFolder.exportZip = exportZip;
    VS.projectFolder._sha256 = sha256Hex;

})(window);
