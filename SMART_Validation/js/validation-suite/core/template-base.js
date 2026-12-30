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
        let anterior = '';   // token anterior (sin espacios), para «CFR Part»
        return tokens.map(t => {
            if (/^\s+$/.test(t)) return t;
            const prev = anterior;
            anterior = t.replace(/[^A-Za-zÁÉÍÓÚÑ0-9]/g, '').toUpperCase();
            const upper = t.toUpperCase();
            if (SPANISH_STOPWORDS.has(upper)) {
                const lower = t.toLowerCase();
                if (isFirst) {
                    isFirst = false;
                    return lower.charAt(0).toUpperCase() + lower.slice(1);
                }
                return lower;
            }
            // Abreviaturas conocidas (Disp., N.º, 21 CFR Part 11): forma canonica, sin importar como vengan escritas
            const abrev = ABREVIATURAS[upper.replace(/[,;:)]+$/, '')];
            if (abrev && (abrev !== 'Part' || prev === 'CFR')) {
                isFirst = false;
                return abrev + t.slice(upper.replace(/[,;:)]+$/, '').length);
            }
            // Sigla o codigo con signos: PIC/S, ALCOA+, IQ/OQ/PQ, (FDA), SOP-ADM, ANMAT: ... Se conserva tal cual.
            if (esSigla(t)) {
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

    const ABREVIATURAS = { 'DISP.': 'Disp.', 'N.º': 'N.º', 'N.°': 'N.º', 'Nº': 'Nº', 'N°': 'Nº', 'PART': 'Part' };

    /** Una palabra TODA en mayusculas es sigla (y se conserva) si, sin los signos de los extremos ((FDA), ANMAT:), cada
     *  tramo separado por / . + - tiene de 2 a 6 letras (o digitos): FDA, PIC/S, ALCOA+, IQ/OQ/PQ, SOP-ADM, Q9(R1).
     *  Una palabra larga en mayusculas (VALIDACIÓN, VALIDACIÓN/VERIFICACIÓN) no es sigla: pasa a formato oracion. */
    function esSigla(t) {
        const nucleo = t.replace(/^[^A-Za-zÁÉÍÓÚÑ0-9]+|[^A-Za-zÁÉÍÓÚÑ0-9+]+$/g, '');
        if (!nucleo || /[a-záéíóúñ]/.test(nucleo) || !/[A-ZÁÉÍÓÚÑ]/.test(nucleo)) return false;
        const tramos = nucleo.split(/[\/.+\-()]+/).filter(Boolean);
        if (!tramos.length) return false;
        const letras = nucleo.replace(/[^A-ZÁÉÍÓÚÑ]/g, '').length;
        // una letra suelta ((R), A) no es sigla; con signos o digitos intermedios (S de PIC/S, Q9) se mira el conjunto
        if (letras < 2 && !(tramos.length > 1 || /\d/.test(nucleo))) return false;
        return tramos.every(x => /^[A-ZÁÉÍÓÚÑ0-9]{1,6}$/.test(x)) && (tramos.length > 1 || /^[A-ZÁÉÍÓÚÑ]{2,6}$/.test(tramos[0]) || /\d/.test(nucleo));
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
    // MARCA BLANCA Y LOGO
    //   Marca blanca = ningun logo (ni el de DRP ni el del cliente) y, como unica marca, un nombre en texto (puede estar vacio: entonces
    //   no se imprime nada). Se activa con data._marcaBlanca === true (+ data._marcaBlancaNombre) o con _partnerBranding.marcaBlanca
    //   (+ marcaBlancaNombre), que es como la entrega el gestor.
    //   Sin marca blanca, el logo de DRP de portada y encabezado es la marca vectorial del tema; solo un logo propio de la organizacion
    //   (configuracion del producto, ver setLogoDataUrl) lo reemplaza.
    // ====================================================================
    function marcaBlancaDe(data) {
        const d = data || {}, pb = d._partnerBranding || {};
        const activa = d._marcaBlanca === true || pb.marcaBlanca === true;
        const crudo = typeof d._marcaBlancaNombre === 'string' ? d._marcaBlancaNombre : (typeof pb.marcaBlancaNombre === 'string' ? pb.marcaBlancaNombre : '');
        return { activa: activa, nombre: activa ? crudo.trim() : '' };
    }
    // Autoria que llevan los metadatos del PDF (Libro y documento suelto): solo la marca, nunca personas ni texto del usuario.
    function autoriaPdf(marcaBlanca) {
        const autor = marcaBlanca ? 'Validation Suite' : 'DRP Assurance — Alfa';
        return { author: autor, creator: autor, producer: marcaBlanca ? 'Validation Suite' : 'DRP Assurance' };
    }
    function logoPrincipal() {
        return global.VS_LOGO_PROPIO === true && global.VS_LOGO_DATAURL ? global.VS_LOGO_DATAURL : TEMA.logoMarca();
    }

    // ====================================================================
    // PORTADA (PAGINA 1)
    //   logo, organizacion emisora (pkg.consultant), subtitulo, titulo ES y EN, banda marina con sistema y
    //   descripcion/version, tabla de datos. Todos los valores salen de VS.tema.portada.
    // ====================================================================
    function buildCoverPage(data) {
        const pkg = data.package || {};
        const doc = data.document || {};
        const sysVersion = pkg.systemVersion || '';
        // Marca de partner/cliente, opcional -- ver renderDocument() en document-renderer.js,
        // que la adjunta desde la configuración del proyecto antes de renderizar. Cuando no
        // hay partner el layout queda idéntico al de siempre (un solo logo, un solo nombre).
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;

        const subtitleParts = [];
        if (pkg.systemSubtitle) subtitleParts.push(pkg.systemSubtitle);
        if (sysVersion) subtitleParts.push(`Versión ${sysVersion}`);

        // pkg.consultant = firma consultora (DRP Assurance); pkg.client = organización cliente (va en tablas)
        const mb = marcaBlancaDe(data);
        return TEMA.portadaBloques({
            logos: mb.activa ? [] : branding ? [logoPrincipal(), branding.logo] : [logoPrincipal()],
            organizaciones: mb.activa ? (mb.nombre ? [mb.nombre] : [])
                : branding ? [pkg.consultant || 'DRP Assurance', branding.name] : [pkg.consultant || 'DRP Assurance'],
            subtitulo: pkg.qmsLabel || 'Sistema de Gestión de Calidad GxP',
            titulo: doc.titleEs || data.titleEs || '',
            tituloEn: doc.titleEn || data.titleEn || '',
            sistema: pkg.systemName || 'Sistema sin nombre',
            sistemaSub: subtitleParts.join(' — '),
            filasDatos: buildCoverMetadataRows(data)
        });
    }

    /**
     * Background callback para usar en docDefinition.background.
     * Dibuja el copyright al pie SOLO de la portada.
     */
    function buildBackground(data) {
        const pkg = data.package || {};
        const year = pkg.year || new Date().getFullYear();
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const mb = marcaBlancaDe(data);
        const company = mb.activa ? mb.nombre : (pkg.consultant || 'DRP Assurance') + (branding && branding.name ? ` / ${branding.name}` : '');
        return TEMA.copyrightPortada(TEMA.textoCopyright(year, company), PAGE_MARGINS);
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

        fields.forEach(f => {
            if (!f.value) return;
            const extra = {};
            if (f.bold) extra.bold = true;
            if (f.statusColor) {
                extra.color = getStatusColor(f.value);
                extra.bold = true;
            }
            rows.push(TEMA.filaDato(f.label, f.value, extra));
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

        // El Libro de Firmas es una proyección generada: no tiene historial de cambios ni matriz de
        // roles propios. Si vienen vacíos se omiten las secciones (nada de filas «Sin ... registrado»);
        // si ninguna tiene datos, no hay página 2.
        const esLibroFirmas = data && data.type === 'LIBRO_FIRMAS';
        const cambios = data.controlCambios || [];
        const ap = vsFilasAprobacion(data);
        const mostrarCambios = !(esLibroFirmas && cambios.length === 0);
        // La matriz solo se omite si tampoco hay cambios: el capitulo que arma el gestor siempre trae una fila de control de cambios
        // y conserva su matriz (aunque este vacia); el de Firmas trae las dos vacias.
        const mostrarMatriz = !(esLibroFirmas && ap.filas.length === 0 && cambios.length === 0);
        if (!mostrarCambios && !mostrarMatriz) return content;

        // ===== Seccion Control de Cambios =====
        if (mostrarCambios) {
        content.push(sectionTitle('CONTROL DE CAMBIOS'));

        // El Libro de Firmas es un registro que se genera, no un documento versionado: su control de cambios no lleva columna de version.
        const conVersion = data.type !== 'LIBRO_FIRMAS';
        const cambiosBody = [
            (conVersion ? [vsTh('Versión')] : []).concat([vsTh('Fecha'), vsTh('Autor'), vsTh('Descripción')])
        ];
        if (cambios.length === 0) {
            cambiosBody.push((conVersion ? [vsTd('—')] : []).concat([
                vsTd('—'),
                vsTd('—'),
                vsTd('Sin cambios registrados', { italics: true, color: VS_COLORS.neutral })
            ]));
        } else {
            cambios.forEach((c) => {
                cambiosBody.push((conVersion ? [vsTd(c.version || '—')] : []).concat([
                    vsTd(formatDateShort(c.fecha)),
                    vsTd(c.autor || '—'),
                    vsTd(c.descripcion || '—')
                ]));
            });
        }
        content.push({
            table: { widths: vsScaleWidths(conVersion ? [55, 70, 110, 280] : [70, 110, 335]), body: cambiosBody, dontBreakRows: true, headerRows: 1 },
            layout: TEMA.layout('estandar'),
            margin: [0, 0, 0, 10]
        });
        }

        // ===== Seccion Matriz de Aprobaciones =====
        // Es el único lugar del documento con los nombres de los aprobadores administrativos
        // (rol/nombre/fecha), separado de las firmas electrónicas reales del Libro de Firmas.
        if (mostrarMatriz) {
        content.push(sectionTitle('MATRIZ DE APROBACIONES', { marginTop: mostrarCambios ? 14 : 0 }));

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
            margin: [0, 0, 0, 0]
        });
        }

        content[content.length - 1].pageBreak = 'after';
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
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const mb = marcaBlancaDe(data);
        const company = mb.activa ? mb.nombre.toUpperCase() : (pkg.consultant || 'DRP Assurance').toUpperCase()
            + (branding && branding.name ? ` · ${branding.name.toUpperCase()}` : '');

        return TEMA.encabezadoPagina({
            logos: mb.activa ? [] : branding ? [logoPrincipal(), branding.logo] : [logoPrincipal()],
            organizacion: company,
            titulo: doc.headerTitle || doc.titleEs || '',
            codigo: getDocumentCode(data)
        });
    }

    function buildPageFooter(data, currentPage, totalPages) {
        if (currentPage === 1) return null;

        const pkg = data.package || {};
        const doc = data.document || {};
        const branding = data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const mb = marcaBlancaDe(data);
        const company = mb.activa ? mb.nombre : (pkg.consultant || 'DRP Assurance') + (branding && branding.name ? ` / ${branding.name}` : '');
        const docVersion = doc.version ? ` v${doc.version}` : '';

        // Numerar paginas excluyendo portada
        return TEMA.piePagina({
            anio: pkg.year || new Date().getFullYear(),
            organizacion: company,
            codigo: `${getDocumentCode(data)}${docVersion}`,
            pagina: currentPage - 1,
            total: totalPages - 1
        });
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

    function vsTh(text, opts) { return TEMA.th(text, opts); }

    function vsTd(text, opts) { return TEMA.td(text, opts); }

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

    // `propio` = true cuando es el logo que la organizacion cargo en la configuracion del producto: ese si reemplaza a la marca vectorial.
    function setLogoDataUrl(dataUrl, propio) {
        global.VS_LOGO_DATAURL = dataUrl;
        global.VS_LOGO_PROPIO = propio === true;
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
        autoriaPdf,
        getStatusColor,
        formatDateLong,
        formatDateShort,
        setLogoDataUrl,
        marcaBlancaDe,
        logoPrincipal,
        // Constantes
        tema: TEMA,
        VS_COLORS,
        PAGE_MARGINS,
        CONTENT_WIDTH
    };

})(window);
