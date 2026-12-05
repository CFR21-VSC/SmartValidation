// Carpeta del proyecto (js/validation-suite/core/project-folder.js), en un Chromium headless sin servidor (origen falso https
// servido por page.route; IndexedDB real):
//   Z6: dos proyectos con el MISMO codigo de paquete no se pisan ni se mezclan en el ZIP; los registros viejos (sin proyecto) no se leen.
//   Z5: el SHA-256 publicado coincide con el del archivo extraido del ZIP (con crypto.subtle, con el respaldo del gestor y,
//       si no hay forma de calcularlo, se declara «huella no disponible»).
// Datos inventados.   Uso: node tests/docs/project-folder-zip.e2e.cjs
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { chromium, svDir } = require('../_playwright.cjs');
const JSZip = require(path.join(svDir, 'lib', 'jszip.min.js'));

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');

const ss = fs.readFileSync(path.join(svDir, 'js', 'storage-server.js'), 'utf8').replace(/\r\n/g, '\n');
const respaldoSrc = ss.slice(ss.indexOf('const _K256'), ss.indexOf('/** Tipo REAL por la firma')) + '\nreturn _sha256Js;';

const doc = (code, extra) => Object.assign({ type: 'URS', document: { code, version: '1.0', titleEs: 'Título ñandú' }, secciones: [{ a: 1, b: 'x' }], undef: undefined }, extra || {});

