// Dibujo del AEX como registro de custodia (templates/aex.js + core/aex-custodia.js): sin servidor, un solo Chromium sin cabeza,
// datos y capturas sinteticas. Comprueba que el anexo NO repite lo del informe, que las tablas y la hoja de contactos paginan bien,
// que todos los colores salen del tema, que el texto de usuario va como texto, y que un AEX en el formato anterior sigue dibujandose.
// Uso: node tests/docs/aex-render.test.cjs
const fs = require('fs');
const os = require('os');
const path = require('path');
const zlib = require('zlib');
const crypto = require('crypto');
const M = require('./_motor-pdf.cjs');
const E = require('./_informe-evidencias-base.cjs');
const C = require(path.join(M.SV, 'js', 'validation-suite', 'core', 'aex-custodia.js'));

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// ---- estatica: aex.js sin literales de estilo (mismo criterio que pdf-formato-drp.test.cjs)
{
  const src = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'templates', 'aex.js'), 'utf8');
  const sin = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');
  ok((sin.match(/#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b/g) || []).length === 0, 'aex.js: sin colores hex escritos a mano');
  ok((sin.match(/fontSize:\s*\d/g) || []).length === 0, 'aex.js: sin tamanos de letra numericos');
  ok((sin.match(/layout:\s*\{/g) || []).length === 0, 'aex.js: sin layouts en linea');
}

// PNG sintetico de color liso (w x h) sin dependencias
const crcTabla = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
const crc = (b) => { let c = 0xffffffff; for (const x of b) c = crcTabla[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
const trozo = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([l, td, c]); };
function png(w, h, semilla) {
  const fila = Buffer.alloc(1 + w * 3); for (let x = 0; x < w; x++) { fila[1 + x * 3] = (semilla * 37) & 255; fila[2 + x * 3] = (semilla * 91 + x) & 255; fila[3 + x * 3] = 180; }
  const raw = Buffer.concat(Array.from({ length: h }, () => fila));
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), trozo('IHDR', ihdr), trozo('IDAT', zlib.deflateSync(raw)), trozo('IEND', Buffer.alloc(0))]);
}
const sha = (b) => crypto.createHash('sha256').update(b).digest('hex');

function documento(n, extra) {
  extra = extra || {};
  const casos = Math.ceil(n / 4);
  const pruebas = Array.from({ length: casos }, (_, i) => ({ testId: 'T' + i, tcId: 'TC-OQ-' + String(i + 1).padStart(3, '0'), nombre: 'Caso numero ' + (i + 1), resultado: i === 1 ? 'NO PASA' : (i === 2 ? '' : 'PASA'), pasos: [1, 2, 3, 4], evidencias: [] }));
  for (let k = 0; k < n; k++) {
    const b = png(96, 54, k + 1);
    pruebas[Math.floor(k / 4)].evidencias.push({ cid: 'p_T' + Math.floor(k / 4) + '_evidence_u' + k, criterioRef: 'Paso ' + (k % 4 + 1), image: 'data:image/png;base64,' + b.toString('base64'), hash: sha(b), hashVerificado: true, dimensions: { width: 96, height: 54 } });
  }
  const custodia = C.construir({ pruebas, indice: null, historia: extra.historia === undefined ? { eventos: [], evidencias: {} } : extra.historia, informeCodigo: 'IOQ-X', modoHistoria: extra.modo });
  custodia.manifiesto.huella = sha(Buffer.from(custodia.manifiestoTexto));
  return { schemaVersion: '2.0', type: 'AEX',
    package: { code: 'X-1', systemName: 'Sistema de prueba', systemVersion: '1', systemSubtitle: '', client: 'Cliente', qmsLabel: 'SGC', year: 2026 },
    document: { code: 'AEX-X-1', titleEs: 'ANEXO DE EVIDENCIAS (AEX)', titleEn: 'EVIDENCE ANNEX', headerTitle: 'Anexo de evidencias (AEX)', version: '1.0', issueDate: '4 diciembre 2026', status: 'Borrador', processOwner: 'Ana', extras: {} },
    controlCambios: [{ version: '1.0', fecha: '2026-12-04T12:00:00', autor: 'Ana', descripcion: 'Emision inicial' }],
    matrizAprobaciones: [{ rol: 'Ejecutor (Validador)', nombre: 'Ana', iniciales: '', fecha: '2026-12-04T12:00:00' }],
    secciones: [{ tipo: 'aex-custodia', custodia }] };
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_aexr_'));
  const conPoppler = !!E.bin('pdftotext');
  const m = await M.abrir();
  try {
    const P = m.page;
    await P.evaluate(() => { const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40; const g = cv.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 40, 40); window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png')); });
    const paleta = await P.evaluate(() => Object.values(window.ValidationSuite.tema.color).map((x) => String(x).toLowerCase()));

    // ---- 1) 45 evidencias: inventario que pagina, 3 hojas de contactos
    const d1 = documento(45);
    const r = await m.dibujar(d1);
    ok(r.ok, 'se dibuja sin error' + (r.ok ? '' : ': ' + r.error));
    ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
    if (r.ok) {
      const f = path.join(tmp, 'a.pdf'); fs.writeFileSync(f, r.buffer); fs.writeFileSync(process.env.AEX_DEBUG_PDF || path.join(tmp, 'b.pdf'), r.buffer);
      const dd = await P.evaluate(() => JSON.parse(JSON.stringify(window.__ultimo.definicion.content, (k, v) => (typeof v === 'string' && v.length > 300 && v.startsWith('data:') ? '[img]' : v))));
      const texto = JSON.stringify(dd);
      ok(/RESUMEN Y CONTROLES DE COMPLETITUD/.test(texto) && /INVENTARIO DE EVIDENCIAS/.test(texto) && /HISTORIA DE LAS EVIDENCIAS/.test(texto) && /CÓMO VERIFICAR|CÓMO VERIFICAR/.test(texto) && /CIERRE/.test(texto) && /APÉNDICE · EVIDENCIAS POR CASO DE PRUEBA/.test(texto), 'estan todas las partes: resumen, inventario, historia, como verificar, cierre y el apendice de evidencias por caso');
      const ordenes = ['RESUMEN Y CONTROLES', 'INVENTARIO DE EVIDENCIAS', 'HISTORIA DE LAS EVIDENCIAS', 'CÓMO VERIFICAR', 'CIERRE', 'EVIDENCIAS POR CASO DE PRUEBA'].map((t) => texto.lastIndexOf(t));
      ok(ordenes.every((x, i) => x >= 0 && (i === 0 || x > ordenes[i - 1])), 'orden: resumen y controles, inventario, historia, como verificar, cierre y las evidencias por caso al final como apendice');
      ok(!/Dictamen|Resultado esperado|Obtenido|Acción del paso|Procedimiento ejecutado|CONCLUSIÓN Y DECISIÓN/.test(texto), 'no repite lo del informe: sin accion, esperado, obtenido ni dictamen');
      // colores del tema
      const malos = await P.evaluate((pal) => {
        const set = new Set(pal), res = {};
        const chk = (v) => { if (typeof v === 'string' && v.charAt(0) === '#' && !set.has(v.toLowerCase())) res[v] = 1; };
        (function rec(n) { if (n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; }
          for (const k of Object.keys(n)) { const v = n[k]; if (['color', 'fillColor', 'lineColor'].includes(k)) chk(v); if (k === 'layout' && v && typeof v === 'object') for (const fn of ['hLineColor', 'vLineColor']) if (typeof v[fn] === 'function') for (const i of [0, 1, 2]) { try { chk(v[fn](i, n, 0)); } catch (e) { /* layout con datos del nodo */ } } if (v && typeof v === 'object') rec(v); } })(window.__ultimo.definicion.content);
        return res; }, paleta);
      ok(Object.keys(malos).length === 0, 'todos los colores salen del tema' + (Object.keys(malos).length ? ' (fuera: ' + JSON.stringify(malos) + ')' : ''));
      // la tabla del inventario repite el encabezado y no parte filas
      const inv = await P.evaluate(() => { let t = null; (function rec(n) { if (t || n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; } if (n.table && n.table.body && n.table.body[0] && n.table.body[0][0] && n.table.body[0][0].text === 'ID') { t = { filas: n.table.body.length, h: n.table.headerRows, db: n.table.dontBreakRows, cols: n.table.widths.length }; return; } Object.values(n).forEach(rec); })(window.__ultimo.definicion.content); return t; });
      ok(inv && inv.filas === 46 && inv.h === 1 && inv.db === true && inv.cols === 6, 'inventario: 45 filas + encabezado repetido, sin partir filas ' + JSON.stringify(inv));
      if (conPoppler) {
        const pags = E.textoPorPagina(f);
        const sinTit = pags.filter((t, i) => i > 0 && /INVENTARIO DE EVIDENCIAS/.test(t));
        ok(sinTit.length === 1, 'el titulo del inventario aparece una sola vez');
        const todo = pags.join('\n');
        ok(!/HOJA DE CONTACTOS/i.test(todo) && !/Primera subida/.test(todo), 'el anexo ya no dice «hoja de contactos» ni trae la columna «Primera subida»');
        const iAp = pags.findIndex((t) => /APÉNDICE · EVIDENCIAS POR CASO DE PRUEBA/.test(t));
        const ap = pags.slice(iAp).join('\n');
        ok(iAp > 0 && pags.filter((t) => /APÉNDICE · EVIDENCIAS POR CASO DE PRUEBA/.test(t)).length === 1, 'el apendice «Evidencias por caso de prueba» empieza en hoja propia y su titulo sale una vez');
        const cab = (n) => new RegExp('TC-OQ-' + String(n).padStart(3, '0') + '[ \t]+Caso numero ' + n + '(?![0-9])');
        ok([1, 2, 12].every((n) => cab(n).test(ap)), 'cada caso tiene su encabezado con codigo y nombre en el apendice');
        ok(/Caso numero 1\s+4 evidencias\s+·\s+Pasa/.test(ap) && /Caso numero 2\s+4 evidencias\s+·\s+No pasa/.test(ap) && /Caso numero 3\s+4 evidencias\s+·\s+Sin resultado/.test(ap) && /Caso numero 12\s+1 evidencia\s+·\s+Pasa/.test(ap), 'el encabezado de cada caso dice cuantas evidencias tiene y su resultado (sin dato: «Sin resultado»)');
        ok(ap.indexOf('EV-004') < ap.search(cab(2)) && ap.search(cab(2)) < ap.indexOf('EV-005') && /EV-045/.test(ap), 'las miniaturas quedan bajo el encabezado de su caso, en orden');
        const invTxt = pags.slice(0, iAp).join('\n');
        ok(/EV-005[\s\S]{0,400}No pasa/.test(invTxt) && /EV-001[\s\S]{0,400}Pasa/.test(invTxt) && /EV-009[\s\S]{0,400}Sin resultado/.test(invTxt), 'la columna «Estado» del inventario trae el resultado del caso');
        const huellas = d1.secciones[0].custodia.evidencias.map((e) => e.hash);
        // orden del contenido (-raw): una celda con la huella partida en dos renglones sale seguida, sin mezclarse con las otras columnas
        const crudo = require('child_process').execFileSync(E.bin('pdftotext'), ['-raw', '-enc', 'UTF-8', f, '-'], { encoding: 'utf8', maxBuffer: 1 << 26 });
        const plano = crudo.replace(/\s+/g, '');
        ok(['RESUMEN Y CONTROLES', 'INVENTARIO DE EVIDENCIAS', 'HISTORIA DE LAS EVIDENCIAS', 'CÓMO VERIFICAR UNA EVIDENCIA', 'CIERRE', 'Huella del conjunto', 'EVIDENCIAS POR CASO DE PRUEBA'].every((t) => crudo.includes(t)), 'en el PDF mismo (no solo en la definicion) estan todas las partes, tambien como verificar y cierre');
        ok(pags.every((t, i) => i === 0 || t.replace(/\s+/g, '').length > 150), 'ninguna hoja queda en blanco (solo encabezado y pie): ' + pags.map((t) => t.replace(/\s+/g, '').length).join(','));
        ok(huellas.every((h) => plano.includes(h)), 'las 45 huellas completas (64 caracteres) estan en el PDF');
        ok(plano.includes(d1.secciones[0].custodia.manifiesto.huella), 'la huella del conjunto esta en el cierre ' + d1.secciones[0].custodia.manifiesto.huella + ' ' + plano.slice(plano.indexOf('Huelladelconjunto'), plano.indexOf('Huelladelconjunto') + 160));
        const desb = E.palabrasConPosicion(f).filter((w) => w.x0 < 41 || w.x1 > 595.28 - 41);
        ok(desb.length === 0, 'nada se sale de los margenes laterales' + (desb.length ? ': ' + desb.slice(0, 2).map((w) => w.t).join(',') : ''));
        console.log('     ' + pags.length + ' paginas con 45 evidencias');
      }
    }

    // ---- 2) escenarios de la historia
    for (const [nombre, historia, buscar, noBuscar] of [
      ['sin datos del servidor', null, /No se pudo leer el registro de auditor/, /No hay reemplazos/],
      ['sin eventos', { eventos: [], evidencias: {} }, /No hay reemplazos ni retiradas posteriores a una finalizaci/, /No se pudo leer/],
      ['truncada', { eventos: [], evidencias: {}, truncado: true }, /puede estar incompleta/, null],
      ['con un reemplazo tras finalizar', { eventos: [
        { accion: 'execution_finalize', cuando: 1764000000, prueba_id: 'T0' },
        { accion: 'evidence_replace', cuando: 1764003600, quien: 'Beto <b>*x*</b>', n: 1, sin_detalle: 2, items: [{ id: 'p_T0_evidence_u0', prueba: 'T0', huella_anterior: 'aaaaaaaaaaaa', huella_nueva: 'bbbbbbbbbbbb' }] }], evidencias: {} }, /Reemplazada/, /No hay reemplazos/]]) {
      const d = documento(8, { historia });
      const rr = await m.dibujar(d);
      const tx = rr.ok ? JSON.stringify(await P.evaluate(() => JSON.parse(JSON.stringify(window.__ultimo.definicion.content, (k, v) => (typeof v === 'string' && v.length > 300 && v.startsWith('data:') ? '[img]' : v))))) : '';
      ok(rr.ok && buscar.test(tx) && (!noBuscar || !noBuscar.test(tx)), 'historia ' + nombre);
      if (nombre.startsWith('con un')) {
        ok(/No se pueden identificar|no se pueden identificar/.test(tx) && /aaaaaaaaaaaa/.test(tx) && /bbbbbbbbbbbb/.test(tx), 'la historia muestra las huellas de 12 caracteres y avisa lo que el registro no permite identificar');
        const celdas = await P.evaluate(() => { const out = []; (function rec(n) { if (n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; } if (typeof n.text === 'string' && /Beto/.test(n.text)) out.push(n.text); Object.values(n).forEach(rec); })(window.__ultimo.definicion.content); return out; });
        ok(celdas.length >= 1 && celdas.every((c) => c === 'Beto <b>*x*</b>'),'el nombre de usuario va como texto de pdfMake, sin interpretarse: ' + JSON.stringify(celdas));
      }
    }
    // modo apagado
    { const rr = await m.dibujar(documento(4, { modo: 'apagada' })); const tx = JSON.stringify(await P.evaluate(() => window.__ultimo.definicion.content.map((x) => x.text || '').filter(Boolean))); ok(rr.ok, 'modo «apagada»: se dibuja'); }

    // ---- 3) sin evidencias
    { const rr = await m.dibujar(documento(0)); ok(rr.ok, 'un AEX sin evidencias se dibuja (hoja de contactos vacia)' + (rr.ok ? '' : ': ' + rr.error)); }

    // ---- 4) formato anterior (sin seccion de custodia): sigue dibujandose con el detalle por hoja
    { const viejo = M.leerFixture('aex-drp-sis-001'); const rr = await m.dibujar(viejo); ok(rr.ok, 'un AEX del formato anterior (fixture) sigue dibujandose' + (rr.ok ? '' : ': ' + rr.error));
      const tx = rr.ok ? JSON.stringify(await P.evaluate(() => window.__ultimo.definicion.content.length)) : ''; ok(rr.ok && Number(tx) > 20, 'y conserva su detalle por test case (' + tx + ' bloques)'); }
  } catch (e) { console.log('ERROR de la prueba:', e.stack || e); fallos++; }
  finally { await m.cerrar(); fs.rmSync(tmp, { recursive: true, force: true }); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
