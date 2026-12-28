/* ====================================================================
   VALIDATION SUITE — RENDERER LIBRO DE FIRMAS
   Documento nuevo (pedido del usuario 2026-09-20) que reemplaza al cuadro de
   firmas vacío (tabla-firmas-final) que traía cada documento individual.
   Se ve como cualquier otro protocolo del sistema (misma portada, misma
   tipografía) para que se pueda previsualizar e integrar al Libro de
   Validación sin desentonar.

   Estructura:
     1. Declaración de conformidad de firma electrónica -- lista de TODOS los
        firmantes del proyecto con la fecha en que aceptaron (una sola vez,
        de por vida) la certificación estilo 21 CFR Part 11 §11.100. Va
        primero, como conformidad legal antes de mostrar las firmas en sí.
     2. Una sección por documento firmado (revisión + aprobación, formato
        horizontal, hash completo cuando el documento ya está sellado).

   Datos: NO vienen de una skill generadora ni de un JSON cargado a mano --
   se arman en el momento a partir de GET /projects/{id}/signature-book
   (suite-revision-firmas/app/routers/book.py) y se envuelven acá con la
   forma mínima que exige validateDocumentJson (package/document/
   matrizAprobaciones/controlCambios), ver la función wrapSignatureBookAsDoc
   más abajo -- así el mismo botón de "Vista previa" puede usar el pipeline
   estándar de renderDocument() sin cambiarlo.

   Tipos de sección específicos:
     - libro-firmas-declaracion : lista de firmantes + su consentimiento
     - libro-firmas-documento   : firmas de un documento (usa
                                  shared.renderFirmasHorizontal)
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) {
        console.error('[libro-firmas.js] ValidationSuite no esta cargado');
        return;
    }

    // ====================================================================
    // SECCIÓN: DECLARACIÓN DE CONFORMIDAD DE FIRMA ELECTRÓNICA
    // ====================================================================
    function renderDeclaracionConformidad(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        // Ronda 19 (Codex, 2026-09-20): la versión anterior afirmaba que CADA firmante aceptó
        // "antes de emitir su primera firma" -- el backend solo sabe si hay una aceptación
        // vigente para esa persona, no la ordena en el tiempo contra ninguna firma puntual
        // (una firma histórica anterior a este registro podría figurar junto a una aceptación
        // posterior). El texto ahora describe lo que el sistema efectivamente sabe, sin
        // afirmar un orden temporal que no está demostrado.
        out.push({
            text: 'Cada firmante listado a continuación tiene registrada la aceptación de la siguiente '
                + 'declaración de conformidad de firma electrónica, con la fecha y el texto exacto que '
                + 'aceptó. La aceptación es única y vale de por vida -- no se repite por proyecto. Para '
                + 'firmas emitidas antes de que este registro existiera, no hay una aceptación asociada '
                + '(eso no implica necesariamente que no haya ocurrido por otro medio).',
            fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 10]
        });

        const firmantes = sec.firmantes || [];
        if (firmantes.length === 0) {
            out.push({
                text: 'Todavía no hay firmantes en este proyecto.',
                fontSize: T.tamano.tabla, italics: true, color: C.textSoft, margin: [0, 0, 0, 10]
            });
            return out;
        }

        firmantes.forEach((f, idx) => {
            const consent = f.consentimiento;
            const bg = T.cebra(idx);
            const bodyStack = [
                { text: f.nombre || '—', fontSize: T.tamano.cuerpo, bold: true, color: C.text, margin: [0, 0, 0, 2] }
            ];
            if (consent) {
                bodyStack.push({
                    text: `Aceptó la declaración (versión ${consent.version}) el ${consent.fecha}.`,
                    fontSize: T.tamano.tabla, color: T.color.ok, margin: [0, 0, 0, 3]
                });
                bodyStack.push({
                    text: consent.texto,
                    fontSize: T.tamano.chico, italics: true, color: C.textSoft, alignment: 'justify', lineHeight: 1.3
                });
            } else {
                // Antes decía "firmó antes de que existiera este registro" -- una causa que no
                // está demostrada (podría faltar por otros motivos). Se limita a describir el
                // hecho verificado: no hay fila de aceptación para esta persona.
                bodyStack.push({
                    text: 'Sin aceptación de conformidad registrada.',
                    fontSize: T.tamano.tabla, italics: true, color: T.color.aviso
                });
            }
            out.push({
                table: { widths: ['*'], body: [[{ stack: bodyStack, fillColor: bg, margin: [10, 8, 10, 8] }]] },
                layout: T.layoutRegla(C.border || T.color.lineaPie, 0.5),
                margin: [0, 0, 0, 4]
            });
        });

        return out;
    }

    // ====================================================================
    // SECCIÓN: FIRMAS DE UN DOCUMENTO
    // ====================================================================
    function renderDocumentoFirmas(sec, tb) {
        const shared = VS.shared;
        return shared && shared.renderFirmasHorizontal ? shared.renderFirmasHorizontal(sec, tb) : [];
    }

    // ====================================================================
    // WRAPPER — arma un JSON "documento" a partir de la respuesta cruda de
    // GET /projects/{id}/signature-book, para poder pasarlo tal cual a
    // renderDocument() / VS.registerRenderer('LIBRO_FIRMAS', ...).
    //
    // Equivalente a wrap_signature_book_as_document (book.py) -- HOY el único caller real
    // es el botón "Vista previa" con datos sin filtrar (`onlySealed` default false), el de
    // Python es el único que arma el capítulo del Libro de Validación compilado
    // (`only_sealed=True`). El parámetro existe acá también, simétrico al de Python, para
    // que un test de contrato (tests/test_signature_consent.py::
    // test_python_and_js_wrappers_agree_on_the_same_input) pueda darle la MISMA entrada a
    // los dos wrappers y esperar la MISMA salida -- antes de agregarlo, ese test encontró
    // que este lado siempre decía "sellado o no" sin importar el alcance real de los datos
    // (Ronda 19, segunda devolución de Codex, 2026-09-21). Nunca declarar "Sellado" acá --
    // esto es SIEMPRE una proyección generada en el momento, nunca un artefacto persistido
    // con hash propio.
    // ====================================================================
    function wrapSignatureBookAsDoc(bookData, projectMeta, onlySealed) {
        projectMeta = projectMeta || {};
        const secciones = [
            {
                tipo: 'libro-firmas-declaracion',
                titulo: 'Declaración de Conformidad de Firma Electrónica',
                firmantes: bookData.firmantes || []
            }
        ];
        (bookData.documentos || []).forEach((d) => {
            secciones.push({
                tipo: 'libro-firmas-documento',
                titulo: d.tipo,
                tipoDocumento: d.tipo,
                sellado: d.sellado,
                fechaSellado: d.fecha_sellado,
                pdfHash: d.pdf_hash,
                jsonHash: d.json_hash,
                firmasRevision: d.firmas_revision,
                firmasAprobacion: d.firmas_aprobacion
            });
        });
        // Código legible del proyecto (el que usa el gestor). Sin él, el código del documento cae al
        // id para seguir siendo único, y el «Código de Inventario» no se imprime.
        const code = projectMeta.code || '';
        const documento = {
            titleEs: 'Libro de Firmas',
            titleEn: 'Signature Book',
            code: 'LIBRO-FIRMAS-' + (code || projectMeta.projectId || ''),
            version: '',      // registro generado, no documento versionado
            status: 'Proyección generada el ' + new Date().toLocaleDateString('es-AR') + ' — ' + (
                onlySealed
                    ? 'incluye solo documentos sellados de este proyecto'
                    : 'incluye cualquier documento con al menos una firma, sellado o no'
            )
        };
        if (code && projectMeta.projectId) documento.extras = { 'ID interno del proyecto': projectMeta.projectId };
        return Object.assign({
            type: 'LIBRO_FIRMAS',
            package: {
                code: code,
                systemName: projectMeta.systemName || '',
                client: projectMeta.client || ''
            },
            document: documento,
            matrizAprobaciones: [],
            controlCambios: [],
            secciones: secciones
        }, projectMeta.marcaBlanca === true ? { _marcaBlanca: true, _marcaBlancaNombre: typeof projectMeta.marcaBlancaNombre === 'string' ? projectMeta.marcaBlancaNombre : '' } : {});
    }

    // ====================================================================
    // SECCIÓN: AVISO (alcance del capítulo o «Firmas no disponibles»)
    // ====================================================================
    function renderAviso(sec, tb) {
        const C = tb.VS_COLORS;
        const color = sec.nivel === 'no-disponible' ? T.color.aviso : C.textSoft;
        return [{
            text: sec.texto || '',
            fontSize: T.tamano.cuerpo, color: color, italics: sec.nivel !== 'no-disponible', bold: sec.nivel === 'no-disponible',
            alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 10]
        }];
    }

    // ====================================================================
    // CAPÍTULO ARMADO POR EL GESTOR con lo que informa la Suite de Firmas
    //
    // info = { consultado: bool, motivo: 'texto breve', entries: [ {doc_type, phase: 'review'|'approval', signed_at (epoch s),
    //          role_label, display_name, signature_name, username, audit_hash, json_hash} ] } (GET /api/projects/{id}/people-book).
    // ctx  = { projectId, code, systemName, client, compiladoPor, ahora (ms), tipos: [tipos de documento del libro] }
    //
    // Nunca inventa: sin consulta (Firmas caida, sin permiso, proyecto no enviado) el capítulo dice «Firmas no disponibles:
    // <motivo>»; con consulta, solo muestra las firmas informadas y dice lo que ese canal NO informa (declaración de
    // conformidad, hash del PDF sellado). Fecha y hora de cada firma, en hora de Argentina con la zona escrita.
    // ====================================================================
    function armarDocDesdeFirmas(info, ctx) {
        info = info || { consultado: false, motivo: 'sin respuesta', entries: [] };
        ctx = ctx || {};
        const bb = VS.bookBuilder;
        const nf = (prep) => bb.nombreFirmas(ctx.marcaBlanca === true, prep);
        const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
        // Un dato que Firmas no informa no se rellena con un texto: se omite (en una celda de tabla, un guion).
        const SIN = '—';
        const ahora = ctx.ahora || Date.now();
        const quien = String(ctx.compiladoPor || '').trim();
        const dia = bb.fechaArgentina(ahora / 1000);
        const diaHora = bb.fechaHoraArgentina(ahora / 1000);
        const secciones = [];
        if (!info.consultado) {
            secciones.push({
                tipo: 'libro-firmas-aviso', titulo: 'Firmas no disponibles', nivel: 'no-disponible',
                texto: 'Firmas no disponibles' + (info.motivo ? ': ' + info.motivo : '') + '. Este libro se generó sin las firmas electrónicas ' + nf('de') + '; no debe leerse como ausencia de firmas. Genere el libro de nuevo cuando ' + nf() + ' esté disponible.'
            });
        } else {
            secciones.push({
                tipo: 'libro-firmas-aviso', titulo: 'Alcance de este capítulo',
                texto: 'Firmas de revisión y de aprobación que ' + nf() + ' informa para los documentos aprobados (sellados) de este proyecto, con fecha y hora en ' + bb.ZONA_AR_TEXTO + '. Este canal no informa la declaración de conformidad de firma electrónica de cada firmante ni el hash del PDF sellado: constan en el Libro de Firmas ' + nf('de') + '.'
            });
            const orden = (bb.PHASE_ORDER || []);
            const tipos = (ctx.tipos && ctx.tipos.length ? ctx.tipos : null);
            const porTipo = {};
            (info.entries || []).forEach(e => {
                if (!e) return;
                const t = String(e.doc_type || '').toUpperCase();
                if (!t || (tipos && tipos.indexOf(t) < 0)) return;
                (porTipo[t] = porTipo[t] || []).push(e);
            });
            const firma = (e) => ({
                rol: e.role_label || SIN, nombre: e.display_name || e.username || SIN,
                firmaCursiva: e.signature_name || e.display_name || e.username || '',
                fecha: bb.fechaHoraArgentina(e.signed_at) || SIN, huella: e.audit_hash || e.json_hash || ''
            });
            const porFecha = (a, b) => (Number(a.signed_at) || 0) - (Number(b.signed_at) || 0);
            Object.keys(porTipo).sort((a, b) => (orden.indexOf(a) < 0 ? 999 : orden.indexOf(a)) - (orden.indexOf(b) < 0 ? 999 : orden.indexOf(b))).forEach(t => {
                const lista = porTipo[t];
                const rev = lista.filter(e => (e.phase || 'review') !== 'approval').sort(porFecha).map(firma);
                const apr = lista.filter(e => (e.phase || 'review') === 'approval').sort(porFecha).map(firma);
                const jh = (lista.find(e => e.json_hash) || {}).json_hash || null;
                secciones.push({
                    tipo: 'libro-firmas-documento', titulo: t, tipoDocumento: t, sellado: true,
                    fechaSellado: null, pdfHash: null, jsonHash: jh,
                    firmasRevision: rev, firmasAprobacion: apr,
                    sinRevisionTexto: cap(nf()) + ' no informó firmas de revisión de este documento.',
                    sinAprobacionTexto: cap(nf()) + ' no informó firmas de aprobación de este documento.'
                });
            });
            if (Object.keys(porTipo).length === 0) {
                secciones.push({
                    tipo: 'libro-firmas-aviso', titulo: 'Documentos firmados', 
                    texto: cap(nf()) + ' no informa documentos aprobados (sellados) en este proyecto: ninguno enviado a firmar o aprobado todavía.'
                });
            }
        }
        // El Libro de Firmas es un registro que se genera, no un documento versionado: no lleva version (ni la del paquete).
        return {
            type: 'LIBRO_FIRMAS',
            package: { code: ctx.code || ctx.projectId || '', systemName: ctx.systemName || '', client: ctx.client || '' },
            document: {
                titleEs: 'Libro de Firmas', titleEn: 'Signature Book',
                code: 'LIBRO-FIRMAS-' + (ctx.projectId || ctx.code || ''), version: '',
                status: 'Proyección generada el ' + dia + ' a partir de lo que informa ' + nf()
            },
            controlCambios: [{
                fecha: dia, autor: quien,
                descripcion: info.consultado
                    ? 'Capítulo generado el ' + diaHora + ' con las firmas informadas ' + nf('por') + '.'
                    : 'Capítulo generado el ' + diaHora + ' sin las firmas ' + nf('de') + ' (no disponibles' + (info.motivo ? ': ' + info.motivo : '') + ').'
            }],
            matrizAprobaciones: quien ? [{ rol: 'Compilación del libro', nombre: quien, fecha: dia }] : [],
            secciones: secciones
        };
    }

    // ====================================================================
    // RENDERER PRINCIPAL
    // ====================================================================
    VS.registerRenderer('LIBRO_FIRMAS', function renderLibroFirmas(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];

        const numberer = (shared && shared.createSectionNumberer) ? shared.createSectionNumberer() : (() => null);
        secciones.forEach((sec, idx) => {
            const num = numberer(sec);
            let titulo;
            if (sec.tipo === 'libro-firmas-declaracion') {
                titulo = 'Declaración de Conformidad de Firma Electrónica';
            } else if (sec.tipo === 'libro-firmas-documento') {
                titulo = `Firmas — ${sec.titulo || sec.tipoDocumento || ''}`;
            } else if (sec.tipo === 'libro-firmas-aviso') {
                titulo = sec.titulo || '';
            }
            const titleBlock = titulo ? tb.sectionTitle(num != null ? `${num}. ${titulo}` : titulo, { marginTop: idx === 0 ? 0 : 12 }) : [];

            let contentBlock = [];
            switch (sec.tipo) {
                case 'libro-firmas-declaracion': contentBlock = renderDeclaracionConformidad(sec, tb); break;
                case 'libro-firmas-documento': contentBlock = renderDocumentoFirmas(sec, tb); break;
                case 'libro-firmas-aviso': contentBlock = renderAviso(sec, tb); break;
                case 'texto': contentBlock = shared.renderTexto(sec, tb); break;
                case 'tabla': contentBlock = shared.renderTabla(sec, tb); break;
                default:
                    contentBlock = [{ text: `[Tipo de sección desconocido: ${sec.tipo}]`, color: T.color.error, margin: [0, 0, 0, 12] }];
            }

            out.push(...titleBlock, ...contentBlock);
        });

        return out;
    });

    VS.libroFirmas = { wrapSignatureBookAsDoc: wrapSignatureBookAsDoc, armarDocDesdeFirmas: armarDocDesdeFirmas };

})(window);
