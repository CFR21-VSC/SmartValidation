// Arnes compartido del "informe de evidencias" (js/pdf-exportacion.js): carga los scripts reales en un Chromium sin
// servidor, con datos ficticios y capturas sinteticas (apaisadas y verticales), y devuelve el PDF generado.
// Lo usan tests/docs/informe-evidencias.test.cjs y el generador de muestras. No abre puertos ni toca ninguna base.
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('../_playwright.cjs');

const SV = path.resolve(__dirname, '..', '..');

// Texto de prueba largo (para verificar que no se recorta).
const LOREM = 'Texto ficticio de la observación: se verifica que el sistema muestre el mensaje esperado y registre la acción en la pista de auditoría. ';
const DESC_LARGA_FIN = 'FINDESCRIPCIONLARGA';
const OPER_LARGA_FIN = 'FINOPERACIONLARGA';

function envoltorioImagenes() {
  const lm = require('../_fuentes-gestor.cjs').fuenteGestor();   // logica-modular.js + js/gestor/*.js
  const ini = lm.indexOf('const AEX_IMG_LADO_MAX');
  const m = /window\.pdfMake\.__imgLiviana = true;\r?\n\}\)\(\);/.exec(lm.slice(ini));
  return lm.slice(ini, ini + m.index + m[0].length);
}

// opts: { wm, docs, vertical, empresa, enCurso, faltaImagen, nombre2, jsPath (otro pdf-exportacion.js, para comparar) }
async function abrir(opts = {}) {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  const logs = [];
  page.on('pageerror', (e) => logs.push('[pageerror] ' + e.message.slice(0, 300)));
  await page.route('https://sv.test/**', (r) => r.fulfill({ body: '<html><body><div id="x"></div><button id="btnConfirmExportProject"></button></body></html>', contentType: 'text/html' }));
  await page.goto('https://sv.test/');
  // Igual que la aplicacion: pdfMake, las fuentes y el tema de documentos (js/validation-suite/core/tema-documentos.js) antes del informe.
  for (const s of ['lib/pdfmake.min.js', 'lib/vfs_fonts.js', 'js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/aex-custodia.js']) await page.addScriptTag({ path: path.join(SV, s) });
  await page.evaluate((o) => {
    // logo ficticio (cuadrado generado aca): en la aplicacion es el de la configuracion de la organizacion
    const lg = document.createElement('canvas'); lg.width = 40; lg.height = 40;
    const gl = lg.getContext('2d'); gl.fillStyle = '#1e3a5f'; gl.fillRect(0, 0, 40, 40); gl.fillStyle = '#fff'; gl.fillRect(10, 10, 20, 20);
    window.VS_LOGO_DATAURL = lg.toDataURL('image/png');
    window.__imgs = {};
    window.__alerts = [];
    window.__drp = [];
    window.alert = (m) => { window.__alerts.push(String(m)); };
    window.drpAlert = (m, t, tipo) => { window.__drp.push({ m: String(m), t: t || '', tipo: tipo || '' }); return Promise.resolve(); };
    window.escapeHtml = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    window.evidenceImageKey = (t, e) => t.id + '_evidence_' + e.uid;
    window.loadEvidenceImage = async (t, e) => window.__imgs[t.id + '_evidence_' + e.uid] || null;
    window.elegirProtocolo = async () => 'proto1';
    window.setProtocoloActivo = () => {};
    window.getAssociatedDocs = async () => (window.__docs || []);
  }, opts);
  await page.addScriptTag({ content: envoltorioImagenes() });
  await page.addScriptTag({ path: opts.jsPath || path.join(SV, 'js/pdf-exportacion.js') });
  // El informe toma sus datos del proyecto (datosDelInformeDesdeElProyecto, probada aparte en exportar-informe-directo.e2e.cjs):
  // aca se reemplaza por datos fijos de muestra y el cierre sale de projectData, para evaluar el aspecto del PDF.
  await page.evaluate((o) => {
    window.estadoVivoDelProyecto = () => JSON.parse(localStorage.getItem('vscTestsData_v3') || '{}');
    window.datosDelInformeDesdeElProyecto = () => {
      const pd = (window.estadoVivoDelProyecto().projectData) || {};
      return { ok: true, datos: {
        documentCode: 'OQ-MUESTRA-001', version: 'v1.0.0', empresa: o.empresa === undefined ? 'Empresa de Muestra S.A.' : o.empresa,
        gampCategory: '4', criticidad: 'Mayor',
        marcoRegulatorio: 'Disposición ANMAT 4159/2023 Anexo 6, 21 CFR Part 11, EU GMP Anexo 11 (marco ficticio para la muestra).',
        fechaInicio: '2026-11-02', fechaFin: '2026-11-20',
        alcance: 'Calificación operativa del sistema de muestra: control de acceso, registro de lotes y reportes. Texto de alcance ficticio para evaluar el aspecto del informe.',
        ejecutor: 'Ejecutor de Muestra', revisor: 'Revisor de Muestra', aprobador: '' },
        cierre: pd.finalized ? { alcance: 'proyecto', conclusion: pd.conclusion, resultado: pd.resultado, finalizedDate: pd.finalizedDate || '' } : null };
    };
  }, opts);
  await page.evaluate(() => {
    const wrapped = window.pdfMake.createPdf;
    window.pdfMake.createPdf = function (def) {
      // copia antes de que pdfMake procese la definicion (despues muta las posiciones de los canvas)
      window.__defTxt = JSON.stringify(def, (k, v) => (typeof v === 'string' && v.startsWith('data:image') ? 'IMG' : v));
      window.__def = def;
      const p = wrapped(def);
      return { download(name) { window.__nDesc = (window.__nDesc || 0) + 1; p.getBuffer((buf) => { window.__out = { name, bytes: buf }; }); } };
    };
    window.showWatermarkPicker = () => Promise.resolve(window.__wm || null);
  });
  return { browser, page, logs };
}

