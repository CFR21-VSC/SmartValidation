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

// Lee el estado VIVO de la pantalla (estadoVivoDelProyecto, igual a lo que se guardaria), no la copia de disco: esa puede estar
// vieja (navegador sin lugar) o tener un guardado pendiente. Solo si la funcion no esta disponible cae a la copia de disco.
// Devuelve una copia profunda: el cargador de imagenes de abajo la modifica y no debe tocar los datos de la pantalla.
async function _pdfEstadoParaDocumento() {
    if (typeof vsVaciarGuardadoPendiente === 'function') await vsVaciarGuardadoPendiente();
    if (typeof estadoVivoDelProyecto === 'function') return JSON.parse(JSON.stringify(estadoVivoDelProyecto()));
    const jsonData = localStorage.getItem('vscTestsData_v3');
    return jsonData ? JSON.parse(jsonData) : null;
}

async function loadSessionForPDF(protocolId) {
    const parsed = await _pdfEstadoParaDocumento();
    if (!parsed) return null;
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
        packageDocs: Array.isArray(parsed.packageDocs) ? parsed.packageDocs : [],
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
            const r = db.transaction([IMAGES_STORE], 'readonly').objectStore(IMAGES_STORE).getKey(imageId);   // solo la clave: no trae el base64 entero
            r.onsuccess = () => res(r.result !== undefined);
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
    switch (_pdfResultadoNorm(resultado)) {
        case 'PASA': return PDF_COLOR.ok;
        case 'NO PASA': return PDF_COLOR.error;
        case 'PASA CON OBSERVACIONES': return PDF_COLOR.aviso;
        case 'NO APLICA': return PDF_COLOR.textoTenue;
        default: return PDF_COLOR.texto;
    }
}

// Resultado para mostrar: el canonico o «Sin resultado» (nunca se supone PASA).
function _pdfResultadoTexto(resultado) {
    return _pdfResultadoNorm(resultado) || 'Sin resultado';
}

function _pdfResultadoCelda(resultado, extra) {
    return PDF_TEMA.td(_pdfResultadoTexto(resultado), Object.assign({ color: _pdfColorResultado(resultado), bold: true, alignment: 'center' }, extra || {}));
}

function _pdfFechaHora(fecha) {
    const d = fecha ? new Date(fecha) : null;
    return d && !isNaN(d.getTime()) ? d.toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';
}

function _pdfVersion(v) {
    const s = String(v == null ? '' : v).trim();
    if (!s) return '';
    return /^v/i.test(s) ? s : 'v' + s;
}

// Marca blanca del proyecto (ningun logo; solo un nombre en texto): se lee del servidor al empezar cada exportacion (_pdfAsegurarLogo).
let _pdfMarcaBlanca = { activa: false, nombre: '' };

// El logo es el de la configuracion de la organizacion (igual que en los documentos); si todavia no se cargo, se pide.
// Tambien deja resuelta la marca blanca del proyecto activo.
async function _pdfAsegurarLogo() {
    _pdfMarcaBlanca = { activa: false, nombre: '' };
    try {
        const VS = window.ValidationSuite;
        if (!window.VS_LOGO_DATAURL && VS && typeof VS.tryAutoLoadLogo === 'function') await VS.tryAutoLoadLogo();
        const marca = VS && typeof VS.fetchPartnerBranding === 'function' ? await VS.fetchPartnerBranding() : null;
        if (marca && VS.templateBase) _pdfMarcaBlanca = VS.templateBase.marcaBlancaDe({ _partnerBranding: marca });
    } catch (e) { /* sin logo: el informe sale igual, con el espacio del logo vacio */ }
}

// Logo del encabezado y de la portada: la marca vectorial (o el logo propio de la organizacion); en marca blanca, ninguno.
function _pdfLogos() {
    if (_pdfMarcaBlanca.activa) return [];
    const VS = window.ValidationSuite;
    return [VS && VS.templateBase && VS.templateBase.logoPrincipal ? VS.templateBase.logoPrincipal() : (window.VS_LOGO_DATAURL || null)];
}

// Organizacion emisora: la configurada para el producto (la misma del logo); si no hay, DRP Assurance. En marca blanca, el nombre
// de la marca blanca (o nada si esta vacio).
function _pdfOrganizacion() {
    if (_pdfMarcaBlanca.activa) return _pdfMarcaBlanca.nombre;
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
                logos: _pdfLogos(),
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
        info: { title: o.titulo || 'Informe de evidencias', author: org, creator: _pdfMarcaBlanca.activa ? 'Validation Suite' : 'Alfa' }
    };
    if (conPortada) {
        def.background = PDF_TEMA.copyrightPortada(PDF_TEMA.textoCopyright(anio, org), PDF_CONFIG.pageMargins);
    }
    return def;
}

/**
 * Portada centrada del informe (logo, organizacion, subtitulo, titulo, banda azul con el sistema y tabla de datos).
 * `filas`: [[etiqueta, valor, extra?]] con valores vacios omitidos.
 */
function _pdfPortada(o) {
    return PDF_TEMA.portadaBloques({
        logos: _pdfLogos(),
        organizaciones: _pdfOrganizacion() ? [_pdfOrganizacion()] : [],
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
                _pdfCelda(N, _pdfFechaHora(evidence.captureTimestamp || evidence.timestamp) + (!evidence.captureTimestamp && evidence.timestamp ? ' (carga)' : ''), { alignment: 'center' })   // sin fecha de captura es la de carga: se aclara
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
    ].concat(st.sinResultado > 0 ? [{ etiqueta: 'SIN RESULTADO', n: st.sinResultado, color: PDF_COLOR.textoTenue }] : []);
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
        // `captureTimestamp` es la fecha de captura real; sin ella, `timestamp` es la de carga al sistema y se rotula como tal
        ejec.push({ l: evidence.captureTimestamp ? 'Fecha captura' : 'Fecha de carga', v: _pdfFechaHora(evidence.captureTimestamp || evidence.timestamp) });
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
        const exifData = _pdfDatosExif(evidence.exif);
        if (exifData.length > 0) ejec.push({ l: 'EXIF', v: exifData.join('\n') });
    }

    const resultado = [{
        l: 'Resultado',
        v: { text: _pdfResultadoTexto(evidence.resultado), color: _pdfColorResultado(evidence.resultado), bold: true },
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
            documentCode: `TEST-${protocol ? protocol.code : 'DOC'}-${_pdfCodigoCaso(test)}`,
            executorGlobal: sessionData.executor || 'No especificado'
        };

        // (sin hash del documento: el que se calculaba incluia la hora de generacion y no las imagenes, no era verificable)
        // Casos, huellas de las capturas y vinculo con las NCR (informe de pruebas ejecutadas)
        const huellas = await _pdfHuellasEvidencias([test]);
        const { casos, ncr } = _pdfArmarCasos([test], { idsEv: _pdfIdentificadoresEv(sessionData.tests, sessionData.groups), grupos: sessionData.groups, todas: sessionData.tests, huellas, packageDocs: sessionData.packageDocs, executorGlobal: contextInfo.executorGlobal });

        // Construir contenido del PDF
        const content = [];

        // 1. PORTADA
        content.push(...buildTestCoverPage(test, contextInfo));

        // 2. DICTAMEN Y TRAZABILIDAD
        content.push(..._pdfHojaDictamen(casos, ncr, huellas, _pdfMigasPrueba(contextInfo, test.name), 'DICTAMEN', await _pdfProtocolosDelInforme(sessionData, [test])));

        // 3. EL CASO: tabla de pasos y, a continuación, una hoja por captura
        content.push(..._pdfSeccionCaso(casos[0], contextInfo, { saltoAntes: true }));
        content.push(..._pdfHojasCaptura([{ caso: casos[0], contextInfo }]));

        // 4. CONCLUSIÓN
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




function buildConclusionAndHashPage(conclusion, documentHash, contextInfo) {
    return [
        ..._pdfAperturaHoja(_pdfMigasPrueba(contextInfo), 'CONCLUSIÓN'),
        _pdfCajaTexto(conclusion || 'Sin conclusión')
    ];
}

// ============================================================================
// INFORME DE PRUEBAS EJECUTADAS (variante C)
// Pagina de dictamen con la matriz de trazabilidad al principio; despues, por caso, un bloque (encabezado, linea de
// contexto y una fila por paso con su miniatura y ficha de evidencia) y una hoja por captura con su tabla de contexto.
// Lo comparten el informe de prueba, el de carpeta y el de proyecto. Una prueba del gestor es un "caso"; cada evidencia, un paso.
// ============================================================================

// Los cuatro resultados posibles del dictamen. El sistema lo PROPONE: hoy no existe un paso donde el administrador lo confirme.
const PDF_DICTAMENES = {
    NO_CUMPLE: 'No cumple',
    CUMPLE_LIMITACIONES: 'Cumple con limitaciones aceptadas',
    CUMPLE_OBSERVACIONES: 'Cumple con observaciones',
    CUMPLE: 'Cumple'
};

// Resultado de una prueba o de un paso, en su forma canonica ('' si no se reconoce). UNA sola normalizacion para el dictamen, los
// totales y los pasos. Solo equivalencias inequivocas (las que la pantalla escribio alguna vez o las de otros formatos del
// mismo dato: PASS/FAIL/OK/NOK, «Falla», «No cumple», «Pasó», «Pasa con obs.», N/A); lo dudoso queda sin resultado.
function _pdfResultadoNorm(r) {
    const s = String(r == null ? '' : r).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase().replace(/\s+/g, ' ').trim().replace(/\.$/, '').trim();
    if (s === 'PASA' || s === 'PASO' || s === 'OK' || s === 'PASS') return 'PASA';
    if (s === 'NO PASA' || s === 'NO PASO' || s === 'NOK' || s === 'FAIL' || s === 'FALLA' || s === 'FALLO' || s === 'NO CUMPLE') return 'NO PASA';
    if (s === 'PASA CON OBSERVACIONES' || s === 'PASA CON OBSERVACION' || s === 'PASA CON OBS' || s === 'OBS' || s === 'PASS_OBS') return 'PASA CON OBSERVACIONES';
    if (s === 'NO APLICA' || s === 'NA' || s === 'N/A') return 'NO APLICA';
    return '';
}

// Un "no pasa" queda justificado solo si tiene al menos una NCR vinculada, todas las vinculadas estan cerradas y alguna
// declara la limitacion como aceptada.
function _pdfCasoJustificado(caso) {
    const n = Array.isArray(caso.ncrs) ? caso.ncrs : [];
    return n.length > 0 && n.every(x => x.cerrada === true) && n.some(x => x.justificada === true);
}

/**
 * Funcion pura del dictamen. `casos`: [{ id, resultado, observaciones (cantidad), ncrs: [{ id, cerrada, justificada }] }].
 *   - "No cumple": algun caso no pasa y no esta justificado, o algun caso no tiene resultado.
 *   - "Cumple con limitaciones aceptadas": todos los "no pasa" estan justificados por una NCR cerrada.
 *   - "Cumple con observaciones": todos pasan y hay observaciones (un caso "pasa con observaciones" o pasos con observacion).
 *   - "Cumple": ninguna de las anteriores.
 * Los casos "no aplica" no cuentan. Sin casos aplicables no hay dictamen (clave null).
 */
function _pdfCalcularDictamen(casos) {
    const lista = Array.isArray(casos) ? casos : [];
    const r = {
        clave: null, etiqueta: '', total: lista.length, aplicables: 0,
        pasan: 0, conObservaciones: 0, noPasan: 0, noAplica: 0,
        sinResultado: [], noPasaJustificados: [], noPasaSinJustificar: [], conObs: [], desviosAbiertos: 0
    };
    lista.forEach(c => {
        const res = _pdfResultadoNorm(c.resultado);
        (c.ncrs || []).forEach(n => { if (n.cerrada !== true) r.desviosAbiertos++; });
        if (res === 'NO APLICA') { r.noAplica++; return; }
        r.aplicables++;
        if (res === '') { r.sinResultado.push(c.id); return; }
        const hayObs = res === 'PASA CON OBSERVACIONES' || Number(c.observaciones) > 0;
        if (res === 'NO PASA') {
            r.noPasan++;
            (_pdfCasoJustificado(c) ? r.noPasaJustificados : r.noPasaSinJustificar).push(c.id);
        } else {
            r.pasan++;
            if (hayObs) { r.conObservaciones++; r.conObs.push(c.id); }
        }
    });
    if (r.aplicables === 0) return r;
    if (r.noPasaSinJustificar.length || r.sinResultado.length) r.clave = 'NO_CUMPLE';
    else if (r.noPasaJustificados.length) r.clave = 'CUMPLE_LIMITACIONES';
    else if (r.conObservaciones > 0) r.clave = 'CUMPLE_OBSERVACIONES';
    else r.clave = 'CUMPLE';
    r.etiqueta = PDF_DICTAMENES[r.clave];
    return r;
}

// ---- confirmacion del dictamen por el administrador ----
// Marca corta (hexadecimal) de los datos de los que depende el dictamen de un conjunto de casos: resultado de cada caso, si tiene
// observaciones y el estado de sus NCR. No es criptografica: solo sirve para notar que algo cambio despues de confirmar. No depende
// del orden de los casos. Las dos mitades (hash de 53 bits, de cyrb53) se pasan a hexadecimal.
function _pdfMarcaResultados(casos) {
    const partes = (Array.isArray(casos) ? casos : []).map(c => {
        const res = _pdfResultadoNorm(c.resultado) || '?';
        const obs = (res === 'PASA CON OBSERVACIONES' || Number(c.observaciones) > 0) ? 1 : 0;
        const ncrs = (c.ncrs || []).map(n => String(n.id) + ':' + (n.cerrada === true ? 1 : 0) + (n.justificada === true ? 1 : 0)).sort().join(',');
        return String(c.id) + '|' + res + '|' + obs + '|' + ncrs;
    }).sort();
    const s = partes.join('\n');
    let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) {
        const ch = s.charCodeAt(i);
        h1 = Math.imul(h1 ^ ch, 2654435761);
        h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16);
}

// Una confirmacion que llega del servidor solo cuenta si es un objeto con uno de los cuatro resultados y su marca de resultados.
function _pdfConfirmacionValida(conf) {
    return !!conf && typeof conf === 'object' && !Array.isArray(conf) && Object.prototype.hasOwnProperty.call(PDF_DICTAMENES, conf.valor) && typeof conf.base === 'string';
}

// 'sin' (no hay confirmacion), 'vigente' (confirmada sobre estos mismos resultados) o 'desactualizada' (cambiaron despues).
function _pdfEstadoConfirmacion(conf, marcaActual) {
    if (!_pdfConfirmacionValida(conf)) return 'sin';
    return conf.base === marcaActual ? 'vigente' : 'desactualizada';
}

/**
 * Un renglon por protocolo que tiene pruebas en el alcance del informe. El dictamen de un protocolo se calcula con TODAS sus pruebas
 * (de todas sus carpetas), aunque el informe cubra solo una parte. `completo`: el alcance es el protocolo entero.
 * `sesion`: { protocols, groups, tests, packageDocs }; `testsAlcance`: las pruebas del informe; `confirmaciones`: { protocolId: confirmacion } o null.
 */
function _pdfInfoProtocolos(sesion, testsAlcance, confirmaciones) {
    const grupos = new Map((sesion.groups || []).map(g => [g.id, g]));
    const protocoloDe = (t) => { const g = grupos.get(t.groupId); return g ? g.protocolId : null; };
    const enAlcance = new Set((testsAlcance || []).map(t => t.id));
    const idsConPruebas = new Set((testsAlcance || []).map(protocoloDe).filter(Boolean));
    const confs = confirmaciones && typeof confirmaciones === 'object' ? confirmaciones : {};
    return (sesion.protocols || []).filter(p => idsConPruebas.has(p.id)).map(p => {
        const tests = (sesion.tests || []).filter(t => protocoloDe(t) === p.id);
        const casos = _pdfArmarCasos(tests, { idsEv: new Map(), grupos: sesion.groups, todas: sesion.tests, huellas: new Map(), packageDocs: sesion.packageDocs || [] }).casos;
        const marca = _pdfMarcaResultados(casos);
        const conf = Object.prototype.hasOwnProperty.call(confs, p.id) && _pdfConfirmacionValida(confs[p.id]) ? confs[p.id] : null;
        return {
            id: p.id, rotulo: [p.code, p.name].filter(Boolean).join(' · ') || String(p.id), casos, marca,
            dictamen: _pdfCalcularDictamen(casos), confirmacion: conf, estado: _pdfEstadoConfirmacion(conf, marca),
            completo: tests.every(t => enAlcance.has(t.id))
        };
    });
}

// "01/12/2026 a las 14:20" (hora local); `cuando` en segundos (reloj del servidor)
function _pdfFechaConfirmacion(cuando) {
    const d = new Date(Number(cuando) * 1000);
    if (isNaN(d.getTime())) return 'fecha no disponible';
    return _pdfSoloFecha(d) + ' a las ' + d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false });
}

