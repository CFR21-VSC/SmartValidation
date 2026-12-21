// Un URS y un HLRA armados por los redactores (JSON que escribe tests/test_redactor_numeracion_documentos.py) en la pantalla Documentos y en el
// editor clasico: la lista los muestra, "Abrir" los carga sin error, la vista documento tiene una caja por seccion sin tipos desconocidos, el mapa
// lateral numera como el PDF y la vista previa genera un PDF real. Servidor aislado en 13150-13199 (base y datos temporales), datos inventados;
// un solo navegador, que se cierra siempre. Con SV_PDF_DIR deja los PDF del renderer real en esa carpeta (no se commitean).
process.env.SV_PUERTO_BASE = process.env.SV_PUERTO_BASE || '13150';
const fs = require('fs'), os = require('os'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');
const N = require('./_numeracion.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const rutaUrs = process.argv[2] || path.join(os.tmpdir(), 'sv_urs_numeracion.json');
const rutaHlra = process.argv[3] || path.join(os.tmpdir(), 'sv_hlra_numeracion.json');
const urs = JSON.parse(fs.readFileSync(rutaUrs, 'utf8')).gamp4_completo;
const rutaFrs = process.argv[4] || path.join(os.tmpdir(), 'sv_frs_numeracion.json');
const hlra = JSON.parse(fs.readFileSync(rutaHlra, 'utf8')).tres_brechas;
const frs = JSON.parse(fs.readFileSync(rutaFrs, 'utf8')).gamp4_completo;
const T0 = Math.floor(Date.now() / 1000) - 86400;

(async () => {
  let s1 = null, browser = null;
  try {
    s1 = await A.arrancar({ conFirmas: false });
    const { base } = s1;
    ok(s1.port >= 13150 && s1.port <= 13199, 'servidor aislado en el rango 13150-13199: ' + s1.port);
    const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Proyecto de prueba', system_name: 'LIMS Aurora', cliente: 'Cliente de prueba', gamp_category: '4' }) });
    const id = (await r.json()).id;
    const snap = { version: '3.0', systemInfo: { systemName: 'LIMS Aurora' }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
    await fetch(base + '/api/projects/' + id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ snapshot: snap, projectName: 'Proyecto de prueba', baseRev: 0 }) });
    A.sembrar(s1.dbPath, { projects: [], docs: [
      { p: id, t: 'HLRA', code: hlra.document.code, title: hlra.document.titleEs, rev: 1, at: T0 - 2000, json: hlra },
      { p: id, t: 'URS', code: urs.document.code, title: urs.document.titleEs, rev: 1, at: T0 - 1000, json: urs },
      { p: id, t: 'FRS', code: frs.document.code, title: frs.document.titleEs, rev: 1, at: T0, json: frs }] });

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    const fila = (c) => p.locator('table.sv-tabla tbody tr', { has: p.locator('th', { hasText: new RegExp('^\\s*' + c + '\\s*$') }) });
    const marco = () => p.frames().find((f) => f !== p.mainFrame());
    await p.goto(base + '/#proyecto/' + id + '/documentos', { waitUntil: 'domcontentloaded' });
    await p.locator('table.sv-tabla tbody tr').first().waitFor({ timeout: 15000 });
    ok(await p.locator('table.sv-tabla tbody tr').count() === 3, '(lista) la pantalla Documentos muestra los 3 documentos armados por los redactores');

    for (const [doc, tipo] of [[urs, 'URS'], [hlra, 'HLRA'], [frs, 'FRS']]) {
      const codigo = doc.document.code;
      await fila(codigo).getByRole('button', { name: 'Abrir' }).click();
      await marco() || await p.waitForFunction(() => document.querySelector('iframe'), null, { timeout: 60000 });
      await marco().waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 60000 });
      await marco().waitForFunction((c) => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).document.code === c; } catch (_) { return false; } }, codigo, { timeout: 30000 });
      await A.esperar(1500);
      ok(true, `(${tipo}) "Abrir" carga ${codigo} en el editor`);
      const vista = await marco().evaluate(() => {
        const ve = document.getElementById('vsVisualEditor');
        const nums = [...document.querySelectorAll('#vsSidebarTree .vs-tree-item')].filter((e) => /^\d+$/.test(e.getAttribute('data-visual-target') || ''))
          .map((e) => { const n = e.querySelector('.vs-tree-num'); return n ? n.textContent.replace('.', '').trim() : null; });
        return { cajas: ve ? ve.querySelectorAll('.ve-section').length : -1, texto: ve ? ve.textContent : '', nums,
                 hallado: ((ve ? ve.textContent : '').match(/.{0,30}(desconocid|\[object|undefined|NaN(?![a-záéíóú])).{0,30}/i) || [''])[0] };
      });
      ok(vista.cajas === doc.secciones.length, `(${tipo}) la vista documento arma una caja por seccion (${vista.cajas} de ${doc.secciones.length})`);
      ok(!vista.hallado, `(${tipo}) la vista documento no muestra «desconocido», [object, undefined ni NaN` + (vista.hallado ? ': ' + vista.hallado : ''));
      const esp = N.numerosEsperados(doc).map((x) => (x == null ? null : String(x)));
      ok(JSON.stringify(vista.nums) === JSON.stringify(esp), `(${tipo}) el mapa lateral numera como el PDF: ${vista.nums.join(',')}`);
      // vista previa: el mismo camino que el boton (renderDocument sin descarga) con el JSON que hay en el editor
      const pdf = await marco().evaluate(async () => {
        const VS = window.ValidationSuite;
        const datos = JSON.parse(document.getElementById('vsJsonEditor').value);
        const blob = await VS.renderDocument(datos, { download: false });
        const b = new Uint8Array(await blob.arrayBuffer());
        let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
        return btoa(s);
      });
      const buf = Buffer.from(pdf, 'base64');
      ok(buf.slice(0, 5).toString() === '%PDF-' && buf.length > 20000, `(${tipo}) la vista previa genera un PDF real (${buf.length} bytes)`);
      if (process.env.SV_PDF_DIR) { fs.mkdirSync(process.env.SV_PDF_DIR, { recursive: true }); fs.writeFileSync(path.join(process.env.SV_PDF_DIR, tipo.toLowerCase() + '-redactor.pdf'), buf); }
      await p.getByRole('button', { name: 'Lista', exact: true }).click();
      await p.locator('table.sv-tabla tbody tr').first().waitFor({ timeout: 15000 });
    }
    ok(errores.length === 0, 'sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));
    await ctx.close();
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) { try { await browser.close(); } catch (_) {} }
    if (s1) { const ok2 = await s1.detener(); console.log((ok2 ? 'OK   ' : 'FALLA') + ' el servidor se detuvo'); }
  }
  console.log(fallos ? `${fallos} fallos` : 'todo ok');
  process.exit(fallos ? 1 : 0);
})();
