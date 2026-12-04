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
        fondoNeutro: '#f2f4f6',
        // texto sobre fondo marino (portadas y divisores a pagina completa del Libro)
        sobrePrimario: '#c8dcee',
        sobrePrimarioSuave: '#a8c0d8'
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
        titulo: 16.5,     // titulo del documento en portada
        portada: 19,      // nombre de la organizacion en portada
        tablaMedia: 7.2,  // tablas de 6 y 7 columnas
        tablaDensa: 6.6,  // tablas de 8 o mas columnas
        // portadas y divisores a pagina completa del Libro de Validacion
        libroSubtitulo: 22,
        libroTitulo: 28,
        libroDivisor: 32,
        libroTipo: 48
    };

    // ===== Pagina =====
    const ANCHO_A4 = 595.28;
    const margenes = [42, 78, 42, 50];                       // izquierda, arriba, derecha, abajo
    const anchoUtil = ANCHO_A4 - margenes[0] - margenes[2];  // 511.28
    const pagina = {
        tamano: 'A4',
        margenes: margenes,
        ancho: ANCHO_A4,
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
            { canvas: [{ type: 'line', x1: 0, y1: 0, x2: anchoUtil, y2: 0, lineWidth: 0.8, lineColor: color.primario }], margin: [0, 0, 0, 8] }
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
        logoAncho: 20,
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

    /** Callback pageBreakBefore: un titulo (h1/h2) no queda solo al pie de una pagina. */
    function pageBreakBefore(actual, siguientes) {
        if (actual.headlineLevel && siguientes.length === 0) return false;
        return !!(actual.headlineLevel && actual.startPosition && actual.startPosition.top > pagina.umbralTitulo);
    }

    VS.tema = {
        version: 'drp-2026-12',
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
        pageBreakBefore: pageBreakBefore,
        // Margenes de celda por defecto (el relleno lo pone el layout; la celda solo agrega un respiro vertical)
        celda: { margen: [0, 0, 0, 0], margenCompacto: [0, 0, 0, 0], lineHeight: 1.1 },
        // Relleno de fila alterno: el formato DRP no usa cebra (devuelve null). Para activarla, devolver un color de fondo.
        cebra: function (/* indiceDeFila */) { return null; },
        // Parrafos
        parrafo: { fontSize: tamano.cuerpo, lineHeight: 1.35, margen: [0, 0, 0, 7] },
        fuenteFirma: 'DancingScript'
    };

})(window);
