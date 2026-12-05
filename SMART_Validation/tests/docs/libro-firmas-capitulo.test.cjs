// Libro de Validacion, PARTE 4b: el Libro de firmas es el primer capitulo del libro completo y del Tomo I tambien en el gestor, con las
// firmas que informa la Suite de Firmas (mismo canal que ya usa el gestor: /api/projects/{id}/people-book). Fechas en hora de Argentina.
//   4.1 book-preview consulta a Firmas y antepone el capitulo (libro completo y Tomo I; no el Tomo II);
//   4.2 el capitulo muestra, por documento, revision y aprobacion con firmante, rol, fecha y hora (hora de Argentina), huella;
//   4.3 su pagina 2 es real: sin «v1.0» fijo, sin matriz vacia;
//   4.4 el registro maestro y el indice usan esa misma informacion;
//   4.5 Firmas no disponible (sin sesion, sin permiso, caido, no configurado, error): el libro sale y dice «Firmas no disponibles: motivo»;
//       nunca firmas inventadas ni «Sin firmas registradas»;
//   4.6 el Libro 1 de la Suite de Firmas (capitulo ya armado alli, sin firmasInformadas) sigue igual: registro «Etapas NCR».
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('libro-firmas-capitulo');

const E_REV = Date.UTC(2026, 8, 22, 20, 30) / 1000;    // 22/09/2026 20:30 UTC = 17:30 en Argentina
const E_APR = Date.UTC(2026, 8, 23, 1, 15) / 1000;     // 23/09/2026 01:15 UTC = 22/09/2026 22:15 en Argentina
const H1 = 'A1B2C3D4E5F60718'.repeat(4), H2 = 'F0E1D2C3B4A59687'.repeat(4);
const ZONA = 'hora de Argentina, UTC\u22123';
const firma = (extra) => Object.assign({ doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: E_APR, role_label: 'Aprobador', display_name: 'Usuario de prueba A', signature_name: 'Usuario de prueba A', username: 'prueba_a', sign_order: 1, audit_hash: H1, json_hash: H2 }, extra);