// Lo que se confirmo, como frases cortas para el informe: { titulo, frases[] }
function _pdfFrasesConfirmacion(conf) {
    const nombre = conf.porNombre || 'un administrador';
    const frases = ['Dictamen confirmado por ' + nombre + ' el ' + _pdfFechaConfirmacion(conf.cuando) + '.'];
    if (conf.propuesto && conf.propuesto !== conf.valor) frases.push('Resultado propuesto por el sistema: ' + PDF_DICTAMENES[conf.propuesto] + '.');
    else frases.push('Coincide con el resultado propuesto por el sistema.');
    if (conf.comentario) frases.push('Comentario del administrador: ' + conf.comentario);
    return frases;
}

function _pdfColorDictamen(clave) {
    if (clave === 'CUMPLE') return PDF_COLOR.ok;
    if (clave === 'NO_CUMPLE') return PDF_COLOR.error;
    if (clave === 'CUMPLE_LIMITACIONES' || clave === 'CUMPLE_OBSERVACIONES') return PDF_COLOR.aviso;
    return PDF_COLOR.textoTenue;
}

// Frase que explica el resultado propuesto, con los casos que lo causan.
function _pdfExplicarDictamen(d) {
    const unir = (a) => a.join(', ');
    switch (d.clave) {
        case 'NO_CUMPLE': {
            const partes = [];
            if (d.noPasaSinJustificar.length) partes.push((d.noPasaSinJustificar.length === 1 ? 'No pasa y no tiene justificación: ' : 'No pasan y no tienen justificación: ') + unir(d.noPasaSinJustificar) + '.');
            if (d.sinResultado.length) partes.push('Sin resultado cargado: ' + unir(d.sinResultado) + '.');
            return partes.join(' ');
        }
        case 'CUMPLE_LIMITACIONES':
            return 'Los casos que no pasan (' + unir(d.noPasaJustificados) + ') tienen una NCR cerrada que acepta la limitación.';
        case 'CUMPLE_OBSERVACIONES':
            return 'Todos los casos pasan; hay observaciones en: ' + unir(d.conObs) + '.';
        case 'CUMPLE':
            return 'Todos los casos pasan y no hay observaciones.';
        default:
            return 'No hay casos aplicables: no se puede proponer un resultado.';
    }
}

/**
 * Vincula los hallazgos de las NCR del paquete con los casos del informe. El unico dato que une un hallazgo con un caso es su
 * campo "TC Ref" (texto libre): se vincula solo cuando nombra UN caso conocido; vacio o con varios casos queda sin vincular.
 * Un hallazgo esta cerrado si todas las CAPA de su NC estan cerradas o verificadas (sin CAPA, esta abierto). La limitacion
 * aceptada se toma del hallazgo: `limitacionAceptada === true` con `justificacionLimitacion` no vacia (y, opcional, `controlCompensatorio`).
 * Para el dictamen cuenta ademas que el hallazgo este cerrado.
 * El "TC Ref" se compara sin signos alrededor ni mayusculas y sin ceros a la izquierda en el numero: «TC-OQ-001.», «(TC-OQ-002)» y
 * «TC-OQ-3» vinculan con TC-OQ-001, TC-OQ-002 y TC-OQ-003. Lo que no coincide con ningun caso cuenta como sin vinculo, salvo que
 * sea un caso real de otra parte del proyecto (`opciones.todos`: todos los codigos de caso del proyecto) que este informe no cubre.
 * `opciones.ambiguos`: codigos que existen en mas de un protocolo del informe; no se vinculan (no se sabe a cual corresponde).
 * Devuelve { hayNcr, porCaso: { tcId: [ncr] }, sinVinculo }.
 */
function _pdfClaveTc(t) {
    const s = String(t == null ? '' : t).toUpperCase().replace(/^[^A-Z0-9]+|[^A-Z0-9]+$/g, '');
    const m = /^(.*-)0*(\d+)$/.exec(s);
    return m ? m[1] + m[2] : s;
}
function _pdfVincularNcr(packageDocs, tcIds, opciones) {
    const op = opciones || {};
    const norm = (t) => String(t == null ? '' : t).trim().toUpperCase();
    const conocidos = new Set((tcIds || []).filter(Boolean).map(norm));
    const ambiguos = op.ambiguos instanceof Set ? op.ambiguos : new Set();
    // clave sin ceros -> codigo; una clave que corresponde a dos codigos distintos no sirve para buscar por aproximacion
    const indice = (lista) => {
        const m = new Map();
        lista.forEach(t => { const k = _pdfClaveTc(t); m.set(k, m.has(k) && m.get(k) !== t ? null : t); });
        return m;
    };
    const porClave = indice(Array.from(conocidos));
    const todosSet = new Set((op.todos || []).filter(Boolean).map(norm));
    const todosPorClave = indice(Array.from(todosSet));
    const buscar = (tok, set, mapa) => set.has(tok) ? tok : (mapa.get(_pdfClaveTc(tok)) || null);
    const res = { hayNcr: false, porCaso: {}, sinVinculo: 0 };
    (Array.isArray(packageDocs) ? packageDocs : []).forEach(doc => {
        if (!doc || doc.type !== 'NCR' || !doc.data || !Array.isArray(doc.data.secciones)) return;
        res.hayNcr = true;
        const sec = (tipo) => doc.data.secciones.find(s => s && s.tipo === tipo) || {};
        const hallazgos = Array.isArray(sec('ncr-registro-hallazgos').hallazgos) ? sec('ncr-registro-hallazgos').hallazgos : [];
        const capas = Array.isArray(sec('ncr-plan-capa').capas) ? sec('ncr-plan-capa').capas : [];
        hallazgos.forEach(h => {
            if (!h) return;
            const ref = norm(h.tcRef);
            const tokens = ref.split(/[\s,;/|]+/).map(t => t.replace(/^[^A-Z0-9]+|[^A-Z0-9]+$/g, '')).filter(Boolean);
            const unicos = Array.from(new Set(tokens.map(t => buscar(t, conocidos, porClave)).filter(Boolean)));
            if (unicos.length > 1 || (unicos.length === 1 && ambiguos.has(unicos[0]))) { res.sinVinculo++; return; }
            if (unicos.length === 0) {
                // un caso real del proyecto que este informe no cubre no es un problema de vinculo; todo lo demas (vacio, texto, codigo inexistente) si
                if (!tokens.some(t => buscar(t, todosSet, todosPorClave))) res.sinVinculo++;
                return;
            }
            const sus = capas.filter(c => c && String(c.ncId || '').trim().toUpperCase() === String(h.id || '').trim().toUpperCase());
            const cerrada = sus.length > 0 && sus.every(c => /^(VERIFICAD|CERRAD)/.test(String(c.estadoCapa || '').trim().toUpperCase()));
            // la limitacion se acepta con la casilla del hallazgo (verdadero estricto) y una justificacion con texto
            const justificacion = String(h.justificacionLimitacion == null ? '' : h.justificacionLimitacion).trim();
            const justificada = h.limitacionAceptada === true && justificacion !== '';
            (res.porCaso[unicos[0]] = res.porCaso[unicos[0]] || []).push({
                id: String(h.id || '—'), tipo: String(h.tipo || 'NC'), criticidad: String(h.criticidad || ''),
                descripcion: String(h.descripcion || ''), cerrada, justificada,
                justificacion: justificada ? justificacion : '', control: justificada ? String(h.controlCompensatorio == null ? '' : h.controlCompensatorio).trim() : ''
            });
        });
    });
    return res;
}

// Estado legible de una NCR vinculada
function _pdfEstadoNcr(n) {
    if (!n.cerrada) return 'Abierto';
    return n.justificada ? 'Cerrado, limitación aceptada' : 'Cerrado';
}

// Texto de una NCR vinculada: descripcion y, si la limitacion esta aceptada, su justificacion y el control compensatorio
function _pdfDetalleNcr(n) {
    const partes = [{ text: n.descripcion || '—' }];
    if (n.justificacion) partes.push({ text: '\nLimitación aceptada: ', bold: true }, { text: n.justificacion });
    if (n.control) partes.push({ text: '\nControl compensatorio: ', bold: true }, { text: n.control });
    return partes;
}

// Paso del procedimiento del caso al que apunta el criterio de la evidencia, si existe. Solo vale la referencia exacta («Paso 3»,
// «TC-OQ-001 / Paso 3»): misma regla que el AEX (core/aex-custodia.js). Un paso que el procedimiento no tiene no trae nada: nunca
// se muestra la instruccion de OTRO paso. Un paso del procedimiento sin numero vale su posicion (como en el AEX).
function _pdfPasoProcedimiento(ev, test) {
    if (!ev || !ev.criterioRef || !test) return null;
    const AC = window.ValidationSuite && window.ValidationSuite.aexCustodia;
    if (!AC) return null;
    const num = AC.pasoDeReferencia(ev.criterioRef, _pdfCodigoCaso(test));
    if (num == null) return null;
    const g = test.protocolGuidance || {};
    const proc = Array.isArray(test.procedimiento) ? test.procedimiento : (Array.isArray(g.procedimiento) ? g.procedimiento : null);
    if (!proc) return null;
    const numeroDe = (x, i) => { const n = parseInt(x && x.paso, 10); return isFinite(n) ? n : i + 1; };
    const idx = proc.findIndex((x, i) => x && numeroDe(x, i) === num);
    if (idx < 0) return null;
    const p = proc[idx];
    return { paso: p.paso != null ? p.paso : num, instruccion: String(p.instruccion || ''), esperado: String(p.resultadoEsperado || '') };
}

