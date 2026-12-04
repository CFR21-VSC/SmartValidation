/**
 * 04_PDF_EXPORTACION.JS
 * Informe de evidencias en PDF: evidencia individual, prueba, carpeta y proyecto.
 * Orientación: LANDSCAPE (apaisado). Máximo 2 hojas por captura.
 *
 * Formato DRP: todo el estilo (colores, tamaños de letra, márgenes, layouts de tabla, portada, encabezado, pie,
 * marca de agua) sale de VS.tema (js/validation-suite/core/tema-documentos.js), que se carga ANTES de este archivo.
 * Aquí no hay colores, tamaños de letra ni layouts escritos a mano: si falta una pieza, se agrega al tema.
 */

const PDF_TEMA = window.ValidationSuite && window.ValidationSuite.tema;
if (!PDF_TEMA) {
    throw new Error('[pdf-exportacion] tema-documentos.js no esta cargado (debe ir antes de pdf-exportacion.js)');
}
const PDF_COLOR = PDF_TEMA.color;
const PDF_TAM = PDF_TEMA.tamano;

const PDF_CONFIG = {
    pageSize: PDF_TEMA.pagina.apaisada.tamano,
    pageOrientation: PDF_TEMA.pagina.apaisada.orientacion,
    pageMargins: PDF_TEMA.pagina.apaisada.margenes,
    defaultStyle: {
        fontSize: PDF_TAM.tabla,
        color: PDF_COLOR.texto,
        lineHeight: 1.2
    }
};

// Nombres historicos de color: solo los usa buildPieChartSVG (sin uso, pendiente de aprobacion para retirarlo).
const COLORS = {
    neutral: PDF_COLOR.lineaPie,
    text: PDF_COLOR.texto,
    pass: PDF_COLOR.ok,
    fail: PDF_COLOR.error,
    passObs: PDF_COLOR.aviso,
    notApplicable: PDF_COLOR.textoTenue
};

// Recorta un texto para un lugar de ancho fijo (pie, encabezado, indice): agrega "..." y nunca corta a mitad de palabra
// ni de identificador (retrocede al ultimo espacio). Los datos de la evidencia NO pasan por aca: fluyen completos.
function _pdfRecortar(texto, max) {
    const t = String(texto == null ? '' : texto);
    if (t.length <= max) return t;
    let corte = t.slice(0, max - 1);
    if (t.charAt(max - 1) !== ' ') {
        const sp = corte.lastIndexOf(' ');
        if (sp >= Math.floor(max * 0.4)) corte = corte.slice(0, sp);
    }
    return corte.replace(/[\s\-|,;:]+$/, '') + '…';
}

// Aviso de imagenes que no estaban (ni en el equipo ni en el servidor): el PDF sale igual con "Imagen no disponible"
// en esas hojas, y aca se le dice al usuario cuantas fueron y de que pruebas. Los nombres se escapan (van a innerHTML).
function _pdfEsc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function _pdfAvisarImagenesFaltantes(tests) {
    const porPrueba = [];
    let total = 0;
    (tests || []).forEach(t => {
        const pasos = (t.evidences || []).filter(e => !e.isEmpty && e.type !== 'table' && !e.image).map(e => '#' + String(e.step).padStart(3, '0'));
        if (pasos.length) { porPrueba.push({ nombre: t.name || 'Prueba', pasos }); total += pasos.length; }
    });
    if (!total) return 0;
    const lineas = porPrueba.map(x => `<li>${_pdfEsc(x.nombre)}: ${x.pasos.map(_pdfEsc).join(', ')}</li>`).join('');
    const msg = `${total === 1 ? 'Faltó 1 imagen' : 'Faltaron ' + total + ' imágenes'} y esa${total === 1 ? '' : 's'} hoja${total === 1 ? '' : 's'} del PDF dice${total === 1 ? '' : 'n'} "Imagen no disponible". El PDF se generó igual.<ul style="text-align:left;margin:8px 0 0 18px;">${lineas}</ul>`;
    if (typeof drpAlert === 'function') drpAlert(msg, 'Imágenes faltantes en el informe', 'warning');
    return total;
}

function showWatermarkPicker() {
    return new Promise(resolve => {
        const existing = document.getElementById('wm-picker-overlay');
        if (existing) existing.remove();
        const overlay = document.createElement('div');
        overlay.id = 'wm-picker-overlay';
        overlay.setAttribute('style', 'position:fixed;inset:0;background:color-mix(in srgb, var(--sv-marino) 55%, transparent);z-index:99999;display:flex;align-items:center;justify-content:center;');
        overlay.innerHTML = `
            <div style="background:var(--sv-superficie);border:1px solid var(--sv-linea);border-radius:8px;padding:24px 28px;min-width:320px;box-shadow:0 16px 40px color-mix(in srgb, var(--sv-marino) 28%, transparent);font-family:var(--sv-fuente);">
                <div style="font-size:15px;font-weight:600;color:var(--sv-marino);margin-bottom:16px;text-align:center;">Marca de agua</div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
                    <button data-val="none" style="padding:10px;font-size:13px;font-weight:700;background:var(--sv-superficie);color:var(--sv-texto);border:1px solid var(--sv-linea);border-radius:6px;cursor:pointer;">Sin marca</button>
                    <button data-val="borrador" style="padding:10px;font-size:13px;font-weight:700;background:var(--sv-error-fondo);color:var(--sv-error);border:1px solid var(--sv-error);border-radius:6px;cursor:pointer;">BORRADOR</button>
                    <button data-val="confidencial" style="padding:10px;font-size:13px;font-weight:700;background:var(--sv-neutro-fondo);color:var(--sv-neutro);border:1px solid var(--sv-neutro);border-radius:6px;cursor:pointer;">CONFIDENCIAL</button>
                    <button data-val="aprobado" style="padding:10px;font-size:13px;font-weight:700;background:var(--sv-bien-fondo);color:var(--sv-bien);border:1px solid var(--sv-bien);border-radius:6px;cursor:pointer;">APROBADO</button>
                </div>
            </div>`;
        document.body.appendChild(overlay);
        const WATERMARKS = {
            none: null,
            borrador: PDF_TEMA.marcaAguaManual('borrador'),
            confidencial: PDF_TEMA.marcaAguaManual('confidencial'),
            aprobado: PDF_TEMA.marcaAguaManual('aprobado')
        };
        overlay.querySelectorAll('button[data-val]').forEach(btn => {
            btn.addEventListener('click', () => {
                overlay.remove();
                resolve(WATERMARKS[btn.dataset.val]);
            });
        });
    });
}

async function loadSessionForPDF(protocolId) {
    const jsonData = localStorage.getItem('vscTestsData_v3');
    if (!jsonData) return null;

    const parsed = JSON.parse(jsonData);
    // Con protocolId solo se cargan carpetas, pruebas e imágenes de ESE protocolo (el resto ni se descarga).
    if (protocolId) {
        const gids = new Set((parsed.groups || []).filter(g => g.protocolId === protocolId).map(g => g.id));
        parsed.groups = (parsed.groups || []).filter(g => gids.has(g.id));
        parsed.tests = (parsed.tests || []).filter(t => gids.has(t.groupId));
        parsed.protocols = (parsed.protocols || []).filter(p => p.id === protocolId);
    }

    // Recopilar todos los IDs de imagen que se van a necesitar (clave por uid,
    // igual que el resto de la app desde el fix de fotos que se pisaban -- la
    // clave por step quedó obsoleta y rompía evidencias reordenadas/borradas)
    const neededImageIds = [];
    for (const test of parsed.tests) {
        for (const evidence of test.evidences) {
            if (evidence.hasImage) {
                neededImageIds.push(evidenceImageKey(test, evidence));
            }
        }
    }

    // Pre-fetch batch: descarga del servidor las que faltan en IndexedDB (una sola request)
    if (neededImageIds.length) {
        await _prefetchPDFImages(neededImageIds).catch(() => {});
    }

    for (const test of parsed.tests) {
        for (const evidence of test.evidences) {
            if (evidence.hasImage) {
                evidence.image = await loadEvidenceImage(test, evidence);
                delete evidence.hasImage;
            }
        }
    }

    return {
        version: parsed.version,
        systemInfo: parsed.systemInfo,
        executor: parsed.executor,
        protocols: parsed.protocols,
        groups: parsed.groups,
        tests: parsed.tests,
        projectData: parsed.projectData,
        lastSaved: parsed.lastSaved
    };
}

// getImageFromDB vive en logica-modular.js (que carga ANTES que este archivo) --
// no redeclarar acá. Una declaración `function` de nombre repetido en otro
// <script> de la misma página pisa la anterior en el objeto global, así que esta
// copia (más vieja: sin fallback a la clave legacy por step/uid, sin el cache de
// "confirmado ausente", y con el bug de `window.VS.projects` que no existe)
// estaba ganando silenciosamente y anulando esas mejoras para TODA la app, no
// solo para exportación a PDF.

/**
 * Pre-carga en batch todas las imágenes necesarias para el PDF desde el servidor.
 * Evita 1000 round-trips secuenciales → una sola llamada antes de generar el PDF.
 */
async function _prefetchPDFImages(imageIds) {
    if (!window.VS || !window.VS.Storage || !window.VS.Storage.isAvailable()) return;
    if (!imageIds || !imageIds.length) return;
    // Detectar cuáles faltan en IndexedDB local (usa la misma conexión `db`
    // compartida de logica-modular.js, no una conexión propia)
    const missing = [];
    for (const imageId of imageIds) {
        const has = await new Promise(res => {
            if (!db) { res(false); return; }
            const r = db.transaction([IMAGES_STORE], 'readonly').objectStore(IMAGES_STORE).get(imageId);
            r.onsuccess = () => res(!!r.result);
            r.onerror = () => res(false);
        });
        if (!has) missing.push(imageId);
    }
    if (!missing.length) return;
    // fetchEvidenceBatch espera IDs locales (sin prefijo de proyecto) -- ella
    // misma arma el compound ID correcto con el proyecto activo real.
    const results = await window.VS.Storage.fetchEvidenceBatch(missing).catch(() => ({}));
    for (const [localId, data] of Object.entries(results)) {
        if (!data) continue;
        await saveImageToDB(localId, data, { upload: false }).catch(() => {});
    }
}

// Dimensiones de la captura (del dato guardado o, si falta, de la cabecera del PNG). null si no se pueden saber.
function _pdfDimsImagen(evidence) {
    let w = 0, h = 0;
    const d = evidence.dimensions;
    if (typeof d === 'string') {
        const m = /(\d+)\s*[x×]\s*(\d+)/i.exec(d);
        if (m) { w = parseInt(m[1], 10); h = parseInt(m[2], 10); }
    } else if (d && d.width) {
        w = Number(d.width); h = Number(d.height);
    }
    if (!(w > 0 && h > 0) && typeof evidence.image === 'string' && evidence.image.indexOf('data:image/png;base64,') === 0) {
        try {
            const b = atob(evidence.image.slice(22, 62));
            w = (b.charCodeAt(16) * 16777216) + (b.charCodeAt(17) << 16) + (b.charCodeAt(18) << 8) + b.charCodeAt(19);
            h = (b.charCodeAt(20) * 16777216) + (b.charCodeAt(21) << 16) + (b.charCodeAt(22) << 8) + b.charCodeAt(23);
        } catch (e) { w = 0; h = 0; }
    }
    return (w > 0 && h > 0) ? { w, h } : null;
}

// Captura vertical (mas alta que ancha): va en una sola hoja, imagen a la izquierda y ficha a la derecha.
function _pdfEsVertical(evidence) {
    if (evidence.type === 'table' || !evidence.image) return false;
    const dm = _pdfDimsImagen(evidence);
    return !!dm && dm.h > dm.w * 1.15;
}

// ============================================================================
// CAPA DE FORMATO (tema DRP): piezas que comparten las cuatro variantes del informe
// ============================================================================

const PDF_ANCHO_UTIL = PDF_TEMA.pagina.apaisada.anchoUtil;                                             // 757.89 pt
const PDF_ALTO_UTIL = PDF_TEMA.pagina.apaisada.alto - PDF_TEMA.pagina.margenes[1] - PDF_TEMA.pagina.margenes[3];   // 467.28 pt
const PDF_ALTO_IMAGEN = 404;     // alto de la caja de la captura en la hoja apaisada (la hoja lleva migas y barra de titulo arriba)
const PDF_ALTO_IMAGEN_VERTICAL = 436;   // idem para la captura vertical (imagen a la izquierda, ficha a la derecha)

// Color del texto de un resultado (los mismos colores de estado del tema que usan los documentos).
function _pdfColorResultado(resultado) {
    switch (resultado) {
        case 'PASA': return PDF_COLOR.ok;
        case 'NO PASA': return PDF_COLOR.error;
        case 'PASA CON OBSERVACIONES': return PDF_COLOR.aviso;
        case 'NO APLICA': return PDF_COLOR.textoTenue;
        default: return PDF_COLOR.texto;
    }
}

function _pdfResultadoCelda(resultado, extra) {
    const r = resultado || 'PASA';
    return PDF_TEMA.td(r, Object.assign({ color: _pdfColorResultado(r), bold: true, alignment: 'center' }, extra || {}));
}

function _pdfFechaHora(fecha) {
    return fecha ? new Date(fecha).toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }) : 'N/A';
}

function _pdfVersion(v) {
    const s = String(v == null ? '' : v).trim();
    if (!s) return '';
    return /^v/i.test(s) ? s : 'v' + s;
}

// El logo es el de la configuracion de la organizacion (igual que en los documentos); si todavia no se cargo, se pide.
async function _pdfAsegurarLogo() {
    try {
        const VS = window.ValidationSuite;
        if (!window.VS_LOGO_DATAURL && VS && typeof VS.tryAutoLoadLogo === 'function') await VS.tryAutoLoadLogo();
    } catch (e) { /* sin logo: el informe sale igual, con el espacio del logo vacio */ }
}

// Organizacion emisora: la configurada para el producto (la misma del logo); si no hay, DRP Assurance.
function _pdfOrganizacion() {
    try {
        if (typeof ConfigStore !== 'undefined') {
            const cfg = ConfigStore.load();
            if (cfg && cfg.organizacion && cfg.organizacion.nombre) return String(cfg.organizacion.nombre);
        }
    } catch (e) { /* configuracion no disponible */ }
    return 'DRP Assurance';
}

/**
 * Definicion del documento con el formato DRP: apaisado, margenes del tema, encabezado (logo, organizacion, nombre del
 * documento, codigo) y pie ((c) anio organizacion, codigo + version, "Pagina X de N") en todas las hojas menos la portada,
 * que no cuenta en la numeracion. `o.conPortada`: la primera hoja es la portada (sin encabezado ni pie).
 */
