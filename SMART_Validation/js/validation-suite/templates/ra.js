/* ====================================================================
   VALIDATION SUITE — RENDERER RA
   Functional Risk Assessment (Analisis de Riesgos Funcional). Documento FMEA
   conforme a ICH Q9 R1 y GAMP 5 2da Edicion. Mapea cada riesgo a
   uno o mas URS de origen y evalua S * P * D inicial vs residual.

   Principio fundamental:
     LA SEVERIDAD (S, gravedad) NO PUEDE DISMINUIRSE CON MITIGACION,
     YA QUE ES INHERENTE AL PELIGRO ASOCIADO.
   La mitigacion solo reduce P (probabilidad) y/o D (detectabilidad).
   Por eso el RR final viene pre-calculado por el skill (Claude
   Desktop) respetando esta regla, y el renderer no recalcula RR.

   Estructura tipica del RA:
   1. Proposito
   2. Alcance
   3. Metodologia FMEA
      3.1 Enfoque (texto)
      3.2 Escalas de Puntuacion (tipo: escalas-fmea)
   4. Matriz de Riesgos FMEA (tipo: tabla-fmea)
   5. Resumen de Resultados (tabla normal con totales)
   6. Aceptacion Formal del Riesgo Residual (tipo: aceptacion-riesgo-residual)
   7. Referencias

   Tipos de seccion soportados:
   - Todos los compartidos (texto, tabla, tabla-info, subseccion,
     lista-incluido-excluido, caja-nota, caja-justificacion,
     caja-criterio, caja-conclusion)
   - escalas-fmea : 4 mini tablas en grid 2x2 con escalas S, P, D y
     niveles de riesgo (RI/RR rangos).
   - tabla-fmea : matriz principal con columnas SPD compactas y
     RI/RR coloreados por nivel. Soporta sub-headers de modulo.
   - aceptacion-riesgo-residual : caja de conclusion + tabla mini de
     firmas (default 2: Process Owner + Gerente QA, override via
     rolesPlaceholder).
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) {
        console.error('[ra.js] ValidationSuite no esta cargado');
        return;
    }

    // ====================================================================
    // ESCALA DE RIESGO UNICA (equivalente JS de analytics-service/app/riesgo.py)
    //
    // Es la UNICA funcion que convierte S x P x D en nivel; el validador, el editor
    // visual y este renderer la usan via VS.riskScale. Los rangos se definen en
    // claude-desktop-skills/ra-generator.md ("Escala de riesgo unica").
    //   v1 (por defecto; documentos existentes): S, P, D de 1 a 3.
    //      BAJO 1-6, MEDIO 7-14, ALTO 15-27.
    //   v2: S de 1 a 5, P y D de 1 a 3. Indice 1-45.
    //      BAJO 1-8, MEDIO 9-18, ALTO 20-45. Con S = 5 nunca BAJO (minimo MEDIO).
    // El RA declara su escala en document.escalaRiesgo ("v1" | "v2"). Sin campo = v1.
    // ====================================================================
    const ESCALAS_RIESGO = {
        v1: { rangos: { S: [1, 3], P: [1, 3], D: [1, 3] }, niveles: [['BAJO', 1, 6], ['MEDIO', 7, 14], ['ALTO', 15, 27]], sMaxMinimo: null },
        v2: { rangos: { S: [1, 5], P: [1, 3], D: [1, 3] }, niveles: [['BAJO', 1, 8], ['MEDIO', 9, 18], ['ALTO', 20, 45]], sMaxMinimo: 'MEDIO' }
    };
    const ORDEN_NIVEL = { BAJO: 0, MEDIO: 1, ALTO: 2 };
    const COLOR_NIVEL = { BAJO: T.color.ok, MEDIO: T.color.aviso, ALTO: T.color.error };

    function normalizarEscala(v) {
        const t = String(v == null ? '' : v).trim().toLowerCase();
        return ESCALAS_RIESGO[t] ? t : null;
    }

    // Escala declarada por un documento RA ('v1' si no declara o no se reconoce).
    function escalaDeDocumento(doc) {
        if (!doc || typeof doc !== 'object') return 'v1';
        const d = doc.document;
        const bruto = (d && d.escalaRiesgo != null && d.escalaRiesgo !== '') ? d.escalaRiesgo : doc.escalaRiesgo;
        return normalizarEscala(bruto) || 'v1';
    }

    function _entero(v) {
        if (typeof v === 'boolean' || v == null || String(v).trim() === '') return null;
        const f = Number(String(v).trim().replace(',', '.'));
        return (isFinite(f) && Math.floor(f) === f) ? f : null;
    }

    // clasificarRiesgo(S, P, D, escala) -> { escala, S, P, D, indice, nivel, fueraDeRango: [] }
    function clasificarRiesgo(s, p, d, escala) {
        const esc = normalizarEscala(escala) || 'v1';
        const cfg = ESCALAS_RIESGO[esc];
        const vals = { S: _entero(s), P: _entero(p), D: _entero(d) };
        const problemas = [];
        ['S', 'P', 'D'].forEach(function (k) {
            const lo = cfg.rangos[k][0], hi = cfg.rangos[k][1];
            if (vals[k] == null) problemas.push(k + ': sin valor o no es un numero entero (rango ' + lo + '-' + hi + ')');
            else if (vals[k] < lo || vals[k] > hi) problemas.push(k + '=' + vals[k] + ' (rango ' + lo + '-' + hi + ')');
        });
        if (problemas.length) return { escala: esc, S: vals.S, P: vals.P, D: vals.D, indice: null, nivel: null, fueraDeRango: problemas };
        const indice = vals.S * vals.P * vals.D;
        return { escala: esc, S: vals.S, P: vals.P, D: vals.D, indice: indice, nivel: nivelDeIndice(indice, esc, vals.S), fueraDeRango: [] };
    }

    // Nivel de un indice ya calculado (ej. RR). Si se pasa S, aplica la regla de S maxima.
    function nivelDeIndice(indice, escala, s) {
        const esc = normalizarEscala(escala) || 'v1';
        const cfg = ESCALAS_RIESGO[esc];
        const n = _entero(indice);
        if (n == null || n < 1) return null;
        let nivel = 'ALTO';
        for (let i = 0; i < cfg.niveles.length; i++) {
            if (n <= cfg.niveles[i][2]) { nivel = cfg.niveles[i][0]; break; }
        }
        if (cfg.sMaxMinimo && _entero(s) === cfg.rangos.S[1] && ORDEN_NIVEL[nivel] < ORDEN_NIVEL[cfg.sMaxMinimo]) nivel = cfg.sMaxMinimo;
        return nivel;
    }

    // ====================================================================
    // IRA, HLRA y EVRA con la MISMA escala
    //
    // Los documentos nuevos de los cuatro tipos (RA, IRA, HLRA, EVRA) declaran document.escalaRiesgo = "v2" y
    // se clasifican con clasificarRiesgo(S, P, D, 'v2'). Para leer documentos ya emitidos (sin el campo),
    // quedan tres calculos ANTERIORES, uno por documento; no se usan en documentos nuevos y no se copian a
    // otro archivo (analytics-service/app/riesgo.py tiene sus equivalentes):
    //   IRA anterior : P x G x I (1-3 cada uno). BAJO 1-4, MEDIO 5-8, ALTO 9-27.
    //   HLRA anterior: IRO = producto de seis factores (1-3). BAJO 1-50, MEDIO 51-200 (BAJO-MEDIO), ALTO 201-486.
    //   EVRA anterior: matriz Probabilidad x Severidad (Baja/Media/Alta).
    // ====================================================================
    function _resultado(esc, c, extra) {
        const r = { escala: esc, S: c.S == null ? null : c.S, P: c.P == null ? null : c.P, D: c.D == null ? null : c.D,
                    indice: c.indice, nivel: c.nivel, fueraDeRango: c.fueraDeRango };
        return Object.assign(r, extra || {});
    }

    function _rango13(nombre, v) {
        const n = _entero(v);
        if (n == null) return nombre + ': sin valor o no es un numero entero (rango 1-3)';
        return (n < 1 || n > 3) ? nombre + '=' + n + ' (rango 1-3)' : null;
    }

    // Nivel de un indice de IRA. v2: misma funcion que el RA. Anterior: cortes propios del IRA.
    function nivelIra(indice, escala, s) {
        const esc = normalizarEscala(escala) || 'v1';
        if (esc === 'v2') return nivelDeIndice(indice, 'v2', s);
        const n = _entero(indice);
        if (n == null || n < 1) return null;
        return n <= 4 ? 'BAJO' : n <= 8 ? 'MEDIO' : 'ALTO';
    }

    // Fila de la matriz de componentes: v2 usa S, P, D; la escala anterior usa P, G, I.
    function clasificarComponenteIra(fila, escala) {
        const esc = normalizarEscala(escala) || 'v1';
        const f = fila || {};
        if (esc === 'v2') return _resultado(esc, clasificarRiesgo(f.S, f.P, f.D, 'v2'));
        const problemas = [_rango13('P', f.P), _rango13('G', f.G), _rango13('I', f.I)].filter(Boolean);
        if (problemas.length) return _resultado(esc, { indice: null, nivel: null, fueraDeRango: problemas });
        const n = _entero(f.P) * _entero(f.G) * _entero(f.I);
        return _resultado(esc, { indice: n, nivel: nivelIra(n, 'v1'), fueraDeRango: [] });
    }

    // Analisis de criticidad del HLRA (IRO). v2: seccion formula-rai con tres factores (var S, P, D).
    // Anterior: producto de todos los factores[].valor. `declarado` es el nivel escrito en box-resultado-rai.
    function clasificarHlra(doc) {
        const esc = escalaDeDocumento(doc);
        let factores = null, declarado = null;
        ((doc && doc.secciones) || []).forEach(function (sec) {
            if (!factores && sec && Array.isArray(sec.factores) && sec.factores.length) factores = sec.factores;
            if (declarado == null && sec && sec.tipo === 'box-resultado-rai' && sec.nivel) declarado = String(sec.nivel).trim();
        });
        if (!factores) return _resultado(esc, { indice: null, nivel: null, fueraDeRango: [] }, { declarado: declarado, hayFactores: false });
        if (esc === 'v2') {
            const por = {};
            factores.forEach(function (f) { if (f && f.var != null) por[String(f.var).trim().toUpperCase()] = f.valor; });
            return _resultado(esc, clasificarRiesgo(por.S, por.P, por.D, 'v2'), { declarado: declarado, hayFactores: true });
        }
        const vals = factores.filter(function (f) { return f && f.valor !== undefined; }).map(function (f) { return f.valor; });
        const problemas = vals.map(function (v, i) { return _rango13('factor ' + (i + 1), v); }).filter(Boolean);
        if (!vals.length || vals.some(function (v) { return _entero(v) == null; })) {
            return _resultado(esc, { indice: null, nivel: null, fueraDeRango: problemas }, { declarado: declarado, hayFactores: true });
        }
        const n = vals.reduce(function (a, v) { return a * _entero(v); }, 1);
        return _resultado(esc, { indice: n, nivel: problemas.length ? null : (n <= 50 ? 'BAJO' : n <= 200 ? 'MEDIO' : 'ALTO'), fueraDeRango: problemas },
            { declarado: declarado, hayFactores: true });
    }

    // Nivel declarado como texto -> BAJO / MEDIO / ALTO ('Bajo-Medio' del IRO anterior se lee como MEDIO).
    function nivelDeclarado(texto) {
        const t = String(texto == null ? '' : texto).trim().toUpperCase().replace(/\s+/g, '').replace(/_/g, '-').replace('/', '-');
        if (t === 'BAJO-MEDIO') return 'MEDIO';
        return ORDEN_NIVEL.hasOwnProperty(t) ? t : null;
    }

    const _MATRIZ_EVRA_ANTERIOR = {
        'ALTA|BAJA': 'MEDIO', 'ALTA|MEDIA': 'ALTO', 'ALTA|ALTA': 'ALTO',
        'MEDIA|BAJA': 'BAJO', 'MEDIA|MEDIA': 'MEDIO', 'MEDIA|ALTA': 'ALTO',
        'BAJA|BAJA': 'BAJO', 'BAJA|MEDIA': 'BAJO', 'BAJA|ALTA': 'MEDIO'
    };

    // Un riesgo del EVRA. v2: severidad (1-5), probabilidad y detectabilidad (1-3). El residual
    // (probabilidadResidual, detectabilidadResidual) conserva la severidad. Anterior: matriz P x S.
    // Devuelve { inherente, residual|null, fueraDeRango: [] }.
    function clasificarRiesgoEvra(r, escala) {
        const esc = normalizarEscala(escala) || 'v1';
        const x = r || {};
        if (esc === 'v2') {
            const inh = _resultado(esc, clasificarRiesgo(x.severidad, x.probabilidad, x.detectabilidad, 'v2'));
            let res = null;
            const hayRes = (x.probabilidadResidual != null && x.probabilidadResidual !== '') || (x.detectabilidadResidual != null && x.detectabilidadResidual !== '');
            if (hayRes) {
                res = _resultado(esc, clasificarRiesgo(x.severidad,
                    x.probabilidadResidual != null && x.probabilidadResidual !== '' ? x.probabilidadResidual : x.probabilidad,
                    x.detectabilidadResidual != null && x.detectabilidadResidual !== '' ? x.detectabilidadResidual : x.detectabilidad, 'v2'));
            }
            return { inherente: inh, residual: res, fueraDeRango: inh.fueraDeRango.concat(res ? res.fueraDeRango.map(function (p) { return 'residual: ' + p; }) : []) };
        }
        const p = String(x.probabilidad == null ? '' : x.probabilidad).trim().toUpperCase();
        const sv = String(x.severidad == null ? '' : x.severidad).trim().toUpperCase();
        const problemas = [['probabilidad', p], ['severidad', sv]].filter(function (a) { return ['BAJA', 'MEDIA', 'ALTA'].indexOf(a[1]) < 0; })
            .map(function (a) { return a[0] + ': "' + a[1] + '" no es Baja, Media ni Alta'; });
        const nivel = problemas.length ? null : _MATRIZ_EVRA_ANTERIOR[p + '|' + sv];
        return { inherente: _resultado(esc, { indice: null, nivel: nivel, fueraDeRango: problemas }), residual: null, fueraDeRango: problemas };
    }

    VS.riskScale = {
        ESCALAS: ESCALAS_RIESGO, COLORES: COLOR_NIVEL,
        normalizarEscala: normalizarEscala, escalaDeDocumento: escalaDeDocumento,
        clasificarRiesgo: clasificarRiesgo, nivelDeIndice: nivelDeIndice,
        nivelIra: nivelIra, clasificarComponenteIra: clasificarComponenteIra,
        clasificarHlra: clasificarHlra, nivelDeclarado: nivelDeclarado,
        clasificarRiesgoEvra: clasificarRiesgoEvra
    };

    // Nivel + color de un indice (para pintar RI/RR). `s` solo se usa para la regla de S maxima.
    function nivelRiesgo(score, escala, s) {
        const nivel = nivelDeIndice(score, escala, s);
        if (!nivel) return { nivel: '—', color: T.color.textoTenue };
        return { nivel: nivel, color: COLOR_NIVEL[nivel] };
    }

    // ====================================================================
    // TIPO NUEVO: ESCALAS-FMEA
    //
    // Estructura JSON:
    // {
    //   "tipo": "escalas-fmea",
    //   "titulo": "3.2 Escalas de Puntuación",
    //   "intro": "Texto introductorio opcional",
    //   "escalaS": [
    //     { "valor": 1, "nivel": "Baja", "descripcion": "..." },
    //     { "valor": 2, "nivel": "Media", "descripcion": "..." },
    //     { "valor": 3, "nivel": "Alta", "descripcion": "..." }
    //   ],
    //   "escalaP": [...],
    //   "escalaD": [...],
    //   "niveles": [   // rangos de la escala declarada (document.escalaRiesgo); ejemplo v2:
    //     { "rango": "1-8", "nivel": "BAJO", "accion": "Aceptable. Monitoreo estandar." },
    //     { "rango": "9-18", "nivel": "MEDIO", "accion": "Mitigacion obligatoria. TC dedicado en OQ." },
    //     { "rango": "20-45", "nivel": "ALTO", "accion": "Requiere control compensatorio documentado." }
    //   ],
    //   "nota": "Texto opcional al final"
    // }
    // ====================================================================
    function renderEscalasFmea(sec, tb, escala) {
        const C = tb.VS_COLORS;
        const out = [];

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
                        table: { widths: [25, 48, '*'], body: body, headerRows: 1, dontBreakRows: true },
                        layout: tb.vsTableLayout()
                    }
                ]
            };
        }

        function miniNiveles(items) {
            const body = [[
                tb.vsTh('Rango', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Nivel', { alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTh('Acción requerida', { fontSize: T.tamano.chico })
            ]];
            (items || []).forEach((it, i) => {
                const bg = T.cebra(i);
                const niv = { color: COLOR_NIVEL[String(it.nivel || '').toUpperCase()] || T.color.textoTenue };
                body.push([
                    tb.vsTd(it.rango || '', { alignment: 'center', bold: true, fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.nivel || '', { alignment: 'center', bold: true, color: niv.color, fillColor: bg, fontSize: T.tamano.chico }),
                    tb.vsTd(it.accion || '', { fillColor: bg, fontSize: T.tamano.chico })
                ]);
            });
            return {
                stack: [
                    { text: 'Niveles de Riesgo (RI / RR)', fontSize: T.tamano.cuerpo, bold: true, color: C.primary, margin: [0, 0, 0, 4] },
                    { text: 'Riesgo = S × P × D', fontSize: T.tamano.chico, italics: true, color: C.textSoft, margin: [0, 0, 0, 4] },
                    {
                        table: { widths: [40, 40, '*'], body: body, headerRows: 1, dontBreakRows: true },
                        layout: tb.vsTableLayout()
                    }
                ]
            };
        }

        // Grid 2x2: [S, P] arriba, [D, Niveles] abajo
        out.push({
            unbreakable: true,
            table: {
                widths: ['*', '*'],
                body: [
                    [miniEscala('S — Severidad / Gravedad', sec.escalaS), miniEscala('P — Probabilidad', sec.escalaP)],
                    [miniEscala('D — Detectabilidad', sec.escalaD), miniNiveles(sec.niveles)]
                ]
            },
            layout: T.layout('dosColumnas'),
            margin: [0, 0, 0, 10]
        });

        // Nota destacada (severidad inmutable)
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
    // TIPO NUEVO: TABLA-FMEA
    //
    // Estructura JSON:
    // {
    //   "tipo": "tabla-fmea",
    //   "titulo": "MATRIZ DE RIESGOS FMEA",
    //   "intro": "Texto opcional.",
    //   "filas": [
    //     { "subheader": "MÓDULO A — AUTENTICACIÓN (URS-001 a URS-008)" },
    //     {
    //       "id": "RA-001",
    //       "urs": "URS-001",
    //       "peligro": "Acceso no autorizado al sistema...",
    //       "S": 3, "P": 2, "D": 2,
    //       "control": "Texto del control de mitigación. GAP-001: ...",
    //       "RR": 3
    //     },
    //     ...
    //   ],
    //   "notaInferior": "LA SEVERIDAD NO PUEDE DISMINUIRSE CON MITIGACION..."
    // }
    //
    // Calculo automatico:
    //   RI = S * P * D (mostrado con nivel coloreado)
    //   RR = el campo "RR" ya viene calculado por el skill (Claude
    //        Desktop) respetando S inmutable. El renderer solo lo
    //        muestra con nivel coloreado.
    // ====================================================================
    function renderTablaFmea(sec, tb, escala) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 8]
            });
        }

        // Header denso: fontSize 8, margin lateral chico para que entren los textos
        const thFmea = (text, extra) => tb.vsTh(text, Object.assign({ fontSize: T.tamano.chico, margin: [3, 6, 3, 6] }, extra || {}));
        const body = [[
            thFmea('RA-ID', { alignment: 'center' }),
            thFmea('URS Ref.', { alignment: 'center' }),
            thFmea('Peligro / Modo de Fallo'),
            thFmea('S', { alignment: 'center' }),
            thFmea('P', { alignment: 'center' }),
            thFmea('D', { alignment: 'center' }),
            thFmea('RI', { alignment: 'center' }),
            thFmea('Control de Mitigación'),
            thFmea('RR', { alignment: 'center' })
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
                    colSpan: 9,
                    margin: [4, 4, 4, 4]
                }, {}, {}, {}, {}, {}, {}, {}, {}]);
                return;
            }

            const bg = T.cebra(i);
            const S = parseInt(f.S, 10) || 0;
            const P = parseInt(f.P, 10) || 0;
            const D = parseInt(f.D, 10) || 0;
            const RI = (S > 0 && P > 0 && D > 0) ? (S * P * D) : null;
            const RR = (f.RR != null) ? parseInt(f.RR, 10) : null;

            const nRI = RI != null ? nivelRiesgo(RI, escala, S) : null;
            const nRR = RR != null ? nivelRiesgo(RR, escala, S) : null;

            // Residuales opcionales (RA nuevos): linea micro bajo el RR y mitigacion bajo el control; sin ellos, la celda es la de siempre.
            const entero = (v) => (typeof v === 'number' && isFinite(v) && Math.floor(v) === v) || (typeof v === 'string' && /^\d+$/.test(v.trim()));
            const lineaResidual = (entero(f.Pres) && entero(f.Dres))
                ? { text: 'P res. ' + parseInt(f.Pres, 10) + ' \u00b7 D res. ' + parseInt(f.Dres, 10), fontSize: T.tamano.micro, alignment: 'center', color: C.text }
                : null;
            // Prioridad GAMP 5 (RA nuevos, la calcula el servidor): renglon micro bajo RI y bajo RR; sin ella, la celda es la de siempre.
            const lineaPrioridad = (v) => (v === 'alta' || v === 'media' || v === 'baja')
                ? { text: 'Prio.\n' + v.charAt(0).toUpperCase() + v.slice(1), fontSize: T.tamano.micro, alignment: 'center', color: C.text }
                : null;
            const mitigacion = (typeof f.mitigacion === 'string') ? f.mitigacion.trim() : '';
            // Residual esperado con la mitigacion que todavia no baja el RR (lo calcula el servidor): renglon bajo la mitigacion.
            const conEsperado = mitigacion && entero(f.PresEsperado) && entero(f.DresEsperado) && entero(f.RREsperado)
                && ['BAJO', 'MEDIO', 'ALTO'].indexOf(f.nivelEsperado) >= 0;
            const lineaEsperado = conEsperado
                ? { text: 'RR esperado con la mitigaci\u00f3n: ' + parseInt(f.RREsperado, 10) + ' (' + f.nivelEsperado + ') \u2014 P ' + parseInt(f.PresEsperado, 10) + ' \u00b7 D ' + parseInt(f.DresEsperado, 10), fontSize: T.tamano.micro, margin: [0, 3, 0, 0] }
                : null;
            const celdaControl = tb.vsTd(f.control || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.3 });
            const celdaControlFinal = !mitigacion ? celdaControl : {
                stack: [
                    { text: f.control || '', fontSize: T.tamano.chico, lineHeight: 1.3 },
                    { text: (f.mitigacionPendiente === true ? 'Mitigaci\u00f3n propuesta, pendiente de implementar y verificar: ' : 'Mitigaci\u00f3n adicional: ') + mitigacion, fontSize: T.tamano.chico, lineHeight: 1.3, italics: true, margin: [0, 3, 0, 0] },
                    lineaEsperado
                ].filter(Boolean),
                fillColor: bg,
                margin: celdaControl.margin
            };

            // Origen del peligro (RA nuevos): renglon bajo el peligro; sin el, la celda es la de siempre.
            const origen = (typeof f.origen === 'string') ? f.origen.trim() : '';
            const celdaPeligro = tb.vsTd(f.peligro || '', { fillColor: bg, fontSize: T.tamano.chico, lineHeight: 1.3 });
            const celdaPeligroFinal = !origen ? celdaPeligro : {
                stack: [
                    { text: f.peligro || '', fontSize: T.tamano.chico, lineHeight: 1.3 },
                    { text: 'Origen: ' + origen, fontSize: T.tamano.micro, italics: true, margin: [0, 3, 0, 0] }
                ],
                fillColor: bg,
                margin: celdaPeligro.margin
            };

            body.push([
                tb.vsTd(f.id || '', { bold: true, color: C.primary, fillColor: bg, alignment: 'center', fontSize: T.tamano.chico }),
                tb.vsTd(f.urs || '', { italics: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.chico }),
                celdaPeligroFinal,
                tb.vsTd(S > 0 ? String(S) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                tb.vsTd(P > 0 ? String(P) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                tb.vsTd(D > 0 ? String(D) : '', { bold: true, fillColor: bg, alignment: 'center', fontSize: T.tamano.tabla }),
                {
                    stack: [
                        { text: RI != null ? String(RI) : '—', bold: true, fontSize: T.tamano.sub, alignment: 'center' },
                        nRI ? { text: nRI.nivel, fontSize: T.tamano.micro, bold: true, color: nRI.color, alignment: 'center' } : null,
                        lineaPrioridad(f.prioridad)
                    ].filter(Boolean),
                    fillColor: bg,
                    margin: [2, 4, 2, 4]
                },
                celdaControlFinal,
                {
                    stack: [
                        { text: RR != null ? String(RR) : '—', bold: true, fontSize: T.tamano.sub, alignment: 'center' },
                        nRR ? { text: nRR.nivel, fontSize: T.tamano.micro, bold: true, color: nRR.color, alignment: 'center' } : null,
                        lineaResidual,
                        lineaPrioridad(f.prioridadResidual)
                    ].filter(Boolean),
                    fillColor: bg,
                    margin: [2, 4, 2, 4]
                }
            ]);
        });

        // Anchos: total = 401 (CONTENT_WIDTH 455 - 54 de padding denso)
        // Layout denso: paddingLeft+paddingRight = 6 por celda × 9 cols = 54
        // RA-ID 35 | URS 46 | Peligro 90 | S 16 | P 16 | D 16 | RI 28 | Control 120 | RR 34
        // Suma: 35+46+90+16+16+16+28+120+34 = 401
        const widths = tb.vsScaleWidths([33, 43, 85, 15, 15, 15, 26, 113, 32], 6);
        const layoutDenso = tb.vsTableLayoutDense();
        // la franja de grupo se funde con la primera fila de su grupo (ver VS.shared.pegarFranjas)
        const pegadas = VS.shared.pegarFranjas(body, widths, layoutDenso, 1, false);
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

        if (sec.notaInferior) {
            out.push({
                table: {
                    widths: ['*'],
                    body: [[{
                        text: sec.notaInferior,
                        bold: true,
                        fontSize: T.tamano.tabla,
                        color: C.primary,
                        alignment: 'center',
                        margin: [10, 8, 10, 8],
                        fillColor: T.color.fondoAviso
                    }]]
                },
                layout: T.layoutCaja(C.primary, 1, 'lr'),
                margin: [0, 0, 0, 0]
            });
        }

        return out;
    }

    // ====================================================================
    // TIPO NUEVO: ACEPTACION-RIESGO-RESIDUAL
    //
    // Estructura JSON:
    // {
    //   "tipo": "aceptacion-riesgo-residual",
    //   "titulo": "ACEPTACIÓN FORMAL DEL RIESGO RESIDUAL",
    //   "conclusion": "Texto introductorio.",
    //   "items": [
    //     "Ningún riesgo identificado supera RR = 6...",
    //     "Los 4 GAPs regulatorios tienen controles compensatorios...",
    //     ...
    //   ],
    //   "firmas": [],  // array vacio = usa rolesPlaceholder
    //   "rolesPlaceholder": ["Process Owner", "Gerente QA"],
    //   "nota": "Opcional"
    // }
    // ====================================================================
    function renderAceptacionRiesgoResidual(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];

        if (sec.conclusion) {
            out.push({
                text: sec.conclusion,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 10]
            });
        }

        if (sec.items && sec.items.length > 0) {
            out.push({
                ol: sec.items.map(t => ({ text: t, fontSize: T.tamano.cuerpo, color: C.text, margin: [0, 0, 0, 4] })),
                margin: [0, 0, 0, 12]
            });
        }

        // Tabla de firmas (mini, default 2 roles)
        const firmas = sec.firmas || [];
        const body = [[
            tb.vsTh('Rol'),
            tb.vsTh('Nombre'),
            tb.vsTh('Firma (acepta riesgo residual)', { alignment: 'center' }),
            tb.vsTh('Fecha', { alignment: 'center' })
        ]];

        if (firmas.length === 0) {
            const rolesPlaceholder = sec.rolesPlaceholder || [
                'Process Owner',
                'Gerente QA'
            ];
            rolesPlaceholder.forEach((rol, idx) => {
                const bg = T.cebra(idx);
                body.push([
                    tb.vsTd(rol, { bold: true, fillColor: bg, fontSize: T.tamano.tabla }),
                    tb.vsTd('', { fillColor: bg }),
                    tb.vsTd('', { fillColor: bg, alignment: 'center' }),
                    tb.vsTd('', { fillColor: bg, alignment: 'center' })
                ]);
            });
        } else {
            firmas.forEach((f, idx) => {
                const bg = T.cebra(idx);
                const firmaCell = f.firmaImage
                    ? { image: f.firmaImage, fit: [80, 50], alignment: 'center', margin: [4, 4, 4, 4], fillColor: bg }
                    : tb.vsTd(f.iniciales || f.firma || '', { alignment: 'center', bold: true, fillColor: bg });

                body.push([
                    tb.vsTd(f.rol || '—', { bold: true, fillColor: bg, fontSize: T.tamano.tabla }),
                    tb.vsTd(f.nombre || '', { fillColor: bg, fontSize: T.tamano.tabla }),
                    firmaCell,
                    tb.vsTd(tb.formatDateShort(f.fecha) || '', { alignment: 'center', fillColor: bg, fontSize: T.tamano.tabla })
                ]);
            });
        }

        const heights = body.map((_, i) => i === 0 ? 28 : 50);

        out.push({
            unbreakable: true,
            table: {
                widths: tb.vsScaleWidths([110, 122, 88, 63]),
                heights: heights, body: body, headerRows: 1
            },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 10]
        });

        if (sec.nota) {
            out.push({
                text: sec.nota, fontSize: T.tamano.chico, italics: true, color: C.neutral,
                alignment: 'justify', margin: [0, 0, 0, 0]
            });
        }
        return out;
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
    VS.registerRenderer('RA', function renderRA(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];
        const escala = escalaDeDocumento(data);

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
                case 'escalas-fmea': contentBlock = renderEscalasFmea(sec, tb, escala); break;
                case 'tabla-fmea': contentBlock = renderTablaFmea(sec, tb, escala); break;
                case 'aceptacion-riesgo-residual': contentBlock = renderAceptacionRiesgoResidual(sec, tb); break;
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