// Codigo del informe de una carpeta: FOLDER-<protocolo>-<numero de orden de la carpeta dentro de su protocolo>. Es unico por carpeta y
// estable mientras no se reordenen (el id interno de las carpetas de una importacion comparte el tramo inicial: no sirve de codigo).
function _pdfCodigoCarpeta(group, protocol, groups) {
    const mismas = (groups || []).filter(g => g && group && g.protocolId === group.protocolId);
    const i = mismas.findIndex(g => g.id === group.id);
    const numero = i >= 0 ? String(i + 1).padStart(2, '0') : (String(group && group.id || '').replace(/[^A-Za-z0-9]/g, '').slice(-6).toUpperCase() || 'XX');
    return 'FOLDER-' + (protocol ? protocol.code : 'DOC') + '-' + numero;
}

// Datos EXIF que la aplicacion guarda en la evidencia (cameraMake / cameraModel / captureDate; se aceptan make / model / dateTime de datos viejos).
function _pdfDatosExif(exif) {
    if (!exif || typeof exif !== 'object') return [];
    const fecha = exif.captureDate || exif.dateTime, marca = exif.cameraMake || exif.make, modelo = exif.cameraModel || exif.model;
    return [fecha ? 'Fecha: ' + fecha : '', marca ? 'Fabricante: ' + marca : '', modelo ? 'Modelo: ' + modelo : ''].filter(Boolean);
}

// Duracion entre dos fechas del formulario de exportacion, en dias; «—» si alguna no se puede leer.
function _pdfDuracionDias(inicio, fin) {
    const n = Math.ceil((new Date(fin) - new Date(inicio)) / (1000 * 60 * 60 * 24));
    return isFinite(n) ? n + ' días' : '—';
}

// Fecha en que se finalizo una prueba: la que escribe la aplicacion (finalizedDate) o, en datos viejos, finalizationDate. null si no hay una valida.
function _pdfFechaFinalizacion(test) {
    const crudo = test && (test.finalizedDate || test.finalizationDate);
    if (!crudo) return null;
    const d = new Date(crudo);
    return isNaN(d.getTime()) ? null : d;
}

function _pdfFechaHoraCompleta(fecha) {
    if (!fecha) return '';
    const d = new Date(fecha);
    if (isNaN(d.getTime())) return String(fecha);
    return d.toLocaleString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}
function _pdfSoloFecha(fecha) {
    if (!fecha) return '';
    const d = new Date(fecha);
    return isNaN(d.getTime()) ? String(fecha) : d.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

// Codigo del caso: el TC del protocolo o, si no tiene, un codigo de reserva unico (el mismo que le da el AEX: core/aex-custodia.js).
// _pdfIdentificadoresEv deja anotado el de cada prueba calculado sobre el conjunto del protocolo (por si dos ids terminaran igual).
const _pdfCodigosAsignados = new WeakMap();
function _pdfCodigoCaso(test) {
    const tc = String(test.tcId || '').trim();
    if (tc) return tc;
    const guardado = _pdfCodigosAsignados.get(test);
    if (guardado) return guardado;
    const AC = window.ValidationSuite && window.ValidationSuite.aexCustodia;
    return AC ? AC.codigoReserva(test.id) : 'TEST-SIN-ID';
}

// El identificador EV-### de cada evidencia es el mismo que le da el anexo de custodia (AEX): sale de la misma funcion
// (core/aex-custodia.js) calculada sobre TODAS las pruebas del protocolo, no sobre lo que se exporta. Por eso un informe de una
// prueba o de una carpeta muestra el numero que la evidencia tiene en el AEX del protocolo. Devuelve Map(evidencia -> 'EV-###').
function _pdfIdentificadoresEv(tests, grupos) {
    const AC = window.ValidationSuite && window.ValidationSuite.aexCustodia;
    if (!AC || !AC.identificadoresPorEvidencia) throw new Error('core/aex-custodia.js no esta cargado: no se pueden asignar los identificadores EV');
    const protocoloDe = (t) => { const g = (grupos || []).find(x => x.id === t.groupId); return g ? g.protocolId : null; };
    const porProtocolo = new Map();
    (tests || []).forEach(t => { const k = protocoloDe(t); if (!porProtocolo.has(k)) porProtocolo.set(k, []); porProtocolo.get(k).push(t); });
    const ids = new Map();
    porProtocolo.forEach(ts => {
        const codigos = AC.codigosDeCasos(ts);                          // igual que buildAexFromGestor
        ts.forEach(t => _pdfCodigosAsignados.set(t, codigos.get(t)));
        AC.identificadoresPorEvidencia(ts.map(t => ({
            testId: t.id,
            tcId: codigos.get(t),
            evidencias: (t.evidences || []).filter(ev => !ev.isEmpty)
        }))).forEach((id, ev) => ids.set(ev, id));
    });
    return ids;
}
const _pdfNumPaso = (ev) => (ev && ev.step != null && ev.step !== '') ? '#' + String(ev.step).padStart(3, '0') : '—';

// Pasos consecutivos compactados: [1,2,3,5] -> "#001–#003, #005"
function _pdfRangosPasos(pasos) {
    const n = Array.from(new Set(pasos.map(Number).filter(x => !isNaN(x)))).sort((a, b) => a - b);
    const out = [];
    for (let i = 0; i < n.length;) {
        let j = i;
        while (j + 1 < n.length && n[j + 1] === n[j] + 1) j++;
        const f = (x) => '#' + String(x).padStart(3, '0');
        out.push(j > i ? f(n[i]) + '–' + f(n[j]) : f(n[i]));
        i = j + 1;
    }
    return out.join(', ');
}

// Descripcion de un requisito URS del paquete documental ('' si no esta cargado).
function _pdfDescripcionUrs(ursId, packageDocs) {
    try {
        const tr = window.ValidationSuite && window.ValidationSuite.tracer;
        if (!tr || typeof tr.traceFromUrsId !== 'function' || !Array.isArray(packageDocs)) return '';
        const r = tr.traceFromUrsId(ursId, packageDocs);
        return (r && r.urs && r.urs.descripcion) ? _pdfRecortar(r.urs.descripcion, 140) : '';
    } catch (e) { return ''; }
}

/**
 * Huella SHA-256 de cada captura. Se calcula sobre la imagen que va al PDF y, si el indice de evidencias del servidor la
 * reconoce (su huella guardada u original coinciden), se declara la del servidor, que es la canonica; si no, queda la
 * calculada. Mismo criterio que el AEX. Sin imagen no hay huella. Devuelve Map(evidencia -> { hex, origen }).
 */
async function _pdfHuellasEvidencias(tests) {
    const mapa = new Map();
    const calc = typeof window.sha256DeDataUri === 'function' ? window.sha256DeDataUri : null;
    let indice = null, pid = null;
    try {
        pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (pid && window.VS && window.VS.Storage && typeof window.VS.Storage.fetchEvidenceIndex === 'function') indice = await window.VS.Storage.fetchEvidenceIndex(pid);
    } catch (e) { indice = null; }
    const lista = [];
    for (const t of (tests || [])) {
        for (const ev of (t.evidences || [])) {
            if (ev.isEmpty || ev.type === 'table' || !ev.image) continue;
            lista.push({ t, ev });
        }
    }
    // SHA-256 de a 4 en paralelo; el mapa se arma despues en el orden original.
    const locales = new Array(lista.length);
    let sig = 0;
    const worker = async () => {
        while (sig < lista.length) {
            const i = sig++;
            locales[i] = calc ? await calc(lista[i].ev.image) : null;
        }
    };
    await Promise.all([worker(), worker(), worker(), worker()]);
    lista.forEach(({ t, ev }, i) => {
        const local = locales[i];
        if (!local) { mapa.set(ev, { hex: '', origen: 'no disponible' }); return; }
        let hex = local, origen = 'calculada';
        if (indice) {
            const cid = (pid + '_' + evidenceImageKey(t, ev)).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300);
            const e = indice[cid];
            if (e && e.sha256 && (local === e.sha256 || local === e.orig_sha256)) { hex = e.sha256; origen = 'servidor'; }
        }
        mapa.set(ev, { hex, origen });
    });
    return mapa;
}

/**
 * Datos de cada caso para el informe: requisito, riesgo, quien ejecuto y cuando, pasos con su ficha de evidencia y las NCR vinculadas.
 * o: { huellas: Map, packageDocs, executorGlobal }
 */
function _pdfArmarCasos(tests, o) {
    const huellas = o.huellas || new Map();
    const idsEv = o.idsEv || _pdfIdentificadoresEv(tests, o.grupos);
    const docs = o.packageDocs || [];
    // codigos de caso que existen en mas de un protocolo de este informe: un hallazgo que los cita no se puede atribuir a uno solo
    const protoDe = (t) => { const g = (o.grupos || []).find(x => x.id === t.groupId); return g ? g.protocolId : null; };
    const protosPorTc = new Map();
    tests.forEach(t => { const k = String(t.tcId || '').trim().toUpperCase(); if (k) { if (!protosPorTc.has(k)) protosPorTc.set(k, new Set()); protosPorTc.get(k).add(protoDe(t)); } });
    const ambiguos = new Set(Array.from(protosPorTc.keys()).filter(k => protosPorTc.get(k).size > 1));
    const ncr = _pdfVincularNcr(docs, tests.map(t => t.tcId), { todos: (o.todas || tests).map(t => t.tcId), ambiguos });
    const casos = tests.map(test => {
        const g = test.protocolGuidance || {};
        const codigo = _pdfCodigoCaso(test);
        const evs = (test.evidences || []).filter(e => !e.isEmpty);
        const pasos = evs.map(ev => {
            const proc = _pdfPasoProcedimiento(ev, test);
            const resultado = _pdfResultadoNorm(ev.resultado);       // sin resultado queda vacio: no se supone PASA
            const obsTxt = String(ev.observacion || ev.observaciones || '').trim();
            const desc = String(ev.description || ev.title || '').trim();
            let accion, usoDescripcion = false;
            if (proc && proc.instruccion) accion = proc.instruccion;
            else if (ev.operacion) accion = String(ev.operacion);
            else { accion = desc || 'Sin descripción'; usoDescripcion = true; }
            const obtenido = [(!usoDescripcion && desc) ? desc : '', obsTxt ? 'Obs.: ' + obsTxt : ''].filter(Boolean).join('\n');
            const h = huellas.get(ev) || { hex: '', origen: 'no disponible' };
            return {
                ev, numero: _pdfNumPaso(ev), id: idsEv.get(ev) || 'EV-?', referencia: codigo + ' ' + _pdfNumPaso(ev),
                accion, esperado: (proc && proc.esperado) || '', obtenido, resultado, observacion: obsTxt,
                fecha: ev.captureTimestamp || ev.timestamp || '',
                quien: ev.executor || test.executor || o.executorGlobal || '',
                huella: h.hex, origenHuella: h.origen, ancla: 'evidence_' + test.id + '_' + ev.step
            };
        });
        const fechas = pasos.map(p => p.fecha).filter(Boolean).map(f => new Date(f).getTime()).filter(x => !isNaN(x));
        const f0 = fechas.length ? _pdfSoloFecha(Math.min.apply(null, fechas)) : '';
        const f1 = fechas.length ? _pdfSoloFecha(Math.max.apply(null, fechas)) : '';
        const urs = (Array.isArray(g.ursVinculados) ? g.ursVinculados : []).map(u => String(u || '').trim()).filter(u => u && u !== '—');
        const ra = String(g.raVinculado || '').trim();
        const obsPasos = pasos.filter(p => p.resultado === 'PASA CON OBSERVACIONES' || p.observacion);
        // Lo esperado: con procedimiento va por paso (columna ESPERADO); sin procedimiento (casos por criterios, IQ) va una sola vez por caso.
        const proc = Array.isArray(test.procedimiento) ? test.procedimiento : (Array.isArray(g.procedimiento) ? g.procedimiento : []);
        const limpio = (x) => String(x == null ? '' : x).trim();
        const criterios = (Array.isArray(g.criterios) ? g.criterios : []).map(limpio).filter(Boolean);
        const aceptacion = limpio(g.criterioAceptacion);
        if (aceptacion && !criterios.includes(aceptacion)) criterios.push(aceptacion);
        return {
            test, id: codigo, nombre: test.name || codigo, resultado: _pdfResultadoNorm(test.resultado),
            urs, ursTxt: urs.map(u => _pdfDescripcionUrs(u, docs)), ra: ra === '—' ? '' : ra, nivel: String(g.nivel || '').trim(),
            ejecutor: test.executor || o.executorGlobal || '', fechaDesde: f0, fechaHasta: f1,
            pasos, observaciones: obsPasos.length, obsPasos,
            conProcedimiento: proc.length > 0, criterios, evidenciaEsperada: limpio(g.evidenciaEsperada),
            ncrs: (test.tcId && ncr.porCaso[String(test.tcId).trim().toUpperCase()]) || []
        };
    });
    return { casos, ncr };
}

// ---- estimacion de alto (para decidir letra e imagen sin romper la hoja) ----
function _pdfLineasTexto(texto, anchoPt, fs) {
    const porLinea = Math.max(4, Math.floor(anchoPt / (fs * 0.53)));
    return String(texto == null ? '' : texto).split('\n').reduce((n, l) => n + Math.max(1, Math.ceil(l.length / porLinea)), 0);
}
function _pdfSobreCelda(nombreLayout) {
    const l = PDF_TEMA.layout(nombreLayout);
    return 2 * l.paddingTop(0) + l.hLineWidth(0);
}

// Alto real de un renglon por cada pt de letra (interlineado de la celda 1,1 por el factor de la tipografia): sirve para estimar
// cuanto ocupa una tabla antes de que pdfMake la dibuje
const PDF_ALTO_LINEA = 1.3;
// Tamanos de letra del tema que se prueban, del mas grande al mas chico, antes de aceptar una tabla que no entra
const PDF_ESCALA_LETRA = [PDF_TAM.tabla, PDF_TAM.chico, PDF_TAM.mini];

