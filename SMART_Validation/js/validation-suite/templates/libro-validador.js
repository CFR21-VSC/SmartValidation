/* ====================================================================
   VALIDATION SUITE — TEMPLATE «LIBRO DEL VALIDADOR»
   Exportacion a PDF de validator-book.html (guia de solo lectura de los Test Cases de PIQ / POQ / PPQ, con su trazabilidad
   cruzada a URS y RA). Antes se «exportaba» imprimiendo la pagina; ahora se dibuja con el motor y el tema comunes
   (VS.renderDocument): portada, pagina 2 (control de cambios y matriz: quien lo exporto y cuando), encabezado y pie, tablas del tema.

   VS.libroValidador.armarDocumento(entrada) arma el JSON del documento a partir de los datos que ya tiene la pagina.
   entrada = {
     tcs: [TC...],                        // en el orden del libro
     meta: { type, code, version, projName },   // protocolo (o libro completo)
     protocolos: [{ type, code, version }],     // los protocolos realmente cargados (libro completo)
     protoDe: (tc) => { type, code, version },  // protocolo al que pertenece cada TC
     multi: bool,
     paquete: { code, systemName, systemVersion, client, consultant },   // del propio protocolo cargado
     resolverUrs: (id) => { descripcion, criticidad, docCode } | null,
     resolverRa:  (id) => { descripcion, docCode } | null,
     generadoPor: string | null, ahora: Date, origenDatos: string | null
   }
   Nada se inventa: lo que falta dice «No informado» (version del protocolo, quien lo exporto, codigo del TC...).
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite;
    if (!VS || !VS.tema || !VS.registerRenderer) {
        console.error('[libro-validador.js] ValidationSuite o el tema no estan cargados');
        return;
    }
    const T = VS.tema;
    const TC = T.color;
    const TS = T.tamano;

    const NO_INFORMADO = 'No informado';
    const ETIQUETA_FASE = { PIQ: 'IQ', POQ: 'OQ', PPQ: 'PQ' };
    const ROTULO_PROTOCOLO = { PIQ: 'IQ — Instalación', POQ: 'OQ — Operativa', PPQ: 'PQ — Desempeño' };

    const lleno = (v) => v != null && String(v).trim() !== '';
    const txt = (v) => (lleno(v) ? String(v) : NO_INFORMADO);
    const conV = (v) => (lleno(v) ? ' v' + v : '');
    const refProtocolo = (m) => [m && m.type, m && m.code].filter(lleno).join(' ') + (m && lleno(m.version) ? ' v' + m.version : (m ? ' (versión no informada)' : ''));

    function fechaHoraLocal(d) {
        const p2 = (n) => String(n).padStart(2, '0');
        return p2(d.getDate()) + '/' + p2(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' + p2(d.getHours()) + ':' + p2(d.getMinutes());
    }

    // ---------- armado del documento ----------
    function armarDocumento(e) {
        const ahora = e.ahora instanceof Date ? e.ahora : new Date();
        const iso = ahora.toISOString();
        const quien = lleno(e.generadoPor) ? String(e.generadoPor) : NO_INFORMADO;
        const meta = e.meta || {};
        const pk = e.paquete || {};
        const titulo = 'Libro del Validador';
        const extras = {};
        extras['Protocolo'] = e.multi
            ? (e.protocolos || []).map(refProtocolo).join(' · ') || NO_INFORMADO
            : refProtocolo(meta);
        extras['Total de Test Cases'] = String((e.tcs || []).length);
        if (lleno(e.origenDatos)) extras['Origen de los datos'] = e.origenDatos;
        return {
            type: 'LIBRO_VALIDADOR',
            package: { code: pk.code || '', systemName: pk.systemName || NO_INFORMADO, systemVersion: pk.systemVersion || '', client: pk.client || '', consultant: pk.consultant },
            document: {
                code: 'LV-' + (e.multi ? ((e.protocolos || []).map((p) => ETIQUETA_FASE[p.type] || p.type).join('-') || 'COMPLETO') : txt(meta.code)).replace(/\s+/g, '-'),
                titleEs: titulo, titleEn: 'Validator Book', headerTitle: titulo,
                issueDate: iso, status: 'Generado a pedido (no se almacena)', extras: extras
            },
            controlCambios: [{ version: '', fecha: iso, autor: quien, descripcion: 'Exportación del Libro del Validador (guía de solo lectura de los protocolos) el ' + fechaHoraLocal(ahora) + ' (hora del equipo que lo exportó).' }],
            matrizAprobaciones: [{ rol: 'Exportó el libro', nombre: quien, fecha: iso }],
            secciones: [{ tipo: 'libro-validador', datos: {
                tcs: e.tcs || [], meta: meta, multi: !!e.multi, protoDe: e.protoDe, resolverUrs: e.resolverUrs, resolverRa: e.resolverRa
            } }]
        };
    }

    // ---------- piezas ----------
    function parrafo(texto, extra) {
        return Object.assign({ text: texto, fontSize: T.parrafo.fontSize, color: TC.texto, lineHeight: T.parrafo.lineHeight, margin: T.parrafo.margen.slice() }, extra || {});
    }

    function etiquetaNivel(nivel) {
        const col = T.estado(nivel);
        return { text: String(nivel).toUpperCase(), bold: true, color: col || TC.textoSuave, fontSize: TS.tabla };
    }

    /** Caja de aviso con titulo: criterio de aceptacion / evidencia esperada. */
    function caja(titulo, contenido, fondo, colorTitulo) {
        return { unbreakable: true, table: { widths: ['*'], body: [[{
            stack: [{ text: titulo, bold: true, fontSize: TS.tabla, color: colorTitulo, margin: [0, 0, 0, 2] }].concat(contenido),
            fillColor: fondo, margin: [6, 5, 6, 5]
        }]] }, layout: T.layout('sinBorde'), margin: [0, 2, 0, 6] };
    }

    function bandaTc(tc, idx, meta, marcarDoc) {
        const nivel = tc.nivel || tc.profundidad || '';
        const derecha = [{ text: refProtocolo(meta), fontSize: TS.chico, color: TC.sobrePrimario, alignment: 'right' }];
        const tags = [nivel ? String(nivel).toUpperCase() : null, lleno(tc.tipoTC) ? String(tc.tipoTC).toUpperCase() : null].filter(Boolean);
        if (tags.length) derecha.push({ text: tags.join(' · '), fontSize: TS.chico, bold: true, color: TC.blanco, alignment: 'right', margin: [0, 2, 0, 0] });
        return { unbreakable: true, table: { widths: ['*', 150], body: [[
            { stack: [
                { text: lleno(tc.tcId) ? tc.tcId : 'Sin código (caso n.º ' + (idx + 1) + ')', fontSize: TS.sub, bold: true, color: TC.sobrePrimario },
                { text: txt(tc.titulo), fontSize: TS.cuerpo + 1.5, bold: true, color: TC.blanco, margin: [0, 2, 0, 0] }
            ], fillColor: TC.primario, margin: [8, 6, 4, 6] },
            { stack: derecha, fillColor: TC.primario, margin: [4, 6, 8, 6] }
        ]] }, layout: T.layout('sinBorde'), margin: [0, 0, 0, 6] };
    }

    function bloqueTc(tc, idx, d) {
        const meta = d.multi && d.protoDe ? (d.protoDe(tc) || d.meta) : d.meta;
        const out = [bandaTc(tc, idx, meta)];
        // alias que ya resuelve la pantalla: PIQ usa profundidad / criterios / raScore / grupo; OQ y PQ nivel / criterioAceptacion / rpn / grupoFuncional
        const nivel = tc.nivel || tc.profundidad || '';
        const grupo = tc.grupoFuncional || tc.grupo || '';
        const rpn = tc.rpn != null ? tc.rpn : (tc.raScore != null ? tc.raScore : null);
        const rpnEtiqueta = tc.raScore != null && tc.rpn == null ? 'RA Score' : 'RPN';
        const criterios = Array.isArray(tc.criterios) ? tc.criterios : [];

        if (lleno(tc.objetivo)) { out.push(T.h2('Objetivo', { margenSuperior: 2 })); out.push(parrafo(String(tc.objetivo))); }

        const precs = Array.isArray(tc.precondiciones) ? tc.precondiciones : [];
        if (precs.length) {
            out.push(T.h2('Precondiciones', { margenSuperior: 2 }));
            out.push({ ul: precs.map((p) => ({ text: typeof p === 'string' ? p : (p.texto || JSON.stringify(p)), fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight })), margin: [0, 0, 0, 6] });
        }

        const pasos = Array.isArray(tc.procedimiento) ? tc.procedimiento : [];
        if (pasos.length) {
            out.push(T.h2('Procedimiento', { margenSuperior: 2 }));
            const body = [[T.th('Paso'), T.th('Instrucción'), T.th('Resultado esperado')]];
            pasos.forEach((p, i) => body.push([
                T.td(String(lleno(p.paso) ? p.paso : i + 1), { bold: true, alignment: 'center' }),
                T.td(p.instruccion || ''),
                T.td(p.resultadoEsperado || '', { italics: true, color: TC.textoSuave })
            ]));
            out.push({ table: { widths: [30, '*', 150], body: body, headerRows: 1 }, layout: T.layout('estandar'), margin: [0, 0, 0, 6] });
        }

        if (lleno(tc.criterioAceptacion)) {
            out.push(caja('Criterio de aceptación', [{ text: String(tc.criterioAceptacion), fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight }], TC.fondoAviso, TC.aviso));
        } else if (criterios.length) {
            out.push(caja('Criterios de aceptación', [{ ul: criterios.map((c) => ({ text: String(c), fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight })) }], TC.fondoAviso, TC.aviso));
        }
        if (lleno(tc.evidenciaEsperada)) {
            out.push(caja('Evidencia esperada', [{ text: String(tc.evidenciaEsperada), fontSize: TS.cuerpo, color: TC.texto, lineHeight: T.parrafo.lineHeight }], TC.fondoSuave, TC.primario));
        }

        // Datos del caso (pie de la tarjeta de la pantalla)
        const ursArr = Array.isArray(tc.ursVinculados) ? tc.ursVinculados : [];
        const fila = [];
        if (nivel) fila.push({ text: [{ text: 'Nivel: ', bold: true }, etiquetaNivel(nivel)], fontSize: TS.tabla });
        if (grupo) fila.push({ text: [{ text: 'Grupo func.: ', bold: true }, String(grupo)], fontSize: TS.tabla });
        if (tc.raVinculado) fila.push({ text: [{ text: 'RA: ', bold: true }, String(tc.raVinculado)], fontSize: TS.tabla });
        if (ursArr.length) fila.push({ text: [{ text: 'URS: ', bold: true }, ursArr.map(String).join(', ')], fontSize: TS.tabla });
        if (rpn != null) fila.push({ text: [{ text: rpnEtiqueta + ': ', bold: true }, String(rpn)], fontSize: TS.tabla });
        if (fila.length) {
            out.push({ table: { widths: ['*'], body: [[{ text: fila.reduce((a, f, i) => a.concat(i ? [{ text: '     ' }] : [], [f]), []), fontSize: TS.tabla, color: TC.texto, margin: [0, 3, 0, 3] }]] }, layout: T.layout('cajaLiviana'), margin: [0, 2, 0, 6] });
        }

        // Trazabilidad cruzada
        const raId = tc.raVinculado || '';
        if (ursArr.length || raId) {
            out.push(T.h2('Trazabilidad cruzada — origen del requisito', { margenSuperior: 4 }));
            ursArr.forEach((id) => {
                const info = d.resolverUrs ? d.resolverUrs(String(id)) : null;
                const lineas = [{ text: [{ text: 'URS  ', bold: true, color: TC.secundario }, { text: String(id), bold: true }, info && lleno(info.criticidad) ? { text: '   ' + info.criticidad, bold: true, color: TC.error } : ''], fontSize: TS.cuerpo }];
                if (info && lleno(info.descripcion)) lineas.push({ text: info.descripcion, fontSize: TS.tabla, color: TC.texto, margin: [0, 2, 0, 0] });
                lineas.push({ text: info ? 'Origen: ' + (info.docCode || 'URS') : 'Origen: URS — el requisito no se encontró en el documento cargado', fontSize: TS.chico, color: TC.textoSuave, margin: [0, 2, 0, 0] });
                out.push({ unbreakable: true, table: { widths: ['*'], body: [[{ stack: lineas, margin: [6, 4, 6, 4] }]] }, layout: T.layout('acento'), margin: [0, 0, 0, 4] });
            });
            if (raId) {
                const info = d.resolverRa ? d.resolverRa(String(raId)) : null;
                const lineas = [{ text: [{ text: 'RA  ', bold: true, color: TC.naranja }, { text: String(raId), bold: true }], fontSize: TS.cuerpo }];
                if (info && lleno(info.descripcion)) lineas.push({ text: info.descripcion, fontSize: TS.tabla, color: TC.texto, margin: [0, 2, 0, 0] });
                lineas.push({ text: info ? 'Origen: ' + (info.docCode || 'RA') : 'Origen: RA — el riesgo no se encontró en el documento cargado', fontSize: TS.chico, color: TC.textoSuave, margin: [0, 2, 0, 0] });
                out.push({ unbreakable: true, table: { widths: ['*'], body: [[{ stack: lineas, margin: [6, 4, 6, 4] }]] }, layout: T.layout('acento'), margin: [0, 0, 0, 4] });
            }
        }
        return out;
    }

    VS.registerRenderer('LIBRO_VALIDADOR', function renderLibroValidador(data) {
        const sec = (data.secciones || []).find((s) => s && s.tipo === 'libro-validador');
        const d = (sec && sec.datos) || { tcs: [], meta: {} };
        const out = [];
        let ultimo = null;
        (d.tcs || []).forEach((tc, i) => {
            const meta = d.multi && d.protoDe ? (d.protoDe(tc) || d.meta) : d.meta;
            const proto = d.multi ? (meta && meta.type) : '_unico';
            let saltar = i > 0;
            if (proto !== ultimo) {
                ultimo = proto;
                const nTc = (d.tcs || []).filter((t) => (d.multi && d.protoDe ? ((d.protoDe(t) || d.meta || {}).type) : '_unico') === proto).length;
                const cab = T.h1((d.multi ? (ROTULO_PROTOCOLO[proto] || proto) + ' — ' : '') + refProtocolo(meta) + ' · ' + nTc + ' Test Case' + (nTc === 1 ? '' : 's'), { margenSuperior: 0 });
                if (i > 0) cab[0].pageBreak = 'before';
                out.push(...cab);
                saltar = false;
            }
            const bloque = bloqueTc(tc, i, d);
            if (saltar) bloque[0].pageBreak = 'before';
            out.push(...bloque);
        });
        if (!out.length) out.push(parrafo('El libro no tiene Test Cases.', { bold: true }));
        return out;
    });

    VS.libroValidador = { armarDocumento: armarDocumento };
})(window);
