/* ====================================================================
   VALIDATION SUITE — RENDERER AEX
   Anexo de Ejecución — Registro Integrado de Evidencias.

   El AEX es el artefacto formal de la captura de evidencias durante
   la ejecución de un protocolo (PIQ/POQ). Reemplaza el "PDF de
   evidencias" del gestor con un documento de la suite que adopta el
   mismo lenguaje visual: cover + control de cambios + matriz aprobaciones
   + trazabilidad v2.0 auto-inyectada + secciones numeradas + firmas.

   Tipos de sección NUEVOS expuestos:
   - aex-registro-tc       : detalle por TC con trazabilidad + procedimiento
                              ejecutado + resultado + screenshots de evidencia
   - aex-matriz-trazabilidad : matriz URS → TC → evidencias capturadas

   Tipos compartidos reusados:
   - texto, tabla, tabla-info, caja-conclusion

   Estilos: todo sale de VS.tema (core/tema-documentos.js): colores, tamaños de letra, layouts y anchos.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    if (!VS) {
        console.error('[aex.js] ValidationSuite no esta cargado');
        return;
    }
    const T = VS.tema;
    const TC = T.color;
    const TS = T.tamano;

    /**
     * Decodificar SVG base64 a raw SVG string (para usar en pdfMake `svg:`).
     */
    function decodeSvg(imgData) {
        if (!imgData || typeof imgData !== 'string') return null;
        if (imgData.startsWith('data:image/svg+xml;base64,')) {
            try {
                const b64 = imgData.replace(/^data:image\/svg\+xml;base64,/, '');
                return (typeof atob === 'function')
                    ? atob(b64)
                    : (typeof Buffer !== 'undefined' ? Buffer.from(b64, 'base64').toString('utf8') : null);
            } catch (e) { return null; }
        }
        if (imgData.startsWith('data:image/svg+xml')) {
            const idx = imgData.indexOf(',');
            const raw = imgData.substring(idx + 1);
            try { return decodeURIComponent(raw); } catch (e) { return raw; }
        }
        if (imgData.trim().startsWith('<svg')) return imgData;
        return null;
    }

    /**
     * Detectar orientación (portrait/landscape) de una imagen.
     * - SVG: parsea viewBox o width/height
     * - PNG/JPG: usa ev.dimensions si está disponible
     * - Default: landscape (la mayoría de screenshots son apaisadas)
     */
    function detectOrientation(ev) {
        // Si la evidencia trae dimensions, usar eso
        if (ev && ev.dimensions && typeof ev.dimensions.width === 'number' && typeof ev.dimensions.height === 'number') {
            return ev.dimensions.width >= ev.dimensions.height ? 'landscape' : 'portrait';
        }
        // SVG: parsear viewBox
        const svg = decodeSvg(ev && ev.image);
        if (svg) {
            const m = svg.match(/viewBox\s*=\s*["'][\d.\s\-]*?\s+([\d.]+)\s+([\d.]+)\s*["']/);
            if (m) {
                const w = parseFloat(m[1]), h = parseFloat(m[2]);
                if (w && h) return w >= h ? 'landscape' : 'portrait';
            }
            const w = (svg.match(/\bwidth\s*=\s*["']([\d.]+)/) || [])[1];
            const h = (svg.match(/\bheight\s*=\s*["']([\d.]+)/) || [])[1];
            if (w && h) return parseFloat(w) >= parseFloat(h) ? 'landscape' : 'portrait';
        }
        // Default landscape
        return 'landscape';
    }

    /**
     * Bloque pdfMake para una imagen (PNG/JPG/SVG). Usa `image:` o `svg:` según
     * el tipo. fitSize es [maxWidth, maxHeight] en pt.
     */
    function renderImageOnly(imgData, fitSize, colors) {
        if (!imgData || typeof imgData !== 'string') {
            return { text: '[Imagen no disponible]', fontSize: TS.sub, italics: true, color: colors.textSoft, alignment: 'center', margin: [0, 20, 0, 0] };
        }
        const svgRaw = decodeSvg(imgData);
        if (svgRaw) {
            return { svg: svgRaw, fit: fitSize, alignment: 'center', margin: [0, 0, 0, 0] };
        }
        if (imgData.startsWith('data:image/png')
            || imgData.startsWith('data:image/jpeg')
            || imgData.startsWith('data:image/jpg')
            || imgData.startsWith('data:image/gif')) {
            return { image: imgData, fit: fitSize, alignment: 'center', margin: [0, 0, 0, 0] };
        }
        return { image: imgData, fit: fitSize, alignment: 'center', margin: [0, 0, 0, 0] };
    }

    /**
     * Resuelve la descripción del paso del procedimiento desde criterioRef.
     * Si ev.criterioRef === "Paso 3" y el test tiene procedimiento[],
     * devuelve la instrucción del paso 3 (case-insensitive, busca por número).
     */
    function resolveProcedimientoPaso(ev, test) {
        if (!ev || !ev.criterioRef || !test) return null;
        const m = String(ev.criterioRef).match(/paso\s*(\d+)/i);
        if (!m) return null;
        const num = parseInt(m[1], 10);
        // El procedimiento puede estar en test.procedimiento o test.protocolGuidance.procedimiento
        const proc = (test.procedimiento && Array.isArray(test.procedimiento))
            ? test.procedimiento
            : (test.protocolGuidance && Array.isArray(test.protocolGuidance.procedimiento)
                ? test.protocolGuidance.procedimiento
                : null);
        if (!proc) return null;
        // Buscar por paso === num o por índice (num-1)
        const step = proc.find(p => p && (p.paso === num || p.paso === String(num))) || proc[num - 1];
        if (!step) return null;
        return {
            paso: step.paso != null ? step.paso : num,
            instruccion: step.instruccion || '',
            resultadoEsperado: step.resultadoEsperado || ''
        };
    }

    // Resultado de un TC o dictamen de una evidencia -> color y fondo del tema
    function estadoStyle(estado) {
        const e = String(estado || '').toUpperCase().trim();
        if (e === 'PASS' || e === 'PASA') return { color: TC.ok, bg: TC.fondoOk, label: 'PASS' };
        if (e === 'FAIL' || e === 'NO PASA') return { color: TC.error, bg: TC.fondoError, label: 'FAIL' };
        if (e === 'OBS' || e === 'PASS_OBS' || e === 'PASA CON OBSERVACIONES') return { color: TC.aviso, bg: TC.fondoAviso, label: 'OBS' };
        if (e === 'NA' || e === 'N/A' || e === 'NO APLICA') return { color: TC.textoTenue, bg: TC.fondoNeutro, label: 'N/A' };
        return { color: TC.textoTenue, bg: TC.fondoNeutro, label: estado || '—' };
    }

    /**
     * Franja de trazabilidad del TC (URS / RA / IRA / Grupo): una tabla de dos filas, rótulos en el encabezado marino.
     * Devuelve null si el TC no trae nada que mostrar.
     */
    function tablaTrazabilidad(test, colors, margenInferior) {
        if (!test || !test.trazabilidad) return null;
        const tz = test.trazabilidad;
        const rotulos = [];
        const valores = [];
        if (Array.isArray(tz.urs) && tz.urs.length > 0) { rotulos.push('URS'); valores.push(tz.urs.join(', ')); }
        if (tz.ra) { rotulos.push('RA'); valores.push(tz.ra); }
        if (tz.ira) { rotulos.push('IRA'); valores.push(tz.ira + (tz.componente ? ' — ' + tz.componente : '')); }
        if (test.grupo) { rotulos.push('Grupo'); valores.push(test.grupo); }
        if (rotulos.length === 0) return null;
        return {
            table: {
                widths: rotulos.map(() => '*'),
                headerRows: 1,
                body: [
                    rotulos.map(r => T.th(r, { fontSize: TS.mini })),
                    valores.map(v => T.td(v, { fontSize: TS.chico, color: colors.text }))
                ]
            },
            layout: T.layout('media'),
            margin: [0, 0, 0, margenInferior]
        };
    }

    /**
     * Renderea UNA evidencia en UNA SOLA página portrait:
     *
     *   Header compacto (tcId + descripción) + traza mini-block + paso del
     *   procedimiento + dictamen + metadata grid + IMAGEN ocupando el resto
     *   de la página.
     *
     * Una evidencia = una página. El auditor ve la metadata arriba y la
     * captura visual abajo sin tener que pasar página.
     */
    function renderEvidencePage(ev, colors, test, evIdx, evTotal) {
        const tcId = test && test.tcId;
        const blocks = [];

        // Header compacto — pageBreak antes para que cada evidencia arranque
        // en página nueva. Sigue siempre portrait.
        blocks.push({
            text: [
                { text: 'Evidencia ' + (evIdx + 1) + (evTotal > 1 ? ' de ' + evTotal : '') + '  ', bold: true, fontSize: TS.h1, color: colors.primary },
                { text: '· ' + (tcId || ''), italics: true, fontSize: TS.sub, color: colors.textSoft },
                ev.descripcion ? { text: '\n' + ev.descripcion, fontSize: TS.cuerpo, color: colors.text } : ''
            ],
            pageBreak: 'before',
            pageOrientation: 'portrait',
            margin: [0, 0, 0, 6]
        });

        // === TRAZABILIDAD MINI-BLOCK (URS/RA/IRA del TC parent) ===
        const traza = tablaTrazabilidad(test, colors, 4);
        if (traza) blocks.push(traza);

        // === PASO + DICTAMEN (tarjetas con barra lateral) ===
        const paso = resolveProcedimientoPaso(ev, test);
        const dictamen = ev.dictamen || ev.resultado;
        const dictEst = dictamen ? estadoStyle(dictamen) : null;

        if (paso) {
            blocks.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        stack: [
                            {
                                text: [
                                    { text: 'Paso ' + paso.paso + ': ', bold: true, color: colors.primary, fontSize: TS.tabla },
                                    { text: paso.instruccion, fontSize: TS.tabla, color: colors.text }
                                ]
                            },
                            paso.resultadoEsperado ? {
                                text: [
                                    { text: 'Esperado: ', bold: true, color: colors.textSoft, fontSize: TS.chico },
                                    { text: paso.resultadoEsperado, fontSize: TS.chico, italics: true, color: colors.text }
                                ],
                                margin: [0, 1, 0, 0]
                            } : null
                        ].filter(Boolean),
                        margin: [6, 3, 6, 3], fillColor: TC.fondoSuave
                    }]]
                },
                layout: T.layoutAcento(colors.primary, 3, 'lr'),
                margin: [0, 0, 0, 4]
            });
        }

        if (dictamen) {
            blocks.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        text: [
                            { text: 'Dictamen: ', bold: true, color: colors.text, fontSize: TS.cuerpo },
                            { text: String(dictamen).toUpperCase(), bold: true, fontSize: TS.cuerpo, color: dictEst.color },
                            ev.observacion ? { text: '  ·  ' + ev.observacion, fontSize: TS.chico, italics: true, color: colors.text } : ''
                        ],
                        margin: [6, 3, 6, 3], fillColor: dictEst.bg
                    }]]
                },
                layout: T.layoutAcento(dictEst.color, 3, 'lr'),
                margin: [0, 0, 0, 4]
            });
        }

        // === METADATA GRID — raw data completa, compacta en 2 cols ===
        const metaRows = [];
        const pushMeta = (label, value) => {
            if (value === null || value === undefined || value === '' || value === '—') return;
            metaRows.push([label, String(value)]);
        };
        pushMeta('Usuario', ev.usuarioPrueba);
        pushMeta('Rol', ev.rolPrueba);
        pushMeta('Operación', ev.operacion);
        pushMeta('Referencia', ev.criterioRef);
        pushMeta('TC asociado', ev.testCaseRef || tcId);
        pushMeta('Ejecutor', ev.executor);
        pushMeta('Fecha captura', ev.captureTimestamp || ev.timestamp);
        pushMeta('Archivo origen', ev.originalFileName || ev.fileName);
        // Solo si hay ancho y alto reales (antes salía «undefined × undefined px» cuando el objeto venía vacío)
        pushMeta('Dimensiones', (ev.dimensions && Number(ev.dimensions.width) > 0 && Number(ev.dimensions.height) > 0)
            ? (ev.dimensions.width + ' × ' + ev.dimensions.height + ' px')
            : null);
        // La huella va aparte (64 caracteres, ancho completo): ver más abajo.
        // SHA-256 de los bytes exactos de la imagen de evidencia guardada (la que se sube al servidor).
        const huella = ev.hash || ev.sha256 || '';

        const rotulo = (t) => T.td(t, { fontSize: TS.chico, bold: true, color: colors.primary, fillColor: TC.fondoSuave });
        const valor = (t) => T.td(t, { fontSize: TS.chico, color: colors.text });
        if (metaRows.length > 0) {
            const tableRows = [];
            for (let i = 0; i < metaRows.length; i += 2) {
                const a = metaRows[i];
                const b = metaRows[i + 1];
                tableRows.push([
                    rotulo(a[0]), valor(a[1]),
                    b ? rotulo(b[0]) : T.td(''), b ? valor(b[1]) : T.td('')
                ]);
            }
            blocks.push({
                table: { widths: [66, '*', 66, '*'], body: tableRows },
                layout: T.layout('media'),
                margin: [0, 0, 0, 6]
            });
        }

        // === IMAGEN — ocupando el espacio restante de la página portrait ===
        // Altura disponible = alto útil de la página menos lo que ocupa el texto de ESTA evidencia (la estimación cuenta
        // renglones por largo de texto; deja margen de seguridad para que la imagen nunca pase a la hoja siguiente).
        const lineas = (n, porLinea) => Math.max(1, Math.ceil((n || 0) / porLinea));
        let altoTexto = 16 + lineas((ev.descripcion || '').length, 112) * 11 + ((ev.descripcion || '').split(String.fromCharCode(10)).length - 1) * 11 + 8;
        if (test && test.trazabilidad) {
            const tz = test.trazabilidad;
            const celdas = [Array.isArray(tz.urs) ? tz.urs.join(', ') : '', tz.ra || '', tz.ira ? (tz.ira + (tz.componente ? ' — ' + tz.componente : '')) : '', test.grupo || ''].filter(Boolean);
            if (celdas.length) altoTexto += Math.max(...celdas.map(t => lineas(t.length, Math.max(10, Math.floor(503 / celdas.length / 3.6))))) * 9 + 24;
        }
        if (paso) altoTexto += lineas((paso.instruccion || '').length, 125) * 10 + (paso.resultadoEsperado ? lineas(paso.resultadoEsperado.length, 130) * 9 : 0) + 12;
        if (dictamen) altoTexto += 13 + (ev.observacion ? lineas(ev.observacion.length, 140) * 9 : 0) + 10;
        for (let i = 0; i < metaRows.length; i += 2) {
            const a = metaRows[i], b = metaRows[i + 1];
            altoTexto += Math.max(lineas(a[1].length, 38), b ? lineas(b[1].length, 38) : 1) * 9 + 8;
        }
        altoTexto += 14;
        if (huella) {
            altoTexto += 24;
            blocks.push({
                text: [
                    { text: 'SHA-256 de la imagen de evidencia guardada: ', bold: true, fontSize: TS.mini, color: colors.textSoft },
                    { text: huella, fontSize: TS.mini, color: colors.text, characterSpacing: 0.2 }
                ],
                margin: [0, 0, 0, 4]
            });
        } else {
            altoTexto += 14;
            blocks.push({ text: 'SHA-256: no disponible (la evidencia no tiene imagen en este momento).', fontSize: TS.mini, italics: true, color: colors.textSoft, margin: [0, 0, 0, 4] });
        }
        const altoUtil = 841.89 - T.pagina.margenes[1] - T.pagina.margenes[3];
        const altoImg = Math.max(150, Math.min(470, altoUtil - 48 - altoTexto));
        const bloqueImg = renderImageOnly(ev.image, [T.pagina.anchoTabla, altoImg], colors);
        // Marca para el reductor de imágenes del PDF: toda captura del AEX se reduce (ver logica-modular.js, AEX_IMG_*).
        if (bloqueImg && typeof bloqueImg.image === 'string') bloqueImg.evidenciaAex = true;
        blocks.push(bloqueImg);

        return blocks;
    }

    // ====================================================================
    // SECCIÓN: aex-registro-tc — bloques detallados por TC con evidencia
    //
    // Agrupación: si los TCs traen `grupo`, se agrupan por grupo funcional
    // con un banner por grupo (preserva orden de aparición).
    // Si `agruparPorGrupo` es false explícito, render lineal sin agrupación.
    // Esto escala a cientos de TCs (ej: POQ con 200 TCs en 8 grupos).
    // ====================================================================
    function renderRegistroTc(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];
        const tests = sec.tests || [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: TS.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: T.parrafo.lineHeight, margin: [0, 0, 0, 12]
            });
        }

        // === MINI-RESUMEN INICIAL — útil para docs con muchos TCs ===
        // Tabla compacta con: TC-ID | Grupo | Resultado | # Evidencias.
        // El auditor ve el panorama global antes de entrar al detalle.
        if (tests.length > 5) {
            out.push(T.h2('Resumen de TCs documentados (' + tests.length + ')', { margenSuperior: 0 }));
            const sumBody = [[
                tb.vsTh('TC-ID', { alignment: 'center' }),
                tb.vsTh('Título'),
                tb.vsTh('Grupo'),
                tb.vsTh('Resultado', { alignment: 'center' }),
                tb.vsTh('Evid.', { alignment: 'center' })
            ]];
            tests.forEach((t, i) => {
                const bg = T.cebra(i);
                const est = estadoStyle(t.resultado && t.resultado.estado);
                const evCount = (t.evidencias || []).length;
                sumBody.push([
                    tb.vsTd(t.tcId || '—', { bold: true, color: C.primary, alignment: 'center', fillColor: bg }),
                    tb.vsTd(t.titulo || '', { fillColor: bg }),
                    tb.vsTd(t.grupo || '—', { italics: true, fillColor: bg }),
                    tb.vsTd(est.label, { alignment: 'center', bold: true, color: est.color, fillColor: bg }),
                    tb.vsTd(String(evCount), { alignment: 'center', bold: evCount > 0, color: evCount > 0 ? C.primary : C.textSoft, fillColor: bg })
                ]);
            });
            out.push({
                table: { widths: [55, '*', 100, 55, 30], body: sumBody, headerRows: 1, dontBreakRows: true, keepWithHeaderRows: 1 },
                layout: tb.vsTableLayout(),
                margin: [0, 0, 0, 14]
            });
        }

        // === AGRUPAR POR `grupo` (preserva orden de aparición) ===
        // Default: agrupar si los TCs tienen `grupo`. Override con sec.agruparPorGrupo = false.
        const debeAgrupar = sec.agruparPorGrupo !== false && tests.some(t => t.grupo);

        let testGroups; // [{ grupo, tests: [...] }]
        if (debeAgrupar) {
            const map = {};
            const orden = [];
            tests.forEach(t => {
                const g = t.grupo || 'Sin grupo';
                if (!map[g]) { map[g] = []; orden.push(g); }
                map[g].push(t);
            });
            testGroups = orden.map(g => ({ grupo: g, tests: map[g] }));
        } else {
            testGroups = [{ grupo: null, tests: tests }];
        }

        // Renderizar grupo a grupo
        testGroups.forEach((tg, gIdx) => {
            // Banner del grupo (solo si hay agrupación): banda marina media, texto blanco
            if (tg.grupo) {
                out.push({
                    table: {
                        widths: ['*'],
                        body: [[{
                            text: 'Grupo: ' + tg.grupo + '  ·  ' + tg.tests.length + ' TC' + (tg.tests.length > 1 ? 's' : ''),
                            fontSize: TS.sub, bold: true, color: TC.blanco, fillColor: C.secondary,
                            margin: [6, 4, 6, 4], border: [false, false, false, false]
                        }]]
                    },
                    layout: T.layout('sinLineas'),
                    pageBreak: gIdx === 0 ? undefined : 'before' // nuevo grupo en página nueva
                });
            }
            tg.tests.forEach((test, idxInGroup) => {
                renderTcInline(test, out, C, tb, idxInGroup === 0);
            });
        });

        return out;
    }

    /**
     * Render de UN TC dentro del registro AEX (banner + trazabilidad inline +
     * procedimiento + resultado + evidencias en páginas separadas).
     * Llamada desde renderRegistroTc para cada test.
     *
     * isFirstInGroup: si es el primero del grupo, no metemos margen extra arriba
     * (el banner del grupo ya separa).
     */
    function renderTcInline(test, out, C, tb, isFirstInGroup) {
        const est = estadoStyle(test.resultado && test.resultado.estado);
        const tipoTC = test.tipoTC ? '  [' + test.tipoTC + ']' : '';

        // Header del TC — banner marino con tcId + título + estado
        const idxInicioTc = out.length;
        out.push({
            unbreakable: true,
            stack: [{
                table: {
                    widths: ['*', 60],
                    body: [[
                        {
                            text: [
                                { text: (test.tcId || 'TC-XXX') + '  ', bold: true, fontSize: TS.h1, color: TC.blanco },
                                { text: test.titulo || '', bold: true, fontSize: TS.sub, color: TC.blanco },
                                { text: tipoTC, italics: true, fontSize: TS.tabla, color: TC.blanco }
                            ],
                            fillColor: C.primary, margin: [8, 5, 8, 5]
                        },
                        {
                            text: est.label,
                            bold: true, fontSize: TS.h1, color: TC.blanco,
                            fillColor: est.color, alignment: 'center', margin: [4, 5, 4, 5]
                        }
                    ]]
                },
                layout: T.layout('sinLineas')
            }],
            margin: [0, isFirstInGroup ? 0 : 8, 0, 0]
        });

        // Trazabilidad cruzada (mini-bloque)
        const traza = tablaTrazabilidad(test, C, 6);
        if (traza) out.push(traza);

        // Procedimiento ejecutado (resumen)
        if (test.procedimientoResumen) {
            out.push({
                text: [
                    { text: 'Procedimiento ejecutado: ', bold: true, color: C.primary, fontSize: TS.cuerpo },
                    { text: test.procedimientoResumen, fontSize: TS.cuerpo, color: C.text }
                ],
                margin: [0, 2, 0, 4], lineHeight: T.parrafo.lineHeight
            });
        }

        // El banner del TC no queda solo al pie de una página: se une con la trazabilidad y el procedimiento en un mismo bloque indivisible.
        if (out.length - idxInicioTc > 1) {
            const juntos = out.splice(idxInicioTc);
            out.push({ unbreakable: true, stack: juntos });
        }

        // Criterio de aceptación
        if (test.criterioAceptacion) {
            out.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        text: [
                            { text: 'Criterio de aceptación: ', bold: true, color: C.primary, fontSize: TS.cuerpo },
                            { text: test.criterioAceptacion, fontSize: TS.cuerpo, color: C.text }
                        ],
                        margin: [8, 5, 8, 5], fillColor: TC.fondoAviso
                    }]]
                },
                layout: T.layoutAcento(TC.aviso, 3, 'lr'),
                margin: [0, 0, 0, 6]
            });
        }

        // Resultado de ejecución (caja con color)
        if (test.resultado) {
            const r = test.resultado;
            const innerStack = [
                {
                    text: [
                        { text: 'Resultado: ', bold: true, color: C.text, fontSize: TS.sub },
                        { text: est.label, bold: true, color: est.color, fontSize: TS.h1 }
                    ],
                    margin: [0, 0, 0, 4]
                }
            ];
            if (r.criterioObservado) {
                innerStack.push({
                    text: [
                        { text: 'Observado: ', bold: true, color: C.primary, fontSize: TS.cuerpo },
                        { text: r.criterioObservado, fontSize: TS.cuerpo, italics: true, color: C.text }
                    ],
                    margin: [0, 0, 0, 4]
                });
            }
            innerStack.push({
                text: [
                    { text: 'Ejecutor: ', color: C.textSoft, fontSize: TS.cuerpo },
                    { text: r.ejecutor || '—', bold: true, fontSize: TS.cuerpo, color: C.text },
                    { text: '  ·  Fecha: ', color: C.textSoft, fontSize: TS.cuerpo },
                    { text: r.fecha || '—', bold: true, fontSize: TS.cuerpo, color: C.text },
                    { text: '  ·  Firma: ', color: C.textSoft, fontSize: TS.cuerpo },
                    { text: r.firma || '—', italics: true, fontSize: TS.cuerpo, color: C.text }
                ]
            });

            // La caja es indivisible (no se parte entre dos hojas) cuando entra en una; si la observacion es mas larga que
            // una hoja, un bloque indivisible se desbordaria y pdfMake dejaria hojas en blanco y texto perdido: en ese caso
            // se deja partir (estimacion conservadora del alto: ~95 caracteres por renglon de 12 pt).
            const lineasObs = r.criterioObservado ? Math.ceil(String(r.criterioObservado).length / 95) : 0;
            const altoCaja = 16 + 22 + lineasObs * 12 + 4 + 14 + 8;
            const entraEnUnaHoja = altoCaja < (841.89 - T.pagina.margenes[1] - T.pagina.margenes[3]) - 40;
            out.push({
                unbreakable: entraEnUnaHoja,
                table: { widths: ['*'], body: [[{ stack: innerStack, fillColor: est.bg, margin: [12, 8, 12, 8] }]] },
                layout: T.layoutAcento(est.color, 4, 'lr'),
                margin: [0, 0, 0, 8]
            });
        }

        // Evidencias — UNA por página portrait con metadata + imagen juntas.
        const evs = Array.isArray(test.evidencias) ? test.evidencias : [];
        if (evs.length > 0) {
            evs.forEach((ev, eIdx) => {
                out.push(...renderEvidencePage(ev, C, test, eIdx, evs.length));
            });
        }
    }

    // ====================================================================
    // SECCIÓN: aex-matriz-trazabilidad — matriz URS → TC → evidencias
    // ====================================================================
    function renderMatrizTrazabilidad(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.intro) {
            out.push({
                text: sec.intro, fontSize: TS.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: T.parrafo.lineHeight, margin: [0, 0, 0, 8]
            });
        }

        const body = [[
            tb.vsTh('URS', { alignment: 'center' }),
            tb.vsTh('Descripción'),
            tb.vsTh('TC(s)', { alignment: 'center' }),
            tb.vsTh('Evidencias', { alignment: 'center' }),
            tb.vsTh('Estado', { alignment: 'center' })
        ]];

        (sec.filas || []).forEach((f, i) => {
            const bg = T.cebra(i);
            const est = estadoStyle(f.estado);
            body.push([
                tb.vsTd(f.urs || '—', { bold: true, color: C.primary, alignment: 'center', fillColor: bg }),
                tb.vsTd(f.titulo || '', { fillColor: bg }),
                tb.vsTd((f.tcs || []).join(', '), { alignment: 'center', italics: true, fillColor: bg }),
                tb.vsTd(String(f.evidencias != null ? f.evidencias : 0), { alignment: 'center', bold: true, fillColor: bg, color: f.evidencias > 0 ? C.primary : C.textSoft }),
                tb.vsTd(est.label, { alignment: 'center', bold: true, color: est.color, fillColor: est.bg || bg })
            ]);
        });

        out.push({
            table: { widths: [50, '*', 78, 46, 52], body: body, headerRows: 1, dontBreakRows: true, keepWithHeaderRows: 1 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        return out;
    }

    // ====================================================================
    // SECCIÓN: tabla-firmas-final — firmas de ejecución, revisión y aprobación
    // (antes el AEX no la dibujaba y salía "[Tipo de sección desconocido: tabla-firmas-final]")
    // ====================================================================
    function renderFirmasFinal(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];
        if (sec.intro) {
            out.push({ text: sec.intro, fontSize: TS.cuerpo, color: C.text, alignment: 'justify', lineHeight: T.parrafo.lineHeight, margin: [0, 0, 0, 8] });
        }
        const firmadas = Array.isArray(sec.firmas) ? sec.firmas : [];
        const roles = (Array.isArray(sec.rolesPlaceholder) && sec.rolesPlaceholder.length)
            ? sec.rolesPlaceholder
            : ['Ejecutor (Validador)', 'Revisor (Process Owner)', 'Aprobador (Gerente QA)'];
        const body = [[
            tb.vsTh('Rol'), tb.vsTh('Nombre y apellido'), tb.vsTh('Firma', { alignment: 'center' }), tb.vsTh('Fecha', { alignment: 'center' })
        ]];
        roles.forEach((rol, i) => {
            const f = firmadas.find(x => x && x.rol === rol) || {};
            const bg = T.cebra(i);
            body.push([
                tb.vsTd(rol, { bold: true, color: C.primary, fillColor: bg }),
                tb.vsTd(f.nombre || ' ', { fillColor: bg }),
                tb.vsTd(f.firma || ' ', { alignment: 'center', fillColor: bg }),
                tb.vsTd(f.fecha || ' ', { alignment: 'center', fillColor: bg })
            ]);
        });
        out.push({
            table: { widths: [120, '*', 100, 60], body: body, headerRows: 1, dontBreakRows: true, keepWithHeaderRows: 1,
                     heights: (row) => row === 0 ? undefined : 34 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });
        if (sec.nota) out.push({ text: sec.nota, fontSize: TS.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 8] });
        return out;
    }

    function maybeWrapUnbreakable(sec, titleBlock, contentBlock) {
        const TABLE_TYPES = ['tabla-info'];
        const rowCount = (sec.filas || []).length;
        // El título y la tabla de firmas van siempre juntos (no se separan en páginas distintas)
        if (sec.tipo === 'tabla-firmas-final') return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        if (TABLE_TYPES.includes(sec.tipo) && rowCount > 0 && rowCount <= 8) {
            return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        }
        return [...titleBlock, ...contentBlock];
    }

    // ====================================================================
    // RENDERER PRINCIPAL
    // ====================================================================
    VS.registerRenderer('AEX', function renderAEX(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];

        // ─── NOTA SOBRE EVIDENCIA RAW ────────────────────────────────────
        // Las imágenes embebidas son representaciones optimizadas (fit a página
        // portrait). Los archivos originales (full-resolution + metadata EXIF +
        // hashes SHA-256) se exportan como ZIP separado — el "Tomo III" digital
        // del entregable, conservado para auditoría y visualización completa.
        const C0 = tb.VS_COLORS;
        out.push({
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: 'EVIDENCIAS RAW · TOMO III DIGITAL', fontSize: TS.cuerpo, bold: true, color: TC.naranja, characterSpacing: 1.5, margin: [0, 0, 0, 4] },
                        {
                            text: [
                                { text: 'Las imágenes embebidas en este anexo son copias reducidas (lado mayor de 1600 px, JPEG) para que el documento sea liviano; no son los archivos originales. ', fontSize: TS.cuerpo, color: C0.text },
                                { text: 'La imagen de evidencia guardada ', fontSize: TS.cuerpo, color: C0.text },
                                { text: '(resolución completa, metadata y fecha de captura)', fontSize: TS.cuerpo, bold: true, color: C0.text },
                                { text: ' se conserva en el registro de evidencias del sistema, y su huella SHA-256, indicada en cada evidencia y calculada sobre los bytes exactos de esa imagen (no de la copia reducida de este anexo), permite verificarla. Este anexo se genera a pedido y no se almacena; el sistema registra cuándo se generó y la huella SHA-256 de este PDF. El detalle completo de originales y huellas se entrega en el ', fontSize: TS.cuerpo, color: C0.text },
                                { text: 'Tomo III digital', fontSize: TS.cuerpo, bold: true, color: TC.naranja },
                                { text: ', fuente autoritativa para inspección regulatoria.', fontSize: TS.cuerpo, color: C0.text }
                            ],
                            alignment: 'justify', lineHeight: T.parrafo.lineHeight
                        }
                    ],
                    fillColor: TC.fondoNaranja, margin: [12, 8, 12, 8]
                }]]
            },
            layout: T.layoutAcento(TC.naranja, 3, 'lr'),
            margin: [0, 0, 0, 16]
        });

        const numberer = (VS.shared && VS.shared.createSectionNumberer) ? VS.shared.createSectionNumberer() : (() => null);
        secciones.forEach((sec, idx) => {
            const num = numberer(sec);

            let titleBlock = [];
            if (sec.tipo !== 'subseccion') {
                const titulo = sec.titulo ? `${num}. ${sec.titulo}` : null;
                if (titulo) {
                    titleBlock = tb.sectionTitle(titulo, { marginTop: idx === 0 ? 0 : 10 });
                }
            }

            let contentBlock = [];
            switch (sec.tipo) {
                case 'texto': contentBlock = shared.renderTexto(sec, tb); break;
                case 'tabla': contentBlock = shared.renderTabla(sec, tb); break;
                case 'tabla-info': contentBlock = shared.renderTablaInfo(sec, tb); break;
                case 'caja-conclusion': contentBlock = shared.renderCajaConclusion(sec, tb); break;
                case 'caja-nota': contentBlock = shared.renderCajaNota(sec, tb); break;
                case 'aex-registro-tc': contentBlock = renderRegistroTc(sec, tb); break;
                case 'aex-matriz-trazabilidad': contentBlock = renderMatrizTrazabilidad(sec, tb); break;
                case 'tabla-firmas-final': contentBlock = renderFirmasFinal(sec, tb); break;
                case 'firmas-horizontales': contentBlock = (VS.shared && VS.shared.renderFirmasHorizontal) ? VS.shared.renderFirmasHorizontal(sec, tb) : []; titleBlock = []; break;
                default:
                    contentBlock = [{
                        text: `[Tipo de sección desconocido: ${sec.tipo}]`,
                        color: TC.error, margin: [0, 0, 0, 12]
                    }];
            }

            out.push(...maybeWrapUnbreakable(sec, titleBlock, contentBlock));
        });

        return out;
    });

    // Validador básico — chequea estructura mínima
    if (VS.validators) {
        VS.validators.AEX = function validateAEX(data) {
            const report = { valid: true, errors: [], warnings: [], info: [], summary: {} };
            if (!data.secciones || !Array.isArray(data.secciones)) {
                report.errors.push({ msg: 'AEX sin secciones[]' });
                report.valid = false;
            }
            const tests = (data.secciones || []).find(s => s.tipo === 'aex-registro-tc')?.tests || [];
            report.summary.tests = tests.length;
            report.summary.evidenciasTotal = tests.reduce((sum, t) => sum + (t.evidencias || []).length, 0);
            report.info.push({ msg: `${tests.length} test(s) documentado(s) con ${report.summary.evidenciasTotal} evidencia(s) total` });
            return report;
        };
    }

})(window);