// ---- piezas de dictamen ----
function _pdfCabeza(texto) {
    return { text: texto, fontSize: PDF_TAM.mini, bold: true, color: PDF_COLOR.secundario, characterSpacing: 0.5 };
}

/**
 * Caja del dictamen. `pinfo` (opcional, de _pdfInfoProtocolos): cuando el informe cubre el protocolo entero muestra su confirmacion:
 *  - confirmada y vigente: "DICTAMEN CONFIRMADO POR EL ADMINISTRADOR" con quien, cuando y, si difiere, el propuesto y el comentario;
 *  - confirmada pero desactualizada: vuelve al resultado propuesto, con el aviso;
 *  - sin confirmar: resultado propuesto, pendiente de confirmacion.
 */
function _pdfCajaVeredicto(d, pinfo) {
    const estado = pinfo && pinfo.completo !== false ? pinfo.estado : 'sin';
    const conf = estado !== 'sin' ? pinfo.confirmacion : null;
    let titulo = 'RESULTADO PROPUESTO POR EL SISTEMA', etiqueta = d.etiqueta || 'Sin dictamen', color = _pdfColorDictamen(d.clave);
    const derecha = [];
    const chico = (texto, extra) => derecha.push(Object.assign({ text: texto, fontSize: PDF_TAM.chico, color: PDF_COLOR.textoSuave, margin: [0, 5, 0, 0] }, extra || {}));
    if (estado === 'vigente') {
        titulo = 'DICTAMEN CONFIRMADO POR EL ADMINISTRADOR';
        etiqueta = PDF_DICTAMENES[conf.valor];
        color = _pdfColorDictamen(conf.valor);
        _pdfFrasesConfirmacion(conf).forEach((fr, i) => derecha.push({ text: fr, fontSize: PDF_TAM.sub, color: PDF_COLOR.texto, lineHeight: PDF_TEMA.parrafo.lineHeight, margin: [0, i ? 4 : 0, 0, 0] }));
    } else {
        derecha.push({ text: _pdfExplicarDictamen(d), fontSize: PDF_TAM.sub, color: PDF_COLOR.texto, lineHeight: PDF_TEMA.parrafo.lineHeight });
        if (estado === 'desactualizada') {
            chico('La confirmación anterior (' + PDF_DICTAMENES[conf.valor] + ', por ' + (conf.porNombre || 'un administrador') + ' el ' + _pdfFechaConfirmacion(conf.cuando) +
                ') quedó desactualizada porque cambiaron los resultados de las pruebas. Hay que confirmar de nuevo.', { italics: true, bold: true, color: PDF_COLOR.aviso });
        } else {
            chico('Pendiente de confirmación por el administrador.', { italics: true });
        }
    }
    return {
        table: {
            widths: [230, '*'],
            body: [[
                { stack: [_pdfCabeza(titulo), { text: etiqueta, fontSize: PDF_TAM.veredicto, bold: true, color: color, margin: [0, 3, 0, 0] }], margin: [0, 2, 14, 2] },
                { stack: derecha, margin: [14, 2, 0, 2] }
            ]]
        },
        layout: PDF_TEMA.layout('veredicto'),
        margin: [0, 2, 0, 12]
    };
}

function _pdfCeldaResultado(r, fs, extra) {
    const t = r === 'PASA CON OBSERVACIONES' ? 'PASA CON OBS.' : (r || 'SIN RESULTADO');
    return PDF_TEMA.td(t, Object.assign({ fontSize: fs, bold: true, color: _pdfColorResultado(r) }, extra || {}));
}

// Matriz de trazabilidad: una fila por requisito de cada caso (requisito -> riesgo -> caso -> resultado -> evidencias -> desvio u observacion)
function _pdfMatrizTrazabilidad(casos) {
    const N = 7;
    const med = PDF_TEMA.tabla(N);
    const fs = med.fontSize;
    const cab = ['REQUISITO', 'DESCRIPCIÓN DEL REQUISITO', 'RIESGO', 'CASO', 'RESULTADO', 'EVIDENCIAS', 'DESVÍO / OBSERVACIÓN'].map(t => PDF_TEMA.th(t, { fontSize: fs }));
    const filas = [];
    casos.forEach(c => {
        const evid = c.pasos.length ? c.pasos.length + (c.pasos.length === 1 ? ' captura ' : ' capturas ') + _pdfRangosPasos(c.pasos.map(p => p.ev.step)) : 'Sin capturas';
        const dv = [];
        c.ncrs.forEach(n => dv.push(n.id + ' · ' + _pdfEstadoNcr(n)));
        if (c.resultado === 'NO PASA' && !c.ncrs.length) dv.push('Sin NCR vinculada');
        if (c.obsPasos.length) dv.push(c.obsPasos.length + (c.obsPasos.length === 1 ? ' observación' : ' observaciones'));
        const riesgo = [c.ra, c.nivel].filter(Boolean).join(' · ') || '—';
        const reqs = c.urs.length ? c.urs : [''];
        reqs.forEach((u, i) => {
            filas.push([
                PDF_TEMA.td(u || 'Sin requisito vinculado', { fontSize: fs, bold: !!u }),
                PDF_TEMA.td(c.ursTxt[i] || '—', { fontSize: fs }),
                PDF_TEMA.td(riesgo, { fontSize: fs }),
                PDF_TEMA.td(c.id, { fontSize: fs, bold: true, linkToDestination: c.pasos.length ? c.pasos[0].ancla : undefined }),
                _pdfCeldaResultado(c.resultado, fs),
                PDF_TEMA.td(evid, { fontSize: fs }),
                PDF_TEMA.td(dv.join('\n') || '—', { fontSize: fs })
            ]);
        });
    });
    return {
        table: { headerRows: 1, widths: PDF_TEMA.escalarAnchos([62, 190, 78, 78, 70, 120, 120], med.padTotal, PDF_ANCHO_UTIL), body: [cab].concat(filas), dontBreakRows: true },
        layout: PDF_TEMA.layout(med.layout),
        margin: [0, 0, 0, 10]
    };
}

// Desvios (de las NCR vinculadas) y observaciones de los casos
function _pdfTablaHallazgos(casos) {
    const N = 4;
    const fs = PDF_TEMA.tabla(N).fontSize;
    const filas = [];
    casos.forEach(c => {
        c.ncrs.forEach(n => filas.push([
            PDF_TEMA.td(n.id, { fontSize: fs, bold: true }),
            PDF_TEMA.td(c.id, { fontSize: fs }),
            PDF_TEMA.td(n.tipo + (n.criticidad ? ' · ' + n.criticidad : '') + ' · ' + _pdfEstadoNcr(n), { fontSize: fs }),
            PDF_TEMA.td(_pdfDetalleNcr(n), { fontSize: fs })
        ]));
        c.obsPasos.forEach(p => filas.push([
            PDF_TEMA.td('Observación', { fontSize: fs, bold: true }),
            PDF_TEMA.td(c.id + ' ' + p.numero, { fontSize: fs }),
            PDF_TEMA.td(p.resultado === 'PASA CON OBSERVACIONES' ? 'Paso pasa con observaciones' : 'Observación del paso', { fontSize: fs }),
            PDF_TEMA.td(p.observacion || p.accion, { fontSize: fs })
        ]));
    });
    if (!filas.length) return null;
    const med = PDF_TEMA.tabla(N);
    return {
        table: {
            headerRows: 1, widths: PDF_TEMA.escalarAnchos([70, 90, 190, 400], med.padTotal, PDF_ANCHO_UTIL), dontBreakRows: true,
            body: [['REFERENCIA', 'CASO', 'TIPO Y ESTADO', 'DETALLE'].map(t => PDF_TEMA.th(t, { fontSize: fs }))].concat(filas)
        },
        layout: PDF_TEMA.layout(med.layout),
        margin: [0, 0, 0, 8]
    };
}

// Confirmaciones del dictamen guardadas en el servidor: { protocolId: {...} }, o null si no se pudo consultar (sin servidor, sin permiso, sin red).
async function _pdfCargarConfirmaciones() {
    try {
        const pid = window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId();
        if (!pid || !window.VS || !window.VS.Storage || typeof window.VS.Storage.fetchDictamenes !== 'function') return null;
        const r = await window.VS.Storage.fetchDictamenes(pid);
        return r && typeof r === 'object' ? r : null;
    } catch (e) { return null; }
}

// Protocolos del alcance del informe con su dictamen y su confirmacion: { protocolos, consultado }.
async function _pdfProtocolosDelInforme(sesion, testsAlcance) {
    const confs = await _pdfCargarConfirmaciones();
    return { protocolos: _pdfInfoProtocolos(sesion, testsAlcance, confs), consultado: confs !== null };
}

// Dictamen por protocolo (cuando el informe cubre varios protocolos o solo una parte de uno): una linea por protocolo con el resultado
// propuesto y el estado de la confirmacion. Va en lineas cortas (y no en una tabla) para no quitarle lugar a la hoja del dictamen.
function _pdfLineasProtocolos(protocolos) {
    return protocolos.map(p => {
        let conf;
        if (p.estado === 'vigente') conf = _pdfFrasesConfirmacion(p.confirmacion).join(' ');
        else if (p.estado === 'desactualizada') conf = 'Confirmación desactualizada (era ' + PDF_DICTAMENES[p.confirmacion.valor] + ', por ' + (p.confirmacion.porNombre || 'un administrador') + ' el ' + _pdfFechaConfirmacion(p.confirmacion.cuando) + '): cambiaron los resultados, hay que confirmar de nuevo.';
        else conf = 'Pendiente de confirmación por el administrador.';
        const alcance = p.completo ? '' : ' (calculado con todas las pruebas del protocolo; este informe cubre solo una parte)';
        return {
            text: [
                { text: 'Protocolo ' + p.rotulo + ': ', bold: true, color: PDF_COLOR.secundario },
                { text: 'resultado propuesto ' + (p.dictamen.etiqueta || 'sin dictamen') + alcance + '. ' + conf }
            ],
            fontSize: PDF_TAM.chico, color: PDF_COLOR.texto, margin: [0, 0, 0, 3]
        };
    });
}

/**
 * Hoja de dictamen: resultado propuesto, numeros clave, matriz de trazabilidad y desvios/observaciones, con las notas sobre
 * lo que no se pudo determinar. `ncr`: resultado de _pdfVincularNcr. `huellas`: Map de _pdfHuellasEvidencias.
 */
function _pdfHojaDictamen(casos, ncr, huellas, migas, titulo, prot) {
    const d = _pdfCalcularDictamen(casos);
    const protocolos = prot && Array.isArray(prot.protocolos) ? prot.protocolos : [];
    const unicoCompleto = protocolos.length === 1 && protocolos[0].completo;
    const c = [
        ..._pdfAperturaHoja(migas, titulo || 'DICTAMEN'),
        _pdfCajaVeredicto(d, unicoCompleto ? protocolos[0] : null),
        PDF_TEMA.indicadores([
            { l: 'CASOS EJECUTADOS', v: (d.aplicables - d.sinResultado.length) + ' de ' + d.aplicables },   // ejecutados reales (con resultado) de los aplicables
            { l: 'PASAN', v: d.pasan, color: PDF_COLOR.ok },
            { l: 'CON OBSERVACIONES', v: d.conObservaciones, color: d.conObservaciones > 0 ? PDF_COLOR.aviso : PDF_COLOR.primario },
            { l: 'NO PASAN', v: d.noPasan, color: d.noPasan > 0 ? PDF_COLOR.error : PDF_COLOR.primario },
            { l: 'DESVÍOS ABIERTOS', v: ncr && ncr.hayNcr ? d.desviosAbiertos : 'No determinado', color: d.desviosAbiertos > 0 ? PDF_COLOR.error : PDF_COLOR.primario }
        ]),
        ...(protocolos.length && !unicoCompleto ? _pdfLineasProtocolos(protocolos) : []),
        PDF_TEMA.h2('TRAZABILIDAD: REQUISITO, RIESGO, CASO, RESULTADO Y EVIDENCIA', { margenSuperior: 4 }),
        _pdfMatrizTrazabilidad(casos)
    ];
    const hall = _pdfTablaHallazgos(casos);
    c.push(PDF_TEMA.h2('DESVÍOS Y OBSERVACIONES', { margenSuperior: 4 }));
    if (hall) c.push(hall);
    else c.push({ text: 'No hay desvíos ni observaciones registradas.', fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.texto, margin: [0, 0, 0, 8] });
    const notas = [];
    if (!ncr || !ncr.hayNcr) notas.push('No hay un documento NCR cargado en el paquete: los desvíos no se pueden determinar y solo se muestran las observaciones.');
    else if (ncr.sinVinculo > 0) notas.push(ncr.sinVinculo + (ncr.sinVinculo === 1 ? ' hallazgo del NCR no se asocia' : ' hallazgos del NCR no se asocian') + ' a un caso porque su campo "TC Ref" está vacío, no coincide con ningún caso o nombra más de uno.');
    if (ncr && ncr.hayNcr) notas.push('Un desvío se asocia a un caso por el campo "TC Ref" del hallazgo; está cerrado cuando su CAPA está cerrada o verificada.');
    let nSrv = 0, nCalc = 0, nNo = 0;
    casos.forEach(k => k.pasos.forEach(p => {
        if (p.ev.type === 'table') return;
        if (p.origenHuella === 'servidor') nSrv++; else if (p.origenHuella === 'calculada') nCalc++; else nNo++;
    }));
    notas.push('Huella SHA-256 de cada captura (en su hoja): ' + nSrv + ' del servidor, ' + nCalc + ' calculadas al exportar sobre la imagen' + (nNo ? ', ' + nNo + ' no disponibles (sin imagen)' : '') + '. El índice completo de huellas está en el anexo de evidencias (AEX).');
    if (prot && prot.consultado === false) notas.push('No se pudo consultar la confirmación del dictamen en el servidor: se muestra el resultado propuesto por el sistema.');
    if (casos.length > 1) notas.push('Los casos se presentan seguidos; las capturas, de a una por hoja, van después de los casos (cada ficha de paso enlaza a su hoja).');
    notas.forEach(n => c.push({ text: n, fontSize: PDF_TAM.chico, color: PDF_COLOR.textoSuave, margin: [0, 0, 0, 3] }));
    return c;
}

