/* ====================================================================
   VALIDATION SUITE — TEMPLATE «TOMO III · REGISTRO DE EVIDENCIAS ORIGINALES»
   PDF corto que acompana al ZIP del Tomo III (core/tomo-iii.js). Se dibuja con el motor comun (VS.renderDocument): portada,
   pagina 2 (control de cambios y matriz con quien lo genero y cuando) y encabezado/pie del tema. El contenido llega ya
   calculado en secciones[0].manifest (el mismo que se escribe en MANIFEST.json); aqui no se calcula ni se inventa nada:
   lo que falta dice «No informado».
   No repite el detalle archivo por archivo (ruta + SHA-256): ese detalle esta en MANIFEST.json y en el inventario del anexo
   de evidencias (AEX).

   Secciones: QUE ES ESTE PAQUETE · RESUMEN · EVIDENCIAS NO INCLUIDAS · HUELLAS QUE NO COINCIDEN · COMO VERIFICAR UNA HUELLA ·
   DONDE ESTA EL DETALLE.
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
    const SEP = T.parrafo.margen[3];          // aire entre secciones: el del propio tema
    const h1 = (t, primero) => T.h1(t, { margenSuperior: primero ? 0 : SEP });

    function fmtTam(bytes) {
        const n = Number(bytes);
        if (!isFinite(n) || n <= 0) return '—';
        if (n < 1024) return n + ' B';
        if (n < 1024 * 1024) return (n / 1024).toFixed(1).replace('.', ',') + ' KB';
        return (n / 1024 / 1024).toFixed(2).replace('.', ',') + ' MB';
    }

    const txt = (v) => (v == null || String(v).trim() === '' ? NO_INFORMADO : String(v));
    const num = (v) => String(v != null ? v : 0);

    function parrafo(texto, extra) {
        return Object.assign({ text: texto, fontSize: T.parrafo.fontSize, color: TC.texto, lineHeight: T.parrafo.lineHeight, margin: T.parrafo.margen.slice() }, extra || {});
    }
    function nota(texto, extra) {
        return parrafo(texto, Object.assign({ fontSize: TS.chico, italics: true, color: TC.textoSuave }, extra || {}));
    }

    // Archivos cuya huella calculada sobre el ZIP no es la que el sistema tenia registrada.
    function huellasQueDifieren(m) {
        const out = [];
        (m.anexos || []).forEach((a) => (a.tests || []).forEach((t) => (t.evidencias || []).forEach((e) => {
            if (e.sha256 && e.sha256Registrado && e.sha256Registrado !== e.sha256) out.push({ ruta: e.zipPath, calculada: e.sha256, registrada: e.sha256Registrado });
        })));
        return out;
    }

    // ---------- QUE ES + RESUMEN ----------
    function bloqueAlcance(m) {
        const out = [].concat(h1('QUÉ ES ESTE PAQUETE', true));
        out.push(parrafo('Este archivo ZIP es el Tomo III del Libro de Validación: conserva, tal como fueron capturadas, las imágenes de las evidencias de ejecución registradas en los anexos de evidencias (AEX) del paquete. Es lo que permite comprobar las huellas SHA-256 que declara el AEX. No contiene el texto de los protocolos ni sus resultados: esos están en los Tomos I y II.'));
        out.push({
            ul: [
                'evidencias/{anexo}/{caso}/{nn}_{nombre}.{extensión}: las imágenes originales, una carpeta por anexo y una por caso de prueba. Un caso sin código usa un código de reserva «TEST-xxxxxx».',
                'MANIFEST.json: el inventario completo en formato de máquina, para verificar los archivos de forma automática.',
                'LEEME.txt: remite a este documento.',
                'Tomo_III_Registro_de_evidencias.pdf: este documento.'
            ],
            fontSize: TS.cuerpo, color: TC.texto
        });
        return out;
    }

    function bloqueResumen(m) {
        const s = m.stats || {};
        const h = m.huellas || {};
        const codigos = (m.anexos || []).map((a) => a && a.code).filter(Boolean);
        const fila = (a, b) => [T.td(a, { bold: true }), T.td(b)];
        const out = [].concat(h1('RESUMEN EN NÚMEROS'));
        out.push({
            table: {
                widths: ['auto', '*'],
                body: [
                    fila('Anexos de evidencias (AEX)', num(s.totalAnexos) + (codigos.length ? ' (' + codigos.join(', ') + ')' : '')),
                    fila('Casos de prueba', num(s.totalTests)),
                    fila('Evidencias incluidas en el ZIP', num(s.totalEvidencias)),
                    fila('Evidencias no incluidas', num(s.totalOmitidas)),
                    fila('Evidencias del paquete (total)', num(s.totalEvidenciasPaquete)),
                    fila('Tamaño de las imágenes incluidas', fmtTam(s.totalSizeBytes)),
                    fila('Huellas SHA-256', (h.noDisponibles
                        ? 'No disponible en ' + h.noDisponibles + ' de ' + ((h.calculadas || 0) + h.noDisponibles) + ' archivos (este navegador no pudo calcularla: esos archivos no se pueden verificar con el manifiesto)'
                        : (h.calculadas || 0) + ' calculadas sobre los bytes de los archivos de este ZIP'))
                ]
            },
            layout: T.layout('estandar')
        });
        return out;
    }

    // ---------- OMITIDAS ----------
    function bloqueOmitidas(m) {
        const om = m.omitidas || [];
        const out = [].concat(h1('EVIDENCIAS NO INCLUIDAS'));
        if (!om.length) {
            out.push(parrafo('Ninguna. Todas las evidencias del paquete tienen su imagen en este ZIP.', { bold: true }));
            return out;
        }
        out.push(parrafo('Las siguientes evidencias figuran en el paquete pero NO están en este ZIP, porque no hay una imagen utilizable que incluir. No se completaron ni se reemplazaron.'));
        const body = [[T.th('Anexo'), T.th('Caso'), T.th('Orden'), T.th('Descripción'), T.th('Motivo')]];
        om.forEach((o) => body.push([T.td(txt(o.anexo)), T.td(txt(o.tcId), { bold: true }), T.td(o.order != null ? String(o.order) : '—'), T.td(o.descripcion || '—'), T.td(txt(o.motivo))]));
        out.push({ table: { widths: ['*', '*', 'auto', '*', '*'], body: body, headerRows: 1 }, layout: T.layout('estandar') });
        return out;
    }

    // ---------- HUELLAS QUE NO COINCIDEN ----------
    function bloqueDifieren(m) {
        const dif = huellasQueDifieren(m);
        const out = [].concat(h1('HUELLAS QUE NO COINCIDEN CON LA REGISTRADA'));
        if (!dif.length) {
            out.push(parrafo('Ninguna. Toda huella calculada sobre un archivo de este ZIP coincide con la que el sistema tenía registrada, o el sistema no traía una para compararla.', { bold: true }));
            return out;
        }
        out.push(parrafo('En estos archivos la huella calculada sobre el ZIP es distinta de la que el sistema tenía registrada para la evidencia. La huella del ZIP es la que se puede recomprobar; la registrada se conserva solo como referencia (campo `sha256Registrado` del manifiesto).'));
        dif.forEach((d) => {
            out.push({ unbreakable: true, stack: [
                { text: d.ruta || NO_INFORMADO, fontSize: TS.tabla, bold: true, color: TC.error },
                { text: 'Calculada sobre el archivo:  ' + d.calculada, fontSize: TS.mini, color: TC.texto },
                { text: 'Registrada en el sistema:  ' + d.registrada, fontSize: TS.mini, color: TC.texto }
            ], margin: T.parrafo.margen.slice() });
        });
        return out;
    }

    // ---------- VERIFICAR ----------
    function bloqueVerificar() {
        const paso = (n, t) => ({ columns: [{ text: n + '.', width: 'auto', bold: true, fontSize: TS.cuerpo, color: TC.secundario }, { text: t, fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight }], columnGap: TS.cuerpo });
        return [{ unbreakable: true, stack: [].concat(h1('CÓMO VERIFICAR UNA HUELLA'), [
            paso(1, 'Ubicar el archivo por su ruta (la misma del manifiesto y del inventario del anexo) y extraerlo del ZIP sin modificarlo.'),
            paso(2, 'Calcular su huella SHA-256. En Windows (PowerShell): Get-FileHash -Algorithm SHA256 archivo.png. En Linux o Mac: sha256sum archivo.png.'),
            paso(3, 'Comparar el resultado, carácter por carácter, con el campo `sha256` de ese archivo en MANIFEST.json. Si coincide, es la misma imagen que se empaquetó; si difiere en un solo carácter, no lo es.'),
            nota('Un archivo con «huella no disponible» no se puede verificar con este paquete. La huella de este PDF no puede escribirse dentro de él.')
        ]) }];
    }

    // ---------- DETALLE ----------
    function bloqueDetalle(m) {
        const codigos = (m.anexos || []).map((a) => a && a.code).filter(Boolean);
        const aex = codigos.length ? 'el inventario del anexo de evidencias (' + codigos.join(', ') + ')' : 'el inventario del anexo de evidencias (AEX)';
        return [].concat(h1('DÓNDE ESTÁ EL DETALLE'), parrafo('El detalle archivo por archivo, con su SHA-256, está en MANIFEST.json y en ' + aex + '.'));
    }

    VS.registerRenderer('TOMO_III', function renderTomoIII(data) {
        const sec = (data.secciones || []).find((s) => s && s.tipo === 'tomo3-registro');
        const m = (sec && sec.manifest) || {};
        return [].concat(bloqueAlcance(m), bloqueResumen(m), bloqueOmitidas(m), bloqueDifieren(m), bloqueVerificar(), bloqueDetalle(m));
    });
})(window);
