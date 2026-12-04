// Informe de evidencias (js/pdf-exportacion.js): regresion de portadas, resumenes, textos completos, afirmaciones de
// integridad, errores/auditoria y aviso de imagenes faltantes. Sin servidor ni puertos: Chromium headless con los
// scripts reales, datos ficticios y capturas sinteticas apaisadas y verticales.
const fs = require('fs');
const os = require('os');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const c = B.contadores('informe-evidencias');

const ALTO_PAG = 595, MARGEN_INF = 50, LIMITE_Y = ALTO_PAG - MARGEN_INF; // A4 apaisado: el pie vive debajo de 535 pt
const norm = (s) => String(s).replace(/\s+/g, ' ');
const TXT_FALSOS = ['Hash verificado', 'integridad verificada', 'garantiza la integridad', 'Hash SHA-256', 'Emara SRL'];

// Paginas esperadas con los datos ficticios de este archivo (se miden; si cambia el diseno hay que actualizarlas a conciencia)
// (informe de pruebas ejecutadas: dictamen, un bloque por caso y una hoja por captura; ya no hay indice, resumen ni tabla resumen en el informe de prueba)
const PAGINAS = { evidencia: 2, prueba: 9, carpeta: 18, proyecto: 37 };

function rectsAbsolutos(node, acc = []) {
  if (Array.isArray(node)) { node.forEach((n) => rectsAbsolutos(n, acc)); return acc; }
  if (node && typeof node === 'object') {
    if (node.absolutePosition && Array.isArray(node.canvas)) {
      for (const f of node.canvas) {
        if (f.type === 'rect') acc.push({ y: node.absolutePosition.y + f.y, h: f.h, lw: f.lineWidth || 0 });
      }
    }
    Object.values(node).forEach((v) => { if (v && typeof v === 'object') rectsAbsolutos(v, acc); });
  }
  return acc;
}
function cadenas(node, acc = []) {
  if (typeof node === 'string') acc.push(node);
  else if (Array.isArray(node)) node.forEach((n) => cadenas(n, acc));
  else if (node && typeof node === 'object') Object.values(node).forEach((v) => cadenas(v, acc));
  return acc;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_informe_'));
  const conPoppler = !!E.bin('pdftotext');
  if (!conPoppler) c.info('AVISO: no hay pdftotext (poppler) en el PATH; se omiten las comprobaciones por texto de pagina');
  let h;
  try {
    h = await E.abrir({ docs: true });
    await E.sembrar(h.page, 'x', 0, { docs: true });
    const R = {};
    const guardar = (k, r) => { const f = path.join(tmp, k + '.pdf'); fs.writeFileSync(f, Buffer.from(r.b64, 'base64')); r.file = f; R[k] = r; };

    // ---- (a) sin error y cantidad de paginas ----
    for (const m of ['prueba', 'carpeta', 'proyecto']) {
      const r = await E.generar(h.page, m, {});
      c.ok(r.ok === true && !r.sinPdf && !r.alerts.length, `${m}: se genera sin error (ok=${r.ok}, alertas=${JSON.stringify(r.alerts)})`);
      if (!r.sinPdf) guardar(m, r);
    }
    const ev2 = await E.generar(h.page, 'evidencia', { ev: 2 });
    c.ok(ev2.ok === true && !ev2.sinPdf, 'evidencia: se genera sin error');
    if (!ev2.sinPdf) guardar('evidencia', ev2);
    const ev3 = await E.generar(h.page, 'evidencia', { ev: 3 });
    if (!ev3.sinPdf) guardar('evidencia3', ev3);
    const t3 = await E.generar(h.page, 'prueba3', {});
    c.ok(t3.ok === true && !t3.sinPdf, 'prueba con tabla y NO PASA: se genera sin error');

    const P = {};
    if (conPoppler) {
      for (const k of ['evidencia', 'prueba', 'carpeta', 'proyecto']) {
        if (!R[k]) continue;
        P[k] = E.textoPorPagina(R[k].file);
        c.info(`${k}: ${P[k].length} paginas`);
        c.ok(P[k].length === PAGINAS[k], `${k}: ${PAGINAS[k]} paginas (salieron ${P[k].length})`);
      }

      // ---- (b) portadas: nada de otra seccion en la pagina 1, nada tapa el pie ----
      for (const k of ['prueba', 'carpeta']) {
        if (!P[k]) continue;
        c.ok(!/DICTAMEN/.test(P[k][0]), `${k}: la portada no arrastra el titulo del dictamen`);
        c.ok(/DICTAMEN/.test(P[k][1].trim().slice(0, 1000)), `${k}: la pagina 2 empieza con el dictamen`);
        c.ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(P[k][1]) && /DESV.OS Y OBSERVACIONES/.test(P[k][1]), `${k}: el dictamen entero (resultado propuesto, trazabilidad, desvios y observaciones) esta en la pagina 2`);
        const rects = rectsAbsolutos(R[k].docDef || R[k].docDef);
        const peor = Math.max(0, ...rects.map((r) => r.y + r.h + r.lw / 2));
        c.ok(peor <= LIMITE_Y, `${k}: el marco de la portada termina en ${peor} pt (<= ${LIMITE_Y}, no tapa el pie)`);
      }
      if (P.proyecto) {
        const pr = P.proyecto;
        c.ok(/Referencia\s+GAMP 5/.test(pr[0]) && /C.digo del documento\s+OQ-MUESTRA-001/.test(pr[0]), 'proyecto: la portada completa (hasta la fila Referencia) queda en la pagina 1');
        c.ok(!/DICTAMEN/.test(pr[0]) && /DICTAMEN Y TRAZABILIDAD/.test(pr[1].trim().slice(0, 1000)) && /DESV.OS Y OBSERVACIONES/.test(pr[1]), 'proyecto: el dictamen empieza en la pagina 2 sin mezclarse con la portada y entra entero');
        c.ok(/RESUMEN EJECUTIVO/.test(pr[2].trim().slice(0, 1000)), 'proyecto: el resumen ejecutivo empieza en la pagina 3');
        c.ok(/CONFORMIDAD POR SECCI/i.test(pr[2]) && /Registro de lotes/.test(pr[2]), 'proyecto: el resumen entero (hasta la ultima seccion) esta en la pagina 3');
        c.ok(/DETALLEMETODOL/i.test(pr[3].replace(/\s/g, '')), 'proyecto: la pagina 4 es el detalle metodologico (el resumen no se derrama)');
        const pos0 = E.palabrasConPosicion(R.proyecto.file); const pos = pos0 && pos0.filter((w) => w.p === 1 && w.y0 < LIMITE_Y - 20); // la linea de copyright al pie es parte de la portada (fondo)
        if (pos) c.ok(pos.length > 0 && Math.max(...pos.map((w) => w.y1)) <= LIMITE_Y, 'proyecto: ningun texto de la portada pasa de la zona del pie'); else c.info('AVISO: pdftotext sin -bbox; se omite la medida por posicion');
      }

      // ---- (c) textos largos completos ----
      const leer = (f) => {
        const { execFileSync } = require('child_process');
        return norm(execFileSync(E.pdftotextPoppler(), ['-enc', 'UTF-8', f, '-'], { encoding: 'utf8', maxBuffer: 1 << 28 }));
      };
      const T = {};
      for (const k of ['evidencia', 'evidencia3', 'prueba', 'carpeta', 'proyecto']) if (R[k]) T[k] = leer(R[k].file);
      c.ok(T.evidencia && T.evidencia.includes(E.DESC_LARGA_FIN), 'evidencia individual: la descripcion larga aparece completa');
      c.ok(T.evidencia3 && T.evidencia3.includes(E.OPER_LARGA_FIN), 'evidencia individual: la operacion larga aparece completa');
      // El texto aparece en el bloque del caso (fila del paso), en la hoja de la captura y, segun el informe, en el indice y las tablas
      // resumen: si la hoja de la captura o el bloque lo recortan, faltan apariciones.
      const veces = (t, m) => t.split(m).length - 1;
      for (const [k, dMin, oMin] of [['prueba', 2, 2], ['carpeta', 3, 3], ['proyecto', 3, 3]]) {
        c.ok(veces(T[k], E.DESC_LARGA_FIN) >= dMin, `${k}: la descripcion larga aparece completa en la ficha (${veces(T[k], E.DESC_LARGA_FIN)} apariciones, minimo ${dMin})`);
        c.ok(veces(T[k], E.OPER_LARGA_FIN) >= oMin, `${k}: la operacion larga aparece completa en la ficha (${veces(T[k], E.OPER_LARGA_FIN)} apariciones, minimo ${oMin})`);
      }
      // ---- (d) afirmaciones que el PDF no puede sostener ----
      for (const k of ['evidencia', 'prueba', 'carpeta', 'proyecto']) {
        const malos = TXT_FALSOS.filter((t) => T[k] && T[k].includes(t));
        c.ok(!malos.length, `${k}: sin textos de integridad/empresa inventados (${malos.join(', ') || 'ninguno'})`);
      }
      c.ok(/Empresa de Muestra S\.A\./.test(T.proyecto), 'proyecto: la portada muestra la empresa que carga el usuario');
      c.ok(/FINALIZADO/.test(P.proyecto[0]), 'proyecto con todo finalizado: la portada dice FINALIZADO');
    }

    // ---- migas de pan: recorte con "…" y sin cortar a mitad de palabra ----
    {
      const largo = 'Bloqueo de cuenta tras intentos fallidos con un nombre de prueba largo';
      const e = await E.generar(h.page, 'evidencia', { ev: 1, evTest: 'test_2_bbb' });
      const migas = cadenas(e.docDef).filter((s) => / \| /.test(s) && /Paso #/.test(s));
      c.ok(migas.length > 0, 'evidencia: hay migas de pan para revisar');
      const conocidos = ['Sistema de Muestra LIMS-X', 'POQ-MUESTRA-001 - Protocolo de Calificación Operativa', 'Control de acceso', largo];
      let bien = true;
      for (const m of migas) {
        for (const pieza of m.split(' | ').slice(0, 4)) {
          if (conocidos.includes(pieza)) continue;
          const base = pieza.endsWith('…') ? pieza.slice(0, -1) : null;
          const orig = base !== null && conocidos.find((n) => n.startsWith(base));
          if (!orig) { bien = false; c.info('miga mal recortada: "' + pieza + '"'); continue; }
          const sig = orig.charAt(base.length);
          if (sig !== ' ' && sig !== '') { bien = false; c.info('miga cortada a mitad de palabra: "' + pieza + '"'); }
        }
      }
      c.ok(bien, 'migas de pan: recortes con "…" y en limite de palabra');
    }

    // ---- 2 paginas por captura como maximo; las verticales caben en 1 (imagen a un lado, ficha al otro) ----
    if (conPoppler) {
      for (const [paso, tipo, largo] of [[1, 'apaisada', false], [2, 'apaisada con descripcion de 500+ caracteres', true], [3, 'vertical con operacion de 200+ caracteres', true], [4, 'apaisada', false], [5, 'apaisada', false]]) {
        const e = await E.generar(h.page, 'evidencia', { ev: paso });
        const f = path.join(tmp, 'ev' + paso + '.pdf'); fs.writeFileSync(f, Buffer.from(e.b64, 'base64'));
        const n = E.textoPorPagina(f).length;
        if (!largo) c.ok(n <= 2, `captura ${paso} (${tipo}, textos de largo normal): ${n} pagina(s), maximo 2`);
        else if (n > 2) c.info(`AVISO captura ${paso} (${tipo}): ${n} paginas, supera el tope de 2 (no falla: texto muy largo)`);
        else c.info(`captura ${paso} (${tipo}): ${n} pagina(s)`);
        if (paso === 3) c.ok(n === 1, `captura vertical: entra en 1 sola hoja con su ficha (${n})`);
      }
    }

    if (conPoppler) {
      const e = await E.generar(h.page, 'evidencia', { ev: 6, evTest: 'test_3_ccc' });
      const f = path.join(tmp, 'ev6.pdf'); fs.writeFileSync(f, Buffer.from(e.b64, 'base64'));
      const n = E.textoPorPagina(f).length;
      c.ok(n <= 2, `evidencia de tipo tabla: ${n} pagina(s), maximo 2`);
    }

    // ---- estado y empresa reales ----
    {
      await E.sembrar(h.page, 'x', 0, { docs: true, enCurso: true, empresa: '' });
      const r = await E.generar(h.page, 'proyecto', {});
      if (!r.sinPdf && conPoppler) {
        guardar('proyecto-en-curso', r);
        const txt = E.textoPorPagina(r.file)[0];
        c.ok(!/FINALIZADO/.test(txt), 'proyecto con una prueba en curso: la portada no dice FINALIZADO');
        c.ok(!/Emara SRL/.test(txt), 'proyecto sin empresa cargada: no se inventa una');
      }
    }

    // ---- (e) imagen faltante: se avisa cuantas y de que prueba ----
    {
      await E.sembrar(h.page, 'x', 0, { docs: true, faltaImagen: true, nombre2: 'Bloqueo <b>x</b> & "y"' });
      const r = await E.generar(h.page, 'carpeta', {});
      c.ok(r.ok === true && !r.sinPdf, 'carpeta con imagen faltante: el PDF sale igual');
      const aviso = (r.drp || []).map((d) => d.m).join(' || ');
      c.ok(/1 /.test(aviso) && aviso.includes('Bloqueo &lt;b&gt;x&lt;/b&gt; &amp; "y"'.replace(/"/g, '&quot;')), 'aviso de imagen faltante con cantidad y prueba, texto escapado: ' + aviso.slice(0, 160));
      c.ok(!/<b>x<\/b>/.test(aviso), 'el nombre de la prueba no entra como HTML en el aviso');
      const r2 = await E.generar(h.page, 'prueba', {});
      c.ok(!(r2.drp || []).length, 'prueba sin faltantes: no hay aviso');
    }

    // ---- (g) cancelar el modal de proyecto: sin error a los 5 minutos y sin exportaciones duplicadas al reabrir ----
    {
      await E.sembrar(h.page, 'x', 0, { docs: true });
      const r = await h.page.evaluate(async () => {
        window.__noConfirm = true; window.__alerts = []; window.__nDesc = 0; window.__out = null;
        const timers = []; const orig = window.setTimeout;
        window.setTimeout = (fn, ms, ...a) => { if (ms >= 300000) { timers.push(fn); return 0; } return orig(fn, ms, ...a); };
        const p1 = exportProject();                       // el usuario abre el modal y lo cierra sin confirmar
        await new Promise((x) => orig(x, 200));
        timers.forEach((f) => f());                       // pasan los 5 minutos
        const r1 = await p1;
        const alertasTimeout = window.__alerts.slice();
        window.__alerts = [];
        const p2 = exportProject();                       // reabre y cancela de nuevo
        await new Promise((x) => orig(x, 200));
        window.__noConfirm = false;
        const p3 = exportProject();                       // reabre y confirma
        const [r2, r3] = await Promise.all([p2, p3]);
        await new Promise((x) => orig(x, 3000));
        window.setTimeout = orig;
        return { r1, alertasTimeout, r2, r3, descargas: window.__nDesc };
      });
      c.ok(r.alertasTimeout.length === 0 && r.r1 == null, 'modal de proyecto cancelado: a los 5 minutos no aparece ningun error (' + JSON.stringify(r.alertasTimeout) + ')');
      c.ok(r.descargas === 1 && r.r3 === true && r.r2 == null, 'modal reabierto tras cancelar: una sola exportacion, no se acumulan escuchas (descargas=' + r.descargas + ')');
    }

    // ---- (f) errores y auditoria ----
    {
      await E.sembrar(h.page, 'x', 0, { docs: true });
      await h.page.evaluate(() => { window.__aud = []; window.logAction = async (a, e, id, d, n) => { window.__aud.push({ a, e, id, d, n }); }; });
      await h.page.addScriptTag({ path: path.join(E.SV, 'js/audit-trail.js') });
      await h.page.evaluate(() => { window.logAction = async (a, e, id, d, n) => { window.__aud.push({ a, e, id, d, n }); }; initAutoWrapping(); });
      const mal = await h.page.evaluate(async () => { const r = await exportTest('no_existe'); return { r, aud: window.__aud.slice(-1)[0] }; });
      c.ok(mal.r === false, 'exportTest con id inexistente devuelve false');
      c.ok(mal.aud && mal.aud.a === 'EXPORT_PDF' && mal.aud.d.success === false, 'la auditoria registra el fallo (success=false), no un exito falso');
      const antes = await h.page.evaluate(() => window.__aud.length);
      const ok = await h.page.evaluate(async () => { const r = await exportEvidence(1, 'test_1_aaa'); return { r, aud: window.__aud.slice(-1)[0] }; });
      c.ok(ok.r === true && ok.aud && ok.aud.a === 'EXPORT_PDF' && ok.aud.e === 'evidence' && ok.aud.d.success === true, 'exportEvidence queda registrada en auditoria como exito');
      const pr = await h.page.evaluate(async () => { const r = await exportProject(); return { r, aud: window.__aud.slice(-1)[0] }; });
      c.ok(pr.r === true && pr.aud && pr.aud.a === 'EXPORT_PDF' && pr.aud.e === 'project' && pr.aud.d.success === true, 'exportProject queda registrada en auditoria como exito');
      c.ok((await h.page.evaluate(() => window.__aud.length)) > antes, 'se agregaron registros de auditoria');
    }
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (h) await h.browser.close().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  process.exit(c.fin());
})();