// ---- bloque de un caso ----
function _pdfMiniaturaPaso(p, ancho, alto) {
    if (p.ev.type === 'table') return PDF_TEMA.td('Tabla', { fontSize: PDF_TAM.mini, color: PDF_COLOR.textoTenue, alignment: 'center' });
    if (!p.ev.image) return PDF_TEMA.td('Sin imagen', { fontSize: PDF_TAM.mini, color: PDF_COLOR.textoTenue, alignment: 'center' });
    return { image: p.ev.image, fit: [ancho, alto], alignment: 'center', margin: [0, 1, 0, 1], evidenciaId: p.id };
}

function _pdfFichaPaso(p, fs) {
    const lineas = [{ text: [{ text: p.id, bold: true }, { text: ' · ' + p.referencia }], fontSize: fs, color: PDF_COLOR.texto, linkToDestination: p.ancla }];
    lineas.push({ text: [_pdfFechaHoraCompleta(p.fecha) || 'Sin fecha', p.quien ? ' · subida por ' + p.quien : ''].join(''), fontSize: fs, color: PDF_COLOR.texto });
    lineas.push({ text: p.ev.type === 'table' ? 'Tabla de datos (sin huella)' : (p.huella ? 'SHA-256 ' + p.huella.slice(0, 12) + '…' : 'SHA-256 no disponible'), fontSize: fs, color: PDF_COLOR.textoSuave });
    return { stack: lineas, lineHeight: 1.1 };
}

/**
 * Bloque de un caso: encabezado (codigo, titulo, resultado), linea de requisito/riesgo/ejecucion y una fila por paso con
 * columnas fijas. Si la tabla no entra en una hoja se achica la letra de forma pareja antes de dejarla partirse entre filas.
 */
function _pdfBloqueCaso(c, o) {
    const opciones = o || {};
    // ESPERADO por paso solo si el caso tiene procedimiento. Sin procedimiento no hay nada que poner por paso: la columna no se muestra
    // (5 columnas) y, si el caso trae criterios de aceptacion o evidencia esperada, van UNA vez arriba del caso.
    const conEsperado = c.conProcedimiento === true;
    const criterios = (!conEsperado && Array.isArray(c.criterios)) ? c.criterios : [];
    const evidenciaEsperada = !conEsperado ? String(c.evidenciaEsperada || '') : '';
    const hayEsperadoCaso = criterios.length > 0 || !!evidenciaEsperada;
    const N = conEsperado ? 6 : 5;
    const widths = PDF_TEMA.escalarAnchos(conEsperado ? [112, 140, 140, 58, 54, 220] : [182, 210, 58, 54, 220], PDF_TEMA.tabla(N).padTotal, PDF_ANCHO_UTIL);
    const pasosOk = c.pasos.length > 0;
    const sobre = _pdfSobreCelda(PDF_TEMA.tabla(N).layout);
    let fsElegida;
    // la tabla de 6 columnas va con la letra "media" del tema (la de 5, con la estandar); si no entra en una hoja se baja a las siguientes, y si no, se parte entre filas
    const escala = conEsperado ? [PDF_TAM.tablaMedia, PDF_TAM.tablaDensa, PDF_TAM.micro] : [PDF_TAM.tabla, PDF_TAM.tablaMedia, PDF_TAM.tablaDensa, PDF_TAM.micro];
    const anchoTodo = PDF_ANCHO_UTIL - 12;
    const altoEsperadoCaso = (fs) => !hayEsperadoCaso ? 0 :
        (1 + criterios.reduce((n, t) => n + _pdfLineasTexto('• ' + t, anchoTodo, fs), 0) + (evidenciaEsperada ? _pdfLineasTexto('Evidencia esperada: ' + evidenciaEsperada, anchoTodo, fs) : 0)) * fs * PDF_ALTO_LINEA + sobre;
    const estimar = (fs, altoMini) => c.pasos.reduce((suma, p) => {
        const celdas = [_pdfLineasTexto(p.numero + ' ' + p.accion, widths[0] - 2, fs)];
        if (conEsperado) celdas.push(_pdfLineasTexto(p.esperado || '—', widths[1] - 2, fs));
        celdas.push(_pdfLineasTexto(p.obtenido || '—', widths[conEsperado ? 2 : 1] - 2, fs));
        celdas.push(4);      // la ficha de evidencia: identificador, fecha y quien (puede pasar a dos renglones) y huella
        const h = Math.max(Math.max.apply(null, celdas) * fs * PDF_ALTO_LINEA, altoMini + 2);
        return suma + h + sobre;
    }, 0) + 20 + altoEsperadoCaso(fs);
    const limite = PDF_ALTO_UTIL - 70;
    let alto = estimar(escala[0], 28);
    fsElegida = escala[0];
    for (let i = 1; i < escala.length && alto > limite; i++) { fsElegida = escala[i]; alto = estimar(fsElegida, 24); }
    const mini = fsElegida === escala[0] ? [48, 28] : [40, 24];
    const fs = fsElegida;
    const cab = (conEsperado ? ['PASO Y ACCIÓN', 'ESPERADO', 'OBTENIDO', 'RESULTADO', 'CAPTURA', 'EVIDENCIA (IDENTIFICADOR · FECHA Y HORA · QUIÉN · HUELLA)']
        : ['PASO Y ACCIÓN', 'OBTENIDO', 'RESULTADO', 'CAPTURA', 'EVIDENCIA (IDENTIFICADOR · FECHA Y HORA · QUIÉN · HUELLA)']).map(t => PDF_TEMA.th(t, { fontSize: fs }));
    const filas = c.pasos.map(p => {
        const fila = [PDF_TEMA.td([{ text: p.numero + ' ', bold: true }, { text: p.accion }], { fontSize: fs })];
        if (conEsperado) fila.push(PDF_TEMA.td(p.esperado || '—', { fontSize: fs }));
        fila.push(PDF_TEMA.td(p.obtenido || '—', { fontSize: fs }), _pdfCeldaResultado(p.resultado, fs), _pdfMiniaturaPaso(p, mini[0], mini[1]), _pdfFichaPaso(p, fs));
        return fila;
    });
    const lineaContexto = [];
    lineaContexto.push(c.urs.length ? 'Requisito ' + c.urs.join(', ') : 'Sin requisito vinculado');
    if (c.ra) lineaContexto.push('Riesgo ' + c.ra + (c.nivel ? ' (' + c.nivel + ')' : ''));
    if (c.ejecutor) lineaContexto.push('Ejecutó ' + c.ejecutor);
    if (c.fechaDesde) lineaContexto.push(c.fechaDesde === c.fechaHasta ? 'el ' + c.fechaDesde : 'del ' + c.fechaDesde + ' al ' + c.fechaHasta);
    // Criterios de aceptacion y evidencia esperada del caso (texto plano; los escribe el usuario)
    const partesEsperado = (tam) => {
        const t = [];
        if (criterios.length) t.push({ text: 'Criterios de aceptación:', bold: true }, { text: '\n' + criterios.map(x => '• ' + x).join('\n') });
        if (evidenciaEsperada) t.push({ text: (criterios.length ? '\n' : '') + 'Evidencia esperada: ', bold: true }, { text: evidenciaEsperada });
        return t;
    };
    // El encabezado del caso (titulo y linea de requisito/riesgo/ejecucion) va DENTRO de la tabla como filas de encabezado: asi pdfMake
    // las mantiene pegadas a la primera fila de pasos (keepWithHeaderRows) y las repite si el caso sigue en otra hoja.
    const span = (nodo) => { const fila = [Object.assign({ colSpan: N }, nodo)]; for (let i = 1; i < N; i++) fila.push({}); return fila; };
    const filaTitulo = span({
        columns: [
            { text: c.id + ' · ' + c.nombre, fontSize: PDF_TAM.sub, bold: true, color: PDF_COLOR.secundario, width: '*' },
            { text: c.resultado || 'SIN RESULTADO', fontSize: PDF_TAM.sub, bold: true, color: _pdfColorResultado(c.resultado), width: 'auto', alignment: 'right' }
        ]
    });
    const filaContexto = span(PDF_TEMA.td(lineaContexto.join(' · '), { fontSize: PDF_TAM.chico, color: PDF_COLOR.textoTenue }));
    const filasEncabezado = [filaTitulo, filaContexto];
    if (hayEsperadoCaso) filasEncabezado.push(span(PDF_TEMA.td(partesEsperado(fs), { fontSize: fs, color: PDF_COLOR.texto })));
    let nodo;
    if (pasosOk) {
        const cola = c.ncrs.map(n => span(PDF_TEMA.td([{ text: n.id + ' (' + _pdfEstadoNcr(n).toLowerCase() + '): ', bold: true }].concat(_pdfDetalleNcr(n)), { fontSize: PDF_TAM.tabla, color: PDF_COLOR.texto })));
        nodo = {
            table: { headerRows: filasEncabezado.length + 1, keepWithHeaderRows: 1, widths: widths, body: filasEncabezado.concat([cab], filas, cola), dontBreakRows: true },
            layout: PDF_TEMA.layout(PDF_TEMA.tabla(N).layout),
            margin: [0, 0, 0, 12]
        };
    } else {
        const stack = [
            { text: c.id + ' · ' + c.nombre, fontSize: PDF_TAM.sub, bold: true, color: PDF_COLOR.secundario },
            { text: lineaContexto.join(' · '), fontSize: PDF_TAM.chico, color: PDF_COLOR.textoTenue, margin: [0, 0, 0, 5] }
        ];
        if (hayEsperadoCaso) stack.push({ text: partesEsperado(fs), fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.texto, margin: [0, 0, 0, 5] });
        stack.push({ text: 'Este caso no tiene evidencias registradas.', fontSize: PDF_TAM.cuerpo, italics: true, color: PDF_COLOR.textoSuave });
        nodo = { stack: stack, unbreakable: true, margin: [0, 0, 0, 12] };
    }
    if (opciones.saltoAntes === true) nodo.pageBreak = 'before';
    return nodo;
}

// ---- hoja de una captura ----
// Marco fino de la captura: la imagen entra en `ancho` x `alto` (medidas externas del marco)
function _pdfMarcoImagen(imagen, ancho, alto, evidenciaId) {
    const lay = PDF_TEMA.layout('cajaLiviana');
    const px = lay.paddingLeft(0) + lay.paddingRight(0) + 2 * lay.vLineWidth(0);
    const py = lay.paddingTop(0) + lay.paddingBottom(0) + 2 * lay.hLineWidth(0);
    return {
        table: { widths: [Math.floor(ancho - px)], body: [[{ image: imagen, fit: [Math.floor(ancho - px), Math.floor(alto - py)], alignment: 'center', evidenciaId: evidenciaId }]] },
        layout: lay
    };
}
function _pdfMarcoVacio(texto, ancho, alto) {
    const lay = PDF_TEMA.layout('cajaLiviana');
    const px = lay.paddingLeft(0) + lay.paddingRight(0) + 2 * lay.vLineWidth(0);
    const py = lay.paddingTop(0) + lay.paddingBottom(0) + 2 * lay.hLineWidth(0);
    return {
        table: { widths: [Math.floor(ancho - px)], heights: [Math.floor(alto - py)], body: [[PDF_TEMA.td(texto, { fontSize: PDF_TAM.sub, italics: true, color: PDF_COLOR.textoTenue, alignment: 'center', margin: [0, Math.max(0, Math.round((alto - py) / 2) - 10), 0, 0] })]] },
        layout: lay
    };
}