(async () => {
  const browser = await chromium.launch();
  const p = await (await browser.newContext()).newPage();
  await p.route('https://test.local/**', (r) => r.fulfill({ contentType: 'text/html', body: '<html><body></body></html>' }));
  const errores = []; p.on('pageerror', (e) => errores.push(String(e)));
  await p.goto('https://test.local/');
  await p.addScriptTag({ path: path.join(svDir, 'lib', 'jszip.min.js') });
  await p.evaluate(() => { window.__pid = null; window.ValidationSuite = { projects: { getActiveId: () => window.__pid } }; });
  await p.addScriptTag({ path: path.join(svDir, 'js', 'validation-suite', 'core', 'project-folder.js') });

  const zipDe = async (pid, pkg) => {
    const r = await p.evaluate(async ([pid, pkg]) => {
      window.__pid = pid;
      try {
        const x = await window.ValidationSuite.projectFolder.exportZip(pkg);
        const b = new Uint8Array(await x.blob.arrayBuffer()); let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
        return { ok: true, b64: btoa(s) };
      } catch (e) { return { ok: false, error: String(e.message || e) }; }
    }, [pid, pkg]);
    if (!r.ok) return r;
    const zip = await JSZip.loadAsync(Buffer.from(r.b64, 'base64'));
    return { ok: true, zip, manifest: JSON.parse(await zip.file('MANIFEST.json').async('string')) };
  };

  // ---- registro viejo (sin projectId ni prefijo), escrito directo en IndexedDB como lo dejaba la version anterior ----
  await p.evaluate(() => window.ValidationSuite.projectFolder.listAll('PKG1', 'x'));   // abre/crea la base (version actual)
  await p.evaluate(() => new Promise((res, rej) => {
    const rq = indexedDB.open('ProjectFolderDB');
    rq.onsuccess = () => { const db = rq.result; const tx = db.transaction('archivedDocs', 'readwrite');
      tx.objectStore('archivedDocs').put({ id: 'PKG1|URS|VIEJO|1.0', pkgCode: 'PKG1', type: 'URS', code: 'VIEJO', version: '1.0', content: { type: 'URS', document: { code: 'VIEJO' } }, hash: 'x', signedBy: 'a', signedAt: '2020-01-01', sizeBytes: 1 });
      tx.oncomplete = () => { db.close(); res(); }; tx.onerror = () => rej(tx.error); };
    rq.onerror = () => rej(rq.error);
  }));

  // ---- Z6 ----
  await p.evaluate(async (d) => { const F = window.ValidationSuite.projectFolder;
    window.__pid = 'PRJ-A'; await F.saveDoc('PKG1', d[0], 'Ana');
    window.__pid = 'PRJ-B'; await F.saveDoc('PKG1', d[1], 'Beto'); await F.saveDoc('', d[2], 'Beto'); }, [doc('URS-A1'), doc('URS-B1'), doc('URS-B2')]);
  const A = await zipDe('PRJ-A', 'PKG1'), B = await zipDe('PRJ-B', 'PKG1');
  ok(A.ok && A.manifest.entries.map((e) => e.code).join() === 'URS-A1', 'Z6: el ZIP del proyecto A trae solo sus documentos (' + (A.ok ? A.manifest.entries.map((e) => e.code) : A.error) + ')');
  ok(B.ok && B.manifest.entries.map((e) => e.code).join() === 'URS-B1', 'Z6: el ZIP del proyecto B (mismo codigo de paquete) no trae los de A ni los viejos (' + (B.ok ? B.manifest.entries.map((e) => e.code) : B.error) + ')');
  const todosB = await p.evaluate(async () => { window.__pid = 'PRJ-B'; return (await window.ValidationSuite.projectFolder.listAll()).map((e) => e.code).sort(); });
  ok(todosB.join() === 'URS-B1,URS-B2', 'Z6: listAll() sin codigo de paquete devuelve solo lo del proyecto activo (' + todosB + ')');
  const sinProy = await p.evaluate(async () => { window.__pid = null; return (await window.ValidationSuite.projectFolder.listAll()).length; });
  ok(sinProy === 0, 'Z6: sin proyecto activo, listAll() no devuelve nada');
  const ajeno = await p.evaluate(async () => { const F = window.ValidationSuite.projectFolder; window.__pid = 'PRJ-B';
    const e = await F.getEntry('PKG1|URS|VIEJO|1.0'); await F.deleteEntry('PKG1|URS|VIEJO|1.0'); await F.deleteEntry('PRJ-A|PKG1|URS|URS-A1|1.0');
    return { get: e, quedan: await new Promise((r) => { const rq = indexedDB.open('ProjectFolderDB'); rq.onsuccess = () => { const q = rq.result.transaction('archivedDocs').objectStore('archivedDocs').getAllKeys(); q.onsuccess = () => r(q.result); }; }) }; });
  ok(ajeno.get === null && ajeno.quedan.includes('PKG1|URS|VIEJO|1.0') && ajeno.quedan.includes('PRJ-A|PKG1|URS|URS-A1|1.0'), 'Z6: getEntry/deleteEntry no tocan registros de otro proyecto ni los viejos (siguen en la base)');

  // ---- Z5 ----
  const verificar = async (etiqueta, z) => {
    let bien = 0, total = 0;
    for (const e of z.manifest.entries.filter((x) => !x.kind)) {
      total++;
      const arch = await z.zip.file(e.paths.document).async('nodebuffer');
      const firma = JSON.parse(await z.zip.file(e.paths.signature).async('string'));
      if (firma.hash_sha256 && sha(arch) === firma.hash_sha256 && e.hash === firma.hash_sha256) bien++;
    }
    ok(total > 0 && bien === total, `Z5: ${etiqueta}: el SHA-256 del archivo extraido coincide con el publicado (${bien} de ${total})`);
  };
  await verificar('con crypto.subtle', await zipDe('PRJ-B', 'PKG1'));
  // archivo viejo adjunto: la huella es la de los bytes
  await p.evaluate(async () => { window.__pid = 'PRJ-B'; await window.ValidationSuite.projectFolder.attachBlob('PKG1', new Blob([new Uint8Array([1, 2, 3, 250, 251])], { type: 'application/pdf' }), { fileName: 'libro.pdf', type: 'LIBRO-PDF', code: 'L1', version: 'v1' }); });
  {
    const z = await zipDe('PRJ-B', 'PKG1');
    const adj = z.manifest.entries.find((e) => e.kind === 'attachment');
    const bytes = await z.zip.file(adj.paths.attachment).async('nodebuffer');
    ok(adj && adj.hash === sha(bytes), 'Z5: la huella del adjunto es el SHA-256 de sus bytes');
  }
  // sin crypto.subtle: con el SHA-256 de respaldo del gestor
  await p.evaluate((src) => { Object.defineProperty(window, 'crypto', { value: {}, configurable: true }); window.VS = { Storage: { sha256Bytes: async (u8) => (new Function(src))()(u8) } }; }, respaldoSrc);
  await verificar('sin crypto.subtle, con el SHA-256 de respaldo', await zipDe('PRJ-B', 'PKG1'));
  // sin nada
  await p.evaluate(() => { window.VS = {}; });
  {
    const z = await zipDe('PRJ-B', 'PKG1');
    const e = z.manifest.entries.find((x) => !x.kind);
    const firma = JSON.parse(await z.zip.file(e.paths.signature).async('string'));
    const readme = await z.zip.file('README.txt').async('string');
    ok(firma.hash_sha256 === null && /huella no disponible/i.test(firma.huella_estado) && /huella no disponible/i.test(readme), 'Z5: sin forma de calcular el SHA-256 se declara «huella no disponible» (firma y README)');
  }
  ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ': ' + errores[0] : ''));
  await browser.close();
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(2); });