function _pdfDocDefinition(content, o) {
    const org = _pdfOrganizacion();
    const orgMay = org.toUpperCase();
    const conPortada = !!o.conPortada;
    const anio = new Date().getFullYear();
    const codigoPie = (o.codigo || '') + (o.version ? ' ' + _pdfVersion(o.version) : '');
    const def = {
        pageSize: PDF_CONFIG.pageSize,
        pageOrientation: PDF_CONFIG.pageOrientation,
        pageMargins: PDF_CONFIG.pageMargins,
        defaultStyle: PDF_CONFIG.defaultStyle,
        pageBreakBefore: PDF_TEMA.pageBreakBeforeApaisado,
        content: content,
        header: function (paginaActual) {
            if (conPortada && paginaActual === 1) return null;
            return PDF_TEMA.encabezadoPagina({
                logos: [window.VS_LOGO_DATAURL || null],
                organizacion: orgMay,
                titulo: _pdfRecortar(o.titulo || '', 110),
                codigo: o.codigo || '',
                anchoUtil: PDF_ANCHO_UTIL
            });
        },
        footer: function (paginaActual, total) {
            if (conPortada && paginaActual === 1) return null;
            return PDF_TEMA.piePagina({
                anio: anio,
                organizacion: org,
                codigo: codigoPie,
                pagina: conPortada ? paginaActual - 1 : paginaActual,
                total: conPortada ? total - 1 : total,
                anchoUtil: PDF_ANCHO_UTIL
            });
        },
        info: { title: o.titulo || 'Informe de evidencias', author: org, creator: 'SMART Validation' }
    };
    if (conPortada) {
        def.background = PDF_TEMA.copyrightPortada('© ' + anio + ' ' + org + ' — Documento Controlado — Distribución Restringida', PDF_CONFIG.pageMargins);
    }
    return def;
}

/**
 * Portada centrada del informe (logo, organizacion, subtitulo, titulo, banda azul con el sistema y tabla de datos).
 * `filas`: [[etiqueta, valor, extra?]] con valores vacios omitidos.
 */
function _pdfPortada(o) {
    return PDF_TEMA.portadaBloques({
        logos: [window.VS_LOGO_DATAURL || null],
        organizaciones: [_pdfOrganizacion()],
        subtitulo: 'Sistema de Gestión de Calidad GxP',
        titulo: o.titulo,
        tituloEn: o.tituloEn || 'Evidence report',
        sistema: o.sistema,
        sistemaSub: o.sistemaSub || '',
        filasDatos: (o.filas || []).filter(f => f[1] !== undefined && f[1] !== null && String(f[1]) !== '').map(f => PDF_TEMA.filaDato(f[0], String(f[1]), f[2])),
        anchoUtil: PDF_ANCHO_UTIL,
        anchoDatos: PDF_TEMA.pagina.anchoUtil,
        compacta: true
    });
}

// Linea de migas de pan (proyecto | protocolo | seccion | prueba), chica y tenue, que abre cada hoja.
function _pdfLineaMigas(texto, extra) {
    return Object.assign({ text: texto, fontSize: PDF_TAM.micro, color: PDF_COLOR.textoTenue, margin: [0, 0, 0, 6] }, extra || {});
}

// Migas "Proyecto: ... | Protocolo: ... | Carpeta: ..." de las hojas de carpeta y proyecto
function _pdfMigasCarpeta(contextInfo, nombreCarpeta) {
    return `Proyecto: ${_pdfRecortar(contextInfo.projectName || '', 40)} | Protocolo: ${_pdfRecortar(contextInfo.protocol || '', 45)} | Carpeta: ${_pdfRecortar(nombreCarpeta || contextInfo.folderName || '', 40)}`;
}

// Migas "proyecto | protocolo | seccion | prueba" de las hojas de prueba
function _pdfMigasPrueba(contextInfo, nombrePrueba) {
    return `${_pdfRecortar(contextInfo.projectName || '', 25)} | ${_pdfRecortar(contextInfo.protocol || '', 25)} | ${_pdfRecortar(contextInfo.section || '', 20)} | ${_pdfRecortar(nombrePrueba || contextInfo.testCode || '', 35)}`;
}

/**
 * Apertura de una hoja: migas de pan (con el salto de hoja y el ancla `id`) y titulo de seccion del tema (h1).
 * opciones: salto ('before' por defecto; false para no cortar hoja), id (destino de enlaces internos).
 */
function _pdfAperturaHoja(migas, titulo, opciones) {
    const o = opciones || {};
    const migasNodo = _pdfLineaMigas(migas);
    if (o.salto !== false) migasNodo.pageBreak = o.salto || 'before';
    if (o.id) migasNodo.id = o.id;
    return [migasNodo, ...PDF_TEMA.h1(titulo, { margenSuperior: 0, ancho: PDF_ANCHO_UTIL })];
}

// Barra de titulo de una hoja de captura: celda de encabezado del tema, de ancho completo.
function _pdfBandaTitulo(titulo, margenInferior) {
    return {
        table: {
            widths: ['*'],
            body: [[PDF_TEMA.th(titulo, { fontSize: PDF_TAM.sub, margin: [6, 4, 6, 4], border: [false, false, false, false] })]]
        },
        layout: PDF_TEMA.layout('sinLineas'),
        margin: [0, 0, 0, margenInferior]
    };
}

/**
 * Tabla del tema. `columnas`: [{ t: 'ROTULO', w: ancho, alineacion }]; `filas`: arreglo de arreglos de celdas ya armadas.
 * El tamano de letra y el layout salen de la cantidad de columnas (regla del tema). Encabezado marino repetido en cada hoja.
 */
function _pdfTabla(columnas, filas, opciones) {
    const o = opciones || {};
    const medidas = PDF_TEMA.tabla(columnas.length);
    const cab = columnas.map(c => PDF_TEMA.th(c.t, { fontSize: medidas.fontSize, alignment: c.alineacion || 'left' }));
    return {
        table: { headerRows: 1, widths: columnas.map(c => c.w), body: [cab].concat(filas), dontBreakRows: true },
        layout: PDF_TEMA.layout(medidas.layout),
        margin: o.margen || [0, 0, 0, 10]
    };
}

// Celda de texto del cuerpo de una tabla, al tamano que le corresponde por cantidad de columnas
function _pdfCelda(nCols, texto, extra) {
    return PDF_TEMA.td(texto, Object.assign({ fontSize: PDF_TEMA.tabla(nCols).fontSize }, extra || {}));
}

// Fila de separador (titulo de una prueba o categoria dentro de una tabla): ocupa todas las columnas
function _pdfFilaSeparador(nCols, texto) {
    const fila = [PDF_TEMA.td(texto, { colSpan: nCols, bold: true, color: PDF_COLOR.primario, fillColor: PDF_COLOR.separador, fontSize: PDF_TEMA.tabla(nCols).fontSize })];
    for (let i = 1; i < nCols; i++) fila.push({});
    return fila;
}

// Linea con los datos de la prueba que acompanan a la descripcion (usuario, rol, test case, criterio)
function _pdfDatosPrueba(evidence) {
    const partes = [];
    if (evidence.usuarioPrueba) partes.push(evidence.usuarioPrueba);
    if (evidence.rolPrueba) partes.push(`(${evidence.rolPrueba})`);
    if (evidence.testCaseRef) partes.push(`· ${evidence.testCaseRef}`);
    if (evidence.criterioRef) partes.push(`/${evidence.criterioRef}`);
    return partes.join(' ');
}

/**
 * Tabla de evidencias (PASO, OPERACION, DESCRIPCION, RESULTADO, EJECUTOR, FECHA/HORA): una sola definicion para el resumen
 * de prueba, el resumen de carpeta y la trazabilidad del proyecto.
 * grupos: [{ titulo, evidencias }]; si `titulo` viene, se agrega una fila separadora por grupo.
 */
function _pdfTablaEvidencias(grupos, ejecutorPorDefecto, opciones) {
    const o = opciones || {};
    const N = 6;
    const filas = [];
    grupos.forEach(g => {
        if (g.titulo) filas.push(_pdfFilaSeparador(N, g.titulo));
        g.evidencias.forEach(evidence => {
            const desc = evidence.description || (o.usarTitulo ? evidence.title : '') || 'Sin descripción';
            const datos = _pdfDatosPrueba(evidence);
            const celdaDesc = datos
                ? { stack: [{ text: desc }, { text: datos, fontSize: PDF_TAM.mini, italics: true, color: PDF_COLOR.textoSuave, margin: [0, 2, 0, 0] }], fontSize: PDF_TEMA.tabla(N).fontSize, color: PDF_COLOR.texto, lineHeight: 1.1 }
                : _pdfCelda(N, desc);
            filas.push([
                _pdfCelda(N, `#${String(evidence.step).padStart(3, '0')}`, { bold: true }),
                _pdfCelda(N, evidence.operacion || 'No especificado'),
                celdaDesc,
                _pdfResultadoCelda(evidence.resultado, { fontSize: PDF_TEMA.tabla(N).fontSize }),
                _pdfCelda(N, evidence.executor || (o.ejecutorDe && o.ejecutorDe(evidence)) || ejecutorPorDefecto || 'N/A'),
                _pdfCelda(N, _pdfFechaHora(evidence.captureTimestamp || evidence.timestamp), { alignment: 'center' })
            ]);
        });
    });
    return _pdfTabla([
        { t: 'PASO', w: 34 }, { t: 'OPERACIÓN', w: 110 }, { t: 'DESCRIPCIÓN', w: '*' },
        { t: 'RESULTADO', w: 78, alineacion: 'center' }, { t: 'EJECUTOR', w: 96 }, { t: 'FECHA/HORA', w: 74, alineacion: 'center' }
    ], filas, { margen: o.margen });
}

// Une saltos de hoja: un 'before' justo despues de un 'after' (o al inicio) no abre una hoja en blanco; el ultimo salto sobra.
function _pdfLimpiarSaltos(content) {
    for (let i = 0; i < content.length; i++) {
        const prev = content[i - 1];
        if (content[i].pageBreak === 'before' && (i === 0 || (prev && prev.pageBreak === 'after'))) delete content[i].pageBreak;
    }
    while (content.length > 0) {
        const last = content[content.length - 1];
        if (last.text === '' && !last.id && !last.table && !last.canvas) content.pop();
        else break;
    }
    if (content.length > 0) delete content[content.length - 1].pageBreak;
    return content;
}

// ---- Resumen de resultados (prueba, carpeta y proyecto): pocos numeros clave y una tabla limpia con barras finas ----
function _pdfNumerosClave(celdas) {
    return PDF_TEMA.indicadores(celdas);
}

// filas: [{ etiqueta, n, color }]; total = base de los porcentajes. Encabezado repetido si la tabla cortara de hoja.
function _pdfTablaResultados(filas, total, titulo) {
    const N = 4;
    const BW = 330;
    const medidas = PDF_TEMA.tabla(N);
    const cab = [
        PDF_TEMA.th(titulo || 'RESULTADO'), PDF_TEMA.th('CANTIDAD', { alignment: 'right' }),
        PDF_TEMA.th('%', { alignment: 'right' }), PDF_TEMA.th('PROPORCIÓN')
    ];
    const body = [cab];
    filas.forEach(f => {
        const pct = total > 0 ? (f.n / total) * 100 : 0;
        body.push([
            PDF_TEMA.td(f.etiqueta, { bold: true, color: f.color }),
            PDF_TEMA.td(String(f.n), { alignment: 'right' }),
            PDF_TEMA.td(pct.toFixed(1).replace('.0', '') + '%', { alignment: 'right' }),
            Object.assign(PDF_TEMA.barraProporcion(pct, f.color, BW), { margin: [0, 2, 0, 0] })
        ]);
    });
    return {
        table: { headerRows: 1, widths: [210, 70, 60, '*'], body: body, dontBreakRows: true },
        layout: PDF_TEMA.layout(medidas.layout),
        margin: [0, 0, 0, 12]
    };
}

function _pdfFilasResultados(st) {
    return [
        { etiqueta: 'PASA', n: st.pasa, color: _pdfColorResultado('PASA') },
        { etiqueta: 'PASA CON OBSERVACIONES', n: st.pasaObs, color: _pdfColorResultado('PASA CON OBSERVACIONES') },
        { etiqueta: 'NO PASA', n: st.noPasa, color: _pdfColorResultado('NO PASA') },
        { etiqueta: 'NO APLICA', n: st.noAplica, color: _pdfColorResultado('NO APLICA') }
    ];
}

function _pdfClavesEvidencias(st, extra) {
    const conf = st.pasa + st.pasaObs;
    const pct = st.total > 0 ? Math.round((conf / st.total) * 100) : 0;
    return _pdfNumerosClave([
        ...(extra || []),
        { l: 'EVIDENCIAS', v: st.total },
        { l: 'CONFORMES (PASA + CON OBS.)', v: conf + ' (' + pct + '%)', color: PDF_COLOR.ok },
        { l: 'NO PASA', v: st.noPasa, color: st.noPasa > 0 ? PDF_COLOR.error : PDF_COLOR.primario }
    ]);
}

// Caja de conclusion: marco marino fino con el texto justificado
function _pdfCajaTexto(texto, extra) {
    return Object.assign({
        table: { widths: ['*'], body: [[{ text: texto, alignment: 'justify', fontSize: PDF_TAM.cuerpo, lineHeight: PDF_TEMA.parrafo.lineHeight }]] },
        layout: PDF_TEMA.layout('caja'),
        margin: [0, 0, 0, 14]
    }, extra || {});
}

// Fila de datos de exportacion: tres recuadros "etiqueta / valor" sobre fondo suave
function _pdfCajaDatos(pares) {
    return {
        table: {
            widths: pares.map(() => '*'),
            body: [pares.map(p => ({
                stack: [
                    { text: p[0], fontSize: PDF_TAM.tabla, bold: true, color: PDF_COLOR.textoSuave, margin: [0, 0, 0, 3] },
                    { text: p[1], fontSize: PDF_TAM.cuerpo, bold: true, color: p[2] || PDF_COLOR.primario }
                ],
                fillColor: PDF_COLOR.fondoSuave
            }))]
        },
        layout: PDF_TEMA.layout('cajaLiviana')
    };
}

// ============================================================================
// FICHA Y HOJAS DE CAPTURA
// ============================================================================

function _pdfMigas(evidence, contextInfo) {
    const _pn = _pdfRecortar(contextInfo.projectName || 'Sin nombre', 25);
    const _pr = _pdfRecortar(contextInfo.protocol || '', 25);
    const _sc = _pdfRecortar(contextInfo.section || '', 20);
    const _tc = _pdfRecortar(contextInfo.testCode || '', 35);
    return `${_pn} | ${_pr} | ${_sc} | ${_tc} | Paso #${String(evidence.step).padStart(3, '0')}`;
}