(async () => {
  let m = null;
  try {
    m = await M.abrir();
    const P = m.page;
    const ev = (fn, ...args) => P.evaluate(({ f, a }) => (0, eval)('(' + f + ')')(...a), { f: fn.toString(), a: args });
    for (const f of ['core/book-builder.js', 'templates/libro-firmas.js', 'ui/book-preview.js'])
      await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', f) });
    await P.addScriptTag({ content: "const PDF_DICTAMENES = { CUMPLE: 'Cumple' };" });
    await ev(() => {
      const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40;
      cv.getContext('2d').fillRect(0, 0, 40, 40);
      window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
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
      window.__pkg = () => { const mk = (t, code) => ({ type: t, data: { type: t, package: { code: 'PRJ-X', systemName: 'Sistema de prueba', client: 'Cliente de prueba' }, document: { code: code, version: '1.0', titleEs: 'Titulo ' + t }, controlCambios: [], matrizAprobaciones: [], secciones: [] } }); return [mk('URS', 'URS-X'), mk('VP', 'VP-X'), mk('AEX', 'AEX-X')]; };
      window.ValidationSuite.auth = { getActiveSession: () => ({ displayName: 'Compilador de prueba' }) };
      window.ValidationSuite.projects = { getActiveId: () => 'PRJ-1' };
    });

    const entries = [
      firma({ phase: 'review', role_label: 'Revisor', display_name: 'Revisora de prueba', signature_name: 'Revisora P.', username: 'rev', signed_at: E_REV, sign_order: null, audit_hash: H2 }),
      firma(),
      firma({ doc_type: 'VP', display_name: 'Usuario de prueba B', username: 'prueba_b', signed_at: E_REV, audit_hash: H2 })
    ];
    // captura lo que book-preview le pasa al motor del libro; fetch simulado de /people-book
    const armar = (respuesta, tomo) => ev(async (resp, tomo) => {
      const VS = window.ValidationSuite;
      const orig = window.fetch;
      window.__llamadas = [];
      window.fetch = async (url, opt) => {
        window.__llamadas.push(String(url));
        if (/people-book/.test(url)) {
          if (resp.lanza) throw new Error('red caida');
          return { ok: resp.status === 200, status: resp.status, json: async () => resp.body };
        }
        return { ok: false, status: 404, json: async () => ({}) };
      };
      let capt = null;
      const gen = VS.bookBuilder.generate;
      VS.bookBuilder.generate = async (pkg, opts) => { capt = { pkg, opts }; };
      window.packageDocs = window.__pkg();
      try {
        if (tomo === 1) await window.previewBookTomoI(); else if (tomo === 2) await window.previewBookTomoII(); else await window.previewBookInline();
      } finally { VS.bookBuilder.generate = gen; window.fetch = orig; }
      return { llamadas: window.__llamadas, tipos: capt ? capt.pkg.map(d => d.type) : null, info: capt ? capt.opts.firmasInformadas : null, capitulo: capt ? (capt.pkg.find(d => d.type === 'LIBRO_FIRMAS') || {}).data : null, pkg: capt ? capt.pkg : null, opts: capt ? capt.opts : null };
    }, respuesta, tomo);
    const ok = { status: 200, body: { ok: true, disponible: true, entries } };

    // ============ 4.1 consulta y orden ============
    const completo = await armar(ok);
    c.ok(completo.llamadas.some(u => /\/api\/projects\/PRJ-1\/people-book$/.test(u)), '4.1 consulta a Firmas por el canal que ya usa el gestor (people-book del proyecto activo): ' + completo.llamadas.filter(u => /people-book/.test(u)).join(','));
    c.ok(completo.llamadas.every(u => !/^https?:\/\//.test(u)), '4.1 el navegador no llama a Firmas directo (todo por el servidor del gestor)');
    const orden = completo.tipos || [];
    c.ok(orden[0] === 'LIBRO_FIRMAS' && orden.filter(t => t === 'LIBRO_FIRMAS').length === 1, '4.1 libro completo: el Libro de firmas va primero (' + orden.join(',') + ')');
    c.ok(completo.info && completo.info.consultado === true && completo.info.entries.length === 3, '4.1 el libro recibe las firmas informadas (consultado, 3 entradas)');
    const t1 = await armar(ok, 1);
    c.ok((t1.tipos || [])[0] === 'LIBRO_FIRMAS', '4.1 Tomo I: tambien lleva el Libro de firmas primero');
    const t2 = await armar(ok, 2);
    c.ok(t2.tipos && !t2.tipos.includes('LIBRO_FIRMAS') && !t2.info && !t2.llamadas.some(u => /people-book/.test(u)), '4.1 Tomo II solo: sin capitulo de firmas ni consulta');

    // ============ 4.2 contenido del capitulo ============
    const textos = await ev((pkg, opts) => {
      const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(pkg, Object.assign({}, opts, { tomo: 1 }));
      const txt = window.__textos(dd.content);
      const i = txt.findIndex(t => /REGISTRO MAESTRO DE FIRMAS/.test(t));
      const j = txt.findIndex((t, k) => k > i && /SECCI.N 01/.test(t));
      const capIni = txt.findIndex(t => /Firmas \u2014 URS|Firmas — URS/.test(t));
      return { todo: txt.join('\n'), reg: txt.slice(i, j < 0 ? undefined : j).join('\n'), cap: txt.slice(capIni, capIni + 60).join('\n'), titulos: txt.filter(t => /^(REGISTRO|\u00cdNDICE)/.test(t)) };
    }, t1.pkg, t1.opts);
    const todo = textos.todo, cap = todo;
    c.ok(cap.includes('22/09/2026 17:30 (' + ZONA + ')'), '4.2 firma de revision de las 20:30 UTC sale 17:30 con la zona escrita');
    c.ok(cap.includes('22/09/2026 22:15 (' + ZONA + ')') && !/23\/09\/2026 01:15/.test(todo), '4.2 firma de la 01:15 UTC del 23 sale 22:15 del 22 (dia de Argentina)');
    c.ok(/Revisora de prueba/.test(cap) && /Usuario de prueba A/.test(cap) && /Firmas de revisi.n/.test(cap) && /Firmas de aprobaci.n/.test(cap), '4.2 firmantes en su fase (revision y aprobacion)');
    c.ok(/Revisor/.test(cap) && /Aprobador/.test(cap), '4.2 con su rol');
    const plano = todo.replace(/\n/g, ''); c.ok(plano.includes(H1) && plano.includes(H2), '4.2 con la huella completa (no truncada; en la tarjeta va partida en dos renglones)');
    c.ok(!/Sin v.nculo de conformidad|Conformidad vinculada/.test(todo), '4.2 no afirma nada sobre la conformidad (ese dato no viene por este canal)');
    c.ok(/Firmas no inform. firmas de revisi.n de este documento/.test(todo), '4.2 un documento sin revision informada lo dice como «no informadas», no como inexistentes');
    c.ok(/Hash del PDF sellado \(SHA-256\):\nNo informado/.test(todo), '4.2 el hash del PDF que no se informa dice «No informado», no una raya');

    // ============ 4.3 pagina 2 real ============
    const p2 = await ev((cap, opts) => {
      const VS = window.ValidationSuite;
      const txt = window.__textos(VS.armarContenidoDocumento(cap, 'LIBRO_FIRMAS'));
      return { txt: txt.join('\n'), version: cap.document.version, cc: cap.controlCambios, mz: cap.matrizAprobaciones };
    }, t1.capitulo, t1.opts);
    c.ok(p2.version !== 'v1.0' && p2.version === 'No informada', '4.3 la version del capitulo no es «v1.0» fijo (' + p2.version + ')');
    c.ok(p2.cc.length === 1 && /^\d{2}\/\d{2}\/\d{4}$/.test(p2.cc[0].fecha) && /Compilador de prueba/.test(p2.cc[0].autor), '4.3 control de cambios con la generacion real');
    c.ok(p2.mz.length === 1 && p2.mz[0].nombre === 'Compilador de prueba' && !/Sin matriz de aprobaciones registrada/.test(p2.txt), '4.3 la matriz no esta vacia: quien compilo el libro (' + JSON.stringify(p2.mz) + ')');
    c.ok(p2.txt.includes('Compilador de prueba'), '4.3 la pagina 2 muestra a quien compilo');

    // ============ 4.4 registro maestro e indice ============
    c.ok(textos.titulos.some(t => /REGISTRO MAESTRO DE FIRMAS/.test(t)) && !textos.titulos.some(t => /ETAPAS NCR/.test(t)), '4.4 el registro es el MAESTRO (no «Etapas NCR») cuando el capitulo viene del gestor');
    c.ok(/Usuario de prueba A/.test(textos.reg) && /Revisora de prueba/.test(textos.reg) && /Usuario de prueba B/.test(textos.reg), '4.4 el registro maestro lista las firmas informadas por Firmas (URS y VP)');
    c.ok(/Revisi.n/.test(textos.reg) && /Aprobaci.n/.test(textos.reg) && textos.reg.includes('22/09/2026 17:30') && textos.reg.includes('22/09/2026 22:15'), '4.4 con fase y fecha y hora de Argentina');
    c.ok(textos.reg.includes(ZONA), '4.4 el registro dice la zona horaria');
    const indice = await ev((pkg, opts) => {
      const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(pkg, Object.assign({}, opts, { tomo: 1 }));
      let t = null; const rec = (n) => { if (t || n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; } if (n.table && n.table.body && (n.table.body[0] || []).some(x => x && typeof x.text === 'string' && /^Creaci/.test(x.text))) { t = n; return; } ['stack', 'columns'].forEach(k => n[k] && rec(n[k])); };
      rec(dd.content);
      return t.table.body.slice(1).map(f => f.map(x => window.__textos(x).join('')));
    }, t1.pkg, t1.opts);
    const filaUrs = indice.find(f => f[1] === 'URS'), filaVp = indice.find(f => f[1] === 'VP');
    c.ok(filaUrs && filaUrs[6] === '22/09/2026', '4.4 el indice marca como aprobado el URS con la fecha de Argentina de la ultima aprobacion (' + JSON.stringify(filaUrs) + ')');
    c.ok(filaVp && filaVp[6] === '22/09/2026', '4.4 y el VP (' + JSON.stringify(filaVp) + ')');

    // independiente de la zona del navegador
    const cdp = await P.context().newCDPSession(P);
    await cdp.send('Emulation.setTimezoneOverride', { timezoneId: 'Pacific/Auckland' });
    const otra = await ev((pkg, opts) => {
      const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(pkg, Object.assign({}, opts, { tomo: 1 }));
      return window.__textos(dd.content).join('\n');
    }, t1.pkg, t1.opts);
    await cdp.send('Emulation.setTimezoneOverride', { timezoneId: 'UTC' }).catch(() => {});
    c.ok(otra.includes('22/09/2026 17:30') && otra.includes('22/09/2026 22:15'), '4.4 la hora no depende de la zona del navegador');

    // ============ 4.5 Firmas no disponible ============
    const casos = [
      ['sin sesion', { status: 401, body: {} }, /sin sesi.n/],
      ['sin permiso', { status: 404, body: { ok: false } }, /sin permiso/],
      ['Firmas caido', { status: 200, body: { ok: true, disponible: false, entries: [] } }, /no responde o no est. configurada/],
      ['error del servidor', { status: 500, body: {} }, /no pudo consultar/],
      ['red caida', { lanza: true }, /no se pudo consultar/],
      ['respuesta sin forma', { status: 200, body: { nada: 1 } }, /no v.lida/]
    ];
    for (const [nombre, resp, motivo] of casos) {
      const r = await armar(resp);
      c.ok(r.info && r.info.consultado === false && motivo.test(r.info.motivo) && r.info.entries.length === 0, '4.5 ' + nombre + ': consultado=false con motivo (' + (r.info && r.info.motivo) + ')');
      c.ok((r.tipos || [])[0] === 'LIBRO_FIRMAS', '4.5 ' + nombre + ': el libro sale igual, con el capitulo primero');
      const t = await ev((pkg, opts) => {
        const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(pkg, Object.assign({}, opts, { tomo: 1 }));
        const txt = window.__textos(dd.content);
        const i = txt.findIndex(x => /REGISTRO MAESTRO DE FIRMAS/.test(x));
        const j = txt.findIndex((x, k) => k > i && /SECCI.N 01/.test(x));
        return { todo: txt.join('\n'), reg: txt.slice(i, j < 0 ? undefined : j).join('\n') };
      }, r.pkg, r.opts);
      c.ok(/Firmas no disponibles: /.test(t.todo) && motivo.test(t.todo), '4.5 ' + nombre + ': el libro dice «Firmas no disponibles: <motivo>»');
      c.ok(/Firmas no disponibles/.test(t.reg) && !/Sin firmas registradas|Sin firmas selladas/.test(t.todo), '4.5 ' + nombre + ': el registro tampoco presenta «sin firmas» (' + (/Sin firmas[^\n]*/.exec(t.todo) || [''])[0] + ')');
      c.ok(!/Usuario de prueba|Revisora de prueba/.test(t.todo), '4.5 ' + nombre + ': ninguna firma inventada');
    }
    // proyecto sin documentos aprobados: disponible, pero Firmas no informa nada: se dice asi
    const vacio = await armar({ status: 200, body: { ok: true, disponible: true, entries: [] } });
    const tv = await ev((pkg, opts) => window.__textos(window.ValidationSuite.bookBuilder.buildDocDefinition(pkg, Object.assign({}, opts, { tomo: 1 })).content).join('\n'), vacio.pkg, vacio.opts);
    c.ok(vacio.info.consultado === true && /Firmas no informa documentos aprobados/.test(tv) && !/Firmas no disponibles/.test(tv), '4.5 proyecto sin aprobados: «Firmas no informa documentos aprobados», no «no disponible»');

    // ============ 4.6 el Libro 1 de la Suite de Firmas no cambia ============
    const libro1 = await ev(() => {
      const VS = window.ValidationSuite;
      const mk = (t) => ({ type: t, data: { type: t, package: { code: 'PRJ-X' }, document: { code: t + '-X', version: '1.0' }, secciones: [] } });
      const lf = VS.libroFirmas.wrapSignatureBookAsDoc({ firmantes: [], documentos: [] }, { projectId: 'PRJ-X' }, true);
      const dd = VS.bookBuilder.buildDocDefinition([{ type: 'LIBRO_FIRMAS', data: lf }, mk('URS')], { tomo: 1 });
      return window.__textos(dd.content).join('\n');
    });
    c.ok(/REGISTRO DE FIRMAS . ETAPAS NCR/.test(libro1) && !/REGISTRO MAESTRO DE FIRMAS/.test(libro1), '4.6 sin firmasInformadas (capitulo de Firmas) el registro sigue siendo «Etapas NCR»');

    c.ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally { if (m) await m.cerrar().catch(() => {}); }
  process.exit(c.fin());
})();
