// Libro de Validacion, PARTE 1 (datos): el libro no muestra un dato que no es cierto; donde falta dice "No informado".
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales y fixtures ficticios (tests/docs/_motor-pdf.cjs).
//   1.1 el libro regenera el AEX con las evidencias VIVAS (estadoVivoDelProyecto, evidencias con hasImage), una por protocolo;
//   1.2 el veredicto sale de los dictamenes confirmados (nunca "SISTEMA VALIDADO" por defecto); sin servidor = "no disponible";
//   1.3 registro de firmas y contador leen las firmas selladas (_sealedSigners / firmas-horizontales), no tabla-firmas-final;
//   1.4 indice maestro: Creacion sin la fecha de carga, Aprobacion = ultima firma sellada de aprobacion, enlaces a anclas reales;
//   1.5 version del paquete real o "No informada"; sin periodo no se imprime el rotulo;
//   1.6 titulos sin cortar; 1.7 prefacio acorde al contenido del PDF; 1.8 fecha local en el nombre del archivo;
//   1.9 EVRA, EVPROT y EVIR con lugar y etiqueta propios.
const fs = require('fs');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('libro-datos');

const EPOCH_A = 1790000000;   // 21/09/2026
const EPOCH_B = 1790100000;   // 22/09/2026 (la mas reciente de las de aprobacion)
const EPOCH_REV = 1790200000; // 23/09/2026, pero es de REVISION: no cuenta como aprobacion
const sellado = (extra) => Object.assign({ doc_type: 'URS', round_status: 'sealed', phase: 'approval', role_label: 'Aprobador', display_name: 'Usuario de prueba A', username: 'prueba_a', audit_hash: 'ABCDEF0123456789'.repeat(4) }, extra);