// Items de la tabla de contexto de una captura: [{ l, v, full }]
function _pdfItemsContexto(c, p) {
    const ev = p.ev;
    const esTabla = ev.type === 'table';
    const items = [];
    items.push({ l: 'Evidencia', v: p.id });
    items.push({ l: 'Caso · paso', v: p.referencia });
    items.push({ l: 'Resultado', v: { text: p.resultado, bold: true, color: _pdfColorResultado(p.resultado) } });
    items.push({ l: 'Fecha y hora', v: _pdfFechaHoraCompleta(p.fecha) || 'Sin fecha' });
    items.push({ l: 'Subida por', v: p.quien || 'No especificado' });
    if (ev.usuarioPrueba || ev.rolPrueba) items.push({ l: 'Usuario / rol', v: [ev.usuarioPrueba, ev.rolPrueba ? '(' + ev.rolPrueba + ')' : ''].filter(Boolean).join(' ') });
    if (ev.operacion) items.push({ l: 'Operación', v: String(ev.operacion), full: true });
    const desc = String(ev.description || '').trim() || (esTabla ? String(ev.title || '').trim() : '');
    items.push({ l: 'Descripción', v: desc || 'Sin descripción', full: true });
    if (ev.criterioRef || ev.testCaseRef) items.push({ l: 'Criterio', v: [ev.testCaseRef, ev.criterioRef ? 'Criterio ' + ev.criterioRef : ''].filter(Boolean).join(' · '), full: true });
    if (p.observacion) items.push({ l: 'Observaciones', v: p.observacion, full: true });
    if (esTabla) {
        items.push({ l: 'Tabla', v: (ev.rows || 0) + ' filas × ' + (ev.cols || 0) + ' columnas' });
    } else {
        const dim = typeof ev.dimensions === 'string' ? ev.dimensions.replace('x', ' x ') + ' px' : (ev.dimensions && ev.dimensions.width ? ev.dimensions.width + ' x ' + ev.dimensions.height + ' px' : '');
        const arch = [dim, ev.size].filter(Boolean).join(' · ');
        if (arch) items.push({ l: 'Archivo', v: arch });
        const exif = _pdfDatosExif(ev.exif);
        if (exif.length) items.push({ l: 'EXIF', v: exif.join(' · '), full: true });
        items.push({ l: 'SHA-256', v: p.huella || 'No disponible: la imagen no estaba al exportar', full: true });
    }
    return items;
}

/**
 * Tabla de contexto de la captura con la letra mas grande del tema que deje el alto dentro de `altoMax`.
 * dos=true: rotulo y valor de a dos por renglon (hoja apaisada); dos=false: un solo par por renglon (al costado de una foto vertical).
 * Devuelve { nodo, alto }.
 */
function _pdfTablaContexto(items, titulo, ancho, dos, altoMax) {
    const nCols = dos ? 4 : 2;
    const layoutNombre = 'media';
    const sobre = _pdfSobreCelda(layoutNombre);
    const lay = PDF_TEMA.layout(layoutNombre);
    const padX = lay.paddingLeft(0) + lay.paddingRight(0);
    const rot = dos ? 78 : 70;
    const armar = (fs) => {
        const filas = [];
        let alto = 0;
        const celdaR = (t) => PDF_TEMA.td(t, { fontSize: fs, bold: true, color: PDF_COLOR.primario });
        const celdaV = (v, extra) => {
            const base = (v && typeof v === 'object' && !Array.isArray(v)) ? Object.assign({}, v) : { text: v };
            return Object.assign(PDF_TEMA.td('', { fontSize: fs }), base, extra || {});
        };
        const textoDe = (v) => (v && typeof v === 'object' ? String(v.text) : String(v));
        const anchoVal = (ancho - 2 * rot - 4 * padX - 5) / 2;
        const anchoCompleto = ancho - rot - 2 * padX - 3;
        const anchoUno = ancho - rot - 2 * padX - 3;
        // titulo
        const cab = [PDF_TEMA.th(titulo, { fontSize: fs, colSpan: nCols })];
        for (let i = 1; i < nCols; i++) cab.push({});
        filas.push(cab);
        alto += fs * PDF_ALTO_LINEA + sobre;
        let pend = null;
        const vaciar = () => {
            if (!pend) return;
            filas.push([celdaR(pend.l), celdaV(pend.v, { colSpan: 3 }), {}, {}]);
            alto += _pdfLineasTexto(textoDe(pend.v), anchoCompleto, fs) * fs * PDF_ALTO_LINEA + sobre;
            pend = null;
        };
        items.forEach(it => {
            if (!dos) {
                filas.push([celdaR(it.l), celdaV(it.v)]);
                alto += _pdfLineasTexto(textoDe(it.v), anchoUno, fs) * fs * PDF_ALTO_LINEA + sobre;
            } else if (it.full) {
                vaciar();
                filas.push([celdaR(it.l), celdaV(it.v, { colSpan: 3 }), {}, {}]);
                alto += _pdfLineasTexto(textoDe(it.v), anchoCompleto, fs) * fs * PDF_ALTO_LINEA + sobre;
            } else if (pend) {
                filas.push([celdaR(pend.l), celdaV(pend.v), celdaR(it.l), celdaV(it.v)]);
                alto += Math.max(_pdfLineasTexto(textoDe(pend.v), anchoVal, fs), _pdfLineasTexto(textoDe(it.v), anchoVal, fs)) * fs * PDF_ALTO_LINEA + sobre;
                pend = null;
            } else pend = it;
        });
        vaciar();
        const widths = dos ? [rot, '*', rot, '*'] : [rot, '*'];
        return { nodo: { table: { widths: widths, body: filas, dontBreakRows: true }, layout: lay }, alto: alto };
    };
    let r = null;
    for (let i = 0; i < PDF_ESCALA_LETRA.length; i++) {
        r = armar(PDF_ESCALA_LETRA[i]);
        if (r.alto <= altoMax) break;
    }
    return r;
}

/**
 * Hoja de una captura: toda en UNA hoja. Apaisada: migas, tabla de contexto arriba y la imagen debajo, ajustada al alto que queda.
 * Vertical (foto del celular): la imagen a la izquierda ajustada por alto y la tabla de contexto al costado.
 */
function _pdfHojaCaptura(c, p, contextInfo) {
    const ev = p.ev;
    const migas = `${_pdfRecortar(contextInfo.projectName || '', 25)} | ${_pdfRecortar(contextInfo.protocol || '', 25)} | ${_pdfRecortar(contextInfo.section || '', 20)} | ${_pdfRecortar(c.id + ' ' + c.nombre, 40)} | Paso ${p.numero}`;
    const nodoMigas = _pdfLineaMigas(migas, { id: p.ancla, pageBreak: 'before' });
    const altoMigas = PDF_TAM.micro * 1.2 + 6;
    const titulo = c.id + ' · PASO ' + p.numero;
    const items = _pdfItemsContexto(c, p);
    const seguridad = 8;
    const vertical = _pdfEsVertical(ev);
    if (vertical) {
        const dm = _pdfDimsImagen(ev) || { w: 9, h: 16 };
        const altoCaja = PDF_ALTO_UTIL - altoMigas - seguridad;
        const lay = PDF_TEMA.layout('cajaLiviana');
        const px = lay.paddingLeft(0) + lay.paddingRight(0) + 2 * lay.vLineWidth(0);
        const py = lay.paddingTop(0) + lay.paddingBottom(0) + 2 * lay.hLineWidth(0);
        const anchoImg = Math.max(150, Math.min(300, Math.round((altoCaja - py) * dm.w / dm.h) + px));
        const gap = 14;
        const anchoTabla = PDF_ANCHO_UTIL - anchoImg - gap;
        const tabla = _pdfTablaContexto(items, titulo, anchoTabla, false, altoCaja);
        return [
            nodoMigas,
            { columns: [{ width: anchoImg, stack: [_pdfMarcoImagen(ev.image, anchoImg, altoCaja, p.id)] }, { width: '*', stack: [tabla.nodo] }], columnGap: gap }
        ];
    }
    const tabla = _pdfTablaContexto(items, titulo, PDF_ANCHO_UTIL, true, Math.round(PDF_ALTO_UTIL * 0.45));
    const altoImg = Math.max(120, PDF_ALTO_UTIL - altoMigas - tabla.alto - 8 - seguridad);
    const cuerpo = ev.type === 'table'
        ? (ev.tableData && Array.isArray(ev.tableData) ? buildPDFTableFromData(ev.tableData, ev.hasHeader) : { text: 'Datos de tabla no disponibles', fontSize: PDF_TAM.sub, italics: true, color: PDF_COLOR.textoTenue })
        : (ev.image ? _pdfMarcoImagen(ev.image, PDF_ANCHO_UTIL, altoImg, p.id) : _pdfMarcoVacio('Imagen no disponible', PDF_ANCHO_UTIL, altoImg));
    return [nodoMigas, Object.assign(tabla.nodo, { margin: [0, 0, 0, 8] }), cuerpo];
}

/** Bloque de un caso (los casos van seguidos en la hoja; el primero abre hoja con `saltoAntes`). */
function _pdfSeccionCaso(c, contextInfo, o) {
    return [_pdfBloqueCaso(c, o)];
}

/**
 * Hojas de captura grande (una por hoja) de varios casos, una detras de otra. Van JUNTAS despues de las tablas de los casos
 * (no entre un caso y el siguiente) para no cortar la lectura de los casos; la ficha de cada paso enlaza a su hoja.
 * `lista`: [{ caso, contextInfo }].
 */
function _pdfHojasCaptura(lista) {
    const out = [];
    lista.forEach(it => it.caso.pasos.forEach(p => out.push(..._pdfHojaCaptura(it.caso, p, it.contextInfo))));
    return out;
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
            text: `${validEvidences.length} evidencia${validEvidences.length !== 1 ? 's' : ''} | Estado: ${test.finalized ? 'FINALIZADA' : 'EN PROGRESO'} | Resultado: ${_pdfResultadoTexto(test.resultado)}`,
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



/**
 * Construir página de conclusión de prueba individual
 */
function buildTestConclusionPage(test, contextInfo, includeTraceability = true, isLastTest = false) {
    // Fecha y hora de finalización: las que guardó la aplicación (finalizedDate); sin dato, «—» (nunca la fecha de exportar)
    const finalizationDate = _pdfFechaFinalizacion(test);
    const fecha = finalizationDate ? finalizationDate.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' }) : '—';
    const hora = finalizationDate ? finalizationDate.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : '—';

    const content = [
        ..._pdfAperturaHoja(_pdfMigasCarpeta(contextInfo), `CONCLUSIÓN DE PRUEBA: ${test.name}`),
        _pdfCajaTexto(test.conclusion || 'Sin conclusión registrada', { margin: [0, 0, 0, includeTraceability ? 14 : 0] })
    ];

    // TRAZABILIDAD (solo si se solicita)
    if (includeTraceability) {
        const r = _pdfResultadoTexto(test.resultado);
        content.push(
            PDF_TEMA.h2('TRAZABILIDAD DE FINALIZACIÓN', { margenSuperior: 4 }),
            _pdfCajaDatos([
                ['Resultado de la prueba:', r, _pdfColorResultado(test.resultado)],
                ['Fecha de finalización:', fecha],
                ['Hora de finalización:', hora],
                ['Ejecutor:', test.executor || contextInfo.executorGlobal || 'No especificado']
            ])
        );
    }

    return content;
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
            documentCode: _pdfCodigoCarpeta(group, protocol, sessionData.groups),
            executorGlobal: sessionData.executor || 'No especificado'
        };

        // Calcular estadísticas globales
        const globalStats = calculateFolderStats(testsInFolder);

        // Casos, huellas de las capturas y vinculo con las NCR (informe de pruebas ejecutadas)
        const huellas = await _pdfHuellasEvidencias(testsInFolder);
        const { casos, ncr } = _pdfArmarCasos(testsInFolder, { idsEv: _pdfIdentificadoresEv(sessionData.tests, sessionData.groups), grupos: sessionData.groups, todas: sessionData.tests, huellas, packageDocs: sessionData.packageDocs, executorGlobal: contextInfo.executorGlobal });

        // Construir contenido del PDF
        const content = [];

        // 1. PORTADA
        content.push(...buildFolderCoverPage(group, testsInFolder, contextInfo, globalStats));

        // 2. DICTAMEN Y TRAZABILIDAD DE LA CARPETA
        content.push(..._pdfHojaDictamen(casos, ncr, huellas, _pdfMigasCarpeta(contextInfo, group.name), 'DICTAMEN DE LA CARPETA', await _pdfProtocolosDelInforme(sessionData, testsInFolder)));

        // 3. ÍNDICE JERÁRQUICO
        content.push(...buildFolderIndexPage(testsInFolder, group, contextInfo));

        // 4. EVIDENCIAS Y CONCLUSIONES POR PRUEBA: los casos van seguidos; las hojas de captura, juntas al final de la carpeta
        const hojasCaptura = [];
        let abreHoja = true;
        for (let testIdx = 0; testIdx < testsInFolder.length; testIdx++) {
            const test = testsInFolder[testIdx];

            // EL CASO: tabla de pasos (los ids de las hojas de captura son únicos por prueba y paso)
            const ctxTest = { ...contextInfo, testCode: test.name };
            content.push(..._pdfSeccionCaso(casos[testIdx], ctxTest, { saltoAntes: abreHoja }));
            hojasCaptura.push({ caso: casos[testIdx], contextInfo: ctxTest });
            abreHoja = false;
        }

        // CONCLUSIÓN Y TRAZABILIDAD DE CADA PRUEBA FINALIZADA (después de los casos, para que estos queden seguidos)
        testsInFolder.filter(t => t.finalized).forEach((test, i, fin) => {
            content.push(...buildTestConclusionPage(test, contextInfo, true, i === fin.length - 1));
        });

        // HOJAS DE CAPTURA (una por hoja), juntas después de los casos
        content.push(..._pdfHojasCaptura(hojasCaptura));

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
 * Totales por resultado de una lista de PRUEBAS, con la misma normalizacion que el dictamen. Una prueba sin resultado (o con un
 * valor que no se reconoce) cuenta en `sinResultado`: no suma como aprobada.
 */
function _pdfEstadisticasPruebas(tests) {
    const st = { pasa: 0, noPasa: 0, pasaObs: 0, noAplica: 0, sinResultado: 0 };
    (tests || []).forEach(t => {
        const r = _pdfResultadoNorm(t && t.resultado);
        if (r === 'PASA') st.pasa++;
        else if (r === 'NO PASA') st.noPasa++;
        else if (r === 'PASA CON OBSERVACIONES') st.pasaObs++;
        else if (r === 'NO APLICA') st.noAplica++;
        else st.sinResultado++;
    });
    return st;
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
        sinResultado: 0,
        totalTests: testsInFolder.length,
        testsFinalized: testsInFolder.filter(t => t.finalized).length
    };

    testsInFolder.forEach(test => {
        const validEvidences = test.evidences.filter(e => !e.isEmpty);

        globalStats.total += validEvidences.length;
        const resDe = (e) => _pdfResultadoNorm(e.resultado);
        globalStats.pasa += validEvidences.filter(e => resDe(e) === 'PASA').length;
        globalStats.noPasa += validEvidences.filter(e => resDe(e) === 'NO PASA').length;
        globalStats.pasaObs += validEvidences.filter(e => resDe(e) === 'PASA CON OBSERVACIONES').length;
        globalStats.noAplica += validEvidences.filter(e => resDe(e) === 'NO APLICA').length;
        globalStats.sinResultado += validEvidences.filter(e => resDe(e) === '').length;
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
    // Empresa: la de la ficha del proyecto (ver datosDelInformeDesdeElProyecto); si no hay dato no se muestra ninguna.
    const empresa = ((exportData && exportData.empresa) || '').toString().trim();
    const executor = projectData.executor || 'No especificado';

    // Estado real: FINALIZADO solo si todas las pruebas del protocolo estan finalizadas; sin pruebas no se muestra estado.
    const _pruebas = projectData.tests || [];
    const estadoTexto = _pruebas.length === 0 ? '' : (_pruebas.every(t => t.finalized) ? 'FINALIZADO' : 'EN PROGRESO');
    const estadoColor = estadoTexto === 'FINALIZADO' ? PDF_COLOR.ok : PDF_COLOR.aviso;

    // Fecha de finalizacion (la mas reciente de las pruebas); sin ninguna guardada, «—» (nunca la fecha de exportar)
    let fechaFinalizacion = null;
    const fechas = (projectData.tests || []).map(_pdfFechaFinalizacion).filter(Boolean);
    if (fechas.length > 0) fechaFinalizacion = new Date(Math.max(...fechas));

    // Si no todo esta finalizado no hay "fecha de finalizacion": se muestra la de emision.
    if (estadoTexto !== 'FINALIZADO') fechaFinalizacion = new Date();
    const etiquetaFecha = estadoTexto === 'FINALIZADO' ? 'Fecha de finalización' : 'Fecha de emisión';
    const fechaStr = fechaFinalizacion ? fechaFinalizacion.toLocaleDateString('es-AR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric'
    }) : '—';

    // Código del documento (el del informe del protocolo, ver datosDelInformeDesdeElProyecto)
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
    const duracionDias = _pdfDuracionDias(exportData.fechaInicio, exportData.fechaFin);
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
            { l: 'DURACIÓN', v: duracionDias }
        ]),

        // RESULTADOS por prueba, con barras
        _pdfTablaResultados(_pdfFilasResultados({
            pasa: globalStats.pasa, pasaObs: globalStats.pasaObs, noPasa: globalStats.noPasa, noAplica: globalStats.noAplica || 0, sinResultado: globalStats.sinResultado || 0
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
            const r = _pdfResultadoNorm(t.resultado);
            if (r === 'PASA') fOk++;
            else if (r === 'PASA CON OBSERVACIONES') { fOk++; fObs++; }
            else if (r === 'NO PASA') fFail++;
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

    // HOJA 2 - Metodologia + Alcance + Equipo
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
                text: `${pluralEv(validEvidences.length)} | ${test.finalized ? 'Finalizada' : 'En progreso'} | ${_pdfResultadoTexto(test.resultado)}`,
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
            const resultado = _pdfResultadoTexto(test.resultado);
            return [
                PDF_TEMA.td((idx + 1).toString(), { alignment: 'center' }),
                PDF_TEMA.td(_pdfRecortar(test.name, 55)),
                PDF_TEMA.td(test.evidences.filter(e => !e.isEmpty).length.toString(), { alignment: 'center' }),
                PDF_TEMA.td(test.finalized ? 'Finalizada' : 'En progreso', { alignment: 'center', color: test.finalized ? PDF_COLOR.ok : PDF_COLOR.aviso }),
                PDF_TEMA.td(resultado, { alignment: 'center', bold: true, color: _pdfColorResultado(test.resultado) })
            ];
        });
        content.push(_pdfTabla([
            { t: '#', w: 30, alineacion: 'center' }, { t: 'PRUEBA', w: '*' }, { t: 'EVIDENCIAS', w: 70, alineacion: 'center' },
            { t: 'ESTADO', w: 90, alineacion: 'center' }, { t: 'RESULTADO', w: 130, alineacion: 'center' }
        ], filas, { margen: [0, 0, 0, 0] }));
    }

    return content;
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

