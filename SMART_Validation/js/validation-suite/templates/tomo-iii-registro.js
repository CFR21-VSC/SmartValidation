/* ====================================================================
   VALIDATION SUITE — TEMPLATE «TOMO III · REGISTRO DE EVIDENCIAS ORIGINALES»
   PDF formal que acompana al ZIP del Tomo III (core/tomo-iii.js). Reemplaza al README de texto plano.
   Se dibuja con el motor comun (VS.renderDocument): portada, pagina 2 (control de cambios y matriz con quien lo genero y
   cuando) y encabezado/pie del tema. El contenido llega ya calculado en secciones[0].manifest (el mismo que se escribe en
   MANIFEST.json); aqui no se calcula ni se inventa nada: lo que falta dice «No informado».

   Secciones: ALCANCE · ARCHIVOS POR CASO DE PRUEBA · EVIDENCIAS NO INCLUIDAS · COMO VERIFICAR UNA HUELLA.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    if (!VS || !VS.tema || !VS.registerRenderer) {
        console.error('[tomo-iii-registro.js] ValidationSuite o el tema no estan cargados');
        return;
    }
    const T = VS.tema;
    const TC = T.color;
    const TS = T.tamano;

    const NO_INFORMADO = 'No informado';

    function fmtTam(bytes) {
        const n = Number(bytes);
        if (!isFinite(n) || n <= 0) return '—';
        if (n < 1024) return n + ' B';
        if (n < 1024 * 1024) return (n / 1024).toFixed(1).replace('.', ',') + ' KB';
        return (n / 1024 / 1024).toFixed(2).replace('.', ',') + ' MB';
    }

    const txt = (v) => (v == null || String(v).trim() === '' ? NO_INFORMADO : String(v));

    function parrafo(texto, extra) {
        return Object.assign({ text: texto, fontSize: T.parrafo.fontSize, color: TC.texto, lineHeight: T.parrafo.lineHeight, margin: T.parrafo.margen.slice() }, extra || {});
    }
    function nota(texto, extra) {
        return parrafo(texto, Object.assign({ fontSize: TS.chico, italics: true, color: TC.textoSuave }, extra || {}));
    }

    // ---------- ALCANCE ----------
    function bloqueAlcance(m) {
        const s = m.stats || {};
        const h = m.huellas || {};
        const ip = m.indicePdf || {};
        const out = [].concat(T.h1('ALCANCE', { margenSuperior: 0 }));
        out.push(parrafo('Este archivo ZIP es el Tomo III del Libro de Validación: conserva, tal como fueron capturadas, las imágenes de las evidencias de ejecución registradas en los anexos de evidencias (AEX) del paquete. No contiene el texto de los protocolos ni sus resultados; esos están en los Tomos I y II. Este documento lista cada archivo incluido con su huella SHA-256, declara qué evidencias no se pudieron incluir y por qué, y explica cómo verificar una huella.'));
        const fila = (a, b) => [T.td(a, { bold: true }), T.td(b)];
        out.push({
            table: {
                widths: [170, '*'],
                body: [
                    fila('Anexos de evidencias (AEX)', String(s.totalAnexos != null ? s.totalAnexos : 0)),
                    fila('Casos de prueba', String(s.totalTests != null ? s.totalTests : 0)),
                    fila('Evidencias incluidas en el ZIP', String(s.totalEvidencias != null ? s.totalEvidencias : 0)),
                    fila('Evidencias no incluidas', String(s.totalOmitidas != null ? s.totalOmitidas : 0)),
                    fila('Evidencias del paquete', String(s.totalEvidenciasPaquete != null ? s.totalEvidenciasPaquete : 0)),
                    fila('Tamaño de las imágenes incluidas', fmtTam(s.totalSizeBytes)),
                    fila('Huellas SHA-256', (h.noDisponibles
                        ? 'No disponible en ' + h.noDisponibles + ' de ' + ((h.calculadas || 0) + h.noDisponibles) + ' archivos (este navegador no pudo calcularla: esos archivos no se pueden verificar con el manifiesto)'
                        : (h.calculadas || 0) + ' calculadas sobre los bytes de los archivos de este ZIP')),
                    fila('Índice visual', ip.generado ? 'INDICE_IMAGENES.pdf (miniaturas de cada imagen; la huella completa está en este documento)' : 'No se generó' + (ip.motivo ? ': ' + ip.motivo : ''))
                ]
            },
            layout: T.layout('estandar'), margin: [0, 2, 0, 8]
        });
        out.push(T.h2('Organización del ZIP'));
        out.push({
            ul: [
                'LEEME.txt: indica que este documento es la guía del paquete.',
                'Tomo_III_Registro_de_evidencias.pdf: este documento.',
                'MANIFEST.json: el mismo inventario, en formato de máquina, para verificar los archivos de forma automática (campos `sha256`, `sha256Registrado` y `omitidas`).',
                ip.generado ? 'INDICE_IMAGENES.pdf: índice visual paginado con la miniatura de cada imagen.' : null,
                'evidencias/{anexo}/{caso}/{nn}_{nombre}.{extensión}: las imágenes originales, una carpeta por anexo y una por caso de prueba. Un caso sin código usa un código de reserva «TEST-xxxxxx».'
            ].filter(Boolean),
            fontSize: TS.cuerpo, color: TC.texto, margin: [0, 0, 0, 4]
        });
        return out;
    }

    // ---------- ARCHIVOS POR CASO ----------
    function estadoHuella(e) {
        if (!e.sha256) return { t: e.huellaEstado || 'Huella no disponible', c: TC.aviso };
        if (e.sha256Registrado && e.sha256Registrado !== e.sha256) return { t: 'Calculada sobre el archivo. DIFIERE de la huella registrada en el sistema (' + String(e.sha256Registrado).slice(0, 12) + '…)', c: TC.error };
        if (e.sha256Registrado) return { t: 'Calculada sobre el archivo. Coincide con la registrada en el sistema', c: TC.ok };
        return { t: 'Calculada sobre el archivo. El sistema no traía una huella registrada para compararla', c: TC.textoSuave };
    }

    function bloqueArchivos(m) {
        const out = [].concat(T.h1('ARCHIVOS POR CASO DE PRUEBA', { margenSuperior: 10 }));
        const anexos = m.anexos || [];
        let hay = false;
        anexos.forEach((a) => {
            (a.tests || []).forEach((t) => {
                const evs = t.evidencias || [];
                if (!evs.length) return;
                hay = true;
                out.push(T.h2(txt(a.code) + ' · ' + txt(t.tcId) + (t.titulo ? ' — ' + t.titulo : ''), { margenSuperior: 6 }));
                const body = [[T.th('Ruta y SHA-256 completo'), T.th('Tamaño'), T.th('Estado de la huella')]];
                evs.forEach((e) => {
                    const est = estadoHuella(e);
                    body.push([
                        { stack: [
                            { text: e.zipPath || NO_INFORMADO, fontSize: TS.tabla, bold: true, color: TC.primario },
                            { text: 'SHA-256 ' + (e.sha256 || 'no disponible'), fontSize: TS.mini, color: TC.texto, margin: [0, 2, 0, 0] }
                        ] },
                        T.td(fmtTam(e.size)),
                        T.td(est.t, { fontSize: TS.chico, color: est.c })
                    ]);
                });
                out.push({ table: { widths: ['*', 46, 120], body: body, headerRows: 1 }, layout: T.layout('estandar'), margin: [0, 0, 0, 4] });
            });
        });
        if (!hay) out.push(parrafo('El ZIP no contiene archivos de evidencia.', { bold: true }));
        return out;
    }

    // ---------- OMITIDAS ----------
    function bloqueOmitidas(m) {
        const om = m.omitidas || [];
        const out = [].concat(T.h1('EVIDENCIAS NO INCLUIDAS', { margenSuperior: 10 }));
        if (!om.length) {
            out.push(parrafo('Ninguna. Todas las evidencias del paquete tienen su imagen en este ZIP.', { bold: true }));
            return out;
        }
        out.push(parrafo('Las siguientes evidencias figuran en el paquete pero NO están en este ZIP, porque no hay una imagen utilizable que incluir. No se completaron ni se reemplazaron.'));
        const body = [[T.th('Anexo'), T.th('Caso'), T.th('Orden'), T.th('Descripción'), T.th('Motivo')]];
        om.forEach((o) => body.push([T.td(txt(o.anexo)), T.td(txt(o.tcId), { bold: true }), T.td(o.order != null ? String(o.order) : '—'), T.td(o.descripcion || '—'), T.td(txt(o.motivo))]));
        out.push({ table: { widths: [62, 62, 30, '*', '*'], body: body, headerRows: 1 }, layout: T.layout('estandar'), margin: [0, 0, 0, 4] });
        return out;
    }

    // ---------- VERIFICAR ----------
    function bloqueVerificar() {
        const paso = (n, t) => ({ columns: [{ text: n + '.', width: 16, bold: true, fontSize: TS.cuerpo, color: TC.secundario }, { text: t, fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight }], margin: [0, 0, 0, 3] });
        return [].concat(T.h1('CÓMO VERIFICAR UNA HUELLA', { margenSuperior: 10 }), { unbreakable: true, stack: [
            paso(1, 'Ubicar el archivo por su ruta en la tabla «Archivos por caso de prueba» y extraerlo del ZIP sin modificarlo.'),
            paso(2, 'Calcular su huella SHA-256. En Windows (PowerShell): Get-FileHash -Algorithm SHA256 archivo.png. En Linux o Mac: sha256sum archivo.png.'),
            paso(3, 'Comparar el resultado, carácter por carácter, con el SHA-256 de ese archivo en este documento o con el campo `sha256` del mismo archivo en MANIFEST.json. Si coincide, es la misma imagen que se empaquetó; si difiere en un solo carácter, no lo es.'),
            nota('La huella se calcula sobre los bytes tal como están escritos en este ZIP. El campo `sha256Registrado` del manifiesto conserva, aparte, la huella que el sistema tenía guardada para esa evidencia, solo como referencia. Un archivo con «huella no disponible» no se puede verificar con este paquete. La huella de este PDF no puede escribirse dentro de él.', { margin: [0, 2, 0, 0] })
        ] });
    }

    VS.registerRenderer('TOMO_III', function renderTomoIII(data) {
        const sec = (data.secciones || []).find((s) => s && s.tipo === 'tomo3-registro');
        const m = (sec && sec.manifest) || {};
        return [].concat(bloqueAlcance(m), bloqueArchivos(m), bloqueOmitidas(m), bloqueVerificar());
    });
})(window);
