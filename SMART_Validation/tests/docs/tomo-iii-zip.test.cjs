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

function cargar({ subtle, conRespaldo, pdfMake }) {
  const win = { crypto: subtle ? crypto.webcrypto : undefined, ValidationSuite: { aexCustodia: C } };
  if (conRespaldo) win.VS = { Storage: { sha256Bytes: respaldo } };
  if (pdfMake) win.pdfMake = pdfMake;
  const ctx = { window: win, JSZip, Blob, URL, console: { warn() {}, log() {}, error() {} }, atob: (s) => Buffer.from(s, 'base64').toString('binary'), btoa: (s) => Buffer.from(s, 'binary').toString('base64'), TextEncoder, Uint8Array, Promise, Date, JSON, Math, String, Array, Object, decodeURIComponent, unescape, encodeURIComponent, setTimeout, pdfMake: pdfMake, document: { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } } };
  vm.createContext(ctx);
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
    const readme = await zip.file('README.txt').async('string');
    ok(!/inventario completo/i.test(readme), 'Z4: el README ya no promete un «inventario completo»');
    ok(/omitidas?\D+2/i.test(readme) && /incluidas?\D+7/i.test(readme), 'Z4: el README dice cuantas evidencias se incluyeron (7) y cuantas se omitieron (2)');
    ok(r.manifest.indicePdf && r.manifest.indicePdf.generado === false && !zip.file('INDICE_IMAGENES.pdf'), 'Z4: el manifest declara que el indice PDF NO se genero');
    ok(/NO se gener\S* INDICE_IMAGENES\.pdf/.test(readme) && !/INDICE_IMAGENES\.pdf\s+\(índice visual/.test(readme), 'Z4: el README dice que INDICE_IMAGENES.pdf no se genero y no lo lista como presente');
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
    const readme = await zip.file('README.txt').async('string');
    ok(e.sha256 === null && /huella no disponible/i.test(JSON.stringify(e)) && /huella no disponible/i.test(readme), 'Z5: sin forma de calcular el SHA-256 se declara «huella no disponible» (manifest y README), no un null mudo');
  }
  ok(exponeRespaldo, 'Z5: storage-server.js expone el SHA-256 de respaldo (VS.Storage.sha256Bytes)');
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(2); });
