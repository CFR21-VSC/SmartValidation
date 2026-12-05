// Tomo III (js/validation-suite/core/tomo-iii.js): el ZIP trae TODO lo que el manifest lista, las evidencias sin imagen se
// declaran como omitidas, el README dice la verdad y las huellas se pueden recalcular sobre los archivos extraidos.
// Sin servidor ni navegador (modulo cargado en vm; el SHA-256 de respaldo se extrae de js/storage-server.js). Datos inventados.
// Uso: node tests/docs/tomo-iii-zip.test.cjs
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const crypto = require('crypto');
const RAIZ = path.resolve(__dirname, '..', '..');
const JSZip = require(path.join(RAIZ, 'lib', 'jszip.min.js'));
const C = require(path.join(RAIZ, 'js', 'validation-suite', 'core', 'aex-custodia.js'));

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');

const src = fs.readFileSync(path.join(RAIZ, 'js', 'validation-suite', 'core', 'tomo-iii.js'), 'utf8');
// SHA-256 de respaldo REAL del gestor (storage-server.js): el tramo entre _K256 y la deteccion de tipo por firma.
const ss = fs.readFileSync(path.join(RAIZ, 'js', 'storage-server.js'), 'utf8').replace(/\r\n/g, '\n');
const a = ss.indexOf('const _K256'), b = ss.indexOf('/** Tipo REAL por la firma');
const respaldo = (() => {
  const g = { crypto: undefined };
  vm.runInNewContext(ss.slice(a, b) + '\nthis.f = _sha256Js;', g);
  return async (u8) => g.f(u8);
})();
const exponeRespaldo = /sha256Bytes\s*=\s*_sha256Bytes|sha256Bytes\s*:\s*_sha256Bytes/.test(ss);

// Motor comun de documentos (los mismos scripts que carga el gestor), dentro del vm: lo usa el registro PDF del Tomo III.
const MOTOR = ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/tomo-iii-registro.js']
  .map((r) => path.join(RAIZ, 'js', 'validation-suite', r));
// pdfMake de mentira: guarda la definicion que recibe y devuelve un «PDF» de bytes fijos (el dibujo real se prueba mas abajo, en Chromium)
function pdfMakeFalso(registro) {
  return { createPdf(dd) { registro.dd = dd; return { getBlob(cb) { cb(Buffer.from('%PDF-falso')); } }; } };
}
function textosDe(nodo, out) {
  out = out || [];
  if (nodo == null) return out;
  if (typeof nodo === 'string') { out.push(nodo); return out; }
  if (Array.isArray(nodo)) { nodo.forEach((n) => textosDe(n, out)); return out; }
  if (typeof nodo === 'object') { if (nodo.text != null) textosDe(nodo.text, out); ['stack', 'columns', 'ul', 'ol'].forEach((k) => nodo[k] && textosDe(nodo[k], out)); if (nodo.table) nodo.table.body.forEach((f) => f.forEach((c) => textosDe(c, out))); }
  return out;
}

function cargar({ subtle, conRespaldo, pdfMake, motor }) {
  const win = { crypto: subtle ? crypto.webcrypto : undefined, ValidationSuite: { aexCustodia: C } };
  if (conRespaldo) win.VS = { Storage: { sha256Bytes: respaldo } };
  if (pdfMake) win.pdfMake = pdfMake;
  const ctx = { window: win, JSZip, Blob, URL, console: { warn() {}, log() {}, error() {} }, atob: (s) => Buffer.from(s, 'base64').toString('binary'), btoa: (s) => Buffer.from(s, 'binary').toString('base64'), TextEncoder, Uint8Array, Promise, Date, JSON, Math, String, Array, Object, decodeURIComponent, unescape, encodeURIComponent, setTimeout, pdfMake: pdfMake, document: { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } } };
  vm.createContext(ctx);
  if (motor) MOTOR.forEach((f) => vm.runInContext(fs.readFileSync(f, 'utf8'), ctx));
  vm.runInContext(src, ctx);
  return { VS: win.ValidationSuite, ctx };
}