// Ficha de la captura: los mismos datos de siempre, agrupados por tema (identificacion, ejecucion, resultado,
// descripcion y criterio), con los rotulos alineados y los datos cortos de a dos por renglon. Nada se recorta.
function _pdfFichaCaptura(evidence, contextInfo, anchoRotulo) {
    const esTabla = evidence.type === 'table';
    const ident = [
        { l: 'Proyecto', v: contextInfo.projectName || '' },
        { l: 'Protocolo', v: contextInfo.protocol || '' },
        { l: 'Sección', v: contextInfo.section || '' },
        { l: 'Prueba', v: contextInfo.testCode || '' }
    ];

    const ejec = [];
    const ejecutor = evidence.executor || contextInfo.executorGlobal;
    if (ejecutor) ejec.push({ l: 'Ejecutor', v: ejecutor });
    if (evidence.usuarioPrueba || evidence.rolPrueba) {
        const partes = [];
        if (evidence.usuarioPrueba) partes.push(evidence.usuarioPrueba);
        if (evidence.rolPrueba) partes.push(`(${evidence.rolPrueba})`);
        ejec.push({ l: 'Usuario / Rol', v: partes.join(' ') });
    }
    if (esTabla) {
        if (evidence.timestamp) ejec.push({ l: 'Fecha de creación', v: _pdfFechaHora(evidence.timestamp) });
        ejec.push({ l: 'Dimensiones', v: `${evidence.rows || 0} filas × ${evidence.cols || 0} columnas` });
        ejec.push({ l: 'Tipo', v: 'TABLA' });
    } else if (evidence.captureTimestamp || evidence.timestamp) {
        ejec.push({ l: 'Fecha captura', v: _pdfFechaHora(evidence.captureTimestamp || evidence.timestamp) });
    }
    if (!esTabla && evidence.dimensions) {
        let dimensionsText;
        if (typeof evidence.dimensions === 'string') {
            dimensionsText = evidence.dimensions.replace('x', ' x ') + ' px';
        } else if (evidence.dimensions.width) {
            dimensionsText = `${evidence.dimensions.width} x ${evidence.dimensions.height} px`;
        }
        if (dimensionsText) ejec.push({ l: 'Dimensiones', v: dimensionsText });
    }
    if (!esTabla && evidence.size) ejec.push({ l: 'Tamaño', v: evidence.size });
    if (!esTabla && evidence.exif) {
        const exifData = [];
        if (evidence.exif.dateTime) exifData.push(`Fecha: ${evidence.exif.dateTime}`);
        if (evidence.exif.make) exifData.push(`Fabricante: ${evidence.exif.make}`);
        if (evidence.exif.model) exifData.push(`Modelo: ${evidence.exif.model}`);
        if (exifData.length > 0) ejec.push({ l: 'EXIF', v: exifData.join('\n') });
    }

    const resultado = [{
        l: 'Resultado',
        v: { text: evidence.resultado || 'PASA', color: _pdfColorResultado(evidence.resultado || 'PASA'), bold: true },
        full: true
    }];

    const detalle = [];
    if (esTabla && evidence.title) detalle.push({ l: 'Título', v: evidence.title, full: true });
    if (evidence.description) detalle.push({ l: 'Descripción', v: evidence.description, full: true });
    if (evidence.operacion) detalle.push({ l: 'Operación', v: evidence.operacion, full: true });
    if (evidence.testCaseRef || evidence.criterioRef) {
        const partes = [];
        if (evidence.testCaseRef) partes.push({ text: evidence.testCaseRef, bold: true });
        if (evidence.testCaseRef && evidence.criterioRef) partes.push({ text: ' · ' });
        if (evidence.criterioRef) partes.push({ text: 'Criterio ' + evidence.criterioRef, italics: true });
        detalle.push({ l: 'Test Case', v: partes, full: true });
    }

    const body = [];
    const rotulo = (t) => PDF_TEMA.td(t, { bold: true, color: PDF_COLOR.primario, fillColor: PDF_COLOR.fondoSuave });
    const valor = (v, extra) => {
        const base = (v && typeof v === 'object' && !Array.isArray(v)) ? Object.assign({}, v) : { text: v };
        return Object.assign(PDF_TEMA.td('', {}), base, extra || {});
    };
    const grupo = (titulo, items) => {
        if (!items.length) return;
        body.push([
            PDF_TEMA.th(titulo, { colSpan: 4, fontSize: PDF_TAM.mini }),
            {}, {}, {}
        ]);
        let pend = null;
        const vaciar = () => {
            if (!pend) return;
            body.push([rotulo(pend.l), valor(pend.v, { colSpan: 3 }), {}, {}]);
            pend = null;
        };
        items.forEach(it => {
            if (it.full) { vaciar(); body.push([rotulo(it.l), valor(it.v, { colSpan: 3 }), {}, {}]); }
            else if (pend) { body.push([rotulo(pend.l), valor(pend.v), rotulo(it.l), valor(it.v)]); pend = null; }
            else pend = it;
        });
        vaciar();
    };
    grupo('IDENTIFICACIÓN', ident);
    grupo('EJECUCIÓN', ejec);
    grupo('RESULTADO', resultado);
    grupo('DESCRIPCIÓN Y CRITERIO', detalle);

    return {
        table: {
            widths: [anchoRotulo, '*', anchoRotulo, '*'],
            body: body,
            dontBreakRows: true
        },
        layout: PDF_TEMA.layout('media')
    };
}

// Caja de la captura: marco fino, fondo suave, imagen centrada (o "Imagen no disponible") de un alto fijo.
function _pdfCajaImagen(evidence, ancho, alto) {
    const celda = evidence.image
        ? { image: evidence.image, fit: [ancho - 16, alto - 8], alignment: 'center', fillColor: PDF_COLOR.fondoSuave, margin: [0, 0, 0, 0] }
        : PDF_TEMA.td('Imagen no disponible', { fontSize: PDF_TAM.sub, color: PDF_COLOR.textoTenue, italics: true, alignment: 'center', fillColor: PDF_COLOR.fondoSuave, margin: [0, Math.round(alto / 2) - 14, 0, 0] });
    return {
        table: { widths: ['*'], heights: [alto], body: [[celda]] },
        layout: PDF_TEMA.layout('estandar')
    };
}

function buildEvidencePage_Image(evidence, contextInfo, pageNumber, totalPages, customStepId = null) {
    // DETECTAR SI ES TABLA
    if (evidence.type === 'table') {
        return buildTablePage_Visual(evidence, contextInfo, customStepId);
    }

    const breadcrumb = _pdfMigas(evidence, contextInfo);
    const titulo = `${contextInfo.testCode} - Paso #${String(evidence.step).padStart(3, '0')}`;
    const stepId = customStepId || `evidence_${evidence.step}`;

    // CAPTURA VERTICAL: una sola hoja, imagen a la izquierda (a todo el alto) y la ficha a la derecha
    if (_pdfEsVertical(evidence)) {
        return [{
            columns: [
                { width: 272, stack: [_pdfCajaImagen(evidence, 272, PDF_ALTO_IMAGEN_VERTICAL)] },
                {
                    width: '*',
                    stack: [
                        _pdfLineaMigas(breadcrumb, { id: stepId }),
                        _pdfBandaTitulo(titulo, 8),
                        _pdfFichaCaptura(evidence, contextInfo, 62)
                    ]
                }
            ],
            columnGap: 14,
            pageBreak: 'before'
        }];
    }

    return [
        _pdfLineaMigas(breadcrumb, { id: stepId, pageBreak: 'before' }),
        _pdfBandaTitulo(titulo, 0),
        _pdfCajaImagen(evidence, PDF_ANCHO_UTIL, PDF_ALTO_IMAGEN)
    ];
}

function buildEvidencePage_Metadata(evidence, contextInfo, pageNumber, totalPages) {
    if (evidence.type === 'table') {
        return buildTablePage_Metadata(evidence, contextInfo);
    }

    // Captura vertical: la ficha ya esta en la hoja de la imagen. No hay segunda hoja.
    if (_pdfEsVertical(evidence)) {
        return [];
    }

    const breadcrumb = _pdfMigas(evidence, contextInfo);
    const titulo = `${contextInfo.testCode} - Paso #${String(evidence.step).padStart(3, '0')}`;

    return [
        _pdfLineaMigas(breadcrumb, { pageBreak: 'before' }),
        _pdfBandaTitulo(titulo, 8),
        _pdfFichaCaptura(evidence, contextInfo, 95)
    ];
}

async function exportEvidence(evidenceStep, testId) {
    try {
        const sessionData = await loadSessionForPDF();
        if (!sessionData) {
            throw new Error('No hay datos de sesión disponibles');
        }

        const test = sessionData.tests.find(t => t.id === testId);
        if (!test) {
            throw new Error('Prueba no encontrada');
        }

        const evidence = test.evidences.find(e => e.step === evidenceStep);
        if (!evidence) {
            throw new Error('Evidencia no encontrada');
        }

        // Cargar imagen (solo si es tipo imagen)
        if (evidence.type !== 'table') {
            evidence.image = await loadEvidenceImage(test, evidence);
        }

        // Validar que tabla tenga datos estructurados
        if (evidence.type === 'table' && !evidence.tableData) {
            evidence.tableData = extractTableDataFromHTML(evidence.tableHTML, evidence.rows, evidence.cols, evidence.hasHeader);
        }

        const group = sessionData.groups.find(g => g.id === test.groupId);
        const protocol = sessionData.protocols.find(p => p.id === (group ? group.protocolId : null));

        if (!group) {
            // Carpeta no encontrada
        }

        if (!protocol && group) {
            // Protocolo no encontrado
        }

        const protocolName = protocol ? `${protocol.code} - ${protocol.name}` : 'Sin protocolo';
        const sectionName = group ? group.name : 'Sin carpeta';

        const contextInfo = {
            projectName: sessionData.systemInfo?.nombreSistema || 'Sin nombre',
            protocol: protocolName,
            section: sectionName,
            testCode: test.name || 'Test',
            documentCode: `EV-${protocol ? protocol.code : 'DOC'}-${String(evidenceStep).padStart(3, '0')}`,
            executorGlobal: sessionData.executor || 'No especificado'
        };

        await _pdfAsegurarLogo();
        const content = _pdfLimpiarSaltos([
            ...buildEvidencePage_Image(evidence, contextInfo, 1, 2),
            ...buildEvidencePage_Metadata(evidence, contextInfo, 2, 2)
        ]);
        const docDefinition = _pdfDocDefinition(content, {
            titulo: `Informe de evidencia - ${contextInfo.testCode} - Paso #${String(evidenceStep).padStart(3, '0')}`,
            codigo: contextInfo.documentCode,
            conPortada: false
        });

        const fileName = `${contextInfo.documentCode}_Paso_${String(evidenceStep).padStart(3, '0')}.pdf`;

        const watermark_ev = await showWatermarkPicker();
        if (watermark_ev) docDefinition.watermark = watermark_ev;
        pdfMake.createPdf(docDefinition).download(fileName);
        _pdfAvisarImagenesFaltantes([{ name: test.name, evidences: [evidence] }]);

        return true;

    } catch (error) {
        window.__ultimoFalloExportPDF = error.message;   // lo lee el registro de auditoria
        alert('Error al exportar evidencia: ' + error.message);
        return false;
    }
}

async function testSingleEvidence() {
    const testId = 'test_1708123456789_def';
    const evidenceStep = 3;

    const result = await exportEvidence(evidenceStep, testId);

    if (result) {
        alert('PDF generado correctamente');
    }
}

async function exportTest(testId, userConclusion) {
    try {
        const sessionData = await loadSessionForPDF();
        if (!sessionData) {
            throw new Error('No hay datos de sesión disponibles');
        }

        const test = sessionData.tests.find(t => t.id === testId);
        if (!test) {
            throw new Error('Prueba no encontrada');
        }

        // USAR CONCLUSIÓN GUARDADA SI LA PRUEBA ESTÁ FINALIZADA
        const conclusion = test.finalized && test.conclusion
            ? test.conclusion
            : userConclusion;

        if (!conclusion) {
            throw new Error('No hay conclusión disponible para exportar');
        }

        const validEvidences = test.evidences.filter(e => !e.isEmpty);
        if (validEvidences.length === 0) {
            throw new Error('La prueba no tiene evidencias');
        }

        // Cargar todas las imágenes de las evidencias
        for (const evidence of validEvidences) {
            evidence.image = await loadEvidenceImage(test, evidence);
        }

        const group = sessionData.groups.find(g => g.id === test.groupId);
        const protocol = sessionData.protocols.find(p => p.id === (group ? group.protocolId : null));

        const protocolName = protocol ? `${protocol.code} - ${protocol.name}` : 'Sin protocolo';
        const sectionName = group ? group.name : 'Sin carpeta';

        const contextInfo = {
            projectName: sessionData.systemInfo?.nombreSistema || 'Sin nombre',
            protocol: protocolName,
            section: sectionName,
            testCode: test.name,
            documentCode: `TEST-${protocol ? protocol.code : 'DOC'}-${test.id.split('_')[1]}`,
            executorGlobal: sessionData.executor || 'No especificado'
        };

        // Calcular estadísticas
        const stats = calculateTestStats(validEvidences);

        // (sin hash: el que se calculaba incluia la hora de generacion y no las imagenes, no era verificable)
        // Construir contenido del PDF
        const content = [];

        // 1. PORTADA
        content.push(...buildTestCoverPage(test, contextInfo));

        // 2. RESUMEN EJECUTIVO
        content.push(...buildTestSummaryPage(test, stats, contextInfo));

        // 3. ÍNDICE DE EVIDENCIAS
        content.push(...buildTestIndexPage(validEvidences, test, contextInfo));

        // 4. EVIDENCIAS (2 páginas por evidencia: imagen + metadata)
        for (let i = 0; i < validEvidences.length; i++) {
            const evidence = validEvidences[i];
            content.push(...buildEvidencePage_Image(evidence, contextInfo, 0, 0));
            content.push(...buildEvidencePage_Metadata(evidence, contextInfo, 0, 0));
        }

        // 5. TABLA RESUMEN DE EVIDENCIAS
        content.push(...buildEvidencesSummaryTable(validEvidences, contextInfo));

        // 6. CONCLUSIÓN
        content.push(...buildConclusionAndHashPage(conclusion, null, contextInfo));

        // Crear PDF
        await _pdfAsegurarLogo();
        const docDefinition = _pdfDocDefinition(_pdfLimpiarSaltos(content), {
            titulo: `Informe de evidencias de prueba - ${test.name}`,
            codigo: contextInfo.documentCode,
            conPortada: true
        });

        const fileName = `${contextInfo.documentCode}_${test.name.replace(/[^a-zA-Z0-9]/g, '_')}.pdf`;

        const watermark_test = await showWatermarkPicker();
        if (watermark_test) docDefinition.watermark = watermark_test;
        pdfMake.createPdf(docDefinition).download(fileName);
        _pdfAvisarImagenesFaltantes([test]);

        return true;

    } catch (error) {
        window.__ultimoFalloExportPDF = error.message;
        alert('Error al exportar test: ' + error.message);
        return false;
    }
}

