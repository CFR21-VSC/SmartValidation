/* ====================================================================
   VALIDATION SUITE — RENDERER IRA
   Infrastructure Risk Assessment (Analisis de Riesgos de Infraestructura).
   Documento que evalua los riesgos individuales de cada componente
   tecnico del sistema (software, infraestructura, seguridad) para
   determinar el alcance y profundidad de verificacion en el PIQ
   (Installation Qualification Protocol).

   Escala de riesgo: la MISMA que el RA y los demas documentos que evaluan riesgo
   (claude-desktop-skills/_escala-de-riesgo.md; VS.riskScale en ra.js). Un IRA nuevo declara
   document.escalaRiesgo = "v2" y se evalua con S x P x D (S 1-5, P y D 1-3). Un IRA sin el
   campo es anterior: se lee con su escala anterior (P x G x I), que vive solo en VS.riskScale.

   Dos disposiciones. Si alguna fila de la matriz trae `Pres`, la matriz muestra el
   riesgo inicial (S, P, D) y el residual (P res, D res, RR), con el motivo de la
   severidad junto a S, y el alcance del IQ lista la evidencia de cada componente.
   Sin `Pres` (documentos anteriores) la disposicion es la de siempre.

   Diferencias clave con RA:
   - El IRA sin residual evalua el componente "as-is" (no hay RR). En los dos casos
     la profundidad del IQ sale del riesgo inicial.
   - Granularidad por componente (servidor, BD, firewall, modulo),
     no por modo de fallo.
   - Sub-headers por categoria (Software / Infraestructura / Seguridad).

   Estructura tipica del IRA:
   1. Proposito
   2. Metodologia (escalas-ira)
   3. Matriz de Riesgos por Componente (tabla-componentes-ira)
   4. Resumen de Resultados (tabla normal)
   5. Alcance de Verificacion en el PIQ (tabla-alcance-piq)
   6. Conclusion (caja-conclusion)
   7. Referencias

   Tipos de seccion soportados:
   - Todos los compartidos (texto, tabla, tabla-info, subseccion,
     lista-incluido-excluido, caja-nota, caja-justificacion,
     caja-criterio, caja-conclusion)
   - escalas-ira : 4 mini tablas en grid con las escalas del IRA (v2: S, P, D;
     anterior: P, G, I) y niveles de profundidad de IQ (BAJO/MEDIO/ALTO).
   - tabla-componentes-ira : matriz principal con columnas S/P/D/Riesgo (v2) o
     P/G/I/IRA (anterior) coloreadas por nivel + Verificacion IQ + TC-IQ.
   - tabla-alcance-piq : tabla detallada de criterios de aceptacion
     por componente para el PIQ.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) {
        console.error('[ira.js] ValidationSuite no esta cargado');
        return;
    }

    // Niveles y colores: los cortes NO estan aca; salen de VS.riskScale (templates/ra.js), segun la escala
    // que declara el documento (document.escalaRiesgo; sin campo, la escala anterior del IRA).
    const COLOR_NIVEL = { BAJO: T.color.ok, MEDIO: T.color.aviso, ALTO: T.color.error };
    const VERIFICACION = { BAJO: 'Básica', MEDIO: 'Estándar', ALTO: 'Exhaustiva' };

    function infoNivel(nivel) {
        if (!nivel) return { nivel: '—', color: T.color.textoTenue, verificacion: '—' };
        return { nivel: nivel, color: COLOR_NIVEL[nivel], verificacion: VERIFICACION[nivel] };
    }

    function nivelIRA(score, escala, s) {
        const rs = VS.riskScale;
        return infoNivel(rs ? rs.nivelIra(score, escala, s) : null);
    }

    function escalaDe(data) {
        return VS.riskScale ? VS.riskScale.escalaDeDocumento(data) : 'v1';
    }

    // ====================================================================
    // TIPO NUEVO: ESCALAS-IRA
    //
    // Estructura JSON:
    // {
    //   "tipo": "escalas-ira",
    //   "titulo": "2. METODOLOGÍA: IRA = P × G × I",
    //   "intro": "Texto introductorio opcional",
    //   "escalaP": [
    //     { "valor": 1, "nivel": "Bajo", "descripcion": "Sin vinculación directa a proceso GxP" },
    //     ...
    //   ],
    //   "escalaG": [...],
    //   "escalaI": [...],
    //   "niveles": [
    //     { "rango": "1-4", "nivel": "BAJO", "verificacion": "Verificación Básica" },
    //     { "rango": "5-8", "nivel": "MEDIO", "verificacion": "Verificación Estándar" },
    //     { "rango": "9-27", "nivel": "ALTO", "verificacion": "Verificación Exhaustiva" }
    //   ],
    //   "nota": "Texto opcional al final"
    // }
    // ====================================================================
    function renderEscalasIra(sec, tb, escala) {
        const C = tb.VS_COLORS;
        const out = [];
        // La escala v2 trae escalaS / escalaP / escalaD; la anterior, escalaP / escalaG / escalaI.
        const esV2 = escala === 'v2' || Array.isArray(sec.escalaS);

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 10]
            });
        }

        function miniEscala(titulo, items) {
            const body = [[
                tb.vsTh('Valor', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Nivel', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Descripción', { fontSize: T.tamano.chico })
            ]];
            (items || []).forEach((it, i) => {
                const bg = T.cebra(i);
                body.push([
                    tb.vsTd(String(it.valor != null ? it.valor : ''), { alignment: 'center', bold: true, fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.nivel || '', { alignment: 'center', fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.descripcion || '', { fillColor: bg, fontSize: T.tamano.chico })
                ]);
            });
            return {
                stack: [
                    { text: titulo, fontSize: T.tamano.cuerpo, bold: true, color: C.primary, margin: [0, 0, 0, 4] },
                    {
                        table: { widths: [25, 50, '*'], body: body, headerRows: 1, dontBreakRows: true },
                        layout: tb.vsTableLayout()
                    }
                ]
            };
        }

        function miniNiveles(items) {
            const body = [[
                tb.vsTh('Rango', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Nivel', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Profundidad de Verificación IQ', { fontSize: T.tamano.chico })
            ]];
            (items || []).forEach((it, i) => {
                const bg = T.cebra(i);
                const niv = infoNivel(String(it.nivel || '').toUpperCase());
                body.push([
                    tb.vsTd(it.rango || '', { alignment: 'center', bold: true, fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.nivel || '', { alignment: 'center', bold: true, color: niv.color, fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.verificacion || '', { fillColor: bg, fontSize: T.tamano.chico })
                ]);
            });
            return {
                stack: [
                    { text: esV2 ? 'Niveles de Riesgo' : 'Niveles de Riesgo (IRA-Score)', fontSize: T.tamano.cuerpo, bold: true, color: C.primary, margin: [0, 0, 0, 4] },
                    { text: esV2 ? 'Índice = S × P × D' : 'IRA = P × G × I', fontSize: T.tamano.chico, italics: true, color: C.textSoft, margin: [0, 0, 0, 4] },
                    {
                        table: { widths: [40, 40, '*'], body: body, headerRows: 1, dontBreakRows: true },
                        layout: tb.vsTableLayout()
                    }
                ]
            };
        }

        // Grid 2x2
        out.push({
            unbreakable: true,
            table: {
                widths: ['*', '*'],
                body: esV2 ? [
                    [miniEscala('S — Severidad del fallo', sec.escalaS), miniEscala('P — Probabilidad de fallo', sec.escalaP)],
                    [miniEscala('D — Detectabilidad', sec.escalaD), miniNiveles(sec.niveles)]
                ] : [
                    [miniEscala('P — Proceso GxP', sec.escalaP), miniEscala('G — Gravedad de Fallo', sec.escalaG)],
                    [miniEscala('I — Integridad de Datos', sec.escalaI), miniNiveles(sec.niveles)]
                ]
            },
            layout: T.layout('dosColumnas'),
            margin: [0, 0, 0, 10]
        });

        if (sec.nota) {
            out.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        text: [
                            { text: 'NOTA:  ', bold: true, color: C.primary, fontSize: T.tamano.tabla },
                            { text: sec.nota, fontSize: T.tamano.tabla, italics: true, color: C.text }
                        ],
                        margin: [10, 6, 10, 6],
                        fillColor: T.color.fondoAviso
                    }]]
                },
                layout: T.layoutAcento(C.primary, 3),
                margin: [0, 4, 0, 0]
            });
        }

        return out;
    }

    // ====================================================================
    // TIPO NUEVO: TABLA-COMPONENTES-IRA
    //
    // Estructura JSON:
    // {
    //   "tipo": "tabla-componentes-ira",
    //   "titulo": "MATRIZ DE RIESGOS POR COMPONENTE",
    //   "intro": "Texto opcional.",
    //   "filas": [
    //     { "subheader": "CATEGORÍA 1 — SOFTWARE DE APLICACIÓN" },
    //     {
    //       "id": "COMP-SW-01",
    //       "tipo": "Software",
    //       "componente": "App Web Principal",
    //       "descripcion": "SaaS Python/Django en https://...",
    //       "P": 3, "G": 3, "I": 3,
    //       "tcIq": "TC-IQ-001"
    //     },
    //     ...
    //   ]
    // }
    //
    // Calculo automatico:
    //   IRA = P * G * I (mostrado con nivel coloreado y profundidad
    //   de verificacion deducida automaticamente).
    // ====================================================================
    function renderTablaComponentesIra(sec, tb, escala) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 8]
            });
        }

        // v2: columnas S / P / D / Riesgo. Escala anterior: P / G / I / IRA.
        const esV2 = escala === 'v2';
        // Header denso: fontSize 8, margin lateral chico para que entren los textos
        const thIra = (text, extra) => tb.vsTh(text, Object.assign({ fontSize: T.tamano.chico, margin: [3, 6, 3, 6] }, extra || {}));
        const body = [[
            thIra('COMP-ID', { alignment: 'center' }),
            thIra('Tipo', { alignment: 'center' }),
            thIra('Componente'),
            thIra('Descripción'),
            thIra(esV2 ? 'S' : 'P', { alignment: 'center' }),
            thIra(esV2 ? 'P' : 'G', { alignment: 'center' }),
            thIra(esV2 ? 'D' : 'I', { alignment: 'center' }),
            thIra(esV2 ? 'Riesgo' : 'IRA', { alignment: 'center' }),
            thIra('Verif. IQ', { alignment: 'center' }),
            thIra('TC-IQ', { alignment: 'center' })
        ]];

        // Sub-headers son filas con { subheader: "..." } que abarcan todas las columnas.
        // El header principal de la tabla SIEMPRE se repite en cada salto de pagina.
        const filas = sec.filas || [];

        filas.forEach((f, i) => {
            if (f && typeof f === 'object' && f.subheader != null) {
                body.push([{
                    text: f.subheader,
                    bold: true,
                    color: T.color.blanco,
                    fillColor: C.primary,
                    fontSize: T.tamano.tabla,
                    colSpan: 10,
                    margin: [4, 4, 4, 4]
                }, {}, {}, {}, {}, {}, {}, {}, {}, {}]);
                return;
            }

            const bg = T.cebra(i);
            // Tres factores en el orden de las columnas: v2 = S, P, D; anterior = P, G, I.
            const P = parseInt(esV2 ? f.S : f.P, 10) || 0;
            const G = parseInt(esV2 ? f.P : f.G, 10) || 0;
            const I = parseInt(esV2 ? f.D : f.I, 10) || 0;
            const cls = (P > 0 && G > 0 && I > 0 && VS.riskScale) ? VS.riskScale.clasificarComponenteIra(f, escala) : null;
            const ira = cls && cls.indice != null ? cls.indice : null;
            const nIra = ira != null ? infoNivel(cls.nivel) : null;

            body.push([
                tb.vsTd(f.id || '', { bold: true, color: C.primary, fillColor: bg, alignment: 'center', fontSize: T.tamano.micro }),
                tb.vsTd(f.tipo || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.micro }),
                tb.vsTd(f.componente || '', { fillColor: bg, fontSize: T.tamano.chico, bold: true }),
                tb.vsTd(f.descripcion || '', { fillColor: bg, fontSize: T.tamano.micro, lineHeight: 1.3 }),
                tb.vsTd(P > 0 ? String(P) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                tb.vsTd(G > 0 ? String(G) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                tb.vsTd(I > 0 ? String(I) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                {
                    stack: [
                        { text: ira != null ? String(ira) : '—', bold: true, fontSize: T.tamano.sub, alignment: 'center' },
                        nIra ? { text: nIra.nivel, fontSize: T.tamano.micro, bold: true, color: nIra.color, alignment: 'center' } : null
                    ].filter(Boolean),
                    fillColor: bg,
                    margin: [2, 4, 2, 4]
                },
                tb.vsTd(nIra ? nIra.verificacion : '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.chico, bold: true, color: nIra ? nIra.color : null }),
                tb.vsTd(f.tcIq || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.micro, italics: true })
            ]);
        });

        // Anchos: total = 388 (CONTENT_WIDTH 455 - 60 padding denso - 7pt margen)
        // Layout denso: paddingLeft+paddingRight = 6 por celda × 10 cols = 60
        // Re-distribuido para que NO se rompan textos en celdas:
        //   - "Software" entra en 1 línea (era 32 → 38pt)
        //   - "App Web Principal" / "Administración" más cómodos (era 60 → 75pt)
        //   - "Exhaustiva" en 1 línea (era 50 → 58pt)
        //   - Descripción reducida (era 95 → 75pt) — wrappea pero es OK por ser texto largo natural
        //   - COMP-ID compacto (era 50 → 44pt) — "COMP-SW-01" entra
        //   - P/G/I/IRA/TC-IQ ajustados a 13/13/13/24/35
        // Suma: 44+38+75+75+13+13+13+24+58+35 = 388pt
        const widths = tb.vsScaleWidths([42, 36, 72, 72, 12, 12, 12, 23, 55, 33], 6);
        const layoutDenso = tb.vsTableLayoutDense();
        // la franja de grupo se funde con la primera fila de su grupo (ver VS.shared.pegarFranjas)
        const pegadas = VS.shared.pegarFranjas(body, widths, layoutDenso, 1, true);
        const nodoTabla = {
            table: {
                widths: widths,
                body: body,
                headerRows: 1,           // Header SIEMPRE se repite en cada pagina
                dontBreakRows: true,
                keepWithHeaderRows: 1
            },
            layout: layoutDenso,
            margin: [0, 0, 0, 10]
        };
        if (pegadas) nodoTabla.pegarSubencabezados = true;
        out.push(nodoTabla);

        return out;
    }

    // ====================================================================
    // TIPO NUEVO: TABLA-ALCANCE-PIQ
    //
    // Estructura JSON:
    // {
    //   "tipo": "tabla-alcance-piq",
    //   "titulo": "ALCANCE DE VERIFICACIÓN EN EL PIQ",
    //   "intro": "Texto opcional.",
    //   "filas": [
    //     {
    //       "compId": "COMP-SW-01",
    //       "componente": "App Web",
    //       "ira": 27,
    //       "verificacion": "URL accesible HTTPS, versión v1.0 visible en interfaz",
    //       "criterio": "HTTPS 200 OK. Texto '1.0' visible en pantalla sin login",
    //       "tcIq": "TC-IQ-001"
    //     },
    //     ...
    //   ]
    // }
    // ====================================================================
    function renderTablaAlcancePiq(sec, tb, escala, nivelesPorComp) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 8]
            });
        }

        const thAlc = (text, extra) => tb.vsTh(text, Object.assign({ fontSize: T.tamano.chico, margin: [3, 6, 3, 6] }, extra || {}));
        const body = [[
            thAlc('COMP-ID', { alignment: 'center' }),
            thAlc('Componente'),
            thAlc(escala === 'v2' ? 'Riesgo' : 'IRA', { alignment: 'center' }),
            thAlc('Verificación requerida IQ'),
            thAlc('Criterio de aceptación'),
            thAlc('TC-IQ', { alignment: 'center' })
        ]];

        const filas = sec.filas || [];
        filas.forEach((f, i) => {
            const bg = T.cebra(i);
            const ira = parseInt(f.ira, 10) || 0;
            // El nivel sale del componente de la matriz (aplica la regla de S = 5); si no esta, del indice.
            const nIra = ira > 0 ? (nivelesPorComp[f.compId] ? infoNivel(nivelesPorComp[f.compId]) : nivelIRA(ira, escala)) : null;

            body.push([
                tb.vsTd(f.compId || '', { bold: true, color: C.primary, fillColor: bg, alignment: 'center', fontSize: T.tamano.micro }),
                tb.vsTd(f.componente || '', { fillColor: bg, fontSize: T.tamano.chico, bold: true }),
                {
                    stack: [
                        { text: ira > 0 ? String(ira) : '—', bold: true, fontSize: T.tamano.cuerpo, alignment: 'center' },
                        nIra ? { text: nIra.nivel, fontSize: T.tamano.micro, bold: true, color: nIra.color, alignment: 'center' } : null
                    ].filter(Boolean),
                    fillColor: bg,
                    margin: [2, 4, 2, 4]
                },
                tb.vsTd(f.verificacion || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.3 }),
                tb.vsTd(f.criterio || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.3 }),
                tb.vsTd(f.tcIq || '', { fillColor: bg, alignment: 'center', fontSize: T.tamano.micro, italics: true })
            ]);
        });

        // Anchos: total = 419 (CONTENT_WIDTH 455 - 36 de padding denso)
        // Layout denso: paddingLeft+paddingRight = 6 por celda × 6 cols = 36
        // COMP-ID 46 | Componente 70 | IRA 26 | Verificación 119 | Criterio 116 | TC-IQ 42
        // TC-IQ ampliado: "TC-IQ-001" (9 chars a 7pt) entra en 1 línea (antes wrapeaba)
        out.push({
            table: {
                widths: tb.vsScaleWidths([43, 66, 24, 112, 109, 40], 6),
                body: body,
                headerRows: 1,           // Header SIEMPRE se repite en cada pagina
                dontBreakRows: true,
                keepWithHeaderRows: 1
            },
            layout: tb.vsTableLayoutDense(),
            margin: [0, 0, 0, 10]
        });

        return out;
    }

    // ====================================================================
    // DISPOSICION CON RESIDUAL (alguna fila trae Pres)
    //
    // Fila: { id, tipo, componente, descripcion, S, P, D, Pres, Dres, motivoS }.
    // RR = S x Pres x Dres. La severidad no baja con ningun control. La
    // profundidad del IQ sale del riesgo inicial.
    // ====================================================================
    function tieneResidual(secciones) {
        return secciones.some((s) => s.tipo === 'tabla-componentes-ira' && (s.filas || []).some((f) => f && f.Pres != null));
    }

    function celdaRiesgo(s, p, d, bg) {
        const cls = VS.riskScale ? VS.riskScale.clasificarRiesgo(s, p, d, 'v2') : null;
        const n = cls && cls.indice != null ? infoNivel(cls.nivel) : null;
        return {
            stack: [
                { text: n ? String(cls.indice) : '—', bold: true, fontSize: T.tamano.cuerpo, alignment: 'center' },
                n ? { text: n.nivel, fontSize: T.tamano.micro, bold: true, color: n.color, alignment: 'center' } : null
            ].filter(Boolean),
            fillColor: bg
        };
    }

    function intro(sec, tb) {
        return sec.intro ? [{
            text: sec.intro,
            fontSize: T.tamano.cuerpo, color: tb.VS_COLORS.text, alignment: 'justify',
            lineHeight: 1.4, margin: [0, 0, 0, 8]
        }] : [];
    }

    function renderMatrizResidual(sec, tb) {
        const C = tb.VS_COLORS;
        const th = (text) => tb.vsTh(text, { fontSize: T.tamano.micro, margin: [1, 6, 1, 6], alignment: text === 'Componente' ? 'left' : 'center' });
        const body = [['ID', 'Componente', 'S', 'P', 'D', 'Riesgo', 'P res', 'D res', 'RR', 'Verif. IQ'].map(th)];

        (sec.filas || []).forEach((f, i) => {
            if (!f) return;
            if (f.subheader != null) {
                body.push([{
                    text: f.subheader, bold: true, color: T.color.blanco, fillColor: C.primary,
                    fontSize: T.tamano.tabla, colSpan: 10, margin: [4, 4, 4, 4]
                }].concat(Array.from({ length: 9 }, () => ({}))));
                return;
            }
            const bg = T.cebra(i);
            const factor = (v) => tb.vsTd(v != null && v !== '' ? String(v) : '—', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla });
            const cls = VS.riskScale ? VS.riskScale.clasificarRiesgo(f.S, f.P, f.D, 'v2') : null;
            const inicial = infoNivel(cls && cls.indice != null ? cls.nivel : null);
            body.push([
                {
                    stack: [
                        { text: f.id || '', bold: true, color: C.primary, fontSize: T.tamano.micro, alignment: 'center' },
                        { text: f.tipo || '', fontSize: T.tamano.micro, color: C.textSoft, alignment: 'center', margin: [0, 2, 0, 0] }
                    ],
                    fillColor: bg
                },
                {
                    stack: [
                        { text: f.componente || '', bold: true, fontSize: T.tamano.chico },
                        { text: f.descripcion || '', fontSize: T.tamano.micro, lineHeight: 1.2, margin: [0, 2, 0, 0] },
                        f.motivoS ? {
                            text: [{ text: 'S = ' + (f.S != null ? f.S : '—') + ': ', bold: true }, { text: f.motivoS }],
                            fontSize: T.tamano.micro, lineHeight: 1.2, margin: [0, 2, 0, 0]
                        } : null
                    ].filter(Boolean),
                    fillColor: bg
                },
                factor(f.S), factor(f.P), factor(f.D),
                celdaRiesgo(f.S, f.P, f.D, bg),
                factor(f.Pres), factor(f.Dres),
                celdaRiesgo(f.S, f.Pres, f.Dres, bg),
                tb.vsTd(inicial.verificacion, { fillColor: bg, alignment: 'center', fontSize: T.tamano.mini, bold: true, color: inicial.color })
            ]);
        });

        const widths = tb.vsScaleWidths([54, 172, 20, 20, 20, 30, 22, 22, 30, 55], 6);
        const layout = tb.vsTableLayoutDense();
        const pegadas = VS.shared.pegarFranjas(body, widths, layout, 1, true);
        const nodo = {
            table: { widths: widths, body: body, headerRows: 1, dontBreakRows: true, keepWithHeaderRows: 1 },
            layout: layout,
            margin: [0, 0, 0, 10]
        };
        if (pegadas) nodo.pegarSubencabezados = true;
        return intro(sec, tb).concat([nodo]);
    }

    // Alcance del IQ: la evidencia de cada componente, una linea por entregable. El IRA no numera casos de prueba (sin columna TC-IQ).
    function renderAlcanceResidual(sec, tb, nivelesPorComp) {
        const C = tb.VS_COLORS;
        const th = (text) => tb.vsTh(text, { fontSize: T.tamano.chico, margin: [2, 6, 2, 6] });
        const body = [['ID', 'Componente', 'Riesgo inicial', 'Evidencia a entregar', 'Criterio de aceptación'].map(th)];
        (sec.filas || []).forEach((f, i) => {
            const bg = T.cebra(i);
            const indice = parseInt(f.ira, 10) || 0;
            const n = nivelesPorComp[f.compId] ? infoNivel(nivelesPorComp[f.compId]) : null;
            body.push([
                tb.vsTd(f.compId || '', { bold: true, color: C.primary, fillColor: bg, alignment: 'center', fontSize: T.tamano.micro }),
                tb.vsTd(f.componente || '', { fillColor: bg, fontSize: T.tamano.chico, bold: true }),
                {
                    stack: [
                        { text: indice > 0 ? String(indice) : '—', bold: true, fontSize: T.tamano.cuerpo, alignment: 'center' },
                        n ? { text: n.nivel, fontSize: T.tamano.micro, bold: true, color: n.color, alignment: 'center' } : null
                    ].filter(Boolean),
                    fillColor: bg
                },
                tb.vsTd(f.verificacion || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.25 }),
                tb.vsTd(f.criterio || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.25 })
            ]);
        });
        return intro(sec, tb).concat([{
            table: {
                widths: tb.vsScaleWidths([54, 84, 36, 214, 90], 6),
                body: body,
                headerRows: 1,
                dontBreakRows: true,
                keepWithHeaderRows: 1
            },
            layout: tb.vsTableLayoutDense(),
            margin: [0, 0, 0, 10]
        }]);
    }

    // Wrap unbreakable solo para tablas chicas (<=4 filas)
    function maybeWrapUnbreakable(sec, titleBlock, contentBlock) {
        const TABLE_TYPES = ['tabla-info'];
        const rowCount = (sec.filas || sec.preguntas || []).length;

        if (TABLE_TYPES.includes(sec.tipo) && rowCount > 0 && rowCount <= 4) {
            return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        }
        if (sec.tipo === 'tabla' && rowCount > 0 && rowCount <= 4) {
            return [{ unbreakable: true, stack: [...titleBlock, ...contentBlock] }];
        }
        return [...titleBlock, ...contentBlock];
    }

    // ====================================================================
    // RENDERER PRINCIPAL
    // ====================================================================
    VS.registerRenderer('IRA', function renderIRA(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];
        const escala = escalaDe(data);
        const residual = tieneResidual(secciones);
        // Nivel de cada componente segun la matriz (para la tabla de alcance).
        const nivelesPorComp = {};
        secciones.forEach((sec) => {
            if (sec.tipo !== 'tabla-componentes-ira' || !VS.riskScale) return;
            (sec.filas || []).forEach((f) => {
                if (f && f.id && f.subheader == null) nivelesPorComp[f.id] = VS.riskScale.clasificarComponenteIra(f, escala).nivel;
            });
        });

        const numberer = (VS.shared && VS.shared.createSectionNumberer) ? VS.shared.createSectionNumberer() : (() => null);
        secciones.forEach((sec, idx) => {
            const num = numberer(sec);

            let titleBlock = [];
            if (sec.tipo !== 'subseccion') {
                const titulo = sec.titulo
                    ? (num != null ? `${num}. ${sec.titulo}` : sec.titulo)
                    : null;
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
                // Callout boxes: el titulo va DENTRO del box — limpiar titleBlock
                case 'caja-nota': contentBlock = shared.renderCajaNota(sec, tb); titleBlock = []; break;
                case 'caja-justificacion': contentBlock = shared.renderCajaJustificacion(sec, tb); titleBlock = []; break;
                case 'caja-criterio': contentBlock = shared.renderCajaCriterio(sec, tb); titleBlock = []; break;
                case 'caja-conclusion': contentBlock = shared.renderCajaConclusion(sec, tb); break;   // el titulo de la seccion se imprime (lo documentan los generadores)
                case 'escalas-ira': contentBlock = renderEscalasIra(sec, tb, escala); break;
                case 'tabla-componentes-ira': contentBlock = residual ? renderMatrizResidual(sec, tb) : renderTablaComponentesIra(sec, tb, escala); break;
                case 'tabla-alcance-piq': contentBlock = residual ? renderAlcanceResidual(sec, tb, nivelesPorComp) : renderTablaAlcancePiq(sec, tb, escala, nivelesPorComp); break;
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
