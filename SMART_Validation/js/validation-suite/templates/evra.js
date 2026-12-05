/* ====================================================================
   VALIDATION SUITE — RENDERER EVRA
   Evaluación de Riesgo de Planilla de Cálculo (GxP/GAMP 5).

   Tipos soportados además de los compartidos:
   - tabla-riesgos : Matriz de riesgos con control propuesto, riesgo inherente y residual (coloreados).
     Escala v2 (document.escalaRiesgo = "v2"): severidad 1-5, probabilidad 1-3 y detectabilidad 1-3; el nivel
     se calcula con VS.riskScale (templates/ra.js, unica definicion de la escala). Sin el campo: matriz anterior
     Probabilidad x Severidad (Baja/Media/Alta), solo para leer planillas ya evaluadas.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) { console.error('[evra.js] ValidationSuite no está cargado'); return; }

    // Colores de nivel de riesgo
    const RISK_COLORS = {
        Alto:  { bg: T.color.fondoError, text: T.color.error, bold: true },
        Medio: { bg: T.color.fondoAviso, text: T.color.aviso, bold: true },
        Bajo:  { bg: T.color.fondoOk, text: T.color.ok, bold: true }
    };

    function riskCell(nivel, tb) {
        const C = RISK_COLORS[nivel] || { bg: T.color.fondoNeutro, text: T.color.textoSuave, bold: false };
        return {
            text: nivel || '—',
            fontSize: T.tamano.tabla,
            bold: C.bold,
            color: C.text,
            fillColor: C.bg,
            alignment: 'center',
            margin: [2, 3, 2, 3]
        };
    }

    // Celda de nivel v2: nivel e indice calculados con la escala unica (no se confia en el texto del JSON).
    function nivelCellV2(res, tb) {
        if (!res || !res.nivel) return riskCell(null, tb);
        const rs = VS.riskScale;
        const nombre = res.nivel.charAt(0) + res.nivel.slice(1).toLowerCase();
        const c = riskCell(nombre, tb);
        c.text = nombre + '\n(' + res.indice + ')';
        c.color = rs.COLORES[res.nivel] || c.color;
        return c;
    }

    function numCell(v, fill) {
        return { text: v == null || v === '' ? '—' : String(v), fontSize: T.tamano.tabla, bold: true, alignment: 'center', fillColor: fill, margin: [2, 3, 2, 3] };
    }

    function renderTablaRiesgosV2(sec, tb) {
        const C = tb.VS_COLORS;
        const rs = VS.riskScale;
        const riesgos = sec.riesgos || [];
        const body = [[
            tb.vsTh('ID',            { alignment: 'center' }),
            tb.vsTh('Categoría'),
            tb.vsTh('Descripción / Causa / Efecto GxP'),
            tb.vsTh('S',             { alignment: 'center' }),
            tb.vsTh('P',             { alignment: 'center' }),
            tb.vsTh('D',             { alignment: 'center' }),
            tb.vsTh('R.I.',          { alignment: 'center' }),
            tb.vsTh('Control propuesto'),
            tb.vsTh('P res.',        { alignment: 'center' }),
            tb.vsTh('D res.',        { alignment: 'center' }),
            tb.vsTh('R.R.',          { alignment: 'center' })
        ]];
        riesgos.forEach((r, i) => {
            const bg = T.cebra(i);
            const c = rs.clasificarRiesgoEvra(r, 'v2');
            const desc = [
                r.descripcion || '',
                r.causa ? `\nCausa: ${r.causa}` : '',
                r.efectoGxP ? `\nEfecto GxP: ${r.efectoGxP}` : ''
            ].join('');
            body.push([
                tb.vsTd(r.id || '', { alignment: 'center', bold: true, fillColor: bg, fontSize: T.tamano.chico }),
                tb.vsTd(r.categoria || '', { fillColor: bg, fontSize: T.tamano.chico, bold: true }),
                { text: desc, fontSize: T.tamano.chico, fillColor: bg, margin: [4, 3, 4, 3], lineHeight: 1.3 },
                numCell(r.severidad, bg), numCell(r.probabilidad, bg), numCell(r.detectabilidad, bg),
                nivelCellV2(c.inherente, tb),
                { text: r.control || '', fontSize: T.tamano.chico, fillColor: bg, margin: [4, 3, 4, 3], lineHeight: 1.3 },
                numCell(r.probabilidadResidual, bg), numCell(r.detectabilidadResidual, bg),
                nivelCellV2(c.residual, tb)
            ]);
        });
        return [{
            text: [
                { text: 'S', bold: true }, ' = Severidad (1-5)   ',
                { text: 'P', bold: true }, ' = Probabilidad (1-3)   ',
                { text: 'D', bold: true }, ' = Detectabilidad (3 = difícil de detectar)   ',
                { text: 'R.I.', bold: true }, ' = Riesgo Inherente (S×P×D)   ',
                { text: 'P res. / D res.', bold: true }, ' = con el control aplicado   ',
                { text: 'R.R.', bold: true }, ' = Riesgo Residual (misma S)'
            ],
            fontSize: T.tamano.chico, color: C.textSoft, margin: [0, 0, 0, 6]
        }, {
            table: {
                widths: tb.vsScaleWidths([26, 56, 112, 18, 18, 18, 32, 92, 20, 20, 32]),
                body,
                headerRows: 1
            },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 0]
        }];
    }

    function renderTablaRiesgos(sec, tb) {
        if (currentEscala === 'v2' && VS.riskScale) return renderTablaRiesgosV2(sec, tb);
        const C = tb.VS_COLORS;
        const riesgos = sec.riesgos || [];

        const headerRow = [
            tb.vsTh('ID',            { alignment: 'center' }),
            tb.vsTh('Categoría'),
            tb.vsTh('Descripción / Causa / Efecto GxP'),
            tb.vsTh('P',             { alignment: 'center' }),
            tb.vsTh('S',             { alignment: 'center' }),
            tb.vsTh('R.I.',          { alignment: 'center' }),
            tb.vsTh('Control propuesto'),
            tb.vsTh('R.R.',          { alignment: 'center' })
        ];

        const body = [headerRow];

        riesgos.forEach((r, i) => {
            const bg = T.cebra(i);
            const desc = [
                r.descripcion || '',
                r.causa ? `\nCausa: ${r.causa}` : '',
                r.efectoGxP ? `\nEfecto GxP: ${r.efectoGxP}` : ''
            ].join('');

            body.push([
                tb.vsTd(r.id || '', { alignment: 'center', bold: true, fillColor: bg, fontSize: T.tamano.chico }),
                tb.vsTd(r.categoria || '', { fillColor: bg, fontSize: T.tamano.chico, bold: true }),
                { text: desc, fontSize: T.tamano.chico, fillColor: bg, margin: [4, 3, 4, 3], lineHeight: 1.3 },
                riskCell(r.probabilidad, tb),
                riskCell(r.severidad, tb),
                riskCell(r.riesgoInherente, tb),
                { text: r.control || '', fontSize: T.tamano.chico, fillColor: bg, margin: [4, 3, 4, 3], lineHeight: 1.3 },
                riskCell(r.riesgoResidual, tb)
            ]);
        });

        const out = [];

        // Leyenda P/S/RI/RR
        out.push({
            text: [
                { text: 'P', bold: true }, ' = Probabilidad   ',
                { text: 'S', bold: true }, ' = Severidad   ',
                { text: 'R.I.', bold: true }, ' = Riesgo Inherente   ',
                { text: 'R.R.', bold: true }, ' = Riesgo Residual'
            ],
            fontSize: T.tamano.chico, color: C.textSoft, margin: [0, 0, 0, 6]
        });

        out.push({
            table: {
                widths: tb.vsScaleWidths([28, 70, 135, 22, 22, 28, 110, 28]),
                body,
                headerRows: 1
            },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 0]
        });

        return out;
    }

    // Encabezado de la planilla (aparece después de la portada)
    function renderSpreadsheetBadge(spreadsheet, tb) {
        if (!spreadsheet) return [];
        const C = tb.VS_COLORS;
        return [{
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: '📋 PLANILLA EVALUADA', fontSize: T.tamano.tabla, bold: true, color: C.primary, margin: [0, 0, 0, 4] },
                        {
                            columns: [
                                { text: [{ text: 'Archivo: ', bold: true }, spreadsheet.fileName || '—'], fontSize: T.tamano.tabla, width: '*' },
                                { text: [{ text: 'Categoría GAMP: ', bold: true }, spreadsheet.gampCategory || 'Cat 4'], fontSize: T.tamano.tabla, width: 120, alignment: 'right' }
                            ]
                        },
                        { text: [{ text: 'Propósito: ', bold: true }, spreadsheet.purpose || '—'], fontSize: T.tamano.tabla, margin: [0, 2, 0, 0] }
                    ],
                    fillColor: C.bgBlueLight,
                    margin: [10, 8, 10, 8]
                }]]
            },
            layout: T.layoutRegla(C.secondary, 1),
            margin: [0, 0, 0, 14]
        }];
    }

    // ====================================================================
    // RENDERER PRINCIPAL
    // ====================================================================
    let currentEscala = 'v1';

    VS.registerRenderer('EVRA', function renderEVRA(data) {
        currentEscala = VS.riskScale ? VS.riskScale.escalaDeDocumento(data) : 'v1';
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];

        // Badge de planilla evaluada
        out.push(...renderSpreadsheetBadge(data.spreadsheet, tb));

        const numberer = (VS.shared && VS.shared.createSectionNumberer)
            ? VS.shared.createSectionNumberer() : (() => null);

        secciones.forEach((sec, idx) => {
            const num = numberer(sec);
            let titleBlock = [];
            if (sec.tipo !== 'subseccion') {
                const titulo = sec.titulo ? (num != null ? `${num}. ${sec.titulo}` : sec.titulo) : null;
                if (titulo) titleBlock = tb.sectionTitle(titulo, { marginTop: idx === 0 ? 0 : 10 });
            }

            let contentBlock = [];
            switch (sec.tipo) {
                case 'texto':              contentBlock = shared.renderTexto(sec, tb); break;
                case 'tabla':              contentBlock = shared.renderTabla(sec, tb); break;
                case 'tabla-info':         contentBlock = shared.renderTablaInfo(sec, tb); break;
                case 'subseccion':         contentBlock = shared.renderSubseccion(sec, tb); break;
                case 'caja-nota':          contentBlock = shared.renderCajaNota(sec, tb); break;
                case 'caja-criterio':      contentBlock = shared.renderCajaCriterio(sec, tb); break;
                case 'caja-conclusion':    contentBlock = shared.renderCajaConclusion(sec, tb); break;
                case 'tabla-riesgos':      contentBlock = renderTablaRiesgos(sec, tb); break;
                case 'firmas-horizontales': contentBlock = (VS.shared && VS.shared.renderFirmasHorizontal) ? VS.shared.renderFirmasHorizontal(sec, tb) : []; titleBlock = []; break;
                default:
                    contentBlock = [{ text: `[Tipo desconocido: ${sec.tipo}]`, color: T.color.error, margin: [0, 0, 0, 10] }];
            }
            out.push(...titleBlock, ...contentBlock);
        });

        return out;
    });

})(window);