// ============================================================================
// INFORME DE PRUEBA
// ============================================================================

function buildTestCoverPage(testData, contextInfo) {
    return _pdfPortada({
        titulo: 'Informe de evidencias de prueba',
        sistema: contextInfo.projectName,
        sistemaSub: contextInfo.protocol,
        filas: [
            ['Código del documento', contextInfo.documentCode],
            ['Sección', contextInfo.section],
            ['Prueba', testData.name],
            ['Evidencias', testData.evidences.filter(e => !e.isEmpty).length],
            ['Ejecutor', contextInfo.executorGlobal],
            ['Fecha de emisión', new Date().toLocaleDateString('es-AR')]
        ]
    });
}

function buildTestSummaryPage(testData, stats, contextInfo) {
    return [
        ..._pdfAperturaHoja(_pdfMigasPrueba(contextInfo, testData.name), 'RESUMEN EJECUTIVO', { salto: false }),
        _pdfClavesEvidencias(stats),
        _pdfTablaResultados(_pdfFilasResultados(stats), stats.total)
    ];
}

function buildTestIndexPage(evidences, testData, contextInfo) {
    const validEvidences = evidences.filter(e => !e.isEmpty);
    const filas = validEvidences.map(evidence => [
        PDF_TEMA.td(`#${String(evidence.step).padStart(3, '0')}`, { bold: true, color: PDF_COLOR.primario, decoration: 'underline', linkToDestination: `evidence_${evidence.step}` }),
        PDF_TEMA.td(evidence.description || 'Sin descripción')
    ]);

    return [
        ..._pdfAperturaHoja(_pdfMigasPrueba(contextInfo, testData.name), 'ÍNDICE DE EVIDENCIAS'),
        _pdfTabla([{ t: 'PASO', w: 60 }, { t: 'DESCRIPCIÓN', w: '*' }], filas)
    ];
}

function buildEvidencesSummaryTable(evidences, contextInfo) {
    const validEvidences = evidences.filter(e => !e.isEmpty);
    return [
        ..._pdfAperturaHoja(_pdfMigasPrueba(contextInfo), 'TABLA RESUMEN DE EVIDENCIAS'),
        _pdfTablaEvidencias([{ evidencias: validEvidences }], contextInfo.executorGlobal)
    ];
}

function buildConclusionAndHashPage(conclusion, documentHash, contextInfo) {
    return [
        ..._pdfAperturaHoja(_pdfMigasPrueba(contextInfo), 'CONCLUSIÓN'),
        _pdfCajaTexto(conclusion || 'Sin conclusión')
    ];
}

// ============================================================================
// INFORME DE CARPETA
// ============================================================================

function buildFolderCoverPage(groupData, testsInFolder, contextInfo, globalStats) {
    return _pdfPortada({
        titulo: 'Informe de evidencias de carpeta',
        sistema: contextInfo.projectName,
        sistemaSub: contextInfo.protocol,
        filas: [
            ['Código del documento', contextInfo.documentCode],
            ['Carpeta', groupData.name],
            ['Pruebas', globalStats.totalTests],
            ['Evidencias', globalStats.total],
            ['Ejecutor', contextInfo.executorGlobal],
            ['Fecha de emisión', new Date().toLocaleDateString('es-AR')]
        ]
    });
}

function buildFolderSummaryPage(groupData, globalStats, testsInFolder, contextInfo) {
    // Una fila por prueba (si son muchas, la tabla corta entre filas y repite el encabezado)
    const filasPruebas = (testsInFolder || []).map(t => {
        const r = t.resultado || 'PASA';
        return [
            PDF_TEMA.td(t.name || ''),
            PDF_TEMA.td(String((t.evidences || []).filter(e => !e.isEmpty).length), { alignment: 'right' }),
            PDF_TEMA.td(t.finalized ? 'FINALIZADA' : 'EN PROGRESO', { color: PDF_COLOR.secundario }),
            PDF_TEMA.td(r, { bold: true, color: _pdfColorResultado(r) })
        ];
    });

    return [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo, groupData.name), 'RESUMEN EJECUTIVO DE CARPETA', { salto: false }),
        _pdfClavesEvidencias(globalStats, [{ l: 'PRUEBAS', v: globalStats.totalTests }]),
        _pdfTablaResultados(_pdfFilasResultados(globalStats), globalStats.total),
        _pdfTabla([
            { t: 'PRUEBA', w: '*' }, { t: 'EVIDENCIAS', w: 70, alineacion: 'right' }, { t: 'ESTADO', w: 90 }, { t: 'RESULTADO', w: 150 }
        ], filasPruebas, { margen: [0, 0, 0, 0] })
    ];
}

/**
 * Construir índice jerárquico (Prueba → Evidencias)
 */
function buildFolderIndexPage(testsInFolder, groupData, contextInfo) {
    const content = [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo, groupData.name), 'ÍNDICE DE CONTENIDO'),
        PDF_TEMA.h2('PRUEBAS Y EVIDENCIAS', { margenSuperior: 0 })
    ];

    testsInFolder.forEach((test, testIdx) => {
        const validEvidences = test.evidences.filter(e => !e.isEmpty);

        // Nombre de la prueba con estadísticas
        content.push({
            text: `PRUEBA ${testIdx + 1}: ${test.name}`,
            fontSize: PDF_TAM.sub,
            bold: true,
            color: PDF_COLOR.primario,
            margin: [0, testIdx > 0 ? 8 : 0, 0, 2]
        });

        content.push({
            text: `${validEvidences.length} evidencia${validEvidences.length !== 1 ? 's' : ''} | Estado: ${test.finalized ? 'FINALIZADA' : 'EN PROGRESO'} | Resultado: ${test.resultado || 'PASA'}`,
            fontSize: PDF_TAM.tabla,
            color: PDF_COLOR.textoTenue,
            italics: true,
            margin: [14, 0, 0, 3]
        });

        // TODAS las evidencias
        validEvidences.forEach((evidence) => {
            const stepId = `evidence_${test.id}_${evidence.step}`;
            const desc = evidence.description || evidence.title || 'Sin descripción';

            content.push({
                text: `#${String(evidence.step).padStart(3, '0')} - ${desc}`,
                fontSize: PDF_TAM.tabla,
                color: PDF_COLOR.texto,
                decoration: 'underline',
                linkToDestination: stepId,
                margin: [24, 1, 0, 1]
            });
        });
    });

    // SECCIÓN: Documentación de Cierre
    content.push(PDF_TEMA.h2('DOCUMENTACIÓN DE CIERRE', { margenSuperior: 14 }));
    content.push({
        text: 'RESUMEN DE EVIDENCIAS',
        fontSize: PDF_TAM.sub,
        bold: true,
        color: PDF_COLOR.primario,
        decoration: 'underline',
        linkToDestination: 'tabla_resumen_evidencias',
        margin: [0, 4, 0, 2]
    });
    content.push({
        text: 'Tabla consolidada de todas las evidencias ejecutadas, agrupadas por prueba',
        fontSize: PDF_TAM.tabla,
        color: PDF_COLOR.textoTenue,
        italics: true,
        margin: [14, 0, 0, 0]
    });
    content.push({
        text: 'CONCLUSIÓN DEL DOCUMENTO',
        fontSize: PDF_TAM.sub,
        bold: true,
        color: PDF_COLOR.primario,
        decoration: 'underline',
        linkToDestination: 'conclusion_documento',
        margin: [0, 8, 0, 2]
    });
    content.push({
        text: 'Conclusión técnica y resultado final de la carpeta',
        fontSize: PDF_TAM.tabla,
        color: PDF_COLOR.textoTenue,
        italics: true,
        margin: [14, 0, 0, 0]
    });

    // Nota final
    content.push({
        text: [
            { text: 'Nota: ', bold: true, color: PDF_COLOR.primario, fontSize: PDF_TAM.tabla },
            { text: 'Todos los elementos subrayados son enlaces navegables. Click para ir directamente a la sección correspondiente.', color: PDF_COLOR.textoTenue, fontSize: PDF_TAM.tabla, italics: true }
        ],
        margin: [0, 14, 0, 0]
    });

    return content;
}

/**
 * Construir tabla resumen de evidencias (agrupadas por prueba)
 */
function buildFolderEvidencesSummaryTable(testsInFolder, contextInfo, folderId = '') {
    // ID único por carpeta para evitar duplicados
    const uniqueId = folderId ? `tabla_resumen_evidencias_${folderId}` : 'tabla_resumen_evidencias';
    const grupos = testsInFolder.map(test => ({ titulo: test.name.toUpperCase(), evidencias: test.evidences.filter(e => !e.isEmpty) }));

    return [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo), 'TABLA RESUMEN DE EVIDENCIAS', { id: uniqueId }),
        _pdfTablaEvidencias(grupos, contextInfo.executorGlobal)
    ];
}

function buildFolderConclusionAndHashPage(conclusion, documentHash, contextInfo) {
    const ahora = new Date();
    return [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo), 'CONCLUSIÓN DE CARPETA', { id: 'conclusion_documento' }),
        _pdfCajaTexto(conclusion || 'Sin conclusión'),
        PDF_TEMA.h2('INFORMACIÓN DE EXPORTACIÓN', { margenSuperior: 8 }),
        _pdfCajaDatos([
            ['Fecha de exportación:', ahora.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' })],
            ['Hora de exportación:', ahora.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })],
            ['Generado por:', contextInfo.executorGlobal || 'No especificado']
        ])
    ];
}

// ============================================================================
// TABLAS NATIVAS
// Renderiza tablas como objetos nativos de pdfMake
// ============================================================================

/**
 * Construir página de tabla (imagen conceptual + metadata)
 * @param {Object} evidence - Evidencia de tipo tabla
 * @param {Object} contextInfo - Información de contexto
 */
function buildTablePage_Visual(evidence, contextInfo, customStepId = null) {
    const breadcrumb = _pdfMigas(evidence, contextInfo);
    const titulo = `${contextInfo.testCode} - Paso #${String(evidence.step).padStart(3, '0')} - TABLA`;
    const stepId = customStepId || `evidence_${evidence.step}`;

    const content = [
        _pdfLineaMigas(breadcrumb, { id: stepId, pageBreak: 'before' }),
        _pdfBandaTitulo(titulo, 10)
    ];

    // Título de la tabla (si existe)
    if (evidence.title) {
        content.push(PDF_TEMA.h2(evidence.title, { margenSuperior: 0 }));
    }

    // Descripción (si existe)
    if (evidence.description) {
        content.push({
            text: evidence.description,
            fontSize: PDF_TAM.cuerpo,
            color: PDF_COLOR.texto,
            margin: [0, 0, 0, 8],
            alignment: 'justify'
        });
    }

    // Renderizar tabla nativa en PDF
    if (evidence.tableData && Array.isArray(evidence.tableData)) {
        content.push(buildPDFTableFromData(evidence.tableData, evidence.hasHeader));
    } else {
        content.push({
            text: 'Datos de tabla no disponibles',
            fontSize: PDF_TAM.sub,
            color: PDF_COLOR.textoTenue,
            italics: true,
            alignment: 'center',
            margin: [0, 50, 0, 50]
        });
    }

    return content;
}

/**
 * Construir metadata de tabla
 */
function buildTablePage_Metadata(evidence, contextInfo) {
    const breadcrumb = _pdfMigas(evidence, contextInfo);
    const titulo = `${contextInfo.testCode} - Paso #${String(evidence.step).padStart(3, '0')} - TABLA`;

    // Misma ficha agrupada que la de las capturas (los mismos datos de la tabla de siempre)
    return [
        _pdfLineaMigas(breadcrumb, { pageBreak: 'before' }),
        _pdfBandaTitulo(titulo, 8),
        _pdfFichaCaptura(evidence, contextInfo, 95)
    ];
}

/**
 * Convertir tableData a tabla nativa de pdfMake
 */
function buildPDFTableFromData(tableData, hasHeader) {
    if (!tableData || !Array.isArray(tableData) || tableData.length === 0) {
        return {
            text: 'Tabla vacía',
            fontSize: PDF_TAM.sub,
            color: PDF_COLOR.textoTenue,
            italics: true
        };
    }

    const cols = tableData[0]?.length || 0;

    // SIEMPRE usar ancho proporcional (100% del ancho disponible)
    const widths = new Array(cols).fill('*');

    // La letra baja con la cantidad de columnas (regla del tema: más de 5 columnas reduce la letra)
    const medidas = PDF_TEMA.tabla(cols);

    const pdfTableBody = [];

    // Header
    if (hasHeader && tableData[0]) {
        pdfTableBody.push(tableData[0].map(cell => PDF_TEMA.th(cell || '', { fontSize: medidas.fontSize })));
    }

    // Body rows
    const startRow = hasHeader ? 1 : 0;
    for (let r = startRow; r < tableData.length; r++) {
        pdfTableBody.push(tableData[r].map(cell => PDF_TEMA.td(cell || '', { fontSize: medidas.fontSize })));
    }

    return {
        table: {
            headerRows: hasHeader ? 1 : 0,
            widths: widths,
            body: pdfTableBody
        },
        layout: PDF_TEMA.layout(medidas.layout),
        margin: [0, 0, 0, 10]
    };
}

// ============================================================================
// SEPARADORES Y CONCLUSIONES DE PRUEBA (informes de carpeta y de proyecto)
// ============================================================================

// Hoja de apertura de una prueba: numero, nombre, tres numeros clave y su contexto.
function _pdfSeparadorPrueba(test, testNumber, totalTests, contextInfo, conContexto) {
    const validEvidences = test.evidences.filter(e => !e.isEmpty);
    const resultado = test.resultado || 'PASA';
    const content = [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo), `PRUEBA ${testNumber} DE ${totalTests}: ${test.name}`),
        PDF_TEMA.indicadores([
            { l: 'EVIDENCIAS', v: validEvidences.length },
            { l: 'ESTADO', v: test.finalized ? 'FINALIZADA' : 'EN PROGRESO', color: test.finalized ? PDF_COLOR.ok : PDF_COLOR.aviso },
            { l: 'RESULTADO', v: resultado, color: _pdfColorResultado(resultado) }
        ])
    ];
    const N = 2;
    const filas = (conContexto
        ? [['Carpeta', contextInfo.folderName], ['Protocolo', (contextInfo.protocol || '').split(' - ')[0]], ['Proyecto', contextInfo.projectName]]
        : [['Proyecto', contextInfo.projectName], ['Protocolo', contextInfo.protocol]]
    ).map(f => [
        PDF_TEMA.td(f[0], { bold: true, color: PDF_COLOR.primario, fillColor: PDF_COLOR.fondoSuave }),
        PDF_TEMA.td(f[1] || '')
    ]);
    content.push({ table: { widths: [110, '*'], body: filas }, layout: PDF_TEMA.layout(PDF_TEMA.tabla(N).layout), margin: [0, 0, 0, 0] });
    return content;
}