function buildProjectConclusionPage(projectData, titulo) {
    const resultado = _pdfResultadoTexto(projectData.resultado);
    const _fechaCierre = projectData.finalizedDate ? new Date(projectData.finalizedDate) : null;
    const _hayFechaCierre = !!_fechaCierre && !isNaN(_fechaCierre);

    return [
        ..._pdfTituloHoja(titulo || 'CONCLUSIÓN FINAL DEL PROYECTO'),

        // Resultado final: banda llena del color del resultado
        {
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: 'RESULTADO FINAL', fontSize: PDF_TAM.cuerpo, color: PDF_COLOR.blanco, alignment: 'center', margin: [0, 0, 0, 4] },
                        { text: resultado, fontSize: PDF_TAM.kpi, bold: true, color: PDF_COLOR.blanco, alignment: 'center' }
                    ],
                    fillColor: _pdfColorResultado(projectData.resultado),
                    border: [false, false, false, false]
                }]]
            },
            layout: PDF_TEMA.layout('banda'),
            margin: [0, 0, 0, 12]
        },

        // Caja de conclusion
        PDF_TEMA.h2('DICTAMEN', { margenSuperior: 0 }),
        _pdfCajaTexto(projectData.conclusion),

        // Fecha de finalización (solo si el cierre la guardó)
        ...(_hayFechaCierre ? [{
            text: `Fecha de cierre: ${_fechaCierre.toLocaleDateString('es-AR', { day: '2-digit', month: 'long', year: 'numeric' })}`,
            fontSize: PDF_TAM.tabla,
            color: PDF_COLOR.textoTenue,
            alignment: 'right',
            margin: [0, 5, 0, 0]
        }] : [])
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
                            // Marca blanca: solo el nombre de la marca blanca (sin producto ni DRP).
                            if (_pdfMarcaBlanca.activa) return _pdfMarcaBlanca.nombre || '—';
                            if (typeof ConfigStore !== 'undefined') {
                                var _cfg = ConfigStore.load();
                                if (_cfg.organizacion && _cfg.organizacion.nombre) {
                                    return _cfg.organizacion.nombre + ' — Alfa ' + (typeof APP_VERSION !== 'undefined' ? APP_VERSION : '');
                                }
                            }
                            return 'Alfa ' + (typeof APP_VERSION !== 'undefined' ? APP_VERSION : 'v3.0');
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

// Pruebas que no estan en ninguna carpeta existente: ni el informe PDF ni el AEX las incluyen (salen por carpeta/protocolo).
function _pdfPruebasSinCarpeta(pruebas, carpetas) {
    const ids = new Set((carpetas || []).map(g => g.id));
    return (pruebas || []).filter(t => !t.groupId || !ids.has(t.groupId));
}

// Aviso previo a exportar: si hay pruebas sin carpeta, dice cuantas y cuales (maximo 5 codigos) y pregunta. true = seguir.
// Los codigos vienen de datos del usuario: se escapan (el dialogo inserta HTML).
async function _pdfAvisarPruebasSinCarpeta(pruebas, carpetas) {
    const sin = _pdfPruebasSinCarpeta(pruebas, carpetas);
    if (!sin.length) return true;
    const esc = (x) => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    const cod = sin.map(t => String(t.tcId || t.name || t.id || '(sin código)').trim());
    const lista = cod.slice(0, 5).map(esc).join(', ') + (cod.length > 5 ? ' y ' + (cod.length - 5) + ' más' : '');
    const msg = 'Hay ' + sin.length + (sin.length === 1 ? ' prueba sin carpeta que no va a salir' : ' pruebas sin carpeta que no van a salir') + ' en el informe: ' + lista + '. ¿Exportar igual?';
    if (typeof drpConfirm !== 'function') return true;
    return await drpConfirm(msg, 'Pruebas sin carpeta', 'warning', { okLabel: 'Exportar igual', cancelLabel: 'Cancelar' });
}

/**
 * Datos del informe de ejecución de un protocolo, tomados de lo que el proyecto ya tiene. No lee el DOM ni escribe nada:
 * todo sale de `estado` (la forma de estadoVivoDelProyecto(): systemInfo, executor, protocols, groups, tests, packageDocs, projectData).
 * Devuelve { ok:true, datos, cierre } o { ok:false, faltantes:[{ dato, origen }] }; nunca inventa ni rellena un dato que falta.
 *   código      informe IIQ/IOQ/IPQ del paquete (document.code) o, si no está, el del protocolo (PIQ/POQ/PPQ -> IIQ/IOQ/IPQ)
 *   versión     ficha: versionSistema; si no, package.systemVersion del protocolo cargado
 *   empresa     ficha: cliente; si no, empresa
 *   GAMP        HLRA: document.gampCategory (si no, ficha: categoriaGamp)
 *   criticidad  HLRA: sección «Resultado IRO» (nivel y valor del IRO)
 *   marco       VP: document.normativeFramework
 *   alcance     VP: sección ALCANCE (lo incluido)
 *   fechas      primera captura y última captura o cierre de las pruebas del protocolo (hora de Argentina)
 *   ejecutor    ficha: ejecutor (si no, el único ejecutor de las evidencias); revisor/aprobador: ficha, si no el personal generado (firmantes e involucrados, GET /personal)
 *   cierre      conclusión y resultado con que se finalizó el protocolo (o el proyecto, si no hay protocolos)
 */
