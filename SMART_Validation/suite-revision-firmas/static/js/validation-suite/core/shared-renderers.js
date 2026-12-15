/* ====================================================================
   VALIDATION SUITE — SHARED SECTION RENDERERS
   Tipos de seccion comunes a todos los documentos del paquete
   (HLRA, VP, URS, FRS, DS, RA, etc.).

   Tipos exportados (en ValidationSuite.shared):
   - renderTexto                : Parrafo simple con bloques (subtitulo+texto+bullets)
   - renderIncluidoExcluido     : Bloque "Incluido / Excluido" con bullets
   - renderTabla                : Tabla generica con columnas variables
                                  Soporta bullets en celdas via objeto { bullets: [...] }
   - renderTablaInfo            : Tabla key/value (Campo | Valor)
   - renderCajaConclusion       : Caja con borde para parrafos finales
   - renderSubseccion           : Sub-titulo numerado (8.1, 8.2) con linea fina
   - renderCajaNota             : Callout amarillo italic (notas de aclaracion)
   - renderCajaJustificacion    : Caja con titulo destacado para justificaciones (PQ No Aplica)
   - renderCajaCriterio         : Banner verde con titulo (criterios de aprobacion)
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    VS.shared = VS.shared || {};
    // Estilos: todo sale de VS.tema (core/tema-documentos.js)
    const T = VS.tema;
    const TC = T.color;
    const TS = T.tamano;

    // ====================================================================
    // NUMERACIÓN DE SECCIONES (helper compartido)
    //
    // Devuelve una función-counter que cada renderer invoca al iterar.
    // Reglas:
    //   - sec.numero === <int>  → usa ese (sincroniza el counter interno)
    //   - sec.numero === null   → título sin número (caja interna con label)
    //   - sec.tipo === 'subseccion' → NO consume contador (su título trae "X.Y")
    //   - sin titulo            → NO consume contador (tablas hijas sin head)
    //   - default               → counter++
    //
    // Uso típico en cada renderer:
    //   const numberer = VS.shared.createSectionNumberer();
    //   secciones.forEach((sec, idx) => {
    //       const num = numberer(sec);
    //       // ... usar num en lugar de idx+1 ...
    //   });
    // ====================================================================
    // VOCABULARIO CANÓNICO — ESCALAS DE SEVERIDAD
    //
    // El paquete documental maneja DOS escalas conceptualmente distintas
    // que NO deben confundirse:
    //
    // ── ESCALA A — Clasificación formal (4 niveles, género femenino) ──
    //   CRÍTICA / MAYOR / MENOR / OBSERVACIÓN
    //   Uso: NCR (clasificación de no-conformidad), VSR (criticidad),
    //        HLRA (severidad del gap identificado).
    //   Origen: convención pharma estándar para clasificar desvíos
    //           regulatorios (ICH Q9 → criticidad de NCs).
    //
    // ── ESCALA B — Intensidad de prioridad (4 niveles, género masculino) ──
    //   CRÍTICO / ALTO / MEDIO / BAJO
    //   Uso: MTR (priorización de trazabilidad), IOQ/VSR (severidad
    //        de impacto de TC), riesgos residuales numéricos.
    //   Origen: escala de intensidad (impacto × probabilidad).
    //
    // RRM usa labels COMPUESTOS ("GAP Mayor", "NC Menor") intencionalmente
    // para distinguir entre GAP (incumplimiento documentado) y NC (no
    // conformidad de ejecución) — no es una tercera escala, es un prefijo
    // semántico sobre Escala A.
    //
    // RA/IRA usan numérico S/P/D/RR (FMEA puro, sin labels).
    //
    // Convención: TODO en mayúscula al persistir en JSON.
    // ====================================================================

    // ====================================================================
    // NORMALIZADOR DE ESTADOS DE TC
    // Vocabulario canónico: 'pass' | 'fail' | 'obs' | 'na' | 'pendiente'
    // Acepta variantes ES/EN históricas para retro-compatibilidad con
    // fixtures legacy (PASA, NO PASA, PASA CON OBSERVACIONES, etc.).
    // Antes existían 3 copias idénticas en iiq.js / ioq.js / ipq.js.
    // ====================================================================
    VS.shared.normalizarEstadoTC = function (estado) {
        // Sin acentos y sin punto final; mismas equivalencias inequivocas que _pdfResultadoNorm (pdf-exportacion.js).
        const e = String(estado == null ? '' : estado).normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase().replace(/\s+/g, ' ').trim().replace(/\.$/, '').trim();
        if (e === 'PASS' || e === 'PASA' || e === 'PASO' || e === 'OK') return 'pass';
        if (e === 'FAIL' || e === 'NO PASA' || e === 'NO PASO' || e === 'NOK' || e === 'FALLA' || e === 'FALLO' || e === 'NO CUMPLE') return 'fail';
        if (e === 'OBS' || e === 'PASS_OBS' || e === 'PASA CON OBSERVACIONES' || e === 'PASA CON OBSERVACION' || e === 'PASA CON OBS' || e === 'OBSERVACION' || e === 'OBSERVACIONES') return 'obs';
        if (e === 'NA' || e === 'N/A' || e === 'NO APLICA') return 'na';
        return 'pendiente';
    };

    // ====================================================================
    // NORMALIZADOR DE SEVERIDAD DE GAP (Escala A)
    // Vocabulario canonico: CRITICA / MAYOR / MENOR / OBSERVACION.
    //
    // El mapa de colores de hlra.js solo conocia 'menor'/'mayor'/'critico'/
    // 'info' en minuscula. Los DOS valores canonicos que no coincidian
    // -CRITICA (femenino y con acento) y OBSERVACION- caian al color por
    // defecto, que es el de MENOR, sin avisar: un gap CRITICA se dibujaba
    // igual que uno menor. Medido en review-documentos/severidad-gap-probe.cjs.
    //
    // Se aceptan las formas historicas que ya estan en los documentos
    // ('critico', 'info', minusculas) para no invalidar lo ya escrito.
    // ====================================================================
    VS.shared.normalizarSeveridadGap = function (sev) {
        const s = String(sev || '').normalize('NFD').replace(/[̀-ͯ]/g, '')
            .trim().toLowerCase();
        if (s === 'critica' || s === 'critico') return 'critica';
        if (s === 'mayor') return 'mayor';
        if (s === 'menor') return 'menor';
        if (s === 'observacion' || s === 'info') return 'observacion';
        return '';        // desconocido: lo resuelve quien llama, sin inventar
    };

    // ====================================================================
    VS.shared.createSectionNumberer = function () {
        let counter = 0;
        return function (sec) {
            if (!sec) return null;
            if (typeof sec.numero === 'number') {
                counter = sec.numero;
                return sec.numero;
            }
            if (sec.tipo === 'subseccion') return null;
            if (Object.prototype.hasOwnProperty.call(sec, 'numero') && sec.numero === null) return null;
            if (sec.titulo) {
                counter++;
                return counter;
            }
            return null;
        };
    };

    // ====================================================================
    // TEXTO
    // ====================================================================
    VS.shared.renderTexto = function (sec, tb) {
        const out = [];
        const bloques = sec.bloques || [{ texto: sec.contenido || sec.texto || '' }];
        bloques.forEach(b => {
            if (b.subtitulo) {
                out.push(T.h2(b.subtitulo, { margenSuperior: 4 }));
            }
            if (b.texto) {
                out.push({
                    text: b.texto,
                    fontSize: T.parrafo.fontSize,
                    color: tb.VS_COLORS.text,
                    alignment: 'justify',
                    lineHeight: T.parrafo.lineHeight,
                    margin: T.parrafo.margen
                });
            }
            if (b.bullets && b.bullets.length > 0) {
                out.push({
                    ul: b.bullets.map(t => ({ text: t, fontSize: TS.cuerpo, color: tb.VS_COLORS.text })),
                    lineHeight: 1.3,
                    margin: [6, 2, 0, 8]
                });
            }
        });
        return out;
    };

    // ====================================================================
    // INCLUIDO / EXCLUIDO
    // ====================================================================
    VS.shared.renderIncluidoExcluido = function (sec, tb) {
        const out = [];
        const C = tb.VS_COLORS;

        if (sec.incluido) {
            if (sec.subIncluido) {
                out.push(T.h2(sec.subIncluido, { margenSuperior: 0 }));
            }
            out.push({
                ul: sec.incluido.map(t => ({ text: t, fontSize: TS.cuerpo })),
                color: C.text,
                lineHeight: 1.3,
                margin: [6, 2, 0, 10]
            });
        }
        if (sec.excluido) {
            if (sec.subExcluido) {
                out.push(T.h2(sec.subExcluido, { margenSuperior: 0 }));
            }
            out.push({
                ul: sec.excluido.map(t => ({ text: t, fontSize: TS.cuerpo })),
                color: C.text,
                lineHeight: 1.3,
                margin: [6, 2, 0, 10]
            });
        }
        return out;
    };

    // ====================================================================
    // TABLA (generica) — soporta bullets en celdas
    // ====================================================================
    /**
     * Convierte una celda del JSON a un objeto pdfMake.
     * Soporta:
     *   - String simple: "texto"
     *   - Objeto { text, ... }: texto con override de estilo
     *   - Objeto { bullets: ["a","b"] }: lista de bullets dentro de la celda
     *   - Objeto { stack: [...] }: stack pdfMake directo
     */
    // Detecta si un texto debe tener noWrap=true para evitar quiebres en / o -
    // Aplica a: valores cortos sin espacios (SI, NO, N/A, M, D, ALTO, BAJO, MEDIO)
    // y patrones de fecha (DD/MM/YYYY, YYYY-MM-DD) que pdfMake rompe en la barra
    function _cellNoWrap(text) {
        const t = (text || '').trim();
        if (!t || t === '—') return false;
        if (/^\d{2}\/\d{2}\/\d{4}$/.test(t) || /^\d{4}-\d{2}-\d{2}$/.test(t)) return true;
        return t.length <= 6 && !t.includes(' ');
    }

    function buildCell(cell, baseStyle, tb) {
        const C = tb.VS_COLORS;

        if (cell == null) {
            return tb.vsTd('—', baseStyle);
        }

        if (typeof cell === 'object' && !Array.isArray(cell)) {
            // Bullets dentro de celda
            if (Array.isArray(cell.bullets)) {
                return {
                    stack: [
                        cell.text ? { text: cell.text, fontSize: baseStyle.fontSize, color: C.text, margin: [0, 0, 0, 4] } : null,
                        {
                            ul: cell.bullets.map(b => ({
                                text: typeof b === 'string' ? b : (b.text || ''),
                                fontSize: baseStyle.fontSize,
                                color: C.text
                            })),
                            margin: [0, 0, 0, 0]
                        }
                    ].filter(Boolean),
                    fillColor: baseStyle.fillColor,
                    margin: baseStyle.margin || T.celda.margen
                };
            }
            // Stack directo
            if (Array.isArray(cell.stack)) {
                return Object.assign({}, baseStyle, cell);
            }
            // Objeto con text + override: auto-noWrap si no fue explicitado
            const merged = Object.assign({}, baseStyle, cell);
            if (cell.noWrap === undefined) merged.noWrap = _cellNoWrap(cell.text || '');
            // El texto que ES un estado (PASS, FAIL, N/A, CUMPLE, ALTO...) se colorea solo, salvo que la celda traiga su color
            if (cell.color === undefined) Object.assign(merged, T.estado(cell.text) || {});
            return tb.vsTd(cell.text || '—', merged);
        }

        const str = String(cell || '—');
        const style = Object.assign({}, baseStyle, T.estado(str) || {}, _cellNoWrap(str) ? { noWrap: true } : {});
        return tb.vsTd(str, style);
    }

    // ── Auto-width heurístico para tablas GxP ─────────────────────────
    // Asigna anchos según semántica de columna cuando la IA no especifica widths.
    // Estrategia: columnas codificadas (N°, Aplica, Estado) → fijas angostas;
    // columnas de texto libre (Descripción, Observaciones) → flexibles ('*');
    // el resto → ancho medio fijo. Los '*' se reparten el espacio sobrante.
    function _autoWidthsGxP(cols) {
        // Muy angosta: secuenciales, flags Sí/No, identificadores de 1-2 chars
        const RE_TINY   = /^(n[°º.#\s]?$|#$|item$|ítem$|num$|nro$|ord$|punto$|punt[.]?$|p\b$|g\b$|i\b$|t\b$|v\b$|sí$|si$|no$|pq$|oq$|iq$|pq\b|oq\b|iq\b)/i;
        // Angosta: estado, aplica, tipo, fecha, nivel, criticidad (contiene keyword al inicio)
        const RE_NARROW = /^(aplica|apl[.\s]|estado|fase|tipo|categ|nivel|crit|prior|fecha|vers|cumpl|prob|sever|puntaje|score|calif|clase|frec|calific)/i;
        // Ancha: texto libre (descripción, observaciones, controles, justificación...)
        const RE_WIDE   = /^(descrip|observ|control[es\s/]|medida|acci[oó]n|justif|comentar|conclus|criter|requisito\s+normat|especif|alcance|detall|eviden|mitig|acept|result.*detall|normat)/i;
        // Media: referencias cruzadas, IDs, códigos compuestos
        const RE_MED    = /^(urs|frs|ds\b|ra\b|tc\b|ref|comp|sist|mod|verif|ctrl|control\b|caso|hallaz|causa|norma|vincul|requisito\b)/i;

        return cols.map(col => {
            // Limpiar el nombre de columna para matching
            const raw = (col || '').trim().toLowerCase();
            const clean = raw.replace(/[^a-záéíóúñ\s]/gi, ' ').trim();
            if (RE_TINY.test(raw) || RE_TINY.test(clean))     return 22;
            if (RE_NARROW.test(raw) || RE_NARROW.test(clean)) return 40;
            if (RE_WIDE.test(raw) || RE_WIDE.test(clean))     return '*';
            if (RE_MED.test(raw) || RE_MED.test(clean))       return 58;
            // Fallback: longitud del encabezado limpio
            const len = clean.replace(/\s+/g, '').length;
            if (len <= 3)  return 22;
            if (len <= 6)  return 40;
            if (len <= 12) return 60;
            return '*';
        });
    }

    // Texto introductorio de una tabla (`intro`, documentado en los generadores): un parrafo normal ANTES de la tabla.
    // Sin intro devuelve [] y la tabla queda exactamente igual. Lo usan renderTabla, renderTablaInfo y las plantillas con tabla propia.
    VS.shared.introTabla = function (sec, tb) {
        if (!sec || typeof sec.intro !== 'string' || !sec.intro.trim()) return [];
        return [{
            text: sec.intro,
            fontSize: T.parrafo.fontSize,
            color: tb.VS_COLORS.text,
            alignment: 'justify',
            lineHeight: T.parrafo.lineHeight,
            margin: T.parrafo.margen
        }];
    };

    VS.shared.renderTabla = function (sec, tb) {
        const C = tb.VS_COLORS;
        const cols = sec.columnas || [];
        const filas = sec.filas || [];
        // ── AUTO-ESCALADO DE WIDTHS ────────────────────────────────────
        // El relleno de celda y las lineas verticales los suma pdfMake FUERA de los widths (ver vsScaleWidths):
        // el ancho repartible sale del ancho util del tema menos ese relleno, segun la cantidad de columnas
        // (VS.tema.tabla: estandar hasta 5 columnas, media 6-7, densa 8 o mas).
        // Columnas efectivas: prioridad cols > max fila > 1
        // Esto garantiza que widths y colCount siempre coincidan.
        const effectiveCols = cols.length ||
            filas.reduce((m, f) => Array.isArray(f) ? Math.max(m, f.length) : m, 0) || 1;

        // Usar widths explícito si fue provisto; sino calcular con heurística GxP.
        let widths = sec.widths || (cols.length > 1 ? _autoWidthsGxP(cols) :
                     effectiveCols > 1   ? Array(effectiveCols).fill('*') : ['*']);

        // Normalización de anchos: escala siempre (sube o baja) para llenar el ancho disponible, descontando
        // el relleno de celda y las lineas que pdfMake suma fuera de los widths (ver vsScaleWidths).
        // Para arrays mixtos ('*' + números) pdfMake distribuye el sobrante nativamente.
        let medidas = T.tabla(widths.length);
        widths = tb.vsScaleWidths(widths, medidas.padTotal);

        // Si widths no coincide con cols.length, recalcular con heurística GxP.
        // Ocurre cuando el JSON tiene sec.widths con menos entradas que sec.columnas
        // (p.ej. 2 widths pero 3 columnas). pdfMake usa body[0].length como límite
        // del loop de medición y accede a widths[i] — si widths[i] es undefined,
        // crashea con "Cannot set properties of undefined (setting '_minWidth')".
        if (cols.length > 0 && widths.length !== cols.length) {
            widths = _autoWidthsGxP(cols);
            medidas = T.tabla(widths.length);
            widths = tb.vsScaleWidths(widths, medidas.padTotal);
        }

        // colCount = número real de columnas que pdfMake va a usar (= widths.length)
        const colCount = widths.length;

        // La letra baja con la cantidad de columnas (regla del formato DRP) y el relleno lo pone el layout del tema
        const cellFontSize = medidas.fontSize;
        const cellMargin   = T.celda.margen;

        const body = [];

        // Header de tabla (a menos que noHeader: true)
        if (!sec.noHeader && cols.length > 0) {
            body.push(cols.map(c => tb.vsTh(c, { fontSize: cellFontSize })));
        }

        const wantsHeaderRow = !sec.noHeader && cols.length > 0;
        let dataRowIdx = 0;
        filas.forEach((fila) => {
            // Detectar sub-header de grupo: { subheader: "..." } u objeto con esa propiedad
            if (fila && typeof fila === 'object' && !Array.isArray(fila) && fila.subheader) {
                // Renderear como fila destacada con colSpan
                const nCols = widths.length || colCount;
                const subRow = [{
                    text: fila.subheader,
                    colSpan: nCols,
                    fontSize: cellFontSize,
                    bold: true,
                    color: C.primary,
                    fillColor: TC.separador,
                    margin: cellMargin
                }];
                        // Slots colSpan: pdfMake requiere {} vacío (no {text:''})
                for (let i = 1; i < nCols; i++) subRow.push({});
                body.push(subRow);
                return; // No incrementa dataRowIdx (sub-headers no cuentan para alternar bg)
            }

            // Fila normal de datos (sin cebra: el formato DRP no la usa)
            const baseStyle = { fontSize: cellFontSize, margin: cellMargin };
            // Tabla de dos columnas con encabezado (rol / descripcion, termino / definicion): la primera columna va en
            // negrita marina, como en el formato DRP (sec.columnaClave = true/false fuerza el criterio).
            const colClave = sec.columnaClave !== undefined ? !!sec.columnaClave : (colCount === 2 && wantsHeaderRow);
            const claveStyle = Object.assign({}, baseStyle, { bold: true, color: C.primary });
            const row = (Array.isArray(fila) ? fila : cols.map(c => fila[c] || '—'))
                .map((cell, ci) => buildCell(cell, ci === 0 && colClave ? claveStyle : baseStyle, tb));
            // Pad defensivo: si el JSON tiene una fila más corta que widths, pdfMake crashea
            const targetCols = widths.length || colCount;
            while (row.length < targetCols) row.push(tb.vsTd('', baseStyle));
            body.push(row);
            dataRowIdx++;
        });

        // Si la tabla tiene sub-headers de grupo, NO repetir el header al partir.
        // Razon: en la nueva pagina quedaria header + sub-header inmediatamente,
        // viendose como "doble encabezado" sin filas de contenido entre ambos.
        // Los sub-headers actuan como contexto en cada pagina.
        const hasSubheaders = filas.some(f => f && typeof f === 'object' && !Array.isArray(f) && f.subheader);
        const wantsHeader = !sec.noHeader && cols.length > 0;

        const headerRows = (wantsHeader && !hasSubheaders) ? 1 : 0;

        // Celda "compuesta": su contenido son varios bloques (stack / ul / ol / bullets),
        // no una linea de texto. Una fila con celdas asi puede ser mas alta que la pagina.
        const esCompuesta = function (c) {
            return c && typeof c === 'object' && !Array.isArray(c) &&
                   (Array.isArray(c.stack) || Array.isArray(c.ul) || Array.isArray(c.ol) || Array.isArray(c.bullets));
        };
        const hayFilaCompuesta = filas.some(function (f) {
            return Array.isArray(f) ? f.some(esCompuesta)
                 : (f && typeof f === 'object' && Object.keys(f).some(function (k) { return esCompuesta(f[k]); }));
        });

        // Sanitizar: pdfMake crashea con undefined en cualquier celda
        const safeBody = body.map(function (row) {
            return Array.isArray(row) ? row.map(function (cell) { return cell !== undefined ? cell : {}; }) : row;
        });

        // dontBreakRows: pdfMake tiene un bug al combinar dontBreakRows=true con
        // celdas colSpan (subheaders) — intenta acceder a posiciones undefined en
        // su lógica interna de medición de filas. Para tablas con subheaders usamos
        // false; los subheaders ya actúan como separadores visuales entre páginas.
        // Una fila con celdas compuestas puede superar el alto de pagina; si ademas no
        // puede partirse, pdfMake trunca su contenido.
        const dontBreak = !hasSubheaders && !hayFilaCompuesta;

        // keepWithHeaderRows NUNCA se activa. Bug verificado de pdfMake: combinado con una
        // fila mas alta que la pagina, no emite NADA — ni la tabla, ni el titulo, ni error:
        // la seccion entera desaparece del PDF en silencio. Es la causa de que el "Resumen
        // estadistico" del URS no apareciera. Medido sobre esa tabla real:
        //     headerRows 1 + keepWithHeaderRows 1  ->   1.3 KB   (documento vacio)
        //     headerRows 1 + keepWithHeaderRows 0  ->   8.6 KB   (renderiza, conserva header)
        //     ademas dontBreakRows false           ->  23.8 KB   (renderiza completo)
        // Lo que aporta keepWithHeaderRows (que el header no quede huerfano al pie de una
        // pagina) no justifica el riesgo de perder una seccion entera sin aviso.
        // La franja de grupo no queda sola al pie de una pagina: se la funde con la primera fila de su grupo (pegarFranjas)
        const layoutTabla = T.layout(medidas.layout);
        const pegadas = hasSubheaders && !hayFilaCompuesta && VS.shared.pegarFranjas(safeBody, widths, layoutTabla, wantsHeader ? 1 : 0, false, wantsHeader);
        const nodoTabla = {
            table: {
                widths: widths,
                body: safeBody,
                dontBreakRows: pegadas ? true : dontBreak,
                headerRows: headerRows
            },
            layout: layoutTabla,
            margin: [0, 4, 0, 10]
        };
        if (pegadas) nodoTabla.pegarSubencabezados = true;
        return VS.shared.introTabla(sec, tb).concat([nodoTabla]);
    };

    /**
     * Funde cada subencabezado de ancho completo con la primera fila de su grupo en UNA fila de la tabla: una celda de ancho completo
     * con una tabla anidada de dos filas (franja + fila) con los mismos anchos y layout; el margen negativo anula el relleno de la
     * celda madre, asi las lineas de columna coinciden. Con dontBreakRows la franja nunca queda como ultima fila de una pagina.
     * No se aplica (devuelve false y deja `body` como esta) si los anchos no son numericos, si alguna palabra no entra en su columna
     * (pdfMake ensancharia la columna de la tabla madre y las lineas de la anidada ya no coincidirian) o si hay filas con celdas compuestas.
     */
    VS.shared.pegarFranjas = function (body, widths, layout, desde, permitirStack, juntarCabecera) {
        const n = widths.length;
        if (!n || !widths.every(w => typeof w === 'number') || !layout || typeof layout.paddingLeft !== 'function') return false;
        const esFranja = (f) => Array.isArray(f) && f[0] && f[0].colSpan === n;
        const textoDe = (c) => !c ? '' : (typeof c === 'string' ? c : (Array.isArray(c.text) ? c.text.map(x => typeof x === 'string' ? x : (x && x.text) || '').join('') : (typeof c.text === 'string' ? c.text : '')));
        for (let i = 0; i < body.length; i++) {
            const f = body[i];
            if (!Array.isArray(f) || esFranja(f)) continue;
            for (let c = 0; c < f.length; c++) {
                const cel = f[c];
                if (cel && typeof cel === 'object' && ((cel.stack && !permitirStack) || cel.ul || cel.ol || cel.columns || cel.table || cel.rowSpan > 1 || cel.colSpan > 1)) return false;
                const fs = (cel && cel.fontSize) || TS.cuerpo, m = (cel && Array.isArray(cel.margin)) ? ((cel.margin[0] || 0) + (cel.margin[2] || 0)) : 0;
                const largo = textoDe(cel).split(/\s+/).reduce((a, w) => Math.max(a, w.length), 0);
                if (largo * fs * 0.6 + m > (widths[c] || 0)) return false;
            }
        }
        const padH = layout.paddingLeft(0), padV = layout.paddingTop(0);
        let pares = 0;
        for (let i = desde; i < body.length - 1; i++) {
            const fila = body[i], sig = body[i + 1];
            if (!esFranja(fila) || esFranja(sig)) continue;
            // si el encabezado de columnas no se repite (juntarCabecera) y la franja viene justo despues, el encabezado entra en la misma fila indivisible
            const conCab = !!juntarCabecera && i === 1 && !esFranja(body[0]);
            const filasNido = conCab ? [body[0], fila, sig] : [fila, sig];
            const anidada = { table: { widths: widths.slice(), body: filasNido, dontBreakRows: true }, layout: layout };
            body.splice(conCab ? 0 : i, conCab ? 3 : 2, [{ stack: [anidada], colSpan: n, margin: [-padH - 0.6, -padV, -padH, -padV] }].concat(Array.from({ length: n - 1 }, () => ({}))));
            if (conCab) i = 0;
            pares++;
        }
        return pares > 0;
    };

    // ====================================================================
    // TABLA INFO (key/value)
    // ====================================================================
    VS.shared.renderTablaInfo = function (sec, tb) {
        const C = tb.VS_COLORS;
        const filas = sec.filas || [];
        const labelWidth = sec.labelWidth || 150;
        // El relleno de celda y las lineas se suman fuera de los widths: el valor ocupa lo que queda hasta el margen.
        const valueWidth = Math.floor(tb.vsAnchoDisponible(2) - labelWidth);
        const fs = TS.tabla;
        const cm = T.celda.margen;

        const body = [
            [tb.vsTh('Campo', { fontSize: fs }), tb.vsTh('Valor', { fontSize: fs })]
        ];
        filas.forEach((f, idx) => {
            // Permitir override de color por fila (ej. { campo, valor, color: 'primary' })
            const valueColor = f.colorValor === 'primary' ? C.primary :
                               f.colorValor === 'accent' ? C.accent :
                               C.text;
            const valueBold = f.boldValor === true;
            body.push([
                tb.vsTd(f.campo || f.label || '—', { bold: true, color: C.primary, fontSize: fs, margin: cm }),
                tb.vsTd(f.valor || f.value || '—', Object.assign({ fontSize: fs, margin: cm, color: valueColor, bold: valueBold }, f.colorValor ? {} : (T.estado(f.valor || f.value) || {})))
            ]);
        });

        return VS.shared.introTabla(sec, tb).concat([{
            table: { widths: [labelWidth, valueWidth], body: body, dontBreakRows: true, headerRows: 1 },
            layout: T.layout('estandar'),
            margin: [0, 4, 0, 10]
        }]);
    };

    // ====================================================================
    // FIRMAS EN FORMATO HORIZONTAL — Libro de Firmas (pedido del usuario 2026-09-20)
    //
    // Columnas por firmante (una tarjeta por persona, lado a lado), y
    // debajo el hash COMPLETO del documento (sin truncar, a diferencia del viejo
    // "Registro Maestro de Firmas" de book-builder.js que lo truncaba a 10 caracteres)
    // con una nota explicando por qué un documento sellado es inmodificable.
    //
    // sec: { tipoDocumento, sellado, fechaSellado, pdfHash, jsonHash,
    //        firmasRevision: [{rol,nombre,iniciales,fecha,consentimiento}], firmasAprobacion: [...] }
    // consentimiento por firma (no por persona): { version, texto, fecha } | null -- Ronda 19,
    // tercera devolución de Codex (2026-09-21): antes el dato ni siquiera llegaba hasta acá
    // (se recortaba en el backend); ahora cada tarjeta muestra su propio vínculo, sin
    // heredar el de otra firma de la misma persona.
    // ====================================================================
    VS.shared.renderFirmasHorizontal = function (sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        function signerCard(f) {
            // consentimiento undefined = el origen no informa la conformidad (libro armado por el gestor): no se afirma nada.
            const consentNote = f.consentimiento === undefined ? null
                : f.consentimiento
                    ? { text: 'Conformidad vinculada', fontSize: TS.micro, color: TC.ok, alignment: 'center', margin: [2, 0, 2, 4] }
                    : { text: 'Sin vínculo de conformidad', fontSize: TS.micro, italics: true, color: TC.naranja, alignment: 'center', margin: [2, 0, 2, 4] };
            return {
                width: '*',
                stack: [
                    { text: f.rol || '—', fontSize: TS.tabla, bold: true, color: C.textSoft, alignment: 'center', margin: [2, 6, 2, 2] },
                    { text: f.nombre || '—', fontSize: TS.cuerpo, bold: true, alignment: 'center', color: C.text, margin: [2, 0, 2, 2] },
                    // Firma "tipeada" en cursiva (2026-09-23, estilo Adobe/DocuSign) --
                    // f.firmaCursiva es el nombre que el propio firmante configuró para sí
                    // mismo (o su display_name si nunca lo configuró), congelado al momento
                    // de firmar. Reemplaza el bloque de iniciales de antes -- ese campo sigue
                    // viniendo del backend por compatibilidad, pero ya no se muestra acá.
                    { text: f.firmaCursiva || f.nombre || '', font: T.fuenteFirma, fontSize: TS.kpi, alignment: 'center', color: C.primary, margin: [2, 4, 2, 2] },
                    // «dd/mm/aaaa hh:mm (hora de Argentina, UTC-3)»: ya viene escrita por quien informa la firma; se conserva la hora.
                    { text: (/^\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}/.test(String(f.fecha || '')) ? String(f.fecha) : (tb.formatDateShort(f.fecha) || '—')), fontSize: TS.tabla, italics: true, alignment: 'center', color: C.textSoft, margin: [2, 0, 2, 2] },
                    f.huella ? { text: 'Huella (SHA-256):\n' + String(f.huella).replace(/(.{32})(?=.)/g, '$1\n'), fontSize: TS.mini, italics: true, alignment: 'center', color: C.textSoft, margin: [2, 0, 2, 2] } : null,
                    consentNote
                ].filter(Boolean),
                fillColor: TC.fondoSuave
            };
        }

        function firmasRow(titulo, firmas, sinFirmasTexto) {
            const rowOut = [T.h2(titulo, { margenSuperior: 8 })];
            if (!firmas || firmas.length === 0) {
                rowOut.push({
                    text: sinFirmasTexto || 'Sin firmas registradas todavía.',
                    fontSize: TS.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 4]
                });
                return rowOut;
            }
            rowOut.push({
                columns: firmas.map(signerCard),
                columnGap: 8,
                margin: [0, 0, 0, 4]
            });
            return rowOut;
        }

        out.push(...firmasRow('Firmas de revisión', sec.firmasRevision, sec.sinRevisionTexto));
        out.push(...firmasRow('Firmas de aprobación', sec.firmasAprobacion, sec.sinAprobacionTexto));

        // Hash — completo, sin truncar (a diferencia de buildMasterSignatureRegistry en
        // book-builder.js), con nota de inmutabilidad explícita.
        if (sec.sellado) {
            out.push({
                unbreakable: true,
                stack: [
                    { text: sec.fechaSellado ? `Documento sellado el ${sec.fechaSellado}.` : 'Documento sellado.', fontSize: TS.cuerpo, bold: true, color: TC.ok, margin: [0, 8, 0, 4] },
                    // Un hash que el canal no informa no se imprime (ni se rellena con un texto): solo se listan los que existen.
                    ...(sec.pdfHash ? [
                        { text: 'Hash del PDF sellado (SHA-256):', fontSize: TS.chico, bold: true, color: C.textSoft, margin: [0, 0, 0, 1] },
                        { text: sec.pdfHash, fontSize: TS.tabla, italics: true, color: C.text, margin: [0, 0, 0, 5] }
                    ] : []),
                    ...(sec.jsonHash ? [
                        { text: 'Hash del contenido (SHA-256):', fontSize: TS.chico, bold: true, color: C.textSoft, margin: [0, 0, 0, 1] },
                        { text: sec.jsonHash, fontSize: TS.tabla, italics: true, color: C.text, margin: [0, 0, 0, 6] }
                    ] : []),
                    // PDF generado en el acto de sellar: su propia huella no puede ir dentro de él.
                    ...((!sec.pdfHash && sec.pdfHashEnRegistro) ? [
                        { text: 'La huella (SHA-256) de este archivo PDF no puede figurar dentro del propio archivo: consta en el registro del sistema.', fontSize: TS.tabla, italics: true, color: C.textSoft, margin: [0, 0, 0, 5] }
                    ] : []),
                    ...((sec.pdfHash || sec.jsonHash) ? [{
                        // Ronda 19 (Codex, 2026-09-20): "por eso es inmodificable" es incorrecto -- un
                        // hash no impide modificar nada, permite DETECTAR una modificación al comparar
                        // contra esta referencia preservada. Corregido para no afirmar una garantía que
                        // el hash, por sí solo, no da (tampoco certifica correspondencia PDF↔JSON ni
                        // conservación del original -- eso sigue abierto en Ronda 18).
                        text: 'Este hash es la huella digital del documento en el estado exacto en que quedó sellado. '
                            + 'Permite DETECTAR una modificación posterior comparándolo contra esta referencia: si el '
                            + 'contenido cambia, el hash recalculado ya no coincide con el que figura arriba.',
                        fontSize: TS.tabla, italics: true, color: C.textSoft, alignment: 'justify', lineHeight: 1.3, margin: [0, 0, 0, 10]
                    }] : [])
                ]
            });
        } else {
            out.push({
                text: 'Documento todavía no sellado — el hash se genera recién con la firma final de aprobación.',
                fontSize: TS.cuerpo, italics: true, color: C.textSoft, margin: [0, 6, 0, 10]
            });
        }

        return out;
    };

    // ====================================================================
    // FIRMAS ELECTRONICAS SELLADAS (Suite de Revision y Firmas)
    // signers: [{role_label, display_name, signature_name?, signed_at (epoch s),
    //            audit_hash?, json_hash?, username}]. Misma estética que renderFirmasHorizontal
    // (esa función no se toca). Devuelve [] si no hay firmantes.
    // ====================================================================
    // Fecha desde la cual el titulo del bloque nombra a Omega (epoch en segundos): 2026-12-16 00:00 hora de Argentina.
    // MOTIVO: este bloque se redibuja en vivo cada vez que se genera el PDF de un documento SELLADO. Un documento sellado antes del
    // cambio de nombre tiene que seguir saliendo identico a su PDF registrado, asi que el titulo viejo se conserva (tambien en marca
    // blanca, como estaba) cuando la firma mas reciente es anterior a esta fecha o no hay una fecha valida.
    const TITULO_FIRMAS_NUEVO_DESDE = Date.parse('2026-12-16T00:00:00-03:00') / 1000;
    const TITULO_FIRMAS_ANTERIOR = 'Firmas electrónicas (Suite de Revisión y Firmas)';
    VS.shared.tituloFirmasSelladas = function (signers, tb, data) {
        let ultima = 0;
        (signers || []).forEach(f => { const n = Number(f && f.signed_at); if (isFinite(n) && n > ultima) ultima = n; });
        if (!(ultima >= TITULO_FIRMAS_NUEVO_DESDE)) return TITULO_FIRMAS_ANTERIOR;
        const blanca = !!(data && tb.marcaBlancaDe && tb.marcaBlancaDe(data).activa);
        return 'Firmas electrónicas' + (blanca ? '' : ' (Omega)');
    };
    VS.shared.renderSealedSigners = function (signers, tb, data) {
        if (!Array.isArray(signers) || signers.length === 0) return [];
        const C = tb.VS_COLORS;
        const fmt = (t) => {
            const n = Number(t);
            if (!isFinite(n) || n <= 0) return '—';
            try {
                return new Date(n * 1000).toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
            } catch (e) { return '—'; }
        };
        const card = (f) => {
            const nombre = f.display_name || f.username || '—';
            const huella = f.audit_hash || f.json_hash || '';
            return {
                unbreakable: true,
                stack: [
                    { text: f.role_label || '—', fontSize: TS.tabla, bold: true, color: C.textSoft, margin: [0, 6, 0, 2] },
                    { text: nombre, fontSize: TS.cuerpo, bold: true, color: C.text, margin: [0, 0, 0, 2] },
                    { text: f.signature_name || nombre, font: T.fuenteFirma, fontSize: TS.kpi, color: C.primary, margin: [0, 4, 0, 2] },
                    { text: fmt(f.signed_at), fontSize: TS.tabla, italics: true, color: C.textSoft, margin: [0, 0, 0, 3] },
                    { text: 'Huella (SHA-256):', fontSize: TS.mini, bold: true, color: C.textSoft, margin: [0, 0, 0, 1] },
                    { text: huella || '—', fontSize: TS.mini, italics: true, color: C.text, margin: [0, 0, 0, 4] },
                    { text: 'Firmado electrónicamente. El documento sellado no puede modificarse.', fontSize: TS.mini, italics: true, color: C.textSoft, margin: [0, 0, 0, 6] }
                ],
                fillColor: TC.fondoSuave,
                margin: [0, 0, 0, 6]
            };
        };
        return [
            ...tb.sectionTitle(VS.shared.tituloFirmasSelladas(signers, tb, data)),
            ...signers.map(card)
        ];
    };

    // ====================================================================
    // CAJA CONCLUSION
    // ====================================================================
    VS.shared.renderCajaConclusion = function (sec, tb) {
        const C = tb.VS_COLORS;
        const stack = [];

        if (Array.isArray(sec.parrafos)) {
            sec.parrafos.forEach((p, i) => {
                stack.push({
                    text: p,
                    fontSize: TS.cuerpo,
                    color: C.text,
                    alignment: 'justify',
                    lineHeight: 1.3,
                    margin: [0, i === 0 ? 0 : 5, 0, 0]
                });
            });
        } else if (sec.contenido) {
            stack.push({
                text: sec.contenido,
                fontSize: TS.cuerpo,
                color: C.text,
                alignment: 'justify',
                lineHeight: 1.3
            });
        }

        return [{
            unbreakable: true,
            table: {
                widths: ['*'],
                body: [[{
                    stack: stack,
                    fillColor: TC.fondoSuave,
                    border: [true, true, true, true]
                }]]
            },
            layout: T.layout('caja'),
            margin: [0, 6, 0, 10]
        }];
    };

    // ====================================================================
    // SUB-SECCION (numero punto numero, ej. 8.1, 8.2)
    // Linea inferior mas fina que sectionTitle
    // ====================================================================
    VS.shared.renderSubseccion = function (sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];
        const rawTitulo = sec.titulo || '';
        // Subsecciones (1.1, 2.1.1, etc.) van en formato oración con
        // acrónimos preservados. Si el título no tiene patrón numerado,
        // vsFormatTitleCasing lo devuelve intacto.
        const titulo = (typeof tb.vsFormatTitleCasing === 'function')
            ? tb.vsFormatTitleCasing(rawTitulo)
            : rawTitulo;

        out.push(T.h2(titulo, { margenSuperior: sec.marginTop || 8 }));

        // Texto introductorio opcional
        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.parrafo.fontSize,
                color: C.text,
                alignment: 'justify',
                lineHeight: T.parrafo.lineHeight,
                margin: T.parrafo.margen
            });
        }

        // Bloques de texto propios (misma forma que `texto`: [{subtitulo, texto, bullets}]); el generador MTR los usa en 6.1 y 6.2
        if (Array.isArray(sec.bloques) && sec.bloques.length) {
            VS.shared.renderTexto({ bloques: sec.bloques }, tb).forEach(n => out.push(n));
        }

        // Las secciones hijas se renderizan despues por el dispatcher principal
        return out;
    };

    // ====================================================================
    // CAJA NOTA (callout amarillo italic — para aclaraciones)
    // ====================================================================
    VS.shared.renderCajaNota = function (sec, tb) {
        const C = tb.VS_COLORS;
        const stack = [];

        if (sec.titulo) {
            stack.push({
                text: sec.titulo.toUpperCase(),
                fontSize: TS.cuerpo,
                bold: true,
                color: C.primary,
                margin: [0, 0, 0, 4]
            });
        }

        const parrafos = Array.isArray(sec.parrafos) ? sec.parrafos : [sec.contenido || sec.texto || ''];
        parrafos.forEach((p, i) => {
            stack.push({
                text: p,
                fontSize: TS.cuerpo,
                italics: true,
                color: C.text,
                alignment: 'justify',
                lineHeight: 1.3,
                margin: [0, i === 0 ? 0 : 4, 0, 0]
            });
        });

        const layoutNota = Object.assign(T.layout('cajaLiviana'), {
            hLineColor: () => TC.aviso, vLineColor: () => TC.aviso
        });
        return [{
            table: {
                widths: ['*'],
                body: [[{
                    stack: stack,
                    fillColor: C.bgYellow,
                    border: [true, true, true, true]
                }]]
            },
            layout: layoutNota,
            margin: [0, 6, 0, 10]
        }];
    };

    // ====================================================================
    // CAJA JUSTIFICACION (caja con borde + titulo destacado)
    // Para "PQ No Aplica — Justificación" y similares
    // ====================================================================
    VS.shared.renderCajaJustificacion = function (sec, tb) {
        const C = tb.VS_COLORS;
        const stack = [];

        if (sec.titulo) {
            stack.push({
                text: sec.titulo,
                fontSize: TS.sub,
                bold: true,
                color: C.primary,
                margin: [0, 0, 0, 6]
            });
        }

        const parrafos = Array.isArray(sec.parrafos) ? sec.parrafos : [sec.contenido || sec.texto || ''];
        parrafos.forEach((p, i) => {
            const isItalic = sec.parrafosItalic ? sec.parrafosItalic[i] : (i > 0);
            stack.push({
                text: p,
                fontSize: TS.cuerpo,
                italics: isItalic,
                color: C.text,
                alignment: 'justify',
                lineHeight: 1.3,
                margin: [0, i === 0 ? 0 : 8, 0, 0]
            });
        });

        return [{
            unbreakable: true,
            table: {
                widths: ['*'],
                body: [[{
                    stack: stack,
                    fillColor: C.bgSoft,
                    border: [true, true, true, true]
                }]]
            },
            layout: T.layout('cajaLiviana'),
            margin: [0, 6, 0, 10]
        }];
    };

    // ====================================================================
    // CAJA CRITERIO (banner verde con titulo destacado)
    // Para "El sistema se considera VALIDADO cuando..."
    // ====================================================================
    VS.shared.renderCajaCriterio = function (sec, tb) {
        const C = tb.VS_COLORS;
        const items = Array.isArray(sec.items) ? sec.items : [];
        const out = [];

        // Banner verde con título
        out.push({
            table: {
                widths: ['*'],
                body: [[{
                    text: sec.titulo || '',
                    fontSize: TS.sub + 2,
                    bold: true,
                    color: C.white,
                    alignment: 'center',
                    fillColor: C.accent,
                    border: [false, false, false, false]
                }]]
            },
            layout: T.layout('banda'),
            margin: [0, 4, 0, items.length ? 8 : 10]
        });

        // Lista de criterios (si el JSON incluye sec.items)
        items.forEach(function (item, i) {
            out.push({
                columns: [
                    // U+221A: el glifo ✓ (U+2713) no esta en la fuente embebida y salia como un cuadrito vacio; un canvas dentro de `columns`
                    // hace que pdfMake agregue paginas, asi que se usa la raiz cuadrada, que la fuente si tiene y se ve como un tilde.
                    { text: '√', width: 16, fontSize: TS.cuerpo, bold: true, color: C.accent, margin: [0, 1, 0, 0] },
                    { text: item, fontSize: TS.cuerpo, color: C.text, alignment: 'justify', lineHeight: 1.3 }
                ],
                margin: [0, i === 0 ? 0 : 5, 0, i === items.length - 1 ? 14 : 0]
            });
        });

        return out;
    };

    // ====================================================================
    // TRAZABILIDAD DOCUMENTAL — bloque auto-inyectado (schema v2.0)
    //
    // Lee data.trazabilidad (recibeDe: [{tipo, code, version, fechaCongelado,
    // items[], itemsCount, estado, _auto}], alimentaA: [...]) y genera un
    // panel visual al inicio del cuerpo del documento.
    //
    // NO se invoca como section type — cada renderer principal lo prepende
    // automáticamente si detecta v2.0. El bloque tiene su propio título
    // destacado pero NO consume número de sección (es metadata).
    //
    // Backward compat: si trazabilidad no es v2.0 (string array o ausente),
    // esta función devuelve [] — no aparece nada en el PDF.
    // ====================================================================
    VS.shared.renderTrazabilidadDetallada = function (data, tb) {
        const traz = data && data.trazabilidad;
        if (!traz || traz.schemaVersion !== '2.0') return [];

        const C = tb.VS_COLORS;
        const recibe = Array.isArray(traz.recibeDe) ? traz.recibeDe : [];
        const alimenta = Array.isArray(traz.alimentaA) ? traz.alimentaA : [];

        if (recibe.length === 0 && alimenta.length === 0) return [];

        const out = [];

        // Título del bloque (sin numeración — es meta, no sección)
        out.push(...T.h1('TRAZABILIDAD DOCUMENTAL', { margenSuperior: 12 }));

        // Sub-bloque "Recibe de" — un panel por cada tipo declarado
        if (recibe.length > 0) {
            out.push({
                text: 'Recibe de:',
                fontSize: TS.cuerpo, bold: true, color: C.primary,
                margin: [0, 0, 0, 6]
            });

            recibe.forEach((r, i) => {
                if (!r || !r.tipo) return;

                const code = r.code || '—';
                const version = r.version ? `v${r.version}` : (r.version === '' ? '' : '');
                // ese string raro es para evitar imprimir "vundefined" si no hay version
                const fecha = r.fechaCongelado ? `congelado ${r.fechaCongelado}` : '';
                const items = Array.isArray(r.items) ? r.items : [];
                const n = (r.itemsCount != null) ? r.itemsCount : items.length;
                // sin ítems la tarjeta es de una sola línea: ni cantidad, ni etiqueta [auto]/[manual], ni renglón de ítems
                const count = n > 0 ? `${n} ${n === 1 ? 'ítem' : 'ítems'}` : '';
                const estado = r.estado || '';
                const autoTag = r._auto ? '[auto]' : '[manual]';

                // Header row: tipo + code + version + fecha + count
                const headerSegments = [];
                headerSegments.push({ text: r.tipo, bold: true, color: C.primary, fontSize: TS.cuerpo });
                headerSegments.push({ text: '  ·  ', color: C.textSoft, fontSize: T.tamano.cuerpo });
                headerSegments.push({ text: code, color: C.text, fontSize: T.tamano.cuerpo });
                if (version) headerSegments.push({ text: ' ' + version, italics: true, color: C.textSoft, fontSize: T.tamano.cuerpo });
                if (fecha) {
                    headerSegments.push({ text: '  ·  ', color: C.textSoft, fontSize: T.tamano.cuerpo });
                    headerSegments.push({ text: fecha, italics: true, color: C.textSoft, fontSize: T.tamano.tabla });
                }
                if (count) {
                    headerSegments.push({ text: '  ·  ', color: C.textSoft, fontSize: T.tamano.cuerpo });
                    headerSegments.push({ text: count, color: C.primary, bold: true, fontSize: T.tamano.tabla });
                }
                if (estado) {
                    headerSegments.push({ text: '  ·  ', color: C.textSoft, fontSize: T.tamano.cuerpo });
                    headerSegments.push({ text: estado, color: C.statusApproved || T.color.ok, fontSize: T.tamano.tabla, italics: true });
                }
                if (count) {
                    headerSegments.push({ text: '   ', fontSize: T.tamano.cuerpo });
                    headerSegments.push({ text: autoTag, color: C.textSoft, fontSize: T.tamano.chico, italics: true });
                }

                // Ítems en bloque compacto (solo si los hay)
                const itemsText = items.join(', ');

                out.push({
                    table: {
                        widths: ['*'],
                        body: [[{
                            stack: [
                                { text: headerSegments, margin: [0, 0, 0, itemsText ? 4 : 0] }
                            ].concat(itemsText ? [{ text: itemsText, fontSize: T.tamano.tabla, color: C.textSoft, italics: false, margin: [0, 0, 0, 0], lineHeight: 1.3 }] : []),
                            fillColor: T.color.fondoSuave,
                            margin: [10, 7, 10, 7]
                        }]]
                    },
                    layout: T.layoutAcento(C.primary, 3),
                    margin: [0, 0, 0, 6]
                });
            });
        }

        // Sub-bloque "Alimenta a"
        if (alimenta.length > 0) {
            // Formato v1 (array de strings) y v2 (array de objects) ambos soportados
            const alimentaTxts = alimenta.map(a => {
                if (typeof a === 'string') return a;
                if (a && a.tipo) {
                    const code = a.codeEsperado || a.code || '';
                    const rel = a.relacion ? ` (${a.relacion})` : '';
                    return code ? `${a.tipo} aporta a ${code}${rel}` : `${a.tipo}${rel}`;
                }
                return '';
            }).filter(Boolean);

            if (alimentaTxts.length > 0) {
                out.push({
                    text: 'Alimenta a:',
                    fontSize: T.tamano.cuerpo, bold: true, color: C.primary,
                    margin: [0, 6, 0, 4]
                });
                out.push({
                    text: alimentaTxts.join('  ·  '),
                    fontSize: T.tamano.tabla, color: C.text, italics: true,
                    margin: [10, 0, 0, 12]
                });
            }
        }

        // Separator visual al final
        out.push({
            canvas: [{ type: 'line', x1: 0, y1: 0, x2: T.pagina.anchoUtil, y2: 0, lineWidth: 0.5, lineColor: C.border }],
            margin: [0, 4, 0, 18]
        });

        return out;
    };

})(window);