// Datos ficticios (N > 0: modo "escala", una sola carpeta con N capturas).
async function sembrar(page, modo, N, opts = {}) {
  return page.evaluate(async ({ modo, N, opts, LOREM, DESC_LARGA_FIN, OPER_LARGA_FIN }) => {
    function shot(i, kind) {
      const portrait = kind === 'v';
      const W = portrait ? 720 : 1600, H = portrait ? 1280 : 900;
      const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d');
      g.fillStyle = '#f4f5f7'; g.fillRect(0, 0, W, H);
      g.fillStyle = '#0B2341'; g.fillRect(0, 0, W, 64); g.fillStyle = '#fff'; g.font = 'bold 26px Arial'; g.fillText('SISTEMA DE MUESTRA  -  captura sintética #' + i, 24, 42);
      const x0 = portrait ? 24 : 270, w = W - x0 - 24;
      g.fillStyle = '#fff'; g.fillRect(x0, 100, w, H - 140); g.strokeStyle = '#d9dee6'; g.strokeRect(x0, 100, w, H - 140);
      g.fillStyle = '#0B2341'; g.font = 'bold 22px Arial'; g.fillText('Listado de registros (datos ficticios)', x0 + 16, 140);
      g.font = '17px Arial';
      for (let r = 0; r < (portrait ? 18 : 12); r++) {
        const y = 175 + r * (portrait ? 56 : 50);
        g.fillStyle = r % 2 ? '#f7f8fa' : '#fff'; g.fillRect(x0 + 8, y - 24, w - 16, 44);
        g.fillStyle = '#243447'; g.fillText('LOTE-' + String(1000 + i * 7 + r), x0 + 20, y);
        g.fillText('Registro de prueba ' + (r + 1) + ' - usuario ficticio', x0 + 160, y);
      }
      return c.toDataURL('image/png');
    }
    const resultados = ['PASA', 'PASA', 'PASA CON OBSERVACIONES', 'NO PASA', 'NO APLICA'];
    const TS = Date.parse('2026-11-05T10:12:00-03:00');
    const proto = { id: 'proto1', code: 'POQ-MUESTRA-001', name: 'Protocolo de Calificación Operativa', type: 'POQ' };
    let uidc = 0;
    function mkTest(id, nombre, groupId, n, extra) {
      const evs = [];
      for (let k = 1; k <= n; k++) {
        const esV = (opts.vertical !== false) && (k % 3 === 0);
        const uid = 'u' + (++uidc);
        const key = id + '_evidence_' + uid;
        const ev = {
          step: k, uid,
          description: k === 2 && extra && extra.largo ? (LOREM.repeat(5) + DESC_LARGA_FIN) : ('Captura del paso ' + k + ': ' + (esV ? 'vista del dispositivo móvil (vertical)' : 'pantalla principal con el resultado esperado')),
          operacion: k === 3 && extra && extra.largo ? ('Operación con un nombre muy largo para evaluar el corte de línea dentro de la tabla de metadatos del informe de evidencias, con más de doscientos caracteres para que antes se recortara en silencio y ahora deba verse completa hasta el final del texto ' + OPER_LARGA_FIN) : 'Operación ' + k,
          resultado: resultados[(k + (extra && extra.off || 0)) % resultados.length], executor: 'Ejecutor de Muestra',
          timestamp: new Date(TS + k * 61000 + uidc * 1000).toISOString(), captureTimestamp: new Date(TS + k * 61000 + uidc * 1000).toISOString(),
          dimensions: esV ? '720x1280' : '1600x900', size: '212.4 KB', hasImage: true,
          usuarioPrueba: k % 2 ? 'usuario.demo' : '', rolPrueba: k % 2 ? 'Analista' : '', testCaseRef: 'TC-OQ-' + String(10 + k).padStart(3, '0'), criterioRef: k % 2 ? 'C' + k : ''
        };
        if (extra && extra.tabla && k === n) { ev.type = 'table'; ev.hasImage = false; ev.title = 'Tabla de resultados'; ev.hasHeader = true; ev.rows = 4; ev.cols = 4; ev.tableData = [['Parámetro', 'Esperado', 'Obtenido', 'Resultado'], ['Tiempo de respuesta (s)', '<= 3', '1,8', 'Conforme'], ['Intentos fallidos', '3', '3', 'Conforme'], ['Longitud de clave', '>= 8', '8', 'Conforme']]; }
        else if (extra && extra.paso2 === 'sin' && k === 2) { ev.hasImage = false; }
        else if (extra && extra.paso2 === 'falta' && k === 2) { /* hasImage true pero la imagen no existe en ningun lado */ }
        else window.__imgs[key] = shot(uidc, esV ? 'v' : 'h');
        evs.push(ev);
      }
      return { id, name: nombre, groupId, evidences: evs, finalized: true, resultado: (extra && extra.res) || 'PASA', conclusion: 'Conclusión ficticia de la prueba: ' + LOREM + LOREM, finalizationDate: new Date(TS + 86400000).toISOString(), executor: 'Ejecutor de Muestra' };
    }
    const groups = [], tests = [];
    if (modo === 'escala') {
      const nT = Math.max(1, Math.round(N / 40));
      groups.push({ id: 'group_1_a', protocolId: 'proto1', name: 'Sección única', finalized: true, resultado: 'PASA', conclusion: 'Conclusión de carpeta ficticia. ' + LOREM });
      let rest = N;
      for (let t = 0; t < nT; t++) { const n = Math.min(40, rest); rest -= n; tests.push(mkTest('test_' + (t + 1) + '_x', 'Prueba de escala ' + (t + 1), 'group_1_a', n, { off: t })); }
    } else {
      groups.push({ id: 'group_1_a', protocolId: 'proto1', name: 'Control de acceso', finalized: true, resultado: 'PASA CON OBSERVACIONES', conclusion: 'Conclusión de carpeta ficticia. ' + LOREM });
      groups.push({ id: 'group_2_b', protocolId: 'proto1', name: 'Registro de lotes', finalized: !opts.enCurso, resultado: 'PASA', conclusion: 'Conclusión de carpeta ficticia. ' + LOREM });
      tests.push(mkTest('test_1_aaa', 'Inicio de sesión con usuario válido', 'group_1_a', 5, { largo: true, off: 0 }));
      tests.push(mkTest('test_2_bbb', opts.nombre2 || 'Bloqueo de cuenta tras intentos fallidos con un nombre de prueba largo', 'group_1_a', 4, { paso2: opts.faltaImagen ? 'falta' : 'sin', off: 2, res: 'PASA CON OBSERVACIONES' }));
      tests.push(mkTest('test_3_ccc', 'Alta de lote y verificación de estado', 'group_2_b', 6, { tabla: true, off: 1, res: 'NO PASA' }));
      if (opts.enCurso) tests[2].finalized = false;
    }
    const data = {
      version: '3.0', systemInfo: { nombreSistema: 'Sistema de Muestra LIMS-X', codigoSistema: 'LIMS-X' }, executor: 'Ejecutor de Muestra',
      protocols: [proto], groups, tests,
      projectData: { finalized: !opts.enCurso, conclusion: 'Conclusión final ficticia del proyecto. ' + LOREM + LOREM, resultado: 'PASA CON OBSERVACIONES' },
      lastSaved: new Date().toISOString()
    };
    localStorage.setItem('vscTestsData_v3', JSON.stringify(data));
    window.__docs = opts.docs ? [{ name: 'URS-MUESTRA-001.pdf', size: 123456, type: 'application/pdf' }, { name: 'Plan de validación.docx', size: 45678, type: 'application/vnd.docx' }] : [];
    window.__wm = opts.wm ? { text: 'BORRADOR', color: '#E74C3C', opacity: 0.10, bold: true, angle: -45, fontSize: 70 } : null;
    return { tests: tests.length, evidencias: tests.reduce((s, t) => s + t.evidences.length, 0) };
  }, { modo, N, opts, LOREM, DESC_LARGA_FIN, OPER_LARGA_FIN });
}