function buildTestSeparatorPage(test, testNumber, totalTests, contextInfo) {
    return _pdfSeparadorPrueba(test, testNumber, totalTests, contextInfo, true);
}

/**
 * Construir página de conclusión de prueba individual
 */
function buildTestConclusionPage(test, contextInfo, includeTraceability = true, isLastTest = false) {
    // Formatear fecha y hora de finalización
    const finalizationDate = test.finalizationDate ? new Date(test.finalizationDate) : new Date();
    const fecha = finalizationDate.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
    const hora = finalizationDate.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

    const content = [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo), `CONCLUSIÓN DE PRUEBA: ${test.name}`),
        _pdfCajaTexto(test.conclusion || 'Sin conclusión registrada', { margin: [0, 0, 0, includeTraceability ? 14 : 0] })
    ];

    // TRAZABILIDAD (solo si se solicita)
    if (includeTraceability) {
        const r = test.resultado || 'PASA';
        content.push(
            PDF_TEMA.h2('TRAZABILIDAD DE FINALIZACIÓN', { margenSuperior: 4 }),
            _pdfCajaDatos([
                ['Resultado de la prueba:', r, _pdfColorResultado(r)],
                ['Fecha de finalización:', fecha],
                ['Hora de finalización:', hora],
                ['Ejecutor:', test.executor || contextInfo.executorGlobal || 'No especificado']
            ])
        );
    }

    return content;
}

function calculateTestStats(evidences) {
    const validEvidences = evidences.filter(e => !e.isEmpty);

    return {
        total: validEvidences.length,
        pasa: validEvidences.filter(e => e.resultado === 'PASA').length,
        noPasa: validEvidences.filter(e => e.resultado === 'NO PASA').length,
        pasaObs: validEvidences.filter(e => e.resultado === 'PASA CON OBSERVACIONES').length,
        noAplica: validEvidences.filter(e => e.resultado === 'NO APLICA').length
    };
}

function buildPieChartSVG(stats) {
    const total = stats.pasa + stats.noPasa + stats.pasaObs + stats.noAplica;

    if (total === 0) {
        return `<svg viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg">
            <circle cx="100" cy="100" r="80" fill="${COLORS.neutral}" opacity="0.3"/>
            <text x="100" y="100" text-anchor="middle" dominant-baseline="middle" font-size="14" fill="${COLORS.text}">Sin datos</text>
        </svg>`;
    }

    const data = [
        { value: stats.pasa, color: COLORS.pass, label: 'PASA' },
        { value: stats.noPasa, color: COLORS.fail, label: 'NO PASA' },
        { value: stats.pasaObs, color: COLORS.passObs, label: 'PASA CON OBS' },
        { value: stats.noAplica, color: COLORS.notApplicable, label: 'NO APLICA' }
    ].filter(d => d.value > 0);

    const cx = 100;
    const cy = 100;
    const radius = 80;

    let currentAngle = -90;
    let paths = '';

    data.forEach(item => {
        const percentage = item.value / total;
        const angle = percentage * 360;

        const startAngle = currentAngle;
        const endAngle = currentAngle + angle;

        const startRad = (startAngle * Math.PI) / 180;
        const endRad = (endAngle * Math.PI) / 180;

        const x1 = cx + radius * Math.cos(startRad);
        const y1 = cy + radius * Math.sin(startRad);
        const x2 = cx + radius * Math.cos(endRad);
        const y2 = cy + radius * Math.sin(endRad);

        const largeArc = angle > 180 ? 1 : 0;

        paths += `
            <path d="M ${cx},${cy} L ${x1},${y1} A ${radius},${radius} 0 ${largeArc},1 ${x2},${y2} Z" 
                  fill="${item.color}" 
                  stroke="white" 
                  stroke-width="2"/>
        `;

        currentAngle = endAngle;
    });

    const innerCircle = `<circle cx="${cx}" cy="${cy}" r="40" fill="white"/>`;

    return `<svg viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg">
        ${paths}
        ${innerCircle}
    </svg>`;
}

async function generateDocumentHash(testData, evidences) {
    const dataString = JSON.stringify({
        testName: testData.name,
        testId: testData.id,
        evidenceCount: evidences.filter(e => !e.isEmpty).length,
        timestamp: new Date().toISOString(),
        evidences: evidences.map(e => ({
            step: e.step,
            resultado: e.resultado,
            timestamp: e.timestamp
        }))
    });

    const encoder = new TextEncoder();
    const data = encoder.encode(dataString);
    const hashBuffer = await crypto.subtle.digest('SHA-256', data);
    const hashArray = Array.from(new Uint8Array(hashBuffer));
    const hashHex = hashArray.map(b => b.toString(16).padStart(2, '0')).join('');

    return hashHex;
}

/* ============================================================================
   EXPORTACIÓN PDF - CARPETA/SECCIÓN COMPLETA
   Consolida todas las pruebas de una carpeta en un PDF único
   ============================================================================ */

/**
 * Exportar carpeta completa (todas las pruebas de una sección)
 * @param {string} groupId - ID de la carpeta/grupo
 * @param {string} userConclusion - Conclusión de la carpeta (obligatoria)
 */
async function exportFolder(groupId, userConclusion) {
    try {
        const sessionData = await loadSessionForPDF();
        if (!sessionData) {
            throw new Error('No hay datos de sesión disponibles');
        }

        const group = sessionData.groups.find(g => g.id === groupId);
        if (!group) {
            throw new Error('Carpeta no encontrada');
        }

        // Encontrar TODAS las pruebas de esta carpeta
        const testsInFolder = sessionData.tests.filter(t => t.groupId === groupId);

        if (testsInFolder.length === 0) {
            throw new Error('La carpeta no tiene pruebas');
        }

        // VALIDACIÓN CRÍTICA: Todas las pruebas deben estar finalizadas
        const unfinalizedTests = testsInFolder.filter(t => !t.finalized);
        if (unfinalizedTests.length > 0) {
            const testNames = unfinalizedTests.map(t => `• ${t.name}`).join('\n');
            throw new Error(`Todas las pruebas deben estar finalizadas antes de exportar la carpeta.\n\nPruebas pendientes:\n${testNames}`);
        }

        // USAR CONCLUSIÓN GUARDADA SI LA CARPETA ESTÁ FINALIZADA
        const conclusion = group.finalized && group.conclusion
            ? group.conclusion
            : userConclusion;

        if (!conclusion) {
            throw new Error('La conclusión de carpeta es obligatoria');
        }

        // Cargar TODAS las imágenes de TODAS las evidencias de TODAS las pruebas
        let allEvidences = [];
        for (const test of testsInFolder) {
            const validEvidences = test.evidences.filter(e => !e.isEmpty);

            for (const evidence of validEvidences) {
                evidence.image = await loadEvidenceImage(test, evidence);

                // Agregar referencia a la prueba para contexto
                evidence.testName = test.name;
                evidence.testId = test.id;
            }

            allEvidences = allEvidences.concat(validEvidences);
        }

        if (allEvidences.length === 0) {
            throw new Error('No hay evidencias en ninguna prueba de la carpeta');
        }

        const protocol = sessionData.protocols.find(p => p.id === group.protocolId);
        const protocolName = protocol ? `${protocol.code} - ${protocol.name}` : 'Sin protocolo';

        const contextInfo = {
            projectName: sessionData.systemInfo?.nombreSistema || 'Sin nombre',
            protocol: protocolName,
            section: group.name,
            folderName: group.name,
            documentCode: `FOLDER-${protocol ? protocol.code : 'DOC'}-${group.id.split('_')[1]}`,
            executorGlobal: sessionData.executor || 'No especificado'
        };

        // Calcular estadísticas globales
        const globalStats = calculateFolderStats(testsInFolder);

        // Construir contenido del PDF
        const content = [];

        // 1. PORTADA
        content.push(...buildFolderCoverPage(group, testsInFolder, contextInfo, globalStats));

        // 2. RESUMEN EJECUTIVO
        content.push(...buildFolderSummaryPage(group, globalStats, testsInFolder, contextInfo));

        // 3. ÍNDICE JERÁRQUICO
        content.push(...buildFolderIndexPage(testsInFolder, group, contextInfo));

        // 4. EVIDENCIAS Y CONCLUSIONES POR PRUEBA
        for (let testIdx = 0; testIdx < testsInFolder.length; testIdx++) {
            const test = testsInFolder[testIdx];
            const testEvidences = test.evidences.filter(e => !e.isEmpty);
            const isLastTest = testIdx === testsInFolder.length - 1;

            // CARÁTULA SEPARADORA DE PRUEBA
            content.push(...buildTestSeparatorPage(test, testIdx + 1, testsInFolder.length, contextInfo));

            // EVIDENCIAS DE LA PRUEBA
            for (let evidIdx = 0; evidIdx < testEvidences.length; evidIdx++) {
                const evidence = testEvidences[evidIdx];

                // Contexto específico de la prueba
                const evidenceContext = {
                    ...contextInfo,
                    testCode: test.name
                };

                // ID único global para evitar duplicados entre pruebas
                const globalStepId = `evidence_${test.id}_${evidence.step}`;

                content.push(...buildEvidencePage_Image(evidence, evidenceContext, 0, 0, globalStepId));
                content.push(...buildEvidencePage_Metadata(evidence, evidenceContext, 0, 0));
            }

            // CONCLUSIÓN Y TRAZABILIDAD DE LA PRUEBA
            // Solo agregar si la prueba está finalizada
            // Si es la última prueba, NO agregar pageBreak para evitar página en blanco
            if (test.finalized) {
                content.push(...buildTestConclusionPage(test, contextInfo, true, isLastTest));
            }
        }

        // 5. TABLA RESUMEN DE EVIDENCIAS (por prueba)
        content.push(...buildFolderEvidencesSummaryTable(testsInFolder, contextInfo));

        // 6. CONCLUSIÓN
        content.push(...buildFolderConclusionAndHashPage(conclusion, null, contextInfo));

        // Crear PDF
        await _pdfAsegurarLogo();
        const docDefinition = _pdfDocDefinition(_pdfLimpiarSaltos(content), {
            titulo: `Informe de evidencias de carpeta - ${group.name}`,
            codigo: contextInfo.documentCode,
            conPortada: true
        });

        const fileName = `${contextInfo.documentCode}_${group.name.replace(/[^a-zA-Z0-9]/g, '_')}.pdf`;

        const watermark_folder = await showWatermarkPicker();
        if (watermark_folder) docDefinition.watermark = watermark_folder;
        pdfMake.createPdf(docDefinition).download(fileName);
        _pdfAvisarImagenesFaltantes(testsInFolder);

        return true;

    } catch (error) {
        window.__ultimoFalloExportPDF = error.message;
        alert('Error al exportar carpeta:\n\n' + error.message);
        return false;
    }
}

/**
 * Calcular estadísticas globales de todas las pruebas de la carpeta
 */
function calculateFolderStats(testsInFolder) {
    let globalStats = {
        total: 0,
        pasa: 0,
        noPasa: 0,
        pasaObs: 0,
        noAplica: 0,
        totalTests: testsInFolder.length,
        testsFinalized: testsInFolder.filter(t => t.finalized).length
    };

    testsInFolder.forEach(test => {
        const validEvidences = test.evidences.filter(e => !e.isEmpty);

        globalStats.total += validEvidences.length;
        globalStats.pasa += validEvidences.filter(e => e.resultado === 'PASA').length;
        globalStats.noPasa += validEvidences.filter(e => e.resultado === 'NO PASA').length;
        globalStats.pasaObs += validEvidences.filter(e => e.resultado === 'PASA CON OBSERVACIONES').length;
        globalStats.noAplica += validEvidences.filter(e => e.resultado === 'NO APLICA').length;
    });

    return globalStats;
}

/**
 * Generar hash SHA-256 de la carpeta completa
 */
async function generateFolderHash(groupData, testsInFolder, allEvidences) {
    const dataString = JSON.stringify({
        folderName: groupData.name,
        folderId: groupData.id,
        testsCount: testsInFolder.length,
        evidenceCount: allEvidences.length,
        timestamp: new Date().toISOString(),
        tests: testsInFolder.map(test => ({
            id: test.id,
            name: test.name,
            finalized: test.finalized,
            evidenceCount: test.evidences.filter(e => !e.isEmpty).length
        })),
        evidences: allEvidences.map(e => ({
            step: e.step,
            testId: e.testId,
            resultado: e.resultado,
            timestamp: e.timestamp
        }))
    });

    const encoder = new TextEncoder();
    const data = encoder.encode(dataString);
    const hashBuffer = await crypto.subtle.digest('SHA-256', data);
    const hashArray = Array.from(new Uint8Array(hashBuffer));
    const hashHex = hashArray.map(b => b.toString(16).padStart(2, '0')).join('');

    return hashHex;
}

/**
 * Generar hash SHA-256 para proyecto completo
 */
async function generateProjectHash(projectData, folders, allTests) {
    const dataString = JSON.stringify({
        projectName: projectData.systemInfo?.nombreSistema || 'Sin nombre',
        projectId: projectData.id || 'project',
        folderCount: folders.length,
        testCount: allTests.length,
        evidenceCount: allTests.reduce((sum, t) =>
            sum + t.evidences.filter(e => !e.isEmpty).length, 0),
        timestamp: new Date().toISOString(),
        folders: folders.map(f => ({
            id: f.id,
            name: f.name
        })),
        tests: allTests.map(t => ({
            id: t.id,
            name: t.name,
            groupId: t.groupId,
            evidenceCount: t.evidences.filter(e => !e.isEmpty).length
        }))
    });

    const encoder = new TextEncoder();
    const data = encoder.encode(dataString);
    const hashBuffer = await crypto.subtle.digest('SHA-256', data);
    const hashArray = Array.from(new Uint8Array(hashBuffer));
    const hashHex = hashArray.map(b => b.toString(16).padStart(2, '0')).join('');

    return hashHex;
}

/**
 * Extraer tableData desde HTML (para tablas antiguas sin tableData)
 * MEJORADA: Maneja thead y tbody correctamente
 */