const img = (n) => 'data:image/png;base64,' + Buffer.from('contenido-inventado-' + n).toString('base64');
const evi = (n, extra) => Object.assign({ descripcion: 'Captura', image: img(n), timestamp: '2026-01-01T10:00:00Z' }, extra || {});
function aex(tests) {
  return { type: 'AEX', data: { package: { code: 'PKG-T', systemName: 'Sistema inventado' }, document: { code: 'AEX-001' }, secciones: [{ tipo: 'aex-registro-tc', tests }] } };
}
const tests = () => [
  { tcId: 'TC-OQ-001', titulo: 'Primero', evidencias: [evi(1), evi(2)] },
  { tcId: 'TC-OQ-001', titulo: 'Repetido', evidencias: [evi(3), evi(4)] },
  { titulo: 'Sin codigo A', evidencias: [evi(5)] },
  { titulo: 'Sin codigo B', evidencias: [evi(6)] },
  { tcId: 'TC-OQ-009', titulo: 'Con huecos', evidencias: [evi(7), { descripcion: 'Sin imagen', image: null }, { descripcion: 'Imagen rota', image: 'no-es-una-imagen' }] }
];

(async () => {
  // ---------- Z3 + Z4: rutas unicas, omitidas, README ----------
  {
    const { VS } = cargar({ subtle: true, pdfMake: {} });     // pdfMake sin createPdf/tema: el indice PDF falla a proposito
    const r = await VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    const archivos = Object.keys(zip.files).filter((n) => /^evidencias\/.+\.(png|jpg|svg|gif|webp|bin)$/.test(n));
    const lista = [];
    r.manifest.anexos.forEach((x) => x.tests.forEach((t) => t.evidencias.forEach((e) => lista.push(e.zipPath))));
    ok(lista.length === 7, `Z3: el manifest lista las 7 evidencias con imagen (lista ${lista.length})`);
    ok(archivos.length === lista.length, `Z3: el ZIP trae un archivo por cada evidencia del manifest (${archivos.length} de ${lista.length}; nada se sobrescribe)`);
    ok(new Set(lista.map((p) => p.toLowerCase())).size === lista.length, 'Z3: las rutas del manifest son todas distintas');
    ok(lista.every((p) => zip.file(p)), 'Z3: cada ruta del manifest existe en el ZIP');
    ok(!/TC-UNK/.test(lista.join()), 'Z3: ninguna prueba sin codigo cae en «TC-UNK»');
    ok(lista.some((p) => /\/TEST-/.test(p)), 'Z3: las pruebas sin codigo usan el codigo de reserva «TEST-...»');
    const om = r.manifest.omitidas;
    ok(Array.isArray(om) && om.length === 2 && om.every((o) => o.motivo && o.tcId), 'Z4: el manifest trae omitidas[] con las 2 evidencias sin imagen utilizable y su motivo');
    ok(r.manifest.stats.totalOmitidas === 2 && r.manifest.stats.totalEvidencias === 7, 'Z4: las estadisticas separan incluidas (7) y omitidas (2)');
    ok(!zip.file('README.txt'), 'Z4: ya no hay README.txt de texto plano');
    const leeme = await zip.file('LEEME.txt').async('string');
    ok(!/inventario completo/i.test(leeme), 'Z4: el LEEME no promete un «inventario completo»');
    ok(leeme.trim().split('\n').length === 3, 'Z4: el LEEME tiene tres lineas');
    ok(!zip.file('INDICE_IMAGENES.pdf') && !Object.keys(zip.files).some((n) => /INDICE/i.test(n)), 'Z4: el ZIP ya no trae INDICE_IMAGENES.pdf');
    ok(r.manifest.indicePdf && r.manifest.indicePdf.generado === false && /retirado/.test(r.manifest.indicePdf.motivo), 'Z4: el manifest declara el indice como retirado (campo que aun lee la vista previa del libro)');
    ok(r.manifest.registroPdf && r.manifest.registroPdf.generado === false && r.manifest.registroPdf.motivo && !zip.file('Tomo_III_Registro_de_evidencias.pdf'), 'Z4: si el PDF de registro no se puede generar, el ZIP sale igual y el manifest lo declara con su motivo');
    ok(/NO se gener\S* Tomo_III_Registro_de_evidencias\.pdf/.test(leeme) && /MANIFEST\.json/.test(leeme), 'Z4: el LEEME dice que el PDF no se genero y remite a MANIFEST.json');
  }

  // ---------- Z6: el PDF de registro (formato comun) ----------
  {
    const reg = {};
    const { VS } = cargar({ subtle: true, pdfMake: pdfMakeFalso(reg), motor: true });
    const r = await VS.tomoIII.generate([aex(tests())], { onProgress() {}, generadoPor: 'Persona de Prueba' });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    ok(!!zip.file('Tomo_III_Registro_de_evidencias.pdf') && r.manifest.registroPdf.generado === true, 'Z6: el ZIP trae Tomo_III_Registro_de_evidencias.pdf');
    ok(!zip.file('README.txt') && !!zip.file('LEEME.txt') && !!zip.file('MANIFEST.json'), 'Z6: LEEME.txt y MANIFEST.json se conservan; README.txt no existe');
    const leeme = await zip.file('LEEME.txt').async('string');
    ok(/Tomo_III_Registro_de_evidencias\.pdf/.test(leeme) && !/inventario completo/i.test(leeme), 'Z6: el LEEME remite al PDF');
    const dd = reg.dd || { content: [] };
    const texto = textosDe(dd.content).join('\n');
    const manifest = JSON.parse(await zip.file('MANIFEST.json').async('string'));
    let sinRuta = 0, sinHuella = 0, n = 0;
    manifest.anexos.forEach((x) => x.tests.forEach((t) => t.evidencias.forEach((e) => { n++; if (!e.zipPath || !e.sha256) sinRuta++; if (texto.includes(e.zipPath)) sinHuella++; })));
    ok(n === 7 && sinRuta === 0, `Z6: el manifest sigue trayendo cada ruta con su huella (${n} archivos)`);
    ok(sinHuella === 0, `Z6: el PDF NO lleva la tabla completa de archivos (rutas repetidas del manifest: ${sinHuella})`);
    ok(!/ARCHIVOS POR CASO DE PRUEBA/.test(texto), 'Z6: el PDF ya no tiene la seccion «Archivos por caso de prueba»');
    ok(manifest.anexos.every((x) => x.tests.every((t) => t.evidencias.every((e) => !texto.includes(e.sha256)))), 'Z6: el PDF no repite los SHA-256 de los archivos que coinciden');
    ok(/RESUMEN EN N[UÚ]MEROS/.test(texto) && /AEX-001/.test(texto) && /MANIFEST\.json/.test(texto) && /inventario del anexo de evidencias \(AEX-001\)/.test(texto), 'Z6: el PDF trae el resumen, nombra el AEX y remite a MANIFEST.json y al inventario del anexo');
    ok(/HUELLAS QUE NO COINCIDEN/.test(texto) && /Ninguna\./.test(texto), 'Z6: sin huellas que difieran, esa seccion dice «Ninguna»');
    ok(/EVIDENCIAS NO INCLUIDAS/.test(texto) && /Sin imagen/.test(texto) && /Imagen rota/.test(texto) && /no tiene imagen guardada/.test(texto) && /no est[aá] en un formato reconocido/.test(texto), 'Z6: el PDF lista las 2 omitidas con su motivo');
    ok(/QU[EÉ] ES ESTE PAQUETE/.test(texto) && /C[OÓ]MO VERIFICAR UNA HUELLA/.test(texto) && /Get-FileHash/.test(texto) && /sha256sum/.test(texto), 'Z6: el PDF trae que es el paquete y como verificar una huella');
    ok(!/undefined|NaN|Invalid Date|\[object/.test(texto), 'Z6: el PDF no tiene «undefined», «NaN», «Invalid Date» ni «[object»');
    const cc = textosDe(dd.content).join(' ');
    ok(/Persona de Prueba/.test(cc) && /CONTROL DE CAMBIOS/i.test(cc) && /MATRIZ DE APROBACIONES/i.test(cc), 'Z6: la pagina 2 (control de cambios y matriz) dice quien lo genero');
    ok(/Tomo III/i.test(cc) && /Registro de evidencias originales/i.test(cc), 'Z6: la portada se titula «Tomo III · Registro de evidencias originales»');
    ok(dd.pageMargins && JSON.stringify(dd.pageMargins) === JSON.stringify(VS.tema.pagina.margenes) && typeof dd.header === 'function' && typeof dd.footer === 'function', 'Z6: el PDF usa los margenes, el encabezado y el pie del tema');
    // sin quien lo genero: «No informado», nunca un nombre inventado
    const reg2 = {};
    const c2 = cargar({ subtle: true, pdfMake: pdfMakeFalso(reg2), motor: true });
    await c2.VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    ok(/No informado/.test(textosDe(reg2.dd.content).join(' ')), 'Z6: sin dato de quien lo genero, el PDF dice «No informado»');
    // sin omitidas: «Ninguna»
    const reg3 = {};
    const c3 = cargar({ subtle: true, pdfMake: pdfMakeFalso(reg3), motor: true });
    await c3.VS.tomoIII.generate([aex([{ tcId: 'TC-OQ-001', titulo: 'Solo', evidencias: [evi(1)] }])], { onProgress() {} });
    ok(/Ninguna\./.test(textosDe(reg3.dd.content).join(' ')), 'Z6: sin evidencias omitidas, la seccion dice «Ninguna»');
    // una huella que difiere: el PDF la lista con ruta y ambas huellas
    const reg4 = {};
    const c5 = cargar({ subtle: true, pdfMake: pdfMakeFalso(reg4), motor: true });
    const ajena = 'f'.repeat(64);
    const r5 = await c5.VS.tomoIII.generate([aex([{ tcId: 'TC-OQ-001', titulo: 'Solo', evidencias: [evi(1, { hash: ajena }), evi(2, { hash: sha(Buffer.from('contenido-inventado-2')) })] }])], { onProgress() {} });
    const t5 = textosDe(reg4.dd.content).join('\n');
    const e51 = r5.manifest.anexos[0].tests[0].evidencias;
    ok(t5.includes(e51[0].zipPath) && t5.includes(e51[0].sha256) && t5.includes(ajena), 'Z6: la huella que difiere se lista con su ruta, la calculada y la registrada');
    ok(!t5.includes(e51[1].zipPath) && !t5.includes(e51[1].sha256), 'Z6: la huella que coincide no se lista');
  }

  // ---------- Z8: imagenes en STORE (ya vienen comprimidas), texto con DEFLATE; contenido y huellas intactos ----------
  {
    const { VS } = cargar({ subtle: true, pdfMake: {} });
    const r = await VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    const metodo = (n) => zip.files[n] && zip.files[n]._data && zip.files[n]._data.compression && zip.files[n]._data.compression.magic;
    const rutas = [];
    r.manifest.anexos.forEach((x) => x.tests.forEach((t) => t.evidencias.forEach((e) => rutas.push(e))));
    ok(rutas.length === 7 && rutas.every((e) => metodo(e.zipPath) === '\x00\x00'), 'Z8: las 7 imagenes del ZIP van en STORE (sin DEFLATE)');
    ok(metodo('MANIFEST.json') === '\x08\x00', 'Z8: el MANIFEST.json sigue con DEFLATE');
    let iguales = 0;
    for (const e of rutas) {
      const n = Number(Buffer.from((await zip.file(e.zipPath).async('nodebuffer'))).toString().replace('contenido-inventado-', ''));
      if (Buffer.compare(await zip.file(e.zipPath).async('nodebuffer'), Buffer.from('contenido-inventado-' + n)) === 0 && e.sha256 === sha(Buffer.from('contenido-inventado-' + n))) iguales++;
    }
    ok(iguales === 7, `Z8: bytes y huella de cada imagen son los de siempre (${iguales} de 7)`);
  }

  // ---------- Z9: sin indice visual ni miniaturas ----------
  {
    const pdfs = [];
    const falso = { createPdf(dd) { pdfs.push(dd); return { getBlob(cb) { cb(Buffer.from('%PDF-falso')); } }; } };
    const A = cargar({ subtle: true, pdfMake: falso, motor: true });
    let pedidas = 0;
    A.ctx.window.miniaturaDeEvidencia = async () => { pedidas++; return 'data:image/jpeg;base64,TUlOSQ=='; };
    const r = await A.VS.tomoIII.generate([aex(tests())], { onProgress() {}, includeIndexPdf: true });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    ok(pdfs.length === 1, `Z9: se dibuja un solo PDF (el registro); no hay indice visual (${pdfs.length})`);
    ok(pedidas === 0, 'Z9: no se piden miniaturas de las imagenes');
    ok(!zip.file('INDICE_IMAGENES.pdf'), 'Z9: ni con includeIndexPdf el ZIP trae INDICE_IMAGENES.pdf');
    const tieneImagen = (n) => Array.isArray(n) ? n.some(tieneImagen) : (n && typeof n === 'object' ? (typeof n.image === 'string' || Object.keys(n).some((k) => tieneImagen(n[k]))) : false);
    ok(!tieneImagen(pdfs[0].content), 'Z9: el registro no incrusta imagenes');
  }

  // ---------- Z5: huellas verificables ----------
  for (const caso of [{ n: 'con crypto.subtle', subtle: true }, { n: 'sin crypto.subtle y con el SHA-256 de respaldo del gestor', subtle: false, conRespaldo: true }]) {
    const { VS } = cargar(Object.assign({}, caso));
    const r = await VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    let bien = 0, total = 0;
    for (const x of r.manifest.anexos) for (const t of x.tests) for (const e of t.evidencias) {
      total++;
      const f = zip.file(e.zipPath);
      if (f && e.sha256 && sha(await f.async('nodebuffer')) === e.sha256) bien++;
    }
    ok(total === 7 && bien === total, `Z5: ${caso.n}: el SHA-256 de cada archivo extraido coincide con el del manifest (${bien} de ${total})`);
  }
  {
    const { VS } = cargar({ subtle: false, conRespaldo: false });
    const r = await VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    const zip = await JSZip.loadAsync(Buffer.from(await r.blob.arrayBuffer()));
    const e = r.manifest.anexos[0].tests[0].evidencias[0];
    const reg = {};
    const c4 = cargar({ subtle: false, conRespaldo: false, pdfMake: pdfMakeFalso(reg), motor: true });
    await c4.VS.tomoIII.generate([aex(tests())], { onProgress() {} });
    const textoPdf = textosDe(reg.dd.content).join(' ');
    ok(e.sha256 === null && /huella no disponible/i.test(JSON.stringify(e)) && /no disponible/i.test(textoPdf) && /No disponible en 7 de 7/.test(textoPdf), 'Z5: sin forma de calcular el SHA-256 se declara «huella no disponible» (manifest y PDF de registro), no un null mudo');
  }
  ok(exponeRespaldo, 'Z5: storage-server.js expone el SHA-256 de respaldo (VS.Storage.sha256Bytes)');
  // ---------- Z7: el PDF REAL (pdfMake en Chromium): el texto extraido trae cada ruta y cada SHA-256 ----------
  {
    const M = require('./_motor-pdf.cjs');
    const E = require('./_informe-evidencias-base.cjs');
    const zlib = require('zlib');
    const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
    const crc = (b) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
    const trozo = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([l, td, c]); };
    const png = (w, h, k) => {
      const fila = Buffer.alloc(1 + w * 3); for (let x = 0; x < w; x++) { fila[1 + x * 3] = (k * 37) & 255; fila[2 + x * 3] = (k * 91 + x) & 255; fila[3 + x * 3] = 180; }
      const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
      return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), trozo('IHDR', ihdr), trozo('IDAT', zlib.deflateSync(Buffer.concat(Array.from({ length: h }, () => fila)))), trozo('IEND', Buffer.alloc(0))]);
    };
    const durl = (k, w, h) => 'data:image/png;base64,' + png(w || 96, h || 54, k).toString('base64');
    const mk = (k, desc, extra) => Object.assign({ descripcion: desc, image: durl(k), timestamp: '2026-12-01T10:00:00Z', ejecutor: 'Ejecutor de prueba' }, extra || {});
    const anexos = [
      { type: 'AEX', data: { package: { code: 'DEMO-001', systemName: 'Sistema de demostración', systemVersion: '1.0', client: 'Organización de demostración', consultant: 'DRP Assurance' }, document: { code: 'AEX-DEMO-001', titleEs: 'Anexo de evidencias' }, secciones: [{ tipo: 'aex-registro-tc', tests: [
        { tcId: 'TC-IQ-001', titulo: 'Verificación de la instalación', evidencias: [mk(1, 'Pantalla de inicio', { hash: 'a'.repeat(64) }), mk(2, 'Versión instalada', { hash: crypto.createHash('sha256').update(png(96, 54, 2)).digest('hex') })] },
        { tcId: 'TC-OQ-001', titulo: 'Alta de un registro', evidencias: [mk(3, 'Formulario completo'), mk(4, 'Registro guardado'), { descripcion: 'Captura pendiente de subir', image: null }] },
        { titulo: 'Caso sin código asignado', evidencias: [mk(5, 'Mensaje de error controlado')] }
      ] }] } },
      { type: 'AEX', data: { package: { code: 'DEMO-001' }, document: { code: 'AEX-DEMO-002', titleEs: 'Anexo de evidencias 2' }, secciones: [{ tipo: 'aex-registro-tc', tests: [
        { tcId: 'TC-PQ-001', titulo: 'Desempeño con carga normal', evidencias: [mk(6, 'Tiempo de respuesta'), mk(7, 'Informe exportado'), { descripcion: 'Archivo dañado', image: 'no-es-una-imagen' }] }
      ] }] } }
    ];
    const m = await M.abrir();
    try {
      for (const f of [path.join(RAIZ, 'lib', 'jszip.min.js'), path.join(RAIZ, 'js', 'validation-suite', 'core', 'aex-custodia.js'), path.join(RAIZ, 'js', 'validation-suite', 'templates', 'tomo-iii-registro.js'), path.join(RAIZ, 'js', 'validation-suite', 'core', 'tomo-iii.js')]) await m.page.addScriptTag({ path: f });
      // La pagina en blanco no es un contexto seguro (sin crypto.subtle): el SHA-256 de respaldo del gestor se sustituye por el de node
      await m.page.exposeFunction('__shaNode', (b64) => sha(Buffer.from(b64, 'base64')));
      const r = await m.page.evaluate(async (docs) => {
        try {
          window.VS = { Storage: { sha256Bytes: async (u8) => { let b = ''; for (let i = 0; i < u8.length; i++) b += String.fromCharCode(u8[i]); return window.__shaNode(btoa(b)); } } };
          window.ValidationSuite.templateBase.setLogoDataUrl(null);
          const res = await window.ValidationSuite.tomoIII.generate(docs, { onProgress() {}, generadoPor: 'Persona de Prueba' });
          return { ok: true, bytes: Array.from(new Uint8Array(await res.blob.arrayBuffer())) };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, anexos);
      ok(r.ok, 'Z7: el Tomo III se genera en el navegador con el PDF real' + (r.ok ? '' : ': ' + r.error));
      if (r.ok) {
        const zip = await JSZip.loadAsync(Buffer.from(r.bytes));
        const manifest = JSON.parse(await zip.file('MANIFEST.json').async('string'));
        const pdf = zip.file('Tomo_III_Registro_de_evidencias.pdf');
        ok(!!pdf && manifest.registroPdf.generado === true && !zip.file('README.txt'), 'Z7: el ZIP trae el PDF de registro y ya no trae README.txt');
        const tmp = fs.mkdtempSync(path.join(require('os').tmpdir(), 'sv_t3_'));
        if (pdf) {
          const archivo = path.join(tmp, 'registro.pdf');
          fs.writeFileSync(archivo, await pdf.async('nodebuffer'));
          if (process.env.MUESTRA_DIR) {
            fs.mkdirSync(process.env.MUESTRA_DIR, { recursive: true });
            fs.copyFileSync(archivo, path.join(process.env.MUESTRA_DIR, 'Tomo_III_Registro_de_evidencias.pdf'));
            if (zip.file('INDICE_IMAGENES.pdf')) fs.writeFileSync(path.join(process.env.MUESTRA_DIR, 'INDICE_IMAGENES.pdf'), await zip.file('INDICE_IMAGENES.pdf').async('nodebuffer'));
            fs.writeFileSync(path.join(process.env.MUESTRA_DIR, 'LEEME.txt'), await zip.file('LEEME.txt').async('string'));
          }
          const pags = E.textoPorPagina(archivo);
          if (!pags) console.log('INFO Z7: sin pdftotext; no se comprueba el texto del PDF real');
          else {
            const todo = pags.join('\n').replace(/\s+/g, '');
            const dif = manifest.anexos[0].tests[0].evidencias[0];
            const resto = [];
            manifest.anexos.forEach((x) => x.tests.forEach((t) => t.evidencias.forEach((e) => { if (e !== dif) resto.push(e); })));
            ok(todo.includes(dif.zipPath.replace(/\s+/g, '')) && todo.includes(dif.sha256) && todo.includes('a'.repeat(64)), 'Z7: el PDF real lista la huella que difiere con su ruta y ambas huellas');
            ok(resto.length === 6 && resto.every((e) => !todo.includes(e.sha256) && !todo.includes(e.zipPath.replace(/\s+/g, ''))), 'Z7: el PDF real NO repite ruta ni SHA-256 de los otros 6 archivos');
            ok(manifest.anexos.every((x) => x.tests.every((t) => t.evidencias.every((e) => e.zipPath && e.sha256))), 'Z7: el manifest conserva ruta y huella de los 7 archivos');
            ok(pags.length <= 4, `Z7: el registro es corto: portada, pagina 2 y hasta 2 hojas de contenido (${pags.length} paginas)`);
            const t2 = pags[1] || '';
            ok(/CONTROL DE CAMBIOS/.test(t2) && /MATRIZ DE APROBACIONES/.test(t2) && /Persona de Prueba/.test(t2), 'Z7: la pagina 2 trae control de cambios y matriz con quien lo genero');
            ok(/ES ESTE PAQUETE/.test(pags.join('\n')) && /EVIDENCIAS NO INCLUIDAS/.test(pags.join('\n')) && /Archivo da/.test(pags.join('\n')) && /MO VERIFICAR UNA HUELLA/.test(pags.join('\n')), 'Z7: el PDF real trae que es el paquete, omitidas (con su descripcion) y como verificar');
            ok(!/undefined|NaN|Invalid Date/.test(pags.join('\n')), 'Z7: el PDF real no tiene «undefined», «NaN» ni «Invalid Date»');
          }
        }
        fs.rmSync(tmp, { recursive: true, force: true });
      }
      ok(m.errores.length === 0, 'Z7: sin errores de pagina' + (m.errores.length ? ': ' + m.errores.join(' | ') : ''));
    } finally { await m.cerrar(); }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(2); });
