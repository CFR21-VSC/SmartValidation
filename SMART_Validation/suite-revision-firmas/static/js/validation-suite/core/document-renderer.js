/* ====================================================================
   VALIDATION SUITE — DOCUMENT RENDERER
   Orchestrator que toma un JSON de documento de validacion y produce
   el PDF final (portada + control/aprobaciones + contenido especifico).

   Uso:
       ValidationSuite.renderDocument(jsonData);
       ValidationSuite.renderDocument(jsonData, { download: true, fileName: 'HLRA.pdf' });

   Cada renderer especifico (HLRA, VP, URS, FRS, DS...) se registra en
   ValidationSuite.renderers[<TYPE>] y devuelve el array de elementos
   pdfMake del contenido especifico.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    VS.renderers = VS.renderers || {};

    function registerRenderer(type, fn) {
        VS.renderers[type] = fn;
    }

    /**
     * Recorre recursivamente el árbol de contenido pdfMake y:
     * 1. Reemplaza celdas undefined con {} vacío (pdfMake crashea al intentar
     *    asignar _minWidth a undefined).
     * 2. Rellena filas más cortas que widths.length con {} para evitar acceso a
     *    posiciones undefined.
     * 3. Desactiva dontBreakRows en tablas que están dentro de un bloque
     *    {unbreakable: true, stack: [...]} — esas tablas ya no pueden romper
     *    página (el unbreakable las controla) y dontBreakRows: true desencadena
     *    un bug interno de pdfMake en ese contexto.
     * 4. Desactiva dontBreakRows en cualquier tabla que tenga celdas con colSpan
     *    (el otro bug conocido de pdfMake con dontBreakRows + colSpan).
     *
     * @param {Array} nodes - Nodos del árbol de contenido
     * @param {boolean} insideUnbreakable - true si ya estamos dentro de un stack unbreakable
     */
    /**
     * Glifos que la Roboto embebida en lib/vfs_fonts.js NO tiene y que pdfMake dibuja
     * como un cuadrito vacío. Verificado leyendo el cmap de las cuatro variantes
     * (Regular, Medium, Italic, MediumItalic): las tres faltan en todas.
     *
     * La sustitución se hace SOLO al renderizar, sobre el árbol ya clonado: el documento
     * guardado conserva el carácter original. Si en el futuro se embebe una fuente con
     * cobertura completa, se borra esta tabla y los documentos se ven con el glifo real
     * sin haber perdido nada.
     *
     * Uso medido en el corpus real: → 223 veces, ↔ 21, ✓ 1.
     */
    /**
     * Solo se sustituye cuando el reemplazo conserva EXACTAMENTE el significado.
     * Las dos flechas se usan como relacion de cascada ("URS → FRS → DS") y como
     * trazabilidad bidireccional ("URS ↔ FRS"); `->` y `<->` son su escritura ASCII
     * habitual y no introducen otro simbolo.
     *
     * NO se sustituye U+2713 (✓): no tiene equivalente ASCII que signifique lo mismo.
     * Cambiarlo por √ (raiz cuadrada) o por » seria alterar el contenido. Queda
     * declarado en PENDIENTES_SIN_EQUIVALENTE para que el test lo reporte en vez de
     * ocultarlo; se resuelve embebiendo una fuente con cobertura, no sustituyendo.
     */
    const GLIFOS_SIN_COBERTURA = {
        '→': '->',      // → flecha derecha
        '↔': '<->'      // ↔ flecha doble
    };
    const PENDIENTES_SIN_EQUIVALENTE = ['✓'];
    const _RE_GLIFOS = /[→↔]/g;

    function sustituirGlifos(s) {
        return s.replace(_RE_GLIFOS, function (c) { return GLIFOS_SIN_COBERTURA[c] || c; });
    }

    /**
     * Sustituye glifos SOLO en texto visible. Antes recorria todas las propiedades
     * string del arbol, lo que podia alterar destinos `link`, identificadores o
     * referencias que contuvieran esos caracteres. Ahora solo entra a:
     *   - el valor de una propiedad `text` (string, o array/objeto de runs)
     *   - strings sueltos dentro de ul / ol / stack / columns / table.body,
     *     que es donde pdfMake los interpreta como texto
     */
    function sanitizeGlyphs(node) {
        if (node == null || typeof node !== 'object') return node;

        if (Array.isArray(node)) {
            for (let i = 0; i < node.length; i++) node[i] = sanitizeGlyphs(node[i]);
            return node;
        }

        if (typeof node.text === 'string') {
            node.text = sustituirGlifos(node.text);
        } else if (node.text != null && typeof node.text === 'object') {
            node.text = _glifosEnTexto(node.text);
        }

        ['stack', 'ul', 'ol', 'columns'].forEach(function (k) {
            if (Array.isArray(node[k])) node[k] = _glifosEnContenedor(node[k]);
        });
        if (node.table && Array.isArray(node.table.body)) {
            node.table.body = node.table.body.map(function (fila) {
                return Array.isArray(fila) ? _glifosEnContenedor(fila) : fila;
            });
        }
        return node;
    }

    /** Un contenedor de contenido: sus strings sueltos SI son texto visible. */
    function _glifosEnContenedor(arr) {
        return arr.map(function (n) {
            if (typeof n === 'string') return sustituirGlifos(n);
            return sanitizeGlyphs(n);
        });
    }

    /** `text` puede ser un array de runs, o un objeto run anidado. */
    function _glifosEnTexto(t) {
        if (typeof t === 'string') return sustituirGlifos(t);
        if (Array.isArray(t)) return t.map(_glifosEnTexto);
        if (t && typeof t === 'object') {
            if (t.text != null) t.text = _glifosEnTexto(t.text);
            return t;
        }
        return t;
    }

    /**
     * Copia profunda de un arbol pdfMake que CONSERVA las funciones (p. ej. los `layout` de las tablas:
     * hLineWidth, paddingLeft...). JSON.parse(JSON.stringify()) las borraba y las tablas llegaban a pdfMake con
     * el layout vacio (bordes negros, rellenos distintos a los calculados). Mantiene el resto de la semantica del
     * clon por JSON: no se comparte ningun objeto ni arreglo con el original (pdfMake muta los nodos que recibe),
     * las claves con valor undefined se omiten y un undefined dentro de un arreglo queda null.
     */
    function clonarArbol(v) {
        if (v === null || typeof v !== 'object') return v;
        if (typeof v.toJSON === 'function') return v.toJSON();
        if (Array.isArray(v)) return v.map(function (x) { return x === undefined ? null : clonarArbol(x); });
        const out = {};
        Object.keys(v).forEach(function (k) {
            if (v[k] !== undefined) out[k] = clonarArbol(v[k]);
        });
        return out;
    }

    // ====================================================================
    // PAGINACION (un solo lugar para todos los tipos de documento y para el Libro)
    //
    // pdfMake OMITE EN SILENCIO un bloque `unbreakable` (o una fila de una tabla con `dontBreakRows`) mas alto que una
    // pagina: la seccion desaparece y queda una pagina en blanco. Contar filas (<=4, <=6...) es un mal proxy de la altura
    // (una fila con celdas largas pasa la pagina), asi que la decision se toma por la ALTURA ESTIMADA:
    //   - `unbreakable` solo se conserva si el bloque entero es chico; si no, se lo quita (el titulo no queda huerfano
    //     porque VS.tema.pageBreakBefore lo pasa a la pagina siguiente);
    //   - `dontBreakRows` (filas que no se parten entre paginas) se activa en toda tabla de datos cuya fila mas alta es
    //     chica y se desactiva si alguna fila podria acercarse a una pagina (esa fila si se parte).
    // La estimacion es deliberadamente generosa (ancho de caracter 0,5 x cuerpo); los limites son ~47% del alto util.
    // ====================================================================
    var PAG_ALTO_UTIL = 714;                       // 842 - margenes (78 + 50)
    var PAG_MAX_BLOQUE = Math.round(PAG_ALTO_UTIL * 0.47);
    var PAG_MAX_ROTULO = 335;                     // un rotulo con su bloque se mantienen juntos mientras el par no pase de este alto
    var PAG_MAX_FILA_SUB = 115;                   // tabla con subencabezados de grupo: con filas mas altas (RA: 127 pt) el hueco al pie y el subencabezado huerfano cuestan mas que el corte; las del RRM (hasta 108 pt) quedan enteras
    var PAG_NEC_ROTULO = 45;                      // rotulo + bloque que presenta: solo si el par es chico (cada par agrega un hueco al pie)
    var PAG_MAX_FILA = Math.round(PAG_ALTO_UTIL * 0.47);

    function _pagMargen(n) {
        var m = n && n.margin;
        if (m == null) return [0, 0, 0, 0];
        if (typeof m === 'number') return [m, m, m, m];
        if (m.length === 2) return [m[0], m[1], m[0], m[1]];
        return [m[0] || 0, m[1] || 0, m[2] || 0, m[3] || 0];
    }
    function _pagTexto(t) {
        if (t == null) return '';
        if (typeof t === 'string' || typeof t === 'number') return String(t);
        if (Array.isArray(t)) return t.map(_pagTexto).join('');
        if (typeof t === 'object') return _pagTexto(t.text);
        return '';
    }
    function _pagLineas(str, w, fs) {
        var n = 0;
        String(str).split('\n').forEach(function (l) { n += Math.max(1, Math.ceil(l.length * fs * 0.5 / Math.max(20, w))); });
        return n;
    }
    function _pagAnchos(t, w, ncols) {
        var fijo = 0, flex = 0, ws = [];
        for (var i = 0; i < ncols; i++) {
            var a = Array.isArray(t.widths) ? t.widths[i] : '*';
            if (typeof a === 'number') { ws.push(a); fijo += a; } else { ws.push(null); flex++; }
        }
        var resto = Math.max(30 * flex, w - fijo);
        return ws.map(function (a) { return a == null ? resto / flex : a; });
    }
    /** Alto estimado (pt) de un nodo pdfMake en un ancho dado. */
    function estimarAlto(n, w, fs) {
        if (n == null) return 0;
        if (typeof n === 'string' || typeof n === 'number') return _pagLineas(n, w, fs) * fs * 1.2;
        if (Array.isArray(n)) return n.reduce(function (a, x) { return a + estimarAlto(x, w, fs); }, 0);
        if (typeof n !== 'object') return 0;
        var mg = _pagMargen(n), wi = Math.max(20, w - mg[0] - mg[2]), f = n.fontSize || fs, h = 0;
        if (n.image) h = n.height || (n.fit ? n.fit[1] : (n.width ? n.width * 0.75 : 100));
        else if (n.table && n.table.body) h = _pagFilas(n.table, wi, f).reduce(function (a, x) { return a + x; }, 0);
        else if (Array.isArray(n.stack)) h = n.stack.reduce(function (a, x) { return a + estimarAlto(x, wi, f); }, 0);
        else if (Array.isArray(n.ul) || Array.isArray(n.ol)) h = (n.ul || n.ol).reduce(function (a, x) { return a + estimarAlto(x, wi - 15, f); }, 0);
        else if (Array.isArray(n.columns)) {
            var cw = _pagAnchos({ widths: n.columns.map(function (c) { return c && c.width; }) }, wi, n.columns.length);
            h = n.columns.reduce(function (a, c, i) { return Math.max(a, estimarAlto(c, cw[i], f)); }, 0);
        } else if (n.text != null) h = _pagLineas(_pagTexto(n.text), wi, f) * f * (n.lineHeight || 1.2);
        else if (n.canvas) h = 20;
        return h + mg[1] + mg[3];
    }
    /** Altos estimados de cada fila de una tabla (incluye el relleno de las celdas). */
    function _pagFilas(t, w, fs) {
        var ncols = Math.max(Array.isArray(t.widths) ? t.widths.length : 0, t.body[0] ? t.body[0].length : 0, 1);
        var cw = _pagAnchos(t, w, ncols);
        return t.body.map(function (fila) {
            if (!Array.isArray(fila)) return 0;
            var max = 0, col = 0;
            fila.forEach(function (c) {
                var span = (c && c.colSpan) || 1, ancho = 0;
                for (var k = 0; k < span; k++) ancho += cw[col + k] || 0;
                col += span;
                max = Math.max(max, estimarAlto(c, Math.max(20, ancho - 12), fs));
            });
            return max + 10;
        });
    }
    /** Una celda que ocupa TODO el ancho de la tabla (subencabezado de grupo): no mezcla filas, se puede tratar como una fila mas. */
    function _celdaAnchoCompleto(c, ncols) { return c && c.colSpan > 1 && c.colSpan >= ncols; }
    /** Tabla con celdas combinadas que NO sean subencabezados de ancho completo (esas si traban dontBreakRows en pdfMake). */
    function _pagTablaConSpan(t) {
        var ncols = Array.isArray(t.widths) ? t.widths.length : 0;
        return t.body.some(function (f) { return Array.isArray(f) && f.some(function (c) { return c && ((c.colSpan > 1 && !_celdaAnchoCompleto(c, ncols)) || c.rowSpan > 1); }); });
    }

    /** Tabla con algun subencabezado de ancho completo. */
    function _pagConSubencabezado(t) {
        var ncols = Array.isArray(t.widths) ? t.widths.length : 0;
        return t.body.some(function (f) { return Array.isArray(f) && f.some(function (c) { return _celdaAnchoCompleto(c, ncols); }); });
    }

    /** Texto corto que termina en «:» y presenta el bloque que sigue (rotulo). */
    function _esRotulo(n) {
        return !!n && typeof n === 'object' && typeof n.text === 'string' && !n.table && !n.stack && !n.headlineLevel && !n.pageBreak
            && /^(Resultado de Ejecución|Criterios de verificación|Hallazgos \/ Desvíos):\s*$/.test(n.text);
    }

    /** Altura minima que necesita un bloque para empezar en una pagina sin quedar cortado de forma fea (encabezado + primera fila, o los primeros renglones). */
    function _pagNecesidad(n, w) {
        if (n == null || typeof n !== 'object') return 24;
        var mg = _pagMargen(n), wi = Math.max(20, w - mg[0] - mg[2]), f = n.fontSize || 10, h;
        if (n.unbreakable) return estimarAlto(n, w, 10);
        if (n.table && Array.isArray(n.table.body)) {
            var t = n.table, hs = _pagFilas(t, wi, f), hr = t.headerRows || 0, cab = 0, i;
            for (i = 0; i < hr && i < hs.length; i++) cab += hs[i];
            var primera = hs[hr] || 0;
            h = cab + ((t.dontBreakRows || t.keepWithHeaderRows) ? primera : Math.min(primera, 40));
        } else if (Array.isArray(n.stack) && n.stack.length) {
            // se acumulan los hijos mientras sean textos cortos: lo que viene despues del ultimo texto corto tambien tiene que entrar
            h = 0;
            for (var k = 0; k < n.stack.length && k < 4; k++) {
                var hijo = n.stack[k];
                h += _pagNecesidad(hijo, wi);
                var corto = hijo && typeof hijo === 'object' && hijo.text != null && !hijo.table && !hijo.stack && estimarAlto(hijo, wi, f) < 45;
                if (!corto) break;
            }
        } else if (Array.isArray(n.columns)) {
            h = n.columns.reduce(function (a, c) { return Math.max(a, Math.min(estimarAlto(c, wi / n.columns.length, f), 60)); }, 0);
        } else {
            h = Math.min(estimarAlto(n, w, 10), 3 * f * 1.3 + 4);
        }
        return h + mg[1];
    }
    /**
     * Ajusta `unbreakable` y `dontBreakRows` por altura estimada (ver el bloque de arriba). Va ANTES de sanitizeContentTree.
     * @param {Array} nodes - contenido pdfMake
     * @param {number} [w] - ancho disponible
     * @param {boolean} [anidada] - dentro de una celda de otra tabla (no se activa dontBreakRows por defecto)
     */
    function ajustarPaginacion(nodes, w, anidada, dentroUnbreakable) {
        if (!Array.isArray(nodes)) return;
        w = w || 511;
        // Un rotulo suelto («Resultado de Ejecución:», «Criterios de verificación:») va junto con el bloque que presenta: si el par
        // es chico se lo envuelve en un unbreakable (no puede quedar el rotulo al pie y su contenido en la pagina siguiente).
        if (!anidada && !dentroUnbreakable) {
            for (var i = 0; i < nodes.length - 1; i++) {
                var rot = nodes[i], sig = nodes[i + 1];
                if (_esRotulo(rot) && /^(Resultado|Criterios)/.test(rot.text) && sig && typeof sig === 'object' && !sig.headlineLevel && !sig.unbreakable && !sig.pageBreak
                        && estimarAlto([rot, sig], w, 10) <= PAG_MAX_ROTULO) {
                    nodes.splice(i, 2, { unbreakable: true, stack: [rot, sig] });
                } else if (_esRotulo(rot) && /^(Resultado|Hallazgos)/.test(rot.text) && sig && typeof sig === 'object' && !sig.headlineLevel && !sig.pageBreak) {
                    // el par es grande: no se lo puede mantener entero, pero el rotulo se trata como un titulo (headlineLevel 3) para que
                    // no quede al pie con lo que presenta en la pagina siguiente (lo resuelve pageBreakBefore con la necesidad anotada abajo)
                    rot.headlineLevel = 3;
                }
            }
        }
        nodes.forEach(function (n) {
            if (!n || typeof n !== 'object') return;
            // el callback pageBreakBefore no es fiable dentro de un unbreakable (pdfMake parte el bloque y pierde su resto): el bloque ya viaja entero
            if (dentroUnbreakable && n.headlineLevel) delete n.headlineLevel;
            var mg = _pagMargen(n), wi = Math.max(20, w - mg[0] - mg[2]);
            // un unbreakable dentro de otro unbreakable hace que pdfMake pierda el bloque interior: solo vale el de afuera
            if (n.unbreakable && (dentroUnbreakable || estimarAlto(n, w, 10) > PAG_MAX_BLOQUE)) delete n.unbreakable;
            var bloqueado = dentroUnbreakable || n.unbreakable === true;
            if (n.table && Array.isArray(n.table.body)) {
                var t = n.table, hs = _pagFilas(t, wi, n.fontSize || 10), maxFila = hs.reduce(function (a, x) { return Math.max(a, x); }, 0);
                var puedeIndivisible = maxFila <= PAG_MAX_FILA;
                // `pegarSubencabezados`: la tabla trae cada franja de grupo fundida con su primera fila en una fila indivisible (mas alta que una fila comun): el tope de filas chicas no se le aplica
                var capSub = n.pegarSubencabezados !== true && _pagConSubencabezado(t) && maxFila > PAG_MAX_FILA_SUB;
                if (t.dontBreakRows && (!puedeIndivisible || capSub)) { t.dontBreakRows = false; delete t.keepWithHeaderRows; }
                else if (t.dontBreakRows === undefined && !anidada && !bloqueado && t.body.length > 1 && puedeIndivisible && !_pagTablaConSpan(t)
                        && !capSub) t.dontBreakRows = true;
                // el encabezado no queda solo al pie de una pagina con sus filas en la siguiente: se lo mantiene con la primera fila
                // de datos siempre que ESA fila sea chica (el grupo encabezado + fila no puede pasar de una pagina)
                if (!anidada && !bloqueado && t.headerRows === 1 && t.body.length > 1 && t.keepWithHeaderRows === undefined && !_pagTablaConSpan(t) && (hs[0] + hs[1]) <= PAG_MAX_FILA) t.keepWithHeaderRows = 1;
                var cw = _pagAnchos(t, wi, Math.max(Array.isArray(t.widths) ? t.widths.length : 0, 1));
                t.body.forEach(function (fila) {
                    if (!Array.isArray(fila)) return;
                    fila.forEach(function (c, i) { if (c && typeof c === 'object') ajustarPaginacion([c], Math.max(20, (cw[i] || wi) - 12), true, bloqueado); });
                });
            }
            if (Array.isArray(n.stack)) ajustarPaginacion(n.stack, wi, anidada, bloqueado);
            if (Array.isArray(n.columns)) ajustarPaginacion(n.columns, wi, anidada, bloqueado);
            if (Array.isArray(n.ul)) ajustarPaginacion(n.ul, wi - 15, anidada, bloqueado);
            if (Array.isArray(n.ol)) ajustarPaginacion(n.ol, wi - 15, anidada, bloqueado);
        });
        // A cada titulo (en la raiz o en un bloque sin unbreakable) se le anota cuanto necesita el contenido que le sigue; VS.tema.pageBreakBefore lo usa para no
        // dejar el titulo solo al pie cuando ese contenido (encabezado + primera fila) no entra en lo que queda de pagina.
        if (!anidada && !dentroUnbreakable) {
            nodes.forEach(function (n, i) {
                if (!n || !n.headlineLevel) return;
                var total = 0, hay = false;
                for (var j = i + 1; j < nodes.length && j < i + 5; j++) {
                    var h = nodes[j];
                    if (!h || h.headlineLevel) break;
                    total += _pagNecesidad(h, w);
                    hay = true;
                    // se acumulan los bloques siguientes mientras sean cortos (introduccion, nota): el primero grande tambien tiene que entrar
                    if (typeof h !== 'object' || h.unbreakable || h.table || estimarAlto(h, w, 10) >= 45) break;
                }
                // pdfMake entrega a pageBreakBefore una copia con pocas propiedades (text, style, headlineLevel...); un `id` en el titulo
                // cuelga la maquetacion y una tabla global por texto se contaminaba entre documentos (el Libro y los tests renderizan varios).
                // La cifra viaja en el propio headlineLevel del titulo: nivel (1-9) + 10 x puntos que necesita lo que le sigue.
                if (hay && n.headlineLevel === 3 && typeof n.text === "string" && /:\s*$/.test(n.text)) total = Math.min(total, PAG_NEC_ROTULO);
                if (hay) n.headlineLevel = (n.headlineLevel % 10) + 10 * Math.round(total);
            });
        }
    }

    function sanitizeContentTree(nodes, insideUnbreakable) {
        if (!Array.isArray(nodes)) return;
        nodes.forEach(function (node) {
            if (!node || typeof node !== 'object') return;
            if (node.table && node.table.body) {
                var widthsLen = Array.isArray(node.table.widths) ? node.table.widths.length : 0;
                var hasColSpan = false;
                // Bug crítico de pdfMake: usa body[0].length como límite del loop de
                // medición de columnas y accede a widths[i] para cada i < body[0].length.
                // Si widths[i] es undefined → "Cannot set properties of undefined (setting '_minWidth')".
                // Fix: extender widths con '*' hasta igualar body[0].length.
                if (widthsLen > 0 && node.table.body.length > 0 && Array.isArray(node.table.body[0])) {
                    while (node.table.widths.length < node.table.body[0].length) {
                        node.table.widths.push('*');
                    }
                    widthsLen = node.table.widths.length;
                }
                node.table.body = node.table.body.map(function (row) {
                    if (!Array.isArray(row)) return row;
                    // Pad si la fila es más corta que widths
                    while (widthsLen > 0 && row.length < widthsLen) row.push({});
                    return row.map(function (cell) {
                        if (cell === undefined || cell === null) return {};
                        if (cell && cell.colSpan && cell.colSpan > 1 && !(widthsLen > 0 && cell.colSpan >= widthsLen)) hasColSpan = true;   // un subencabezado de ancho completo no traba dontBreakRows
                        return cell;
                    });
                });
                // dontBreakRows: true dentro de un bloque unbreakable o con colSpan
                // desencadena bugs internos de pdfMake → forzar false
                if (node.table.dontBreakRows && (insideUnbreakable || hasColSpan)) {
                    node.table.dontBreakRows = false;
                }
                node.table.body.forEach(function (row) {
                    if (Array.isArray(row)) sanitizeContentTree(row, insideUnbreakable);
                });
            }
            if (Array.isArray(node.stack)) {
                // Propagar insideUnbreakable=true si este nodo es unbreakable
                sanitizeContentTree(node.stack, insideUnbreakable || node.unbreakable === true);
            }
            if (Array.isArray(node.columns)) sanitizeContentTree(node.columns, insideUnbreakable);
            if (Array.isArray(node.ul)) sanitizeContentTree(node.ul, insideUnbreakable);
            if (Array.isArray(node.ol)) sanitizeContentTree(node.ol, insideUnbreakable);
        });
    }

    /**
     * Estado de marca de agua de un documento: 'approved' | 'in_review' | 'draft' | 'none'.
     * Segun el estado que declara el propio JSON; con un proyecto activo el PDF sale sin marca de estado
     * (asi se comportaba cuando el estado local, que nunca cambiaba, devolvia siempre "borrador").
     * 'none' y 'draft' = sin marca de agua. Lo usan la exportacion individual y el Libro de Validacion.
     */
    function estadoMarcaAgua(data) {
        const hayProyectoActivo = !!(VS.projects && VS.projects.getActiveId && VS.projects.getActiveId());
        if (hayProyectoActivo) return 'draft';
        const rawEstado = (data.document && (data.document.estado || data.document.status)) ||
                          data.estado ||
                          (data.metadata && data.metadata.estado);
        if (rawEstado) {
            const s = String(rawEstado).toLowerCase().replace(/[\s-]/g, '_');
            if (s === 'aprobado' || s === 'approved' || s === 'locked') return 'approved';
            if (s === 'en_revision' || s === 'in_review' || s === 'revision') return 'in_review';
            if (s === 'borrador' || s === 'draft') return 'draft';
        }
        return 'none';
    }

    /**
     * Arma el contenido pdfMake de UN documento (portada + control/aprobaciones + firmas selladas + trazabilidad +
     * contenido del tipo), ya clonado y saneado. Es el camino unico: renderDocument lo usa para la exportacion
     * individual y book-builder para cada capitulo del Libro, de modo que un documento se ve igual suelto y en el Libro.
     * Sincrono: el logo debe estar cargado antes (renderDocument y el Libro lo cargan).
     * @param {Object} data - JSON del documento
     * @param {string} [tipo] - tipo del documento si el JSON no trae `type` (el Libro conoce el tipo de cada entrada)
     * @param {Object} [opciones] - `portada`: nodos que reemplazan a la portada del documento (la tapa azul del Libro de Firmas suelto)
     * @returns {Array} nodos pdfMake (ningun objeto compartido con `data`)
     */
    function armarContenidoDocumento(data, tipo, opciones) {
        tipo = (data && data.type) || tipo;
        if (!data || !tipo) throw new Error('JSON invalido: falta el campo "type"');
        const renderer = VS.renderers[tipo];
        if (!renderer) {
            throw new Error(`No hay renderer registrado para el tipo "${tipo}". Tipos disponibles: ${Object.keys(VS.renderers).join(', ') || '(ninguno)'}`);
        }
        const tb = VS.templateBase;
        if (!tb) throw new Error('templateBase no esta cargado. Verifica el orden de scripts.');

        // 1. Portada
        const cover = (opciones && Array.isArray(opciones.portada)) ? opciones.portada : tb.buildCoverPage(data);
        // 2. Control de cambios + Matriz de aprobaciones
        const controlAndAppr = tb.buildControlAndApprovalsPage(data);
        // 3. TRAZABILIDAD DOCUMENTAL (auto-inyectada si data.trazabilidad.schemaVersion === '2.0')
        //    Aplica universalmente a todos los doc types — auditor ve la cadena de
        //    referencias antes de leer la sección 1. Si trazabilidad es v1 (strings)
        //    o ausente, el helper devuelve [] y no se inserta nada.
        const trazabilidadBlock = (VS.shared && VS.shared.renderTrazabilidadDetallada)
            ? VS.shared.renderTrazabilidadDetallada(data, tb)
            : [];
        // 3b. Firmas electrónicas selladas (Suite de Firmas): solo si el dato viene y no está vacío;
        //     sin él, la definición pdfMake queda idéntica a la anterior.
        const sealedBlock = (Array.isArray(data._sealedSigners) && data._sealedSigners.length > 0
            && VS.shared && VS.shared.renderSealedSigners)
            ? VS.shared.renderSealedSigners(data._sealedSigners, tb, data)
            : [];
        if (sealedBlock.length) sealedBlock[sealedBlock.length - 1].pageBreak = 'after';
        // 4. Contenido específico del tipo de documento
        // 'tabla-firmas-final' es un tipo eliminado: los proyectos viejos lo traen en cada documento. Solo el AEX lo dibuja; para el resto
        // el renderer recibe una COPIA sin esas secciones (no se mutan los datos: el editor y el Libro siguen viendo la seccion) y asi no
        // sale la linea roja de «tipo desconocido» ni se corre la numeracion. Un tipo realmente desconocido sigue avisando.
        const datosRender = (tipo !== 'AEX' && Array.isArray(data.secciones) && data.secciones.some(s => s && s.tipo === 'tabla-firmas-final'))
            ? Object.assign({}, data, { secciones: data.secciones.filter(s => !(s && s.tipo === 'tabla-firmas-final')) })
            : data;
        const specific = renderer(datosRender) || [];

        // Clon profundo: los renderers de sección devuelven a menudo referencias directas
        // a objetos guardados dentro de `data` (el documento editable en memoria, p.ej. el
        // JSON detrás de "Vista documento"). pdfMake MUTA los nodos que recibe durante el
        // layout — les agrega _margin, positions, pageBreakCalculated, startPosition, etc. —
        // y sanitizeContentTree() de acá abajo también modifica en el lugar. Sin clonar antes
        // de eso, cada preview o descarga iba dejando esa "basura" interna de pdfMake pegada
        // al documento que se sigue editando, y si se guardaba así quedaba persistida (se veía
        // como JSON crudo en vez del texto/tabla real). El clon tambien evita el defecto de
        // pdfMake de reutilizar un mismo nodo en dos lugares (el Libro arma varios documentos).
        const content = clonarArbol(
            [...cover, ...controlAndAppr, ...sealedBlock, ...trazabilidadBlock, ...specific]
        );

        // Paginacion por altura estimada: ningun unbreakable / fila indivisible mas alta que una pagina (pdfMake la omite).
        ajustarPaginacion(content);
        // Sanitizar todo el árbol de contenido: pdfMake crashea con undefined en celdas de tabla
        sanitizeContentTree(content);
        // Columnas de identificadores (TC-OQ-029...) con ancho suficiente para no partirse en varios renglones.
        if (tb.vsAjustarColumnasId) tb.vsAjustarColumnasId(content);
        // Sustituir los glifos que la fuente embebida no cubre (saldrían como cuadrito).
        // Va sobre el clon, nunca sobre el documento original.
        sanitizeGlyphs(content);
        return content;
    }

    // Tapa y contratapa del Libro de Firmas suelto: las arma el tema (VS.tema.libroTapa / libroContratapa / paginaAzul). Sin version.
    function marcaDelLibroFirmas(data, marcaBlanca) {
        const pk = data.package || {};
        const b = !marcaBlanca && data._partnerBranding && data._partnerBranding.logo ? data._partnerBranding : null;
        const cons = String(pk.consultant || '').trim(), i = cons.indexOf(' ');
        return {
            marcaBlanca: marcaBlanca,
            nombreMarca: marcaBlanca ? VS.templateBase.marcaBlancaDe(data).nombre : '',
            consultora: !cons ? null : (i < 0 ? [cons.toUpperCase(), ''] : [cons.slice(0, i).toUpperCase(), cons.slice(i + 1).toUpperCase()]),
            logoCliente: b ? { logo: b.logo, nombre: b.name || '' } : null
        };
    }
    // Metadatos del PDF suelto: titulo y codigo del documento, mas la autoria de la marca. Nada mas.
    function infoDelDocumento(data, marcaBlanca) {
        const doc = data.document || {};
        const conCodigo = doc.code || (data.package && data.package.code);
        const titulo = [doc.titleEs || data.titleEs || doc.headerTitle, conCodigo ? VS.templateBase.getDocumentCode(data) : '']
            .filter(Boolean).join(' — ').replace(/\s+/g, ' ').trim();
        return Object.assign(titulo ? { title: titulo } : {}, VS.templateBase.autoriaPdf(marcaBlanca));
    }
    function hoyCorto() { try { return new Date().toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' }); } catch (e) { return ''; } }
    function tapaLibroFirmas(data, marcaBlanca) {
        const T = VS.tema, pk = data.package || {}, doc = data.document || {};
        const sub = [];
        if (pk.systemSubtitle) sub.push(pk.systemSubtitle);
        if (pk.systemVersion) sub.push('Versión ' + pk.systemVersion);
        const datos = [['Código del documento', VS.templateBase.getDocumentCode(data)], ['Código del proyecto', pk.code], ['Organización', pk.client], ['Estado', doc.status]];
        if (doc.extras && typeof doc.extras === 'object') Object.keys(doc.extras).forEach(k => datos.push([k, doc.extras[k]]));
        return [T.paginaAzul({ marcaBlanca: marcaBlanca, sinTexto: true })].concat(T.libroTapa(Object.assign(marcaDelLibroFirmas(data, marcaBlanca), {
            titulo: 'Libro de\nFirmas', sistema: pk.systemName || '', sistemaSub: sub.join(' — '), datos: datos.filter(d => d[1])
        })));
    }
    function contratapaLibroFirmas(data, marcaBlanca) {
        const T = VS.tema, pk = data.package || {};
        const lineas = [];
        if (pk.systemName) lineas.push({ texto: pk.systemName, tipo: 'sistema' });
        lineas.push({ texto: (pk.code ? 'Proyecto ' + pk.code + ' · ' : '') + 'Generado el ' + hoyCorto(), tipo: 'suave' });
        return [{ text: '', pageBreak: 'after' }, T.paginaAzul({ marcaBlanca: marcaBlanca, sinTexto: true })]
            .concat(T.libroContratapa(Object.assign(marcaDelLibroFirmas(data, marcaBlanca), { titulo: 'Fin del libro de\nFirmas', lineas: lineas })));
    }

    /**
     * Renderiza un documento completo a partir de su JSON.
     * @param {Object} data - JSON del documento (con type, package, document, etc.)
     * @param {Object} [options]
     * @param {boolean} [options.download=true] - Si descargar el PDF generado
     * @param {string} [options.fileName] - Nombre del archivo de salida
     * @param {boolean} [options.openInNewTab=false] - Abrir en nueva pestaña en vez de descargar
     * @returns {Promise<Blob>} Blob del PDF generado
     */
    async function renderDocument(data, options) {
        options = options || {};
        if (!data || !data.type) {
            throw new Error('JSON invalido: falta el campo "type"');
        }

        const renderer = VS.renderers[data.type];
        if (!renderer) {
            throw new Error(`No hay renderer registrado para el tipo "${data.type}". Tipos disponibles: ${Object.keys(VS.renderers).join(', ') || '(ninguno)'}`);
        }

        const tb = VS.templateBase;
        if (!tb) {
            throw new Error('templateBase no esta cargado. Verifica el orden de scripts.');
        }

        // Auto-cargar logo si no esta seteado todavia
        if (!global.VS_LOGO_DATAURL) {
            await tryAutoLoadLogo();
        }

        // Contenido del documento (portada, control, firmas selladas, trazabilidad y especifico), clonado y saneado:
        // el MISMO camino que usa el Libro de Validacion para cada capitulo.
        // El Libro de Firmas suelto (un registro que se genera) abre con una tapa azul y cierra con una contratapa, como el Libro de
        // Validacion; options.marcaBlanca === true (o data._marcaBlanca) lo arma sin la marca de DRP.
        const conTapa = data.type === 'LIBRO_FIRMAS' && options.sinTapaAzul !== true && !!VS.tema.libroTapa;
        const mbDato = tb.marcaBlancaDe(data);
        const marcaBlanca = options.marcaBlanca === true || mbDato.activa;
        if (marcaBlanca) {
            data = Object.assign({}, data, { _marcaBlanca: true, _marcaBlancaNombre: typeof options.marcaBlancaNombre === 'string' ? options.marcaBlancaNombre.trim() : mbDato.nombre });
        }
        const content = conTapa
            ? [].concat(tapaLibroFirmas(data, marcaBlanca), armarContenidoDocumento(data, undefined, { portada: [] }), contratapaLibroFirmas(data, marcaBlanca))
            : armarContenidoDocumento(data);
        const wfState = estadoMarcaAgua(data);

        // Definir el documento pdfMake
        const docDefinition = {
            pageSize: 'A4',
            pageOrientation: 'portrait',
            pageMargins: tb.PAGE_MARGINS,
            content: content,
            info: infoDelDocumento(data, marcaBlanca),
            background: conTapa ? undefined : tb.buildBackground(data),     // con tapa azul el copyright de la portada no se dibuja
            header: function (currentPage, pageCount) {
                if (conTapa && currentPage === pageCount) return null;      // contratapa
                return tb.buildPageHeader(data, currentPage, pageCount);
            },
            footer: function (currentPage, pageCount) {
                // Tapa y contratapa: la franja lima lleva su texto desde el pie (como contenido caeria bajo el margen y saltaria de pagina).
                if (conTapa && (currentPage === 1 || currentPage === pageCount)) return VS.tema.franjaTexto({ enPie: true, izquierda: (data.package || {}).code || '', derecha: hoyCorto() });
                if (conTapa) return tb.buildPageFooter(data, currentPage, pageCount - 1);
                return tb.buildPageFooter(data, currentPage, pageCount);
            },
            // Layouts con nombre del tema (una tabla puede pedir layout: 'estandar', 'densa'...)
            tableLayouts: VS.tema.layouts,
            // Un titulo no queda solo al pie de una pagina
            pageBreakBefore: VS.tema.pageBreakBefore,
            defaultStyle: {
                fontSize: VS.tema.tamano.cuerpo,
                color: tb.VS_COLORS.text,
                lineHeight: 1.3
            }
        };

        // Marca de agua según estado (la define el tema): 'none' y 'draft' = sin marca (borrador es el estado normal de trabajo)
        const marca = VS.tema.marcaAgua(wfState);
        if (marca) docDefinition.watermark = marca;

        // Nombre del archivo
        const fileName = options.fileName || `${tb.getDocumentCode(data).replace(/[^a-zA-Z0-9_-]/g, '_')}.pdf`;

        // Generar
        return new Promise((resolve, reject) => {
            try {
                if (typeof pdfMake === 'undefined') {
                    reject(new Error('pdfMake no esta cargado'));
                    return;
                }
                const pdfDoc = pdfMake.createPdf(docDefinition);
                const alFallar = (r) => { if (r && typeof r.catch === 'function') r.catch(reject); };
                if (options.openInNewTab) {
                    pdfDoc.open();
                    resolve(null);
                } else if (options.download !== false) {
                    // Generar UNA sola vez con getBlob y descargar desde el blob.
                    // Llamar download() y getBlob() por separado hace que pdfMake
                    // genere el PDF DOS veces — la segunda corre sobre nodos ya
                    // mutados por la primera y puede crashear.
                    alFallar(pdfDoc.getBlob(function (blob) {
                        var url = URL.createObjectURL(blob);
                        var a = document.createElement('a');
                        a.href = url;
                        a.download = fileName;
                        document.body.appendChild(a);
                        a.click();
                        setTimeout(function () {
                            document.body.removeChild(a);
                            URL.revokeObjectURL(url);
                        }, 10000);
                        resolve(blob);
                    }));
                } else {
                    alFallar(pdfDoc.getBlob(blob => resolve(blob)));
                }
            } catch (e) {
                reject(e);
            }
        });
    }

    /**
     * Valida que un JSON tenga los campos minimos requeridos.
     * Devuelve { ok: true } o { ok: false, errors: [...] }
     */
    function validateDocumentJson(data) {
        const errors = [];
        if (!data) { errors.push('JSON vacio'); return { ok: false, errors }; }
        if (!data.type) errors.push('Falta campo "type"');
        if (!data.package) errors.push('Falta campo "package"');
        else {
            if (!data.package.code && !(data.document && data.document.code)) errors.push('Falta package.code');
            if (!data.package.systemName) errors.push('Falta package.systemName');
            if (!data.package.client) errors.push('Falta package.client');
        }
        if (!data.document) errors.push('Falta campo "document"');
        else {
            if (!data.document.titleEs && !data.titleEs) errors.push('Falta document.titleEs');
            if (!data.document.version && data.type !== 'LIBRO_FIRMAS') errors.push('Falta document.version');   // el Libro de Firmas no es un documento versionado
        }
        if (!Array.isArray(data.matrizAprobaciones)) {
            errors.push('matrizAprobaciones debe ser un array (puede estar vacio)');
        }
        if (!Array.isArray(data.controlCambios)) {
            errors.push('controlCambios debe ser un array (puede estar vacio)');
        }
        return errors.length === 0 ? { ok: true } : { ok: false, errors };
    }

    /**
     * Intenta cargar automaticamente el logo desde js/validation-suite/assets/logo-drp.png
     * Si falla (404), no hace nada y la portada queda sin logo.
     */
    async function tryAutoLoadLogo() {
        // Prioridad 1: logo del cliente configurado en ConfigStore
        if (typeof ConfigStore !== 'undefined') {
            const cfg = ConfigStore.load();
            if (cfg.organizacion && cfg.organizacion.logo) {
                VS.templateBase.setLogoDataUrl(cfg.organizacion.logo, true);
                return;
            }
        }
        // Prioridad 2: logo-drp.png como fallback
        try {
            const resp = await fetch('/js/validation-suite/assets/logo-drp.png');
            if (!resp.ok) return;
            const blob = await resp.blob();
            const dataUrl = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.onerror = reject;
                reader.readAsDataURL(blob);
            });
            VS.templateBase.setLogoDataUrl(dataUrl);
        } catch (e) {
            // Sin logo, sigue sin error
        }
    }

    /**
     * Empresa partner/cliente del proyecto activo, si está configurada (opcional).
     * Solo tiene sentido en la Suite de Validación -- ahí vive /api/projects/{id} y
     * VS.projects.getActiveId(). En Firmas la marca ya llega embebida en data._partnerBranding
     * desde el propio backend (bridge de push + endpoints de render), así que esta función
     * no se usa ahí, aunque el archivo esté vendorizado igual.
     * Devuelve null si no hay proyecto activo, no está configurada, o falla el fetch --
     * nunca rompe el render por esto.
     */
    const _ultimaMarca = new Map();   // proyecto -> ultima marca leida bien del servidor (null = sin marca propia)
    async function fetchPartnerBranding() {
        try {
            const projId = global.ValidationSuite && global.ValidationSuite.projects
                && global.ValidationSuite.projects.getActiveId
                ? global.ValidationSuite.projects.getActiveId() : null;
            if (!projId) return null;
            // Si la consulta falla se reintenta una vez y, si sigue fallando, vale la ultima marca conocida de ESTE proyecto:
            // un proyecto de marca blanca no debe salir con logos por una falla pasajera del servidor.
            let resp = null;
            for (let intento = 0; intento < 2 && !(resp && resp.ok); intento++) {
                try { resp = await fetch(`/api/projects/${encodeURIComponent(projId)}`, { credentials: 'include' }); } catch (e) { resp = null; }
            }
            if (!resp || !resp.ok) return _ultimaMarca.has(projId) ? _ultimaMarca.get(projId) : null;
            const data = await resp.json();
            const proj = data && data.project;
            // Gateado por el LOGO, no por el nombre -- projects.cliente YA es el campo de
            // nombre (no hay un "partner_name" separado, ver _api_project_set_branding en
            // server.py). Esto estaba desalineado con el backend desde la reconciliación
            // cliente/partner_name: seguía pidiendo partner_name, que el backend ya no manda
            // -- encontrado en revisión de Codex, 2026-09-19 (la función siempre devolvía
            // null en la práctica).
            if (!proj) return null;
            // Marca blanca del proyecto (sin ningun logo; solo el nombre en texto): viaja en la misma marca, y quien arma el PDF
            // (template-base.js: marcaBlancaDe) la respeta antes que el logo.
            const marcaBlanca = proj.marca_blanca === true;
            if (!proj.partner_logo && !marcaBlanca) { _ultimaMarca.set(projId, null); return null; }
            const marca = { name: proj.cliente || '', logo: proj.partner_logo || null };
            if (marcaBlanca) { marca.marcaBlanca = true; marca.marcaBlancaNombre = typeof proj.marca_blanca_nombre === 'string' ? proj.marca_blanca_nombre : ''; }
            _ultimaMarca.set(projId, marca);
            return marca;
        } catch (e) {
            return null;
        }
    }

    // Export al global
    VS.renderDocument = renderDocument;
    VS.armarContenidoDocumento = armarContenidoDocumento;
    VS.paginacion = { estimarAlto: estimarAlto, ajustarPaginacion: ajustarPaginacion, maxBloque: PAG_MAX_BLOQUE, maxFila: PAG_MAX_FILA };
    VS.sanitizarGlifos = sanitizeGlyphs;
    VS.clonarArbol = clonarArbol;
    VS.estadoMarcaAgua = estadoMarcaAgua;
    VS.registerRenderer = registerRenderer;
    VS.validateDocumentJson = validateDocumentJson;
    VS.fetchPartnerBranding = fetchPartnerBranding;
    VS.tryAutoLoadLogo = tryAutoLoadLogo;

})(window);
