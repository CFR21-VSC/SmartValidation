/* ====================================================================
   VALIDATION SUITE — RENDERER RRM
   Regulatory Requirements Matrix (ex-MCN, Matriz de Cumplimiento Normativo).
   Documento DIFERENCIADOR del paquete: mapea cada articulo/punto de las
   normas regulatorias aplicables (ANMAT 4159/2023, 21 CFR Part 11, EU
   Annex 11, ICH Q9 R1, GAMP 5) a los URS del sistema, con estado
   coloreado (CUMPLE/PARCIAL/GAP/N/A) y trazabilidad bidireccional a RA
   y TC-OQ.

   Estructura del RRM (formato unico):
   1. Proposito y alcance (texto + lista incluido/excluido)
   2. Metodologia de mapeo
   3. Una matriz de cumplimiento (tabla-norma) por marco: ANMAT Disp.
      4159/2023 Anexo 6, 21 CFR Part 11, EU GMP Annex 11, GAMP 5
   4. Analisis de brechas regulatorias (solo si hay GAPs)
      - Tabla resumen de GAPs
      - Tarjeta detallada por cada GAP (tarjeta-gap-rrm)
   5. Resumen de cumplimiento por marco normativo
   6. Conclusion normativa (caja-conclusion)
   La portada y el bloque de firmas los arma el motor comun del documento.

   Tipos de seccion soportados:
   - Todos los compartidos
   - tabla-norma : matriz por cada norma con columna Estado coloreada
     (CUMPLE/PARCIAL/GAP/N/A). Soporta sub-headers de capitulo o subpart.
   - tarjeta-gap-rrm : tarjeta detallada por GAP con header de color por
     severidad (Mayor=rojo / Menor=naranja). Flag visual "REQUIERE FIRMA
     FORMAL" cuando aplica.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) {
        console.error('[rrm.js] ValidationSuite no esta cargado');
        return;
    }

    // Estados de cumplimiento — colores semanticos
    function estadoColor(estado) {
        const e = (estado || '').toUpperCase().trim();
        if (e === 'CUMPLE') return { color: T.color.ok, bg: T.color.fondoOk };
        if (e === 'PARCIAL') return { color: T.color.aviso, bg: T.color.fondoAviso };
        if (e === 'GAP' || e === 'NO CUMPLE') return { color: T.color.error, bg: T.color.fondoError };
        if (e === 'N/A' || e === 'NA') return { color: T.color.textoTenue, bg: T.color.fondoSuave };
        return { color: T.color.texto, bg: null };
    }

    // Severidad de GAP — colores del header de tarjeta
    function severidadGapColor(severidad) {
        const s = (severidad || '').toUpperCase();
        if (s.includes('MAYOR')) return T.color.error;   // rojo
        if (s.includes('MENOR')) return T.color.aviso;   // naranja
        if (s.includes('CRITICO') || s.includes('CRÍTICO')) return T.color.error;  // rojo oscuro
        return T.color.textoTenue;  // gris
    }

    // ====================================================================
    // TIPO NUEVO: TABLA-NORMA
    //
    // Estructura JSON:
    // {
    //   "tipo": "tabla-norma",
    //   "titulo": "8.1. ANMAT 4159/2023 Anexo 6",
    //   "intro": "Norma de referencia: ...",
    //   "cobertura": "17/17 puntos evaluados | 13 CUMPLEN | 4 PARCIAL/GAP",
    //   "filas": [
    //     { "subheader": "SUBPART B — REGISTROS ELECTRÓNICOS" }, // opcional
    //     {
    //       "punto": "1",
    //       "requisito": "Texto resumido del requisito normativo",
    //       "aplica": "Sí",
    //       "estado": "CUMPLE",
    //       "urs": "URS-NF-001 | URS-NF-003",
    //       "raRef": "HLRA §1 | IRO = 32",
    //       "tcOq": "TC-OQ-001 al TC-OQ-006",
    //       "observaciones": "Texto de controles aplicados"
    //     }
    //   ]
    // }
    // ====================================================================
    function renderTablaNorma(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 6]
            });
        }

        if (sec.cobertura) {
            out.push({
                text: sec.cobertura,
                fontSize: T.tamano.tabla, italics: true, color: C.primary,
                margin: [0, 0, 0, 8]
            });
        }

        // Header denso (fontSize 8, margin lateral 3) para tablas con muchas columnas
        const thN = (text, extra) => tb.vsTh(text, Object.assign({ fontSize: T.tamano.chico, margin: [3, 6, 3, 6] }, extra || {}));
        const body = [[
            thN('Punto', { alignment: 'center' }),
            thN('Requisito Normativo'),
            thN('Aplic.', { alignment: 'center' }),
            thN('Estado', { alignment: 'center' }),
            thN('URS Vinculados'),
            thN('RA Ref.', { alignment: 'center' }),
            thN('TC-OQ', { alignment: 'center' }),
            thN('Observaciones / Controles')
        ]];

        const filas = sec.filas || [];
        filas.forEach((f, i) => {
            // Sub-header de capitulo / subpart
            if (f && typeof f === 'object' && f.subheader != null) {
                body.push([{
                    text: f.subheader,
                    bold: true,
                    color: T.color.blanco,
                    fillColor: C.primary,
                    fontSize: T.tamano.tabla,
                    colSpan: 8,
                    margin: [4, 4, 4, 4]
                }, {}, {}, {}, {}, {}, {}, {}]);
                return;
            }

            const bg = T.cebra(i);
            const est = estadoColor(f.estado);

            body.push([
                tb.vsTd(f.punto || '', { bold: true, color: C.primary, fillColor: bg, alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTd(f.requisito || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.3 }),
                tb.vsTd(f.aplica || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTd(f.estado || '', {
                    bold: true,
                    color: est.color,
                    fillColor: est.bg || bg,
                    alignment: 'center',
                    fontSize: T.tamano.chico
                }),
                tb.vsTd(f.urs || '', { fillColor: bg, fontSize: T.tamano.mini, lineHeight: 1.3 }),
                tb.vsTd(f.raRef || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.mini, italics: true }),
                tb.vsTd(f.tcOq || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.mini, italics: true }),
                tb.vsTd(f.observaciones || '', { fillColor: bg, fontSize: T.tamano.mini, lineHeight: 1.3 })
            ]);
        });

        // Anchos: total = 407 (CONTENT_WIDTH 455 - 48 padding denso, 8 cols × 6)
        // Punto 42 | Requisito 64 | Aplic. 18 | Estado 32 | URS 52 | RA 58 | TC 52 | Obs. 89
        // Punto ampliado para que §11.10(a) no rompa en 4 líneas; Obs. más ancha para controles
        // La columna «Aplic.» necesita 35 pt para su encabezado (con menos pdfMake la ensancha a costa de la ultima): se fijan los anchos
        // ya resueltos para que la tabla y las tablas anidadas de abajo tengan exactamente las mismas columnas.
        const widths = tb.vsScaleWidths([42, 64, 18, 32, 52, 58, 52, 89], 6);
        const faltaAplic = Math.max(0, 35 - widths[2]);
        widths[2] += faltaAplic; widths[7] -= faltaAplic;
        const layoutDenso = tb.vsTableLayoutDense();

        // Una franja de grupo nunca queda como ultima fila de una pagina con sus puntos en la siguiente: la franja y la primera fila
        // de su grupo se arman como UNA fila de la tabla (indivisible por dontBreakRows). La fila tiene una celda de ancho completo con
        // una tabla anidada de dos filas (franja + primera fila) con los mismos anchos y el mismo layout; el margen negativo de la celda
        // anula el relleno de la tabla madre, asi las lineas de columna de la fila anidada coinciden con las del resto de la tabla.
        const padH = layoutDenso.paddingLeft(0), padV = layoutDenso.paddingTop(0);
        for (let i = 1; i < body.length - 1; i++) {
            const fila = body[i], sig = body[i + 1];
            if (!(fila[0] && fila[0].colSpan === 8) || (sig[0] && sig[0].colSpan === 8)) continue;
            const anidada = { table: { widths: widths.slice(), body: [fila, sig], dontBreakRows: true }, layout: tb.vsTableLayoutDense() };
            body.splice(i, 2, [{ stack: [anidada], colSpan: 8, margin: [-padH - 0.6, -padV, -padH, -padV] }, {}, {}, {}, {}, {}, {}, {}]);
        }

        out.push({
            table: {
                widths: widths,
                body: body,
                headerRows: 1,
                dontBreakRows: true,
                keepWithHeaderRows: 1
            },
            layout: layoutDenso,
            margin: [0, 0, 0, 12],
            pegarSubencabezados: true   // las filas franja+primera fila miden mas que una fila comun: no se las corta por dentro (ver ajustarPaginacion)
        });

        return out;
    }

    // ====================================================================
    // TIPO NUEVO: TARJETA-GAP-RRM
    //
    // Estructura JSON:
    // {
    //   "tipo": "tarjeta-gap-rrm",
    //   "id": "GAP-002",
    //   "severidad": "GAP Mayor",   // GAP Mayor | GAP Menor | NC Critico | NC Menor
    //   "titulo": "Sin Firma Electrónica Nativa",
    //   "norma": "ANMAT 4159/2023 Anexo 6, punto 14 | 21 CFR Part 11 Subpart C | EU Annex 11 Point 14",
    //   "requisito": "Texto del requisito",
    //   "impacto": "MEDIO — Texto del impacto GxP",
    //   "descripcion": "Texto descriptivo",
    //   "ursAfectados": "Exclusión URS §9 | URS-NF-004",
    //   "controlesCompensatorios": "Texto de controles. Puede ser array de strings tambien.",
    //   "accion": "Texto de accion requerida",
    //   "requiereFirma": true   // opcional, agrega flag visual destacado
    // }
    // ====================================================================
    function renderTarjetaGapRrm(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        const headerColor = severidadGapColor(sec.severidad);
        const idLabel = sec.id || 'GAP-XXX';
        const titulo = sec.titulo || 'Brecha sin titulo';
        const severidad = sec.severidad || '';

        // Header de la tarjeta: ID + severidad + titulo
        const headerCell = {
            stack: [
                {
                    text: [
                        { text: idLabel + '  ', bold: true, fontSize: T.tamano.sub, color: T.color.blanco },
                        severidad ? { text: '— ' + severidad + '  ', italics: true, fontSize: T.tamano.cuerpo, color: T.color.blanco } : '',
                        { text: '— ' + titulo, bold: true, fontSize: T.tamano.sub, color: T.color.blanco }
                    ]
                }
            ],
            fillColor: headerColor,
            margin: [10, 8, 10, 8]
        };

        // Cuerpo de la tarjeta: tabla key-value
        const labelStyle = { bold: true, color: C.primary, fontSize: T.tamano.tabla };
        const valueStyle = { fontSize: T.tamano.tabla, color: C.text, lineHeight: 1.35 };

        const rows = [];

        function addRow(label, value, opts) {
            if (value == null || value === '') return;
            const valueText = Array.isArray(value) ? value.join(' ') : value;
            rows.push([
                tb.vsTd(label, Object.assign({}, labelStyle, { fillColor: C.bgSoft, margin: [8, 6, 6, 6] })),
                tb.vsTd(valueText, Object.assign({}, valueStyle, opts || {}, { margin: [8, 6, 8, 6] }))
            ]);
        }

        addRow('Norma(s)', sec.norma);
        addRow('Requisito', sec.requisito);
        addRow('Impacto GxP', sec.impacto, { bold: true });
        addRow('Descripción', sec.descripcion);
        addRow('URS Afectados', sec.ursAfectados, { italics: true });

        // Controles compensatorios — soporta array o string
        if (sec.controlesCompensatorios) {
            const cc = sec.controlesCompensatorios;
            if (Array.isArray(cc)) {
                rows.push([
                    tb.vsTd('Controles Compensatorios', Object.assign({}, labelStyle, { fillColor: C.bgSoft, margin: [8, 6, 6, 6] })),
                    {
                        ol: cc.map(t => ({ text: t, fontSize: T.tamano.tabla, color: C.text, margin: [0, 0, 0, 3] })),
                        margin: [8, 6, 8, 6]
                    }
                ]);
            } else {
                addRow('Controles Compensatorios', cc);
            }
        }

        addRow('Acción Requerida', sec.accion);

        // Si la tarjeta es mas alta que una pagina no puede ser un bloque indivisible; entonces se pegan los extremos: el encabezado
        // viaja con la primera fila de campos y, cuando hay firma formal, la ultima fila viaja con la franja. Asi ni el encabezado
        // queda solo al pie de una pagina ni la franja queda sola (o partida) al comienzo de la siguiente.
        const layoutCampos = T.layoutCaja(C.border, 0.5, 'todo');
        const tablaCampos = (filas) => ({
            table: { widths: [110, '*'], body: filas, dontBreakRows: true },
            layout: layoutCampos
        });
        const franja = {
            table: {
                widths: ['*'],
                body: [[{
                    text: 'REQUIERE FIRMA FORMAL DEL PROCESS OWNER + GERENTE QA',
                    bold: true,
                    fontSize: T.tamano.cuerpo,
                    color: T.color.error,
                    fillColor: T.color.fondoAviso,
                    alignment: 'center',
                    margin: [10, 6, 10, 6]
                }]],
                dontBreakRows: true
            },
            layout: T.layoutCaja(T.color.error, 1, 'lr'),
            margin: [0, 4, 0, 0]
        };
        const requiereFirma = sec.requiereFirma === true;
        const cabecera = {
            table: { widths: ['*'], body: [[headerCell]] },
            layout: 'noBorders',
            margin: [0, 0, 0, 0]
        };

        const primera = rows.length ? [rows.shift()] : null;
        const ultima = requiereFirma && rows.length ? [rows.pop()] : null;
        const childrenStack = [];
        if (primera) {
            const cabeza = [cabecera, tablaCampos(primera)];
            if (requiereFirma && !ultima && !rows.length) cabeza.push(franja);
            childrenStack.push({ unbreakable: true, stack: cabeza });
        } else {
            childrenStack.push(cabecera);
        }
        if (rows.length) childrenStack.push(tablaCampos(rows));
        if (ultima) childrenStack.push({ unbreakable: true, stack: [tablaCampos(ultima), franja] });
        else if (requiereFirma && !(primera && !rows.length)) childrenStack.push(franja);

        out.push({
            unbreakable: true,
            stack: childrenStack,
            margin: [0, 0, 0, 12]
        });

        return out;
    }

    // ====================================================================
    // Wrap unbreakable solo para tablas chicas (<=6 filas)
    // ====================================================================
    function maybeWrapUnbreakable(sec, titleBlock, contentBlock) {
        const TABLE_TYPES = ['tabla-info'];
        const rowCount = (sec.filas || sec.preguntas || []).length;

        if (TABLE_TYPES.includes(sec.tipo) && rowCount > 0 && rowCount <= 8) {
            return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        }
        if (sec.tipo === 'tabla' && rowCount > 0 && rowCount <= 6) {
            return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        }
        return [...titleBlock, ...contentBlock];
    }

    // ====================================================================
    // RENDERER PRINCIPAL
    // ====================================================================
    VS.registerRenderer('RRM', function renderRRM(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];

        const numberer = (VS.shared && VS.shared.createSectionNumberer) ? VS.shared.createSectionNumberer() : (() => null);
        secciones.forEach((sec, idx) => {
            const num = numberer(sec);

            let titleBlock = [];
            if (sec.tipo !== 'subseccion' && sec.tipo !== 'tarjeta-gap-rrm') {
                const titulo = sec.titulo ? (num != null ? `${num}. ${sec.titulo}` : sec.titulo) : null;
                if (titulo) {
                    titleBlock = tb.sectionTitle(titulo, { marginTop: idx === 0 ? 0 : 10 });
                }
            }

            let contentBlock = [];
            switch (sec.tipo) {
                case 'texto': contentBlock = shared.renderTexto(sec, tb); break;
                case 'lista-incluido-excluido': contentBlock = shared.renderIncluidoExcluido(sec, tb); break;
                case 'tabla': contentBlock = shared.renderTabla(sec, tb); break;
                case 'tabla-info': contentBlock = shared.renderTablaInfo(sec, tb); break;
                case 'subseccion': contentBlock = shared.renderSubseccion(sec, tb); break;
                case 'caja-nota': contentBlock = shared.renderCajaNota(sec, tb); break;
                case 'caja-justificacion': contentBlock = shared.renderCajaJustificacion(sec, tb); break;
                case 'caja-criterio': contentBlock = shared.renderCajaCriterio(sec, tb); break;
                case 'caja-conclusion': contentBlock = shared.renderCajaConclusion(sec, tb); break;
                case 'tabla-norma': contentBlock = renderTablaNorma(sec, tb); break;
                case 'tarjeta-gap-rrm': contentBlock = renderTarjetaGapRrm(sec, tb); break;
                case 'firmas-horizontales': contentBlock = (VS.shared && VS.shared.renderFirmasHorizontal) ? VS.shared.renderFirmasHorizontal(sec, tb) : []; titleBlock = []; break;
                default:
                    contentBlock = [{
                        text: `[Tipo de seccion desconocido: ${sec.tipo}]`,
                        color: T.color.error, margin: [0, 0, 0, 12]
                    }];
            }

            out.push(...maybeWrapUnbreakable(sec, titleBlock, contentBlock));
        });

        return out;
    });

})(window);