function extractTableDataFromHTML(tableHTML, rows, cols, hasHeader) {
    //     console.log('ðŸ” Extrayendo tableData desde HTML...');
    //     console.log('hasHeader:', hasHeader, 'rows:', rows, 'cols:', cols);

    if (!tableHTML) {
    //         console.warn('âš ï¸ tableHTML vacío, generando tabla vacía');
        const data = [];
        for (let r = 0; r < (rows || 3); r++) {
            const row = [];
            for (let c = 0; c < (cols || 4); c++) {
                row.push(hasHeader && r === 0 ? `Columna ${c + 1}` : '');
            }
            data.push(row);
        }
        return data;
    }

    const data = [];
    const temp = new DOMParser().parseFromString(String(tableHTML || ''), 'text/html').body;   // inerte: no ejecuta nada

    const table = temp.querySelector('table');
    if (!table) {
    //         console.error('âŒ No se encontró <table> en el HTML');
        return data;
    }

    // EXTRAER HEADER (si existe)
    if (hasHeader) {
        const thead = table.querySelector('thead');
        if (thead) {
            const headerRow = thead.querySelector('tr');
            if (headerRow) {
                const headerCells = headerRow.querySelectorAll('th');
                const headerData = [];
                headerCells.forEach(cell => {
                    // Buscar input dentro de th (tablas editables)
                    const input = cell.querySelector('input');
                    const value = input ? input.value : cell.textContent;
                    headerData.push(value.trim() || '');
                });
                if (headerData.length > 0) {
                    data.push(headerData);
    //                     console.log('âœ… Header extraído:', headerData);
                }
            }
        } else {
            // Header en primera fila de tbody
            const firstRow = table.querySelector('tbody tr');
            if (firstRow) {
                const cells = firstRow.querySelectorAll('th, td');
                const headerData = [];
                cells.forEach(cell => {
                    const input = cell.querySelector('input');
                    const value = input ? input.value : cell.textContent;
                    headerData.push(value.trim() || '');
                });
                if (headerData.length > 0) {
                    data.push(headerData);
                }
            }
        }
    }

    // EXTRAER BODY
    const tbody = table.querySelector('tbody');
    if (tbody) {
        const bodyRows = tbody.querySelectorAll('tr');
        const startIdx = hasHeader && !table.querySelector('thead') ? 1 : 0; // Saltar primera fila si header estaba en tbody

        for (let i = startIdx; i < bodyRows.length; i++) {
            const tr = bodyRows[i];
            const cells = tr.querySelectorAll('td');
            const rowData = [];

            cells.forEach(cell => {
                // Buscar input dentro de td (tablas editables)
                const input = cell.querySelector('input');
                const value = input ? input.value : cell.textContent;
                rowData.push(value.trim() || '');
            });

            if (rowData.length > 0) {
                data.push(rowData);
            }
        }
    }

    //     console.log('âœ… tableData extraído:', data.length, 'filas');
    //     console.log('Datos:', data);

    return data;
}

// ============================================================================
// INFORME DE PROYECTO
// ============================================================================

// Titulo de hoja sin migas (hojas del informe de proyecto): h1 del tema con salto de hoja y ancla opcionales.
function _pdfTituloHoja(titulo, opciones) {
    const o = opciones || {};
    const nodos = PDF_TEMA.h1(titulo, { margenSuperior: 0, ancho: PDF_ANCHO_UTIL });
    if (o.salto !== false) nodos[0].pageBreak = o.salto || 'before';
    if (o.id) nodos[0].id = o.id;
    return nodos;
}

function _pdfFilasPlano(pares, anchoRotulo) {
    return {
        table: {
            widths: [anchoRotulo || 110, '*'],
            body: pares.map(p => [
                PDF_TEMA.td(p[0], { bold: true, color: PDF_COLOR.primario, fillColor: PDF_COLOR.fondoSuave }),
                PDF_TEMA.td(p[1] || '', p[2] || {})
            ])
        },
        layout: PDF_TEMA.layout('estandar'),
        margin: [0, 0, 0, 10]
    };
}

/*
Construir portada para PDF de PROYECTO (misma portada centrada que el resto de los documentos)
 */
function buildProjectCoverPage(projectData, globalStats, exportData) {
    const projectName = projectData.systemInfo?.nombreSistema || 'Sistema sin nombre';
    // Empresa: la que carga el usuario en el formulario de exportacion; si no hay dato no se muestra ninguna.
    const empresa = ((exportData && exportData.empresa) || '').toString().trim();
    const executor = projectData.executor || 'No especificado';

    // Estado real: FINALIZADO solo si todas las pruebas del protocolo estan finalizadas; sin pruebas no se muestra estado.
    const _pruebas = projectData.tests || [];
    const estadoTexto = _pruebas.length === 0 ? '' : (_pruebas.every(t => t.finalized) ? 'FINALIZADO' : 'EN PROGRESO');
    const estadoColor = estadoTexto === 'FINALIZADO' ? PDF_COLOR.ok : PDF_COLOR.aviso;

    // Fecha de finalizacion (usar la mas reciente de las pruebas)
    let fechaFinalizacion = new Date();
    if (projectData.tests && projectData.tests.length > 0) {
        const fechas = projectData.tests
            .filter(t => t.finalizationDate)
            .map(t => new Date(t.finalizationDate));
        if (fechas.length > 0) {
            fechaFinalizacion = new Date(Math.max(...fechas));
        }
    }

    // Si no todo esta finalizado no hay "fecha de finalizacion": se muestra la de emision.
    if (estadoTexto !== 'FINALIZADO') fechaFinalizacion = new Date();
    const etiquetaFecha = estadoTexto === 'FINALIZADO' ? 'Fecha de finalización' : 'Fecha de emisión';
    const fechaStr = fechaFinalizacion.toLocaleDateString('es-AR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric'
    });

    // Código del documento (ingresado por el usuario)
    const fecha = new Date();
    const docId = (exportData && exportData.documentCode) || `PROJ-${projectName.substring(0, 4).toUpperCase()}-${fecha.getFullYear()}${String(fecha.getMonth() + 1).padStart(2, '0')}${String(fecha.getDate()).padStart(2, '0')}`;

    return _pdfPortada({
        titulo: 'Informe de evidencias del proyecto',
        tituloEn: 'Project evidence report',
        sistema: projectName,
        sistemaSub: `${globalStats.totalEvidences} evidencias documentadas | ${globalStats.totalGroups} carpetas | ${globalStats.totalTests} pruebas`,
        filas: [
            ['Código del documento', docId],
            ['Versión', _pdfVersion(exportData && exportData.version)],
            ['Empresa', empresa],
            ['Estado', estadoTexto, { color: estadoColor, bold: true }],
            ['Ejecutor', executor],
            [etiquetaFecha, fechaStr],
            ['Emitido', fecha.toLocaleDateString('es-AR')],
            ['Referencia', 'GAMP 5 Segunda Edición']
        ]
    });
}

/**
 * Construir resumen ejecutivo del proyecto (hoja de metricas y hoja de metodologia y equipo)
 */
function buildProjectExecutiveSummary(projectData, exportData, globalStats) {
    const duracionDias = Math.ceil((new Date(exportData.fechaFin) - new Date(exportData.fechaInicio)) / (1000 * 60 * 60 * 24));
    // Conformidad basada en resultados de PRUEBAS (PASA + PASA CON OBS = conformes)
    const conformidad = globalStats.totalTests > 0
        ? Math.round(((globalStats.pasa + globalStats.pasaObs) / globalStats.totalTests) * 100)
        : 0;
    const confColor = conformidad === 100 ? PDF_COLOR.ok : (conformidad >= 80 ? PDF_COLOR.aviso : PDF_COLOR.error);
    const nombreSistema = projectData.systemInfo?.nombreSistema || 'Sin nombre';

    const page1 = [
        ..._pdfTituloHoja('RESUMEN EJECUTIVO', { salto: false }),

        // IDENTIFICACION
        _pdfFilasPlano([
            ['Sistema evaluado', nombreSistema + (exportData.version ? '   ' + exportData.version : '')],
            ['Clasificación GAMP', `Categoría ${exportData.gampCategory} | Criticidad: ${exportData.criticidad}`],
            ['Marco regulatorio', exportData.marcoRegulatorio || 'GAMP 5']
        ]),

        // NUMEROS CLAVE (una sola fila) y cronograma
        PDF_TEMA.h2('MÉTRICAS DE EJECUCIÓN', { margenSuperior: 0 }),
        _pdfNumerosClave([
            { l: 'SECCIONES', v: globalStats.totalGroups },
            { l: 'PRUEBAS', v: globalStats.totalTests },
            { l: 'EVIDENCIAS', v: globalStats.totalEvidences },
            { l: 'CONFORMIDAD', v: `${conformidad}%`, color: confColor },
            { l: 'INICIO', v: exportData.fechaInicio },
            { l: 'FIN', v: exportData.fechaFin },
            { l: 'DURACIÓN', v: `${duracionDias} días` }
        ]),

        // RESULTADOS por prueba, con barras
        _pdfTablaResultados(_pdfFilasResultados({
            pasa: globalStats.pasa, pasaObs: globalStats.pasaObs, noPasa: globalStats.noPasa, noAplica: globalStats.noAplica || 0
        }), globalStats.totalTests, 'RESULTADOS POR PRUEBA'),

    ];

    const folders = projectData.groups || [];
    // El titulo de la seccion es la primera fila de encabezado de la tabla: no puede quedar solo al pie de una hoja,
    // y si la tabla corta entre filas el encabezado se repite.
    const medidas = PDF_TEMA.tabla(5);
    const filasSec = [
        [PDF_TEMA.td('CONFORMIDAD POR SECCIÓN', { colSpan: 5, bold: true, color: PDF_COLOR.blanco, fillColor: PDF_COLOR.primario }), {}, {}, {}, {}],
        [
            PDF_TEMA.th('SECCIÓN', { fillColor: PDF_COLOR.secundario }), PDF_TEMA.th('PRUEBAS', { alignment: 'right', fillColor: PDF_COLOR.secundario }),
            PDF_TEMA.th('CONFORMES', { alignment: 'right', fillColor: PDF_COLOR.secundario }), PDF_TEMA.th('%', { alignment: 'right', fillColor: PDF_COLOR.secundario }),
            PDF_TEMA.th('PROPORCIÓN', { fillColor: PDF_COLOR.secundario })
        ]
    ];
    folders.forEach(folder => {
        const folderTests = (projectData.tests || []).filter(t => t.groupId === folder.id);
        let fOk = 0, fObs = 0, fFail = 0;
        folderTests.forEach(t => {
            const r = (t.resultado || 'PASA').toUpperCase().trim();
            if (r === 'PASA' || r === 'OK') fOk++;
            else if (r === 'PASA CON OBSERVACIONES') { fOk++; fObs++; }
            else if (r === 'NO PASA' || r === 'NOK') fFail++;
        });
        const pct = folderTests.length > 0 ? (fOk / folderTests.length) * 100 : 0;
        const barColor = fFail > 0 ? PDF_COLOR.error : (fObs > 0 ? PDF_COLOR.aviso : PDF_COLOR.ok);
        filasSec.push([
            PDF_TEMA.td(folder.name || '', { bold: true }),
            PDF_TEMA.td(String(folderTests.length), { alignment: 'right' }),
            PDF_TEMA.td(String(fOk), { alignment: 'right' }),
            PDF_TEMA.td(Math.round(pct) + '%', { alignment: 'right' }),
            Object.assign(PDF_TEMA.barraProporcion(pct, barColor, 200), { margin: [0, 2, 0, 0] })
        ]);
    });
    page1.push({
        table: { headerRows: 2, widths: ['*', 60, 70, 50, 230], body: filasSec, dontBreakRows: true },
        layout: PDF_TEMA.layout(medidas.layout),
        margin: [0, 0, 0, 6]
    });

    // HOJA 2 - Metodologia + Alcance + Proximos pasos + Equipo
    const page2 = [
        ..._pdfTituloHoja('DETALLE METODOLÓGICO Y EQUIPO'),
        PDF_TEMA.h2('METODOLOGÍA APLICADA', { margenSuperior: 0 }),
        _pdfFilasPlano([
            ['Marco reg.', exportData.marcoRegulatorio || 'No especificado'],
            ['Estándar', 'GAMP 5 2da Ed. (2022)'],
            ['Enfoque', 'Basado en riesgo'],
            ['Cat. GAMP', `Cat. ${exportData.gampCategory} - ${exportData.criticidad}`]
        ], 80),
        PDF_TEMA.h2('ALCANCE DEL SISTEMA', { margenSuperior: 0 }),
        {
            table: { widths: ['*'], body: [[{ text: exportData.alcance || 'Sin alcance definido', fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.texto, alignment: 'justify', lineHeight: PDF_TEMA.parrafo.lineHeight, fillColor: PDF_COLOR.fondoSuave, margin: [4, 4, 4, 4] }]] },
            layout: PDF_TEMA.layout('sinBorde'),
            margin: [0, 0, 0, 10]
        }
    ];

    // PROXIMOS PASOS
    if (exportData.proximosPasos) {
        page2.push(
            PDF_TEMA.h2('PRÓXIMOS PASOS', { margenSuperior: 0 }),
            { text: exportData.proximosPasos, fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.texto, alignment: 'justify', lineHeight: PDF_TEMA.parrafo.lineHeight, margin: [0, 0, 0, 10] }
        );
    }

    // EQUIPO DE VALIDACION
    page2.push(
        PDF_TEMA.h2('EQUIPO DE VALIDACIÓN', { margenSuperior: 0 }),
        _pdfCajaDatos([
            ['EJECUTOR', exportData.ejecutor || 'No asignado'],
            ['REVISOR', exportData.revisor || 'No asignado'],
            ['APROBADOR', exportData.aprobador || 'No asignado']
        ])
    );

    return [...page1, ...page2];
}

/**
 * Construir índice jerárquico del proyecto (carpetas → tests)
 */
function buildProjectIndexPage(sessionData, globalStats) {
    const content = [
        ..._pdfTituloHoja('ÍNDICE DE CONTENIDO'),
        PDF_TEMA.h2('CARPETAS Y PRUEBAS', { margenSuperior: 0 })
    ];

    const pluralEv = (n) => `${n} evidencia${n !== 1 ? 's' : ''}`;
    const agregarPruebas = (tests, numeroCarpeta) => {
        tests.forEach((test, testIdx) => {
            const validEvidences = test.evidences.filter(e => !e.isEmpty);
            content.push({
                text: `${numeroCarpeta}.${testIdx + 1} ${test.name}`,
                fontSize: PDF_TAM.sub,
                color: PDF_COLOR.texto,
                margin: [24, 2, 0, 1]
            });
            content.push({
                text: `${pluralEv(validEvidences.length)} | ${test.finalized ? 'Finalizada' : 'En progreso'} | ${test.resultado || 'PASA'}`,
                fontSize: PDF_TAM.tabla,
                color: PDF_COLOR.textoTenue,
                italics: true,
                margin: [40, 0, 0, 3]
            });
        });
    };

    // Agrupar tests por carpeta
    const folders = sessionData.groups || [];

    folders.forEach((folder, folderIdx) => {
        const testsInFolder = (sessionData.tests || []).filter(t => t.groupId === folder.id);
        const totalEvidences = testsInFolder.reduce((sum, t) =>
            sum + t.evidences.filter(e => !e.isEmpty).length, 0);

        // NOMBRE DE CARPETA
        content.push({
            text: `${folderIdx + 1}. ${folder.name.toUpperCase()}`,
            fontSize: PDF_TAM.h1,
            color: PDF_COLOR.primario,
            margin: [0, folderIdx > 0 ? 10 : 0, 0, 2]
        });
        content.push({
            text: `${testsInFolder.length} prueba${testsInFolder.length !== 1 ? 's' : ''} | ${pluralEv(totalEvidences)}`,
            fontSize: PDF_TAM.tabla,
            color: PDF_COLOR.textoTenue,
            italics: true,
            margin: [14, 0, 0, 4]
        });

        // TESTS DE LA CARPETA
        agregarPruebas(testsInFolder, folderIdx + 1);
    });

    // Tests sin carpeta (si existen)
    const testsWithoutFolder = (sessionData.tests || []).filter(t => !t.groupId);
    if (testsWithoutFolder.length > 0) {
        content.push({
            text: `${folders.length + 1}. PRUEBAS SIN CARPETA`,
            fontSize: PDF_TAM.h1,
            color: PDF_COLOR.primario,
            margin: [0, 10, 0, 4]
        });
        agregarPruebas(testsWithoutFolder, folders.length + 1);
    }

    return content;
}

