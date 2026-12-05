/* ====================================================================
   VALIDATION SUITE — CUSTODIA DE EVIDENCIAS (lógica pura del AEX)

   El anexo de evidencias (AEX) es un registro de custodia e integridad: no repite lo que dice el informe de pruebas
   (acción, esperado, obtenido, dictamen). Este archivo decide, sin tocar el navegador ni la base:
     - el identificador de cada evidencia (EV-001...), el mismo orden que usa el informe;
     - los controles de completitud («Conforme» / «Revisar»);
     - la historia de reemplazos y retiradas;
     - el texto del que sale la huella del conjunto (manifiesto).
   Lo dibuja templates/aex.js; lo arma buildAexFromGestor (logica-modular.js). Funciona en Node (pruebas) y en el navegador.
   ==================================================================== */

(function (global) {
    'use strict';

    // ====================================================================
    // UNA SOLA CONSTANTE: qué entra en la historia de reemplazos y retiradas.
    //   'tras-finalizacion'  solo lo hecho sobre un caso que ya había sido finalizado y se reabrió (propuesta vigente).
    //   'todos'              todo reemplazo y toda retirada, también los hechos mientras el caso se ejecutaba.
    //   'apagada'            no se muestra historia.
    // ====================================================================
    const MODO_HISTORIA = 'tras-finalizacion';

    const ESTADO_OK = 'Conforme';
    const ESTADO_REVISAR = 'Revisar';
    const ORIGEN_ETIQUETA = { pc: 'Captura de PC', celular: 'Foto de celular', archivo: 'Archivo subido' };

    const pad = (n, l) => String(n).padStart(l || 2, '0');

    /** Compara «TC-OQ-2» y «TC-OQ-10» como personas: por tramos de letras y números. */
    function compararNatural(a, b) {
        const ta = String(a == null ? '' : a).match(/\d+|\D+/g) || [];
        const tb = String(b == null ? '' : b).match(/\d+|\D+/g) || [];
        for (let i = 0; i < Math.max(ta.length, tb.length); i++) {
            const x = ta[i], y = tb[i];
            if (x === undefined) return -1;
            if (y === undefined) return 1;
            if (/^\d+$/.test(x) && /^\d+$/.test(y)) { const d = parseInt(x, 10) - parseInt(y, 10); if (d) return d; }
            else if (x !== y) return x < y ? -1 : 1;
        }
        return 0;
    }

    /**
     * «Paso 3», «paso3», «TC-OQ-001 / Paso 3» -> 3; si no hay número, null. Solo vale la referencia exacta: un texto libre que
     * nombra un paso («verificar el paso 2 del instalador») NO es una referencia. El prefijo opcional es el código del propio caso
     * (`tcId`; sin él se acepta uno con forma de código, «TC-OQ-001») seguido de «/», «·», «-» o «:».
     */
    function pasoDeReferencia(ref, tcId) {
        const t = String(tcId == null ? '' : tcId).trim();
        const codigo = t ? t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') : '[A-Za-z]+(?:-[A-Za-z0-9]+)+';
        const m = new RegExp('^\\s*(?:' + codigo + '\\s*[/\\u00b7\\-\\u2013:]\\s*)?paso\\s*(\\d+)\\s*$', 'i').exec(String(ref == null ? '' : ref));
        return m ? parseInt(m[1], 10) : null;
    }

    /**
     * Código de una prueba sin tcId: «TEST-» más los últimos caracteres alfanuméricos de su id interno (los ids son
     * `test_<milisegundos>_<azar>`: el principio es igual para todas las de una importación, el final no). Acepta ids numéricos.
     */
    function codigoReserva(id, largo) {
        const s = String(id == null ? '' : id).replace(/[^A-Za-z0-9]/g, '');
        return 'TEST-' + (s.slice(-(largo || 6)) || 'SIN-ID').toUpperCase();
    }

    /**
     * El código de cada prueba de un conjunto: su tcId (sin espacios) o, si no tiene, un código de reserva que no se repite dentro
     * del conjunto (si dos ids terminan igual, el segundo usa más caracteres del id y, en último caso, un sufijo «-2»).
     * `pruebas` = [{ id, tcId }] (objetos del gestor). Devuelve Map(prueba -> código). El AEX y el informe de pruebas ejecutadas
     * usan esta misma función, así una prueba lleva el mismo código en los dos documentos.
     */
    function codigosDeCasos(pruebas) {
        const out = new Map();
        const usados = new Set();
        const sin = [];
        (pruebas || []).forEach((t) => {
            const tc = String(t && t.tcId != null ? t.tcId : '').trim();
            if (tc) { out.set(t, tc); usados.add(tc); } else sin.push(t);
        });
        sin.forEach((t) => {
            const largoId = String(t.id == null ? '' : t.id).replace(/[^A-Za-z0-9]/g, '').length;
            let n = 6, c = codigoReserva(t.id, n);
            while (usados.has(c) && n < largoId) { n++; c = codigoReserva(t.id, n); }
            const base = c;
            for (let k = 2; usados.has(c); k++) c = base + '-' + k;
            usados.add(c);
            out.set(t, c);
        });
        return out;
    }

    /**
     * Id del hallazgo que el gestor genera por cada caso que falla («NC-001»; el validador exige NC-### o NC-####). Sale de los
     * dígitos finales del código del caso y es único dentro del conjunto: si dos casos darían el mismo número («TC-IQ-001» y
     * «TC-OQ-001»), o el código no termina en número («TC-OQ-AUTH»), el que va después en orden natural recibe el siguiente
     * número libre. Depende solo del conjunto de códigos, no del orden en que se lo dé. Devuelve Map(tcId -> 'NC-###').
     */
    function idsHallazgosAutomaticos(tcIds) {
        const unicos = Array.from(new Set((tcIds || []).map((t) => String(t == null ? '' : t).trim()).filter(Boolean))).sort(compararNatural);
        const usados = new Set();
        const out = new Map();
        const pendientes = [];
        unicos.forEach((tc) => {
            const m = /(\d+)$/.exec(tc);
            const n = m ? parseInt(m[1], 10) : 0;
            if (n >= 1 && n <= 9999 && !usados.has(n)) { usados.add(n); out.set(tc, n); } else pendientes.push(tc);
        });
        let sig = Math.max(0, ...Array.from(usados)) + 1;
        pendientes.forEach((tc) => { while (usados.has(sig)) sig++; usados.add(sig); out.set(tc, sig); });
        const res = new Map();
        out.forEach((n, tc) => res.set(tc, 'NC-' + pad(n, 3)));
        return res;
    }

    /** 'pc' | 'celular' | 'archivo' según lo que el navegador sabe de la evidencia. */
    function origenDe(ev) {
        const st = String((ev && ev.sourceType) || '');
        if (/^mobile/i.test(st)) return 'celular';
        const exif = ev && ev.exif;
        if (exif && exif.originalFileName) return 'archivo';
        return 'pc';
    }

    /** Fecha local «aaaa-mm-dd» (para nombres de archivo; toISOString da la fecha UTC, que de noche ya es el día siguiente). */
    function fechaLocal(d) {
        const f = d instanceof Date ? d : new Date();
        return f.getFullYear() + '-' + pad(f.getMonth() + 1) + '-' + pad(f.getDate());
    }

    /** Fecha y hora local «dd/mm/aaaa hh:mm:ss» de un valor en milisegundos o segundos, o '—'. */
    function fechaHora(valor, enSegundos) {
        if (valor == null || valor === '' || !isFinite(Number(valor))) return '—';
        const d = new Date(enSegundos ? Number(valor) * 1000 : Number(valor));
        if (isNaN(d.getTime())) return '—';
        return pad(d.getDate()) + '/' + pad(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
    }

    /** Tamaño legible: «12,4 KB» (coma decimal). */
    function tamanoLegible(bytes) {
        if (bytes == null || bytes === '' || !isFinite(Number(bytes)) || Number(bytes) <= 0) return '—';
        const kb = Number(bytes) / 1024;
        return (kb >= 1024 ? (kb / 1024).toFixed(1) + ' MB' : kb.toFixed(1) + ' KB').replace('.', ',');
    }

    /**
     * Asigna EV-001, EV-002... en orden estable: caso (orden natural), paso (sin paso al final del caso) y orden de carga.
     * Devuelve una lista NUEVA, ordenada, con `id`; no modifica la entrada. El informe de pruebas debe usar esta misma función
     * para que el identificador sea el mismo en los dos documentos.
     */
    function asignarIdentificadores(evidencias) {
        const lista = (evidencias || []).map((e, i) => Object.assign({}, e, { _orden: i }));
        lista.sort((a, b) => compararNatural(a.tcId, b.tcId)
            || ((a.paso == null ? 1e9 : a.paso) - (b.paso == null ? 1e9 : b.paso))
            || (a._orden - b._orden));
        const ancho = Math.max(3, String(lista.length).length);
        lista.forEach((e, i) => { e.id = 'EV-' + pad(i + 1, ancho); delete e._orden; });
        return lista;
    }

    /**
     * El identificador EV-### de cada evidencia, calculado sobre el conjunto COMPLETO de un protocolo y devuelto por objeto de
     * evidencia. Lo usan el AEX (construir) y el informe de pruebas ejecutadas: así una evidencia lleva el mismo EV-### en los dos
     * documentos aunque el informe sea de una sola prueba o carpeta. `pruebas` = [{ testId, tcId, evidencias: [ev con criterioRef] }]
     * (todas las del protocolo, en el orden del gestor). Devuelve Map(objeto de evidencia -> 'EV-###').
     */
    function identificadoresPorEvidencia(pruebas) {
        const planas = [];
        (pruebas || []).forEach((t) => {
            const tcId = t.tcId || t.testId;
            (t.evidencias || []).forEach((ev) => planas.push({ tcId: tcId, paso: pasoDeReferencia(ev && ev.criterioRef, tcId), ref: ev }));
        });
        const m = new Map();
        asignarIdentificadores(planas).forEach((e) => m.set(e.ref, e.id));
        return m;
    }

    const MAX_REF = 40;
    const normalizarTexto = (t) => String(t == null ? '' : t).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
        .replace(/\s+/g, ' ').trim().replace(/[\s.,;:!?]+$/, '');
    const sinHtml = (t) => String(t == null ? '' : t).replace(/<[^>]*>/g, ' ').replace(/[<>]/g, '').replace(/\s+/g, ' ').trim();

    /**
     * Cómo se nombra, junto al caso, lo que la persona eligió como «criterio» al cargar la captura (texto libre y opcional).
     * criterios = textos de aceptación del caso; tienePasos = el caso trae procedimiento. Devuelve { txt, criterio }:
     *   «paso N»                       si el caso tiene procedimiento y la referencia dice «Paso N»;
     *   «criterio N» / «criterio de aceptación»   si coincide con un criterio del caso (o dice «Criterio N» / «Criterio aceptación»);
     *   el texto recortado (sin HTML)   si es otro texto;
     *   «sin paso»                     solo si está vacío Y el caso tiene procedimiento; si no, null (solo el caso).
     * `criterio` = true cuando la evidencia quedó atada al criterio de aceptación (no es un paso ni está «sin asignar»).
     */
    function referenciaDe(criterioRef, criterios, tienePasos, tcId) {
        const ref = String(criterioRef == null ? '' : criterioRef).trim();
        if (!ref) return { txt: tienePasos ? 'sin paso' : null, criterio: false };
        const paso = pasoDeReferencia(ref, tcId);
        if (tienePasos && paso != null) return { txt: 'paso ' + paso, criterio: false };
        const lista = (criterios || []).map(normalizarTexto).filter(Boolean);
        const n = normalizarTexto(ref);
        const gen = (i) => ({ txt: lista.length <= 1 ? 'criterio de aceptación' : 'criterio ' + (i + 1), criterio: true });
        const idx = lista.indexOf(n);
        if (idx >= 0) return gen(idx);
        if (/^criterio (de )?aceptacion$/.test(n)) return { txt: 'criterio de aceptación', criterio: true };
        const m = /^criterio (\d+)$/.exec(n);
        if (m && parseInt(m[1], 10) >= 1 && parseInt(m[1], 10) <= lista.length) return gen(parseInt(m[1], 10) - 1);
        const t = sinHtml(ref);
        if (!t) return { txt: tienePasos ? 'sin paso' : null, criterio: false };
        return { txt: t.length > MAX_REF ? t.slice(0, MAX_REF - 1).trimEnd() + '…' : t, criterio: false };
    }

    const refPaso = (e) => e.tcId + (e.refTxt ? ' · ' + e.refTxt : '');

    function listaCorta(items, maximo) {
        const m = maximo || 6;
        const txt = items.slice(0, m).join(', ');
        return items.length > m ? txt + ' y ' + (items.length - m) + ' más' : txt;
    }

    /**
     * Controles de completitud. `evs` ya con identificador; `pasosEsperados` = [{tcId, paso}] de los casos del alcance que
     * traen pasos de procedimiento. Cada control: { clave, titulo, estado, resultado, detalle }.
     */
    function controles(evs, pasosEsperados) {
        const esperados = pasosEsperados || [];
        const out = [];

        // 1. Pasos del protocolo con al menos una evidencia
        const cubiertos = new Set(evs.filter((e) => e.paso != null).map((e) => e.tcId + '|' + e.paso));
        const faltan = esperados.filter((p) => !cubiertos.has(p.tcId + '|' + p.paso));
        if (esperados.length === 0) {
            out.push({ clave: 'pasosSinEvidencia', titulo: 'Pasos del protocolo con al menos una evidencia', estado: ESTADO_REVISAR,
                resultado: 'no comprobable', detalle: 'Ningún caso trae pasos de procedimiento cargados: no hay con qué comparar.' });
        } else {
            out.push({ clave: 'pasosSinEvidencia', titulo: 'Pasos del protocolo con al menos una evidencia',
                estado: faltan.length === 0 ? ESTADO_OK : ESTADO_REVISAR,
                resultado: (esperados.length - faltan.length) + ' de ' + esperados.length,
                detalle: faltan.length === 0 ? 'Todos los pasos tienen evidencia.' : 'Sin evidencia: ' + listaCorta(faltan.map((p) => p.tcId + ' · paso ' + p.paso)) });
        }

        // 2. Evidencias asignadas a un paso (solo las de casos que traen pasos de procedimiento)
        const pasosDe = {};
        esperados.forEach((p) => { (pasosDe[p.tcId] = pasosDe[p.tcId] || new Set()).add(p.paso); });
        if (esperados.length === 0) {
            out.push({ clave: 'evidenciasSinPaso', titulo: 'Evidencias asignadas a un paso', estado: ESTADO_REVISAR,
                resultado: 'no comprobable', detalle: 'Ningún caso trae pasos de procedimiento: las ' + evs.length + ' evidencias no se evalúan en este control.' });
        } else if (!evs.some((e) => pasosDe[e.tcId])) {
            // Hay casos con pasos pero ninguna evidencia de esos casos: no hay nada que evaluar (no es "0 de 0" conforme).
            out.push({ clave: 'evidenciasSinPaso', titulo: 'Evidencias asignadas a un paso', estado: ESTADO_REVISAR,
                resultado: 'no comprobable', detalle: 'Hay casos con pasos de procedimiento pero ninguna de las ' + evs.length + ' evidencias es de uno de ellos: no hay evidencias que evaluar en este control.' });
        } else {
            const evaluadas = evs.filter((e) => pasosDe[e.tcId]);
            const fuera = evs.length - evaluadas.length;
            const sinPaso = evaluadas.filter((e) => !e.esCriterio && (e.paso == null || !pasosDe[e.tcId].has(e.paso)));
            const nota = fuera ? ' (' + fuera + ' ' + (fuera === 1 ? 'evidencia de un caso' : 'evidencias de casos') + ' sin procedimiento no se evalúa' + (fuera === 1 ? '' : 'n') + ' en este control)' : '';
            out.push({ clave: 'evidenciasSinPaso', titulo: 'Evidencias asignadas a un paso',
                estado: sinPaso.length === 0 ? ESTADO_OK : ESTADO_REVISAR,
                resultado: (evaluadas.length - sinPaso.length) + ' de ' + evaluadas.length,
                detalle: (sinPaso.length === 0 ? 'Cada evidencia de un caso con pasos está asignada a un paso.'
                    : listaCorta(sinPaso.map((e) => e.id + ' (' + e.tcId + ' · ' + (e.paso != null ? 'paso ' + e.paso : 'sin paso') + ')')) + ' sin paso asignado o con un paso que el caso no tiene') + nota });
        }

        // 3. Huellas únicas
        const porHuella = {};
        evs.forEach((e) => { if (e.hash) (porHuella[e.hash] = porHuella[e.hash] || []).push(e); });
        const grupos = Object.keys(porHuella).map((h) => porHuella[h]).filter((g) => g.length > 1);
        const repetidas = grupos.reduce((n, g) => n + g.length, 0);
        out.push({ clave: 'huellasRepetidas', titulo: 'Evidencias con huella única',
            estado: grupos.length === 0 ? ESTADO_OK : ESTADO_REVISAR,
            resultado: (evs.length - repetidas) + ' de ' + evs.length,
            detalle: grupos.length === 0 ? 'No hay dos evidencias con la misma imagen.'
                : grupos.map((g) => g.map((e) => e.id).join(' y ') + ' tienen la misma huella (misma imagen)').join('; ') });

        // 4. Huella recalculada igual a la registrada
        const sinImagen = evs.filter((e) => !e.hash);
        const distinta = evs.filter((e) => e.hash && e.hashVerificado === false);
        const sinComparar = evs.filter((e) => e.hash && e.hashVerificado == null);
        const iguales = evs.filter((e) => e.hash && e.hashVerificado === true);
        const malas = sinImagen.length + distinta.length + sinComparar.length;
        const partes = [];
        if (distinta.length) partes.push('no coincide: ' + listaCorta(distinta.map((e) => e.id)));
        if (sinComparar.length) partes.push('sin comparar con el servidor: ' + listaCorta(sinComparar.map((e) => e.id)));
        if (sinImagen.length) partes.push('sin imagen para calcular: ' + listaCorta(sinImagen.map((e) => e.id)));
        out.push({ clave: 'huellaRecalculada', titulo: 'Huella recalculada igual a la registrada',
            estado: malas === 0 ? ESTADO_OK : ESTADO_REVISAR,
            resultado: iguales.length + ' de ' + evs.length,
            detalle: malas === 0 ? 'Se recalculó sobre cada imagen guardada al emitir el anexo.' : partes.join('; ') });

        // 5. Fotos de celular incorporadas
        const celular = evs.filter((e) => e.origen === 'celular');
        const celularMal = celular.filter((e) => e.hashVerificado !== true);
        out.push({ clave: 'fotosCelular', titulo: 'Fotos de celular incorporadas, con huella verificada',
            estado: celularMal.length === 0 ? ESTADO_OK : ESTADO_REVISAR,
            resultado: celular.length === 0 ? 'ninguna' : (celular.length - celularMal.length) + ' de ' + celular.length,
            detalle: celular.length === 0 ? 'No hay fotos de celular.'
                : listaCorta(celular.map((e) => e.id)) + (celularMal.length ? ' (revisar: ' + listaCorta(celularMal.map((e) => e.id)) + ')' : ' (huella verificada)') });
        // Sin evidencias no hay nada que comprobar: un control vacío no puede decir «Conforme»
        if (evs.length === 0) {
            out.forEach((c) => {
                if (c.clave === 'pasosSinEvidencia') return;       // ya dice «Sin evidencia» por cada paso esperado, o «no comprobable»
                c.estado = ESTADO_REVISAR; c.resultado = 'no comprobable'; c.detalle = 'No hay evidencias en el alcance de este anexo: no hay con qué comprobarlo.';
            });
        }
        return out;
    }

    /** Identifica un id que dejó la auditoria (puede venir recortado a 80 caracteres) entre los ids completos conocidos. */
    function resolverId(idAuditoria, ids) {
        if (!idAuditoria) return null;
        if (ids.indexOf(idAuditoria) >= 0) return idAuditoria;
        const prefijo = ids.filter((c) => c.indexOf(idAuditoria) === 0);
        return prefijo.length === 1 ? prefijo[0] : null;
    }

    /**
     * Historia de reemplazos y retiradas a partir de los eventos ya estructurados del servidor (evidence-historia).
     * ctx: { cidAId: {compoundId: 'EV-001'}, casoDePrueba: {pruebaId: 'TC-OQ-001'} }.
     * Una prueba cuenta como «ya finalizada» desde su primera finalización (execution_finalize o entity_finalized de tipo tests).
     * Devuelve { modo, filas, sinDetalle, protocolo } con las filas en orden cronológico. Las huellas son las 12 caracteres
     * que guarda la auditoria; no se completan.
     */
    function historia(eventos, ctx, modo) {
        const m = modo || MODO_HISTORIA;
        const res = { modo: m, filas: [], sinDetalle: 0 };
        if (m === 'apagada') return res;
        const ids = Object.keys((ctx && ctx.cidAId) || {});
        const finalizadas = new Set();
        let hayFinalizacion = false;
        const caso = (pid) => ((ctx && ctx.casoDePrueba) || {})[pid] || null;
        const admitida = (pruebaId) => m === 'todos' || (pruebaId && finalizadas.has(pruebaId));
        const lista = (eventos || []).slice().sort((a, b) => (a.cuando || 0) - (b.cuando || 0));
        lista.forEach((e) => {
            if (e.accion === 'execution_finalize' && e.prueba_id) { finalizadas.add(e.prueba_id); hayFinalizacion = true; return; }
            if (e.accion === 'entity_finalized') {
                hayFinalizacion = true;
                if (e.tipo === 'tests' && e.entidad_id) finalizadas.add(e.entidad_id);
                return;
            }
            if (e.accion === 'evidence_replace') {
                res.sinDetalle += e.sin_detalle || 0;
                (e.items || []).forEach((it) => {
                    const pid = it.prueba;
                    if (!admitida(pid)) return;
                    const cid = resolverId(it.id, ids);
                    res.filas.push({ cuando: e.cuando, accion: 'Reemplazada', ev: cid ? ctx.cidAId[cid] : '—', caso: caso(pid) || pid || '—',
                        quien: e.quien || null, anterior: it.huella_anterior || null, nueva: it.huella_nueva || null });
                });
            } else if (e.accion === 'evidence_delete') {
                if (!admitida(e.prueba_id)) return;
                res.filas.push({ cuando: e.cuando, accion: 'Retirada', ev: '(retirada)', caso: caso(e.prueba_id) || e.prueba || '—',
                    quien: e.quien || null, anterior: e.huella || null, nueva: null });
            } else if (e.accion === 'evidence_delete_all') {
                if (m === 'todos' || hayFinalizacion) {
                    res.filas.push({ cuando: e.cuando, accion: 'Retiradas todas', ev: '(todas)', caso: 'todo el proyecto',
                        quien: e.quien || null, anterior: null, nueva: null });
                }
            }
        });
        return res;
    }

    /** Texto del que sale la huella del conjunto: una línea «EV-001 huella» por evidencia con huella, en orden de identificador. */
    function manifiestoTexto(evs) {
        return evs.filter((e) => e.hash).slice().sort((a, b) => compararNatural(a.id, b.id)).map((e) => e.id + ' ' + e.hash + '\n').join('');
    }

    /** Huella SHA-256 (hex) del conjunto, con la función de hash que se le pase (async: crypto.subtle en el navegador). */
    async function huellaManifiesto(evs, sha256Texto) {
        return sha256Texto(manifiestoTexto(evs));
    }

    /** Resumen de totales para la primera hoja. */
    function resumen(evs, hist, ctls) {
        return {
            evidencias: evs.length,
            casos: new Set(evs.map((e) => e.tcId)).size,
            fotosCelular: evs.filter((e) => e.origen === 'celular').length,
            reemplazos: hist.filas.filter((f) => f.accion === 'Reemplazada').length,
            retiradas: hist.filas.filter((f) => f.accion === 'Retirada' || f.accion === 'Retiradas todas').length,
            puntosARevisar: ctls.filter((c) => c.estado === ESTADO_REVISAR).length
        };
    }

    /**
     * Arma todo lo que el renderer necesita. entrada: { evidencias, pasosEsperados, eventos, casoDePrueba, modoHistoria }.
     * Cada evidencia: { cid, tcId, paso, hash, hashVerificado, origen, formato, dim, bytes, subida:{cuando,quien}, archivo }.
     * Devuelve { evidencias (ordenadas, con id), controles, historia, resumen, manifiestoTexto, estados }.
     */
    function armar(entrada) {
        const evs = asignarIdentificadores(entrada.evidencias);
        const cidAId = {};
        evs.forEach((e) => { if (e.cid) cidAId[e.cid] = e.id; });
        const ctls = controles(evs, entrada.pasosEsperados);
        const hist = historia(entrada.eventos, { cidAId: cidAId, casoDePrueba: entrada.casoDePrueba || {} }, entrada.modoHistoria);
        return { evidencias: evs, controles: ctls, historia: hist, resumen: resumen(evs, hist, ctls), manifiestoTexto: manifiestoTexto(evs) };
    }

    const FORMATOS = { 'image/png': 'PNG', 'image/jpeg': 'JPEG', 'image/jpg': 'JPEG', 'image/webp': 'WebP', 'image/gif': 'GIF', 'image/svg+xml': 'SVG' };
    const mimeDeUri = (uri) => { const m = /^data:([^;,]+)/.exec(String(uri || '')); return m ? m[1].toLowerCase() : ''; };
    const bytesDeUri = (uri) => { const i = String(uri || '').indexOf(','); return i < 0 ? null : Math.floor((String(uri).length - i - 1) * 3 / 4); };
    const dimensionesDe = (ev, ind) => {
        const d = ev && ev.dimensions;
        if (d && Number(d.width) > 0 && Number(d.height) > 0) return d.width + ' × ' + d.height + ' px';
        if (ind && ind.width && ind.height) return ind.width + ' × ' + ind.height + ' px';
        return null;
    };

    /**
     * Del estado del gestor (más lo que dice el servidor) al contenido de la sección «aex-custodia».
     * entrada: {
     *   (cada prueba admite ademas `nombre` y `resultado`: el nombre del caso y su resultado ya normalizado, para el inventario)
     *   pruebas:   [{ testId, tcId, pasos: [n, ...], criterios: ['texto', ...], evidencias: [{ cid, criterioRef, image, miniatura, hash, hashVerificado,
     *                 sourceType, exif, dimensions }] }]   // `pasos` = números de paso del procedimiento del caso (puede ir vacío)
     *   indice:    { cid: { size, mime, width, height } } | null      // GET /evidence?index=1
     *   historia:  { eventos, evidencias: { cid: { creada, creada_por } } } | null   // GET /evidence-historia (segundos)
     *   informeCodigo, modoHistoria
     * }
     * No guarda nada ni calcula huellas; la huella del conjunto la agrega quien emite (huellaManifiesto).
     */
    function construir(entrada) {
        const ind = entrada.indice || {};
        const his = entrada.historia || { eventos: [], evidencias: {} };
        const casoDePrueba = {};
        const pasosEsperados = [];
        const planas = [];
        (entrada.pruebas || []).forEach((t) => {
            const tcId = t.tcId || t.testId;
            casoDePrueba[String(t.testId).replace(/[^a-zA-Z0-9_-]/g, '_')] = tcId;
            (t.pasos || []).forEach((n) => pasosEsperados.push({ tcId: tcId, paso: n }));
            const tienePasos = (t.pasos || []).length > 0;
            (t.evidencias || []).forEach((ev) => {
                const i = ind[ev.cid] || null;
                const meta = (his.evidencias || {})[ev.cid] || null;
                const mime = (i && i.mime) || mimeDeUri(ev.image);
                const bytes = (i && i.size) || bytesDeUri(ev.image);
                const ref = referenciaDe(ev.criterioRef, t.criterios, tienePasos, tcId);
                planas.push({
                    cid: ev.cid, tcId: tcId, casoNombre: t.nombre || '', casoResultado: t.resultado || '', paso: pasoDeReferencia(ev.criterioRef, tcId), refTxt: ref.txt, esCriterio: ref.criterio, hash: ev.hash || null, hashVerificado: ev.hashVerificado == null ? null : ev.hashVerificado,
                    origen: origenDe(ev), formato: FORMATOS[mime] || (mime ? mime.replace('image/', '').toUpperCase() : '—'), dim: dimensionesDe(ev, i), bytes: bytes,
                    subidaCuando: meta && meta.creada != null ? meta.creada : null, subidaQuien: (meta && meta.creada_por) || null,
                    miniatura: ev.miniatura || null, image: ev.miniatura ? null : (ev.image || null)
                });
            });
        });
        const a = armar({ evidencias: planas, pasosEsperados: pasosEsperados, eventos: his.eventos, casoDePrueba: casoDePrueba, modoHistoria: entrada.modoHistoria });
        // marcas por evidencia: lo que el revisor tiene que mirar (todo en ámbar en el PDF)
        const marcas = {};
        const marcar = (id, txt) => { (marcas[id] = marcas[id] || []).push(txt); };
        const dup = {};
        a.evidencias.forEach((e) => { if (e.hash) (dup[e.hash] = dup[e.hash] || []).push(e.id); });
        const conPaso = {};
        pasosEsperados.forEach((p) => { (conPaso[p.tcId] = conPaso[p.tcId] || new Set()).add(p.paso); });
        a.evidencias.forEach((e) => {
            if (conPaso[e.tcId] && !e.esCriterio && (e.paso == null || !conPaso[e.tcId].has(e.paso))) marcar(e.id, 'Sin paso');
            if (e.hash && dup[e.hash].length > 1) marcar(e.id, 'Huella repetida');
            if (!e.hash) marcar(e.id, 'Sin imagen');
            else if (e.hashVerificado === false) marcar(e.id, 'Huella no coincide');
            else if (e.hashVerificado == null) marcar(e.id, 'Huella sin comparar');
        });
        a.historia.filas.forEach((f) => { if (/^EV-/.test(f.ev) && f.accion === 'Reemplazada') marcar(f.ev, 'Reemplazada'); });
        const evidencias = a.evidencias.map((e, i) => ({
            id: e.id, orden: i, tcId: e.tcId, casoNombre: e.casoNombre || '', casoResultado: e.casoResultado || '', paso: e.paso, referencia: refPaso(e), refTxt: e.refTxt || null, origen: e.origen, origenTxt: ORIGEN_ETIQUETA[e.origen],
            formatoTxt: e.formato + (e.dim ? '\n' + e.dim : '') + (e.bytes != null ? '\n' + tamanoLegible(e.bytes) : ''),
            subidaTxt: e.subidaCuando != null ? fechaHora(e.subidaCuando, true) + (e.subidaQuien ? '\n' + e.subidaQuien : '') : '—',
            hash: e.hash, hashCorto: e.hash ? e.hash.slice(0, 8) : null, marcas: marcas[e.id] || [], miniatura: e.miniatura, image: e.image
        }));
        if (!entrada.historia) a.historia = { modo: 'sin-datos', filas: [], sinDetalle: 0 };     // no se pudo leer la auditoria: no se afirma que no haya historia
        const filas = a.historia.filas.map((f) => ({
            cuandoTxt: fechaHora(f.cuando, true), ev: f.ev, accion: f.accion, quien: f.quien, caso: f.caso,
            huellasTxt: f.accion === 'Retiradas todas' ? '—' : ((f.anterior || '—') + '  >  ' + (f.nueva || (f.accion === 'Retirada' ? '(retirada)' : '—')))
        }));
        return {
            informeCodigo: entrada.informeCodigo || '', evidencias: evidencias, controles: a.controles, resumen: a.resumen,
            historia: { modo: a.historia.modo, filas: filas, sinDetalle: a.historia.sinDetalle, truncado: !!(entrada.historia && entrada.historia.truncado) },
            manifiesto: { cantidad: a.evidencias.filter((e) => e.hash).length, huella: null }, manifiestoTexto: a.manifiestoTexto,
            evidenciasConId: a.evidencias.map((e) => ({ cid: e.cid, id: e.id }))
        };
    }

    const API = {
        MODO_HISTORIA: MODO_HISTORIA, ESTADO_OK: ESTADO_OK, ESTADO_REVISAR: ESTADO_REVISAR, ORIGEN_ETIQUETA: ORIGEN_ETIQUETA,
        compararNatural: compararNatural, fechaLocal: fechaLocal, codigoReserva: codigoReserva, codigosDeCasos: codigosDeCasos, idsHallazgosAutomaticos: idsHallazgosAutomaticos, pasoDeReferencia: pasoDeReferencia, referenciaDe: referenciaDe, origenDe: origenDe, fechaHora: fechaHora,
        tamanoLegible: tamanoLegible, asignarIdentificadores: asignarIdentificadores, identificadoresPorEvidencia: identificadoresPorEvidencia, controles: controles, historia: historia,
        manifiestoTexto: manifiestoTexto, huellaManifiesto: huellaManifiesto, resumen: resumen, armar: armar, resolverId: resolverId, construir: construir
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = API;
    if (global) {
        const VS = global.ValidationSuite = global.ValidationSuite || {};
        VS.aexCustodia = API;
    }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
