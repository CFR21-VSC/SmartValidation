/* ====================================================================
   VALIDATION SUITE — TEMA DE DOCUMENTOS (formato vigente de DRP Assurance)

   UN solo lugar de estilos para el PDF de todos los tipos de documento y para el Libro de Validacion:
   paleta, tamanos de letra, margenes de pagina, titulos, layouts de tabla con nombre, colores de estado,
   y los valores de portada, encabezado, pie y marca de agua.

   Los valores salen del motor de referencia de DRP (kit "drp-docgen", render.js). Cambiar el aspecto de los
   documentos es cambiar este archivo: las plantillas y los renderers compartidos no llevan colores, tamanos de
   letra, anchos ni layouts escritos a mano (los toman de VS.tema).

   Se carga ANTES de template-base.js. Sin dependencias; sin herramientas de build.
   Copia identica en la Suite de Firmas (hay una prueba que lo verifica).
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};

    // ===== Paleta =====
    const color = {
        primario: '#1e3a5f',      // azul marino DRP: titulos, encabezados de tabla, banda de portada
        secundario: '#2a5682',    // subtitulos (h2)
        texto: '#333333',
        textoSuave: '#555555',
        textoTenue: '#666666',
        pie: '#777777',
        grilla: '#3a3a3a',        // lineas de tabla
        lineaPie: '#b5bdc6',      // filete del pie y de cajas livianas
        kpiBorde: '#aab4bf',
        fondoSuave: '#eef3f8',    // cajas de aviso, filas destacadas
        separador: '#dbe4ee',     // fila de separador de modulo / titulo de tabla
        blanco: '#ffffff',
        // estados
        ok: '#1b7f3b',
        error: '#b42318',
        aviso: '#9a6700',
        naranja: '#b8591c',       // banda de decision / pendientes
        marcaAprobado: '#2e9e5b', // marca de agua "APROBADO"
        marcaRevision: '#999999', // marca de agua "EN REVISION"
        // fondos suaves para celdas de estado (derivados de los colores de estado)
        fondoOk: '#e7f4ea',
        fondoError: '#fdeceb',
        fondoAviso: '#fff3dc',
        fondoNaranja: '#fdeee3',
        fondoNeutro: '#f2f4f6'
    };

    // ===== Tamanos de letra (pt) =====
    const tamano = {
        micro: 6.5,       // encabezado/pie, notas minimas
        mini: 7,
        chico: 7.5,
        tabla: 8,         // cuerpo de tablas (<= 5 columnas)
        cuerpo: 8.5,      // parrafos, listas, cajas
        sub: 9.5,         // h2
        h1: 12.5,         // titulo de seccion
        banda: 12.5,      // sistema en la banda de portada
        kpi: 16,
        veredicto: 20,    // resultado del dictamen (informe de pruebas ejecutadas)
        titulo: 16.5,     // titulo del documento en portada
        portada: 19,      // nombre de la organizacion en portada
        tablaMedia: 7.2,  // tablas de 6 y 7 columnas
        tablaDensa: 6.6   // tablas de 8 o mas columnas
    };

    // ===== Pagina =====
    const ANCHO_A4 = 595.28;
    const margenes = [42, 78, 42, 50];                       // izquierda, arriba, derecha, abajo
    const anchoUtil = ANCHO_A4 - margenes[0] - margenes[2];  // 511.28
    const pagina = {
        tamano: 'A4',
        margenes: margenes,
        ancho: ANCHO_A4,
        alto: 841.89,
        anchoUtil: anchoUtil,
        anchoTabla: Math.floor(anchoUtil),                   // 511: lo que se reparte entre columnas (CONTENT_WIDTH)
        umbralTitulo: 720                                    // un titulo que empieza mas abajo pasa a la pagina siguiente
    };

    // ===== Relleno de celda (pt por lado) segun cantidad de columnas =====
    // El relleno y las lineas verticales (0,6 pt) los suma pdfMake FUERA de los widths: vsScaleWidths los descuenta.
    const GROSOR_LINEA = 0.6;
    const relleno = { estandar: 6, medio: 4, denso: 3 };

    function _layoutTabla(padLado, padVert) {
        return {
            hLineWidth: function () { return GROSOR_LINEA; },
            vLineWidth: function () { return GROSOR_LINEA; },
            hLineColor: function () { return color.grilla; },
            vLineColor: function () { return color.grilla; },
            paddingLeft: function () { return padLado; },
            paddingRight: function () { return padLado; },
            paddingTop: function () { return padVert; },
            paddingBottom: function () { return padVert; }
        };
    }

    // ===== Layouts con nombre =====
    //   estandar     tabla comun (hasta 5 columnas): grilla fina, relleno 6/5
    //   media        6 y 7 columnas: relleno 4/3
    //   densa        8 o mas columnas (FMEA, componentes, matrices de TC): relleno 3/2
    //   portadaDatos tabla de datos de la portada (etiqueta / valor centrados)
    //   banda        banda llena sin lineas (portada, banners de color, decision)
    //   caja         caja de aviso o conclusion: filete marino y fondo suave
    //   cajaLiviana  caja con filete fino de color neutro
    //   acento       tarjeta con barra lateral de color (la barra la fija vLineColor del nodo que la usa)
    //   dosColumnas  dos columnas lado a lado con separacion de 8 (escalas)
    //   sinLineas    sin lineas, relleno por defecto de pdfMake (banners, tarjetas)
    //   sinBorde     sin lineas ni relleno (maquetacion)
    //   veredicto    dos celdas sin relleno separadas por un filete vertical fino (resultado del dictamen y su explicacion)
    const layouts = {
        estandar: _layoutTabla(relleno.estandar, relleno.estandar - 1),
        media: _layoutTabla(relleno.medio, relleno.medio - 1),
        densa: _layoutTabla(relleno.denso, relleno.denso - 1),
        portadaDatos: {
            hLineWidth: function () { return GROSOR_LINEA; },
            vLineWidth: function () { return GROSOR_LINEA; },
            hLineColor: function () { return color.grilla; },
            vLineColor: function () { return color.grilla; },
            paddingLeft: function () { return 4; },
            paddingRight: function () { return 4; },
            paddingTop: function () { return 6; },
            paddingBottom: function () { return 6; }
        },
        // idem portadaDatos con menos relleno vertical: solo para la portada cuya tabla no entra en la hoja (ver portadaBloques)
        portadaDatosCompacta: {
            hLineWidth: function () { return GROSOR_LINEA; },
            vLineWidth: function () { return GROSOR_LINEA; },
            hLineColor: function () { return color.grilla; },
            vLineColor: function () { return color.grilla; },
            paddingLeft: function () { return 4; },
            paddingRight: function () { return 4; },
            paddingTop: function () { return 4; },
            paddingBottom: function () { return 4; }
        },
        banda: {
            hLineWidth: function () { return 0; },
            vLineWidth: function () { return 0; },
            paddingLeft: function () { return 14; },
            paddingRight: function () { return 14; },
            paddingTop: function () { return 12; },
            paddingBottom: function () { return 12; }
        },
        caja: {
            hLineWidth: function () { return 0.8; },
            vLineWidth: function () { return 0.8; },
            hLineColor: function () { return color.primario; },
            vLineColor: function () { return color.primario; },
            paddingLeft: function () { return 10; },
            paddingRight: function () { return 10; },
            paddingTop: function () { return 8; },
            paddingBottom: function () { return 8; }
        },
        cajaLiviana: {
            hLineWidth: function () { return 0.6; },
            vLineWidth: function () { return 0.6; },
            hLineColor: function () { return color.lineaPie; },
            vLineColor: function () { return color.lineaPie; },
            paddingLeft: function () { return 10; },
            paddingRight: function () { return 10; },
            paddingTop: function () { return 8; },
            paddingBottom: function () { return 8; }
        },
        acento: {
            hLineWidth: function () { return 0; },
            vLineWidth: function (i) { return i === 0 ? 3 : 0; },
            vLineColor: function () { return color.primario; },
            paddingLeft: function () { return 0; },
            paddingRight: function () { return 0; },
            paddingTop: function () { return 0; },
            paddingBottom: function () { return 0; }
        },
        // dos columnas lado a lado, sin lineas (tablas de escalas del RA y del IRA)
        dosColumnas: {
            hLineWidth: function () { return 0; },
            vLineWidth: function () { return 0; },
            paddingLeft: function (i) { return i === 0 ? 0 : 8; },
            paddingRight: function (i) { return i === 1 ? 0 : 8; },
            paddingTop: function (i) { return i === 0 ? 0 : 10; },
            paddingBottom: function (i) { return i === 1 ? 0 : 10; }
        },
        // sin lineas, con el relleno por defecto de pdfMake (4 / 2): maquetacion de banners y tarjetas
        sinLineas: {
            hLineWidth: function () { return 0; },
            vLineWidth: function () { return 0; },
            paddingLeft: function () { return 4; },
            paddingRight: function () { return 4; },
            paddingTop: function () { return 2; },
            paddingBottom: function () { return 2; }
        },
        sinBorde: {
            hLineWidth: function () { return 0; },
            vLineWidth: function () { return 0; },
            paddingLeft: function () { return 0; },
            paddingRight: function () { return 0; },
            paddingTop: function () { return 0; },
            paddingBottom: function () { return 0; }
        },
        veredicto: {
            hLineWidth: function () { return 0; },
            vLineWidth: function (i) { return i === 1 ? 0.8 : 0; },
            vLineColor: function () { return color.lineaPie; },
            paddingLeft: function () { return 0; },
            paddingRight: function () { return 0; },
            paddingTop: function () { return 0; },
            paddingBottom: function () { return 0; }
        }
    };

    /** Un layout por nombre. Devuelve un objeto NUEVO (sin compartir referencia) para que un renderer pueda ajustarlo. */
    function layout(nombre) {
        const base = layouts[nombre];
        if (!base) throw new Error('[tema] layout desconocido: ' + nombre);
        return Object.assign({}, base);
    }

    // `relleno` (opcional) de las cajas y tarjetas: 'lr' = sin relleno lateral; 'todo' = sin relleno; omitido = el de pdfMake (4 / 2).
    function _sinRelleno(l, relleno) {
        if (relleno === 'lr' || relleno === 'todo') {
            l.paddingLeft = function () { return 0; };
            l.paddingRight = function () { return 0; };
        }
        if (relleno === 'todo') {
            l.paddingTop = function () { return 0; };
            l.paddingBottom = function () { return 0; };
        }
        return l;
    }

    /** Tarjeta con barra lateral izquierda de `colorBarra` (grosor `ancho`, 3 por defecto) y sin otras lineas. */
    function layoutAcento(colorBarra, ancho, relleno) {
        const w = ancho == null ? 3 : ancho;
        return _sinRelleno({
            hLineWidth: function () { return 0; },
            vLineWidth: function (i) { return i === 0 ? w : 0; },
            vLineColor: function () { return colorBarra; }
        }, relleno);
    }

    /** Caja con borde del mismo color y grosor en los cuatro lados. */
    function layoutCaja(colorBorde, grosor, relleno) {
        const w = grosor == null ? 1 : grosor;
        return _sinRelleno({
            hLineWidth: function () { return w; },
            vLineWidth: function () { return w; },
            hLineColor: function () { return colorBorde; },
            vLineColor: function () { return colorBorde; }
        }, relleno);
    }

    /** Solo lineas horizontales (regla bajo la fila / entre filas) de `colorLinea`. */
    function layoutRegla(colorLinea, grosor) {
        const w = grosor == null ? 1 : grosor;
        return {
            hLineWidth: function () { return w; },
            vLineWidth: function () { return 0; },
            hLineColor: function () { return colorLinea; }
        };
    }

    /** Medidas de una tabla segun su cantidad de columnas (regla de DRP: mas de 5 columnas reduce la letra). */
    function tabla(nCols) {
        if (nCols > 7) return { layout: 'densa', padLado: relleno.denso, padTotal: relleno.denso * 2, fontSize: tamano.tablaDensa };
        if (nCols > 5) return { layout: 'media', padLado: relleno.medio, padTotal: relleno.medio * 2, fontSize: tamano.tablaMedia };
        return { layout: 'estandar', padLado: relleno.estandar, padTotal: relleno.estandar * 2, fontSize: tamano.tabla };
    }

    // ===== Colores de estado =====
    // Una celda cuyo texto ES un estado (coincidencia exacta) se colorea sola, igual que en el motor de referencia.
    const ESTADO_OK = /^(PASS|PASA|APROBADO|APROBADA|CUMPLE|CERRADA.*|VERIFICADO|BAJO)$/;
    const ESTADO_ERROR = /^(FAIL|NO PASA|RECHAZADO|NO CUMPLE|ALTO|CR[IÍ]TICO|CR[IÍ]TICA)$/;
    const ESTADO_AVISO = /^(PASS C\/OBS|PASA CON OBSERVACIONES|PARCIAL|N\/A|N\/A DEMO|ABIERTA.*|ACEPTADA.*|VERIFICADO PARCIAL|GAP|MEDIO)$/;

    /** Color de texto (negrita) para un estado, o null si el texto no es un estado. */
    function estado(texto) {
        const s = String(texto == null ? '' : texto).trim().toUpperCase();
        if (!s) return null;
        if (ESTADO_OK.test(s)) return { color: color.ok, bold: true };
        if (ESTADO_ERROR.test(s)) return { color: color.error, bold: true };
        if (ESTADO_AVISO.test(s)) return { color: color.aviso, bold: true };
        return null;
    }

    /** Color de un estado de documento ("Aprobado", "Borrador", "En revision"). */
    function colorEstadoDocumento(estadoDoc) {
        if (!estadoDoc) return color.texto;
        const s = String(estadoDoc).toLowerCase();
        if (s.includes('aprob')) return color.ok;
        if (s.includes('borrador') || s.includes('draft')) return color.naranja;
        if (s.includes('revisi')) return color.secundario;
        return color.texto;
    }

    // ===== Titulos =====
    /** Titulo de seccion (h1): texto marino sin negrita, con filete marino debajo. */
    function h1(texto, opciones) {
        const o = opciones || {};
        const sup = o.margenSuperior == null ? 0 : o.margenSuperior;
        return [
            { text: texto, fontSize: o.fontSize || tamano.h1, color: color.primario, margin: [0, sup, 0, 5], headlineLevel: 1 },
            { canvas: [{ type: 'line', x1: 0, y1: 0, x2: o.ancho || anchoUtil, y2: 0, lineWidth: 0.8, lineColor: color.primario }], margin: [0, 0, 0, 8] }
        ];
    }

    /** Subtitulo (h2): marino medio, negrita, sin filete. */
    function h2(texto, opciones) {
        const o = opciones || {};
        return { text: texto, fontSize: o.fontSize || tamano.sub, bold: true, color: color.secundario, margin: [0, o.margenSuperior == null ? 8 : o.margenSuperior, 0, 6], headlineLevel: 2 };
    }

    /** Filete horizontal del ancho util (o de `ancho`). */
    function filete(opciones) {
        const o = opciones || {};
        return { canvas: [{ type: 'line', x1: o.x1 || 0, y1: 0, x2: o.x2 || anchoUtil, y2: 0, lineWidth: o.grosor || 0.8, lineColor: o.color || color.primario }], margin: o.margin };
    }

    // ===== Portada / encabezado / pie / marca de agua =====
    const portada = {
        logoAncho: 70,
        logoAnchoDoble: 55,
        organizacion: { fontSize: tamano.portada, margen: [0, 0, 0, 12] },
        filete: { x1: 80, x2: anchoUtil - 80, grosor: 1 },
        subtitulo: { fontSize: 9, margen: [0, 7, 0, 7] },
        titulo: { fontSize: tamano.titulo, margen: [0, 26, 0, 8] },
        tituloEn: { fontSize: 9.5, margen: [0, 0, 0, 20] },
        banda: { sistema: tamano.banda, descripcion: 8.5, margen: [0, 0, 0, 22] },
        datos: { fontSize: tamano.tabla, anchoEtiqueta: 140 }
    };
    const encabezado = {
        margen: [margenes[0], 26, margenes[2], 0],
        logoAncho: 24,
        organizacion: { fontSize: 8 },
        titulo: { fontSize: tamano.micro },
        codigo: { fontSize: 8, ancho: 120 },
        filete: { grosor: 0.8 }
    };
    const pie = {
        margen: [margenes[0], 14, margenes[2], 0],
        fontSize: tamano.micro,
        filete: { grosor: 0.4, color: color.lineaPie },
        portada: { fontSize: tamano.chico }
    };

    // ===== Pagina apaisada (informe de evidencias): mismos margenes, ancho util de la hoja horizontal =====
    pagina.apaisada = {
        tamano: 'A4',
        orientacion: 'landscape',
        margenes: margenes.slice(),
        ancho: 841.89,
        alto: ANCHO_A4,
        anchoUtil: 841.89 - margenes[0] - margenes[2],
        anchoTabla: Math.floor(841.89 - margenes[0] - margenes[2]),
        umbralTitulo: 440                                    // idem pagina.umbralTitulo, para la hoja apaisada (alto 595)
    };

    /** Ancho (pt) que pueden sumar las columnas numericas de una tabla de nCols columnas para que, con el relleno de celda
     *  (`padPorCelda`, los dos lados) y las lineas verticales que pdfMake suma FUERA de los widths, la tabla termine en el margen. */
    function anchoDisponible(nCols, padPorCelda, anchoUtilHoja) {
        const util = anchoUtilHoja || anchoUtil;
        return Math.floor(util - padPorCelda * nCols - GROSOR_LINEA * (nCols + 1));
    }

    /** Escala anchos numericos proporcionalmente al ancho disponible; el sobrante del redondeo va a la columna mas ancha.
     *  Una columna con '*' o 'auto' deja el arreglo intacto. */
    function escalarAnchos(widths, padPorCelda, anchoUtilHoja) {
        if (!Array.isArray(widths) || !widths.every(function (w) { return typeof w === 'number'; })) return widths;
        const suma = widths.reduce(function (a, b) { return a + b; }, 0);
        if (suma === 0) return widths;
        const limite = anchoDisponible(widths.length, padPorCelda, anchoUtilHoja);
        const esc = widths.map(function (w) { return Math.floor(w * limite / suma); });
        const resto = limite - esc.reduce(function (a, b) { return a + b; }, 0);
        if (resto > 0) {
            let imax = 0;
            esc.forEach(function (w, i) { if (w > esc[imax]) imax = i; });
            esc[imax] += resto;
        }
        return esc;
    }

    // ===== Celdas de tabla =====
    /** Celda de encabezado de tabla: texto blanco en negrita sobre el azul marino. */
    function th(texto, opts) {
        return Object.assign({
            text: texto,
            fontSize: tamano.tabla,
            bold: true,
            color: color.blanco,
            fillColor: color.primario,
            margin: [0, 0, 0, 0],
            alignment: opts && opts.alignment ? opts.alignment : 'left',
            lineHeight: 1,
            noWrap: false
        }, opts || {});
    }

    /** Celda de cuerpo de tabla. */
    function td(texto, opts) {
        return Object.assign({
            text: texto,
            fontSize: tamano.tabla,
            color: color.texto,
            margin: [0, 0, 0, 0],
            noWrap: false,
            lineHeight: 1.1
        }, opts || {});
    }

    /** Fila [etiqueta, valor] de la tabla de datos de la portada (los dos centrados). `extra` se suma al valor. */
    function filaDato(etiqueta, valor, extra) {
        const fs = portada.datos.fontSize;
        const e = { text: etiqueta, fontSize: fs, bold: true, color: color.texto, alignment: 'center' };
        const v = Object.assign({ text: valor, fontSize: fs, color: color.texto, alignment: 'center' }, extra || {});
        return [e, v];
    }

    // ===== Logo =====
    /** Marca vectorial de DRP (anillo de flechas y escudo) en azul oscuro de la paleta, sin recuadro: el logo de las paginas
     *  interiores y de la portada de los documentos. Es un texto <svg> (no una imagen). */
    function logoMarca() { return svgEscudo(color.primario, 1, 9, 0.1); }
    /** Nodo de pdfMake para un logo: un texto <svg> sale como dibujo vectorial; cualquier otra cosa (data URL de imagen), como imagen. */
    function _dibujoLogo(src, ancho, extra) {
        const nodo = (typeof src === 'string' && /^\s*<svg[\s>]/.test(src)) ? { svg: src, width: ancho } : { image: src, width: ancho };
        return Object.assign(nodo, extra || {});
    }

    // ===== Encabezado y pie de pagina =====
    /** Encabezado: logo(s) a la izquierda, organizacion y nombre del documento al centro, codigo a la derecha, filete marino.
     *  `logos`: dataURL del logo (un segundo logo, el del partner, va al lado; un hueco se deja con null). */
    function encabezadoPagina(o) {
        const H = encabezado;
        const util = o.anchoUtil || pagina.anchoUtil;
        const logos = o.logos || [];
        let izquierda;
        if (logos.length > 1) {
            izquierda = {
                width: H.logoAncho * 2 + 8,
                columns: [
                    logos[0] ? _dibujoLogo(logos[0], H.logoAncho, { alignment: 'left' }) : { text: '', width: H.logoAncho },
                    logos[1] ? _dibujoLogo(logos[1], H.logoAncho, { alignment: 'left', margin: [4, 0, 0, 0] }) : { text: '', width: H.logoAncho }
                ]
            };
        } else {
            izquierda = logos[0] ? _dibujoLogo(logos[0], H.logoAncho, { alignment: 'left' }) : { text: '', width: H.logoAncho };
        }
        return {
            margin: H.margen,
            stack: [
                {
                    columns: [
                        izquierda,
                        {
                            stack: [
                                { text: o.organizacion, fontSize: H.organizacion.fontSize, color: color.primario, alignment: 'center' },
                                { text: o.titulo, fontSize: H.titulo.fontSize, color: color.textoTenue, alignment: 'center', margin: [0, 2, 0, 0] }
                            ],
                            width: '*'
                        },
                        { text: o.codigo, fontSize: H.codigo.fontSize, color: color.primario, alignment: 'right', width: H.codigo.ancho, margin: [0, 5, 0, 0] }
                    ]
                },
                { canvas: [{ type: 'line', x1: 0, y1: 5, x2: util, y2: 5, lineWidth: H.filete.grosor, lineColor: color.primario }] }
            ]
        };
    }

    /** Pie: filete, "(c) anio organizacion", codigo + version y "Pagina X de N" (X y N ya sin contar la portada). */
    function piePagina(o) {
        const F = pie;
        const util = o.anchoUtil || pagina.anchoUtil;
        return {
            margin: F.margen,
            stack: [
                { canvas: [{ type: 'line', x1: 0, y1: 0, x2: util, y2: 0, lineWidth: F.filete.grosor, lineColor: F.filete.color }] },
                {
                    columns: [
                        // Sin organizacion (marca blanca sin nombre) no se imprime nada a la izquierda: ni el simbolo ni el anio solos.
                        { text: o.organizacion ? '© ' + o.anio + ' ' + o.organizacion : '', fontSize: F.fontSize, color: color.textoTenue, width: '*' },
                        { text: o.codigo, fontSize: F.fontSize, color: color.textoTenue, width: 'auto', alignment: 'center' },
                        { text: 'Página ' + o.pagina + ' de ' + o.total, fontSize: F.fontSize, color: color.textoTenue, width: '*', alignment: 'right' }
                    ],
                    margin: [0, 5, 0, 0]
                }
            ]
        };
    }

    /** Texto del copyright de la portada. Sin organizacion (marca blanca sin nombre) queda solo la leyenda, sin simbolo ni anio sueltos. */
    function textoCopyright(anio, organizacion) {
        return (organizacion ? '© ' + anio + ' ' + organizacion + ' — ' : '') + 'Documento Controlado — Distribución Restringida';
    }

    /** Copyright de la portada (la portada no lleva pie): se dibuja desde el `background` del documento. */
    function copyrightPortada(texto, margenesPagina) {
        return function (paginaActual, tamanoPagina) {
            if (paginaActual !== 1) return null;
            return {
                text: texto,
                fontSize: pie.portada.fontSize,
                italics: true,
                color: color.pie,
                alignment: 'center',
                absolutePosition: { x: 0, y: tamanoPagina.height - 36 },
                margin: [margenesPagina[0], 0, margenesPagina[2], 0]
            };
        };
    }

    // ===== Portada =====
    /** Portada centrada: logo(s), organizacion emisora, subtitulo entre dos filetes, titulo ES y EN, banda marina con el sistema
     *  y la tabla de datos. Termina con el salto de pagina. `compacta` achica logo y espacios para la hoja apaisada. */
    function _portadaBloques(o, esc, filasCompactas) {
        const P = portada;
        const sp = function (m) { return [m[0], m[1] * esc, m[2], m[3] * esc]; };   // escala solo los espacios verticales
        const util = o.anchoUtil || pagina.anchoUtil;
        const compacta = !!o.compacta;
        const logos = o.logos || [];
        const orgs = o.organizaciones || [];
        const content = [];
        const logoAncho = compacta ? 44 : P.logoAncho;
        const logoAnchoDoble = compacta ? 40 : P.logoAnchoDoble;
        const margenLogo = compacta ? 8 : 14 * esc;

        if (logos.length > 1) {
            content.push({
                columns: [
                    { width: '*', stack: logos[0] ? [_dibujoLogo(logos[0], logoAnchoDoble, { alignment: 'center', margin: [0, 0, 0, margenLogo] })] : [{ text: '', margin: [0, 35, 0, 0] }] },
                    { width: '*', stack: [_dibujoLogo(logos[1], logoAnchoDoble, { alignment: 'center', margin: [0, 0, 0, margenLogo] })] }
                ]
            });
        } else if (logos[0]) {
            content.push(_dibujoLogo(logos[0], logoAncho, { alignment: 'center', margin: [0, 0, 0, margenLogo] }));
        } else {
            content.push({ text: '', margin: [0, compacta ? 20 : 50, 0, 0] });
        }

        if (orgs.length > 1) {
            const colOrg = function (t) { return { width: '*', text: String(t || '').toUpperCase(), fontSize: tamano.h1 + 2, color: color.primario, alignment: 'center' }; };
            content.push({ columns: [colOrg(orgs[0]), colOrg(orgs[1])], margin: sp(P.organizacion.margen) });
        } else {
            content.push({ text: String(orgs[0] || '').toUpperCase(), fontSize: P.organizacion.fontSize, color: color.primario, alignment: 'center', margin: compacta ? [0, 0, 0, 8] : sp(P.organizacion.margen) });
        }

        content.push(filete({ x1: P.filete.x1, x2: util - P.filete.x1, grosor: P.filete.grosor }));
        content.push({ text: o.subtitulo, fontSize: P.subtitulo.fontSize, color: color.texto, alignment: 'center', margin: sp(P.subtitulo.margen) });
        content.push(filete({ x1: P.filete.x1, x2: util - P.filete.x1, grosor: P.filete.grosor }));

        content.push({ text: String(o.titulo || '').toUpperCase(), fontSize: P.titulo.fontSize, color: color.primario, alignment: 'center', margin: compacta ? [0, 16, 0, 6] : sp(P.titulo.margen) });
        content.push({ text: o.tituloEn || '', fontSize: P.tituloEn.fontSize, italics: true, color: color.textoSuave, alignment: 'center', margin: compacta ? [0, 0, 0, 12] : sp(P.tituloEn.margen) });

        const bandaPila = [{ text: o.sistema, fontSize: P.banda.sistema, color: color.blanco, alignment: 'center' }];
        if (o.sistemaSub) bandaPila.push({ text: o.sistemaSub, fontSize: P.banda.descripcion, color: color.blanco, alignment: 'center', margin: [0, 6, 0, 0] });
        content.push({
            table: { widths: ['*'], body: [[{ stack: bandaPila, fillColor: color.primario, margin: [0, 1, 0, 1], border: [false, false, false, false] }]] },
            layout: layout('banda'),
            margin: compacta ? [0, 0, 0, 14] : sp(P.banda.margen)
        });

        const filas = o.filasDatos || [];
        if (filas.length > 0) {
            const anchoDatos = o.anchoDatos || util;
            const lado = Math.max(0, Math.floor((util - anchoDatos) / 2));
            content.push({
                table: { widths: escalarAnchos([P.datos.anchoEtiqueta, 300], 8, anchoDatos), body: filas, dontBreakRows: true },
                layout: layout(filasCompactas ? 'portadaDatosCompacta' : 'portadaDatos'),
                margin: [lado, 0, lado, 0]
            });
        }

        content.push({ text: '', pageBreak: 'after' });
        return content;
    }


    /** Largo (caracteres) del texto de una celda de la tabla de datos de la portada. */
    function _largoCelda(c) {
        const t = c && typeof c === 'object' && !Array.isArray(c) ? c.text : c;
        if (Array.isArray(t)) return t.map(function (x) { return _largoCelda(x); }).reduce(function (a, x) { return a + x; }, 0);
        return String(t == null ? '' : t).length;
    }
    /** Alto del logo de portada (pt): lo da la proporcion del PNG si se la puede leer; si no, se supone cuadrado. */
    function _altoLogoPortada(logos, ancho) {
        const l = logos && logos[0];
        if (typeof l !== 'string') return ancho;
        const m = /^data:image\/png;base64,([A-Za-z0-9+\/]{32})/.exec(l);
        if (!m || typeof atob !== 'function') return ancho;
        try { const b = atob(m[1]); const w = (b.charCodeAt(16) << 24 | b.charCodeAt(17) << 16 | b.charCodeAt(18) << 8 | b.charCodeAt(19)), h = (b.charCodeAt(20) << 24 | b.charCodeAt(21) << 16 | b.charCodeAt(22) << 8 | b.charCodeAt(23)); return w > 0 && h > 0 ? ancho * h / w : ancho; } catch (e) { return ancho; }
    }

    /** Portada con la hoja entera: si el alto estimado de la portada pasa del que tiene la hoja (la tabla de datos tiene 14-15 filas o
     *  alguna muy larga) la ultima fila caia sola a la pagina 2. Solo en ese caso se achican los espacios entre bloques en proporcion
     *  a lo que sobra y, si no alcanza, el relleno de las filas. Una portada que entra hoy queda IDENTICA (no se toca ni un punto).
     *  El alto se estima con el mismo modelo que mide lo real: logo + bloques + filas (24,8 pt + 11,7 pt por renglon adicional). */
    const PORTADA_ALTO_UTIL = 714, PORTADA_HOLGURA = 4, PORTADA_ESPACIOS = 116;
    function portadaBloques(o) {
        const base = _portadaBloques(o, 1, false);
        const est = VS.paginacion && VS.paginacion.estimarAlto;
        const filas = o.filasDatos || [];
        if (o.compacta || !est || !filas.length) return base;
        const util = o.anchoUtil || pagina.anchoUtil;
        const fsDatos = portada.datos.fontSize;
        const anchoDatos = o.anchoDatos || util;
        const cpl = Math.max(20, (anchoDatos - portada.datos.anchoEtiqueta) * 0.9 - 8) / (fsDatos * 0.5 * 1.04);
        const renglones = filas.reduce(function (a, f) { return a + Math.max(1, Math.ceil(_largoCelda(f[1]) / cpl)) - 1; }, 0);
        const filasAlto = filas.length * 24.8 + renglones * 11.7;
        const sinLogoNiTabla = base.filter(function (n) { return n && !n.image && !n.svg && !(n.table && Array.isArray(n.table.widths) && n.table.widths.length === 2); });
        const logo = _altoLogoPortada(o.logos, portada.logoAncho);
        const total = logo + 14 + (est(sinLogoNiTabla, util, 10) - 13) + filasAlto;
        const sobra = total - (PORTADA_ALTO_UTIL - PORTADA_HOLGURA);
        if (sobra <= 0) return base;
        const ahorroEspacios = Math.min(sobra, PORTADA_ESPACIOS * 0.6);
        const esc = 1 - ahorroEspacios / PORTADA_ESPACIOS;
        const faltaFilas = sobra - ahorroEspacios;
        return _portadaBloques(o, esc, faltaFilas > 0);
    }

    // ===== Indicadores (numeros clave) y barras de proporcion =====
    /** Fila de recuadros con un numero clave cada uno: [{ l: 'ETIQUETA', v: valor, color }]. */
    function indicadores(celdas) {
        return {
            table: {
                widths: celdas.map(function () { return '*'; }),
                body: [celdas.map(function (c) {
                    return {
                        stack: [
                            { text: c.l, fontSize: tamano.mini, bold: true, color: color.secundario, characterSpacing: 0.5 },
                            { text: String(c.v), fontSize: tamano.kpi, bold: true, color: c.color || color.primario, margin: [0, 2, 0, 0] }
                        ],
                        fillColor: color.fondoSuave,
                        margin: [8, 5, 8, 5],
                        border: [false, false, false, false]
                    };
                })]
            },
            layout: layout('sinBorde'),
            margin: [0, 0, 0, 10]
        };
    }

    /** Barra fina de proporcion (canvas) de `ancho` pt: `pct` por ciento relleno con `colorBarra` sobre fondo neutro. */
    function barraProporcion(pct, colorBarra, ancho) {
        const w = Math.max(0, Math.min(ancho, Math.round((pct / 100) * ancho)));
        const cv = [{ type: 'rect', x: 0, y: 0, w: ancho, h: 5, r: 2.5, color: color.separador }];
        if (w > 0) cv.push({ type: 'rect', x: 0, y: 0, w: Math.max(w, 5), h: 5, r: 2.5, color: colorBarra });
        return { canvas: cv, margin: [0, 4, 0, 0] };
    }

    /** Layout de tarjeta de estado: borde del color dado, grueso a la izquierda (acento) y fino en el resto. */
    function layoutCajaAcento(colorBorde, grosorAcento, grosor) {
        const a = grosorAcento == null ? 4 : grosorAcento;
        const w = grosor == null ? 2 : grosor;
        return {
            hLineWidth: function () { return w; },
            vLineWidth: function (i, node) { return i === 0 ? a : (i === node.table.widths.length ? w : 0); },
            hLineColor: function () { return colorBorde; },
            vLineColor: function () { return colorBorde; }
        };
    }

    /** Solo lineas horizontales: mas gruesa arriba y abajo de la tabla (`grosorExterior`) y fina entre filas (`grosorInterior`). */
    function layoutReglaMarco(colorLinea, grosorExterior, grosorInterior) {
        return {
            hLineWidth: function (i, node) { return (i === 0 || i === node.table.body.length) ? grosorExterior : grosorInterior; },
            vLineWidth: function () { return 0; },
            hLineColor: function () { return colorLinea; }
        };
    }

    /** Marca de agua elegida a mano en el informe de evidencias ('borrador' | 'confidencial' | 'aprobado'); null si no corresponde. */
    function marcaAguaManual(clave) {
        const base = { opacity: 0.1, bold: true, angle: -45 };
        if (clave === 'borrador') return Object.assign({ text: 'BORRADOR', color: color.error, fontSize: 70 }, base);
        if (clave === 'confidencial') return Object.assign({ text: 'CONFIDENCIAL', color: color.secundario, fontSize: 55 }, base);
        if (clave === 'aprobado') return Object.assign({ text: 'APROBADO', color: color.marcaAprobado, fontSize: 65 }, base);
        return null;
    }

    /** Marca de agua segun el estado del documento ('approved' | 'in_review'); undefined si no corresponde. */
    function marcaAgua(estadoDoc) {
        if (estadoDoc === 'approved' || estadoDoc === 'locked') {
            return { text: 'APROBADO', color: color.marcaAprobado, opacity: 0.07, bold: true, fontSize: 90, angle: -45 };
        }
        if (estadoDoc === 'in_review') {
            return { text: 'EN REVISIÓN', color: color.marcaRevision, opacity: 0.07, bold: true, fontSize: 70, angle: -45 };
        }
        return undefined;
    }

    /**
     * Un titulo (h1/h2) no puede quedar como ultimo renglon de una pagina. pdfMake llama a pageBreakBefore con los nodos
     * que SIGUEN al titulo en su misma pagina: si no queda ninguno (o solo quedan otros titulos), el contenido ya se fue
     * a la pagina siguiente y el titulo se queda huerfano; entonces se lo pasa tambien. Si el titulo ya esta arriba de
     * una pagina nueva no se vuelve a saltar (evita una pagina en blanco).
     */
    function _titulosAlPie(actual, siguientes, umbral, margenContenido, finCuerpo) {
        if (!actual.headlineLevel || !actual.startPosition) return false;
        const top = actual.startPosition.top;
        if (top > umbral) return true;
        if (top <= pagina.margenes[1] + 60) return false;       // ya esta arriba de una pagina: no se salta de nuevo
        // el documento anota en el headlineLevel lo que necesita el contenido que sigue: si no entra en lo que queda, el titulo pasa
        const nec = Math.floor(actual.headlineLevel / 10);   // lo anota ajustarPaginacion (document-renderer.js): nivel + 10 x necesidad
        if (nec && top + 38 + nec > finCuerpo) return true;
        const resto = (siguientes || []).filter(function (s) { return s && !s.headlineLevel; });
        if (!resto.length) return true;                          // nada de lo que sigue entra en esta pagina
        // El primer contenido que sigue empieza tan abajo que su primera fila (o sus primeros renglones) no entra con holgura:
        // pdfMake lo pasa a la pagina siguiente en el dibujo final y el titulo queda solo. Se mide sobre la primera pasada.
        const inicio = resto[0].startPosition && resto[0].startPosition.top;
        return inicio != null && inicio > margenContenido;
    }

    /** Callback pageBreakBefore: un titulo (h1/h2) no queda solo al pie de una pagina. */
    function pageBreakBefore(actual, siguientes) {
        return _titulosAlPie(actual, siguientes, pagina.umbralTitulo, pagina.umbralTitulo - 55, 841.89 - pagina.margenes[3]);
    }

    /** pageBreakBefore de la hoja apaisada (informe de evidencias): sin cambios, solo el umbral de la apaisada. */
    function pageBreakBeforeApaisado(actual, siguientes) {
        if (actual.headlineLevel && siguientes.length === 0) return false;
        return !!(actual.headlineLevel && actual.startPosition && actual.startPosition.top > pagina.apaisada.umbralTitulo);
    }

    // ===== Tapa, caratulas de bloque y contratapa de los libros (Libro de Validacion y Libro de Firmas) =====
    // Paginas completas en azul oscuro pleno, con filete corto y ultima palabra del titulo en verde lima, un motivo vectorial muy
    // tenue de fondo (escudo dentro de flechas circulares; en marca blanca, anillos neutros) y una franja lima al pie. El lima es
    // SOLO de estas paginas: el interior de los documentos no cambia. Todos los valores de estas paginas estan aca.
    const caratulaLibro = {
        fondo: '#203b4f',
        texto: color.blanco,
        textoSuave: '#c3d0dc',            // texto secundario sobre el azul
        lima: '#bfdf37',
        x: 56,                            // margen izquierdo del texto en las paginas azules
        filete: { ancho: 44, grosor: 3, separacion: 20 },
        filetePie: 0.6,                   // filete fino sobre la lista de datos / de documentos
        logo: { ancho: 84 },                                      // logo del cliente (sin recuadro)
        marca: { y: 54, icono: 34, fontSize: 8, espaciado: 4.5, separacion: 13 },   // «DRP» / «ASSURANCE»
        etiqueta: { fontSize: 9, espaciado: 3 },                  // «BLOQUE N»
        titulo: { fontSize: 40, interlineado: 1.06, y: 300 },     // «Libro de / Validación»
        sistema: { fontSize: 17 },
        sistemaSub: { fontSize: 10.5 },
        dato: { rotulo: 7, valor: 9.5, ancho: 125, alto: 22, separacion: 6, espaciado: 1.2 },
        bloque: {
            titulo: 30, descripcion: 10.5, rotulo: 7, espaciadoRotulo: 1.5, siglaAncho: 56, anchoTexto: 400,
            y: 150, yMinimo: 112, tamanos: [10, 9, 8, 7.5, 7], interlineado: 1.25, separacion: 4, gapColumnas: 22, factorAncho: 0.6
        },
        contratapa: { titulo: 34, sistema: 15, linea: 9, y: 300 },
        franja: { alto: 44, fontSize: 7, espaciado: 1.6 },
        motivo: { tam: 380, salida: 30, y: 330, opacidad: 0.13, relleno: 0.05, grosor: 6, grosorMarca: 9 }
    };

    // --- Dibujo vectorial (svg de pdfMake): trazo simple, sin pixeles de ninguna imagen ---
    function _pto(cx, cy, r, g) { const a = g * Math.PI / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)]; }
    function _n(v) { return Math.round(v * 100) / 100; }
    // Arco horario (en pantalla) de g1 a g2 grados sobre la circunferencia de radio r.
    function _arco(cx, cy, r, g1, g2) {
        const p1 = _pto(cx, cy, r, g1), p2 = _pto(cx, cy, r, g2);
        const grande = (((g2 - g1) % 360) + 360) % 360 > 180 ? 1 : 0;
        return 'M' + _n(p1[0]) + ' ' + _n(p1[1]) + ' A' + r + ' ' + r + ' 0 ' + grande + ' 1 ' + _n(p2[0]) + ' ' + _n(p2[1]);
    }
    // Punta de flecha en el extremo g de un arco horario.
    function _punta(cx, cy, r, g, largo, ancho) {
        const a = g * Math.PI / 180, p = _pto(cx, cy, r, g);
        const tx = -Math.sin(a), ty = Math.cos(a), nx = Math.cos(a), ny = Math.sin(a);
        return 'M' + _n(p[0] + tx * largo) + ' ' + _n(p[1] + ty * largo) +
            ' L' + _n(p[0] + nx * ancho) + ' ' + _n(p[1] + ny * ancho) +
            ' L' + _n(p[0] - nx * ancho) + ' ' + _n(p[1] - ny * ancho) + ' Z';
    }
    function _svg(cuerpo) { return '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">' + cuerpo + '</svg>'; }
    /** Escudo dentro de dos flechas circulares (marca DRP). `op` = opacidad del trazo, `rel` = opacidad del relleno del escudo. */
    function svgEscudo(trazo, op, grosor, rel) {
        const t = 'stroke="' + trazo + '" stroke-opacity="' + op + '" stroke-width="' + grosor + '" stroke-linecap="round" stroke-linejoin="round" fill="none"';
        const f = 'fill="' + trazo + '" fill-opacity="' + op + '" stroke="none"';
        const escudo = 'M100 50 L143 65 L143 102 C143 129 125 147 100 160 C75 147 57 129 57 102 L57 65 Z';
        return _svg(
            '<path d="' + _arco(100, 100, 90, 200, 340) + '" ' + t + '/><path d="' + _punta(100, 100, 90, 340, 13, 11) + '" ' + f + '/>' +
            '<path d="' + _arco(100, 100, 90, 20, 160) + '" ' + t + '/><path d="' + _punta(100, 100, 90, 160, 13, 11) + '" ' + f + '/>' +
            '<path d="' + escudo + '" fill="' + trazo + '" fill-opacity="' + rel + '" stroke="' + trazo + '" stroke-opacity="' + op + '" stroke-width="' + grosor + '" stroke-linejoin="round"/>' +
            '<path d="M100 50 L100 160" ' + t + '/>'
        );
    }
    /** Anillos y arcos concentricos neutros (marca blanca: ningun simbolo de DRP). */
    function svgAnillos(trazo, op, grosor) {
        const t = 'stroke="' + trazo + '" stroke-opacity="' + op + '" stroke-width="' + grosor + '" stroke-linecap="round" fill="none"';
        const aros = [[92, 20, 320], [76, 100, 350], [60, 200, 140], [44, 300, 220], [28, 60, 330]];
        return _svg(aros.map(function (a) { return '<path d="' + _arco(100, 100, a[0], a[1], a[2]) + '" ' + t + '/>'; }).join('') +
            '<circle cx="100" cy="100" r="7" fill="' + trazo + '" fill-opacity="' + op + '"/>');
    }

    // --- Piezas ---
    function _abs(x, y, ancho, hijos) { return { absolutePosition: { x: x, y: y }, columns: [{ width: ancho, stack: hijos }] }; }
    function _lineasDe(texto, fontSize, ancho) {
        const f = caratulaLibro.bloque.factorAncho;
        return String(texto || '').split('\n').reduce(function (n, l) { return n + Math.max(1, Math.ceil(l.length * fontSize * f / ancho)); }, 0);
    }
    // Titulo con la ULTIMA palabra en lima ('\n' fuerza un renglon nuevo).
    function _tituloLima(texto, fontSize) {
        const K = caratulaLibro, t = String(texto || '');
        const i = t.lastIndexOf(' ') > t.lastIndexOf('\n') ? t.lastIndexOf(' ') : t.lastIndexOf('\n');
        const runs = i < 0 ? [{ text: t, color: K.lima }] : [{ text: t.slice(0, i + 1), color: K.texto }, { text: t.slice(i + 1), color: K.lima }];
        return { text: runs, fontSize: fontSize, bold: true, lineHeight: K.titulo.interlineado };
    }
    function _filete(y) {
        const K = caratulaLibro;
        return { absolutePosition: { x: K.x, y: y }, canvas: [{ type: 'line', x1: 0, y1: 0, x2: K.filete.ancho, y2: 0, lineWidth: K.filete.grosor, lineColor: K.lima }] };
    }
    function _lineaFina(x, y, ancho) {
        const K = caratulaLibro;
        return { absolutePosition: { x: x, y: y }, canvas: [{ type: 'line', x1: 0, y1: 0, x2: ancho, y2: 0, lineWidth: K.filetePie, lineColor: K.textoSuave }] };
    }
    function _anchoUtilAzul() { return pagina.ancho - 2 * caratulaLibro.x; }
    // Arriba a la izquierda: marca DRP vectorial («DRP» / «ASSURANCE», o el nombre de la consultora) y el logo del cliente a la derecha.
    // Marca blanca (o.marcaBlanca): ningun logo; solo el nombre en texto (o.nombreMarca), o nada si esta vacio.
    function _marcaSuperior(o) {
        const K = caratulaLibro, M = K.marca, nodos = [];
        if (o.marcaBlanca) {
            // Marca blanca: ningun logo (ni el de DRP ni el del cliente); solo el nombre en texto, con la tipografia de «DRP / ASSURANCE».
            const nombre = String(o.nombreMarca || '').trim();
            if (nombre) nodos.push(_abs(K.x, M.y + 13, _anchoUtilAzul(), [{ text: nombre.toUpperCase(), fontSize: M.fontSize, bold: true, color: K.texto, characterSpacing: M.espaciado }]));
            return nodos;
        }
        const cons = o.consultora || ['DRP', 'ASSURANCE'];
        nodos.push({ absolutePosition: { x: K.x, y: M.y }, svg: svgEscudo(K.textoSuave, 1, K.motivo.grosorMarca, K.motivo.relleno * 2), width: M.icono });
        nodos.push(_abs(K.x + M.icono + M.separacion, M.y + 6, 220, [
            { text: cons[0], fontSize: M.fontSize, bold: true, color: K.texto, characterSpacing: M.espaciado },
            { text: cons[1] || '', fontSize: M.fontSize, bold: true, color: K.textoSuave, characterSpacing: M.espaciado, margin: [0, 4, 0, 0] }
        ]));
        const lc = o.logoCliente;
        if (lc && lc.logo) {
            const ancho = 150;
            // Sin recuadro ni ficha: el logo va directo sobre el azul (si trae fondo propio, se ve chico).
            const pila = [{ image: lc.logo, width: K.logo.ancho, alignment: 'right' }];
            if (lc.nombre) pila.push({ text: String(lc.nombre).toUpperCase(), fontSize: K.etiqueta.fontSize - 2, bold: true, characterSpacing: K.dato.espaciado, color: K.textoSuave, margin: [0, 6, 0, 0], alignment: 'right' });
            nodos.push(_abs(pagina.ancho - K.x - ancho, M.y - 4, ancho, pila));
        }
        return nodos;
    }
    /** Texto de la franja lima (izquierda: codigo; derecha: fecha o «Documento controlado»), en mayusculas espaciadas y azul oscuro. */
    function franjaTexto(o) {
        const K = caratulaLibro, F = K.franja;
        const w = (o.tam && o.tam.width) || pagina.ancho, h = (o.tam && o.tam.height) || pagina.alto;
        const util = w - 2 * K.x;
        const y = h - F.alto + (F.alto - F.fontSize) / 2 - 1;
        // `enPie`: se devuelve desde la funcion `footer` del documento, que no admite posicion absoluta: se ubica con margen.
        const lugar = o.enPie ? { margin: [K.x, y - (h - pagina.margenes[3]), K.x, 0] } : { absolutePosition: { x: K.x, y: y } };
        return Object.assign(lugar, {
            columns: [
                { width: util / 2, text: String(o.izquierda || '').toUpperCase(), fontSize: F.fontSize, bold: true, characterSpacing: F.espaciado, color: K.fondo },
                { width: util / 2, text: String(o.derecha || '').toUpperCase(), fontSize: F.fontSize, bold: true, characterSpacing: F.espaciado, color: K.fondo, alignment: 'right' }
            ]
        });
    }
    /** Fondo de una pagina azul: azul pleno a sangre, motivo tenue de fondo a la derecha y franja lima al pie con dos textos
     *  (izquierda: codigo del paquete; derecha: fecha o «Documento controlado»). Se usa como `background` o como primer nodo. */
    function paginaAzul(o) {
        o = o || {};
        const K = caratulaLibro, F = K.franja, Mo = K.motivo;
        const w = (o.tam && o.tam.width) || pagina.ancho, h = (o.tam && o.tam.height) || pagina.alto;
        const hijos = [
            { absolutePosition: { x: 0, y: 0 }, canvas: [{ type: 'rect', x: 0, y: 0, w: w, h: h, color: K.fondo }] },
            {
                absolutePosition: { x: w - Mo.tam + Mo.salida, y: Mo.y },
                svg: o.marcaBlanca ? svgAnillos(K.texto, Mo.opacidad, Mo.grosor) : svgEscudo(K.texto, Mo.opacidad, Mo.grosor, Mo.relleno),
                width: Mo.tam
            },
            { absolutePosition: { x: 0, y: h - F.alto }, canvas: [{ type: 'rect', x: 0, y: 0, w: w, h: F.alto, color: K.lima }] },
            o.sinTexto ? null : franjaTexto(o)
        ];
        return { stack: hijos.filter(Boolean) };
    }
    // Datos (rotulo / valor) sobre un filete fino, hasta el pie de la franja. Devuelve nodos.
    function _bloqueDatos(datos, yFinal) {
        const K = caratulaLibro, D = K.dato, util = _anchoUtilAzul();
        const altos = datos.map(function (d) { return Math.max(1, _lineasDe(d[1], D.valor, util - D.ancho)) * D.valor * 1.25 + D.separacion; });
        const total = altos.reduce(function (a, b) { return a + b; }, 0);
        const y0 = yFinal - total;
        const nodos = [_lineaFina(K.x, y0 - 10, util)];
        nodos.push(_abs(K.x, y0, util, datos.map(function (d, i) {
            return {
                columns: [
                    { width: D.ancho, text: String(d[0]).toUpperCase(), fontSize: D.rotulo, bold: true, characterSpacing: D.espaciado, color: K.textoSuave, margin: [0, 2, 0, 0] },
                    { width: '*', text: String(d[1]), fontSize: D.valor, color: K.texto, bold: true }
                ],
                margin: [0, 0, 0, D.separacion]
            };
        })));
        return { nodos: nodos, y0: y0 - 10 };
    }
    function _yFranja() { return pagina.alto - caratulaLibro.franja.alto; }

    /** Tapa. o = { marcaBlanca, consultora:[l1,l2], logoCliente:{logo,nombre}, titulo, sistema, sistemaSub, datos:[[rotulo,valor]] }. */
    function libroTapa(o) {
        const K = caratulaLibro, util = _anchoUtilAzul();
        const nodos = _marcaSuperior(o);
        let y = K.titulo.y;
        nodos.push(_filete(y));
        y += K.filete.grosor + K.filete.separacion;
        nodos.push(_abs(K.x, y, util, [_tituloLima(o.titulo, K.titulo.fontSize)]));
        y += _lineasDe(o.titulo, K.titulo.fontSize * 1.4, util) * K.titulo.fontSize * K.titulo.interlineado + 22;
        const bajo = [];
        if (o.sistema) bajo.push({ text: o.sistema, fontSize: K.sistema.fontSize, bold: true, color: K.texto, margin: [0, 0, 0, 5] });
        if (o.sistemaSub) bajo.push({ text: o.sistemaSub, fontSize: K.sistemaSub.fontSize, color: K.textoSuave });
        if (bajo.length) nodos.push(_abs(K.x, y, util, bajo));
        if ((o.datos || []).length) nodos.push.apply(nodos, _bloqueDatos(o.datos, _yFranja() - 28).nodos);
        nodos.push({ text: '', pageBreak: 'after' });
        return nodos;
    }

    /** Contratapa (la pagina azul va aparte, ver paginaAzul). o = { marcaBlanca, consultora, logoCliente, titulo, lineas:[{texto, tipo}] }. */
    function libroContratapa(o) {
        const K = caratulaLibro, util = _anchoUtilAzul();
        const nodos = _marcaSuperior(o);
        let y = K.contratapa.y;
        nodos.push(_filete(y));
        y += K.filete.grosor + K.filete.separacion;
        nodos.push(_abs(K.x, y, util, [_tituloLima(o.titulo, K.contratapa.titulo)]));
        y += _lineasDe(o.titulo, K.contratapa.titulo * 1.4, util) * K.contratapa.titulo * K.titulo.interlineado + 22;
        const pila = (o.lineas || []).map(function (l) {
            return l.tipo === 'sistema'
                ? { text: l.texto, fontSize: K.contratapa.sistema, bold: true, color: K.texto, margin: [0, 0, 0, 8] }
                : { text: l.texto, fontSize: K.contratapa.linea, bold: l.tipo === 'fuerte', color: l.tipo === 'fuerte' ? K.texto : K.textoSuave, margin: [0, 0, 0, 5] };
        });
        if (pila.length) nodos.push(_abs(K.x, y, util, pila));
        return nodos;
    }

    /** Caratula de un bloque. o = { id, marcaBlanca, consultora, logoCliente, etiqueta, titulo, descripcion, rotuloLista, lista:[{sigla, texto}] }.
     *  La lista nunca desborda la pagina: baja el tamano de letra y pasa a dos o tres columnas segun la cantidad. */
    function libroCaratula(o) {
        const K = caratulaLibro, B = K.bloque, util = _anchoUtilAzul();
        const nodos = [{ id: o.id, text: ' ', fontSize: tamano.micro }].concat(_marcaSuperior(o));
        const limite = _yFranja() - 26;
        const lista = o.lista || [];
        const LH = 1.17;      // alto de linea propio de la fuente: pdfMake lo multiplica por lineHeight
        const altoTit = _lineasDe(o.titulo, B.titulo * 1.5, util) * B.titulo * LH * K.titulo.interlineado + 12;
        const altoDesc = o.descripcion ? _lineasDe(o.descripcion, B.descripcion, B.anchoTexto) * B.descripcion * LH * 1.3 + 34 : 24;
        const altoCab = K.filete.grosor + K.filete.separacion + (o.etiqueta ? K.etiqueta.fontSize * 1.3 + 8 : 0) + altoTit + altoDesc + B.rotulo + 22;
        // opciones de lista [columnas, tamano, una sola linea por documento], de la mas comoda a la mas apretada
        const T_ = B.tamanos;
        const orden = [[1, T_[0], 0], [1, T_[1], 0], [2, T_[0], 0], [2, T_[1], 0], [2, T_[2], 0], [3, T_[2], 0], [3, T_[4], 0], [3, T_[4], 1]];
        function medir(cols, t, corta, items) {
            const ancCol = (util - (cols - 1) * B.gapColumnas) / cols;
            const porCol = Math.ceil(items.length / cols);
            const wSigla = function (e) { return e.sigla ? B.siglaAncho * t / T_[0] : 0; };
            const fila = t * LH * B.interlineado + B.separacion;
            const textos = items.map(function (e) {
                const maxCar = Math.floor((ancCol - wSigla(e)) / (t * B.factorAncho));
                return corta && e.texto.length > maxCar ? e.texto.slice(0, Math.max(1, maxCar - 1)).replace(/\s+$/, '') + '…' : e.texto;
            });
            const altos = items.map(function (e, i) { return (corta ? 1 : _lineasDe(textos[i], t, ancCol - wSigla(e))) * t * LH * B.interlineado + B.separacion; });
            const cols_ = [];
            let maxAlto = 0;
            for (let k = 0; k < cols; k++) {
                cols_.push(items.slice(k * porCol, (k + 1) * porCol).map(function (e, i) { return { sigla: e.sigla, texto: textos[k * porCol + i] }; }));
                maxAlto = Math.max(maxAlto, altos.slice(k * porCol, (k + 1) * porCol).reduce(function (a, b2) { return a + b2; }, 0));
            }
            return { cols: cols_, ancCol: ancCol, alto: maxAlto, t: t, fila: fila, corta: !!corta };
        }
        let eleg = null;
        for (let i = 0; i < orden.length && !eleg; i++) {
            const m = medir(orden[i][0], orden[i][1], orden[i][2], lista);
            if (B.yMinimo + altoCab + m.alto <= limite) eleg = m;
        }
        if (!eleg) {
            // ni asi entra: se imprime lo que cabe y se avisa cuantos documentos quedan (la lista nunca desborda la pagina)
            const ult = orden[orden.length - 1];
            const filas = Math.max(1, Math.floor((limite - B.yMinimo - altoCab) / (ult[1] * LH * B.interlineado + B.separacion)));
            const cabe = filas * ult[0];
            const recorte = lista.slice(0, cabe - 1).concat([{ sigla: '', texto: '… y ' + (lista.length - cabe + 1) + ' documentos más' }]);
            eleg = medir(ult[0], ult[1], 1, recorte);
        }
        const yIni = Math.max(B.yMinimo, Math.min(B.y, limite - eleg.alto - altoCab));
        let y = yIni;
        nodos.push(_filete(y));
        y += K.filete.grosor + K.filete.separacion;
        if (o.etiqueta) {
            nodos.push(_abs(K.x, y, util, [{ text: String(o.etiqueta).toUpperCase(), fontSize: K.etiqueta.fontSize, bold: true, characterSpacing: K.etiqueta.espaciado, color: K.lima }]));
            y += K.etiqueta.fontSize * 1.3 + 8;
        }
        nodos.push(_abs(K.x, y, util, [_tituloLima(o.titulo, B.titulo)]));
        y += altoTit;
        if (o.descripcion) {
            nodos.push(_abs(K.x, y, B.anchoTexto, [{ text: o.descripcion, fontSize: B.descripcion, color: K.textoSuave, lineHeight: 1.3 }]));
            y += altoDesc - 24 + 24;
        }
        nodos.push(_abs(K.x, y, util, [{ text: String(o.rotuloLista || '').toUpperCase(), fontSize: B.rotulo, bold: true, characterSpacing: B.espaciadoRotulo, color: K.textoSuave }]));
        y += B.rotulo + 8;
        nodos.push(_lineaFina(K.x, y, util));
        y += 10;
        eleg.cols.forEach(function (col, c) {
            const x = K.x + c * (eleg.ancCol + B.gapColumnas);
            const wSigla = B.siglaAncho * eleg.t / B.tamanos[0];
            nodos.push(_abs(x, y, eleg.ancCol, col.map(function (e) {
                return e.sigla
                    ? { columns: [{ width: wSigla, text: e.sigla, fontSize: eleg.t, bold: true, color: K.texto }, { width: '*', text: e.texto, fontSize: eleg.t, color: K.texto, noWrap: eleg.corta }], lineHeight: B.interlineado, margin: [0, 0, 0, B.separacion] }
                    : { text: e.texto, fontSize: eleg.t, bold: true, color: K.texto, noWrap: eleg.corta, lineHeight: B.interlineado, margin: [0, 0, 0, B.separacion] };
            })));
        });
        nodos.push({ text: '', pageBreak: 'after' });
        return nodos;
    }

    VS.tema = {
        version: 'drp-2026-12',
        caratulaLibro: caratulaLibro,
        paginaAzul: paginaAzul,
        franjaTexto: franjaTexto,
        libroTapa: libroTapa,
        libroCaratula: libroCaratula,
        libroContratapa: libroContratapa,
        svgEscudo: svgEscudo,
        logoMarca: logoMarca,
        svgAnillos: svgAnillos,
        color: color,
        tamano: tamano,
        pagina: pagina,
        relleno: relleno,
        grosorLinea: GROSOR_LINEA,
        layouts: layouts,
        layout: layout,
        layoutAcento: layoutAcento,
        layoutCaja: layoutCaja,
        layoutRegla: layoutRegla,
        tabla: tabla,
        estado: estado,
        colorEstadoDocumento: colorEstadoDocumento,
        h1: h1,
        h2: h2,
        filete: filete,
        portada: portada,
        encabezado: encabezado,
        pie: pie,
        marcaAgua: marcaAgua,
        marcaAguaManual: marcaAguaManual,
        anchoDisponible: anchoDisponible,
        escalarAnchos: escalarAnchos,
        th: th,
        td: td,
        filaDato: filaDato,
        encabezadoPagina: encabezadoPagina,
        piePagina: piePagina,
        copyrightPortada: copyrightPortada,
        textoCopyright: textoCopyright,
        portadaBloques: portadaBloques,
        indicadores: indicadores,
        barraProporcion: barraProporcion,
        layoutCajaAcento: layoutCajaAcento,
        layoutReglaMarco: layoutReglaMarco,
        pageBreakBefore: pageBreakBefore,
        pageBreakBeforeApaisado: pageBreakBeforeApaisado,
        // Margenes de celda por defecto (el relleno lo pone el layout; la celda solo agrega un respiro vertical)
        celda: { margen: [0, 0, 0, 0], margenCompacto: [0, 0, 0, 0], lineHeight: 1.1 },
        // Relleno de fila alterno: el formato DRP no usa cebra (devuelve null). Para activarla, devolver un color de fondo.
        cebra: function (/* indiceDeFila */) { return null; },
        // Parrafos
        parrafo: { fontSize: tamano.cuerpo, lineHeight: 1.35, margen: [0, 0, 0, 7] },
        fuenteFirma: 'DancingScript'
    };

})(window);