// Ejecuta una variante: 'evidencia' | 'prueba' | 'prueba3' | 'carpeta' | 'proyecto' (y 'escala' + opts.esc)
async function generar(page, modo, opts = {}) {
  await page.evaluate(() => { window.__out = null; window.__def = null; window.__defTxt = null; window.__alerts = []; window.__drp = []; });
  const rep = await page.evaluate(async ({ modo, opts }) => {
    let r;
    if (modo === 'evidencia') r = await exportEvidence(opts.ev || 1, opts.evTest || 'test_1_aaa');
    else if (modo === 'prueba') r = await exportTest('test_1_aaa');
    else if (modo === 'prueba3') r = await exportTest('test_3_ccc');
    else if (modo === 'carpeta') r = await exportFolder('group_1_a');
    else r = await exportProject();
    const t1 = performance.now();
    while (!window.__out && r !== false && performance.now() - t1 < 120000) await new Promise((x) => setTimeout(x, 100));
    if (!window.__out) return { ok: r, sinPdf: true, alerts: window.__alerts, drp: window.__drp };
    const b = window.__out.bytes;
    const b64 = await new Promise((rs) => { const fr = new FileReader(); fr.onload = () => rs(fr.result.split(',')[1]); fr.readAsDataURL(new Blob([b])); });
    return { ok: r, name: window.__out.name, b64, size: b.length, alerts: window.__alerts, drp: window.__drp };
  }, { modo, opts });
  const def = await page.evaluate(() => window.__defTxt);
  return { ...rep, docDef: def ? JSON.parse(def) : null };
}