(async () => {
  let m = null;
  try {
    m = await M.abrir();
    const P = m.page;
    // evaluate de Playwright admite UN argumento: se pasan varios envolviendolos
    const ev = (fn, ...args) => P.evaluate(({ f, a }) => (0, eval)('(' + f + ')')(...a), { f: fn.toString(), a: args });
    await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js') });
    await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'ui', 'book-preview.js') });
    await ev(() => {
      const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40;
      const g = cv.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 40, 40);
      window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
      window.__generateOrig = window.ValidationSuite.bookBuilder.generate;   // 1.1 y 1.2 la reemplazan por una que captura
      // todos los textos de un arbol pdfMake
      window.__textos = (n, out) => {
        out = out || [];
        if (n == null) return out;
        if (typeof n === 'string') { out.push(n); return out; }
        if (Array.isArray(n)) { n.forEach(x => window.__textos(x, out)); return out; }
        if (typeof n === 'object') {
          if (n.text != null) window.__textos(n.text, out);
          ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__textos(n[k], out); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__textos(x, out)));
        }
        return out;
      };
      // ids y destinos de enlace de un arbol
      window.__ids = (n, out) => { out = out || new Set(); if (n && typeof n === 'object') { if (typeof n.id === 'string') out.add(n.id); Object.keys(n).forEach(k => { if (k !== 'layout') window.__ids(n[k], out); }); } return out; };
      window.__destinos = (n, out) => { out = out || []; if (n && typeof n === 'object') { if (typeof n.linkToDestination === 'string') out.push(n.linkToDestination); Object.keys(n).forEach(k => { if (k !== 'layout') window.__destinos(n[k], out); }); } return out; };
      // la tabla del indice maestro (la que tiene la columna "Creacion")
      window.__tablaIndice = (content) => {
        let hallada = null;
        const rec = (n) => { if (hallada || n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; }
          if (n.table && n.table.body && (n.table.body[0] || []).some(x => x && typeof x.text === 'string' && /^Creaci/.test(x.text))) { hallada = n; return; }
          ['stack', 'columns'].forEach(k => n[k] && rec(n[k])); };
        rec(content); return hallada;
      };
    });

    // PDF_DICTAMENES es un const global de js/pdf-exportacion.js (visible por nombre desnudo)
    await P.addScriptTag({ content: "const PDF_DICTAMENES = { NO_CUMPLE: 'No cumple', CUMPLE_LIMITACIONES: 'Cumple con limitaciones aceptadas', CUMPLE_OBSERVACIONES: 'Cumple con observaciones', CUMPLE: 'Cumple' };" });
    const fx = (n) => M.leerFixture(n);
    const clonar = (d) => JSON.parse(JSON.stringify(d));
    const entrada = (d, extra) => Object.assign({ type: d.type, data: clonar(d) }, extra || {});
    const urs = fx('urs-drp-sis-001'), ra = fx('ra-drp-sis-001'), vp = fx('vp-drp-sis-001'), aex = fx('aex-drp-sis-001');
    const sinNada = (d) => { const x = clonar(d); x.controlCambios = []; x.matrizAprobaciones = []; if (x.document) delete x.document.issueDate; x._sealedSigners = undefined; x.secciones = (x.secciones || []).filter(s => s.tipo !== 'tabla-firmas-final' && s.tipo !== 'firmas-horizontales'); return x; };

    // ============ 1.1 el AEX se regenera con el estado VIVO ============
    {
      const r = await ev(async (aexData) => {
        const VS = window.ValidationSuite;
        const llamadas = [];
        let activo = 'p1';
        window.packageDocs = [{ type: 'AEX', code: 'AEX-VIEJO', data: JSON.parse(JSON.stringify(aexData)) }, { type: 'URS', data: { type: 'URS', package: aexData.package, document: { code: 'URS-X', version: '1.0' }, secciones: [] } }];
        // el gestor real NO expone window.tests (es un let de logica-modular.js): solo estadoVivoDelProyecto
        delete window.tests;
        const evCon = { isEmpty: false, hasImage: true };   // imagen en IndexedDB/servidor, NO en memoria
        window.estadoVivoDelProyecto = () => ({
          protocols: [{ id: 'p1', code: 'PIQ-1', type: 'PIQ' }, { id: 'p2', code: 'POQ-1', type: 'POQ' }],
          groups: [{ id: 'g1', protocolId: 'p1' }, { id: 'g2', protocolId: 'p2' }],
          tests: [{ id: 't1', groupId: 'g1', evidences: [evCon] }, { id: 't2', groupId: 'g2', evidences: [evCon, { isEmpty: true }] }, { id: 't3', groupId: 'g2', evidences: [{ isEmpty: true }] }]
        });
        window.getProtocoloActivo = () => activo;
        window.setProtocoloActivo = (id) => { activo = id; };
        window.drpBuildAexFromGestor = async () => { llamadas.push(activo); const d = JSON.parse(JSON.stringify(aexData)); d.document = Object.assign({}, d.document, { code: 'AEX-VIVO-' + activo }); return d; };
        let capt = null;
        VS.bookBuilder.generate = async (pkg, opts) => { capt = { pkg, opts }; };
        await window.previewBookInline();
        return { llamadas, activoFinal: activo, codigos: capt ? capt.pkg.filter(d => d.type === 'AEX').map(d => d.data.document.code) : null, hayUrs: capt ? capt.pkg.some(d => d.type === 'URS') : false };
      }, aex);
      c.ok(r.llamadas.length === 2 && r.llamadas.includes('p1') && r.llamadas.includes('p2'), '1.1 con evidencias (hasImage, sin imagen en memoria) en dos protocolos se arma un AEX por protocolo con el camino del gestor (' + JSON.stringify(r.llamadas) + ')');
      c.ok(r.codigos && r.codigos.length === 2 && r.codigos.every(x => /^AEX-VIVO-/.test(x)) && !r.codigos.includes('AEX-VIEJO'), '1.1 el libro lleva los AEX regenerados y no el guardado (' + JSON.stringify(r.codigos) + ')');
      c.ok(r.hayUrs && r.activoFinal === 'p1', '1.1 el resto del paquete queda y el protocolo activo se restituye (' + r.activoFinal + ')');
      const r2 = await ev(async () => {
        const VS = window.ValidationSuite; let llamadas = 0;
        window.estadoVivoDelProyecto = () => ({ protocols: [{ id: 'p1' }], groups: [{ id: 'g1', protocolId: 'p1' }], tests: [{ id: 't1', groupId: 'g1', evidences: [{ isEmpty: true }] }] });
        window.drpBuildAexFromGestor = async () => { llamadas++; return null; };
        let capt = null; VS.bookBuilder.generate = async (pkg) => { capt = pkg; };
        await window.previewBookInline();
        return { llamadas, codigos: capt.filter(d => d.type === 'AEX').map(d => d.code) };
      });
      c.ok(r2.llamadas === 0 && r2.codigos.length === 1 && r2.codigos[0] === 'AEX-VIEJO', '1.1 sin evidencias con imagen no se regenera y queda el AEX guardado');
    }

    // ============ 1.2 veredicto = dictamenes confirmados ============
    {
      const textoDe = async (opts, tomo) => ev((d, o) => {
        const dd = window.ValidationSuite.bookBuilder.buildDocDefinition([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], o);
        return window.__textos(dd.content).join('\n');
      }, urs, Object.assign({ tomo: 1 }, opts || {}));
      const sinOpts = await textoDe({});
      c.ok(!/SISTEMA VALIDADO|COMPILACI.N EN CURSO/.test(sinOpts), '1.2 el libro no trae "SISTEMA VALIDADO" por defecto');
      c.ok(!/Dictamen no disponible|DICTAMEN POR PROTOCOLO/.test(sinOpts), '1.2 sin dictamenes (Firmas / sin servidor) la seccion no se imprime ni dice "no disponible"');
      const noConsultado = await textoDe({ dictamenes: { consultado: false, protocolos: [] } });
      c.ok(!/Dictamen no disponible|DICTAMEN POR PROTOCOLO/.test(noConsultado) && !/Confirmado por/.test(noConsultado), '1.2 servidor no consultable: no se imprime la seccion, sin tabla ni veredicto');
      const D1 = { rotulo: 'PIQ-001 · Instalacion', estado: 'vigente', etiqueta: 'Cumple', por: 'Administrador de prueba', cuando: EPOCH_A };
      const D2 = { rotulo: 'POQ-001 · Operacion', estado: 'sin', etiqueta: '', por: '', cuando: 0 };
      const D2ok = { rotulo: 'POQ-001 · Operacion', estado: 'vigente', etiqueta: 'Cumple con observaciones', por: 'Administrador de prueba', cuando: EPOCH_B };
      const parcial = await textoDe({ dictamenes: { consultado: true, protocolos: [D1, D2] } });
      c.ok(/Dictamen pendiente de confirmaci.n/.test(parcial) && /PIQ-001/.test(parcial) && /Dictamen por protocolo/i.test(parcial) && !/SISTEMA VALIDADO/.test(parcial), '1.2 si falta un protocolo: "Dictamen pendiente de confirmacion" y la tabla con los que hay');
      const completo = await textoDe({ dictamenes: { consultado: true, protocolos: [D1, D2ok] } });
      c.ok(/Dictamen por protocolo/i.test(completo) && /PIQ-001/.test(completo) && /POQ-001/.test(completo) && /Cumple con observaciones/.test(completo) && /Administrador de prueba/.test(completo) && !/pendiente de confirmaci.n/i.test(completo), '1.2 todos confirmados: tabla con protocolo, dictamen y quien lo confirmo');
      c.ok(!/SISTEMA VALIDADO/.test(completo), '1.2 todos confirmados: no se inventa una frase global');
      // el armado en la pantalla (book-preview) a partir del servidor
      const arma = await ev(async () => {
        const VS = window.ValidationSuite;
        VS.projects = { getActiveId: () => 'PRJ-1' };
        window.estadoVivoDelProyecto = () => ({ protocols: [{ id: 'p1' }], groups: [], tests: [] , packageDocs: [] });
        window._pdfInfoProtocolos = (ses, tests, confs) => [{ id: 'p1', rotulo: 'PIQ-001', estado: confs && confs.p1 ? 'vigente' : 'sin', confirmacion: confs && confs.p1 ? confs.p1 : null }];
        const capturar = async () => { let o = null; VS.bookBuilder.generate = async (pkg, opts) => { o = opts; }; window.packageDocs = [{ type: 'URS', data: { type: 'URS', package: {}, document: { code: 'URS-X', version: '1.0' }, secciones: [] } }]; await window.previewBookInline(); return o; };
        window.VS = { Storage: { fetchDictamenes: async () => ({ p1: { valor: 'CUMPLE', porNombre: 'Administrador de prueba', cuando: 1790000000, base: 'x' } }) } };
        const ok = await capturar();
        window.VS = { Storage: { fetchDictamenes: async () => null } };
        const caido = await capturar();
        delete window.VS;
        const sin = await capturar();
        return { ok: ok.dictamenes, caido: caido.dictamenes, sin: sin.dictamenes };
      });
      c.ok(arma.ok && arma.ok.consultado === true && arma.ok.protocolos.length === 1 && arma.ok.protocolos[0].estado === 'vigente' && arma.ok.protocolos[0].por === 'Administrador de prueba' && arma.ok.protocolos[0].etiqueta === 'Cumple', '1.2 book-preview lleva al libro los dictamenes confirmados del servidor (' + JSON.stringify(arma.ok) + ')');
      c.ok(arma.caido && arma.caido.consultado === false && arma.sin && arma.sin.consultado === false, '1.2 si el servidor no responde o no hay almacenamiento: consultado=false (nunca un veredicto)');
      const fuente = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'ui', 'book-preview.js'), 'utf8');
      c.ok(!/SISTEMA VALIDADO|COMPILACI.N EN CURSO|totalDocs\s*>=\s*10/.test(fuente), '1.2 book-preview.js ya no decide un veredicto por cantidad de documentos');
    }

    // ============ 1.3 registro de firmas y contador ============
    {
      const conSellados = (tipoData) => { const x = clonar(urs); x._sealedSigners = [sellado({ signed_at: EPOCH_A }), sellado({ display_name: 'Usuario de prueba B', username: 'prueba_b', role_label: 'Revisor', phase: 'review', signed_at: EPOCH_REV, audit_hash: undefined, json_hash: 'FEDCBA9876543210'.repeat(4) })]; return x; };
      const conHoriz = () => { const x = clonar(ra); x.secciones = (x.secciones || []).filter(s => s.tipo !== 'tabla-firmas-final').concat([{ tipo: 'firmas-horizontales', tipoDocumento: 'RA', sellado: true, fechaSellado: '22/09/2026', pdfHash: 'A1'.repeat(32), jsonHash: 'B2'.repeat(32), firmasRevision: [{ rol: 'Revisor', nombre: 'Usuario de prueba C', fecha: '21/09/2026' }], firmasAprobacion: [{ rol: 'Aprobador', nombre: 'Usuario de prueba D', fecha: '22/09/2026' }] }]); return x; };
      const r = await ev((a, b, v) => {
        const VS = window.ValidationSuite;
        const docs = [{ type: 'URS', data: a }, { type: 'RA', data: b }, { type: 'VP', data: v }];
        const dd = VS.bookBuilder.buildDocDefinition(docs, { tomo: 1 });
        const txt = window.__textos(dd.content);
        const i = txt.findIndex(t => /REGISTRO MAESTRO DE FIRMAS/.test(t));
        const j = txt.findIndex((t, k) => k > i && /SECCI.N 01/.test(t));
        return { reg: txt.slice(i, j < 0 ? undefined : j).join('\n'), stats: VS.bookBuilder.stats(docs) };
      }, conSellados(), conHoriz(), sinNada(vp));
      c.ok(/Usuario de prueba A/.test(r.reg) && /Usuario de prueba B/.test(r.reg), '1.3 el registro lista los firmantes sellados (_sealedSigners)');
      c.ok(/Usuario de prueba C/.test(r.reg) && /Usuario de prueba D/.test(r.reg), '1.3 el registro lista los firmantes de firmas-horizontales (revision y aprobacion)');
      c.ok(/Sin firmas registradas/.test(r.reg), '1.3 el documento sin firmas selladas figura como "Sin firmas registradas"');
      c.ok(r.stats.totalFirmas === 4, '1.3 el contador de firmas cuenta las vigentes (' + r.stats.totalFirmas + ' de 4)');
      c.ok(/ABCDEF0123|A1A1A1A1A1/.test(r.reg), '1.3 el registro muestra el comienzo de la huella de lo sellado');
    }

    // ============ 1.4 indice maestro ============
    {
      const docA = Object.assign(clonar(urs), { _sealedSigners: [sellado({ signed_at: EPOCH_A }), sellado({ signed_at: EPOCH_B, display_name: 'Usuario de prueba B' }), sellado({ phase: 'review', signed_at: EPOCH_REV, display_name: 'Usuario de prueba R' })] });
      const docSin = sinNada(vp); docSin.document.version = '3.4';
      const r = await ev((a, b, e, ep) => {
        const VS = window.ValidationSuite;
        const fmt = (s) => new Date(s * 1000).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
        const dd = VS.bookBuilder.buildDocDefinition([{ type: 'URS', data: a, loadedAt: '2020-01-02T03:04:05Z' }, { type: 'VP', data: b, loadedAt: '2020-01-02T03:04:05Z' }], { tomo: 1 });
        const t = window.__tablaIndice(dd.content);
        const filas = t.table.body.slice(1).map(f => f.map(c => (typeof c.text === 'string' ? c.text : window.__textos(c).join(''))));
        return { filas, esperada: fmt(e), fechaCarga: new Date('2020-01-02T03:04:05Z').toLocaleDateString('es-AR'), epRev: fmt(ep) };
      }, docA, docSin, EPOCH_B, EPOCH_REV);
      const fUrs = r.filas.find(f => /URS/.test(f[1])), fVp = r.filas.find(f => /^VP/.test(f[1]));
      c.ok(fVp && !fVp.some(x => x === r.fechaCarga) && fVp[5] === '—', '1.4 Creacion: sin fecha de emision ni de control de cambios va un guion, nunca "No informada" ni la fecha de carga en el navegador (' + (fVp && fVp[5]) + ')');
      c.ok(fVp && /Sin aprobar/.test(fVp[6]), '1.4 Aprobacion: sin firmas selladas dice "Sin aprobar" (' + (fVp && fVp[6]) + ')');
      c.ok(fUrs && fUrs[6] === r.esperada && fUrs[6] !== r.epRev, '1.4 Aprobacion: la fecha MAS RECIENTE de las firmas selladas de aprobacion (' + (fUrs && fUrs[6]) + ' / esperada ' + r.esperada + ')');

      // enlaces: cada destino existe como id en ese PDF (libro completo, Tomo I solo y Tomo II solo)
      const casosEnlace = [['completo', undefined], ['Tomo I', 1], ['Tomo II', 2]];
      for (const [nombre, tomo] of casosEnlace) {
        const e = await ev((tm, u, v, ax) => {
          const VS = window.ValidationSuite;
          const dd = VS.bookBuilder.buildDocDefinition([{ type: 'URS', data: u }, { type: 'VP', data: v }, { type: 'AEX', data: ax }], tm ? { tomo: tm } : {});
          const ids = window.__ids(dd.content);
          const idx = window.__tablaIndice(dd.content);
          const enIdx = window.__destinos(idx);
          const filas = idx.table.body.length - 1;
          const todos = window.__destinos(dd.content).filter(x => /^book-/.test(x));
          return { filas, enIdx, faltan: todos.filter(x => !ids.has(x)), faltanIdx: enIdx.filter(x => !ids.has(x)) };
        }, tomo, docA, docSin, aex);
        c.ok(e.faltan.length === 0, `1.4 (${nombre}) ningun enlace del libro apunta a un ancla inexistente` + (e.faltan.length ? ': ' + e.faltan.join(', ') : ''));
        c.ok(e.enIdx.length === e.filas, `1.4 (${nombre}) cada fila del indice enlaza a un ancla de este PDF (${e.enIdx.length} enlaces / ${e.filas} filas)`);
      }
    }

    // ============ 1.5 version del paquete y periodo ============
    {
      const r = await ev((d) => {
        const VS = window.ValidationSuite;
        const mk = (pkgExtra, opts) => {
          const x = JSON.parse(JSON.stringify(d)); x.package.systemVersion = '2.3'; Object.assign(x.package, pkgExtra || {});
          const dd = VS.bookBuilder.buildDocDefinition([{ type: x.type, data: x }], Object.assign({ tomo: 1 }, opts || {}));
          const fin = dd.content.findIndex(n => n && n.pageBreak === 'after');
          return window.__textos(dd.content.slice(0, fin + 1)).join('\n');
        };
        return { sin: mk(), conPaquete: mk({ packageVersion: '7.1' }), conOpts: mk({}, { coverVersion: '9.9' }), periodo: mk({}, { periodoCiclo: 'Marzo a Mayo 2026' }) };
      }, urs);
      c.ok(!/\b1\.0\b/.test(r.sin), '1.5 la portada no inventa una version "1.0" del paquete');
      c.ok(!/No informad|Versi.n del paquete/.test(r.sin), '1.5 sin dato, la version del paquete no se imprime (ni rotulo ni "No informada")');
      c.ok(/7\.1/.test(r.conPaquete) && /9\.9/.test(r.conOpts), '1.5 con dato del paquete o de la portada, lo muestra');
      c.ok(!/Per.odo del ciclo/i.test(r.sin) && /Per.odo del ciclo/i.test(r.periodo) && /Marzo a Mayo 2026/.test(r.periodo), '1.5 sin periodo no se imprime el rotulo; con periodo si');
    }

    // ============ 1.6 titulos sin cortar ============
    {
      const titulo = 'Especificacion de requerimientos de usuario del sistema de gestion de calidad de laboratorio ZZFINALDELTITULO';
      const r = await ev((d, tit, ax) => {
        const VS = window.ValidationSuite;
        const x = JSON.parse(JSON.stringify(d)); x.document.titleEs = tit;
        const y = JSON.parse(JSON.stringify(ax)); y.document.titleEs = tit;
        const dd = VS.bookBuilder.buildDocDefinition([{ type: 'URS', data: x }, { type: 'AEX', data: y }], {});
        const txt = window.__textos(dd.content);
        return { n: txt.filter(t => t.indexOf('ZZFINALDELTITULO') >= 0).length, enToc: txt.filter(t => /^URS .*ZZFINALDELTITULO/.test(t) || /^AEX .*ZZFINALDELTITULO/.test(t)).length };
      }, urs, titulo, aex);
      c.ok(r.enToc === 2, '1.6 el titulo completo figura en la tabla de contenidos (documento y anexo), sin cortar a 50/55 caracteres (' + r.enToc + ')');
      c.ok(r.n >= 4, '1.6 el titulo completo figura tambien en el indice maestro y en la hoja del anexo (' + r.n + ')');
    }

    // ============ 1.7 prefacio segun el contenido ============
    {
      const r = await ev((u, v, ax) => {
        const VS = window.ValidationSuite;
        const docs = () => [{ type: 'URS', data: JSON.parse(JSON.stringify(u)) }, { type: 'VP', data: JSON.parse(JSON.stringify(v)) }, { type: 'AEX', data: JSON.parse(JSON.stringify(ax)) }];
        const pref = (o) => { const dd = VS.bookBuilder.buildDocDefinition(docs(), o); const txt = window.__textos(dd.content); const i = txt.findIndex(t => /^PREFACIO$/.test(t)); const j = txt.findIndex((t, k) => k > i && /GLOSARIO/.test(t)); return txt.slice(i, j).join('\n'); };
        return { completo: pref({}), t1: pref({ tomo: 1 }), t2: pref({ tomo: 2 }) };
      }, urs, vp, aex);
      c.ok(r.t1 !== r.t2 && r.t1 !== r.completo && r.t2 !== r.completo, '1.7 el prefacio es distinto en el libro completo, el Tomo I y el Tomo II');
      c.ok(/Tomo II/.test(r.t2) && !/HLRA|cascada/i.test(r.t2), '1.7 el prefacio del Tomo II habla de los anexos y no de la cascada del ciclo');
      c.ok(/Tomo I\b/.test(r.t1) && !/Tomo II.*incluy/i.test(r.t1), '1.7 el prefacio del Tomo I habla del ciclo');
      c.ok(/Tomo I y/.test(r.completo) || /Tomo I.*Tomo II/s.test(r.completo), '1.7 el prefacio del libro completo cubre ambos tomos');
    }

    // ============ 1.8 fecha local en el nombre del archivo ============
    {
      const cdp = await P.context().newCDPSession(P);
      await cdp.send('Emulation.setTimezoneOverride', { timezoneId: 'America/Argentina/Buenos_Aires' });
      const nombre = await ev(async (d) => {
        const VS = window.ValidationSuite;
        const R = Date; const AHORA = R.UTC(2026, 11, 5, 1, 30);   // 01:30 UTC = 22:30 del 4/12 en Argentina
        window.Date = class extends R { constructor(...a) { if (a.length === 0) super(AHORA); else super(...a); } static now() { return AHORA; } };
        const createOrig = pdfMake.createPdf;
        pdfMake.createPdf = () => ({ getBuffer: (cb) => cb(), getBlob: (cb) => cb(new Blob(['x'])), open() {}, download() {} });
        VS.bookBuilder.generate = window.__generateOrig;
        delete VS.aexCustodia;   // la Suite de Firmas no carga aex-custodia
        let nom = null;
        VS.bookPreview = { openWithDocDef() {}, attachBlob: (blob, fileName) => { nom = fileName; } };
        try { await VS.bookBuilder.generate([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], { openInline: true, tomo: 1 }); }
        finally { window.Date = R; pdfMake.createPdf = createOrig; }
        return nom;
      }, urs);
      c.ok(/_2026-12-04\.pdf$/.test(nombre || ''), '1.8 el nombre del archivo lleva la fecha LOCAL (no la de hora universal) aun sin aex-custodia (' + nombre + ')');
      await cdp.send('Emulation.setTimezoneOverride', { timezoneId: 'UTC' }).catch(() => {});
    }

    // ============ 1.9 EVRA, EVPROT, EVIR ============
    {
      const r = await ev((u, v) => {
        const VS = window.ValidationSuite, BB = VS.bookBuilder;
        const mk = (t) => ({ type: t, data: { type: t, package: u.package, document: { code: t + '-X', version: '1.0', titleEs: 'Titulo ' + t }, secciones: [] } });
        const ord = BB.sortPackageDocs([mk('EVIR'), mk('VSR'), mk('EVRA'), mk('URS'), mk('EVPROT'), mk('AEX')]);
        return { tomo1: ord.tomo1.map(d => d.type), orden: ['EVRA', 'EVPROT', 'EVIR'].map(t => BB.PHASE_ORDER.indexOf(t)), etiquetas: ['EVRA', 'EVPROT', 'EVIR'].map(t => BB.PHASE_LABELS[t]) };
      }, urs, vp);
      c.ok(r.orden.every(i => i >= 0) && r.orden[0] < r.orden[1] && r.orden[1] < r.orden[2], '1.9 EVRA, EVPROT y EVIR estan en el orden del libro, en ese orden (' + r.orden.join(',') + ')');
      c.ok(r.tomo1.join(',') === 'URS,EVRA,EVPROT,EVIR,VSR', '1.9 el libro los ubica antes del reporte maestro, no al final como "otros" (' + r.tomo1.join(',') + ')');
      c.ok(r.etiquetas.every(x => typeof x === 'string' && x.length > 8), '1.9 cada uno tiene etiqueta propia (' + r.etiquetas.join(' | ') + ')');
    }

    c.ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally { if (m) await m.cerrar().catch(() => {}); }
  process.exit(c.fin());
})();