function datosDelInformeDesdeElProyecto(protocolId, estado, personal) {
    const E = estado || {};
    const si = E.systemInfo || {};
    const protocolos = Array.isArray(E.protocols) ? E.protocols : [];
    const grupos = Array.isArray(E.groups) ? E.groups : [];
    const todas = Array.isArray(E.tests) ? E.tests : [];
    const docs = Array.isArray(E.packageDocs) ? E.packageDocs : [];
    const txt = (v) => (v === undefined || v === null) ? '' : String(v).trim();
    const faltantes = [];
    const falta = (dato, origen) => { if (!faltantes.some(f => f.dato === dato)) faltantes.push({ dato, origen }); };
    const docsDe = (tipo) => docs.filter(d => d && String(d.type || (d.data && d.data.type) || '').toUpperCase() === tipo && d.data && typeof d.data === 'object');
    const docDe = (tipo, codigo) => { const l = docsDe(tipo); const e = (codigo && l.find(d => (d.data.document || {}).code === codigo)) || l[0]; return e ? e.data : null; };
    const secciones = (doc) => (doc && Array.isArray(doc.secciones)) ? doc.secciones.filter(Boolean) : [];

    const prot = protocolId ? (protocolos.find(p => p && p.id === protocolId) || null) : null;
    if (protocolId && !prot) falta('Protocolo', 'el árbol del proyecto: el protocolo elegido ya no existe');
    const gids = new Set(prot ? grupos.filter(g => g && g.protocolId === prot.id).map(g => g.id) : grupos.map(g => g && g.id));
    const pruebas = prot ? todas.filter(t => t && gids.has(t.groupId)) : todas.filter(Boolean);
    if (!pruebas.length) falta('Pruebas ejecutadas', 'las carpetas y pruebas del protocolo, en el árbol del proyecto');

    // Tipo de calificación del protocolo (IQ, OQ o PQ)
    let fase = null;
    if (prot) {
        const m = /^P?(IQ|OQ|PQ)$/i.exec(txt(prot.type)) || /^P(IQ|OQ|PQ)-/i.exec(txt(prot.code));
        if (m) fase = m[1].toUpperCase();
    }
    const docProt = fase ? docDe('P' + fase, prot.code) : null;
    const informe = fase ? docDe('I' + fase) : null;

    // Código del informe
    let documentCode = txt(informe && informe.document && informe.document.code);
    if (!documentCode && prot && /^P(?=[A-Z]{2}-)/.test(txt(prot.code))) documentCode = txt(prot.code).replace(/^P(?=[A-Z]{2}-)/, 'I');
    if (!documentCode) falta('Código del informe', 'el informe de calificación (IIQ, IOQ o IPQ) del paquete, o el código del protocolo (PIQ, POQ o PPQ)');

    const version = txt(si.versionSistema) || txt(docProt && docProt.package && docProt.package.systemVersion);
    if (!version) falta('Versión del sistema', 'la ficha del proyecto, campo «Versión del sistema»');
    const empresa = txt(si.cliente) || txt(si.empresa);
    if (!empresa) falta('Empresa', 'la ficha del proyecto, campo «Cliente» o «Empresa»');

    // HLRA: categoría GAMP y criticidad
    const hlra = docDe('HLRA');
    let gampCategory = '';
    const mg = /GAMP\s*([1345])\b/i.exec(txt(hlra && hlra.document && hlra.document.gampCategory)) || /^\s*(?:categor[ií]a\s*)?([1345])\b/i.exec(txt(hlra && hlra.document && hlra.document.gampCategory));
    if (mg) gampCategory = mg[1];
    else { const mf = /[1345]/.exec(txt(si.categoriaGamp)); if (mf) gampCategory = mf[0]; }
    if (!gampCategory) falta('Categoría GAMP', 'el análisis de criticidad de alto nivel (HLRA), campo «Categoría GAMP», o la ficha del proyecto');
    let criticidad = '';
    const caja = secciones(hlra).find(x => x.tipo === 'box-resultado-rai' && txt(x.nivel));
    if (caja) {
        const nivel = txt(caja.nivel).toLowerCase().replace(/(^|[\s-])(\S)/g, (_m, a, b) => a + b.toUpperCase());
        const mi = /=\s*(\d+)\s*$/.exec(txt(caja.calculo));
        criticidad = nivel + (mi ? ' (IRO ' + mi[1] + ')' : '');
    }
    if (!criticidad) falta('Criticidad GxP', 'el análisis de criticidad de alto nivel (HLRA), sección «Resultado IRO»');

    // VP: marco regulatorio y alcance
    const vp = docDe('VP');
    const marcoRegulatorio = txt(vp && vp.document && vp.document.normativeFramework);
    if (!marcoRegulatorio) falta('Marco regulatorio', 'el plan de validación (VP), campo «Marco normativo» de la cabecera');
    let alcance = '';
    const norm = (x) => txt(x).toLowerCase();
    const secAlc = secciones(vp).find(x => x.tipo === 'lista-incluido-excluido' && /^alcance\b/.test(norm(x.titulo)) && Array.isArray(x.incluido) && x.incluido.some(i => txt(i)))
        || secciones(vp).find(x => x.tipo === 'texto' && /^alcance\b/.test(norm(x.titulo)) && txt(x.contenido));
    if (secAlc) alcance = Array.isArray(secAlc.incluido) ? secAlc.incluido.map(txt).filter(Boolean).join('\n') : txt(secAlc.contenido);
    if (!alcance) falta('Alcance', 'el plan de validación (VP), sección «Alcance», lo incluido en el plan');

    // Fechas (día en hora de Argentina, sin horario de verano: UTC-3)
    const ms = (v) => { if (!v) return NaN; const d = new Date(v); return d.getTime(); };
    const capturas = [], cierres = [];
    pruebas.forEach(t => {
        (t.evidences || []).forEach(ev => { if (ev && !ev.isEmpty) { const m = ms(ev.captureTimestamp); if (!isNaN(m)) capturas.push(m); } });
        const f = ms(t.finalizedDate); if (!isNaN(f)) cierres.push(f);
    });
    const dia = (m) => new Date(m - 3 * 3600 * 1000).toISOString().slice(0, 10);
    const inicios = capturas.length ? capturas : cierres;
    let fechaInicio = '', fechaFin = '';
    if (inicios.length) {
        fechaInicio = dia(inicios.reduce((a, b) => Math.min(a, b)));
        fechaFin = dia(capturas.concat(cierres).reduce((a, b) => Math.max(a, b)));
    } else falta('Fechas de inicio y de fin', 'la fecha de captura de las evidencias y la de cierre de las pruebas del protocolo');

    // Personas
    let ejecutor = txt(E.executor);
    if (!ejecutor) {
        const nombres = new Set();
        pruebas.forEach(t => (t.evidences || []).forEach(ev => { const n = txt((ev && ev.executor) || t.executor); if (n) nombres.add(n); }));
        if (nombres.size === 1) ejecutor = [...nombres][0];
    }
    if (!ejecutor) falta('Ejecutor', 'la ficha del proyecto, campo «Ejecutor»');
    // Fuente unica del personal: el registro generado (firmantes sellados + involucrados confirmados, GET /personal), que el
    // llamador consulta y pasa en `personal`. `undefined` (no se paso) = camino anterior: el registro PEOPLE escrito a mano.
    // `null` = se pidio y no se pudo consultar: sin personas, nunca se cae a una lista vieja.
    const _delRegistro = (personal && typeof personal === 'object')
        ? [].concat((Array.isArray(personal.firmantes) ? personal.firmantes : []).map(f => ({ nombre: f && f.nombre, rol: Array.isArray(f && f.roles) ? f.roles.join(', ') : '' })),
                    (Array.isArray(personal.involucrados) ? personal.involucrados : []).map(f => ({ nombre: f && f.nombre, rol: f && f.rol })))
        : [];
    const personas = (personal === undefined
        ? [].concat(...docsDe('PEOPLE').map(d => Array.isArray(d.data.personas) ? d.data.personas : []))
        : _delRegistro).filter(x => x && txt(x.nombre));
    const unica = (re, excluir) => { const c = personas.filter(x => re.test(txt(x.rol)) && !(excluir && excluir.test(txt(x.rol)))); return c.length === 1 ? txt(c[0].nombre) : ''; };
    const revisor = txt(si.revisor) || unica(/revis/i);
    const aprobador = txt(si.aprobador) || unica(/aprob/i, /elabor|ejecut/i);

    // Cierre: la conclusión con que se finalizó el protocolo (o el proyecto, si el informe abarca todo)
    let cierre = null;
    if (prot) {
        if (!prot.finalized || !txt(prot.conclusion) || !txt(prot.resultado)) falta('Cierre del protocolo ' + txt(prot.code), 'el cierre del protocolo ' + txt(prot.code) + ' (hay que finalizarlo, con su conclusión y su resultado)');
        else cierre = { alcance: 'protocolo', conclusion: txt(prot.conclusion), resultado: txt(prot.resultado), finalizedDate: prot.finalizedDate || '' };
    } else {
        const pd = E.projectData || {};
        if (!pd.finalized || !txt(pd.conclusion) || !txt(pd.resultado)) falta('Cierre del proyecto', 'el cierre del proyecto (hay que finalizarlo, con su conclusión y su resultado)');
        else cierre = { alcance: 'proyecto', conclusion: txt(pd.conclusion), resultado: txt(pd.resultado), finalizedDate: pd.finalizedDate || '' };
    }

    if (faltantes.length) return { ok: false, faltantes };
    return { ok: true, datos: { documentCode, version, empresa, gampCategory, criticidad, marcoRegulatorio, fechaInicio, fechaFin, alcance, ejecutor, revisor, aprobador }, cierre };
}

// Texto del aviso con los datos que faltan (el diálogo inserta HTML: todo se escapa).
function _pdfMensajeFaltantes(faltantes) {
    const esc = (x) => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    return 'No se puede armar el informe porque al proyecto le faltan datos. Cargalos donde corresponde y volvé a exportar.<br><br>' +
        faltantes.map(f => '&bull; <b>' + esc(f.dato) + '</b>. Origen: ' + esc(f.origen) + '.').join('<br>');
}

async function exportProject() {
    try {
    //         console.log('=== EXPORTAR PROYECTO COMPLETO ===');

        // Un PDF por protocolo (uno de IQ, otro de OQ): se elige cuál. La portada, el resumen y el cuerpo salen de ESE protocolo.
        const _pidSel = (typeof window.elegirProtocolo === 'function') ? await window.elegirProtocolo('¿De qué protocolo es el PDF?') : null;
        if (typeof window.elegirProtocolo === 'function' && !_pidSel) return null; // canceló la elección
        if (_pidSel && typeof window.setProtocoloActivo === 'function') window.setProtocoloActivo(_pidSel);

        // Los datos del informe salen de lo que el proyecto ya tiene (fichas, HLRA, VP, protocolo y su cierre): no se piden.
        // Si falta alguno se avisa cuál y de dónde debería salir, y no se exporta.
        if (typeof estadoVivoDelProyecto !== 'function') throw new Error('No hay datos del proyecto');
        // Personal (firmantes e involucrados) de la misma fuente que la pantalla y el libro; sin consulta, queda lo anterior.
        let _personalInforme;   // undefined = no se pudo consultar: queda el camino anterior (registro PEOPLE)
        try {
            const _pid = (window.ValidationSuite && window.ValidationSuite.projects && window.ValidationSuite.projects.getActiveId) ? window.ValidationSuite.projects.getActiveId() : null;
            if (_pid) {
                const _r = await fetch('/api/projects/' + encodeURIComponent(_pid) + '/personal', { credentials: 'same-origin' });
                const _j = _r.ok ? await _r.json() : null;
                if (_j && _j.ok === true && _j.disponible === true) _personalInforme = { firmantes: _j.firmantes || [], involucrados: _j.involucrados || [] };   // Firmas sin respuesta = no se sabe quien firmo: queda lo anterior
            }
        } catch (_) { _personalInforme = undefined; }
        const _resInforme = datosDelInformeDesdeElProyecto(_pidSel, estadoVivoDelProyecto(), _personalInforme);
        if (!_resInforme.ok) {
            await drpAlert(_pdfMensajeFaltantes(_resInforme.faltantes), 'Faltan datos para exportar', 'warning');
            return null;
        }
        const exportData = _resInforme.datos;

        // Pruebas sin carpeta no salen en el informe: se avisa antes de armar nada (con los datos vivos de la pantalla).
        {
            const _vivo = estadoVivoDelProyecto();
            if (!await _pdfAvisarPruebasSinCarpeta(_vivo.tests, _vivo.groups)) return null;
        }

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
        const statsPruebas = _pdfEstadisticasPruebas(allTests);
        const statsTotalEv = allTests.reduce((n, t) => n + t.evidences.filter(e => !e.isEmpty).length, 0);
        const globalStats = {
            totalGroups: sessionData.groups?.length || 0,
            totalTests: allTests.length,
            totalEvidences: statsTotalEv,
            // Stats a nivel de PRUEBA
            pasa: statsPruebas.pasa,
            noPasa: statsPruebas.noPasa,
            pasaObs: statsPruebas.pasaObs,
            noAplica: statsPruebas.noAplica,
            sinResultado: statsPruebas.sinResultado
        };

        // 4. CARPETAS CON SUS TESTS Y EVIDENCIAS
        const folders = sessionData.groups || [];

        // Generar hash SHA-256 del proyecto completo
        // Hash removido - no aporta valor defendible en auditoría

        await _pdfAsegurarLogo();

        // Imagenes de todas las pruebas, huellas de las capturas y vinculo con las NCR (informe de pruebas ejecutadas)
        for (const t of allTests) {
            for (const evidence of t.evidences.filter(e => !e.isEmpty)) {
                evidence.image = await loadEvidenceImage(t, evidence);
            }
        }
        const huellas = await _pdfHuellasEvidencias(allTests);
        const armado = _pdfArmarCasos(allTests, { idsEv: _pdfIdentificadoresEv(sessionData.tests, sessionData.groups), grupos: sessionData.groups, todas: sessionData.tests, huellas, packageDocs: sessionData.packageDocs, executorGlobal: exportData.ejecutor });
        const casoDe = new Map(allTests.map((t, i) => [t, armado.casos[i]]));
        const nombreSistemaPdf = sessionData.systemInfo?.nombreSistema || 'Sin nombre';

        // CONTENIDO DEL PDF: cada hoja abre con su propio salto; _pdfLimpiarSaltos junta los que quedan pegados
        const content = [];

        // 1. PORTADA
        content.push(...buildProjectCoverPage(sessionData, globalStats, exportData));

        // 1.5 DICTAMEN Y TRAZABILIDAD DE REQUISITOS
        content.push(..._pdfHojaDictamen(armado.casos, armado.ncr, huellas, `Proyecto: ${_pdfRecortar(nombreSistemaPdf, 40)}`, 'DICTAMEN Y TRAZABILIDAD', await _pdfProtocolosDelInforme(sessionData, allTests)));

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

            // 4.2 TESTS DE LA CARPETA: los casos van seguidos; conclusiones y hojas de captura después
            const hojasCaptura = [];
            let abreHoja = true;
            for (let testIdx = 0; testIdx < testsInFolder.length; testIdx++) {
                const test = testsInFolder[testIdx];

                // Contexto específico del test
                const contextInfo = {
                    ...folderContextInfo,
                    testCode: test.name,
                    section: folder.name
                };

                // 4.2.1 EL CASO: tabla de pasos
                content.push(..._pdfSeccionCaso(casoDe.get(test), contextInfo, { saltoAntes: abreHoja }));
                hojasCaptura.push({ caso: casoDe.get(test), contextInfo });
                abreHoja = false;
            }

            // 4.2.3 CONCLUSIÓN DE CADA TEST (si está finalizado)
            testsInFolder.forEach(test => {
                if (test.finalized && test.conclusion) {
                    content.push(...buildTestConclusionPage(test, { ...folderContextInfo, testCode: test.name, section: folder.name }, false, true));
                }
            });

            // 4.2.4 HOJAS DE CAPTURA (una por hoja), juntas después de los casos
            content.push(..._pdfHojasCaptura(hojasCaptura));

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

        // 5.5 CONCLUSIÓN DEL CIERRE: la del protocolo con la que se finalizó (o la del proyecto si no hay protocolos)
        if (_resInforme.cierre) content.push(...buildProjectConclusionPage(_resInforme.cierre, _resInforme.cierre.alcance === 'protocolo' ? 'CONCLUSIÓN DEL CIERRE DEL PROTOCOLO' : 'CONCLUSIÓN FINAL DEL PROYECTO'));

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