// ---- lectura del PDF (poppler si esta disponible) ----
function bin(nombre) {
  for (const d of (process.env.PATH || '').split(path.delimiter)) {
    for (const ext of ['', '.exe']) { const p = path.join(d, nombre + ext); if (d && fs.existsSync(p) && fs.statSync(p).isFile()) return p; }
  }
  return null;
}
// pdftotext con -bbox (poppler). El de Git for Windows es xpdf y no lo tiene: se busca el hermano de pdftoppm.
function pdftotextPoppler() {
  const aca = bin('pdftotext');
  const hermano = bin('pdftoppm') ? path.join(path.dirname(bin('pdftoppm')), 'pdftotext.exe') : null;
  for (const e of [hermano, aca]) {
    if (!e || !fs.existsSync(e)) continue;
    try { execFileSync(e, ['-v'], { stdio: 'pipe' }); } catch (x) { /* -v sale con 99 en algunos builds */ }
    try { execFileSync(e, ['-bbox', '-l', '1', hermano === e ? e : e, '-'], { stdio: 'pipe' }); } catch (x) { const m = String(x.stderr || ''); if (/Usage/.test(m)) continue; return e; }
    return e;
  }
  return aca;
}
function textoPorPagina(pdfPath) {
  const exe = pdftotextPoppler();
  if (!exe) return null;
  const out = execFileSync(exe, ['-layout', '-enc', 'UTF-8', pdfPath, '-'], { encoding: 'utf8', maxBuffer: 1 << 28 });
  const pags = out.split('\f');
  if (pags.length && pags[pags.length - 1].trim() === '') pags.pop();
  return pags;
}
// Palabras con posicion (pdftotext -bbox): [{p, y0, y1, t}] y alto de pagina
function palabrasConPosicion(pdfPath) {
  const exe = pdftotextPoppler();
  if (!exe) return null;
  let out;
  try { out = execFileSync(exe, ['-bbox', '-enc', 'UTF-8', pdfPath, '-'], { encoding: 'utf8', maxBuffer: 1 << 28, stdio: ['ignore', 'pipe', 'pipe'] }); } catch (e) { return null; }
  const res = []; let p = 0, alto = 0;
  for (const l of out.split(/\r?\n/)) {
    let m = /<page width="([\d.]+)" height="([\d.]+)"/.exec(l);
    if (m) { p++; alto = parseFloat(m[2]); continue; }
    m = /<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*)<\/word>/.exec(l);
    if (m) res.push({ p, x0: +m[1], y0: +m[2], x1: +m[3], y1: +m[4], t: m[5], alto });
  }
  return res;
}

module.exports = { pdftotextPoppler, abrir, sembrar, generar, textoPorPagina, palabrasConPosicion, bin, DESC_LARGA_FIN, OPER_LARGA_FIN, SV };