/**
 * Construir página separadora de carpeta: numero de seccion, numeros clave e índice de las pruebas de la carpeta
 */
function buildFolderSeparatorPage(folder, folderStats, folderNumber, testsInFolder) {
    const testsCount = folderStats.totalTests || 0;
    const evidencesCount = folderStats.totalEvidences || 0;
    const estado = folderStats.finalized ? 'FINALIZADA' : 'EN PROGRESO';
    const estadoColor = folderStats.finalized ? PDF_COLOR.ok : PDF_COLOR.aviso;

    const content = [
        ..._pdfTituloHoja(`SECCIÓN ${folderNumber}: ${_pdfRecortar(folder.name, 65).toUpperCase()}`),
        PDF_TEMA.indicadores([
            { l: `PRUEBA${testsCount !== 1 ? 'S' : ''}`, v: testsCount },
            { l: `EVIDENCIA${evidencesCount !== 1 ? 'S' : ''}`, v: evidencesCount },
            { l: 'ESTADO', v: estado, color: estadoColor }
        ])
    ];

    // INDICE DE PRUEBAS
    if (testsInFolder && testsInFolder.length > 0) {
        content.push(PDF_TEMA.h2('ÍNDICE DE PRUEBAS', { margenSuperior: 0 }));
        const filas = testsInFolder.map((test, idx) => {
            const resultado = test.resultado || 'PASA';
            return [
                PDF_TEMA.td((idx + 1).toString(), { alignment: 'center' }),
                PDF_TEMA.td(_pdfRecortar(test.name, 55)),
                PDF_TEMA.td(test.evidences.filter(e => !e.isEmpty).length.toString(), { alignment: 'center' }),
                PDF_TEMA.td(test.finalized ? 'Finalizada' : 'En progreso', { alignment: 'center', color: test.finalized ? PDF_COLOR.ok : PDF_COLOR.aviso }),
                PDF_TEMA.td(resultado, { alignment: 'center', bold: true, color: _pdfColorResultado(resultado) })
            ];
        });
        content.push(_pdfTabla([
            { t: '#', w: 30, alineacion: 'center' }, { t: 'PRUEBA', w: '*' }, { t: 'EVIDENCIAS', w: 70, alineacion: 'center' },
            { t: 'ESTADO', w: 90, alineacion: 'center' }, { t: 'RESULTADO', w: 130, alineacion: 'center' }
        ], filas, { margen: [0, 0, 0, 0] }));
    }

    return content;
}

/**
 * Construir separador de prueba del informe de proyecto
 */
function buildTestSeparatorMini(test, testNumber, totalTests, contextInfo) {
    return _pdfSeparadorPrueba(test, testNumber, totalTests, contextInfo, false);
}

// Conclusion de una carpeta dentro del informe de proyecto
function buildProjectFolderConclusion(folder, contextInfo) {
    const r = folder.resultado || 'Sin resultado';
    return [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo, folder.name), `CONCLUSIÓN DE CARPETA: ${folder.name}`),
        _pdfCajaTexto(folder.conclusion),
        PDF_TEMA.h2('RESULTADO DE LA CARPETA', { margenSuperior: 0 }),
        { text: r, bold: true, fontSize: PDF_TAM.sub, color: _pdfColorResultado(folder.resultado) }
    ];
}

/**
 * Construir tabla de trazabilidad completa del proyecto
 * Carpeta → Prueba → Evidencias (jerarquía completa)
 */
function buildProjectTraceabilityTable(sessionData) {
    const content = [
        ..._pdfTituloHoja('TRAZABILIDAD COMPLETA DEL PROYECTO'),
        {
            text: 'Registro completo de todas las evidencias ejecutadas durante la validación',
            fontSize: PDF_TAM.tabla,
            color: PDF_COLOR.textoTenue,
            italics: true,
            margin: [0, 0, 0, 8]
        }
    ];

    const pluralEv = (n) => `${n} evidencia${n !== 1 ? 's' : ''} registrada${n !== 1 ? 's' : ''}`;
    const agregarPrueba = (test) => {
        const validEvidences = test.evidences.filter(e => !e.isEmpty);
        if (validEvidences.length === 0) return; // Skip tests sin evidencias
        content.push(_pdfTablaEvidencias(
            [{ titulo: `Prueba: ${test.name} (${pluralEv(validEvidences.length)})`, evidencias: validEvidences }],
            sessionData.executor || 'No especificado',
            { usarTitulo: true, ejecutorDe: () => test.executor, margen: [0, 0, 0, 8] }
        ));
    };

    const folders = sessionData.groups || [];
    folders.forEach((folder, folderIdx) => {
        const testsInFolder = (sessionData.tests || []).filter(t => t.groupId === folder.id);
        if (testsInFolder.length === 0) return; // Skip carpetas vacías
        content.push(PDF_TEMA.h2(`SECCIÓN ${folderIdx + 1}: ${folder.name.toUpperCase()}`, { margenSuperior: folderIdx > 0 ? 10 : 2 }));
        testsInFolder.forEach(agregarPrueba);
    });

    // Tests sin carpeta (si existen)
    const testsWithoutFolder = (sessionData.tests || []).filter(t => !t.groupId);
    if (testsWithoutFolder.length > 0) {
        content.push(PDF_TEMA.h2('PRUEBAS SIN CARPETA', { margenSuperior: 10 }));
        testsWithoutFolder.forEach(agregarPrueba);
    }

    return content;
}

/**
 * Pagina de documentacion asociada no ejecutable
 * Lista los documentos adjuntados al proyecto como referencia
 */
function buildAssociatedDocsPage(docs) {
    const formatSize = (bytes) => {
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    };
    const totalSize = docs.reduce((s, d) => s + (d.size || 0), 0);

    const content = [
        ..._pdfTituloHoja('DOCUMENTACIÓN ASOCIADA'),
        {
            text: 'Registro de documentación no ejecutable. Los siguientes documentos fueron adjuntados como referencia y soporte documental del proceso de validación. Estos documentos no contienen casos de prueba ejecutables y se encuentran disponibles en el paquete de exportación RAW DATA bajo la carpeta Documentacion_Asociada/.',
            fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.texto, alignment: 'justify', lineHeight: PDF_TEMA.parrafo.lineHeight, margin: [0, 0, 0, 8]
        },
        _pdfNumerosClave([
            { l: 'DOCUMENTOS', v: docs.length },
            { l: 'TAMAÑO TOTAL', v: formatSize(totalSize) },
            { l: 'CATEGORÍAS', v: new Set(docs.map(d => d.category || 'General')).size }
        ])
    ];

    // Agrupar por categoría
    const byCategory = {};
    docs.forEach(doc => {
        const cat = doc.category || 'Documento General';
        if (!byCategory[cat]) byCategory[cat] = [];
        byCategory[cat].push(doc);
    });

    // Una tabla por categoría para mejor trazabilidad
    const categories = Object.keys(byCategory).sort();
    let globalIdx = 0;
    const N = 6;

    categories.forEach(cat => {
        const filas = [_pdfFilaSeparador(N, cat.toUpperCase())];
        byCategory[cat].forEach(doc => {
            globalIdx++;
            const ext = doc.name.split('.').pop().toUpperCase();
            const safeCat = (cat).replace(/[^a-zA-Z0-9_\- ]/g, '_');
            const zipPath = `Documentacion_Asociada/${safeCat}/`;
            filas.push([
                _pdfCelda(N, `DOC-${String(globalIdx).padStart(3, '0')}`, { alignment: 'center', color: PDF_COLOR.primario, bold: true }),
                _pdfCelda(N, doc.name, { bold: true }),
                _pdfCelda(N, ext, { alignment: 'center' }),
                _pdfCelda(N, formatSize(doc.size), { alignment: 'center' }),
                _pdfCelda(N, new Date(doc.addedDate).toLocaleDateString('es-AR'), { alignment: 'center' }),
                _pdfCelda(N, zipPath, { alignment: 'center', color: PDF_COLOR.textoTenue })
            ]);
        });
        content.push(_pdfTabla([
            { t: 'REF', w: 44, alineacion: 'center' }, { t: 'NOMBRE DEL DOCUMENTO', w: '*' }, { t: 'FORMATO', w: 46, alineacion: 'center' },
            { t: 'TAMAÑO', w: 52, alineacion: 'center' }, { t: 'ADJUNTADO', w: 62, alineacion: 'center' }, { t: 'UBICACIÓN EN PAQUETE', w: 190, alineacion: 'center' }
        ], filas, { margen: [0, 0, 0, 8] }));
    });

    // Nota de trazabilidad
    content.push({
        table: { widths: ['*'], body: [[{
            stack: [
                { text: 'NOTA DE TRAZABILIDAD', fontSize: PDF_TAM.tabla, bold: true, color: PDF_COLOR.primario, margin: [0, 0, 0, 3] },
                { text: `Total: ${docs.length} documento${docs.length !== 1 ? 's' : ''} registrado${docs.length !== 1 ? 's' : ''} (${formatSize(totalSize)})`, fontSize: PDF_TAM.tabla, color: PDF_COLOR.texto },
                { text: `Categorías documentadas: ${categories.join(' | ')}`, fontSize: PDF_TAM.mini, color: PDF_COLOR.textoTenue, margin: [0, 3, 0, 3] },
                { text: 'Los archivos originales se encuentran disponibles en el paquete de exportación ZIP bajo la carpeta Documentacion_Asociada/, organizados por categoría. Cada documento conserva su formato original.', fontSize: PDF_TAM.mini, color: PDF_COLOR.textoTenue, italics: true, lineHeight: PDF_TEMA.parrafo.lineHeight }
            ]
        }]] },
        layout: PDF_TEMA.layout('cajaLiviana'),
        margin: [0, 6, 0, 0]
    });

    return content;
}

function buildProjectConclusionPage(projectData) {
    const resultado = projectData.resultado || 'PASA';

    return [
        ..._pdfTituloHoja('CONCLUSIÓN FINAL DEL PROYECTO'),

        // Resultado final: banda llena del color del resultado
        {
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: 'RESULTADO FINAL', fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.blanco, alignment: 'center', margin: [0, 0, 0, 4] },
                        { text: resultado, fontSize: PDF_TAM.kpi, bold: true, color: PDF_COLOR.blanco, alignment: 'center' }
                    ],
                    fillColor: _pdfColorResultado(resultado),
                    border: [false, false, false, false]
                }]]
            },
            layout: PDF_TEMA.layout('banda'),
            margin: [0, 0, 0, 12]
        },

        // Caja de conclusion
        PDF_TEMA.h2('DICTAMEN', { margenSuperior: 0 }),
        _pdfCajaTexto(projectData.conclusion),

        // Fecha de finalización
        {
            text: `Fecha de cierre: ${new Date(projectData.finalizedDate).toLocaleDateString('es-AR', { day: '2-digit', month: 'long', year: 'numeric' })}`,
            fontSize: PDF_TAM.tabla,
            color: PDF_COLOR.textoTenue,
            alignment: 'right',
            margin: [0, 5, 0, 0]
        }
    ];
}

/* Construir página de firmas e información del documento */

