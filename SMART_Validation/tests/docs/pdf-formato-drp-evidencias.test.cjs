// Formato DRP del anexo de evidencias (AEX), del Tomo III y del informe de evidencias (js/pdf-exportacion.js) -- paso 3.
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales, datos ficticios y capturas sinteticas.
// Comprueba:
//   A. (estatica) pdf-exportacion.js no lleva colores hex, tamanos de letra numericos ni layouts en linea escritos a mano
//      (aex.js, tomo-iii.js, evir.js y book-builder.js los cubre pdf-formato-drp.test.cjs);
//   B. AEX con capturas: todos los colores de la definicion salen de la paleta del tema, una evidencia por hoja, sin desbordes;
//   C. informe de evidencias (evidencia, prueba, carpeta, proyecto): apaisado, margenes, colores del tema, portada centrada
//      (logo, organizacion, banda azul del sistema, tabla de datos), encabezado y pie de las hojas siguientes, "Pagina X de N"
//      sin contar la portada, sin desbordes a los costados ni sobre el pie, y el tope de 2 hojas por captura.
const fs = require('fs');
const os = require('os');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('pdf-formato-drp-evidencias');

// ---------- A. estatica ----------
{
  const src = fs.readFileSync(path.join(M.SV, 'js', 'pdf-exportacion.js'), 'utf8');
  const sin = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');
  const hex = sin.match(/#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b/g) || [];
  c.ok(hex.length === 0, 'pdf-exportacion.js: sin colores hex escritos a mano' + (hex.length ? ' (' + hex.slice(0, 4).join(', ') + ')' : ''));
  const fsz = sin.match(/fontSize:\s*\d/g) || [];
  c.ok(fsz.length === 0, 'pdf-exportacion.js: sin tamanos de letra numericos escritos a mano' + (fsz.length ? ' (' + fsz.length + ')' : ''));
  const lay = (sin.match(/layout:\s*\{/g) || []).length;
  c.ok(lay === 0, 'pdf-exportacion.js: sin layouts en linea (' + lay + ')');
}

const norm = (s) => String(s).replace(/\s+/g, ' ');
// Paleta del tema (se lee del propio tema en la pagina) y recorrido de una definicion: devuelve los colores fuera de la paleta.
const RECORRER = `(paleta, dd) => {
  const set = new Set(paleta.map((x) => String(x).toLowerCase()));
  const malos = {};
  const claves = ['color', 'fillColor', 'lineColor', 'borderColor', 'background'];
  const chk = (v) => { if (typeof v === 'string' && v.charAt(0) === '#' && !set.has(v.toLowerCase())) malos[v] = (malos[v] || 0) + 1; };
  const rec = (n) => {
    if (n == null || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(rec); return; }
    for (const k of Object.keys(n)) {
      const v = n[k];
      if (claves.indexOf(k) >= 0) { if (Array.isArray(v)) v.forEach(chk); else chk(v); }
      if (k === 'layout' && v && typeof v === 'object') {
        for (const fn of ['hLineColor', 'vLineColor', 'fillColor']) if (typeof v[fn] === 'function') for (const i of [0, 1, 2]) { try { chk(v[fn](i, n, 0)); } catch (e) { /* layout que necesita datos del nodo */ } }
      }
      if (v && typeof v === 'object') rec(v);
    }
  };
  rec(dd);
  return malos;
}`;

function sinDesborde(pdfPath, ancho, alto, margenLat, margenInf) {
  const pal = E.palabrasConPosicion(pdfPath);
  if (!pal) return null;
  const malos = [];
  for (const w of pal) {
    if (w.x0 < margenLat - 1 || w.x1 > ancho - margenLat + 1) malos.push(`p${w.p} "${w.t}" x ${w.x0}-${w.x1}`);
    else if (w.y0 < alto - margenInf && w.y1 > alto - margenInf + 1) malos.push(`p${w.p} "${w.t}" pisa el pie (y ${w.y0}-${w.y1})`);
  }
  return malos;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_fmt_ev_'));
  const conPoppler = !!E.bin('pdftotext');
  if (!conPoppler) c.info('AVISO: no hay pdftotext (poppler) en el PATH; se omiten las comprobaciones por texto y posicion');
  let m = null, h = null;
  try {
    // ---------- B. AEX con capturas ----------
    m = await M.abrir();
    const P = m.page;
    await P.evaluate(() => {
      const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40;
      const g = cv.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 40, 40);
      window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
    });
    const paleta = await P.evaluate(() => Object.values(window.ValidationSuite.tema.color));
    const T = await P.evaluate(() => JSON.parse(JSON.stringify({ pagina: window.ValidationSuite.tema.pagina, c: window.ValidationSuite.tema.color })));
    const aex = M.leerFixture('aex-drp-sis-001');
    const reg = aex.secciones.find((s) => s.tipo === 'aex-registro-tc');
    const conCapturas = await P.evaluate(async (a) => {
      function shot(w, h, n) {
        const cv = document.createElement('canvas'); cv.width = w; cv.height = h; const g = cv.getContext('2d');
        g.fillStyle = '#f4f5f7'; g.fillRect(0, 0, w, h); g.fillStyle = '#0B2341'; g.fillRect(0, 0, w, 60);
        g.fillStyle = '#fff'; g.font = 'bold 24px Arial'; g.fillText('captura sintetica ' + n, 20, 40);
        g.fillStyle = '#243447'; g.font = '18px Arial';
        for (let r = 0; r < 12; r++) g.fillText('Registro ficticio ' + (r + 1) + ' - usuario de prueba', 30, 110 + r * 44);
        return cv.toDataURL('image/png');
      }
      const reg = a.secciones.find((s) => s.tipo === 'aex-registro-tc');
      const base = { dictamen: 'PASS', usuarioPrueba: 'usuario.demo', rolPrueba: 'Analista', operacion: 'Operación de prueba', executor: 'Ejecutor de Muestra', captureTimestamp: '05/11/2026 10:12', originalFileName: 'captura.png', hash: 'ab12'.repeat(16) };
      reg.tests[0].evidencias = [
        Object.assign({}, base, { descripcion: 'Captura apaisada de la pantalla principal', criterioRef: 'Paso 1', image: shot(1600, 900, 1), dimensions: { width: 1600, height: 900 } }),
        Object.assign({}, base, { descripcion: 'Captura vertical del dispositivo movil', criterioRef: 'Paso 2', dictamen: 'FAIL', observacion: 'Observacion ficticia', image: shot(720, 1280, 2), dimensions: { width: 720, height: 1280 } }),
        Object.assign({}, base, { descripcion: 'Evidencia sin imagen guardada', image: null })
      ];
      const largo = 'Descripción ficticia muy larga para comprobar que la imagen se achica y no pasa a la hoja siguiente. '.repeat(7);
      reg.tests[1].procedimiento = [{ paso: 1, instruccion: 'Instrucción ficticia del paso uno del procedimiento. '.repeat(4), resultadoEsperado: 'Resultado esperado ficticio. '.repeat(4) }];
      reg.tests[1].evidencias = [
        Object.assign({}, base, { descripcion: 'Segunda prueba con captura', dictamen: 'OBS', image: shot(1600, 900, 3), dimensions: { width: 1600, height: 900 } }),
        Object.assign({}, base, { descripcion: largo, criterioRef: 'Paso 1', dictamen: 'FAIL', observacion: largo.slice(0, 300), operacion: 'Operación ficticia con un nombre largo para que la grilla de datos use varios renglones en la celda', image: shot(1600, 900, 4), dimensions: { width: 1600, height: 900 } })
      ];
      return a;
    }, aex);
    const r = await m.dibujar(conCapturas);
    c.ok(r.ok, 'AEX con capturas: se dibuja sin error' + (r.ok ? '' : ': ' + r.error));
    if (r.ok) {
      const malosColores = await P.evaluate(([fn, pal]) => (new Function('return ' + fn)())(pal, window.__ultimo.definicion.content), [RECORRER, paleta]);
      c.ok(Object.keys(malosColores).length === 0, 'AEX: todos los colores de la definicion salen del tema' + (Object.keys(malosColores).length ? ' (fuera: ' + JSON.stringify(malosColores) + ')' : ''));
      const f = path.join(tmp, 'aex.pdf'); fs.writeFileSync(f, r.buffer);
      if (conPoppler) {
        const pags = E.textoPorPagina(f);
        const conImg = pags.filter((t) => /Evidencia \d+( de \d+)?/.test(t));
        c.ok(conImg.length === 5, `AEX: una hoja por evidencia (5 evidencias, ${conImg.length} hojas con "Evidencia N")`);
        c.ok(!pags.some((t, i) => i > 0 && /Evidencia 1 de 3[\s\S]*Evidencia 2 de 3/.test(t)), 'AEX: dos evidencias no comparten hoja');
        c.ok(/Página 1 de /.test(pags[1]) && !/Página \d+ de/.test(pags[0]), 'AEX: "Pagina X de N" sin contar la portada');
        const desb = sinDesborde(f, 595.28, 841.89, 42, 50);
        if (desb) c.ok(desb.length === 0, 'AEX: nada se sale de los margenes ni pisa el pie' + (desb.length ? ': ' + desb.slice(0, 3).join(' | ') : ''));
        c.info('AEX con 5 evidencias: ' + pags.length + ' paginas');
      }
    }
    // ---------- B2. Tomo III: Tomo_III_Registro_de_evidencias.pdf (el indice visual INDICE_IMAGENES.pdf se retiro) ----------
    {
      await P.addScriptTag({ path: path.join(M.SV, 'lib', 'jszip.min.js') });
      await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'templates', 'tomo-iii-registro.js') });
      await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'tomo-iii.js') });
      const t3 = await P.evaluate(async (a) => {
        try {
          const r = await window.ValidationSuite.tomoIII.generate([{ type: 'AEX', code: a.document.code, version: '1', title: 'AEX', data: a }], { onProgress() {} });
          const zip = await JSZip.loadAsync(r.blob);
          const f = zip.file('Tomo_III_Registro_de_evidencias.pdf');
          const b64 = f ? await f.async('base64') : null;
          const dd = window.__ultimo && window.__ultimo.definicion;
          return { ok: true, b64, colores: dd ? true : false };
        } catch (e) { return { ok: false, error: String(e).slice(0, 200) }; }
      }, conCapturas);
      c.ok(t3.ok && !!t3.b64, 'Tomo III: se genera Tomo_III_Registro_de_evidencias.pdf' + (t3.ok ? '' : ': ' + t3.error));
      if (t3.ok && t3.b64) {
        const malosT = await P.evaluate(([fn, pal]) => (new Function('return ' + fn)())(pal, window.__ultimo.definicion.content), [RECORRER, paleta]);
        c.ok(Object.keys(malosT).length === 0, 'Tomo III: todos los colores de la definicion salen del tema' + (Object.keys(malosT).length ? ' (fuera: ' + JSON.stringify(malosT) + ')' : ''));
        const dm = await P.evaluate(() => { const d = window.__ultimo.definicion; return { m: d.pageMargins, h1: JSON.stringify(d.header(1, 4)), f1: JSON.stringify(d.footer(1, 4)), h2: JSON.stringify(d.header(2, 4), (k, v) => (typeof v === 'string' && v.startsWith('data:image') ? 'IMG' : v)), f2: JSON.stringify(d.footer(2, 4)) }; });
        c.ok(JSON.stringify(dm.m) === JSON.stringify(T.pagina.margenes), 'Tomo III: margenes de pagina = los del tema');
        c.ok(dm.h1 === 'null' && dm.f1 === 'null', 'Tomo III: la portada no lleva encabezado ni pie');
        c.ok((dm.h2.includes('IMG') || dm.h2.includes('<svg')) && dm.h2.includes('Tomo III') && /Página 1 de 3/.test(dm.f2) && /©/.test(dm.f2), 'Tomo III: encabezado con logo y titulo; pie con (c), codigo y "Pagina 1 de 3" (la portada no cuenta)');
        if (conPoppler) {
          const f = path.join(tmp, 'tomo3.pdf'); fs.writeFileSync(f, Buffer.from(t3.b64, 'base64'));
          const pags = E.textoPorPagina(f);
          c.ok(/TOMO III/i.test(pags[0]) && !/Página d+ de/.test(pags[0]), 'Tomo III: portada con el titulo y sin numero de pagina');
          c.ok(pags.length >= 2 && /Página 1 de /.test(pags[1]), 'Tomo III: la hoja 2 dice "Pagina 1 de N"');
          const desb = sinDesborde(f, 595.28, 841.89, 42, 50);
          if (desb) c.ok(desb.length === 0, 'Tomo III: nada se sale de los margenes ni pisa el pie' + (desb.length ? ': ' + desb.slice(0, 3).join(' | ') : ''));
          c.info('Tomo III: ' + pags.length + ' paginas');
        }
      }
    }
    c.ok(m.errores.length === 0, 'AEX: sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
    await m.cerrar(); m = null;

    // ---------- C. informe de evidencias ----------
    h = await E.abrir({ docs: true, wm: false });
    await E.sembrar(h.page, 'x', 0, { docs: true });
    const R = {};
    for (const modo of ['evidencia', 'prueba', 'carpeta', 'proyecto']) {
      const g = await E.generar(h.page, modo, modo === 'evidencia' ? { ev: 1 } : {});
      c.ok(g.ok === true && !g.sinPdf, `${modo}: se genera sin error`);
      if (g.sinPdf) continue;
      const f = path.join(tmp, modo + '.pdf'); fs.writeFileSync(f, Buffer.from(g.b64, 'base64')); g.file = f;
      R[modo] = g;
      // definicion con funciones (header/footer/layout): se examina en la pagina
      const dd = await h.page.evaluate(([fn, pal]) => {
        const d = window.__def, tema = window.ValidationSuite.tema;
        const malos = (new Function('return ' + fn)())(pal, [d.content, d.header && d.header(2, 6), d.footer && d.footer(3, 6), d.watermark, d.defaultStyle]);
        return {
          orientacion: d.pageOrientation, tamano: d.pageSize, margenes: d.pageMargins, malos,
          h1: JSON.stringify(d.header(1, 6)), f1: JSON.stringify(d.footer(1, 6)),
          h2: JSON.stringify(d.header(2, 6), (k, v) => (typeof v === 'string' && v.startsWith('data:image') ? 'IMG' : v)),
          f3: JSON.stringify(d.footer(3, 6)), f6: JSON.stringify(d.footer(6, 6)),
          colorBase: d.defaultStyle && d.defaultStyle.color, tamBase: d.defaultStyle && d.defaultStyle.fontSize,
          portadaCentrada: null, mar: tema.pagina.apaisada.margenes
        };
      }, [RECORRER, paleta]);
      c.ok(dd.orientacion === 'landscape' && dd.tamano === 'A4', `${modo}: sigue apaisado (A4 horizontal)`);
      c.ok(JSON.stringify(dd.margenes) === JSON.stringify(dd.mar), `${modo}: margenes de pagina = los del tema ${JSON.stringify(dd.mar)}`);
      c.ok(Object.keys(dd.malos).length === 0, `${modo}: todos los colores salen de la paleta del tema` + (Object.keys(dd.malos).length ? ' (fuera: ' + JSON.stringify(dd.malos) + ')' : ''));
      c.ok(dd.colorBase === T.c.texto, `${modo}: color de texto base = el del tema`);
      const conPortada = modo !== 'evidencia';
      if (conPortada) {
        c.ok(dd.h1 === 'null' && dd.f1 === 'null', `${modo}: la portada no lleva encabezado ni pie`);
        c.ok(/"(image|svg)":"/.test(dd.h2) && dd.h2.includes('DRP ASSURANCE') && /OQ-MUESTRA-001|TEST-|FOLDER-/.test(dd.h2), `${modo}: encabezado con logo, organizacion y codigo del documento`);
        c.ok(dd.f3.includes('© ') && dd.f3.includes('Página 2 de 5'), `${modo}: pie con (c) anio organizacion, codigo y "Pagina 2 de 5" (la portada no cuenta)`);
        c.ok(dd.f6.includes('Página 5 de 5'), `${modo}: la ultima hoja dice "Pagina N de N"`);
      }
      if (conPoppler) {
        const desb = sinDesborde(f, 841.89, 595.28, 42, 50);
        if (desb) c.ok(desb.length === 0, `${modo}: nada se sale de los costados ni pisa el pie` + (desb.length ? ': ' + desb.slice(0, 3).join(' | ') : ''));
        else c.info('AVISO: pdftotext sin -bbox; se omite la medida de desbordes');
        const pags = E.textoPorPagina(f);
        const n = pags.length;
        if (conPortada) {
          c.ok(!/Página \d+ de \d+/.test(pags[0]), `${modo}: la portada no lleva "Pagina X de N"`);
          c.ok(pags[1].includes(`Página 1 de ${n - 1}`), `${modo}: la hoja 2 dice "Pagina 1 de ${n - 1}"`);
          c.ok(pags[n - 1].includes(`Página ${n - 1} de ${n - 1}`), `${modo}: la ultima hoja dice "Pagina ${n - 1} de ${n - 1}"`);
          c.ok(/DRP ASSURANCE/.test(pags[0]) && /Sistema de Gestión de Calidad GxP/.test(pags[0]), `${modo}: la portada lleva la organizacion y el subtitulo`);
          c.ok(/Sistema de Muestra LIMS-X/.test(pags[0]), `${modo}: la portada lleva el sistema en la banda`);
        } else {
          c.ok(pags.every((t, i) => t.includes(`Página ${i + 1} de ${n}`)), `${modo}: sin portada, "Pagina X de N" cuenta todas las hojas (${n})`);
        }
        c.info(`${modo}: ${n} paginas`);
      }
    }
    // la portada es de verdad una banda azul con el sistema (lectura de la definicion)
    {
      await E.generar(h.page, 'prueba', {});
      const p = await h.page.evaluate(() => {
        const d = window.__def, tema = window.ValidationSuite.tema;
        const hay = (n, f) => { if (n == null || typeof n !== 'object') return false; if (Array.isArray(n)) return n.some((x) => hay(x, f)); if (f(n)) return true; return Object.values(n).some((v) => v && typeof v === 'object' && hay(v, f)); };
        const primera = []; for (const n of d.content) { primera.push(n); if (n && n.pageBreak === 'after' && n.text === '') break; }
        return {
          logo: hay(primera, (n) => (typeof n.image === 'string' || typeof n.svg === 'string') && n.alignment === 'center'),
          banda: hay(primera, (n) => n.fillColor === tema.color.primario && n.stack && n.stack.some((s) => /LIMS-X/.test(s.text || ''))),
          datos: hay(primera, (n) => n.table && n.table.widths && n.table.widths.length === 2 && n.table.body.length >= 5),
          sinMarcoLima: !JSON.stringify(primera).match(/lineWidth":12/)
        };
      });
      c.ok(p.logo && p.banda && p.datos, 'prueba: portada centrada con logo, banda azul del sistema y tabla de datos');
      c.ok(p.sinMarcoLima, 'prueba: la portada ya no usa el marco grueso de color propio');
    }
    c.ok(h.logs.length === 0, 'sin errores de pagina' + (h.logs.length ? ': ' + h.logs[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (m) await m.cerrar().catch(() => {});
    if (h) await h.browser.close().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) { /* nada */ }
  }
  process.exit(c.fin());
})();
