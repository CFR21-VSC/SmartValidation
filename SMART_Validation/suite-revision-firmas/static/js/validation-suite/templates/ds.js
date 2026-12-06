/* ====================================================================
   VALIDATION SUITE — RENDERER DS
   Design Specification (Especificacion de Diseno).
   Documento tipico de GAMP 4/5 que traduce los FRS en decisiones
   tecnicas concretas: arquitectura, componentes, interfaces tecnicas,
   modelo de datos, configuracion, seguridad tecnica, etc.

   Diferencia clave con FRS:
   - FRS dice QUE debe hacer el sistema (funcional)
   - DS dice COMO se va a implementar tecnicamente

   Tipos de seccion soportados:
   - Todos los compartidos (texto, tabla, tabla-info, subseccion,
     lista-incluido-excluido, caja-nota, caja-justificacion,
     caja-criterio, caja-conclusion)
   - diagrama-arquitectura : NUEVO. Diagrama de capas/componentes
     en cajas con flujo descendente (Presentacion -> Aplicacion ->
     Datos -> Infraestructura). Cada capa tiene componentes listados.

   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    if (!VS) {
        console.error('[ds.js] ValidationSuite no esta cargado');
        return;
    }

    // ====================================================================
    // TIPO NUEVO: DIAGRAMA DE ARQUITECTURA
    //
    // Estructura JSON:
    // {
    //   "tipo": "diagrama-arquitectura",
    //   "titulo": "5. ARQUITECTURA DE ALTO NIVEL",
    //   "intro": "Texto descriptivo opcional...",
    //   "capas": [
    //     {
    //       "nombre": "Capa de Presentación",
    //       "tecnologia": "React 18 + Material-UI",
    //       "color": "primary | accent | secondary | hex",
    //       "componentes": [
    //         "Web App responsive (desktop, tablet)",
    //         "PWA para uso offline"
    //       ]
    //     },
    //     ...
    //   ],
    //   "nota": "Texto opcional al final"
    // }
    // ====================================================================
    function renderDiagramaArquitectura(sec, tb) {
        const C = tb.VS_COLORS;
        const out = [];
        const capas = sec.capas || [];

        if (sec.intro) {
            out.push({
                text: sec.intro,
                fontSize: T.tamano.cuerpo, color: C.text, alignment: 'justify',
                lineHeight: 1.4, margin: [0, 0, 0, 12]
            });
        }

        // Resolver color por nombre o hex
        function resolveColor(c) {
            if (!c) return C.primary;
            if (c.startsWith('#')) return c;
            return C[c] || C.primary;
        }

        // Cada capa = stack vertical: cabecera (titulo + tecnologia) + bullets
        // Entre capa y capa: flecha hacia abajo
        capas.forEach((capa, idx) => {
            const capaColor = resolveColor(capa.color);

            // Cabecera de la capa: caja con titulo + tecnologia
            const headerCells = [
                {
                    stack: [
                        { text: capa.nombre || '—', fontSize: T.tamano.sub, bold: true, color: T.color.blanco },
                        capa.tecnologia ? { text: capa.tecnologia, fontSize: T.tamano.tabla, italics: true, color: T.color.blanco, margin: [0, 2, 0, 0] } : null
                    ].filter(Boolean),
                    fillColor: capaColor,
                    margin: [10, 8, 10, 8]
                }
            ];

            // Caja de componentes (lista bullets)
            const componentes = (capa.componentes || []).map(c => {
                if (typeof c === 'string') {
                    return { text: c, fontSize: T.tamano.tabla, color: C.text, margin: [0, 0, 0, 3] };
                }
                return c;
            });

            const componentesCell = componentes.length > 0
                ? {
                    ul: componentes.map(c => c.text || c),
                    fontSize: T.tamano.tabla, color: C.text,
                    fillColor: T.color.blanco,
                    margin: [16, 8, 12, 8]
                }
                : { text: '—', fontSize: T.tamano.tabla, color: C.textSoft, margin: [10, 8, 10, 8] };

            out.push({
                unbreakable: true,
                table: {
                    widths: ['*'],
                    body: [
                        [headerCells[0]],
                        [componentesCell]
                    ]
                },
                layout: T.layoutCaja(capaColor, 0.5, 'todo'),
                margin: [40, 0, 40, idx === capas.length - 1 ? 12 : 4]
            });

            // Flecha hacia abajo entre capas
            if (idx !== capas.length - 1) {
                // El glifo ▼ (U+25BC) no esta en la fuente embebida y salia como un cuadrito vacio; un canvas (triangulo dibujado)
                // hace que pdfMake agregue una pagina en blanco despues de cada capa. Una V en negrita (la fuente la tiene) hace de flecha.
                out.push({
                    text: 'V',
                    fontSize: T.tamano.kpi,
                    bold: true,
                    alignment: 'center',
                    color: C.primary,
                    margin: [0, 0, 0, 4]
                });
            }
        });

        if (sec.nota) {
            out.push({
                text: sec.nota,
                fontSize: T.tamano.tabla, italics: true, color: C.textSoft,
                alignment: 'justify', margin: [0, 6, 0, 0]
            });
        }

        return out;
    }

    // Wrap unbreakable solo para tablas chicas (<=6 filas)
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
    VS.registerRenderer('DS', function renderDS(data) {
        const tb = VS.templateBase;
        const shared = VS.shared;
        const out = [];
        const secciones = data.secciones || [];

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
                case 'diagrama-arquitectura': contentBlock = renderDiagramaArquitectura(sec, tb); break;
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
