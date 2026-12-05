/* ====================================================================
   VALIDATION SUITE — TOMO III (EVIDENCIAS RAW)
   Empaqueta como ZIP descargable el material crudo de los AEX:

     - evidencias/{AEX}/{TC}/{nn}_{filename}.{ext}  → archivos originales
     - Tomo_III_Registro_de_evidencias.pdf          → registro formal (formato común: portada, alcance,
                                                      archivos con su SHA-256, omitidas, cómo verificar)
     - MANIFEST.json                                → inventario + hashes (verificación automática)
     - INDICE_IMAGENES.pdf                          → índice visual (miniaturas); aparte del registro: no repite
                                                      su tabla, solo muestra las imágenes
     - LEEME.txt                                    → tres líneas que remiten al registro

   Es el complemento digital del Libro de Validación (Tomo I + Tomo II).
   El Libro embebe las imágenes en formato reducido; el Tomo III conserva
   los originales full-resolution para auditoría regulatoria GxP.

   Uso:
     VS.tomoIII.generate(packageDocs, opts)
       → arma el ZIP y lo descarga.

   Requiere JSZip (cargado vía CDN en index.html).
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    VS.tomoIII = VS.tomoIII || {};

    // ====================================================================
    // HELPERS
    // ====================================================================

    function parseDataUrl(dataUrl) {
        if (!dataUrl || typeof dataUrl !== 'string') return null;
        const m = dataUrl.match(/^data:([^;]+);base64,(.+)$/);
        if (m) return { mimeType: m[1], base64: m[2] };
        // SVG sin base64 (data:image/svg+xml,<svg...>)
        const m2 = dataUrl.match(/^data:(image\/svg\+xml)(?:;[^,]+)?,(.+)$/);
        if (m2) {
            const raw = decodeURIComponent(m2[2]);
            const b64 = typeof btoa === 'function' ? btoa(unescape(encodeURIComponent(raw))) : null;
            if (b64) return { mimeType: m2[1], base64: b64 };
        }
        return null;
    }

    function extensionFor(mimeType) {
        switch (String(mimeType || '').toLowerCase()) {
            case 'image/png': return 'png';
            case 'image/jpeg':
            case 'image/jpg': return 'jpg';
            case 'image/svg+xml': return 'svg';
            case 'image/gif': return 'gif';
            case 'image/webp': return 'webp';
            default: return 'bin';
        }
    }

    function base64ToBytes(b64) {
        const binStr = atob(b64);
        const bytes = new Uint8Array(binStr.length);
        for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
        return bytes;
    }

    // SHA-256 de los bytes. Sin crypto.subtle (http en red local) usa el de respaldo del gestor (VS.Storage.sha256Bytes,
    // js/storage-server.js). Devuelve null solo si no hay forma de calcularlo: quien lo use debe declararlo, no callarlo.
    async function sha256Hex(bytes) {
        if (global.crypto && global.crypto.subtle) {
            try {
                const buf = await global.crypto.subtle.digest('SHA-256', bytes);
                return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
            } catch (e) {
                console.warn('[tomo-iii] crypto.subtle.digest falló:', e);
            }
        }
        const S = global.VS && global.VS.Storage;
        if (S && typeof S.sha256Bytes === 'function') {
            try { return await S.sha256Bytes(bytes); } catch (e) { console.warn('[tomo-iii] SHA-256 de respaldo falló:', e); }
        }
        return null;
    }

    function safeName(s) {
        return String(s || '')
            .replace(/[<>:"/\\|?*\x00-\x1f]/g, '_')
            .replace(/\s+/g, '_')
            .replace(/_{2,}/g, '_')
            .replace(/^_+|_+$/g, '')
            .substring(0, 80);
    }

    const REGISTRO_PDF = 'Tomo_III_Registro_de_evidencias.pdf';

    // Fecha y hora local «dd/mm/aaaa hh:mm».
    function fechaHoraLocal(d) {
        const p2 = (n) => String(n).padStart(2, '0');
        return p2(d.getDate()) + '/' + p2(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' + p2(d.getHours()) + ':' + p2(d.getMinutes());
    }

    // Quien genera el paquete: el dato que se pasa, o la sesion activa del gestor; si no hay ninguno, null (se dice «No informado»).
    function quienGenera(opts) {
        if (opts && opts.generadoPor) return String(opts.generadoPor);
        try {
            const au = VS.auth && VS.auth.getActiveSession && VS.auth.getActiveSession();
            const n = au && (au.displayName || au.username);
            if (n) return String(n);
        } catch (e) { /* sin sesion legible */ }
        return null;
    }

    function fmtKB(bytes) {
        if (!bytes) return '—';
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / 1024 / 1024).toFixed(2) + ' MB';
    }

    // ====================================================================
    // GENERACIÓN PRINCIPAL
    // ====================================================================

    /**
     * Genera el ZIP del Tomo III.
     * @param {Array} packageDocs - paquete documental cargado (debe tener al menos un AEX)
     * @param {Object} [opts] - {
     *     fileName?: string,         // override del nombre del ZIP
     *     includeIndexPdf?: bool,    // default true
     *     generateHashes?: bool,     // default true (SHA-256 si crypto.subtle disponible)
     *     onProgress?: (msg) => void // callback de progreso
     *   }
     */
    async function generate(packageDocs, opts) {
        opts = opts || {};
        const onProgress = typeof opts.onProgress === 'function' ? opts.onProgress : () => {};

        if (typeof JSZip === 'undefined') {
            throw new Error('JSZip no está cargado. Verificá que index.html incluya jszip.min.js.');
        }

        const aexDocs = (packageDocs || []).filter(d => d && d.type === 'AEX');
        if (aexDocs.length === 0) {
            throw new Error('No hay documentos AEX en el paquete. El Tomo III solo aplica a paquetes con anexos de ejecución.');
        }

        onProgress('Inicializando ZIP...');
        const zip = new JSZip();

        // Metadata del paquete
        const firstDoc = packageDocs[0];
        const pkg = (firstDoc && firstDoc.data && firstDoc.data.package) || {};
        const pkgCode = pkg.code || 'PKG';
        const now = new Date();
        const dateStr = VS.aexCustodia ? VS.aexCustodia.fechaLocal(now) : now.toISOString().split('T')[0];

        // Manifest acumulador
        const manifest = {
            version: '1.0',
            generated: now.toISOString(),
            package: {
                code: pkgCode,
                systemName: pkg.systemName || '',
                systemVersion: pkg.systemVersion || '',
                client: pkg.client || ''
            },
            anexos: [],
            omitidas: [],                 // evidencias que NO entraron al ZIP (sin imagen utilizable), con el motivo
            indicePdf: { generado: false, motivo: '' },
            registroPdf: { generado: false, archivo: REGISTRO_PDF, motivo: '' },
            huellas: { calculadas: 0, noDisponibles: 0 },
            stats: {}
        };
        const rutasUsadas = new Set();    // rutas del ZIP ya ocupadas (minuscula: Windows no distingue mayusculas al extraer)
        const carpetasAex = new Set();
        function rutaUnica(ruta) {
            let r = ruta;
            for (let k = 2; rutasUsadas.has(r.toLowerCase()); k++) r = ruta.replace(/(\.[^./]+)?$/, '_' + k + '$1');
            rutasUsadas.add(r.toLowerCase());
            return r;
        }

        // Lista plana de evidencias (para el índice PDF)
        const allEvidencias = [];

        // ── Iterar AEX → tests → evidencias ──
        for (let aIdx = 0; aIdx < aexDocs.length; aIdx++) {
            const aex = aexDocs[aIdx];
            const aexCode = (aex.data && aex.data.document && aex.data.document.code) || aex.type;
            let aexCodeSafe = safeName(aexCode) || 'AEX';
            if (carpetasAex.has(aexCodeSafe.toLowerCase())) aexCodeSafe += '__' + (aIdx + 1);
            carpetasAex.add(aexCodeSafe.toLowerCase());

            onProgress(`Procesando anexo ${aIdx + 1}/${aexDocs.length}: ${aexCode}`);

            const aexEntry = {
                code: aexCode,
                title: (aex.data && aex.data.document && aex.data.document.titleEs) || '',
                tests: []
            };

            const reg = (aex.data && aex.data.secciones || []).find(s => s.tipo === 'aex-registro-tc');
            const tests = (reg && reg.tests) || [];

            // Codigo de cada caso: su tcId o, si no tiene, el codigo de reserva «TEST-xxxxxx» que usa el resto del sistema.
            const AC = VS.aexCustodia;
            const codigos = AC && AC.codigosDeCasos
                ? AC.codigosDeCasos(tests.map(t => ({ id: t.id || t.cid || null, tcId: t.tcId })))
                : null;
            const carpetasTc = new Set();

            for (let tIdx = 0; tIdx < tests.length; tIdx++) {
                const test = tests[tIdx];
                const tcId = String(test.tcId || '').trim()
                    || (codigos && Array.from(codigos.values())[tIdx])
                    || ('TEST-SIN-ID' + (tIdx ? '-' + (tIdx + 1) : ''));
                // Carpeta unica por caso (dos casos con el mismo codigo, o nombres que se saneen igual, no comparten carpeta).
                let tcIdSafe = safeName(tcId) || 'TEST';
                for (let k = 2; carpetasTc.has(tcIdSafe.toLowerCase()); k++) tcIdSafe = (safeName(tcId) || 'TEST') + '__' + k;
                carpetasTc.add(tcIdSafe.toLowerCase());
                const tcEntry = {
                    tcId,
                    carpeta: `evidencias/${aexCodeSafe}/${tcIdSafe}/`,
                    titulo: test.titulo || '',
                    grupo: test.grupo || '',
                    estado: (test.resultado && test.resultado.estado) || '',
                    evidencias: []
                };

                const evs = Array.isArray(test.evidencias) ? test.evidencias : [];
                for (let evIdx = 0; evIdx < evs.length; evIdx++) {
                    const ev = evs[evIdx];
                    const parsed = parseDataUrl(ev.image);
                    if (!parsed) {
                        manifest.omitidas.push({
                            anexo: aexCode,
                            tcId,
                            order: evIdx + 1,
                            descripcion: ev.descripcion || '',
                            motivo: ev.image ? 'la imagen no está en un formato reconocido (se esperaba data:image/...;base64)' : 'la evidencia no tiene imagen guardada'
                        });
                        continue;
                    }

                    const ext = extensionFor(parsed.mimeType);
                    const orderPrefix = String(evIdx + 1).padStart(2, '0');
                    const baseName = ev.originalFileName
                        ? safeName(ev.originalFileName.replace(/\.[^.]+$/, ''))
                        : safeName(ev.descripcion || ('evidencia_' + (evIdx + 1)));
                    const zipPath = rutaUnica(`evidencias/${aexCodeSafe}/${tcIdSafe}/${orderPrefix}_${baseName}.${ext}`);
                    const fileName = zipPath.slice(zipPath.lastIndexOf('/') + 1);

                    // Decodificar para obtener bytes reales (necesario para hash + size verificable)
                    const bytes = base64ToBytes(parsed.base64);
                    // La huella publicada se calcula SIEMPRE sobre los bytes que se escriben en el ZIP: es lo que se puede recomprobar.
                    // La que traia la evidencia (de lo guardado en el servidor) se conserva aparte, solo como referencia.
                    const hashRegistrado = ev.hash || ev.sha256 || null;
                    const hash = opts.generateHashes !== false ? await sha256Hex(bytes) : null;
                    if (hash) manifest.huellas.calculadas++; else manifest.huellas.noDisponibles++;

                    // Guardar en ZIP (base64 directo, JSZip lo decodifica al final)
                    // STORE: PNG/JPEG/WebP ya vienen comprimidos; deflatearlos gasta CPU sin ganar peso (los bytes y la huella no cambian).
                    zip.file(zipPath, parsed.base64, { base64: true, compression: 'STORE' });

                    const evRecord = {
                        order: evIdx + 1,
                        fileName,
                        zipPath,
                        mimeType: parsed.mimeType,
                        size: ev.size || bytes.length,
                        dimensions: ev.dimensions || null,
                        sha256: hash,
                        sha256Registrado: hashRegistrado,
                        huellaEstado: hash ? 'calculada sobre el archivo del ZIP'
                            : (opts.generateHashes === false ? 'huella no disponible: no se pidió calcularla'
                                : 'huella no disponible: este navegador no ofrece SHA-256 (crypto.subtle exige https o localhost)'),
                        descripcion: ev.descripcion || '',
                        criterioRef: ev.criterioRef || '',
                        usuario: ev.usuarioPrueba || '',
                        rol: ev.rolPrueba || '',
                        ejecutor: ev.ejecutor || '',
                        timestamp: ev.captureTimestamp || ev.timestamp || '',
                        captureTimestamp: ev.captureTimestamp || '',   // vacío = `timestamp` es la fecha de carga, no la de captura
                        camera: ev.cameraModel
                            ? ((ev.cameraMake ? ev.cameraMake + ' ' : '') + ev.cameraModel)
                            : '',
                        dictamen: ev.dictamen || '',
                        observacion: ev.observacion || ''
                    };
                    tcEntry.evidencias.push(evRecord);

                    // Acumular para el índice (incluye imagen para thumbnail)
                    allEvidencias.push(Object.assign({}, evRecord, {
                        aexCode,
                        tcId,
                        tcTitulo: test.titulo || '',
                        grupo: test.grupo || '',
                        image: ev.image
                    }));
                }

                aexEntry.tests.push(tcEntry);
            }

            manifest.anexos.push(aexEntry);
        }

        // Stats finales
        manifest.stats = {
            totalAnexos: manifest.anexos.length,
            totalTests: manifest.anexos.reduce((s, a) => s + a.tests.length, 0),
            totalEvidencias: allEvidencias.length,                                   // incluidas en el ZIP
            totalOmitidas: manifest.omitidas.length,                                 // sin imagen utilizable: NO están en el ZIP
            totalEvidenciasPaquete: allEvidencias.length + manifest.omitidas.length, // las que tiene el paquete
            totalSizeBytes: allEvidencias.reduce((s, e) => s + (e.size || 0), 0)
        };

        // Índice PDF (opcional, default ON si hay pdfMake). Se intenta ANTES de escribir manifest y LEEME para que
        // los dos digan si salió o no.
        if (opts.includeIndexPdf === false) {
            manifest.indicePdf.motivo = 'se pidió generar el paquete sin índice';
        } else if (typeof pdfMake === 'undefined') {
            manifest.indicePdf.motivo = 'pdfMake no está disponible en esta sesión';
        } else if (allEvidencias.length === 0) {
            manifest.indicePdf.motivo = 'no hay evidencias con imagen para indexar';
        } else {
            try {
                onProgress('Generando índice visual PDF...');
                const indexBlob = await buildIndicePdf(await conMiniaturas(allEvidencias), manifest, pkg.consultant);
                zip.file('INDICE_IMAGENES.pdf', indexBlob);
                manifest.indicePdf.generado = true;
            } catch (e) {
                console.warn('[tomo-iii] No se pudo generar INDICE_IMAGENES.pdf:', e);
                manifest.indicePdf.motivo = 'falló la generación: ' + ((e && e.message) || e);
            }
        }

        // Registro formal (PDF con el formato comun). Si no se puede dibujar, el ZIP igual sale y el LEEME lo dice.
        const generadoPor = quienGenera(opts);
        manifest.generadoPor = generadoPor || '';
        if (typeof pdfMake === 'undefined') {
            manifest.registroPdf.motivo = 'pdfMake no está disponible en esta sesión';
        } else if (typeof VS.renderDocument !== 'function' || !VS.renderers || !VS.renderers.TOMO_III) {
            manifest.registroPdf.motivo = 'el motor de documentos no está cargado en esta sesión';
        } else {
            try {
                onProgress('Generando el registro de evidencias (PDF)...');
                const regBlob = await VS.renderDocument(armarDocumentoRegistro(manifest, pkg, now, generadoPor), { download: false });
                if (!regBlob) throw new Error('el motor no devolvió el PDF');
                zip.file(REGISTRO_PDF, regBlob);
                manifest.registroPdf.generado = true;
            } catch (e) {
                console.warn('[tomo-iii] No se pudo generar ' + REGISTRO_PDF + ':', e);
                manifest.registroPdf.motivo = 'falló la generación: ' + ((e && e.message) || e);
            }
        }

        onProgress('Escribiendo manifest...');
        zip.file('MANIFEST.json', JSON.stringify(manifest, null, 2));

        onProgress('Escribiendo LEEME...');
        zip.file('LEEME.txt', buildLeeme(manifest));

        onProgress('Comprimiendo ZIP...');
        const blob = await zip.generateAsync({
            type: 'blob',
            compression: 'DEFLATE',
            compressionOptions: { level: 6 }
        });

        const fileName = opts.fileName || `TomoIII_${pkgCode}_${dateStr}.zip`;

        // Descargar
        if (typeof saveAs === 'function') {
            saveAs(blob, fileName);
        } else {
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = fileName;
            document.body.appendChild(a);
            a.click();
            setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 100);
        }

        // Audit log: registrar exportación del Tomo III (evidencias raw)
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('TOMO_III_EXPORT', 'package', 'tomo-iii', {
                totalAnexos: manifest.stats.totalAnexos,
                totalTests: manifest.stats.totalTests,
                totalEvidencias: manifest.stats.totalEvidencias,
                totalOmitidas: manifest.stats.totalOmitidas,
                indicePdf: manifest.indicePdf.generado,
                registroPdf: manifest.registroPdf.generado,
                sizeBytes: manifest.stats.totalSizeBytes,
                fileName
            }, 'Tomo III digital');
        }

        onProgress('Descarga iniciada.');
        return { blob, manifest, fileName };
    }

    // ====================================================================
    // LEEME.txt — tres lineas; el contenido formal esta en el PDF de registro y en MANIFEST.json
    // ====================================================================
    function buildLeeme(manifest) {
        const rp = manifest.registroPdf;
        const s = manifest.stats;
        return [
            'Tomo III · Registro de evidencias originales — paquete ' + manifest.package.code + '.',
            rp.generado
                ? 'Leer primero ' + rp.archivo + ': alcance, tabla de archivos con su SHA-256, evidencias no incluidas (' + s.totalOmitidas + ') y cómo verificar una huella.'
                : 'NO se generó ' + rp.archivo + ' (' + rp.motivo + '). El detalle de los archivos incluidos, de las evidencias no incluidas (' + s.totalOmitidas + ') y de las huellas está en MANIFEST.json.',
            'MANIFEST.json es el inventario para verificación automática (campos `sha256` y `omitidas`).'
        ].join('\n') + '\n';
    }

    // Datos del documento «Tomo III · Registro de evidencias originales» para el motor comun (VS.renderDocument).
    function armarDocumentoRegistro(manifest, pkg, now, generadoPor) {
        const iso = now.toISOString();
        const quien = generadoPor || 'No informado';
        const titulo = 'Tomo III · Registro de evidencias originales';
        return {
            type: 'TOMO_III',
            package: { code: manifest.package.code, systemName: manifest.package.systemName, systemVersion: manifest.package.systemVersion, client: manifest.package.client, consultant: pkg.consultant },
            document: { code: 'TOMO-III-' + manifest.package.code, titleEs: titulo, titleEn: 'Volume III · Original evidence record', headerTitle: titulo, issueDate: iso, status: 'Generado a pedido (no se almacena)' },
            controlCambios: [{ version: '', fecha: iso, autor: quien, descripcion: 'Generación del registro del Tomo III el ' + fechaHoraLocal(now) + ' (hora del equipo que lo generó).' }],
            matrizAprobaciones: [{ rol: 'Generó el paquete', nombre: quien, fecha: iso }],
            secciones: [{ tipo: 'tomo3-registro', manifest: manifest }]
        };
    }

    // ====================================================================
    // INDICE_IMAGENES.pdf — usa pdfMake
    //   Formato DRP: todo el estilo sale de VS.tema (portada, encabezado, pie, tablas, colores).
    // ====================================================================
    /** Copia de las evidencias con `thumb` (miniatura reducida) para el índice; sin miniaturaDeEvidencia o si falla, no se agrega y se usa la imagen completa. */
    async function conMiniaturas(evidencias) {
        if (typeof global.miniaturaDeEvidencia !== 'function') return evidencias;
        const salida = new Array(evidencias.length);
        let sig = 0;
        async function worker() {
            while (sig < evidencias.length) {
                const i = sig++;
                const ev = evidencias[i];
                let thumb = null;
                if (ev.image && !ev.image.startsWith('data:image/svg+xml')) {
                    try { thumb = await global.miniaturaDeEvidencia(ev.image); } catch (_) { thumb = null; }
                }
                salida[i] = thumb ? Object.assign({}, ev, { thumb }) : ev;
            }
        }
        await Promise.all([worker(), worker(), worker(), worker()]);
        return salida;
    }

    function buildIndicePdf(evidencias, manifest, organizacion) {
        const T = VS.tema;
        const TC = T.color;
        const TS = T.tamano;
        const org = organizacion || 'DRP Assurance';
        const anio = new Date().getFullYear();
        const codigo = 'Tomo III · ' + manifest.package.code;

        // ── Portada (centrada: logo, titulo, banda con el sistema, tabla de datos) ──
        const st = manifest.stats;
        const content = T.portadaBloques({
            logos: [global.VS_LOGO_DATAURL || null],
            organizaciones: [org],
            subtitulo: 'Sistema de Gestión de Calidad GxP',
            titulo: 'Tomo III — Índice de evidencias RAW',
            tituloEn: 'Volume III — Raw evidence index',
            sistema: manifest.package.systemName || 'Sistema sin identificar',
            sistemaSub: manifest.package.code,
            filasDatos: [
                T.filaDato('Anexos', String(st.totalAnexos)),
                T.filaDato('Tests', String(st.totalTests)),
                T.filaDato('Evidencias', String(st.totalEvidencias)),
                T.filaDato('Tamaño', fmtKB(st.totalSizeBytes)),
                T.filaDato('Generado', new Date(manifest.generated).toLocaleString('es-AR'))
            ]
        });
        // La nota va antes del salto de hoja con que termina la portada
        content.splice(content.length - 1, 0, {
            text: 'Cada entrada del índice referencia un archivo en evidencias/{AEX}/{TC}/. El hash SHA-256 permite verificar integridad criptográfica.',
            fontSize: TS.chico, italics: true, color: TC.textoSuave, alignment: 'center', margin: [30, 14, 30, 0]
        });

        // ── Detalle por AEX → TC → evidencia ──
        // Agrupar por aexCode → tcId
        const porAex = {};
        evidencias.forEach(e => {
            if (!porAex[e.aexCode]) porAex[e.aexCode] = {};
            if (!porAex[e.aexCode][e.tcId]) {
                porAex[e.aexCode][e.tcId] = { titulo: e.tcTitulo, grupo: e.grupo, evidencias: [] };
            }
            porAex[e.aexCode][e.tcId].evidencias.push(e);
        });

        Object.keys(porAex).forEach((aexCode, aIdx) => {
            // Titulo del AEX (h1 del tema, con filete)
            const titulo = T.h1(aexCode, { margenSuperior: 0 });
            if (aIdx > 0) titulo[0].pageBreak = 'before';
            content.push(...titulo);

            Object.keys(porAex[aexCode]).forEach((tcId, tIdx) => {
                const tc = porAex[aexCode][tcId];
                // Cabecera del TC: franja de fondo suave con el codigo, el titulo y el grupo
                content.push({
                    unbreakable: true,
                    table: {
                        widths: ['*'],
                        body: [[{
                            text: [
                                { text: tcId + '  ', bold: true, color: TC.primario, fontSize: TS.sub },
                                { text: tc.titulo, color: TC.texto, fontSize: TS.cuerpo },
                                tc.grupo ? { text: '  · ' + tc.grupo, italics: true, color: TC.textoSuave, fontSize: TS.tabla } : ''
                            ],
                            fillColor: TC.fondoSuave,
                            margin: [4, 3, 4, 3]
                        }]]
                    },
                    layout: T.layout('sinBorde'),
                    margin: [0, tIdx === 0 ? 0 : 6, 0, 4]
                });

                // Filas: una por evidencia (thumbnail + metadata)
                tc.evidencias.forEach(ev => {
                    content.push(buildEvidenciaRow(ev));
                });
            });
        });

        // ── Generar el PDF a Blob ──
        return new Promise((resolve, reject) => {
            try {
                const docDef = {
                    pageSize: T.pagina.tamano,
                    pageOrientation: 'portrait',
                    pageMargins: T.pagina.margenes,
                    content: content,
                    pageBreakBefore: T.pageBreakBefore,
                    // La portada no lleva encabezado ni pie ni cuenta en la numeracion
                    header: function (paginaActual) {
                        if (paginaActual === 1) return null;
                        return T.encabezadoPagina({
                            logos: [global.VS_LOGO_DATAURL || null],
                            organizacion: org.toUpperCase(),
                            titulo: 'Tomo III — Índice de evidencias RAW',
                            codigo: manifest.package.code
                        });
                    },
                    footer: function (paginaActual, total) {
                        if (paginaActual === 1) return null;
                        return T.piePagina({ anio: anio, organizacion: org, codigo: codigo, pagina: paginaActual - 1, total: total - 1 });
                    },
                    background: T.copyrightPortada('© ' + anio + ' ' + org + ' — Documento Controlado — Distribución Restringida', T.pagina.margenes),
                    info: {
                        title: `Tomo III — Índice de Evidencias — ${manifest.package.code}`,
                        author: 'DRP Assurance Validation Suite',
                        subject: `Evidencias raw del paquete ${manifest.package.code}`,
                        creator: 'DRP Assurance Validation Suite'
                    },
                    defaultStyle: { fontSize: TS.tabla, color: TC.texto, lineHeight: 1.2 }
                };
                const rb = pdfMake.createPdf(docDef).getBlob(blob => resolve(blob));
                if (rb && typeof rb.catch === 'function') rb.catch(reject);
            } catch (e) { reject(e); }
        });
    }

    /** Fila visual: thumbnail + metadata a la derecha, en una tabla del tema. */
    function buildEvidenciaRow(ev) {
        const T = VS.tema;
        const TC = T.color;
        const TS = T.tamano;
        // Determinar el thumbnail según el tipo de imagen
        let thumbCell;
        if (ev.image && ev.image.startsWith('data:image/svg+xml')) {
            const svgRaw = decodeSvgInline(ev.image);
            thumbCell = svgRaw
                ? { svg: svgRaw, fit: [70, 50], alignment: 'center' }
                : { text: '[SVG]', fontSize: TS.mini, italics: true, color: TC.textoSuave, alignment: 'center' };
        } else if (ev.image && ev.image.startsWith('data:image/')) {
            thumbCell = { image: ev.thumb || ev.image, fit: [70, 50], alignment: 'center' };
        } else {
            thumbCell = { text: '[—]', fontSize: TS.mini, italics: true, color: TC.textoSuave, alignment: 'center' };
        }

        // Metadata compacta a la derecha
        const dim = ev.dimensions ? `${ev.dimensions.width}×${ev.dimensions.height}px` : '—';
        const hashShort = ev.sha256 ? ev.sha256.substring(0, 16) + '…' : '—';
        const metaStack = [
            {
                text: [
                    { text: ev.fileName, bold: true, fontSize: TS.cuerpo, color: TC.primario },
                    { text: '   ' + fmtKB(ev.size) + '  ·  ' + dim, fontSize: TS.chico, color: TC.textoSuave }
                ],
                margin: [0, 0, 0, 2]
            },
            {
                text: ev.descripcion || '—',
                fontSize: TS.cuerpo, color: TC.texto, italics: true, margin: [0, 0, 0, 3]
            },
            {
                columns: [
                    { width: 'auto', text: 'Ref: ', fontSize: TS.chico, bold: true, color: TC.textoSuave },
                    { width: 'auto', text: ev.criterioRef || '—', fontSize: TS.chico, color: TC.texto, margin: [2, 0, 8, 0] },
                    { width: 'auto', text: 'Ejecutor: ', fontSize: TS.chico, bold: true, color: TC.textoSuave },
                    { width: 'auto', text: ev.ejecutor || ev.usuario || '—', fontSize: TS.chico, color: TC.texto, margin: [2, 0, 8, 0] },
                    { width: 'auto', text: (ev.captureTimestamp ? 'Fecha de captura: ' : 'Fecha de carga: '), fontSize: TS.chico, bold: true, color: TC.textoSuave },
                    { width: '*', text: (ev.timestamp || '—').toString().substring(0, 19), fontSize: TS.chico, color: TC.texto, margin: [2, 0, 0, 0] }
                ],
                margin: [0, 0, 0, 2]
            },
            {
                // Nota: pdfMake solo trae Roboto; para el hash usamos negrita + espaciado de letras (sin fuentes propias).
                text: [
                    { text: 'SHA-256: ', fontSize: TS.mini, bold: true, color: TC.textoSuave },
                    { text: hashShort, fontSize: TS.mini, color: TC.texto, bold: true, characterSpacing: 0.3 }
                ]
            }
        ];

        return {
            unbreakable: true,
            table: {
                widths: [80, '*'],
                body: [[
                    { stack: [thumbCell], margin: [0, 2, 0, 2], fillColor: TC.fondoSuave },
                    { stack: metaStack, margin: [0, 1, 0, 1] }
                ]]
            },
            layout: T.layout('estandar'),
            margin: [0, 0, 0, 3]
        };
    }

    function decodeSvgInline(dataUrl) {
        if (!dataUrl) return null;
        if (dataUrl.startsWith('data:image/svg+xml;base64,')) {
            try { return atob(dataUrl.substring('data:image/svg+xml;base64,'.length)); } catch (e) { return null; }
        }
        if (dataUrl.startsWith('data:image/svg+xml')) {
            const idx = dataUrl.indexOf(',');
            try { return decodeURIComponent(dataUrl.substring(idx + 1)); } catch (e) { return dataUrl.substring(idx + 1); }
        }
        return null;
    }

    // ====================================================================
    // STATS — para mostrar al usuario antes de generar
    // ====================================================================
    function stats(packageDocs) {
        const aexDocs = (packageDocs || []).filter(d => d && d.type === 'AEX');
        let tests = 0, evidencias = 0, conImagen = 0, totalSize = 0;
        aexDocs.forEach(aex => {
            const reg = (aex.data && aex.data.secciones || []).find(s => s.tipo === 'aex-registro-tc');
            const tcs = (reg && reg.tests) || [];
            tests += tcs.length;
            tcs.forEach(t => {
                (t.evidencias || []).forEach(ev => {
                    evidencias++;
                    if (parseDataUrl(ev.image)) conImagen++;
                    totalSize += (ev.size || 0);
                });
            });
        });
        return { aexCount: aexDocs.length, testCount: tests, evidenciaCount: evidencias, evidenciaConImagenCount: conImagen, sizeBytes: totalSize };
    }

    VS.tomoIII.generate = generate;
    VS.tomoIII.stats = stats;

})(window);
