/* ====================================================================
   VALIDATION SUITE — BOOK BUILDER
   Compila TODOS los docs del paquete documental en un único PDF tipo
   libro, con:

     - Tapa con identificación del paquete + decisión global.
     - Prefacio del libro (qué contiene).
     - Índice maestro navegable (TOC) con páginas.
     - Registro maestro de firmas (consolidado de todo el ciclo).
     - Cada doc del paquete uno tras otro, con TAB divider y
       contenido completo del renderer registrado.
     - Numeración GLOBAL consecutiva (Página X de Y).
     - Header dinámico con código del doc actual de cada página.
     - Single PDF descargable.

   Uso:
     VS.bookBuilder.generate(packageDocs, opts)
       → llama a pdfMake.createPdf(...) y descarga el PDF.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    VS.bookBuilder = VS.bookBuilder || {};

    // ====================================================================
    // ORDEN CANÓNICO DEL PAQUETE (fase del ciclo)
    //
    // PHASE_ORDER = Tomo I (el ciclo narrativo, sin AEX).
    // AEX_TYPES   = Tomo II (anexos de ejecución con evidencias capturadas).
    //
    // Esta separación refleja la estructura real de auditoría: el ciclo
    // cuenta la historia (HLRA→...→VSR), y los AEX son evidencia adjunta
    // que respalda lo contado.
    // ====================================================================
    const PHASE_ORDER = [
        'LIBRO_FIRMAS',
        'HLRA', 'VP', 'URS', 'FRS', 'DS',
        'RA', 'IRA', 'RRM', 'MTR',
        'PIQ', 'IIQ', 'RIQ',
        'POQ', 'IOQ', 'NCR', 'ROQ',
        'PPQ', 'IPQ', 'RPQ',
        // Validacion de planillas de calculo (evaluacion de riesgo, protocolo e informe): antes del reporte maestro de cierre.
        'EVRA', 'EVPROT', 'EVIR',
        'VSR'
    ];
    const AEX_TYPES = ['AEX'];

    const PHASE_LABELS = {
        // Va primero en PHASE_ORDER -- conformidad legal de firma electrónica antes de
        // entrar al ciclo documental (pedido del usuario 2026-09-20). Insertado por
        // get_book_package (book.py) solo cuando hay al menos una firma real en el
        // proyecto -- ver wrap_signature_book_as_document.
        'LIBRO_FIRMAS': 'Libro de Firmas',
        'HLRA': 'Análisis de Riesgo de Alto Nivel',
        'VP': 'Plan de Validación',
        'URS': 'User Requirements Specification',
        'FRS': 'Functional Requirements Specification',
        'DS': 'Design Specification',
        'RA': 'Risk Assessment Funcional',
        'IRA': 'Infrastructure Risk Assessment',
        'RRM': 'Risk Reduction Matrix',
        'MTR': 'Matriz de Trazabilidad',
        'PIQ': 'Protocolo de Calificación de Instalación',
        'IIQ': 'Informe de Calificación de Instalación',
        'RIQ': 'Reporte de Liberación IQ',
        'POQ': 'Protocolo de Calificación Operacional',
        'IOQ': 'Informe de Calificación Operacional',
        'NCR': 'Reporte de No Conformidades y CAPA',
        'ROQ': 'Reporte de Liberación OQ',
        'PPQ': 'Protocolo de Calificación de Desempeño',
        'IPQ': 'Informe de Calificación de Desempeño',
        'RPQ': 'Reporte de Liberación PQ',
        'AEX': 'Anexo de Ejecución (Evidencias)',
        'EVRA': 'Evaluación de Riesgo de Planilla de Cálculo',
        'EVPROT': 'Protocolo de Validación de Planilla de Cálculo',
        'EVIR': 'Informe de Validación de Planilla de Cálculo',
        'VSR': 'Reporte Maestro de Validación'
    };

    // ====================================================================
    // HELPERS — extracción de info de cada doc
    // ====================================================================

    const NO_INFORMADO = 'No informado';
    const NO_INFORMADA = 'No informada';

    function getDocCode(doc) {
        return (doc.data && doc.data.document && doc.data.document.code) || doc.code || doc.type;
    }
    // Version del documento tal como la declara; sin dato: ''. Quien la muestra decide como decir que falta.
    function getDocVersionReal(doc) {
        return String((doc.data && doc.data.document && doc.data.document.version) || doc.version || '').trim();
    }
    function getDocVersion(doc) {
        return getDocVersionReal(doc) || NO_INFORMADA;
    }
    function getDocTitle(doc) {
        const t = doc.data && doc.data.document;
        return (t && t.titleEs) || (t && t.headerTitle) || doc.title || doc.type;
    }

    // Fecha en dd/mm/aaaa a partir de un instante en segundos (los selladores del servidor) o de milisegundos.
    function fechaCorta(ms) {
        try { return new Date(ms).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' }); } catch (e) { return ''; }
    }
    function fechaHoraCorta(ms) {
        try {
            const d = new Date(ms);
            return fechaCorta(ms) + ' ' + d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false });
        } catch (e) { return ''; }
    }
    // Instante (ms) de una fecha que puede venir como segundos epoch, milisegundos, ISO o dd/mm/aaaa; null si no se entiende.
    function fechaAMs(v) {
        if (v == null || v === '') return null;
        if (typeof v === 'number' || /^\d{9,13}$/.test(String(v))) {
            const n = Number(v);
            if (!isFinite(n) || n <= 0) return null;
            return n < 100000000000 ? n * 1000 : n;
        }
        const t = String(v).trim();
        let mm = /^(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(t);
        if (mm) return new Date(+mm[3], +mm[2] - 1, +mm[1], 12).getTime();
        if (/^\d{4}-\d{2}-\d{2}/.test(t)) { const d = Date.parse(t.length === 10 ? t + 'T12:00:00' : t); return isNaN(d) ? null : d; }
        const tb = VS.templateBase;
        const corta = tb && tb.formatDateShort ? tb.formatDateShort(t) : '';
        mm = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(corta);
        return mm ? new Date(+mm[3], +mm[2] - 1, +mm[1], 12).getTime() : null;
    }
    // Texto de una fecha del documento, como esta escrita (no se inventa un dia que el documento no tiene): "Febrero 2026" queda asi.
    function fechaComoEscrita(v) {
        if (v == null || String(v).trim() === '') return '';
        if (typeof v === 'number') { const ms = fechaAMs(v); return ms ? fechaCorta(ms) : ''; }
        const t = String(v).trim();
        if (/^\d{4}-\d{2}-\d{2}/.test(t)) { const ms = fechaAMs(t); return ms ? fechaCorta(ms) : t; }
        return t;
    }

    // Firmas vigentes de un documento (lo que el libro puede afirmar): los firmantes SELLADOS que trae el documento
    // (_sealedSigners, de la Suite de Firmas) y los de la seccion 'firmas-horizontales' (revision y aprobacion).
    // Cada una: { rol, nombre, fase: 'revision'|'aprobacion', ms (instante o null), fechaTxt, huella, sellada }.
    function firmasDelDocumento(doc) {
        const data = (doc && doc.data) || {};
        const filas = [];
        const vistos = new Set();
        const clave = (f) => f.fase + '|' + String(f.nombre || '').trim().toLowerCase();
        const agregar = (f) => { const k = clave(f); if (!f.nombre || vistos.has(k)) return; vistos.add(k); filas.push(f); };
        (Array.isArray(data._sealedSigners) ? data._sealedSigners : []).filter(Boolean).forEach(f => {
            const ms = fechaAMs(f.signed_at);
            agregar({
                rol: f.role_label || '', nombre: f.display_name || f.username || '',
                fase: (f.phase || 'review') === 'approval' ? 'aprobacion' : 'revision',
                ms: ms, fechaTxt: ms ? fechaCorta(ms) : '', huella: f.audit_hash || f.json_hash || '', sellada: true
            });
        });
        (Array.isArray(data.secciones) ? data.secciones : []).filter(s => s && s.tipo === 'firmas-horizontales').forEach(sec => {
            const huella = sec.sellado ? (sec.pdfHash || sec.jsonHash || '') : '';
            [['revision', sec.firmasRevision], ['aprobacion', sec.firmasAprobacion]].forEach(par => {
                (Array.isArray(par[1]) ? par[1] : []).filter(Boolean).forEach(f => {
                    const ms = fechaAMs(f.fecha);
                    agregar({ rol: f.rol || '', nombre: f.nombre || '', fase: par[0], ms: ms, fechaTxt: ms ? fechaCorta(ms) : fechaComoEscrita(f.fecha), huella: huella, sellada: !!sec.sellado });
                });
            });
        });
        return filas;
    }
    // Firmas de las etapas del NCR (revision de hallazgo, causa, CAPA, cierre): siguen en sus secciones.
    const NCR_ETAPAS = ['ncr-registro-hallazgos', 'ncr-analisis-causa', 'ncr-plan-capa', 'ncr-cierre-aprobacion'];
    function firmasEtapasNcr(doc) {
        const data = (doc && doc.data) || {};
        const out = [];
        if (doc.type !== 'NCR') return out;
        NCR_ETAPAS.forEach(t => {
            const sec = (data.secciones || []).find(s => s && s.tipo === t);
            if (sec && Array.isArray(sec.firmas)) {
                sec.firmas.forEach(f => {
                    if (f && f.nombre && f.fecha) out.push({ etapa: t.replace('ncr-', ''), rol: f.rol || '', nombre: f.nombre, fechaTxt: fechaComoEscrita(f.fecha), huella: f._signatureHashRef || '' });
                });
            }
        });
        return out;
    }

    // Creacion: el primer registro del control de cambios o la fecha de emision del documento. Nunca la fecha en que el
    // documento se cargo en el navegador (no es dato del documento).
    function getDocCreationDate(doc) {
        const cc = doc.data && doc.data.controlCambios;
        if (Array.isArray(cc) && cc.length > 0 && cc[0] && cc[0].fecha) return fechaComoEscrita(cc[0].fecha) || NO_INFORMADA;
        const emision = doc.data && doc.data.document && doc.data.document.issueDate;
        return fechaComoEscrita(emision) || NO_INFORMADA;
    }
    // Aprobacion: la fecha MAS RECIENTE de las firmas selladas de aprobacion; sin ellas, "Sin aprobar".
    function getDocApprovalDate(doc) {
        const aprob = firmasDelDocumento(doc).filter(f => f.fase === 'aprobacion' && f.sellada);
        if (aprob.length === 0) return 'Sin aprobar';
        const conFecha = aprob.filter(f => f.ms);
        if (conFecha.length === 0) return aprob[aprob.length - 1].fechaTxt || NO_INFORMADA;
        const ultima = conFecha.reduce((a, b) => (b.ms > a.ms ? b : a));
        return ultima.fechaTxt || fechaCorta(ultima.ms);
    }

    // ====================================================================
    // DICTAMEN DEL LIBRO
    //
    // El libro NO decide un veredicto: muestra los dictamenes que el administrador confirmo por protocolo (los guarda el
    // servidor). `d` (opts.dictamenes) = { consultado: bool, protocolos: [{ rotulo, estado, etiqueta, por, cuando }] }, con
    // estado 'vigente' = confirmado sobre los resultados actuales y cuando = segundos epoch. Sin dato (la Suite de Firmas,
    // o el servidor no responde) = "no disponible", nunca un veredicto.
    // ====================================================================
    function resumirDictamenes(d) {
        const vacio = { estado: 'no_disponible', filas: [], pendientes: [], texto: 'Dictamen no disponible' };
        if (!d || d.consultado !== true || !Array.isArray(d.protocolos)) return vacio;
        if (d.protocolos.length === 0) return { estado: 'sin_protocolos', filas: [], pendientes: [], texto: 'Sin protocolos con pruebas en el proyecto' };
        const confirmados = d.protocolos.filter(p => p && p.estado === 'vigente' && p.etiqueta);
        const pendientes = d.protocolos.filter(p => !(p && p.estado === 'vigente' && p.etiqueta)).map(p => (p && p.rotulo) || NO_INFORMADO);
        const filas = confirmados.map(p => {
            const ms = fechaAMs(p.cuando);
            return { protocolo: p.rotulo || NO_INFORMADO, dictamen: p.etiqueta, por: p.por || NO_INFORMADO, cuando: ms ? fechaHoraCorta(ms) : NO_INFORMADA };
        });
        if (pendientes.length > 0) return { estado: 'pendiente', filas: filas, pendientes: pendientes, texto: 'Dictamen pendiente de confirmación' };
        const iguales = filas.every(f => f.dictamen === filas[0].dictamen);
        const n = filas.length;
        const texto = iguales
            ? filas[0].dictamen + ' (confirmado por el administrador en ' + (n === 1 ? 'el protocolo' : 'los ' + n + ' protocolos') + ')'
            : 'Confirmado por el administrador en los ' + n + ' protocolos (ver «Dictamen por protocolo»)';
        return { estado: 'confirmado', filas: filas, pendientes: [], texto: texto };
    }

    // Seccion "Dictamen por protocolo": tabla con lo confirmado y una nota de lo que falta o de por que no hay dictamen.
    function buildDictamenBlock(opts) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const r = resumirDictamenes(opts && opts.dictamenes);
        const out = [];
        out.push(...tb.sectionTitle('DICTAMEN POR PROTOCOLO', { marginTop: 14 }));
        if (r.filas.length > 0) {
            const med = T.tabla(4);
            const body = [[tb.vsTh('Protocolo'), tb.vsTh('Dictamen'), tb.vsTh('Confirmado por'), tb.vsTh('Cuándo')]];
            r.filas.forEach(f => {
                body.push([
                    tb.vsTd(f.protocolo, { bold: true, color: C.primary }),
                    tb.vsTd(f.dictamen, Object.assign({ bold: true }, T.estado(f.dictamen) || {})),
                    tb.vsTd(f.por),
                    tb.vsTd(f.cuando)
                ]);
            });
            out.push({
                table: { widths: tb.vsScaleWidths([130, 110, 100, 70], med.padTotal), body: body, dontBreakRows: true, headerRows: 1 },
                layout: T.layout(med.layout),
                margin: [0, 0, 0, 6]
            });
        }
        const nota = r.estado === 'pendiente'
            ? 'Dictamen pendiente de confirmación por el administrador en: ' + r.pendientes.join(', ') + '.'
            : r.estado === 'no_disponible'
                ? 'Dictamen no disponible: este libro se compiló sin consultar los dictámenes que el administrador confirma por protocolo.'
                : r.estado === 'sin_protocolos'
                    ? 'El proyecto no tiene protocolos con pruebas: no hay dictamen para mostrar.'
                    : 'Cada dictamen lo confirmó el administrador sobre los resultados actuales de las pruebas; el libro no agrega un veredicto propio.';
        out.push({ text: nota, fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'justify', margin: [0, 0, 0, 8] });
        return out;
    }

    // Fecha LOCAL aaaa-mm-dd (toISOString da la de hora universal: de noche en Argentina ya es "manana"). No depende de aex-custodia,
    // que la Suite de Firmas no carga.
    function fechaLocalISO(d) {
        const p2 = (n) => String(n).padStart(2, '0');
        return d.getFullYear() + '-' + p2(d.getMonth() + 1) + '-' + p2(d.getDate());
    }

    function sortPackageDocs(packageDocs) {
        // Devuelve { tomo1, tomo2 }. tomo1 = docs del ciclo en orden canónico,
        // tomo2 = AEX en orden de aparición (sin sort específico, suelen ser 1-2).
        const filtered = (packageDocs || []).filter(d => d.type !== 'PEOPLE');
        const tomo1 = filtered
            .filter(d => PHASE_ORDER.indexOf(d.type) >= 0)
            .sort((a, b) => PHASE_ORDER.indexOf(a.type) - PHASE_ORDER.indexOf(b.type));
        const tomo2 = filtered
            .filter(d => AEX_TYPES.indexOf(d.type) >= 0);
        // Docs de tipo no reconocido (rare): los anexamos a tomo1 al final
        const otros = filtered.filter(d =>
            PHASE_ORDER.indexOf(d.type) < 0 && AEX_TYPES.indexOf(d.type) < 0
        );
        otros.forEach(d => tomo1.push(d));
        return { tomo1, tomo2 };
    }

    // Titulo de una seccion preliminar con un id: pdfMake solo avisa la pagina (pageBreakBefore) de los nodos con id
    // que estan al nivel superior del contenido, asi que se devuelve una lista para expandir (...) en el contenido.
    function tituloPreliminar(texto, id) {
        const t = VS.templateBase.sectionTitle(texto);
        const arr = Array.isArray(t) ? t : [t];
        if (arr[0]) arr[0].id = id;
        return arr;
    }

    // ====================================================================
    // PORTADA DEL LIBRO
    //
    // Soporta dos variantes controladas por opts.coverDesign:
    //
    //   'franja' (default) — Fondo azul DRP sólido tipo carátula de libro.
    //     El fondo azul se inyecta vía la función `background` del docDefinition
    //     (que detecta currentPage === 1 y pinta toda la página). Aquí solo
    //     generamos el CONTENT (textos en blanco encima del azul).
    //
    //   'formal' — Fondo blanco con franja azul superior.
    //     Página 1 NO se pinta de azul (se excluye de bluePages). El contenido
    //     genera su propia tabla de encabezado azul y el resto del cuerpo en
    //     fondo blanco con texto oscuro.
    //
    // Campos personalizables via opts (todos opcionales):
    //   coverCliente, coverVersion, coverFechaCierre, coverResponsable,
    //   coverLogoDataUrl, coverDesign
    // ====================================================================
    function buildBookCover(packageDocs, opts) {
        const firstDoc = packageDocs[0];
        const pkg = (firstDoc && firstDoc.data && firstDoc.data.package) || {};
        const dictamenTexto = resumirDictamenes(opts.dictamenes).texto;
        const fechaCompilacion = new Date().toLocaleDateString('es-AR');

        // Extraer personas del paquete si hay un PEOPLE doc
        const peopleEntry = (packageDocs || []).find(d => d.type === 'PEOPLE');
        const personas = (peopleEntry && peopleEntry.data && peopleEntry.data.personas) || [];

        // Version del paquete: la que se cargo en la portada o la del paquete; sin dato, "No informada" (no se inventa una)
        const libroVersion = opts.coverVersion || opts.libroVersion || pkg.packageVersion || pkg.version || NO_INFORMADA;

        // Campos personalizados
        const coverCliente      = opts.coverCliente     || pkg.client || '';
        const coverFechaCierre  = opts.coverFechaCierre || '';
        const coverResponsable  = opts.coverResponsable || '';
        const coverLogoDataUrl  = opts.coverLogoDataUrl || null;
        const coverDesign       = opts.coverDesign      || 'franja';

        // Fecha de cierre formateada
        let fechaCierreLabel = '';
        if (coverFechaCierre) {
            try {
                const d = new Date(coverFechaCierre + 'T00:00:00');
                fechaCierreLabel = d.toLocaleDateString('es-AR');
            } catch (e) {
                fechaCierreLabel = coverFechaCierre;
            }
        }

        // ── Colores según diseño ──
        const isDark = coverDesign !== 'formal'; // 'franja' = fondo azul oscuro
        const txtPrimary  = isDark ? T.color.blanco : T.color.primario;
        const txtSecond   = isDark ? T.color.sobrePrimarioSuave : T.color.textoTenue;
        const txtSoft     = isDark ? T.color.sobrePrimario : T.color.textoTenue;
        const lineColor   = isDark ? T.color.blanco : T.color.primario;
        const labelColor  = isDark ? T.color.sobrePrimarioSuave : T.color.textoTenue;

        const content = [];

        if (coverDesign === 'formal') {
            // ════════════════════════════════════════════════════════════
            // DISEÑO FORMAL — franja azul superior, resto blanco
            // ════════════════════════════════════════════════════════════

            // Franja de header azul con logo (si hay) + brand
            const headerCols = [];
            if (coverLogoDataUrl) {
                headerCols.push({ image: coverLogoDataUrl, fit: [70, 50], margin: [0, 10, 14, 10], alignment: 'left' });
            }
            headerCols.push({
                width: '*',
                stack: [
                    { text: 'DRP ASSURANCE', fontSize: T.tamano.kpi, bold: true, color: T.color.blanco, characterSpacing: 3 },
                    { text: 'Validation Suite', fontSize: T.tamano.cuerpo, italics: true, color: T.color.sobrePrimarioSuave, characterSpacing: 1, margin: [0, 2, 0, 0] }
                ],
                alignment: coverLogoDataUrl ? 'left' : 'center',
                margin: [0, 12, 0, 12]
            });

            content.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        columns: headerCols,
                        fillColor: T.color.primario,
                        margin: [18, 0, 18, 0]
                    }]]
                },
                layout: 'noBorders',
                margin: [0, 0, 0, 0]
            });

            // Línea acento
            content.push({
                canvas: [{ type: 'rect', x: 0, y: 0, w: T.pagina.anchoUtil, h: 4, color: T.color.secundario }],
                margin: [0, 0, 0, 36]
            });

            // Título
            content.push({
                text: 'LIBRO DE VALIDACIÓN',
                fontSize: T.tamano.portada, bold: true, color: T.color.primario, alignment: 'center',
                characterSpacing: 4, margin: [0, 0, 0, 6]
            });
            content.push({
                canvas: [{ type: 'line', x1: 80, y1: 0, x2: 375, y2: 0, lineWidth: 1.5, lineColor: T.color.primario }],
                margin: [0, 0, 0, 20]
            });

            // Sistema
            content.push({
                text: pkg.systemName || 'Sistema no informado',
                fontSize: T.tamano.portada, bold: true, color: T.color.primario, alignment: 'center',
                margin: [0, 0, 0, 6]
            });
            if (pkg.systemSubtitle) {
                content.push({
                    text: pkg.systemSubtitle,
                    fontSize: T.tamano.sub, italics: true, color: T.color.textoTenue, alignment: 'center',
                    margin: [0, 0, 0, 4]
                });
            }
            content.push({
                text: (pkg.systemVersion ? 'versión ' + pkg.systemVersion : 'versión no informada'),
                fontSize: T.tamano.sub, color: T.color.textoTenue, alignment: 'center',
                margin: [0, 4, 0, 28]
            });

            // Caja de metadatos
            const metaRows = [];
            metaRows.push([
                { text: 'Código del paquete', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                { text: pkg.code || NO_INFORMADO, fontSize: T.tamano.sub, bold: true, color: T.color.primario, margin: [0, 5, 0, 5] }
            ]);
            if (coverCliente) {
                metaRows.push([
                    { text: 'Cliente', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                    { text: coverCliente, fontSize: T.tamano.sub, color: T.color.primario, margin: [0, 5, 0, 5] }
                ]);
            }
            if (coverResponsable) {
                metaRows.push([
                    { text: 'Responsable', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                    { text: coverResponsable, fontSize: T.tamano.sub, color: T.color.primario, margin: [0, 5, 0, 5] }
                ]);
            }
            metaRows.push([
                { text: 'Documentos compilados', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                { text: String(packageDocs.filter(d => d.type !== 'PEOPLE').length), fontSize: T.tamano.sub, bold: true, color: T.color.primario, margin: [0, 5, 0, 5] }
            ]);
            if (opts.periodoCiclo) {
                metaRows.push([
                    { text: 'Período del ciclo', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                    { text: opts.periodoCiclo, fontSize: T.tamano.sub, color: T.color.primario, margin: [0, 5, 0, 5] }
                ]);
            }
            if (fechaCierreLabel) {
                metaRows.push([
                    { text: 'Fecha de cierre', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                    { text: fechaCierreLabel, fontSize: T.tamano.sub, color: T.color.primario, margin: [0, 5, 0, 5] }
                ]);
            }
            metaRows.push([
                { text: 'Dictamen', fontSize: T.tamano.tabla, color: T.color.textoTenue, alignment: 'right', margin: [0, 5, 10, 5], bold: true },
                { text: dictamenTexto, fontSize: T.tamano.tabla, color: T.color.primario, margin: [0, 5, 0, 5] }
            ]);
            content.push({
                table: { widths: [130, '*'], body: metaRows },
                layout: T.layoutReglaMarco(T.color.separador, 1, 0.5),
                margin: [50, 0, 50, 20]
            });

            // Personal involucrado (opcional)
            if (personas.length > 0) {
                content.push({
                    text: 'Personal involucrado',
                    fontSize: T.tamano.cuerpo, bold: true, color: T.color.primario, margin: [50, 8, 50, 6]
                });
                const personasBody = personas.map(p => [
                    { text: p.iniciales || '', fontSize: T.tamano.tabla, bold: true, color: T.color.primario, alignment: 'center', margin: [0, 3, 0, 3] },
                    { text: p.nombre || '', fontSize: T.tamano.tabla, color: T.color.texto, margin: [0, 3, 0, 3] },
                    { text: p.rol || '', fontSize: T.tamano.tabla, italics: true, color: T.color.textoTenue, margin: [0, 3, 0, 3] }
                ]);
                content.push({
                    table: { widths: [35, 145, '*'], body: personasBody },
                    layout: 'noBorders',
                    margin: [50, 0, 50, 16]
                });
            }

            // Pie: fecha compilación + versión
            content.push({ canvas: [{ type: 'line', x1: 50, y1: 0, x2: 405, y2: 0, lineWidth: 0.8, lineColor: T.color.sobrePrimario }], margin: [0, 16, 0, 12] });
            content.push({
                columns: [
                    { width: '*', stack: [
                        { text: 'FECHA DE COMPILACIÓN', fontSize: T.tamano.chico, color: T.color.lineaPie, characterSpacing: 1, alignment: 'center' },
                        { text: fechaCompilacion, fontSize: T.tamano.sub, bold: true, color: T.color.primario, alignment: 'center', margin: [0, 3, 0, 0] }
                    ]},
                    { width: '*', stack: [
                        { text: 'VERSIÓN DEL PAQUETE', fontSize: T.tamano.chico, color: T.color.lineaPie, characterSpacing: 1, alignment: 'center' },
                        { text: libroVersion, fontSize: T.tamano.sub, bold: true, color: T.color.primario, alignment: 'center', margin: [0, 3, 0, 0] }
                    ]}
                ]
            });

        } else {
            // ════════════════════════════════════════════════════════════
            // DISEÑO FRANJA — fondo azul DRP sólido (diseño original)
            // ════════════════════════════════════════════════════════════

            // === BLOQUE 0 — Logo del cliente (si hay) ===
            if (coverLogoDataUrl) {
                content.push({
                    image: coverLogoDataUrl,
                    fit: [90, 56],
                    alignment: 'center',
                    margin: [0, 20, 0, 0]
                });
            } else {
                content.push({ text: '', margin: [0, 30, 0, 0] });
            }

            // === BLOQUE 1 — Brand superior ===
            content.push({
                text: 'DRP ASSURANCE',
                fontSize: T.tamano.kpi, bold: true, color: T.color.blanco, alignment: 'center',
                characterSpacing: 4,
                margin: [0, coverLogoDataUrl ? 8 : 0, 0, 4]
            });
            content.push({
                text: 'Validation Suite',
                fontSize: T.tamano.cuerpo, italics: true, color: T.color.sobrePrimarioSuave, alignment: 'center',
                characterSpacing: 2,
                margin: [0, 0, 0, 30]
            });

            // Línea divisoria fina blanca
            content.push({
                canvas: [{ type: 'line', x1: 100, y1: 0, x2: 355, y2: 0, lineWidth: 0.5, lineColor: T.color.blanco }],
                margin: [0, 0, 0, 40]
            });

            // === BLOQUE 2 — Título del libro ===
            content.push({
                text: 'LIBRO DE',
                fontSize: T.tamano.portada, bold: true, color: T.color.blanco, alignment: 'center',
                characterSpacing: 6,
                margin: [0, 0, 0, 0]
            });
            content.push({
                text: 'VALIDACIÓN',
                fontSize: T.tamano.libroTitulo, bold: true, color: T.color.blanco, alignment: 'center',
                characterSpacing: 6,
                margin: [0, 4, 0, 30]
            });

            // === BLOQUE 3 — Sistema (corazón de la portada) ===
            content.push({
                text: pkg.systemName || 'Sistema no informado',
                fontSize: T.tamano.libroSubtitulo, bold: true, color: T.color.blanco, alignment: 'center',
                margin: [0, 0, 0, 8]
            });
            if (pkg.systemSubtitle) {
                content.push({
                    text: pkg.systemSubtitle,
                    fontSize: T.tamano.sub, italics: true, color: T.color.sobrePrimario, alignment: 'center',
                    margin: [0, 0, 0, 4]
                });
            }
            content.push({
                text: (pkg.systemVersion ? 'versión ' + pkg.systemVersion : 'versión no informada'),
                fontSize: T.tamano.h1, color: T.color.sobrePrimarioSuave, alignment: 'center',
                margin: [0, 4, 0, 30]
            });

            // === BLOQUE 4 — Caja de identificación ===
            const idRows = [
                [
                    { text: 'Código del paquete', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: pkg.code || NO_INFORMADO, fontSize: T.tamano.sub, bold: true, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ],
                [
                    { text: 'Cliente', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: coverCliente || NO_INFORMADO, fontSize: T.tamano.sub, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ],
                [
                    { text: 'Documentos compilados', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: String(packageDocs.filter(d => d.type !== 'PEOPLE').length), fontSize: T.tamano.sub, bold: true, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ],
                [
                    { text: 'Dictamen', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: dictamenTexto, fontSize: T.tamano.tabla, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ]
            ];
            if (opts.periodoCiclo) {
                idRows.splice(3, 0, [
                    { text: 'Período del ciclo', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: opts.periodoCiclo, fontSize: T.tamano.sub, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ]);
            }
            if (coverResponsable) {
                idRows.push([
                    { text: 'Responsable', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: coverResponsable, fontSize: T.tamano.sub, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ]);
            }
            if (fechaCierreLabel) {
                idRows.push([
                    { text: 'Fecha de cierre', fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'right', margin: [0, 4, 8, 4] },
                    { text: fechaCierreLabel, fontSize: T.tamano.sub, color: T.color.blanco, margin: [0, 4, 0, 4] }
                ]);
            }
            content.push({
                table: { widths: [125, '*'], body: idRows },
                layout: 'noBorders',
                margin: [60, 0, 60, 20]
            });

            // === BLOQUE 5 — Personal DRP involucrado ===
            if (personas.length > 0) {
                content.push({
                    text: '— PERSONAL INVOLUCRADO —',
                    fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'center', characterSpacing: 2,
                    margin: [0, 10, 0, 8]
                });
                const personasBody = personas.map(p => [
                    { text: p.iniciales || '', fontSize: T.tamano.cuerpo, bold: true, color: T.color.blanco, alignment: 'center', margin: [0, 3, 0, 3] },
                    { text: p.nombre || '', fontSize: T.tamano.cuerpo, color: T.color.blanco, margin: [0, 3, 0, 3] },
                    { text: p.rol || '', fontSize: T.tamano.tabla, italics: true, color: T.color.sobrePrimario, margin: [0, 3, 0, 3] }
                ]);
                content.push({
                    table: { widths: [35, 145, '*'], body: personasBody },
                    layout: 'noBorders',
                    margin: [60, 0, 60, 16]
                });
            }

            // === BLOQUE 6 — Pie: fecha + versión del libro ===
            content.push({
                canvas: [{ type: 'line', x1: 100, y1: 0, x2: 355, y2: 0, lineWidth: 0.5, lineColor: T.color.blanco }],
                margin: [0, 14, 0, 14]
            });
            const footerCols = [
                { width: '*', text: 'FECHA DE COMPILACIÓN', fontSize: T.tamano.chico, color: T.color.sobrePrimarioSuave, alignment: 'center', characterSpacing: 1, margin: [0, 0, 0, 2] },
                { width: '*', text: 'VERSIÓN DEL PAQUETE', fontSize: T.tamano.chico, color: T.color.sobrePrimarioSuave, alignment: 'center', characterSpacing: 1, margin: [0, 0, 0, 2] }
            ];
            const footerVals = [
                { width: '*', text: fechaCompilacion, fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center' },
                { width: '*', text: libroVersion, fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center' }
            ];
            if (fechaCierreLabel) {
                footerCols.push({ width: '*', text: 'FECHA DE CIERRE', fontSize: T.tamano.chico, color: T.color.sobrePrimarioSuave, alignment: 'center', characterSpacing: 1, margin: [0, 0, 0, 2] });
                footerVals.push({ width: '*', text: fechaCierreLabel, fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center' });
            }
            content.push({ columns: footerCols });
            content.push({ columns: footerVals, margin: [0, 0, 0, 0] });
        }

        content.push({ text: '', pageBreak: 'after' });
        return content;
    }

    // ====================================================================
    // GLOSARIO — términos GxP usados en el ciclo
    // ====================================================================
    function buildGlosario() {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];
        out.push(...tituloPreliminar('GLOSARIO DE TÉRMINOS', 'book-pre-glosario'));
        out.push({
            text: 'Glosario de términos técnicos y siglas utilizadas en el ciclo de validación documentado en este libro. Las definiciones siguen las convenciones de GAMP 5 (Second Edition 2022) y los marcos regulatorios complementarios.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'justify', lineHeight: 1.35,
            margin: [0, 0, 0, 12]
        });

        const terminos = [
            ['AEX', 'Anexo de Ejecución — evidencias capturadas durante la ejecución de un protocolo (capturas, fecha y hora, resultado de cada caso).'],
            ['CAPA', 'Corrective and Preventive Action — acción correctiva (resuelve el problema observado) y preventiva (evita que se repita).'],
            ['Categoría GAMP', 'Clasificación del software según GAMP 5 (Cat. 1 infraestructura, 3 estándar configurable, 4 configurable, 5 custom). Define el rigor de validación aplicable.'],
            ['CSA', 'Computer Software Assurance — enfoque FDA 2022 que sustituye CSV. Aplica rigor de validación proporcional al riesgo del software.'],
            ['DS', 'Design Specification — documento técnico que describe cómo se diseña el sistema para cumplir la FRS.'],
            ['EVRA / EVPROT / EVIR', 'Validación de planillas de cálculo: Evaluación de Riesgo, Protocolo de Validación e Informe de Validación de la planilla.'],
            ['FRS', 'Functional Requirements Specification — documento que detalla las funciones específicas que el sistema debe ejecutar para cumplir la URS.'],
            ['GAMP 5', 'Good Automated Manufacturing Practice (Second Edition 2022). Marco de referencia para validación de sistemas computarizados GxP.'],
            ['GxP', 'Conjunto de "Buenas Prácticas" regulatorias (GMP, GLP, GCP, etc.) aplicables al sector farmacéutico.'],
            ['HLRA', 'High Level Risk Assessment — análisis de riesgo inicial que define el alcance y rigor del ciclo de validación.'],
            ['IIQ', 'Informe de Calificación de Instalación — reporte de ejecución del PIQ.'],
            ['IOQ', 'Informe de Calificación Operacional — reporte de ejecución del POQ.'],
            ['IPQ', 'Informe de Calificación de Desempeño — reporte de ejecución del PPQ.'],
            ['IRA', 'Infrastructure Risk Assessment — análisis de riesgo de la infraestructura sobre la que corre el sistema.'],
            ['MTR', 'Matriz de Trazabilidad — vínculos URS ↔ RA ↔ TC ↔ Resultado a lo largo del ciclo.'],
            ['NC', 'No Conformidad — desviación identificada durante la ejecución que requiere análisis y CAPA.'],
            ['NCR', 'Non-Conformance Report — documento que consolida NCs identificadas, análisis de causa raíz y plan CAPA.'],
            ['PIQ / POQ / PPQ', 'Protocolos de Calificación de Instalación / Operacional / Desempeño. Definen los TCs a ejecutar en cada fase.'],
            ['PQ', 'Performance Qualification — fase final del ciclo. Verifica que el sistema opera en producción según lo esperado.'],
            ['RA', 'Risk Assessment funcional — análisis de riesgo de cada función del sistema. Origina los TCs críticos.'],
            ['RIQ / ROQ / RPQ', 'Reportes de Liberación de cada fase (IQ/OQ/PQ). Documento ejecutivo de cierre que un sponsor firma para autorizar el avance.'],
            ['RRM', 'Risk Reduction Matrix — matriz de mitigaciones aplicadas a los riesgos identificados en RA.'],
            ['TC', 'Test Case — caso de prueba con procedimiento, criterio de aceptación y resultado esperado.'],
            ['URS', 'User Requirements Specification — documento que describe los requerimientos del usuario al sistema.'],
            ['Validación', 'Demostración documentada de que el sistema cumple sus requerimientos especificados de forma consistente.'],
            ['VP', 'Validation Plan — plan que describe el alcance, metodología y entregables del ciclo de validación.'],
            ['VSR', 'Validation Summary Report — reporte maestro que consolida el ciclo completo en un solo documento.']
        ];

        const body = [
            [tb.vsTh('Término / Sigla'), tb.vsTh('Definición')]
        ];
        terminos.forEach((t, i) => {
            const bg = T.cebra(i);
            body.push([
                tb.vsTd(t[0], { fillColor: bg, bold: true, color: C.primary, fontSize: T.tamano.cuerpo }),
                tb.vsTd(t[1], { fillColor: bg, fontSize: T.tamano.tabla, lineHeight: 1.3 })
            ]);
        });

        out.push({
            // widths 100 + 305 = 405 (cabe holgado en 455 utiles)
            table: { widths: tb.vsScaleWidths([100, 305]), body, headerRows: 1 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // MARCO REGULATORIO APLICADO
    // ====================================================================
    function buildMarcoRegulatorio(packageDocs) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const firstDoc = packageDocs[0];
        const gampCat = (firstDoc && firstDoc.data && firstDoc.data.document && firstDoc.data.document.gampCategory) || 'Categoría GAMP no informada';
        const out = [];

        out.push(...tituloPreliminar('MARCO REGULATORIO APLICADO', 'book-pre-marco'));

        out.push({
            text: 'El ciclo de validación documentado en este libro se rige por los marcos normativos vigentes en industria farmacéutica regulada. La aplicación es proporcional al riesgo y categoría del sistema, conforme al principio de Computer Software Assurance (FDA CSA 2022).',
            fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4,
            margin: [0, 0, 0, 12]
        });

        // Categorización del sistema
        out.push({
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: 'CATEGORIZACIÓN DEL SISTEMA', fontSize: T.tamano.tabla, bold: true, color: T.color.blanco, characterSpacing: 1, alignment: 'center', margin: [0, 0, 0, 4] },
                        { text: gampCat, fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center' }
                    ],
                    fillColor: C.primary,
                    margin: [14, 10, 14, 10]
                }]]
            },
            layout: 'noBorders',
            margin: [0, 0, 0, 14]
        });

        // Marcos normativos en tabla
        const marcos = [
            {
                code: 'GAMP 5 (Second Edition, 2022)',
                full: 'Good Automated Manufacturing Practice',
                desc: 'Estándar internacional ISPE para validación de sistemas computarizados GxP. Define las categorías, el ciclo en V (URS → DS → Calificación) y el enfoque proporcional al riesgo. Aplicable a las 4 categorías de software (1, 3, 4, 5).'
            },
            {
                code: 'FDA CSA (2022)',
                full: 'Computer Software Assurance for Production and Quality System Software',
                desc: 'Guidance de FDA que reemplaza el enfoque tradicional CSV por una metodología basada en pensamiento crítico (Critical Thinking) y proporcionalidad al riesgo. Habilita test cases reducidos para funciones de bajo impacto.'
            },
            {
                code: 'EU Annex 11 (2011)',
                full: 'Computerised Systems',
                desc: 'Anexo del EU GMP Guide que aplica a sistemas computarizados utilizados en producción farmacéutica europea. Establece principios de validación, auditoría y firma electrónica.'
            },
            {
                code: '21 CFR Part 11',
                full: 'Electronic Records / Electronic Signatures',
                desc: 'Regulación FDA que define los requisitos para registros y firmas electrónicas en industria farmacéutica. Aplica autenticación por PIN, audit trail, no-repudio y trazabilidad criptográfica.'
            },
            {
                code: 'ANMAT 4159/2023',
                full: 'Buenas Prácticas de Validación de Sistemas Computarizados (Argentina)',
                desc: 'Regulación nacional argentina equivalente a EU Annex 11 + 21 CFR Part 11. Aplicable a sistemas computarizados de uso GMP en Argentina.'
            },
            {
                code: 'ICH Q9',
                full: 'Quality Risk Management',
                desc: 'Guía ICH armonizada sobre gestión de riesgos en industria farmacéutica. Aplicada al análisis de causa raíz y CAPA del NCR.'
            }
        ];

        const body = [
            [tb.vsTh('Norma / Guía'), tb.vsTh('Título completo'), tb.vsTh('Aplicación en este ciclo')]
        ];
        marcos.forEach((m, i) => {
            const bg = T.cebra(i);
            body.push([
                tb.vsTd(m.code, { fillColor: bg, bold: true, color: C.primary, fontSize: T.tamano.tabla }),
                tb.vsTd(m.full, { fillColor: bg, italics: true, fontSize: T.tamano.tabla, lineHeight: 1.3 }),
                tb.vsTd(m.desc, { fillColor: bg, fontSize: T.tamano.tabla, lineHeight: 1.3 })
            ]);
        });

        out.push({
            // widths: 110 + 110 + 185 = 405 (cabe holgado)
            table: { widths: tb.vsScaleWidths([110, 110, 185]), body, headerRows: 1 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        // Principio de proporcionalidad
        out.push({
            text: 'Principio de proporcionalidad',
            fontSize: T.tamano.sub, bold: true, color: C.primary,
            margin: [0, 4, 0, 6]
        });
        out.push({
            text: 'El rigor de validación aplicado a cada componente del sistema es proporcional al riesgo regulatorio que ese componente supone. Los TCs críticos derivados del Risk Assessment (RA) son ejecutados con evidencia formal; los componentes de bajo riesgo se cubren con verificaciones más livianas conforme al pensamiento crítico CSA. Esta aproximación está reflejada en cada documento del paquete documental incluido en este libro.',
            fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4,
            margin: [0, 0, 0, 8]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // PREFACIO
    // ====================================================================
    // El prefacio dice lo que contiene ESTE PDF: libro completo (Tomo I y Tomo II), solo el Tomo I (ciclo) o solo el Tomo II (anexos).
    function buildPreface(tomo1, tomo2, opts) {
        opts = opts || {};
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const hayT1 = tomo1.length > 0, hayT2 = tomo2.length > 0;
        const hasLibroFirmas = tomo1.some(d => d.type === 'LIBRO_FIRMAS');
        const registroBullet = hasLibroFirmas
            ? { text: 'Registro de Firmas — Etapas NCR: firmas por etapa de los reportes de No Conformidad, si los hay.' }
            : { text: 'Registro Maestro de Firmas: matriz consolidada de las firmas electrónicas selladas de los documentos de este PDF.' };
        const libroFirmasBullet = { text: 'Libro de Firmas: primer capítulo de la cascada -- declaración de conformidad de firma electrónica y firmas de cada documento sellado, con hash completo.' };

        let intro, alcance;
        if (hayT1 && hayT2) {
            intro = 'Este Libro de Validación consolida en un único documento navegable la evidencia del ciclo de validación del sistema: el Tomo I (los documentos del ciclo, en orden de fase) y el Tomo II (los anexos de ejecución con la evidencia capturada), más el registro de las firmas electrónicas selladas que los acompañan.';
            alcance = 'Este PDF contiene el libro completo: Tomo I y Tomo II.';
        } else if (hayT1) {
            intro = 'Este PDF contiene el Tomo I del Libro de Validación: los documentos del ciclo de validación del sistema, en orden de fase, más el registro de las firmas electrónicas selladas que los acompañan.';
            alcance = opts.tomo === 1
                ? 'Los anexos de ejecución con la evidencia (Tomo II) no están en este PDF: se emiten por separado.'
                : 'El paquete no incluye anexos de ejecución (Tomo II).';
        } else {
            intro = 'Este PDF contiene el Tomo II del Libro de Validación: los anexos de ejecución con la evidencia capturada durante la ejecución de los protocolos.';
            alcance = 'El ciclo documental (Tomo I) no está en este PDF: se emite por separado.';
        }
        const estructura = [
            { text: 'Tabla de Contenidos: mapa navegable de todas las secciones del libro con números de página y links directos.' },
            { text: 'Índice Maestro: lista de los documentos de este PDF con código, versión, fechas y fase del ciclo.' },
            registroBullet
        ];
        if (hayT1 && hasLibroFirmas) estructura.push(libroFirmasBullet);
        if (hayT1) estructura.push({ text: 'Tomo I — Ciclo de validación: cada documento del paquete, completo y en orden de fase, abriendo con su propia portada.' });
        if (hayT2) estructura.push({ text: 'Tomo II — Anexos de ejecución: cada anexo con su evidencia, abriendo con su propia portada.' });
        return [
            ...tituloPreliminar('PREFACIO', 'book-pre-prefacio'),
            {
                text: intro,
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 8]
            },
            {
                text: alcance + ' La compilación está diseñada para presentarse ante auditoría regulatoria. El índice permite navegar a la portada de cada documento. La numeración de páginas es continua en todo el PDF. Cada documento conserva su estructura, firmas y decisiones formales originales.',
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 8]
            },
            {
                text: 'El libro se genera automáticamente desde el paquete documental cargado en el suite de validación, asegurando coherencia entre el contenido individual de cada documento y la consolidación final. Cualquier modificación posterior a documentos del paquete invalida esta compilación y requiere una nueva emisión del libro.',
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, italics: true, color: C.textSoft, margin: [0, 0, 0, 16]
            },
            {
                text: 'Estructura de este PDF:',
                fontSize: T.tamano.sub, bold: true, color: C.primary, margin: [0, 8, 0, 6]
            },
            {
                ol: estructura,
                fontSize: T.tamano.cuerpo, margin: [0, 0, 0, 10]
            },
            { text: '', pageBreak: 'after' }
        ];
    }

    // ====================================================================
    // TABLA DE CONTENIDOS (TOC) CON NÚMEROS DE PÁGINA
    //
    // Genera el TOC del libro. En la 2da pasada del doble render
    // (opts._chapterMap poblado) usa páginas REALES. En la 1ra pasada
    // usa páginas estimadas marcadas con "~".
    //
    // Cada entrada es clickeable via linkToDestination a los anchors
    // 'book-doc-N' y 'book-aex-N' que ya existen en buildDocDivider.
    // ====================================================================
    function buildBookTOC(tomo1, tomo2, opts) {
        opts = opts || {};
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const chapterMap = opts._chapterMap || null;
        const hasRealPages = chapterMap && Object.keys(chapterMap).length > 0;

        // Construir mapa inverso: idx+tomo → pageNumber
        // chapterMap tiene la forma { pageNumber: { idx, tomo, code, ... } }
        const realPageByKey = {};
        if (hasRealPages) {
            Object.keys(chapterMap).forEach(pn => {
                const ch = chapterMap[pn];
                const key = (ch.tomo === 2 ? 'aex-' : 'doc-') + ch.idx;
                realPageByKey[key] = parseInt(pn, 10);
            });
        }

        // Estimación de páginas para la 1ra pasada (sin chapterMap).
        // Portada + Prefacio + Glosario + Marco + Índice + Firmas ≈ 10 páginas.
        let estimatedPage = 10;

        function estimateDocPages(doc) {
            const secciones = (doc.data && doc.data.secciones) || [];
            // Cubierta del doc (2 págs) + secciones (1 pág por c/1.5 secciones) + trazabilidad (~1)
            return 2 + Math.max(1, Math.ceil(secciones.length / 1.5)) + 1;
        }

        const content = [];

        // sectionTitle devuelve [textBlock, canvasBlock]. Se spreadan en content
        // para que queden como items top-level (no como columnas), lo que permite
        // que pageBreakBefore capture startPosition correctamente.
        // Al textBlock (primer item, el que tiene más alto y aparece primero en
        // la página) se le agrega id 'book-toc' para detectar la página del TOC.
        const tocTitleBlocks = tb.sectionTitle('TABLA DE CONTENIDOS');
        const tocTitleArr = Array.isArray(tocTitleBlocks) ? tocTitleBlocks : [tocTitleBlocks];
        if (tocTitleArr[0]) tocTitleArr[0].id = 'book-toc';
        tocTitleArr.forEach(b => content.push(b));
        content.push({
            text: hasRealPages
                ? 'Navegación directa a cada sección del libro. Haga click en el título para ir a la sección.'
                : 'Navegación directa a cada sección del libro. Haga click en el título para ir a la sección. Los números de página son aproximados en esta vista previa.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 16]
        });

        // Función que construye una fila del TOC.
        // Usa linkToPage cuando el número de página es exacto (2da pasada del render)
        // porque Chrome/Edge no soportan linkToDestination (named destinations).
        function tocRow(label, title, anchorId, pageNum, isApprox, indent, isBold) {
            const pageText = isApprox
                ? [{ text: '~' + pageNum, bold: true, color: C.primary }]
                : [{ text: String(pageNum), bold: true, color: C.primary }];

            const titleCell = {
                width: '*',
                text: title,
                color: T.color.secundario,
                fontSize: T.tamano.cuerpo,
                bold: isBold,
                decoration: 'underline',
                margin: [0, 2, 8, 2]
            };
            if (!isApprox) {
                titleCell.linkToPage = pageNum;     // funciona en todos los viewers
            } else {
                titleCell.linkToDestination = anchorId; // fallback primera pasada
            }

            return {
                columns: [
                    {
                        width: 28,
                        text: label,
                        fontSize: T.tamano.tabla,
                        bold: isBold,
                        color: C.primary,
                        margin: [indent || 0, 2, 4, 2]
                    },
                    titleCell,
                    {
                        width: 36,
                        text: pageText,
                        alignment: 'right',
                        fontSize: T.tamano.tabla,
                        margin: [0, 2, 0, 2]
                    }
                ],
                margin: [0, 1, 0, 1]
            };
        }

        // Separador de tomo
        function tomoHeader(label) {
            return {
                table: {
                    widths: ['*'],
                    body: [[{
                        text: label,
                        fontSize: T.tamano.tabla, bold: true, color: T.color.blanco,
                        fillColor: C.primary,
                        alignment: 'center',
                        margin: [8, 4, 8, 4]
                    }]]
                },
                layout: 'noBorders',
                margin: [0, 10, 0, 6]
            };
        }

        // ── PRELIMINARES ──
        // Siempre están en las primeras páginas pero no tienen anchor propio.
        // Se usan números fijos / estimados de referencia.
        // Paginas reales de cada preliminar (las registra pageBreakBefore en la 1ra pasada); sin ellas, estimadas.
        const pre = opts._prelimPages || {};
        const prelims = [
            { label: '·', title: 'Portada del libro', page: 1, anchor: null },
            { label: '·', title: 'Prefacio', page: pre['book-pre-prefacio'] || 2, anchor: null },
            { label: '·', title: 'Glosario de Términos', page: pre['book-pre-glosario'] || 3, anchor: null },
            { label: '·', title: 'Marco Regulatorio Aplicado', page: pre['book-pre-marco'] || 4, anchor: null },
            { label: '·', title: 'Índice Maestro', page: pre['book-pre-indice'] || 5, anchor: null },
            { label: '·', title: tomo1.some(d => d.type === 'LIBRO_FIRMAS') ? 'Registro de Firmas — Etapas NCR' : 'Registro Maestro de Firmas', page: pre['book-pre-firmas'] || 6, anchor: null }
        ];

        content.push({
            text: 'SECCIONES PRELIMINARES',
            fontSize: T.tamano.tabla, bold: true, color: C.textSoft,
            characterSpacing: 1, margin: [0, 0, 0, 6]
        });

        prelims.forEach(p => {
            content.push({
                columns: [
                    { width: 28, text: p.label, fontSize: T.tamano.tabla, color: C.textSoft, margin: [0, 1, 4, 1] },
                    { width: '*', text: p.title, fontSize: T.tamano.tabla, color: C.text, margin: [0, 1, 8, 1] },
                    { width: 36, text: String(p.page), fontSize: T.tamano.tabla, color: C.textSoft, alignment: 'right', margin: [0, 1, 0, 1] }
                ],
                margin: [0, 0, 0, 1]
            });
        });

        // Línea divisora
        content.push({
            canvas: [{ type: 'line', x1: 0, y1: 0, x2: T.pagina.anchoUtil, y2: 0, lineWidth: 0.5, lineColor: T.color.lineaPie }],
            margin: [0, 10, 0, 0]
        });

        // ── TOMO I: CICLO DE VALIDACIÓN ──
        if (tomo1.length > 0) {
            content.push(tomoHeader('TOMO I — CICLO DE VALIDACIÓN'));
            tomo1.forEach((doc, idx) => {
                const key = 'doc-' + idx;
                let pageNum, isApprox;
                if (hasRealPages && realPageByKey[key] != null) {
                    pageNum = realPageByKey[key];
                    isApprox = false;
                } else {
                    pageNum = estimatedPage;
                    isApprox = true;
                    estimatedPage += estimateDocPages(doc);
                }
                const label = String(idx + 1).padStart(2, '0');
                const titulo = getDocTitle(doc);
                content.push(tocRow(label, `${doc.type} — ${titulo}`, 'book-doc-' + idx, pageNum, isApprox, 0, false));
            });
        }

        // ── TOMO II: ANEXOS DE EJECUCIÓN ──
        if (tomo2.length > 0) {
            content.push(tomoHeader('TOMO II — ANEXOS DE EJECUCIÓN'));
            tomo2.forEach((doc, idx) => {
                const key = 'aex-' + idx;
                let pageNum, isApprox;
                if (hasRealPages && realPageByKey[key] != null) {
                    pageNum = realPageByKey[key];
                    isApprox = false;
                } else {
                    pageNum = estimatedPage;
                    isApprox = true;
                    estimatedPage += estimateDocPages(doc);
                }
                const label = 'AEX ' + toRoman(idx + 1);
                const titulo = getDocTitle(doc);
                content.push(tocRow(label, `${doc.type} — ${titulo}`, 'book-aex-' + idx, pageNum, isApprox, 0, false));
            });
        }

        // Nota al pie
        if (!hasRealPages) {
            content.push({
                text: '* Números de página aproximados generados en la primera pasada de renderizado. El PDF final muestra los números exactos.',
                fontSize: T.tamano.chico, italics: true, color: C.textSoft, margin: [0, 14, 0, 0]
            });
        } else {
            content.push({
                text: '* Haga click sobre el título de cualquier sección para navegar directamente a ella.',
                fontSize: T.tamano.chico, italics: true, color: C.textSoft, margin: [0, 14, 0, 0]
            });
        }

        content.push({ text: '', pageBreak: 'after' });
        return content;
    }

    // ====================================================================
    // ÍNDICE MAESTRO
    // ====================================================================
    function buildMasterIndex(packageDocs, refDoc) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];

        out.push(...tituloPreliminar('ÍNDICE MAESTRO', 'book-pre-indice'));
        out.push({
            text: 'Listado completo de los documentos de este PDF con código, versión, fechas y fase del ciclo. Cada código enlaza a la portada de su documento.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 12]
        });

        // Tabla de índice (7 columnas: letra y relleno de las tablas medias del tema)
        const med = T.tabla(7);
        const fs = med.fontSize;
        const body = [[
            tb.vsTh('#', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Fase', { fontSize: fs }),
            tb.vsTh('Código', { fontSize: fs }),
            tb.vsTh('Título', { fontSize: fs }),
            tb.vsTh('Ver', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Creación', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Aprobación', { alignment: 'center', fontSize: fs })
        ]];

        packageDocs.forEach((doc, idx) => {
            const bg = T.cebra(idx);
            // El enlace apunta a un ancla que existe en ESTE pdf (el documento esta en el tomo que se arma) o no hay enlace.
            const ref = refDoc ? refDoc(doc) : null;
            const celdaCodigo = tb.vsTd(getDocCode(doc), { fillColor: bg, fontSize: fs, bold: true });
            if (ref) {
                if (ref.pagina != null) celdaCodigo.linkToPage = ref.pagina; else celdaCodigo.linkToDestination = ref.anchor;
                celdaCodigo.color = T.color.secundario;
                celdaCodigo.decoration = 'underline';
            }
            body.push([
                tb.vsTd(String(idx + 1), { fillColor: bg, alignment: 'center', bold: true, fontSize: fs, color: C.primary }),
                tb.vsTd(doc.type, { fillColor: bg, bold: true, fontSize: fs, color: C.primary }),
                celdaCodigo,
                tb.vsTd(getDocTitle(doc), { fillColor: bg, fontSize: fs, italics: true }),
                tb.vsTd(getDocVersion(doc), { fillColor: bg, alignment: 'center', fontSize: fs }),
                tb.vsTd(getDocCreationDate(doc), { fillColor: bg, alignment: 'center', fontSize: fs }),
                tb.vsTd(getDocApprovalDate(doc), { fillColor: bg, alignment: 'center', fontSize: fs })
            ]);
        });

        out.push({
            table: {
                widths: tb.vsScaleWidths([16, 34, 74, 112, 28, 46, 52], med.padTotal),
                body, headerRows: 1
            },
            layout: T.layout(med.layout),
            margin: [0, 0, 0, 12]
        });

        out.push({
            text: 'Creación: primer registro del control de cambios o fecha de emisión del documento. Aprobación: fecha de la última firma de aprobación sellada; «Sin aprobar» si el documento no tiene firmas de aprobación selladas.',
            fontSize: T.tamano.tabla, italics: true, color: C.textSoft, alignment: 'justify',
            margin: [0, 0, 0, 0]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // REGISTRO DE FIRMAS (general + NCR, o solo NCR si ya hay capítulo LIBRO_FIRMAS)
    //
    // Ronda 19 (Codex, 2026-09-20 y segunda devolución 2026-09-21): antes esta sección
    // SIEMPRE recolectaba tabla-firmas-final de TODOS los documentos, duplicando (con hash
    // truncado a 10 caracteres) lo que el capítulo LIBRO_FIRMAS nuevo cubre con hash
    // completo -- pero LIBRO_FIRMAS solo lo sintetiza el backend de Firmas
    // (get_book_package). La Suite de Validación (index.html) usa este MISMO book-builder.js
    // vendorizado con su propio global.packageDocs, sin pasar por ese backend -- para ese
    // camino, suprimir tabla-firmas-final sin reemplazo dejaba las firmas generales
    // invisibles en el libro compilado. La supresión ahora es CONDICIONAL: si `packageDocs`
    // ya trae un documento tipo LIBRO_FIRMAS (lo cubre), se listan solo las firmas de etapa
    // NCR (gates internos del proceso NCR, sin cobertura en el Libro de Firmas, decisión
    // explícita del usuario: esas quedan como están); si NO lo trae, se recolecta también
    // tabla-firmas-final como fallback -- mismo comportamiento que antes de Ronda 19 para
    // quien nunca ve ese capítulo.
    // ====================================================================
    function buildMasterSignatureRegistry(packageDocs) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];
        const hasLibroFirmas = packageDocs.some(d => d.type === 'LIBRO_FIRMAS');

        out.push(...tituloPreliminar(hasLibroFirmas ? 'REGISTRO DE FIRMAS — ETAPAS NCR' : 'REGISTRO MAESTRO DE FIRMAS', 'book-pre-firmas'));
        out.push({
            text: hasLibroFirmas
                ? 'Consolidación de las firmas por etapa de los reportes de No Conformidad (registro de hallazgo, análisis de causa, plan CAPA, cierre y aprobación). Las firmas generales de cada documento del ciclo están en el capítulo "Libro de Firmas", no acá.'
                : 'Consolidación de las firmas electrónicas selladas de los documentos de este PDF (revisión y aprobación) y de las etapas de los reportes de No Conformidad. Cada fila vincula una firma con su documento, firmante, rol, fecha y el comienzo de la huella SHA-256 de lo sellado. El documento sin firmas selladas figura como «Sin firmas registradas».',
            fontSize: T.tamano.cuerpo, alignment: 'justify', italics: true, color: C.textSoft, margin: [0, 0, 0, 12]
        });

        // Filas: { docCode, rol, nombre, fase, fechaTxt, huella, sinFirmas }
        const filas = [];
        packageDocs.forEach(doc => {
            if (doc.type === 'LIBRO_FIRMAS') return;
            const docCode = getDocCode(doc);
            let aporto = false;
            if (!hasLibroFirmas) {
                firmasDelDocumento(doc).forEach(f => {
                    aporto = true;
                    filas.push({ docCode: docCode, rol: f.rol, nombre: f.nombre, fase: f.fase === 'aprobacion' ? 'Aprobación' : 'Revisión', fechaTxt: f.fechaTxt, huella: f.huella, sellada: f.sellada });
                });
            }
            firmasEtapasNcr(doc).forEach(f => {
                aporto = true;
                filas.push({ docCode: docCode + ' / ' + f.etapa, rol: f.rol, nombre: f.nombre, fase: 'Etapa NCR', fechaTxt: f.fechaTxt, huella: f.huella, sellada: !!f.huella });
            });
            if (!aporto && !hasLibroFirmas) filas.push({ docCode: docCode, sinFirmas: true });
        });
        const firmas = filas.filter(f => !f.sinFirmas);

        if (firmas.length === 0 && (hasLibroFirmas || filas.length === 0)) {
            out.push({
                text: hasLibroFirmas
                    ? 'Sin firmas de etapa NCR en este proyecto (no hay documentos NCR, o ninguno tiene firmas de etapa registradas).'
                    : 'Sin firmas registradas.',
                fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'center',
                fillColor: T.color.fondoSuave, margin: [0, 12, 0, 12]
            });
            out.push({ text: '', pageBreak: 'after' });
            return out;
        }

        // KPIs arriba
        const personasUnicas = new Set(firmas.map(f => String(f.nombre).trim().toLowerCase())).size;
        const docsConFirmas = new Set(firmas.map(f => f.docCode.split(' / ')[0])).size;
        const docsTotales = packageDocs.filter(d => d.type !== 'LIBRO_FIRMAS').length;
        const conHuella = firmas.filter(f => f.huella).length;

        const kpi = (label, value, color) => ({
            stack: [
                { text: label, fontSize: T.tamano.tabla, color: C.textSoft, alignment: 'center', margin: [0, 4, 0, 2] },
                { text: String(value), fontSize: T.tamano.kpi, bold: true, color, alignment: 'center', margin: [0, 0, 0, 4] }
            ],
            fillColor: T.color.fondoSuave
        });
        out.push({
            table: {
                widths: ['*', '*', '*', '*'],
                body: [[
                    kpi('Total firmas', firmas.length, C.primary),
                    kpi('Documentos con firmas', docsConFirmas + ' de ' + docsTotales, C.primary),
                    kpi('Personas firmantes', personasUnicas, C.primary),
                    kpi('Con huella SHA-256', conHuella, conHuella > 0 ? T.color.ok : T.color.textoTenue)
                ]]
            },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        // Tabla de firmas (7 columnas)
        const med = T.tabla(7);
        const fs = med.fontSize;
        const body = [[
            tb.vsTh('#', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Documento', { fontSize: fs }),
            tb.vsTh('Rol', { fontSize: fs }),
            tb.vsTh('Nombre', { fontSize: fs }),
            tb.vsTh('Fase', { fontSize: fs }),
            tb.vsTh('Fecha', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Huella SHA-256', { fontSize: fs })
        ]];
        let n = 0;
        filas.forEach((f, idx) => {
            const bg = T.cebra(idx);
            if (f.sinFirmas) {
                body.push([
                    tb.vsTd('·', { fillColor: bg, alignment: 'center', fontSize: fs, color: C.textSoft }),
                    tb.vsTd(f.docCode, { fillColor: bg, fontSize: fs, bold: true }),
                    tb.vsTd('Sin firmas registradas', { fillColor: bg, fontSize: fs, italics: true, color: C.textSoft, colSpan: 5 }),
                    {}, {}, {}, {}
                ]);
                return;
            }
            n++;
            body.push([
                tb.vsTd(String(n), { fillColor: bg, alignment: 'center', bold: true, fontSize: fs, color: C.primary }),
                tb.vsTd(f.docCode, { fillColor: bg, fontSize: fs, bold: true }),
                tb.vsTd(f.rol || NO_INFORMADO, { fillColor: bg, fontSize: fs }),
                tb.vsTd(f.nombre, { fillColor: bg, fontSize: fs, bold: true }),
                tb.vsTd(f.fase, { fillColor: bg, fontSize: fs }),
                tb.vsTd(f.fechaTxt || NO_INFORMADA, { fillColor: bg, alignment: 'center', fontSize: fs }),
                tb.vsTd(f.huella ? String(f.huella).substring(0, 12) : (f.sellada ? NO_INFORMADA : 'Sin sellar'), { fillColor: bg, fontSize: T.tamano.micro, italics: true, color: f.huella ? T.color.ok : C.textSoft })
            ]);
        });

        out.push({
            table: { widths: tb.vsScaleWidths([14, 80, 66, 90, 46, 52, 56], med.padTotal), body, headerRows: 1 },
            layout: T.layout(med.layout),
            margin: [0, 0, 0, 8]
        });

        out.push({
            text: 'Total: ' + firmas.length + ' firma(s) registrada(s) por ' + personasUnicas + ' persona(s) en ' + docsConFirmas + ' documento(s) de ' + docsTotales + '. ' +
                (conHuella > 0 ? conHuella + ' firma(s) con huella SHA-256 del documento sellado (21 CFR Part 11); la huella completa figura en las firmas de cada documento.' : 'Ninguna firma tiene huella de un documento sellado.'),
            fontSize: T.tamano.tabla, italics: true, color: C.textSoft, alignment: 'justify', margin: [0, 0, 0, 0]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // PORTADA TOMO II — ANEXOS DE EJECUCIÓN
    //
    // Solo se inserta si el paquete tiene 1+ AEX. Misma estética que la
    // portada Tomo I (fondo azul DRP) pero con título "TOMO II — ANEXOS
    // DE EJECUCIÓN" y lista breve de los AEX que contiene.
    // ====================================================================
    function buildTomo2Cover(aexDocs, packageDocs, opts) {
        const firstDoc = packageDocs[0];
        const pkg = (firstDoc && firstDoc.data && firstDoc.data.package) || {};
        const content = [];

        // Anchor para que pageBreakBefore registre esta página como azul.
        // El id va sobre el primer bloque VISIBLE (text "DRP ASSURANCE") + headlineLevel
        // para que pdfMake lo registre como bloque posicionable confiable.
        content.push({
            id: 'book-tomo2-cover',
            headlineLevel: 1,
            text: 'DRP ASSURANCE',
            fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center',
            characterSpacing: 4, margin: [0, 60, 0, 4]
        });
        content.push({
            text: 'Validation Suite',
            fontSize: T.tamano.tabla, italics: true, color: T.color.sobrePrimarioSuave, alignment: 'center',
            characterSpacing: 2, margin: [0, 0, 0, 36]
        });

        content.push({
            canvas: [{ type: 'line', x1: 100, y1: 0, x2: 355, y2: 0, lineWidth: 0.5, lineColor: T.color.blanco }],
            margin: [0, 0, 0, 36]
        });

        content.push({
            text: 'TOMO II',
            fontSize: T.tamano.libroDivisor, bold: true, color: T.color.blanco, alignment: 'center',
            characterSpacing: 10, margin: [0, 0, 0, 8]
        });
        content.push({
            text: 'ANEXOS DE EJECUCIÓN',
            fontSize: T.tamano.titulo, bold: true, color: T.color.blanco, alignment: 'center',
            characterSpacing: 5, margin: [0, 0, 0, 30]
        });

        // Subtítulo descriptivo
        content.push({
            text: 'Evidencia capturada durante la ejecución del ciclo',
            fontSize: T.tamano.sub, italics: true, color: T.color.sobrePrimario, alignment: 'center',
            margin: [0, 0, 0, 36]
        });

        // Mini-índice
        content.push({
            canvas: [{ type: 'line', x1: 140, y1: 0, x2: 315, y2: 0, lineWidth: 0.5, lineColor: T.color.sobrePrimarioSuave }],
            margin: [0, 0, 0, 14]
        });
        content.push({
            text: 'CONTENIDO DEL TOMO',
            fontSize: T.tamano.tabla, color: T.color.sobrePrimarioSuave, alignment: 'center', characterSpacing: 2,
            margin: [0, 0, 0, 14]
        });
        const idxBody = aexDocs.map((doc, i) => [
            { text: 'Anexo ' + toRoman(i + 1), fontSize: T.tamano.cuerpo, color: T.color.blanco, bold: true, alignment: 'right', margin: [0, 4, 8, 4] },
            { text: getDocCode(doc), fontSize: T.tamano.cuerpo, color: T.color.blanco, margin: [0, 4, 6, 4] },
            { text: getDocTitle(doc), fontSize: T.tamano.tabla, italics: true, color: T.color.sobrePrimario, margin: [0, 4, 0, 4] }
        ]);
        content.push({
            table: { widths: [75, 110, '*'], body: idxBody },
            layout: 'noBorders',
            margin: [50, 0, 50, 30]
        });

        // Pie
        content.push({
            canvas: [{ type: 'line', x1: 100, y1: 0, x2: 355, y2: 0, lineWidth: 0.5, lineColor: T.color.blanco }],
            margin: [0, 20, 0, 14]
        });
        content.push({
            text: pkg.code || '—',
            fontSize: T.tamano.sub, bold: true, color: T.color.blanco, alignment: 'center', margin: [0, 0, 0, 4]
        });
        content.push({
            text: aexDocs.length + ' anexo' + (aexDocs.length !== 1 ? 's' : '') + ' compilado' + (aexDocs.length !== 1 ? 's' : ''),
            fontSize: T.tamano.tabla, italics: true, color: T.color.sobrePrimarioSuave, alignment: 'center',
            margin: [0, 0, 0, 0]
        });

        content.push({ text: '', pageBreak: 'after' });
        return content;
    }

    // Helper: número romano simple (I, II, III, IV, V, ..., X)
    function toRoman(n) {
        const map = ['I','II','III','IV','V','VI','VII','VIII','IX','X','XI','XII','XIII','XIV','XV'];
        return map[n - 1] || String(n);
    }

    // ====================================================================
    // TAB DIVIDER ENTRE DOCS
    // ====================================================================
    function buildDocDivider(doc, idx, opts) {
        opts = opts || {};
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const codigo = getDocCode(doc);
        const titulo = getDocTitle(doc);
        const fase = PHASE_LABELS[doc.type] || doc.type;
        const version = getDocVersion(doc);
        const isAnexo = opts.tomo === 2;
        const labelKind = isAnexo ? 'ANEXO ' + toRoman(idx + 1) : 'SECCIÓN ' + String(idx + 1).padStart(2, '0');
        // En Tomo II usamos un anchor distinto para el chapterMap
        const anchorId = isAnexo ? 'book-aex-' + idx : 'book-doc-' + idx;

        // El id se pone DIRECTAMENTE en el bloque visible (la tabla del divider)
        // y se agrega `headlineLevel: 1` para que pdfMake llame siempre a
        // pageBreakBefore con currentNode.id y startPosition.pageNumber
        // poblados. Un `{ text: '', id: ... }` se omite a veces porque pdfMake
        // no lo registra como bloque posicionable confiable.
        return [
            {
                id: anchorId,
                headlineLevel: 1,
                table: {
                    widths: ['*'],
                    body: [[{
                        stack: [
                            { text: labelKind, fontSize: T.tamano.sub, color: T.color.blanco, alignment: 'center', margin: [0, 0, 0, 6] },
                            { text: doc.type, fontSize: T.tamano.libroTipo, bold: true, color: T.color.blanco, alignment: 'center', margin: [0, 0, 0, 6] },
                            { text: codigo, fontSize: T.tamano.h1, color: T.color.blanco, alignment: 'center', margin: [0, 0, 0, 4] },
                            { text: 'versión ' + version, fontSize: T.tamano.sub, italics: true, color: T.color.blanco, alignment: 'center' }
                        ],
                        fillColor: C.primary,
                        margin: [20, 35, 20, 35]
                    }]]
                },
                layout: T.layoutCaja(C.primary, 3),
                margin: [40, 80, 40, 18]
            },
            {
                text: fase,
                fontSize: T.tamano.h1, bold: true, alignment: 'center', color: C.primary,
                margin: [0, 0, 0, 6]
            },
            {
                text: titulo,
                fontSize: T.tamano.sub, alignment: 'center', italics: true, color: C.text,
                margin: [0, 0, 0, 0]
            },
            { text: '', pageBreak: 'after' }
        ];
    }

    // ====================================================================
    // ENTRY POINT — buildDocDefinition
    // ====================================================================
    function buildDocDefinition(packageDocs, opts) {
        opts = opts || {};
        const tb = VS.templateBase;
        if (!tb) throw new Error('templateBase no esta cargado');

        const sorted = sortPackageDocs(packageDocs);
        // Filtrar tomos según opts.tomo:
        //   undefined o 'completo' → ambos tomos (default)
        //   1 → solo Tomo I (ciclo, sin AEX)
        //   2 → solo Tomo II (solo AEX)
        const tomoMode = opts.tomo || 'completo';
        const tomo1 = (tomoMode === 2) ? [] : sorted.tomo1;
        const tomo2 = (tomoMode === 1) ? [] : sorted.tomo2;
        if (tomo1.length === 0 && tomo2.length === 0) throw new Error('No hay documentos en el paquete para compilar.');
        const allDocs = [...tomo1, ...tomo2];

        // Header global del libro
        const firstDoc = allDocs[0];
        const pkg = (firstDoc && firstDoc.data && firstDoc.data.package) || {};

        // Contenido completo de un doc (portada + control + firmas selladas + trazabilidad + tipo): el MISMO camino que la
        // exportacion individual (VS.armarContenidoDocumento, en document-renderer.js), asi un documento se ve igual
        // suelto y dentro del Libro. Un documento que falla no frena el Libro: deja un aviso en su lugar.
        function renderDocContent(doc) {
            if (!VS.renderers[doc.type]) {
                return [{
                    text: `[Renderer no registrado para tipo "${doc.type}"]`,
                    color: T.color.error, italics: true, margin: [0, 30, 0, 30]
                }];
            }
            try {
                return VS.armarContenidoDocumento(doc.data, doc.type);
            } catch (e) {
                console.error('[book-builder] error al renderear', doc.type, e);
                return [{
                    text: `[Error al renderear ${doc.type}: ${e.message}]`,
                    color: T.color.error, italics: true, margin: [0, 30, 0, 30]
                }];
            }
        }

        const content = [];

        // ─── PRELIMINARES DEL LIBRO ───
        // 1) Portada azul del libro
        content.push(...buildBookCover(allDocs, opts));
        // 2) Prefacio
        const prefacio = buildPreface(tomo1, tomo2, opts);
        prefacio.splice(prefacio.length - 1, 0, ...buildDictamenBlock(opts));   // antes del salto de pagina final
        content.push(...prefacio);
        // 3) Glosario
        content.push(...buildGlosario());
        // 4) Marco regulatorio aplicado
        content.push(...buildMarcoRegulatorio(allDocs));
        // 5) Tabla de contenidos con números de página
        //    En la 1ra pasada (opts._chapterMap vacío) usa páginas estimadas.
        //    En la 2da pasada (opts._chapterMap poblado) usa páginas reales.
        content.push(...buildBookTOC(tomo1, tomo2, opts));
        // 6) Índice maestro (los documentos de este PDF; cada fila enlaza a un ancla que existe en el, con la pagina real en la 2da pasada)
        const paginaReal = {};
        Object.keys(opts._chapterMap || {}).forEach(pn => {
            const ch = opts._chapterMap[pn];
            paginaReal[(ch.tomo === 2 ? 'aex-' : 'doc-') + ch.idx] = parseInt(pn, 10);
        });
        const refDoc = (doc) => {
            let i = tomo1.indexOf(doc), clave = null;
            if (i >= 0) clave = 'doc-' + i;
            else { i = tomo2.indexOf(doc); if (i >= 0) clave = 'aex-' + i; }
            return clave ? { anchor: 'book-' + clave, pagina: paginaReal[clave] != null ? paginaReal[clave] : null } : null;
        };
        content.push(...buildMasterIndex(allDocs, refDoc));
        // 7) Registro maestro de firmas (firmas de TODOS los docs, ambos tomos)
        content.push(...buildMasterSignatureRegistry(allDocs));

        // ─── TOMO I: CASCADA DEL CICLO ───
        tomo1.forEach((doc, idx) => {
            content.push(...buildDocDivider(doc, idx, { tomo: 1 }));
            content.push(...renderDocContent(doc));
            content.push({ text: '', pageBreak: 'after' });
        });

        // ─── TOMO II: ANEXOS DE EJECUCIÓN (solo si hay AEX) ───
        if (tomo2.length > 0) {
            // Portada del Tomo II
            content.push(...buildTomo2Cover(tomo2, allDocs, opts));
            // Anexos uno por uno
            tomo2.forEach((doc, idx) => {
                content.push(...buildDocDivider(doc, idx, { tomo: 2 }));
                content.push(...renderDocContent(doc));
                content.push({ text: '', pageBreak: 'after' });
            });
        }

        // Contratapa simple. El último doc ya terminó con `pageBreak: 'after'`
        // (dentro del forEach), así que estamos al inicio de una página fresca.
        // Agregar pageBreak: 'before' acá generaba un salto extra (página en
        // blanco entre la última firma y la contratapa) — removido.
        content.push({
            text: '— FIN DEL LIBRO DE VALIDACIÓN —',
            fontSize: T.tamano.sub, bold: true, color: tb.VS_COLORS.primary, alignment: 'center',
            margin: [0, 200, 0, 8]
        });
        content.push({
            text: `${pkg.systemName || ''} ${pkg.systemVersion ? 'v' + pkg.systemVersion : ''}`,
            fontSize: T.tamano.h1, alignment: 'center', italics: true, color: tb.VS_COLORS.text,
            margin: [0, 0, 0, 16]
        });
        content.push({
            text: `Paquete ${pkg.code || ''} · Compilado el ${new Date().toLocaleDateString('es-AR')}`,
            fontSize: T.tamano.cuerpo, alignment: 'center', color: tb.VS_COLORS.textSoft,
            margin: [0, 0, 0, 0]
        });

        // Las partes propias del Libro (portada, prefacio, glosario, marco, indices) tambien pasan por la sustitucion de
        // glifos que la fuente embebida no cubre (flechas), como los documentos.
        if (typeof VS.sanitizarGlifos === 'function') VS.sanitizarGlifos(content);

        // === Background dinámico ===
        // Página 1 (portada): pinta TODA la página azul DRP sólido,
        // EXCEPTO cuando el diseño de portada es 'formal' (fondo blanco con franja).
        // Resto de páginas: usa el background del primer doc (watermark estándar).
        const origBg = tb.buildBackground ? tb.buildBackground(firstDoc.data) : null;
        const coverIsFormal = (opts.coverDesign === 'formal');
        // bluePages = páginas que deben pintarse azul DRP sólido. Se llena durante
        // pageBreakBefore al detectar el anchor de la portada Tomo II.
        // Igual que chapterMap, puede venir pre-poblado en la 2da pasada del doble render.
        const bluePages = (opts._bluePages && typeof opts._bluePages === 'object')
            ? opts._bluePages
            : (coverIsFormal ? {} : { 1: true });
        function bookBackground(currentPage, pageSize) {
            if (bluePages[currentPage]) {
                return [{
                    canvas: [{
                        type: 'rect',
                        x: 0, y: 0,
                        w: pageSize.width, h: pageSize.height,
                        color: T.color.primario
                    }]
                }];
            }
            return origBg;
        }

        // noHeaderPages = páginas sin header ni footer (portadas). Para diseño
        // 'formal', la página 1 tiene fondo blanco pero sigue sin header/footer.
        const noHeaderPages = Object.assign({}, bluePages);
        if (coverIsFormal) noHeaderPages[1] = true;

        // === Mapa de capítulos: pageNumber → { idx, code, title, fase } ===
        // Se llena durante el procesamiento de pageBreakBefore (que tiene
        // acceso a node.startPosition.pageNumber).
        // El header dinámico hace lookup en este mapa para mostrar el capítulo
        // actual a la derecha.
        // chapterMap puede venir pre-poblado desde un render anterior (doble pasada).
        // Si se pasa via opts._chapterMap, lo usamos y `pageBreakBefore` solo lee.
        // Si no, se llena durante este render (1ra pasada del doble render).
        const chapterMap = (opts._chapterMap && typeof opts._chapterMap === 'object')
            ? opts._chapterMap
            : {};
        // Página donde empieza el TOC (capturada en 1ra pasada, pasada en 2da).
        let tocPage = opts._tocPage || null;

        // Paginas de las secciones preliminares (id 'book-pre-*'), para el indice. Igual que chapterMap, puede venir de la 1ra pasada.
        const prelimPages = (opts._prelimPages && typeof opts._prelimPages === 'object') ? opts._prelimPages : {};

        function pageBreakBefore(currentNode, followingNodesOnPage) {
            // Los nodos del Libro (con id) solo registran su pagina. El resto sigue la regla del PDF individual
            // (un titulo no queda solo al pie de una pagina): asi un documento se parte igual suelto y en el Libro.
            if (!currentNode || !currentNode.id) return T.pageBreakBefore(currentNode || {}, followingNodesOnPage || []);
            const id = currentNode.id;

            if (id.indexOf('book-pre-') === 0) {
                const pn = (currentNode.startPosition && currentNode.startPosition.pageNumber) || null;
                if (pn != null) prelimPages[id] = pn;
                return false;
            }

            // Detectar inicio del TOC → guardar su página para el link "↑ Índice".
            // Se actualiza en AMBAS pasadas del doble render: la 2da pasada tiene
            // contenido levemente distinto (texto más corto, linkToPage en rows)
            // y puede diferir en una página respecto a la 1ra.
            if (id === 'book-toc') {
                const pn = (currentNode.startPosition && currentNode.startPosition.pageNumber) || null;
                if (pn != null) tocPage = pn;
                return false;
            }

            // Detectar portada Tomo II → marcar página como azul
            if (id === 'book-tomo2-cover') {
                const pn = (currentNode.startPosition && currentNode.startPosition.pageNumber) || null;
                if (pn != null) bluePages[pn] = true;
                return false;
            }

            let tomo = 0, idx = -1, doc = null;
            if (id.indexOf('book-doc-') === 0) {
                tomo = 1;
                idx = parseInt(id.split('-')[2], 10);
                doc = tomo1[idx];
            } else if (id.indexOf('book-aex-') === 0) {
                tomo = 2;
                idx = parseInt(id.split('-')[2], 10);
                doc = tomo2[idx];
            }
            if (doc) {
                const pageNum = (currentNode.startPosition && currentNode.startPosition.pageNumber) || null;
                if (pageNum != null) {
                    chapterMap[pageNum] = {
                        idx: idx,
                        tomo: tomo,
                        code: getDocCode(doc),
                        title: doc.type,
                        fase: PHASE_LABELS[doc.type] || doc.type
                    };
                }
            }
            return false; // no forzar pageBreak (el divider ya lo hace)
        }

        function findCurrentChapter(page) {
            // Devuelve el último capítulo registrado en pageMap con pageNumber <= page
            let bestPage = -1, best = null;
            Object.keys(chapterMap).forEach(p => {
                const pn = parseInt(p, 10);
                if (pn <= page && pn > bestPage) { bestPage = pn; best = chapterMap[pn]; }
            });
            return best;
        }

        // === Header dinámico ===
        // - Portadas azules (página 1 y portada Tomo II): sin header.
        // - Páginas preliminares (preface/glosario/marco/índice/firmas): right
        //   muestra "Preliminares" porque chapterMap aún no tiene capítulo.
        // - Páginas de cada doc: right muestra "Capítulo XX · CODE" o
        //   "Tomo II · Anexo XX · CODE".
        function bookHeader(currentPage, pageCount) {
            if (noHeaderPages[currentPage]) return ''; // portadas (azules o formales), sin header
            const chap = findCurrentChapter(currentPage);
            let rightLabel;
            if (chap) {
                if (chap.tomo === 2) {
                    rightLabel = `Tomo II · Anexo ${toRoman(chap.idx + 1)} · ${chap.code}`;
                } else {
                    rightLabel = `Capítulo ${String(chap.idx + 1).padStart(2, '0')} · ${chap.code}`;
                }
            } else {
                // Antes del primer capítulo → secciones preliminares del libro
                rightLabel = 'Preliminares';
            }
            return {
                columns: [
                    {
                        width: '*',
                        text: 'Libro de Validación · ' + (pkg.code || ''),
                        fontSize: T.tamano.chico, color: T.color.textoTenue, italics: true, alignment: 'left',
                        margin: [T.pagina.margenes[0], 28, 0, 0]
                    },
                    {
                        width: '*',
                        text: rightLabel,
                        fontSize: T.tamano.chico, color: T.color.textoTenue, italics: true, bold: true, alignment: 'right',
                        margin: [0, 28, T.pagina.margenes[2], 0]
                    }
                ]
            };
        }

        function bookFooter(currentPage, pageCount) {
            if (noHeaderPages[currentPage]) return ''; // portadas (azules o formales) sin footer
            return {
                columns: [
                    {
                        width: '*',
                        text: 'Compilado por DRP Assurance Validation Suite',
                        fontSize: T.tamano.chico, color: T.color.lineaPie, italics: true, alignment: 'left',
                        margin: [T.pagina.margenes[0], 14, 0, 0]
                    },
                    {
                        width: 'auto',
                        text: 'Índice',
                        linkToPage: tocPage || 5,
                        fontSize: T.tamano.chico, color: T.color.secundario, alignment: 'center',
                        margin: [0, 14, 0, 0]
                    },
                    {
                        width: '*',
                        text: `Página ${currentPage} de ${pageCount}`,
                        fontSize: T.tamano.tabla, color: T.color.textoTenue, bold: true, alignment: 'right',
                        margin: [0, 14, T.pagina.margenes[2], 0]
                    }
                ]
            };
        }

        const docDef = {
            pageSize: 'A4',
            pageOrientation: 'portrait',
            pageMargins: tb.PAGE_MARGINS,
            // Mismos layouts con nombre que el PDF individual (VS.tema)
            tableLayouts: T.layouts,
            content: content,
            background: bookBackground,
            header: bookHeader,
            footer: bookFooter,
            pageBreakBefore: pageBreakBefore,
            info: {
                title: `Libro de Validación — ${pkg.code || 'PKG'}`,
                author: 'DRP Assurance Validation Suite',
                subject: pkg.systemName + ' v' + (pkg.systemVersion || ''),
                creator: 'DRP Assurance Validation Suite',
                producer: 'DRP Assurance'
            },
            defaultStyle: {
                fontSize: T.tamano.cuerpo,
                color: tb.VS_COLORS.text,
                lineHeight: 1.3
            }
        };
        // Marca de agua por estado: pdfMake solo admite una por PDF, asi que el Libro la lleva cuando todos sus documentos con
        // estado declarado coinciden en uno (APROBADO / EN REVISION), con la misma marca de la exportacion individual.
        // Si los estados difieren, o hay un borrador, no lleva (nunca afirma un estado que no es de todos).
        const estados = allDocs.map(d => VS.estadoMarcaAgua(d.data)).filter(e => e !== 'none');
        if (estados.length > 0 && estados.every(e => e === estados[0])) {
            const marca = T.marcaAgua(estados[0]);
            if (marca) docDef.watermark = marca;
        }
        // Exponer los mapas para que el caller pueda leerlos tras el 1er render
        // y pasarlos a la 2da pasada (header dinámico que requiere chapterMap populado).
        docDef._chapterMap = chapterMap;
        docDef._bluePages = bluePages;
        docDef._prelimPages = prelimPages;
        docDef._tocPage = tocPage; // página del TOC → usado para linkToPage en footer
        return docDef;
    }

    /**
     * Genera el libro de validación.
     * @param {Array} packageDocs
     * @param {Object} [opts] - {
     *     decisionGlobal, periodoCiclo, fileName,
     *     tomo: undefined | 1 | 2,   // filtro por tomo
     *     openInNewTab: bool,         // abrir en pestaña nueva
     *     openInline: bool            // mostrar en iframe del bookPreview
     *   }
     */
    async function generate(packageDocs, opts) {
        opts = opts || {};
        if (!Array.isArray(packageDocs) || packageDocs.length === 0) {
            throw new Error('No hay documentos en el paquete para compilar el libro.');
        }
        if (typeof pdfMake === 'undefined') {
            throw new Error('pdfMake no está cargado.');
        }
        // Auto-cargar logo si no fue cargado
        if (!global.VS_LOGO_DATAURL && typeof VS.tryAutoLoadLogo === 'function') {
            await VS.tryAutoLoadLogo();
        }

        // ──────────────────────────────────────────────────────────────
        // DOBLE RENDER (necesario para que el header dinámico funcione).
        //   1ra pasada: render en memoria para que pageBreakBefore
        //               registre el mapa página→capítulo + páginas azules.
        //               El header de esta pasada todavía no tiene el mapa
        //               populado, así que se ve mal — pero el resultado
        //               se descarta.
        //   2da pasada: re-render con el mapa precomputado. Ahora SI el
        //               header function tiene acceso al chapterMap completo
        //               y muestra "Capítulo XX · CÓDIGO".
        // Costo: ~2x tiempo de generación. Pero es la única forma robusta
        // en pdfMake; el callback header se ejecuta antes de finalizar
        // pageBreakBefore.
        // ──────────────────────────────────────────────────────────────
        // Audit log: registrar inicio de la generación del libro
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('BOOK_GENERATE', 'package', 'libro', {
                tomo: opts.tomo || 'completo',
                totalDocs: packageDocs.length,
                docTypes: [...new Set(packageDocs.map(d => d.type))]
            }, 'Libro de Validación');
        }

        const docDef1 = buildDocDefinition(packageDocs, opts);
        await new Promise((resolve, reject) => {
            try {
                // Si la generacion falla (imagen o fuente que pdfMake no puede leer) la promesa que devuelve el envoltorio rechaza: se
                // propaga, para que la pantalla no quede esperando para siempre.
                const r = pdfMake.createPdf(docDef1).getBuffer(() => resolve());
                if (r && typeof r.catch === 'function') r.catch(reject);
            } catch (e) { reject(e); }
        });

        // Diagnóstico: si el header dinámico no funciona, este log ayuda a ver
        // si pageBreakBefore registró capítulos. Si chapters === 0, pdfMake no
        // está invocando pageBreakBefore para los anchors de los dividers.
        const chapKeys = Object.keys(docDef1._chapterMap || {});
        console.info(`[book-builder] 1ra pasada · ${chapKeys.length} capítulo(s) registrados, ${Object.keys(docDef1._bluePages || {}).length} página(s) azul(es)`);

        // Re-renderizar pasando los mapas que se llenaron en la 1ra pasada
        const opts2 = Object.assign({}, opts, {
            _chapterMap: docDef1._chapterMap,
            _bluePages: docDef1._bluePages,
            _prelimPages: docDef1._prelimPages,
            _tocPage: docDef1._tocPage
        });
        const docDef = buildDocDefinition(packageDocs, opts2);

        const pkgCode = (packageDocs[0] && packageDocs[0].data && packageDocs[0].data.package && packageDocs[0].data.package.code) || 'PKG';
        const tomoSuffix = opts.tomo === 1 ? '_TomoI_Ciclo' : opts.tomo === 2 ? '_TomoII_Anexos' : '';
        const fileName = opts.fileName || `Libro_Validacion${tomoSuffix}_${pkgCode}_${fechaLocalISO(new Date())}.pdf`;

        return new Promise((resolve, reject) => {
            try {
                const pdfDoc = pdfMake.createPdf(docDef);
                if (opts.openInline && VS.bookPreview && typeof VS.bookPreview.openWithDocDef === 'function') {
                    // Preview inline: reusa el blob ya generado y abre iframe en el modal
                    const r1 = pdfDoc.getBlob(blob => {
                        VS.bookPreview.attachBlob(blob, fileName, { totalDocs: (opts._stats && opts._stats.totalDocs) }, opts);
                        resolve(blob);
                    });
                    if (r1 && typeof r1.catch === 'function') r1.catch(reject);
                } else if (opts.openInNewTab) {
                    pdfDoc.open();
                    resolve(null);
                } else {
                    const r2 = pdfDoc.download(fileName);
                    if (r2 && typeof r2.catch === 'function') r2.catch(reject);
                    const r3 = pdfDoc.getBlob(blob => resolve(blob));
                    if (r3 && typeof r3.catch === 'function') r3.catch(reject);
                }
            } catch (e) {
                reject(e);
            }
        });
    }

    // Estimar stats antes de generar (para mostrar al usuario).
    // sortPackageDocs ahora devuelve { tomo1, tomo2 } — los combinamos.
    function stats(packageDocs) {
        const { tomo1, tomo2 } = sortPackageDocs(packageDocs);
        const all = [...tomo1, ...tomo2];
        let firmas = 0;
        all.forEach(doc => {
            if (doc.type === 'LIBRO_FIRMAS') return;
            firmas += firmasDelDocumento(doc).length + firmasEtapasNcr(doc).length;
        });
        return {
            totalDocs: all.length,
            totalDocsTomo1: tomo1.length,
            totalDocsTomo2: tomo2.length,
            totalFirmas: firmas,
            docsPorTipo: all.reduce((acc, d) => { acc[d.type] = (acc[d.type] || 0) + 1; return acc; }, {})
        };
    }

    // ====================================================================
    // EXPORTS
    // ====================================================================
    VS.bookBuilder.generate = generate;
    VS.bookBuilder.buildDocDefinition = buildDocDefinition;
    VS.bookBuilder.stats = stats;
    VS.bookBuilder.PHASE_ORDER = PHASE_ORDER;
    VS.bookBuilder.PHASE_LABELS = PHASE_LABELS;
    VS.bookBuilder.sortPackageDocs = sortPackageDocs;
    VS.bookBuilder.resumirDictamenes = resumirDictamenes;
    VS.bookBuilder.firmasDelDocumento = firmasDelDocumento;

})(window);
