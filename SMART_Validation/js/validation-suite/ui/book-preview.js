/* ====================================================================
   BOOK PREVIEW & LOADING UX
   Maneja:
     1) Modal de loading con spinner + pasos animados durante la compilación
     2) Modal de previsualización inline del libro vía iframe + blob URL

   API:
     ValidationSuite.bookLoading.show()  → muestra modal con todos los pasos pendientes
     ValidationSuite.bookLoading.step(stepId, subtext)  → marca el paso como activo
                                                          (los anteriores se marcan done)
     ValidationSuite.bookLoading.hide()  → cierra el modal

     ValidationSuite.bookPreview.openWithDocDef(docDef, fileName)  → genera blob + muestra iframe
     ValidationSuite.bookPreview.download()  → descarga el blob actual
     ValidationSuite.bookPreview.close()     → cierra el modal y libera el blob URL
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};

    // ============================================================
    // LOADING
    // ============================================================
    VS.bookLoading = VS.bookLoading || {};

    const STEPS_ORDER = ['prep', 'prelim', 'indice', 'tomo1', 'tomo2', 'pdf'];

    function getModal() { return document.getElementById('modalBookGenerating'); }
    function getStepEl(stepId) { return document.querySelector(`#bookGenSteps .book-step[data-step="${stepId}"]`); }

    VS.bookLoading.show = function () {
        const m = getModal();
        if (!m) return;
        // Reset todos los pasos
        STEPS_ORDER.forEach(s => {
            const el = getStepEl(s);
            if (el) {
                el.classList.remove('done', 'active');
                const icon = el.querySelector('.bs-icon');
                if (icon) icon.textContent = String(STEPS_ORDER.indexOf(s) + 1);
            }
        });
        const sub = document.getElementById('bookGenSubtext');
        if (sub) sub.textContent = 'Iniciando compilación...';
        m.style.display = 'flex';
    };

    VS.bookLoading.step = function (stepId, subtext) {
        const idx = STEPS_ORDER.indexOf(stepId);
        if (idx < 0) return;
        STEPS_ORDER.forEach((s, i) => {
            const el = getStepEl(s);
            if (!el) return;
            el.classList.remove('active');
            const icon = el.querySelector('.bs-icon');
            if (i < idx) {
                el.classList.add('done');
                if (icon) icon.textContent = '✓';
            } else if (i === idx) {
                el.classList.remove('done');
                el.classList.add('active');
                if (icon) icon.textContent = String(i + 1);
            } else {
                el.classList.remove('done');
                if (icon) icon.textContent = String(i + 1);
            }
        });
        if (subtext) {
            const sub = document.getElementById('bookGenSubtext');
            if (sub) sub.textContent = subtext;
        }
    };

    VS.bookLoading.markAllDone = function () {
        STEPS_ORDER.forEach((s, i) => {
            const el = getStepEl(s);
            if (!el) return;
            el.classList.remove('active');
            el.classList.add('done');
            const icon = el.querySelector('.bs-icon');
            if (icon) icon.textContent = '✓'; // checkmark unicode
        });
    };

    VS.bookLoading.hide = function () {
        const m = getModal();
        if (m) m.style.display = 'none';
    };

    /** Da el browser un tick para repintar el DOM. pdfMake bloquea el thread
     *  durante createPdf, así que entre fases lógicas hacemos `await yield()`
     *  para que el modal de loading se vea responsivo. */
    VS.bookLoading.yield = function () {
        return new Promise(r => setTimeout(r, 30));
    };

    // ============================================================
    // PREVIEW
    // ============================================================
    VS.bookPreview = VS.bookPreview || {};
    let _currentBlobUrl = null;
    let _currentBlob = null;
    let _currentFileName = 'libro-validacion.pdf';

    /** Recibe un blob ya generado y abre el preview con iframe. Más eficiente
     *  que openWithDocDef (que generaría el PDF de nuevo). */
    VS.bookPreview.attachBlob = function (blob, fileName, meta, opts) {
        opts = opts || {};
        _currentFileName = fileName || 'libro-validacion.pdf';
        if (_currentBlobUrl) {
            URL.revokeObjectURL(_currentBlobUrl);
            _currentBlobUrl = null;
        }
        _currentBlob = blob;
        _currentBlobUrl = URL.createObjectURL(blob);
        const iframe = document.getElementById('bookPreviewIframe');
        if (iframe) iframe.src = _currentBlobUrl + '#toolbar=1&navpanes=0';
        const metaEl = document.getElementById('bookPreviewMeta');
        if (metaEl) {
            metaEl.textContent = meta && meta.totalDocs
                ? `${meta.totalDocs} docs · ${(blob.size / (1024 * 1024)).toFixed(1)} MB`
                : `${(blob.size / (1024 * 1024)).toFixed(1)} MB`;
        }
        // Título dinámico según tomo
        const titleEl = document.querySelector('#modalBookPreview h3');
        if (titleEl) {
            if (opts.tomo === 1) titleEl.textContent = 'Vista Previa — Libro Tomo I (Ciclo de Validación)';
            else if (opts.tomo === 2) titleEl.textContent = 'Vista Previa — Libro Tomo II (Anexos de Ejecución)';
            else titleEl.textContent = 'Vista Previa del Libro de Validación (completo)';
        }
        const modal = document.getElementById('modalBookPreview');
        if (modal) modal.style.display = 'flex';
    };

    /** Abre el modal de preview con un docDefinition de pdfMake. */
    VS.bookPreview.openWithDocDef = function (docDef, fileName, meta) {
        if (typeof pdfMake === 'undefined') {
            alert('pdfMake no está cargado.');
            return Promise.reject(new Error('pdfMake missing'));
        }
        _currentFileName = fileName || 'libro-validacion.pdf';
        return new Promise((resolve, reject) => {
            try {
                const rb = pdfMake.createPdf(docDef).getBlob(blob => {
                    if (_currentBlobUrl) {
                        URL.revokeObjectURL(_currentBlobUrl);
                        _currentBlobUrl = null;
                    }
                    _currentBlob = blob;
                    _currentBlobUrl = URL.createObjectURL(blob);
                    const iframe = document.getElementById('bookPreviewIframe');
                    if (iframe) iframe.src = _currentBlobUrl + '#toolbar=1&navpanes=0';
                    const metaEl = document.getElementById('bookPreviewMeta');
                    if (metaEl) {
                        metaEl.textContent = meta
                            ? `${meta.totalDocs || '?'} docs · ${(blob.size / (1024*1024)).toFixed(1)} MB`
                            : `${(blob.size / (1024*1024)).toFixed(1)} MB`;
                    }
                    const modal = document.getElementById('modalBookPreview');
                    if (modal) modal.style.display = 'flex';
                    resolve(blob);
                });
                if (rb && typeof rb.catch === 'function') rb.catch(reject);
            } catch (e) {
                reject(e);
            }
        });
    };

    VS.bookPreview.download = function () {
        if (!_currentBlob) {
            alert('No hay PDF cargado para descargar.');
            return;
        }
        // Trigger descarga usando FileSaver si está disponible, sino link anchor
        if (typeof saveAs === 'function') {
            saveAs(_currentBlob, _currentFileName);
        } else {
            const a = document.createElement('a');
            a.href = _currentBlobUrl;
            a.download = _currentFileName;
            document.body.appendChild(a);
            a.click();
            setTimeout(() => a.remove(), 100);
        }
    };

    /** Adjunta el PDF actual a la carpeta del proyecto activo (IndexedDB).
     *  Queda disponible para incluirse en el ZIP regulatorio. */
    VS.bookPreview.attachToProject = async function () {
        if (!_currentBlob) { alert('No hay PDF para adjuntar.'); return; }
        if (!VS.projectFolder || typeof VS.projectFolder.attachBlob !== 'function') {
            alert('El módulo de carpeta de proyecto no está disponible.');
            return;
        }
        let active = null;
        try {
            if (VS.projects && typeof VS.projects.getActive === 'function') {
                active = await VS.projects.getActive();
            }
        } catch (e) { /* silencioso */ }

        if (!active) {
            alert('No hay proyecto activo. Abrí o creá uno desde Suite Proyectos primero.');
            return;
        }

        const btn = document.getElementById('bookAttachBtn');
        const prevLabel = btn ? btn.innerHTML : null;
        if (btn) { btn.disabled = true; btn.innerHTML = 'Adjuntando...'; }

        try {
            const pkgCode = (active.snapshot && active.snapshot.systemInfo && active.snapshot.systemInfo.codigoSistema)
                || active.id || 'PKG';
            const entry = await VS.projectFolder.attachBlob(pkgCode, _currentBlob, {
                fileName: _currentFileName,
                type: 'LIBRO-PDF',
                code: _currentFileName.replace(/\.pdf$/i, ''),
                version: new Date().toISOString().slice(0, 16).replace('T', ' '),
                attachedBy: (function () {
                    const el = document.getElementById('ejecutor') || document.getElementById('executor');
                    return (el && el.value && el.value.trim()) || 'Sin identificar';
                })(),
                note: 'Libro de Validación generado · ' + (_currentFileName || '')
            });
            if (btn) {
                btn.innerHTML = '✓ Adjuntado';
                btn.style.background = 'var(--sv-bien)';
                btn.style.color = 'var(--sv-superficie)';
                setTimeout(() => {
                    if (btn) {
                        btn.disabled = false;
                        btn.innerHTML = prevLabel || 'Adjuntar al proyecto';
                        btn.style.background = 'var(--sv-dorado)';
                        btn.style.color = 'var(--sv-marino)';
                    }
                }, 2200);
            }
            // Audit trail si está disponible
            if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
                try {
                    await global.AuditTrail.logAction(
                        'DOC_UPDATED_IN_PROJECT',
                        'LIBRO-PDF',
                        entry.id,
                        {
                            detalle: 'Libro de Validación adjuntado a carpeta del proyecto',
                            fileName: _currentFileName,
                            hash: entry.hash,
                            sizeBytes: entry.sizeBytes
                        },
                        _currentFileName
                    );
                } catch (_e) { /* audit no debe romper UX */ }
            }
        } catch (e) {
            console.error('[bookPreview.attachToProject] error:', e);
            alert('No se pudo adjuntar el PDF: ' + (e.message || e));
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = prevLabel || 'Adjuntar al proyecto';
            }
        }
    };

    VS.bookPreview.close = function () {
        const modal = document.getElementById('modalBookPreview');
        if (modal) modal.style.display = 'none';
        // Liberar blob URL
        if (_currentBlobUrl) {
            URL.revokeObjectURL(_currentBlobUrl);
            _currentBlobUrl = null;
        }
        _currentBlob = null;
        const iframe = document.getElementById('bookPreviewIframe');
        if (iframe) iframe.src = 'about:blank';
    };

    // ============================================================
    // FLOWS DE ALTO NIVEL — coordinan loading + preview
    // ============================================================

    // ── Datos VIVOS del proyecto ──
    // `tests` es un `let` de logica-modular.js (no hay window.tests): el estado de pantalla sale de estadoVivoDelProyecto(),
    // sincrona y pura (las evidencias traen hasImage aunque la imagen no este en memoria).
    function estadoVivo() {
        try { return typeof global.estadoVivoDelProyecto === 'function' ? global.estadoVivoDelProyecto() : null; } catch (e) { return null; }
    }
    const tieneImagen = (ev) => !!ev && !ev.isEmpty && !!(ev.hasImage || ev.image);

    /** Regenera el anexo de evidencias (AEX) con las evidencias ACTUALES: uno por protocolo con evidencias con imagen, con el
     *  mismo camino que "Exportar AEX" (buildAexFromGestor, que baja las imagenes que falten). Si no hay evidencias con imagen
     *  (o no se pudo armar ninguno), devuelve el paquete tal cual: queda el AEX guardado. */
    async function regenerarAexConEvidencias(pkg) {
        if (typeof global.drpBuildAexFromGestor !== 'function') return pkg;
        const vivo = estadoVivo();
        if (!vivo || !Array.isArray(vivo.tests)) return pkg;
        const protoDe = (t) => { const g = (vivo.groups || []).find(x => x.id === t.groupId); return g ? g.protocolId : null; };
        const protocolos = (vivo.protocols || []).filter(p => vivo.tests.some(t => protoDe(t) === p.id && (t.evidences || []).some(tieneImagen)));
        if (protocolos.length === 0) return pkg;

        const activoAntes = typeof global.getProtocoloActivo === 'function' ? global.getProtocoloActivo() : null;
        const nuevos = [];
        try {
            for (const p of protocolos) {
                if (typeof global.setProtocoloActivo === 'function') global.setProtocoloActivo(p.id);
                try {
                    const aexDinamico = await global.drpBuildAexFromGestor();
                    if (aexDinamico && aexDinamico.type === 'AEX') {
                        const doc = aexDinamico.document || {};
                        nuevos.push({
                            type: 'AEX',
                            code: doc.code || 'AEX',
                            version: doc.version || '',
                            title: doc.titleEs || 'Anexo de Evidencias de Ejecución',
                            data: aexDinamico,
                            fileName: 'aex-vivo.json'
                        });
                    }
                } catch (e) {
                    console.warn('[book-preview] No se pudo regenerar el AEX del protocolo ' + (p.code || p.id) + ':', e);
                }
            }
        } finally {
            if (activoAntes != null && typeof global.setProtocoloActivo === 'function') global.setProtocoloActivo(activoAntes);
        }
        if (nuevos.length === 0) return pkg;
        console.info('[book-preview] AEX regenerado con las evidencias actuales (' + nuevos.length + ' protocolo(s)).');
        // el estado vivo reemplaza al AEX guardado
        return pkg.filter(d => d.type !== 'AEX').concat(nuevos);
    }

    /** Dictamenes que el administrador confirmo por protocolo (GET /api/projects/{id}/dictamenes), para el libro:
     *  { consultado, protocolos: [{ rotulo, estado, etiqueta, por, cuando }] }. Si no se puede consultar (sin proyecto, sin red,
     *  sin permiso o servidor viejo) consultado=false: el libro dice "Dictamen no disponible", nunca un veredicto. */
    async function consultarDictamenes() {
        const noDisponible = { consultado: false, protocolos: [] };
        try {
            const pid = VS.projects && VS.projects.getActiveId && VS.projects.getActiveId();
            const almacen = global.VS && global.VS.Storage;
            if (!pid || !almacen || typeof almacen.fetchDictamenes !== 'function' || typeof global._pdfInfoProtocolos !== 'function' || typeof PDF_DICTAMENES === 'undefined') return noDisponible;
            if (typeof global.vsVaciarGuardadoPendiente === 'function') await global.vsVaciarGuardadoPendiente();
            const vivo = estadoVivo();
            if (!vivo) return noDisponible;
            const confs = await almacen.fetchDictamenes(pid);
            if (confs === null || confs === undefined) return noDisponible;
            const p = JSON.parse(JSON.stringify(vivo));
            const ses = { protocols: p.protocols || [], groups: p.groups || [], tests: p.tests || [], packageDocs: Array.isArray(p.packageDocs) ? p.packageDocs : [] };
            const infos = global._pdfInfoProtocolos(ses, ses.tests, confs);
            return {
                consultado: true,
                protocolos: infos.map(i => ({
                    rotulo: i.rotulo,
                    estado: i.estado,
                    etiqueta: i.estado === 'vigente' && i.confirmacion ? PDF_DICTAMENES[i.confirmacion.valor] || '' : '',
                    por: i.confirmacion ? (i.confirmacion.porNombre || '') : '',
                    cuando: i.confirmacion ? i.confirmacion.cuando : null
                }))
            };
        } catch (e) {
            console.warn('[book-preview] No se pudieron consultar los dictámenes:', e);
            return noDisponible;
        }
    }

    /** Firmas que informa la Suite de Firmas para el libro: el MISMO canal que ya usa el gestor para el estado "aprobado" y los
     *  firmantes de cada documento (GET /api/projects/{id}/people-book: el servidor del gestor consulta a Firmas con la llave del
     *  puente, valida cada entrada y aplica el control de acceso por proyecto; el navegador no habla con Firmas).
     *  { consultado, motivo, entries }. consultado=false (con motivo breve) si no hay proyecto, no hay sesion o permiso, el servidor
     *  no responde o Firmas no esta disponible: el libro lo dice, nunca muestra firmas inventadas ni "sin firmas". */
    async function consultarFirmas(marcaBlanca) {
        const no = (motivo) => ({ consultado: false, motivo: motivo, entries: [] });
        const bb = VS.bookBuilder;
        try {
            const pid = VS.projects && VS.projects.getActiveId && VS.projects.getActiveId();
            if (!pid) return no('no hay un proyecto activo');
            const ctl = typeof AbortController === 'function' ? new AbortController() : null;
            const tope = ctl ? setTimeout(() => ctl.abort(), 20000) : null;   // tope de espera: el libro no se cuelga por Firmas
            let r;
            try {
                r = await fetch('/api/projects/' + encodeURIComponent(pid) + '/people-book', { credentials: 'same-origin', signal: ctl ? ctl.signal : undefined });
            } finally { if (tope) clearTimeout(tope); }
            if (r.status === 401) return no('sin sesión activa');
            if (r.status === 403 || r.status === 404) return no('sin permiso sobre este proyecto');
            if (!r.ok) return no('el servidor no pudo consultar ' + bb.nombreFirmas(marcaBlanca, 'a'));
            const j = await r.json();
            if (!j || j.ok !== true) return no('respuesta no válida del servidor');
            if (j.disponible === false) return no(marcaBlanca ? 'el sistema de firmas no responde o no está configurado' : 'Omega no responde o no está configurada');
            return { consultado: true, motivo: '', entries: Array.isArray(j.entries) ? j.entries : [] };
        } catch (e) {
            return no(e && e.name === 'AbortError' ? 'la consulta ' + bb.nombreFirmas(marcaBlanca, 'a') + ' tardó demasiado' : 'no se pudo consultar ' + bb.nombreFirmas(marcaBlanca, 'a'));
        }
    }

    /** Personal del proyecto para el libro (GET /api/projects/{id}/personal, la misma fuente que ve la pantalla): { firmantes, involucrados }.
     *  Los firmantes solo entran si Firmas respondio (nunca los de una consulta vieja ni vacios como si nadie hubiera firmado); los
     *  involucrados confirmados son datos del proyecto y entran siempre. null si no se pudo consultar: el libro no imprime personal. */
    async function consultarPersonal() {
        try {
            const pid = VS.projects && VS.projects.getActiveId && VS.projects.getActiveId();
            if (!pid) return null;
            const ctl = typeof AbortController === 'function' ? new AbortController() : null;
            const tope = ctl ? setTimeout(() => ctl.abort(), 20000) : null;
            let r;
            try {
                r = await fetch('/api/projects/' + encodeURIComponent(pid) + '/personal', { credentials: 'same-origin', signal: ctl ? ctl.signal : undefined });
            } finally { if (tope) clearTimeout(tope); }
            if (!r.ok) return null;
            const j = await r.json();
            if (!j || j.ok !== true) return null;
            return {
                firmantes: j.disponible === true && Array.isArray(j.firmantes) ? j.firmantes : [],
                involucrados: Array.isArray(j.involucrados) ? j.involucrados : []
            };
        } catch (e) {
            return null;
        }
    }

    /** Helper interno: ejecuta generate() con feedback visual del loading.
     *  tomo: undefined | 1 | 2  · openInline: true → preview · download por default */
    /** Usuario de la sesion (quien compila el libro): el de la sesion activa; si no hay, se pregunta al servidor; si no, vacio. */
    async function usuarioDeLaSesion() {
        try {
            const A = global.ValidationSuite && global.ValidationSuite.auth;
            const a = A && A.getActiveSession && A.getActiveSession();
            const n = a && (a.displayName || a.username);
            if (n) return String(n);
        } catch (e) { /* sigue */ }
        try {
            const r = await fetch('/auth/session', { credentials: 'same-origin' });
            if (r.ok) { const j = await r.json(); const u = j && j.ok && (j.displayName || j.username); if (u) return String(u); }
        } catch (e) { /* sin sesion legible */ }
        return '';
    }

    // Un libro a la vez: un segundo clic mientras se arma lanzaria otra compilacion encima de la primera. Se libera siempre
    // al terminar, con o sin error.
    let _libroEnCurso = false;
    function avisarFallo(mensaje) {
        const texto = 'No se pudo generar el libro. ' + mensaje;
        if (typeof global.drpAlert === 'function') global.drpAlert(texto.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])), 'Error al generar el libro', 'error');
        else alert(texto);
    }

    async function runBookWithLoading(tomo, mode) {
        if (_libroEnCurso) return;
        _libroEnCurso = true;
        try { await _armarLibro(tomo, mode); } finally { _libroEnCurso = false; }
    }

    async function _armarLibro(tomo, mode) {
        let pkg = (global.packageDocs || []).slice(); // copia para no mutar el original
        if (!Array.isArray(pkg) || pkg.length === 0) {
            alert('No hay paquete documental cargado.');
            return;
        }
        if (!VS.bookBuilder) { alert('book-builder no disponible.'); return; }

        // Marca de partner del proyecto (opcional): se estampa en la copia de cada doc para
        // que buildCoverPage/buildPageHeader la muestren en cada capítulo del libro también.
        const _partnerBranding = typeof VS.fetchPartnerBranding === 'function'
            ? await VS.fetchPartnerBranding() : null;

        // ── Mostrar formulario de portada personalizable ANTES de compilar ──
        const coverCfg = await showBookCoverConfig();
        if (coverCfg === null) return; // usuario canceló

        VS.bookLoading.show();
        try {
            if (!global.VS_LOGO_DATAURL && typeof VS.tryAutoLoadLogo === 'function') {
                await VS.tryAutoLoadLogo();
            }

            VS.bookLoading.step('prep', 'Recolectando documentos del paquete...');
            await VS.bookLoading.yield();

            // Con evidencias actuales (aunque su imagen no este en memoria), el AEX se regenera y reemplaza al guardado.
            if (tomo !== 1) pkg = await regenerarAexConEvidencias(pkg);
            if (_partnerBranding) {
                pkg = pkg.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _partnerBranding }) }));
            }

            const stats = VS.bookBuilder.stats(pkg);
            const dictamenes = await consultarDictamenes();
            const personal = await consultarPersonal();
            // Libro de Firmas: primer capitulo del libro completo y del Tomo I, con las firmas que informa Firmas. No se arma si el
            // paquete ya trae uno (el de la Suite de Firmas) ni para el Tomo II solo.
            let firmasInformadas;
            if (tomo !== 2 && !pkg.some(d => d.type === 'LIBRO_FIRMAS') && VS.libroFirmas && typeof VS.libroFirmas.armarDocDesdeFirmas === 'function') {
                const mbLibro = VS.bookBuilder.marcaBlancaDelLibro ? VS.bookBuilder.marcaBlancaDelLibro(pkg, {}) : { activa: false };
                firmasInformadas = await consultarFirmas(mbLibro.activa);
                const d0 = (pkg.find(d => d && d.data && d.data.package) || {}).data || {};
                const pk = d0.package || {};
                const tipos = pkg.map(d => String(d.type || '').toUpperCase());
                const capitulo = VS.libroFirmas.armarDocDesdeFirmas(firmasInformadas, {
                    projectId: (VS.projects && VS.projects.getActiveId && VS.projects.getActiveId()) || '',
                    code: pk.code || '', systemName: pk.systemName || '', client: coverCfg.cliente || pk.client || '',
                    compiladoPor: await usuarioDeLaSesion(), version: coverCfg.version || pk.packageVersion || pk.version || '',
                    ahora: Date.now(), tipos: tipos, marcaBlanca: mbLibro.activa
                });
                pkg = [{ type: 'LIBRO_FIRMAS', title: 'Libro de Firmas', data: capitulo }].concat(pkg);
            }

            VS.bookLoading.step('prelim', 'Construyendo portada, prefacio, glosario y marco regulatorio...');
            await VS.bookLoading.yield();
            VS.bookLoading.step('indice', 'Calculando índice maestro y registro de firmas...');
            await VS.bookLoading.yield();

            const labelT1 = tomo === 2 ? 'Saltando Tomo I (no aplica)' : `Tomo I (${stats.totalDocsTomo1} docs del ciclo)`;
            VS.bookLoading.step('tomo1', labelT1);
            await VS.bookLoading.yield();

            const labelT2 = tomo === 1 ? 'Saltando Tomo II (no aplica)' : `Tomo II (${stats.totalDocsTomo2} anexo${stats.totalDocsTomo2 === 1 ? '' : 's'})`;
            VS.bookLoading.step('tomo2', labelT2);
            await VS.bookLoading.yield();

            VS.bookLoading.step('pdf', 'Renderizando PDF — esto puede tardar...');
            await VS.bookLoading.yield();

            const opts = {
                tomo: tomo,
                openInline: mode === 'preview',
                _stats: stats,
                dictamenes: dictamenes,
                personal: personal,
                firmasInformadas: firmasInformadas,
                // ── Datos de la portada personalizada ──
                coverCliente:     coverCfg.cliente     || '',
                coverVersion:     coverCfg.version     || '',
                coverFechaCierre: coverCfg.fechaCierre || '',
                coverResponsable: coverCfg.responsable || '',
                coverLogoDataUrl: coverCfg.logoDataUrl || null,
                compiladoPor:     await usuarioDeLaSesion(),
                // El avance de book-builder (acomodando paginas, 1ra y 2da pasada) se ve en el mismo modal
                onProgress:       (texto) => VS.bookLoading.step('pdf', texto)
            };
            await VS.bookBuilder.generate(pkg, opts);

            VS.bookLoading.markAllDone();
            await VS.bookLoading.yield();
            setTimeout(() => VS.bookLoading.hide(), 400);
        } catch (e) {
            console.error('[book-preview]', e);
            VS.bookLoading.hide();
            avisarFallo((e && e.message) ? e.message : String(e));
        }
    }

    VS.bookPreview.regenerarAexConEvidencias = regenerarAexConEvidencias;
    VS.bookPreview.consultarDictamenes = consultarDictamenes;
    VS.bookPreview.consultarFirmas = consultarFirmas;
    VS.bookPreview.consultarPersonal = consultarPersonal;

    // ── API global expuesta ──
    global.previewBookInline       = () => runBookWithLoading(undefined, 'preview');
    global.previewBookTomoI        = () => runBookWithLoading(1, 'preview');
    global.previewBookTomoII       = () => runBookWithLoading(2, 'preview');
    global.downloadBookCompleto    = () => runBookWithLoading(undefined, 'download');
    global.downloadBookTomoI       = () => runBookWithLoading(1, 'download');
    global.downloadBookTomoII      = () => runBookWithLoading(2, 'download');

    /** Descarga el Tomo III del paquete actual (ZIP con evidencias originales, manifiesto y registro). */
    global.downloadTomoIII = async function () {
        const pkg = global.packageDocs || [];
        if (!Array.isArray(pkg) || pkg.length === 0) {
            alert('No hay paquete documental cargado.');
            return;
        }
        if (!VS || !VS.tomoIII || typeof VS.tomoIII.generate !== 'function') {
            alert('Módulo Tomo III no disponible.');
            return;
        }
        const stats = VS.tomoIII.stats(pkg);
        if (stats.aexCount === 0) {
            alert('El paquete actual no tiene anexos AEX con evidencias. El Tomo III solo aplica a paquetes con ejecución registrada.');
            return;
        }

        const notify = global.showNotification || ((msg) => console.log('[tomoIII]', msg));
        const sinImagen = stats.evidenciaCount - stats.evidenciaConImagenCount;
        notify(`Generando Tomo III · ${stats.aexCount} AEX · ${stats.evidenciaConImagenCount} evidencia(s) con imagen` +
            (sinImagen > 0 ? ` (${sinImagen} sin imagen quedarán omitidas)` : '') + '...');

        try {
            const result = await VS.tomoIII.generate(pkg, {
                onProgress: (msg) => notify(msg)
            });
            const ms = result.manifest.stats;
            const falto = [];
            if (ms.totalOmitidas > 0) falto.push(`${ms.totalOmitidas} evidencia(s) omitida(s) por no tener imagen (ver MANIFEST.json)`);
            if (result.manifest.huellas.noDisponibles > 0) falto.push('huella SHA-256 no disponible en ' + result.manifest.huellas.noDisponibles + ' archivo(s)');
            notify(`Tomo III descargado: ${result.fileName} · ${ms.totalEvidencias} de ${ms.totalEvidenciasPaquete} evidencia(s) incluida(s)` +
                (falto.length ? '. Atención: ' + falto.join('; ') : ''));
        } catch (e) {
            console.error('[tomoIII]', e);
            alert('Error generando Tomo III:\n\n' + e.message);
        }
    };

    // ════════════════════════════════════════════════════════════════
    // VISIBILIDAD ADAPTATIVA DEL MENÚ "Suite Libro de Validación"
    //
    // Cuando el paquete documental está vacío, las opciones de
    // descarga (Tomos I/II/III) NO funcionan — antes mostrábamos los
    // botones igual y el usuario hacía click sin obtener resultado.
    //
    // Ahora ocultamos esos bloques y mostramos un hint ámbar
    // explicando que hay que cargar paquete. La info sigue visible
    // porque trabaja sin paquete previo.
    // ════════════════════════════════════════════════════════════════
    function updateBookMenuVisibility() {
        const hasPackage = Array.isArray(global.packageDocs) && global.packageDocs.length > 0;
        const drop = document.getElementById('dropSuiteDoc');
        if (!drop) return;
        drop.querySelectorAll('[data-requires-package]').forEach(el => {
            el.style.display = hasPackage ? '' : 'none';
        });
        drop.querySelectorAll('[data-no-package-hint]').forEach(el => {
            el.style.display = hasPackage ? 'none' : '';
        });
    }
    global.updateBookMenuVisibility = updateBookMenuVisibility;

    // Hook al abrir el dropdown: clicks sobre los triggers .tb-split-main /
    // .tb-split-arrow con data-dropdown="dropLibro". El handler de
    // toggleDropdown() en logica-modular.js corre primero (registrado en
    // DOMContentLoaded); el nuestro corre después y actualiza la visibilidad
    // ANTES de que se vea el dropdown (setTimeout 0 cede el frame y permite
    // que se procese el display:none antes del paint).
    function attachDropdownHook() {
        document.querySelectorAll('[data-dropdown="dropSuiteDoc"]').forEach(trigger => {
            trigger.addEventListener('click', () => {
                // Ejecutar inmediatamente — toggleDropdown ya añadió .active al
                // dropdown, pero el browser no repintó todavía. Actualizar acá
                // evita un flash visual de los botones que se ocultan.
                updateBookMenuVisibility();
            }, false);
        });
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            attachDropdownHook();
            updateBookMenuVisibility();
        });
    } else {
        attachDropdownHook();
        updateBookMenuVisibility();
    }

    // ════════════════════════════════════════════════════════════════
    // CONFIGURACIÓN DE PORTADA — modal con formulario previo al libro
    // ════════════════════════════════════════════════════════════════

    const COVER_CONFIG_KEY = 'libro-cover-config';

    /** Carga la config guardada en localStorage y pre-llena el formulario. */
    function loadCoverConfigIntoForm() {
        try {
            const raw = localStorage.getItem(COVER_CONFIG_KEY);
            if (!raw) return;
            const cfg = JSON.parse(raw);
            const set = (id, val) => { const el = document.getElementById(id); if (el && val) el.value = val; };
            set('bcfCliente', cfg.cliente);
            set('bcfVersion', cfg.version);
            set('bcfFecha', cfg.fechaCierre);
            set('bcfResponsable', cfg.responsable);
            // Logo: si hay dataURL guardado, restaurarlo
            if (cfg.logoDataUrl) {
                window._bcfLogoDataUrl = cfg.logoDataUrl;
                const img = document.getElementById('bcfLogoImg');
                const prev = document.getElementById('bcfLogoPreview');
                const name = document.getElementById('bcfLogoName');
                const rem  = document.getElementById('bcfLogoRemove');
                if (img) img.src = cfg.logoDataUrl;
                if (prev) prev.style.display = 'block';
                if (name) name.textContent = 'Logo cargado';
                if (rem) rem.style.display = 'inline';
            }
        } catch (e) { /* ignorar */ }
    }

    /** Quita el logo cargado del formulario. */
    global._bcfRemoveLogo = function () {
        window._bcfLogoDataUrl = null;
        const img  = document.getElementById('bcfLogoImg');
        const prev = document.getElementById('bcfLogoPreview');
        const name = document.getElementById('bcfLogoName');
        const rem  = document.getElementById('bcfLogoRemove');
        const inp  = document.getElementById('bcfLogo');
        if (img) img.src = '';
        if (prev) prev.style.display = 'none';
        if (name) name.textContent = 'Sin logo cargado';
        if (rem) rem.style.display = 'none';
        if (inp) inp.value = '';
    };

    /**
     * Muestra el modal de configuración de portada y resuelve con los datos
     * del formulario cuando el usuario confirma, o null si cancela.
     * @returns {Promise<Object|null>}
     */
    function showBookCoverConfig() {
        return new Promise(resolve => {
            const modal = document.getElementById('modalBookCoverConfig');
            if (!modal) { resolve({}); return; }

            // Pre-llenar desde localStorage
            loadCoverConfigIntoForm();

            // Mostrar
            modal.style.display = 'flex';

            // Handler logo file input
            const logoInput = document.getElementById('bcfLogo');
            function onLogoChange(e) {
                const file = e.target.files && e.target.files[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = function (ev) {
                    window._bcfLogoDataUrl = ev.target.result;
                    const img  = document.getElementById('bcfLogoImg');
                    const prev = document.getElementById('bcfLogoPreview');
                    const name = document.getElementById('bcfLogoName');
                    const rem  = document.getElementById('bcfLogoRemove');
                    if (img) img.src = ev.target.result;
                    if (prev) prev.style.display = 'block';
                    if (name) name.textContent = file.name;
                    if (rem) rem.style.display = 'inline';
                };
                reader.readAsDataURL(file);
            }
            if (logoInput) {
                logoInput.removeEventListener('change', logoInput._bcfHandler || function(){});
                logoInput._bcfHandler = onLogoChange;
                logoInput.addEventListener('change', onLogoChange);
            }

            function cleanup() {
                modal.style.display = 'none';
            }

            // Botón cancelar
            const btnCancel = document.getElementById('bcfBtnCancel');
            function onCancel() {
                cleanup();
                resolve(null);
            }
            if (btnCancel) {
                btnCancel.onclick = onCancel;
            }

            // Click fuera del modal (en el overlay)
            function onOverlayClick(e) {
                if (e.target === modal) {
                    cleanup();
                    resolve(null);
                }
            }
            modal.addEventListener('click', onOverlayClick, { once: true });

            // Botón confirmar
            const btnConfirm = document.getElementById('bcfBtnConfirm');
            function onConfirm() {
                const val = id => { const el = document.getElementById(id); return el ? el.value.trim() : ''; };
                const cfg = {
                    cliente:      val('bcfCliente'),
                    version:      val('bcfVersion'),
                    fechaCierre:  val('bcfFecha'),
                    responsable:  val('bcfResponsable'),
                    logoDataUrl:  window._bcfLogoDataUrl || null
                };
                // Persistir (sin logoDataUrl si es muy grande — lo guardamos igual, es base64)
                try {
                    localStorage.setItem(COVER_CONFIG_KEY, JSON.stringify(cfg));
                } catch(e) { /* quota */ }

                cleanup();
                resolve(cfg);
            }
            if (btnConfirm) {
                btnConfirm.onclick = onConfirm;
            }
        });
    }

    // Exponer para uso externo si se necesita
    VS.showBookCoverConfig = showBookCoverConfig;

})(window);