function buildProjectSignaturesPage(exportData) {
    const fecha = new Date();
    const fechaEmision = fecha.toLocaleDateString('es-AR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric'
    });

    // Determinar qué firmantes están presentes
    const tieneEjecutor = exportData.ejecutor && exportData.ejecutor.trim() !== '';
    const tieneRevisor = exportData.revisor && exportData.revisor.trim() !== '';
    const tieneAprobador = exportData.aprobador && exportData.aprobador.trim() !== '';

    // Construir tabla dinámica
    let tableWidths = [];
    let headerRow = [];
    let nombresRow = [];
    let firmasRow = [];
    let fechasRow = [];

    // Mapeo rol-label (variantes) → clave canónica del doc
    const _roleKey = label => {
        if (!label) return null;
        const l = label.toLowerCase();
        if (l.includes('ejecut') || l.includes('author') || l.includes('emit')) return 'ejecutor';
        if (l.includes('revis') || l.includes('review')) return 'revisor';
        if (l.includes('aprob') || l.includes('approv')) return 'aprobador';
        return null;
    };

    // Construir índice {ejecutor|revisor|aprobador → signer} desde _sealedSigners
    const _sealedByRole = {};
    if (Array.isArray(exportData._sealedSigners)) {
        exportData._sealedSigners.forEach(s => {
            const key = _roleKey(s.role_label);
            if (key) _sealedByRole[key] = s;
        });
    }

    // Helper: construir celda de firma (sellada con timestamp si existe, o celda vacía)
    function buildSignatureCell(role, nombre) {
        const sealed = _sealedByRole[role];
        if (sealed) {
            const fmtTs = ts => ts ? new Date(ts * 1000).toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—';
            return {
                stack: [
                    { text: '✓ Firmado electrónicamente', fontSize: PDF_TAM.tabla, color: PDF_COLOR.ok, bold: true, alignment: 'center', margin: [0, 14, 0, 2] },
                    { text: fmtTs(sealed.signed_at), fontSize: PDF_TAM.tabla, color: PDF_COLOR.textoTenue, alignment: 'center' },
                    { text: sealed.audit_hash ? `ID: ${sealed.audit_hash.slice(0, 14)}…` : '', fontSize: PDF_TAM.mini, color: PDF_COLOR.textoTenue, alignment: 'center', italics: true, margin: [0, 2, 0, 4] },
                ],
                margin: [10, 5, 10, 5]
            };
        }
        return { text: '', alignment: 'center', margin: [10, 30, 10, 5] };
    }

    const _buildFechaCell = (role, fallback) => {
        const s = _sealedByRole[role];
        if (s?.signed_at) return { text: '', alignment: 'center', margin: [10, 5, 10, 15] }; // fecha ya en buildSignatureCell
        return { text: fallback, fontSize: PDF_TAM.cuerpo, alignment: 'center', margin: [10, 5, 10, 15] };
    };

    const _celdaNombre = (texto) => ({ text: texto, fontSize: PDF_TAM.sub, alignment: 'center', margin: [10, 15, 10, 5] });
    const _celdaRol = (texto) => PDF_TEMA.th(texto, { alignment: 'center', fontSize: PDF_TAM.cuerpo, margin: [10, 5, 10, 5] });

    if (tieneEjecutor) {
        tableWidths.push('*');
        headerRow.push(_celdaRol('EJECUTOR'));
        nombresRow.push(_celdaNombre(exportData.ejecutor));
        firmasRow.push(buildSignatureCell('ejecutor', exportData.ejecutor));
        fechasRow.push(_buildFechaCell('ejecutor', `Fecha: ${fechaEmision}`));
    }

    if (tieneRevisor) {
        tableWidths.push('*');
        headerRow.push(_celdaRol('REVISOR'));
        nombresRow.push(_celdaNombre(exportData.revisor));
        firmasRow.push(buildSignatureCell('revisor', exportData.revisor));
        fechasRow.push(_buildFechaCell('revisor', 'Fecha: _____________'));
    }

    if (tieneAprobador) {
        tableWidths.push('*');
        headerRow.push(_celdaRol('APROBADOR'));
        nombresRow.push(_celdaNombre(exportData.aprobador));
        firmasRow.push(buildSignatureCell('aprobador', exportData.aprobador));
        fechasRow.push(_buildFechaCell('aprobador', 'Fecha: _____________'));
    }

    // Si no hay ningún firmante, usar solo ejecutor vacío
    if (tableWidths.length === 0) {
        tableWidths = ['*'];
        headerRow = [_celdaRol('EJECUTOR')];
        nombresRow = [_celdaNombre('')];
        firmasRow = [buildSignatureCell('ejecutor', '')];
        fechasRow = [{ text: `Fecha: ${fechaEmision}`, fontSize: PDF_TAM.cuerpo, alignment: 'center', margin: [10, 5, 10, 15] }];
    }

    return [
        ..._pdfTituloHoja('APROBACIÓN Y TRAZABILIDAD'),

        // TABLA DE FIRMAS DINÁMICA
        {
            table: {
                widths: tableWidths,
                body: [
                    headerRow,
                    nombresRow,
                    firmasRow,
                    fechasRow
                ]
            },
            layout: PDF_TEMA.layout('estandar'),
            margin: [0, 0, 0, 18]
        },

        // INFORMACION DEL DOCUMENTO
        PDF_TEMA.h2('INFORMACIÓN DEL DOCUMENTO', { margenSuperior: 0 }),
        {
            table: {
                widths: [110, '*', 110, '*'],
                body: [
                    [
                        _pdfRotuloFicha('Fecha de emisión:'),
                        PDF_TEMA.td(fechaEmision),
                        _pdfRotuloFicha('Hora de emisión:'),
                        PDF_TEMA.td(fecha.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }))
                    ],
                    [
                        _pdfRotuloFicha('Código del documento:'),
                        PDF_TEMA.td(exportData.documentCode || 'PRJ-001'),
                        _pdfRotuloFicha('Versión:'),
                        PDF_TEMA.td(_pdfVersion(exportData.version) || 'v1.0')
                    ],
                    [
                        _pdfRotuloFicha('Clasificación:'),
                        PDF_TEMA.td('Confidencial - GxP', { bold: true }),
                        _pdfRotuloFicha('Generado por:'),
                        PDF_TEMA.td((function () {
                            if (typeof ConfigStore !== 'undefined') {
                                var _cfg = ConfigStore.load();
                                if (_cfg.organizacion && _cfg.organizacion.nombre) {
                                    return _cfg.organizacion.nombre + ' — Validation Suite ' + (typeof APP_VERSION !== 'undefined' ? APP_VERSION : '');
                                }
                            }
                            return 'Validation Suite ' + (typeof APP_VERSION !== 'undefined' ? APP_VERSION : 'v3.0');
                        })())
                    ]
                ]
            },
            layout: PDF_TEMA.layout('media'),
            margin: [0, 0, 0, 0]
        }
    ];
}

function _pdfRotuloFicha(texto) {
    return PDF_TEMA.td(texto, { bold: true, color: PDF_COLOR.primario, fillColor: PDF_COLOR.fondoSuave });
}

/**
 * Exportar proyecto completo con portada y resumen ejecutivo
 */
let _exportProjectPendiente = null; // modal de proyecto abierto y sin confirmar

async function exportProject() {
    try {
    //         console.log('=== EXPORTAR PROYECTO COMPLETO ===');

        // Un PDF por protocolo (uno de IQ, otro de OQ): se elige cuál. La portada, el resumen y el cuerpo salen de ESE protocolo.
        const _pidSel = (typeof window.elegirProtocolo === 'function') ? await window.elegirProtocolo('¿De qué protocolo es el PDF?') : null;
        if (typeof window.elegirProtocolo === 'function' && !_pidSel) return null; // canceló la elección
        if (_pidSel && typeof window.setProtocoloActivo === 'function') window.setProtocoloActivo(_pidSel);

        // Si quedó un modal anterior sin confirmar (el usuario lo cerró), se descarta: si no, su escucha seguía viva
        // y al confirmar el modal nuevo se exportaba dos veces, y a los 5 minutos saltaba un error de "Timeout".
        if (_exportProjectPendiente) _exportProjectPendiente.cancelar();

        // Abrir modal y esperar datos
        showModal('modalExportProject');

        // Configurar listener del boton
        const btnConfirm = document.getElementById('btnConfirmExportProject');
        if (!btnConfirm) {
            throw new Error('Boton de confirmacion no encontrado');
        }

        // Crear promesa que se resuelve cuando el usuario confirma
        const userConfirmed = new Promise((resolve) => {
            let temporizador = null;
            const soltar = () => {
                clearTimeout(temporizador);
                btnConfirm.removeEventListener('click', confirmHandler);
                if (_exportProjectPendiente && _exportProjectPendiente.soltar === soltar) _exportProjectPendiente = null;
            };
            const confirmHandler = async () => {
                const exportData = validateAndGetProjectExportData();
                if (!exportData) {
                    return; // Validacion fallo, no cerrar modal
                }

                // Limpiar listener
                soltar();
                closeModal('modalExportProject');
                resolve(exportData);
            };

            btnConfirm.addEventListener('click', confirmHandler);
            // Cancelar = soltar la escucha y resolver sin datos (no es un error)
            _exportProjectPendiente = { soltar, cancelar: () => { soltar(); resolve(null); } };

            // Si nadie confirma en 5 minutos se da por cancelado, sin avisos
            temporizador = setTimeout(() => { soltar(); resolve(null); }, 300000);
        });

        const exportData = await userConfirmed;
        if (!exportData) return null; // cancelado por el usuario: no se exporta ni se registra
    //         console.log('Datos de exportacion:', exportData);

        // Cargar sesion
        const sessionData = await loadSessionForPDF(_pidSel);
        if (!sessionData) {
            throw new Error('No hay datos de sesion');
        }

        // Solo el protocolo elegido: carpetas, pruebas y protocolo (antes entraban todos y el contexto salía del primero).
        if (_pidSel) {
            const _gids = new Set((sessionData.groups || []).filter(g => g.protocolId === _pidSel).map(g => g.id));
            sessionData.groups = (sessionData.groups || []).filter(g => _gids.has(g.id));
            sessionData.tests = (sessionData.tests || []).filter(t => _gids.has(t.groupId));
            sessionData.protocols = (sessionData.protocols || []).filter(p => p.id === _pidSel);
        }

        // Calcular stats globales a NIVEL DE PRUEBA (resultado del cierre)
        const allTests = sessionData.tests || [];
        let testsPasa = 0, testsNoPasa = 0, testsPasaObs = 0, testsNoAplica = 0;
        let statsTotalEv = 0;
        allTests.forEach(t => {
            statsTotalEv += t.evidences.filter(e => !e.isEmpty).length;
            // Resultado a nivel de PRUEBA (lo que el usuario cerró)
            const r = (t.resultado || 'PASA').toUpperCase().trim();
            if (r === 'PASA' || r === 'OK') testsPasa++;
            else if (r === 'NO PASA' || r === 'NOK') testsNoPasa++;
            else if (r === 'PASA CON OBSERVACIONES') testsPasaObs++;
            else if (r === 'NO APLICA') testsNoAplica++;
            else testsPasa++;
        });
        const globalStats = {
            totalGroups: sessionData.groups?.length || 0,
            totalTests: allTests.length,
            totalEvidences: statsTotalEv,
            // Stats a nivel de PRUEBA
            pasa: testsPasa,
            noPasa: testsNoPasa,
            pasaObs: testsPasaObs,
            noAplica: testsNoAplica
        };

        // 4. CARPETAS CON SUS TESTS Y EVIDENCIAS
        const folders = sessionData.groups || [];

        // Generar hash SHA-256 del proyecto completo
        // Hash removido - no aporta valor defendible en auditoría

        await _pdfAsegurarLogo();

        // CONTENIDO DEL PDF: cada hoja abre con su propio salto; _pdfLimpiarSaltos junta los que quedan pegados
        const content = [];

        // 1. PORTADA
        content.push(...buildProjectCoverPage(sessionData, globalStats, exportData));

        // 2. RESUMEN EJECUTIVO
        content.push(...buildProjectExecutiveSummary(sessionData, exportData, globalStats));

        // 3. ÍNDICE JERÁRQUICO
        content.push(...buildProjectIndexPage(sessionData, globalStats));

        // 4. PROCESAR CARPETAS
        for (let folderIdx = 0; folderIdx < folders.length; folderIdx++) {
            const folder = folders[folderIdx];
            const testsInFolder = (sessionData.tests || []).filter(t => t.groupId === folder.id);

            if (testsInFolder.length === 0) continue; // Skip carpetas vacías

            // Calcular stats de carpeta
            const folderStats = {
                totalTests: testsInFolder.length,
                totalEvidences: testsInFolder.reduce((sum, t) =>
                    sum + t.evidences.filter(e => !e.isEmpty).length, 0),
                finalized: testsInFolder.every(t => t.finalized)
            };

            // 4.1 SEPARADOR DE CARPETA (con índice de tests)
            content.push(...buildFolderSeparatorPage(folder, folderStats, folderIdx + 1, testsInFolder));

            // CONTEXTO DE CARPETA (para usar en todas las secciones)
            const protocol = sessionData.protocols?.find(p => p.id === folder.protocolId);
            const protocolName = protocol ? `${protocol.code} - ${protocol.name}` : exportData.version || 'v1.0';

            const folderContextInfo = {
                projectName: sessionData.systemInfo?.nombreSistema || 'Sin nombre',
                protocol: protocolName,
                folderName: folder.name,
                executorGlobal: exportData.ejecutor
            };

            // 4.2 TESTS DE LA CARPETA
            for (let testIdx = 0; testIdx < testsInFolder.length; testIdx++) {
                const test = testsInFolder[testIdx];
                const validEvidences = test.evidences.filter(e => !e.isEmpty);

                if (validEvidences.length === 0) continue; // Skip tests sin evidencias

                // Cargar imágenes de evidencias
                for (const evidence of validEvidences) {
                    evidence.image = await loadEvidenceImage(test, evidence);
                }

                // Contexto específico del test
                const contextInfo = {
                    ...folderContextInfo,
                    testCode: test.name,
                    section: folder.name
                };

                // 4.2.1 MINI-SEPARADOR DE TEST
                content.push(...buildTestSeparatorMini(test, testIdx + 1, testsInFolder.length, contextInfo));

                // 4.2.2 EVIDENCIAS DEL TEST (máximo 2 hojas cada una)
                for (let evidIdx = 0; evidIdx < validEvidences.length; evidIdx++) {
                    const evidence = validEvidences[evidIdx];
                    const globalStepId = `evidence_${test.id}_${evidence.step}`;

                    content.push(...buildEvidencePage_Image(evidence, contextInfo, 0, 0, globalStepId));
                    content.push(...buildEvidencePage_Metadata(evidence, contextInfo, 0, 0));
                }

                // 4.2.3 CONCLUSIÓN DEL TEST (si está finalizado)
                if (test.finalized && test.conclusion) {
                    content.push(...buildTestConclusionPage(test, contextInfo, false, true));
                }
            }

            // 4.3 TABLA RESUMEN DE CARPETA
            content.push(...buildFolderEvidencesSummaryTable(testsInFolder, folderContextInfo, folder.id));

            // 4.4 CONCLUSIÓN DE CARPETA (si está finalizada)
            if (folder.finalized && folder.conclusion) {
                content.push(...buildProjectFolderConclusion(folder, folderContextInfo));
            }
        }

        // 5. TABLA DE TRAZABILIDAD COMPLETA
        content.push(...buildProjectTraceabilityTable(sessionData));

        // 5.3 DOCUMENTACION ASOCIADA (si hay documentos)
        let associatedDocs = [];
        try { associatedDocs = typeof getAssociatedDocs === 'function' ? await getAssociatedDocs() : []; } catch (e) {}
        if (associatedDocs.length > 0) {
            content.push(...buildAssociatedDocsPage(associatedDocs));
        }

        // 5.5 CONCLUSIÓN DEL PROYECTO (si está finalizado)
        if (sessionData.projectData?.finalized && sessionData.projectData?.conclusion) {
            content.push(...buildProjectConclusionPage(sessionData.projectData));
        }

        // 6. PÁGINA DE FIRMAS
        content.push(...buildProjectSignaturesPage(exportData));

        // Configuracion PDF
        const docDefinition = _pdfDocDefinition(_pdfLimpiarSaltos(content), {
            titulo: `Informe de evidencias del proyecto - ${sessionData.systemInfo?.nombreSistema || 'Proyecto'}`,
            codigo: exportData.documentCode || sessionData.systemInfo?.nombreSistema || 'Sistema',
            version: exportData.version,
            conPortada: true
        });

        const projectName = sessionData.systemInfo?.nombreSistema || 'Proyecto';
        const docCode = exportData.documentCode || projectName;
        const fileName = `${docCode.replace(/[^a-zA-Z0-9]/g, '_')}_PROYECTO_COMPLETO.pdf`;

        const watermark_proj = await showWatermarkPicker();
        if (watermark_proj) docDefinition.watermark = watermark_proj;
        pdfMake.createPdf(docDefinition).download(fileName);
        _pdfAvisarImagenesFaltantes(sessionData.tests);

        return true;

    } catch (error) {
    //         console.error('âŒ Error al exportar proyecto:', error);
        window.__ultimoFalloExportPDF = error.message;
        alert('Error al exportar proyecto: ' + error.message);
        return false;
    }
}
