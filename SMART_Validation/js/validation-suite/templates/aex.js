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
        // captureTimestamp = captura real (EXIF o declarada); sin ella, timestamp es la fecha de carga al sistema
        pushMeta(ev.captureTimestamp ? 'Fecha captura' : 'Fecha de carga', ev.captureTimestamp || ev.timestamp);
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
    // SECCIÓN: aex-custodia — el anexo como registro de custodia e integridad de las evidencias
    //
    // No repite lo que dice el informe de pruebas (acción, esperado, obtenido, dictamen). Lo une a él por tres datos:
    // identificador de la evidencia, caso y paso (solo la referencia) y huella corta. El índice de huellas completas
    // (64 caracteres) vive solo acá. Todo el contenido llega ya calculado en sec.custodia (core/aex-custodia.js, armado por
    // buildAexFromGestor); este renderer solo lo dibuja. Orden: resumen y controles, inventario, historia, cómo verificar,
    // cierre y, como apéndice, las evidencias en miniatura por caso de prueba.
    // ====================================================================
    const ANCHO_UTIL = T.pagina.anchoUtil;

    const nuevaHoja = (bloques) => { bloques[0] = Object.assign({}, bloques[0], { pageBreak: 'before' }); return bloques; };
    const parrafo = (txt, extra) => Object.assign({ text: txt, fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight, margin: [0, 0, 0, 6] }, extra || {});
    const nota = (txt, extra) => parrafo(txt, Object.assign({ fontSize: TS.chico, color: TC.textoSuave }, extra || {}));

    /** Celda de estado: «Conforme» en verde / «Revisar» en ámbar (el único color de estas tablas). */
    function celdaEstado(estado, fontSize) {
        const bien = estado === 'Conforme';
        return T.td(estado, { fontSize: fontSize, bold: true, alignment: 'center', color: bien ? TC.ok : TC.aviso, fillColor: bien ? TC.fondoOk : TC.fondoAviso });
    }

    /** Tabla del tema con letra y relleno según la cantidad de columnas; sin líneas verticales (mínimo ruido). */
    function tablaLimpia(anchos, filas, opciones) {
        const o = opciones || {};
        const t = T.tabla(anchos.length);
        const lay = T.layout(t.layout);
        lay.vLineWidth = function () { return 0; };
        lay.hLineColor = function () { return TC.lineaPie; };
        lay.hLineWidth = function (i, nodo) {
            if (i === 0 || i === nodo.table.body.length) return T.grosorLinea;
            return i === 1 ? T.grosorLinea : 0.4;
        };
        return {
            table: { widths: T.escalarAnchos(anchos, t.padTotal, ANCHO_UTIL), body: filas(o.fontSize || t.fontSize), headerRows: 1, dontBreakRows: true },
            layout: lay,
            margin: o.margin || [0, 0, 0, 0]
        };
    }

    function bloqueResumen(c) {
        const r = c.resumen || {};
        const celdas = [
            { l: 'EVIDENCIAS', v: r.evidencias },
            { l: 'CASOS', v: r.casos },
            { l: 'FOTOS DE CELULAR', v: r.fotosCelular },
            { l: 'REEMPLAZOS', v: r.reemplazos },
            { l: 'RETIRADAS', v: r.retiradas },
            { l: 'PUNTOS A REVISAR', v: r.puntosARevisar, color: r.puntosARevisar > 0 ? TC.aviso : TC.ok }
        ];
        return {
            table: {
                widths: celdas.map(() => '*'),
                body: [celdas.map((x) => ({
                    stack: [
                        { text: x.l, fontSize: TS.mini, bold: true, color: TC.textoSuave, characterSpacing: 0.5 },
                        { text: String(x.v == null ? 0 : x.v), fontSize: TS.kpi, bold: true, color: x.color || TC.primario, margin: [0, 2, 0, 0] }
                    ],
                    margin: [0, 2, 4, 4], border: [false, false, false, false]
                }))]
            },
            layout: T.layout('sinBorde'),
            margin: [0, 0, 0, 8]
        };
    }

    function bloqueControles(c) {
        return tablaLimpia([150, 54, 58, 249], (fs) => {
            const filas = [[T.th('Control', { fontSize: fs }), T.th('Estado', { fontSize: fs, alignment: 'center' }), T.th('Resultado', { fontSize: fs, alignment: 'center' }), T.th('Detalle', { fontSize: fs })]];
            (c.controles || []).forEach((k) => filas.push([
                T.td(k.titulo, { fontSize: fs }), celdaEstado(k.estado, fs), T.td(k.resultado, { fontSize: fs, alignment: 'center' }), T.td(k.detalle, { fontSize: fs, color: TC.textoSuave })
            ]));
            return filas;
        }, { margin: [0, 0, 0, 4] });
    }

    /** Resultado del caso en palabras («Pasa», «No pasa»...) y con el color del tema. Sin dato: «Sin resultado», nunca se supone. */
    function resultadoCaso(txt) {
        const t = String(txt || '').trim();
        const est = estadoStyle(t);
        const u = t.toUpperCase();
        const sinDato = !t || u === 'SIN RESULTADO';
        return { texto: sinDato ? 'Sin resultado' : t.charAt(0).toUpperCase() + t.slice(1).toLowerCase(), color: sinDato ? TC.textoTenue : est.color };
    }

    /** Columna «Estado» del inventario: el resultado del caso al que pertenece la evidencia y, debajo y en ámbar, lo que hay que mirar. */
    function celdaResultadoCaso(e, fs) {
        const r = resultadoCaso(e.casoResultado);
        const partes = [{ text: r.texto, bold: true, color: r.color }];
        if (e.marcas && e.marcas.length) partes.push({ text: '\n' + e.marcas.join('\n'), bold: true, color: TC.aviso });
        return T.td(partes, { fontSize: fs });
    }

    function bloqueInventario(c) {
        const evs = c.evidencias || [];
        return tablaLimpia([32, 62, 56, 66, 176, 76], (fs) => {
            const filas = [[T.th('ID', { fontSize: fs }), T.th('Caso · referencia', { fontSize: fs }), T.th('Origen', { fontSize: fs }), T.th('Formato y tamaño', { fontSize: fs }),
                T.th('SHA-256 completo (64 caracteres)', { fontSize: fs }), T.th('Estado', { fontSize: fs })]];
            evs.forEach((e) => filas.push([
                T.td(e.id, { fontSize: fs, bold: true }),
                T.td(e.tcId + (e.refTxt ? '\n' + e.refTxt : ''), { fontSize: fs }),
                T.td(e.origenTxt, { fontSize: fs }),
                T.td(e.formatoTxt, { fontSize: fs }),
                T.td(e.hash || 'sin imagen', { fontSize: TS.tablaDensa, color: TC.textoSuave }),
                celdaResultadoCaso(e, fs)
            ]));
            return filas;
        });
    }

    function bloqueHistoria(c) {
        const h = c.historia || { modo: 'apagada', filas: [] };
        const out = [];
        if (h.modo === 'apagada') {
            out.push(nota('La historia de reemplazos y retiradas no está habilitada en esta emisión.'));
            return out;
        }
        if (h.modo === 'sin-datos') {
            out.push(parrafo('No se pudo leer el registro de auditoría de evidencias del servidor al emitir este anexo: la historia no está disponible. No se afirma que no haya reemplazos ni retiradas.', { bold: true, color: TC.aviso }));
            return out;
        }
        out.push(nota(h.modo === 'todos'
            ? 'Todos los reemplazos y retiradas de evidencias registrados en el sistema, con quién y cuándo, y las huellas (anterior y nueva) tal como las guarda el registro de auditoría: los primeros 12 caracteres.'
            : 'Reemplazos y retiradas hechos sobre un caso que ya había sido finalizado y se reabrió, con quién y cuándo, y las huellas (anterior y nueva) tal como las guarda el registro de auditoría: los primeros 12 caracteres. Los reemplazos hechos mientras el caso se estaba ejecutando no figuran.'));
        if (!h.filas.length) {
            out.push(parrafo(h.modo === 'todos' ? 'No hay reemplazos ni retiradas registrados.' : 'No hay reemplazos ni retiradas posteriores a una finalización.', { bold: true }));
        } else {
            out.push(tablaLimpia([84, 46, 66, 90, 120, 105], (fs) => {
                const filas = [[T.th('Fecha y hora', { fontSize: fs }), T.th('Evidencia', { fontSize: fs }), T.th('Acción', { fontSize: fs }), T.th('Quién', { fontSize: fs }),
                    T.th('Huella anterior > nueva', { fontSize: fs }), T.th('Caso', { fontSize: fs })]];
                h.filas.forEach((f) => filas.push([
                    T.td(f.cuandoTxt, { fontSize: fs }), T.td(f.ev, { fontSize: fs, bold: true }), T.td(f.accion, { fontSize: fs, bold: true, color: TC.aviso }),
                    T.td(f.quien || '—', { fontSize: fs }), T.td(f.huellasTxt, { fontSize: fs, color: TC.textoSuave }), T.td(f.caso, { fontSize: fs })
                ]));
                return filas;
            }, { margin: [0, 0, 0, 4] }));
        }
        if (h.truncado) {
            out.push(nota('El registro de auditoría tiene más eventos de los que se pueden leer de una vez: esta historia puede estar incompleta.'));
        }
        if (h.sinDetalle > 0) {
            out.push(nota('Limitación del registro de auditoría: ' + h.sinDetalle + ' evidencia(s) reemplazada(s) o retirada(s) no se pueden identificar (el registro nombra hasta 4 por operación). No se completan.'));
        }
        return out;
    }

    function bloqueVerificar(c) {
        const paso = (n, t) => ({ columns: [{ text: n + '.', width: 16, bold: true, fontSize: TS.cuerpo, color: TC.secundario }, { text: t, fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight }], margin: [0, 0, 0, 3] });
        return [].concat(T.h1('CÓMO VERIFICAR UNA EVIDENCIA', { margenSuperior: 10 }), { unbreakable: true, stack: [
            paso(1, 'Ubicar la evidencia por su identificador, o por su caso y paso, en la columna «Caso · referencia» del inventario, y obtener su archivo de imagen (del sistema, o de la carpeta de evidencias del Tomo III digital).'),
            paso(2, 'Calcular su huella SHA-256. En Windows (PowerShell): Get-FileHash -Algorithm SHA256 archivo.png. En Linux o Mac: sha256sum archivo.png.'),
            paso(3, 'Comparar el resultado, carácter por carácter, con la columna «SHA-256 completo» del inventario. Si coincide, es la misma imagen que se registró; si difiere en un solo carácter, no lo es.'),
            paso(4, 'Para todo el conjunto: armar un archivo de texto con una línea por evidencia, «identificador, un espacio, huella completa», en orden de identificador, cada línea terminada con un salto de línea (LF, incluida la última), sin otros espacios. Calcular su SHA-256: debe dar la huella del conjunto del cierre.'),
            nota('La huella del propio PDF no puede escribirse dentro de él; el sistema la registra aparte al generarlo.', { margin: [0, 2, 0, 0] })
        ] });
    }

    function bloqueCierre(c) {
        const r = c.resumen || {};
        const k = (c.controles || []).find((x) => x.clave === 'huellaRecalculada');
        const m = c.manifiesto || {};
        const declaracion = k && k.estado === 'Conforme'
            ? 'A la fecha de emisión, la huella de cada una de las ' + r.evidencias + ' evidencias fue recalculada sobre la imagen guardada y coincide con la registrada.'
            : 'A la fecha de emisión, ' + (k ? k.resultado : 'ninguna') + ' huellas recalculadas coinciden con las registradas; el detalle está en los controles de completitud.';
        const partes = [r.evidencias + ' evidencias', r.reemplazos + ' reemplazo(s)', r.retiradas + ' retirada(s)', r.fotosCelular + ' foto(s) de celular', r.puntosARevisar + ' punto(s) a revisar'];
        return [].concat(T.h1('CIERRE', { margenSuperior: 10 }), { unbreakable: true, stack: [
            parrafo(partes.join(' · ') + '.', { bold: true, margin: [0, 0, 0, 3] }),
            parrafo('Huella del conjunto (SHA-256 de la lista «identificador huella» de las ' + (m.cantidad != null ? m.cantidad : r.evidencias) + ' evidencias con huella): ' + (m.huella || 'no disponible'), { fontSize: TS.chico, color: TC.textoSuave, margin: [0, 0, 0, 3] }),
            parrafo(declaracion + (r.puntosARevisar > 0 ? ' Los puntos a revisar no modifican ninguna huella; requieren una decisión de quien revisa.' : ''), { margin: [0, 0, 0, 0] })
        ] });
    }

    function celdaContacto(e) {
        if (!e) return { text: '', border: [false, false, false, false] };
        const fuente = e.miniatura || e.image;
        const img = fuente
            ? renderImageOnly(fuente, [104, 66], { textSoft: TC.textoSuave })
            : { text: '[sin imagen]', fontSize: TS.chico, italics: true, color: TC.textoSuave, alignment: 'center', margin: [0, 24, 0, 24] };
        if (img.image) img.evidenciaId = e.id;
        if (img.image && !e.miniatura) img.evidenciaAex = true;      // sin miniatura: el reductor del PDF achica la captura completa
        img.margin = [0, 0, 0, 3];
        return { stack: [
            img,
            { text: [{ text: e.id, bold: true, color: TC.primario }, { text: e.refTxt ? '  ' + e.refTxt : '', color: TC.textoSuave }], fontSize: TS.chico, margin: [0, 0, 0, 1] },
            { text: 'SHA-256 ' + (e.hashCorto ? e.hashCorto + '…' : 'sin imagen'), fontSize: TS.mini, color: TC.textoSuave },
            { text: (e.origen && e.origen !== 'pc' ? [e.origenTxt] : []).concat(e.marcas || []).join(' · ') || ' ', fontSize: TS.mini, bold: true, color: TC.aviso }
        ], margin: [4, 4, 4, 4] };
    }

    /**
     * Apéndice «Evidencias por caso de prueba»: las miniaturas agrupadas por caso, cada grupo con su encabezado (código, nombre
     * y resultado del caso). El encabezado se repite si el grupo sigue en la hoja siguiente y nunca queda solo al pie.
     */
    function bloqueContactos(c) {
        const evs = (c.evidencias || []).slice().sort((a, b) => a.orden - b.orden);
        const grupos = [];
        evs.forEach((e) => { const g = grupos.length && grupos[grupos.length - 1].tcId === e.tcId ? grupos[grupos.length - 1] : null; if (g) g.evs.push(e); else grupos.push({ tcId: e.tcId, nombre: e.casoNombre || '', resultado: e.casoResultado || '', evs: [e] }); });
        const vacia = () => [celdaContacto(null), celdaContacto(null), celdaContacto(null), celdaContacto(null)];
        const bloque = [].concat(
            T.h1('APÉNDICE · EVIDENCIAS POR CASO DE PRUEBA'),
            [nota('Las ' + evs.length + ' evidencias en miniatura, agrupadas por caso de prueba y ordenadas por paso, para ubicar una captura de un vistazo. La captura grande y su contexto están en el informe de pruebas; en ámbar, lo que hay que mirar.')]
        );
        if (!grupos.length) bloque.push({ table: { widths: ['*', '*', '*', '*'], body: [vacia()], dontBreakRows: true }, layout: T.layoutCaja(TC.lineaPie, 0.5, 'todo') });
        grupos.forEach((g) => {
            const r = resultadoCaso(g.resultado);
            const cab = { colSpan: 4, fillColor: TC.fondoNeutro, margin: [4, 3, 4, 3], columns: [
                { width: '*', text: [{ text: g.tcId, bold: true, color: TC.primario }, { text: g.nombre ? '   ' + g.nombre : '', color: TC.texto }], fontSize: TS.chico },
                { width: 'auto', text: [{ text: g.evs.length + (g.evs.length === 1 ? ' evidencia' : ' evidencias') + '  ·  ', color: TC.textoSuave }, { text: r.texto, bold: true, color: r.color }], fontSize: TS.chico, alignment: 'right' }
            ] };
            const filas = [[cab, {}, {}, {}]];
            for (let i = 0; i < g.evs.length; i += 4) {
                const fila = g.evs.slice(i, i + 4).map(celdaContacto);
                while (fila.length < 4) fila.push(celdaContacto(null));
                filas.push(fila);
            }
            bloque.push({ table: { widths: ['*', '*', '*', '*'], body: filas, headerRows: 1, keepWithHeaderRows: 1, dontBreakRows: true }, layout: T.layoutCaja(TC.lineaPie, 0.5, 'todo'), margin: [0, 0, 0, 10] });
        });
        return nuevaHoja(bloque);
    }

    function renderCustodia(sec) {
        const c = sec.custodia || {};
        const out = [];
        out.push(...T.h1('RESUMEN Y CONTROLES DE COMPLETITUD'));
        out.push(parrafo('Este anexo es el registro de custodia de las evidencias: permite comprobar que las imágenes son las originales, que no falta ninguna y qué se hizo con cada una. No repite lo que ya dice el informe' + (c.informeCodigo ? ' ' + c.informeCodigo : ' de pruebas') + ' (acciones, resultados esperados y obtenidos, dictamen). Se une con él por tres datos: el identificador de la evidencia, el caso y paso, y la huella corta.'));
        out.push(bloqueResumen(c));
        out.push(bloqueControles(c));
        out.push(...[].concat(T.h1('INVENTARIO DE EVIDENCIAS', { margenSuperior: 14 }), [nota('Una fila por evidencia vigente, ordenadas por identificador. «Caso · referencia» indica el paso o el criterio de aceptación al que apunta la evidencia: su texto está en el informe. «Estado» es el resultado del caso de prueba al que pertenece la evidencia; debajo, en ámbar, lo que hay que mirar.')], [bloqueInventario(c)]));
        out.push(...[].concat(T.h1('HISTORIA DE LAS EVIDENCIAS', { margenSuperior: 14 }), bloqueHistoria(c)));
        out.push(...bloqueVerificar(c));
        out.push(...bloqueCierre(c));
        out.push(...bloqueContactos(c));
        return out;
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
        const conCustodia = secciones.some((x) => x && x.tipo === 'aex-custodia');
        if (!conCustodia) out.push({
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
                const titulo = sec.titulo ? (num != null ? `${num}. ${sec.titulo}` : sec.titulo) : null;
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
                case 'aex-custodia': contentBlock = renderCustodia(sec); titleBlock = []; break;
                // Con el anexo de custodia, 'aex-registro-tc' solo lleva los datos (imágenes, huellas) que usan el Tomo III y el Libro: no se dibuja.
                case 'aex-registro-tc': contentBlock = conCustodia ? [] : renderRegistroTc(sec, tb); if (conCustodia) titleBlock = []; break;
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
