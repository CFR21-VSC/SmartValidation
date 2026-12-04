/* ====================================================================
   VALIDATION SUITE — TEMPLATE BASE  (v1.1 — pulido)
   Componentes comunes a todos los documentos del paquete de validacion
   ==================================================================== */

(function (global) {
    'use strict';

    // ===== Tema (un solo lugar de estilos: core/tema-documentos.js) =====
    const TEMA = global.ValidationSuite && global.ValidationSuite.tema;
    if (!TEMA) { throw new Error('[template-base] tema-documentos.js no esta cargado (debe ir antes de template-base.js)'); }
    const TC = TEMA.color;
    const TS = TEMA.tamano;

    // ===== Paleta DRP =====
    // Alias historicos (los renderers usan C.primary, C.text...): todos salen del tema.
    const VS_COLORS = {
        primary: TC.primario,
        primaryDark: TC.primario,
        secondary: TC.secundario,
        accent: TC.ok,
        text: TC.texto,
        textSoft: TC.textoSuave,
        neutral: TC.textoTenue,
        border: TC.lineaPie,
        bgSoft: TC.fondoSuave,
        bgHeader: TC.primario,
        bgBlueLight: TC.separador,
        bgYellow: TC.fondoAviso,
        bgGreen: TC.fondoOk,
        bgRedSoft: TC.fondoError,
        white: TC.blanco,
        sevMenor: TC.error,
        sevMayor: TC.naranja,
        sevInfo: TC.secundario,
        statusApproved: TC.ok,
        statusDraft: TC.naranja,
        statusReview: TC.secundario
    };

    // A4 vertical. Margenes y ancho util salen del tema ([42,78,42,50] -> 511 pt utiles para tablas)
    const PAGE_MARGINS = TEMA.pagina.margenes;
    const CONTENT_WIDTH = TEMA.pagina.anchoTabla;

    /** Stopwords en español (artículos/preposiciones/conjunciones cortas).
     *  Cuando aparecen en mayúscula en un título, deben pasar a minúscula
     *  al aplicar formato oración (evita el caso "DE", "EL", "LA"). */
    const SPANISH_STOPWORDS = new Set([
        'DE', 'EL', 'LA', 'EN', 'CON', 'POR', 'SIN', 'AL', 'DEL', 'LOS', 'LAS',
        'UN', 'UNA', 'Y', 'O', 'A', 'ES', 'SE', 'LE', 'LO', 'SU', 'MI', 'TU',
        'SI', 'NO', 'PARA', 'ENTRE', 'SOBRE'
    ]);

    /** Sentence case con preservación de acrónimos/códigos.
     *  Reglas:
     *    - Palabras 2-6 chars todo mayúsculas (y no stopwords): se preservan (SAP, URS, IQ, FDA).
     *    - Códigos tipo URS-001, DRP-SIS-001: se preservan.
     *    - Stopwords ES en mayúscula: pasan a minúscula.
     *    - Resto: lowercase, con primera letra capitalizada si es el primer token. */
    function vsToSentenceCase(s) {
        if (!s || typeof s !== 'string') return s;
        const tokens = s.split(/(\s+)/);
        let isFirst = true;
        return tokens.map(t => {
            if (/^\s+$/.test(t)) return t;
            const upper = t.toUpperCase();
            if (SPANISH_STOPWORDS.has(upper)) {
                const lower = t.toLowerCase();
                if (isFirst) {
                    isFirst = false;
                    return lower.charAt(0).toUpperCase() + lower.slice(1);
                }
                return lower;
            }
            // Acrónimo: 2-6 letras todas mayúsculas
            if (/^[A-ZÁÉÍÓÚÑ]{2,6}$/.test(t)) {
                isFirst = false;
                return t;
            }
            // Código tipo URS-001, DRP-SIS-001
            if (/^[A-Z][A-Z0-9\-]*\d/.test(t)) {
                isFirst = false;
                return t;
            }
            const lower = t.toLowerCase();
            if (isFirst) {
                isFirst = false;
                return lower.charAt(0).toUpperCase() + lower.slice(1);
            }
            return lower;
        }).join('');
    }

    /** Aplica el casing apropiado según el patrón de numeración:
     *    "N. Texto"      → "N. TEXTO" (nivel 1, MAYÚSCULA)
     *    "N.N Texto"     → "N.N Texto" (subsección, formato oración)
     *    "N.N.N Texto"   → "N.N.N Texto" (sub-subsección, formato oración)
     *    "Texto suelto"  → sin cambios (títulos especiales como "PREFACIO")
     *  Si el título no calza con el patrón de numeración, se devuelve intacto. */
    function vsFormatTitleCasing(text) {
        if (!text || typeof text !== 'string') return text;
        const m = text.match(/^(\d+(?:\.\d+)+)\s+(.+)$/);
        if (m) {
            // Subsección (tiene al menos un punto): sentence case
            return m[1] + ' ' + vsToSentenceCase(m[2]);
        }
        const m1 = text.match(/^(\d+)\.\s+(.+)$/);
        if (m1) {
            // Nivel 1 (sólo un número y punto): MAYÚSCULA
            return m1[1] + '. ' + m1[2].toUpperCase();
        }
        return text;
    }

    /** Ancho (pt) que pueden sumar las columnas numericas de una tabla de nCols columnas para que, con el relleno
     *  de celda y las lineas verticales (0,6 pt cada una, nCols + 1) que pdfMake suma FUERA de los widths, la tabla
     *  termine justo en el margen derecho (CONTENT_WIDTH). */
    function vsAnchoDisponible(nCols, paddingPerCell) {
        const PAD = (typeof paddingPerCell === 'number') ? paddingPerCell : 12;
        return Math.floor(TEMA.pagina.anchoUtil - PAD * nCols - TEMA.grosorLinea * (nCols + 1));
    }

    /** Normaliza widths numéricos para que la tabla ocupe el ancho completo de la página.
     *  pdfMake agrega padding por celda y lineas FUERA de los widths:
     *    - vsTableLayout (regular): 6+6 = 12pt/celda → paddingPerCell omitido o 12
     *    - vsTableLayoutDense:      3+3 = 6pt/celda  → paddingPerCell = 6
     *    - vsBoxLayout:             sin relleno      → paddingPerCell = 0
     *  Siempre escala (sube o baja) para llenar el ancho disponible; el resto del redondeo va a la columna mas
     *  ancha, de modo que todas las tablas terminan en el mismo borde derecho.
     *  `minimos` (opcional): arreglo con el ancho minimo de cada columna (p. ej. el de su identificador mas largo).
     *  Arrays con '*' o 'auto' se devuelven intactos. */
    function vsScaleWidths(widths, paddingPerCell, minimos) {
        if (!Array.isArray(widths)) return widths;
        if (!widths.every(w => typeof w === 'number')) return widths;
        const MIN_COL   = 20;   // mínimo absoluto por columna (≈4 chars a 9pt)
        const nCols     = widths.length;
        const realLimit = vsAnchoDisponible(nCols, paddingPerCell);
        const sum       = widths.reduce((a, b) => a + b, 0);
        if (sum === 0) return widths;
        const mins = widths.map((_, i) => Math.max(MIN_COL, Math.ceil((minimos && minimos[i]) || 0)));

        // Escalar proporcionalmente
        const scale  = realLimit / sum;
        let scaled   = widths.map(w => Math.floor(w * scale));

        // Aplicar mínimo: si alguna columna quedó angosta, tomar el déficit de las más anchas
        let deficit = 0;
        scaled = scaled.map((w, i) => { if (w < mins[i]) { deficit += mins[i] - w; return mins[i]; } return w; });
        if (deficit > 0) {
            // Ordenar índices de más ancho a más angosto y descontar el déficit
            const order = scaled.map((w, i) => i).sort((a, b) => scaled[b] - scaled[a]);
            for (const i of order) {
                if (deficit <= 0) break;
                const give = Math.min(deficit, scaled[i] - mins[i]);
                scaled[i] -= give;
                deficit   -= give;
            }
        }
        // El sobrante del redondeo (si lo hay) va a la columna más ancha
        const resto = realLimit - scaled.reduce((a, b) => a + b, 0);
        if (resto > 0) {
            let imax = 0;
            scaled.forEach((w, i) => { if (w > scaled[imax]) imax = i; });
            scaled[imax] += resto;
        }
        return scaled;
    }

    // Identificador de documento GxP en una sola pieza (TC-OQ-029, URS-NF-001, RA-007, COMP-SW-01, GAP-001...)
    const RE_ID_GXP = /^[A-Z]{2,5}(-[A-Z0-9]{1,5}){0,3}-\d{2,4}$/;

    // Palabra suelta de encabezado de tabla ("Paso", "Valor", "Estado"): no deberia partirse en dos renglones
    const RE_PALABRA = /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9.]{3,14}$/;

    /** Ancho estimado (pt) de un texto en Roboto, a proposito un poco por encima del real (se prefiere sobrar). */
    function vsAnchoEstimado(texto, fontSize, bold) {
        let em = 0;
        for (const ch of String(texto)) {
            if (ch === '-') em += 0.33;
            else if (/[0-9]/.test(ch)) em += 0.58;
            else if (/[A-Z]/.test(ch)) em += 0.66;
            else em += 0.55;
        }
        return em * (fontSize || 10) * (bold ? 1.04 : 1);
    }

    /** Recorre el contenido pdfMake y, en cada tabla de anchos numericos, ensancha las columnas cuyo identificador
     *  (TC-OQ-029, URS-001...) o palabra de encabezado no entra en una sola linea, quitandoles el ancho a las columnas mas anchas. La suma de
     *  anchos no cambia: el borde derecho de la tabla queda donde estaba. Modifica el arbol en el lugar (se llama
     *  sobre el clon que usa renderDocument). */
    function vsAjustarColumnasId(nodos) {
        const MIN_COL = 24;
        const margenH = (m) => {
            if (m == null) return 0;
            if (typeof m === 'number') return m * 2;
            if (m.length === 4) return m[0] + m[2];
            if (m.length === 2) return m[0] * 2;
            return 0;
        };
        function ajustar(tabla) {
            const w = tabla.widths, body = tabla.body;
            if (!Array.isArray(w) || !Array.isArray(body) || !w.length) return;
            if (!w.every(x => typeof x === 'number' || x === '*')) return;
            const conEstrella = w.some(x => x === '*');
            const needId = w.map(() => 0), needHdr = w.map(() => 0);
            body.forEach((fila, r) => Array.isArray(fila) && fila.forEach((c, i) => {
                if (i >= w.length || c == null || (c.colSpan && c.colSpan > 1)) return;
                const t0 = typeof c === 'string' ? c : (typeof c.text === 'string' ? c.text : null);
                const t = t0 && t0.trim();
                if (!t) return;
                const e = () => vsAnchoEstimado(t, (c && c.fontSize) || TS.tabla, !!(c && c.bold)) + margenH(c && c.margin) + 1;
                // identificadores de hasta 12 caracteres en cualquier fila; en el encabezado, tambien palabras sueltas ("Paso")
                if (t.length <= 12 && RE_ID_GXP.test(t)) needId[i] = Math.max(needId[i], e());
                else if (r === 0 && RE_PALABRA.test(t)) needHdr[i] = Math.max(needHdr[i], e());
            }));
            const orig = w.map(x => (typeof x === 'number' ? x : 0));
            // Se atiende primero a los identificadores y despues a los encabezados; las columnas numericas pasan a
            // ensancharse a costa de la '*' (si la hay) o de las columnas mas anchas (sin bajar del 70 % de su ancho).
            function atender(need) {
                for (let i = 0; i < w.length; i++) {
                    if (typeof w[i] !== 'number') continue;
                    let falta = Math.ceil(need[i] - w[i]);
                    if (falta <= 0) continue;
                    if (conEstrella) { w[i] += falta; continue; }
                    const piso = (j) => Math.max(needId[j], need[j], MIN_COL, Math.floor(orig[j] * 0.7));
                    const donantes = w.map((_, j) => j).filter(j => j !== i).sort((a, b) => w[b] - w[a]);
                    for (const j of donantes) {
                        if (falta <= 0) break;
                        const da = Math.min(falta, Math.max(0, w[j] - piso(j)));
                        w[j] -= da; w[i] += da; falta -= da;
                    }
                }
            }
            atender(needId);
            atender(needHdr);
        }
        function recorrer(n) {
            if (n == null || typeof n !== 'object') return;
            if (Array.isArray(n)) { n.forEach(recorrer); return; }
            if (n.table && n.table.body) {
                ajustar(n.table);
                n.table.body.forEach(f => Array.isArray(f) && f.forEach(recorrer));
            }
            ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (Array.isArray(n[k])) recorrer(n[k]); });
        }
        recorrer(nodos);
        return nodos;
    }

    // ====================================================================
    // PORTADA (PAGINA 1)
    //   logo, organizacion emisora (pkg.consultant), subtitulo, titulo ES y EN, banda marina con sistema y
    //   descripcion/version, tabla de datos. Todos los valores salen de VS.tema.portada.
    // ====================================================================
    function buildCoverPage(data) {
        const pkg = data.package || {};
        const doc = data.document || {};
        const P = TEMA.portada;
        const sysName = pkg.systemName || 'Sistema sin nombre';
        const sysVersion = pkg.systemVersion || '';
        const titleEs = doc.titleEs || data.titleEs || '';
        const titleEn = doc.titleEn || data.titleEn || '';
        // Marca de partner/cliente, opcional -- ver renderDocument() en document-renderer.js,
        // que la adjunta desde la configuración del proyecto antes de renderizar. Cuando no
        // hay partner el layout queda idéntico al de siempre (un solo logo, un solo nombre).
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;

        const content = [];

        // ===== Logo(s) =====
        if (branding) {
            content.push({
                columns: [
                    {
                        width: '*',
                        stack: global.VS_LOGO_DATAURL
                            ? [{ image: global.VS_LOGO_DATAURL, width: P.logoAnchoDoble, alignment: 'center', margin: [0, 0, 0, 14] }]
                            : [{ text: '', margin: [0, 35, 0, 0] }]
                    },
                    {
                        width: '*',
                        stack: [{ image: branding.logo, width: P.logoAnchoDoble, alignment: 'center', margin: [0, 0, 0, 14] }]
                    }
                ]
            });
        } else if (global.VS_LOGO_DATAURL) {
            content.push({
                image: global.VS_LOGO_DATAURL,
                width: P.logoAncho,
                alignment: 'center',
                margin: [0, 0, 0, 14]
            });
        } else {
            content.push({ text: '', margin: [0, 50, 0, 0] });
        }

        // ===== Organizacion emisora =====
        // pkg.consultant = firma consultora (DRP Assurance); pkg.client = organización cliente (va en tablas)
        if (branding) {
            const orgCol = (texto) => ({
                width: '*',
                text: String(texto || '').toUpperCase(),
                fontSize: TS.h1 + 2,
                color: VS_COLORS.primary,
                alignment: 'center'
            });
            content.push({
                columns: [orgCol(pkg.consultant || 'DRP Assurance'), orgCol(branding.name)],
                margin: P.organizacion.margen
            });
        } else {
            content.push({
                text: (pkg.consultant || 'DRP Assurance').toUpperCase(),
                fontSize: P.organizacion.fontSize,
                color: VS_COLORS.primary,
                alignment: 'center',
                margin: P.organizacion.margen
            });
        }

        // ===== Subtítulo QMS entre dos filetes =====
        content.push(TEMA.filete({ x1: P.filete.x1, x2: P.filete.x2, grosor: P.filete.grosor }));
        content.push({
            text: pkg.qmsLabel || 'Sistema de Gestión de Calidad GxP',
            fontSize: P.subtitulo.fontSize,
            color: VS_COLORS.text,
            alignment: 'center',
            margin: P.subtitulo.margen
        });
        content.push(TEMA.filete({ x1: P.filete.x1, x2: P.filete.x2, grosor: P.filete.grosor }));

        // ===== Titulo principal del documento (ES) y subtitulo en ingles =====
        content.push({
            text: titleEs.toUpperCase(),
            fontSize: P.titulo.fontSize,
            color: VS_COLORS.primary,
            alignment: 'center',
            margin: P.titulo.margen
        });
        content.push({
            text: titleEn || '',
            fontSize: P.tituloEn.fontSize,
            italics: true,
            color: VS_COLORS.textSoft,
            alignment: 'center',
            margin: P.tituloEn.margen
        });

        // ===== Banda marina con sistema + descripcion / version =====
        const bannerStack = [
            { text: sysName, fontSize: P.banda.sistema, color: VS_COLORS.white, alignment: 'center' }
        ];
        const subtitleParts = [];
        if (pkg.systemSubtitle) subtitleParts.push(pkg.systemSubtitle);
        if (sysVersion) subtitleParts.push(`Versión ${sysVersion}`);
        if (subtitleParts.length > 0) {
            bannerStack.push({
                text: subtitleParts.join(' — '),
                fontSize: P.banda.descripcion,
                color: VS_COLORS.white,
                alignment: 'center',
                margin: [0, 6, 0, 0]
            });
        }
        content.push({
            table: {
                widths: ['*'],
                body: [[{ stack: bannerStack, fillColor: VS_COLORS.primary, margin: [0, 1, 0, 1], border: [false, false, false, false] }]]
            },
            layout: TEMA.layout('banda'),
            margin: P.banda.margen
        });

        // ===== Tabla de datos =====
        const metadataRows = buildCoverMetadataRows(data);
        if (metadataRows.length > 0) {
            content.push({
                table: {
                    // etiqueta fija + valor: ocupan todo el ancho (relleno de celda 4 + 4)
                    widths: vsScaleWidths([P.datos.anchoEtiqueta, 300], 8),
                    body: metadataRows,
                    dontBreakRows: true
                },
                layout: TEMA.layout('portadaDatos'),
                margin: [0, 0, 0, 0]
            });
        }

        // Forzar salto de pagina al final de la portada
        // (el copyright de portada lo dibuja el callback `background` del docDefinition)
        content.push({ text: '', pageBreak: 'after' });

        return content;
    }

    /**
     * Background callback para usar en docDefinition.background.
     * Dibuja el copyright al pie SOLO de la portada.
     */
    function buildBackground(data) {
        const pkg = data.package || {};
        const year = pkg.year || new Date().getFullYear();
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const company = (pkg.consultant || 'DRP Assurance') + (branding && branding.name ? ` / ${branding.name}` : '');
        const text = `© ${year} ${company} — Documento Controlado — Distribución Restringida`;

        return function (currentPage, pageSize) {
            if (currentPage !== 1) return null;
            return {
                text: text,
                fontSize: TEMA.pie.portada.fontSize,
                italics: true,
                color: TC.pie,
                alignment: 'center',
                absolutePosition: { x: 0, y: pageSize.height - 36 },
                margin: [PAGE_MARGINS[0], 0, PAGE_MARGINS[2], 0]
            };
        };
    }

    function buildCoverMetadataRows(data) {
        const pkg = data.package || {};
        const doc = data.document || {};
        const rows = [];

        const fields = [
            { label: 'Código del Documento', value: getDocumentCode(data) },
            { label: 'Código de Inventario', value: pkg.code },
            { label: 'Versión', value: doc.version },
            { label: 'Fecha de Emisión', value: formatDateLong(doc.issueDate) },
            { label: 'Estado', value: doc.status, statusColor: true },
            { label: 'Process Owner', value: doc.processOwner },
            { label: 'Organización', value: pkg.client },
            { label: 'Categoría GAMP', value: doc.gampCategory, bold: true },
            { label: 'Marco Normativo', value: doc.normativeFramework }
        ];

        // Permitir campos extras especificos del tipo de documento
        // (ej. VP: 'Documento base (HLRA)', 'Tipo de Validación')
        if (doc.extras && typeof doc.extras === 'object') {
            Object.keys(doc.extras).forEach(key => {
                fields.push({ label: key, value: doc.extras[key] });
            });
        }

        const fs = TEMA.portada.datos.fontSize;
        fields.forEach(f => {
            if (!f.value) return;
            const labelCell = { text: f.label, fontSize: fs, bold: true, color: VS_COLORS.text, alignment: 'center' };
            const valueCell = { text: f.value, fontSize: fs, color: VS_COLORS.text, alignment: 'center' };
            if (f.bold) valueCell.bold = true;
            if (f.statusColor) {
                valueCell.color = getStatusColor(f.value);
                valueCell.bold = true;
            }
            rows.push([labelCell, valueCell]);
        });

        return rows;
    }

    // ====================================================================
    // PAGINA 2 — CONTROL DE CAMBIOS + MATRIZ DE APROBACIONES
    // La matriz (Rol / Nombre / Fecha) se dibuja con los datos de aprobadores que ya maneja el producto
    // (data.matrizAprobaciones) y, cuando el documento trae firmas electronicas selladas (data._sealedSigners,
    // Suite de Firmas), suma la columna "Firma" con la firma de cada firmante y agrega a quien firmo y no figuraba.
    // Sin firmas selladas queda exactamente la matriz del formato (sin columna de firma).
    // ====================================================================
    function _normNombre(s) { return String(s == null ? '' : s).trim().toLowerCase(); }
    function _fechaEpoch(t) {
        const n = Number(t);
        if (!isFinite(n) || n <= 0) return '';
        try { return new Date(n * 1000).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' }); } catch (e) { return ''; }
    }

    /** Filas de la matriz de aprobaciones: [{rol, nombre, fecha, firma}] (firma = texto de la firma o ''). */
    function vsFilasAprobacion(data) {
        const matriz = Array.isArray(data.matrizAprobaciones) ? data.matrizAprobaciones : [];
        const firmantes = (Array.isArray(data._sealedSigners) ? data._sealedSigners : []).filter(Boolean);
        const usados = new Set();
        const filas = matriz.map(m => {
            const nombre = m && m.nombre;
            const i = firmantes.findIndex((f, k) => !usados.has(k) && nombre &&
                (_normNombre(f.display_name) === _normNombre(nombre) || _normNombre(f.username) === _normNombre(nombre)));
            let firma = '';
            if (i >= 0) { usados.add(i); firma = firmantes[i].signature_name || firmantes[i].display_name || firmantes[i].username || ''; }
            return { rol: m && m.rol, nombre: nombre, fecha: m && m.fecha, firma: firma };
        });
        firmantes.forEach((f, k) => {
            if (usados.has(k)) return;
            const nombre = f.display_name || f.username || '';
            filas.push({ rol: f.role_label || '', nombre: nombre, fecha: _fechaEpoch(f.signed_at), firma: f.signature_name || nombre });
        });
        return { filas: filas, conFirma: firmantes.length > 0 };
    }

    function buildControlAndApprovalsPage(data) {
        const content = [];

        // ===== Seccion Control de Cambios =====
        content.push(sectionTitle('CONTROL DE CAMBIOS'));

        const cambios = data.controlCambios || [];
        const cambiosBody = [
            [vsTh('Versión'), vsTh('Fecha'), vsTh('Autor'), vsTh('Descripción')]
        ];
        if (cambios.length === 0) {
            cambiosBody.push([
                vsTd('—'),
                vsTd('—'),
                vsTd('—'),
                vsTd('Sin cambios registrados', { italics: true, color: VS_COLORS.neutral })
            ]);
        } else {
            cambios.forEach((c) => {
                cambiosBody.push([
                    vsTd(c.version || '—'),
                    vsTd(formatDateShort(c.fecha)),
                    vsTd(c.autor || '—'),
                    vsTd(c.descripcion || '—')
                ]);
            });
        }
        content.push({
            table: { widths: vsScaleWidths([55, 70, 110, 280]), body: cambiosBody, dontBreakRows: true, headerRows: 1 },
            layout: TEMA.layout('estandar'),
            margin: [0, 0, 0, 10]
        });

        // ===== Seccion Matriz de Aprobaciones =====
        // Es el único lugar del documento con los nombres de los aprobadores administrativos
        // (rol/nombre/fecha), separado de las firmas electrónicas reales del Libro de Firmas.
        content.push(sectionTitle('MATRIZ DE APROBACIONES', { marginTop: 14 }));

        const ap = vsFilasAprobacion(data);
        const matrizBody = [
            ap.conFirma ? [vsTh('Rol'), vsTh('Nombre'), vsTh('Fecha'), vsTh('Firma')] : [vsTh('Rol'), vsTh('Nombre'), vsTh('Fecha')]
        ];
        if (ap.filas.length === 0) {
            matrizBody.push([
                vsTd('—'),
                vsTd('Sin matriz de aprobaciones registrada', { italics: true, color: VS_COLORS.neutral }),
                vsTd('—')
            ]);
        } else {
            ap.filas.forEach((m) => {
                const fila = [
                    vsTd(m.rol || '—'),
                    vsTd(m.nombre || '—'),
                    vsTd(formatDateShort(m.fecha) || '—')
                ];
                if (ap.conFirma) {
                    fila.push(m.firma
                        ? vsTd(m.firma, { font: TEMA.fuenteFirma, fontSize: TS.sub + 2.5, color: VS_COLORS.primary })
                        : vsTd('—'));
                }
                matrizBody.push(fila);
            });
        }
        content.push({
            table: { widths: vsScaleWidths(ap.conFirma ? [140, 140, 75, 120] : [200, 200, 115]), body: matrizBody, dontBreakRows: true, headerRows: 1 },
            layout: TEMA.layout('estandar'),
            margin: [0, 0, 0, 0],
            pageBreak: 'after'
        });

        return content;
    }


    // ====================================================================
    // HEADER / FOOTER POR PAGINA
    //   Encabezado: logo, organizacion, nombre del documento, codigo. Pie: (c) anio organizacion, codigo + version,
    //   "Pagina X de N" sin contar la portada.
    // ====================================================================
    function buildPageHeader(data, currentPage, totalPages) {
        if (currentPage === 1) return null;

        const pkg = data.package || {};
        const doc = data.document || {};
        const H = TEMA.encabezado;
        const titleShort = doc.headerTitle || doc.titleEs || '';
        const docCode = getDocumentCode(data);
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const company = (pkg.consultant || 'DRP Assurance').toUpperCase()
            + (branding && branding.name ? ` · ${branding.name.toUpperCase()}` : '');

        return {
            margin: H.margen,
            stack: [
                {
                    columns: [
                        // Logo(s) izq -- uno solo, o dos lado a lado con partner
                        branding
                            ? {
                                width: H.logoAncho * 2 + 8,
                                columns: [
                                    global.VS_LOGO_DATAURL
                                        ? { image: global.VS_LOGO_DATAURL, width: H.logoAncho, alignment: 'left' }
                                        : { text: '', width: H.logoAncho },
                                    { image: branding.logo, width: H.logoAncho, alignment: 'left', margin: [4, 0, 0, 0] }
                                ]
                            }
                            : (global.VS_LOGO_DATAURL
                                ? { image: global.VS_LOGO_DATAURL, width: H.logoAncho, alignment: 'left' }
                                : { text: '', width: H.logoAncho }),
                        // Centro: empresa(s) + titulo doc
                        {
                            stack: [
                                { text: company, fontSize: H.organizacion.fontSize, color: VS_COLORS.primary, alignment: 'center' },
                                { text: titleShort, fontSize: H.titulo.fontSize, color: TC.textoTenue, alignment: 'center', margin: [0, 2, 0, 0] }
                            ],
                            width: '*'
                        },
                        // Codigo doc der
                        {
                            text: docCode,
                            fontSize: H.codigo.fontSize,
                            color: VS_COLORS.primary,
                            alignment: 'right',
                            width: H.codigo.ancho,
                            margin: [0, 5, 0, 0]
                        }
                    ]
                },
                // Linea inferior
                {
                    canvas: [{ type: 'line', x1: 0, y1: 5, x2: TEMA.pagina.anchoUtil, y2: 5, lineWidth: H.filete.grosor, lineColor: VS_COLORS.primary }]
                }
            ]
        };
    }

    function buildPageFooter(data, currentPage, totalPages) {
        if (currentPage === 1) return null;

        const pkg = data.package || {};
        const doc = data.document || {};
        const F = TEMA.pie;
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const company = (pkg.consultant || 'DRP Assurance') + (branding && branding.name ? ` / ${branding.name}` : '');
        const docCode = getDocumentCode(data);
        const docVersion = doc.version ? ` v${doc.version}` : '';
        const year = pkg.year || new Date().getFullYear();
        // Numerar paginas excluyendo portada
        const visiblePage = currentPage - 1;
        const visibleTotal = totalPages - 1;

        return {
            margin: F.margen,
            stack: [
                { canvas: [{ type: 'line', x1: 0, y1: 0, x2: TEMA.pagina.anchoUtil, y2: 0, lineWidth: F.filete.grosor, lineColor: F.filete.color }] },
                {
                    columns: [
                        { text: `© ${year} ${company}`, fontSize: F.fontSize, color: TC.textoTenue, width: '*' },
                        { text: `${docCode}${docVersion}`, fontSize: F.fontSize, color: TC.textoTenue, width: 'auto', alignment: 'center' },
                        { text: `Página ${visiblePage} de ${visibleTotal}`, fontSize: F.fontSize, color: TC.textoTenue, width: '*', alignment: 'right' }
                    ],
                    margin: [0, 5, 0, 0]
                }
            ]
        };
    }

    // ====================================================================
    // HELPERS COMPARTIDOS (exportados para que los renderers los usen)
    // ====================================================================

    /** Titulo de seccion (h1 del tema) con linea inferior.
     *  Aplica casing automático: "N. Foo" → "N. FOO"; "N.N Foo" → "N.N Foo".
     *  `opts.marginTop` 0 = primer titulo de la pagina; cualquier otro valor mayor a 0 = separacion estandar del tema. */
    function sectionTitle(text, opts) {
        opts = opts || {};
        const sup = opts.marginTop === 0 ? 0 : 14;
        return TEMA.h1(vsFormatTitleCasing(text), { margenSuperior: sup, fontSize: opts.fontSize });
    }

    /** Codigo del documento: TIPO-CODIGO_PAQUETE */
    function getDocumentCode(data) {
        if (data.document && data.document.code) return data.document.code;
        const type = data.type || (data.document && data.document.type) || 'DOC';
        const pkgCode = data.package && data.package.code ? data.package.code : 'XXX-001';
        return `${type}-${pkgCode}`;
    }

    /** Layout estandar de tabla (tema: 'estandar'): grilla fina, relleno 6 por lado */
    function vsTableLayout() { return TEMA.layout('estandar'); }

    /** Layout para tablas de 6 y 7 columnas (tema: 'media'): relleno 4 por lado. */
    function vsTableLayoutMedia() { return TEMA.layout('media'); }

    /** Layout denso (tema: 'densa'): relleno lateral chico (3) para tablas de 8 o mas columnas
     *  como las matrices FMEA del RA y la matriz de componentes del IRA.
     *  Reduce el padding extra que pdfMake suma fuera de los widths. */
    function vsTableLayoutDense() { return TEMA.layout('densa'); }

    /** Layout de las cajas de datos (tema: 'portadaDatos'). */
    function vsBoxLayout() { return TEMA.layout('portadaDatos'); }

    function vsTh(text, opts) {
        return Object.assign({
            text: text,
            fontSize: TS.tabla,
            bold: true,
            color: TC.blanco,
            fillColor: TC.primario,
            margin: TEMA.celda.margen,
            alignment: opts && opts.alignment ? opts.alignment : 'left',
            lineHeight: 1,
            noWrap: false
        }, opts || {});
    }

    function vsTd(text, opts) {
        return Object.assign({
            text: text,
            fontSize: TS.tabla,
            color: TC.texto,
            margin: TEMA.celda.margen,
            noWrap: false,
            lineHeight: TEMA.celda.lineHeight
        }, opts || {});
    }

    function getStatusColor(status) {
        return TEMA.colorEstadoDocumento(status);
    }

    // Parser de fechas en español: "ago-2026", "ago 2026", "agosto 2026",
    // "01-ago-2026", "01 ago 2026". Devuelve Date o null.
    const _MESES_ES = {
        ene:0,enero:0, feb:1,febrero:1, mar:2,marzo:2, abr:3,abril:3,
        may:4,mayo:4,  jun:5,junio:5,   jul:6,julio:6,  ago:7,agosto:7,
        sep:8,septiembre:8,oct:9,octubre:9,nov:10,noviembre:10,dic:11,diciembre:11
    };
    function _parseEsDate(s) {
        if (typeof s !== 'string') return null;
        const t = s.trim().toLowerCase();
        // "ago-2026" / "ago 2026" / "agosto 2026"
        let m = t.match(/^([a-záéíóúñ]+)[\s\-.](\d{4})$/);
        if (m && _MESES_ES[m[1]] !== undefined)
            return new Date(parseInt(m[2]), _MESES_ES[m[1]], 1);
        // "01-ago-2026" / "01 ago 2026" / "01/ago/2026"
        m = t.match(/^(\d{1,2})[\s\-./]([a-záéíóúñ]+)[\s\-./](\d{4})$/);
        if (m && _MESES_ES[m[2]] !== undefined)
            return new Date(parseInt(m[3]), _MESES_ES[m[2]], parseInt(m[1]));
        return null;
    }

    function formatDateLong(d) {
        if (!d) return '';
        if (typeof d === 'string') {
            const parsed = _parseEsDate(d);
            if (parsed) return parsed.toLocaleDateString('es-AR', { day: '2-digit', month: 'long', year: 'numeric' });
            if (/^[A-Za-záéíóúñ]/.test(d)) return d;
        }
        try {
            const date = new Date(d);
            if (isNaN(date.getTime())) return String(d);
            return date.toLocaleDateString('es-AR', { day: '2-digit', month: 'long', year: 'numeric' });
        } catch (e) { return String(d); }
    }

    function formatDateShort(d) {
        if (!d) return '';
        if (typeof d === 'string') {
            if (/^\d{2}\/\d{2}\/\d{4}$/.test(d)) return d;
            const parsed = _parseEsDate(d);
            if (parsed) return parsed.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
            if (/^[A-Za-záéíóúñ]/.test(d)) return d;
        }
        try {
            const date = new Date(d);
            if (isNaN(date.getTime())) return String(d);
            return date.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
        } catch (e) { return String(d); }
    }

    function setLogoDataUrl(dataUrl) {
        global.VS_LOGO_DATAURL = dataUrl;
    }

    // ===== Exportar al global =====
    global.ValidationSuite = global.ValidationSuite || {};
    global.ValidationSuite.templateBase = {
        // Renderers principales
        buildCoverPage,
        buildControlAndApprovalsPage,
        buildPageHeader,
        buildPageFooter,
        buildBackground,
        // Helpers para renderers especificos
        sectionTitle,
        vsTableLayout,
        vsTableLayoutMedia,
        vsTableLayoutDense,
        vsBoxLayout,
        vsFilasAprobacion,
        vsTh,
        vsTd,
        vsScaleWidths,
        vsAnchoDisponible,
        vsAjustarColumnasId,
        vsFormatTitleCasing,
        vsToSentenceCase,
        getDocumentCode,
        getStatusColor,
        formatDateLong,
        formatDateShort,
        setLogoDataUrl,
        // Constantes
        tema: TEMA,
        VS_COLORS,
        PAGE_MARGINS,
        CONTENT_WIDTH
    };

})(window);
