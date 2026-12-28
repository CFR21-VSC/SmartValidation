// Libro compilado de Firmas («Generar Libro 1»): se arma en el navegador con pdfMake.
// Levanta Firmas (FastAPI, `python` del sistema) con base temporal, siembra un proyecto con documentos sellados
// (datos inventados) y comprueba:
//   1. El libro se genera, se descarga UNA vez y pesa poco (pdfMake 0.2 incrustaba el logo del encabezado una vez por
//      aparicion: en un libro grande eran miles de copias y la pestana se caia).
//   2. Hay indicador de avance visible (con las etapas) mientras se arma, y desaparece al terminar.
//   3. Si algo falla (el servidor, la carga del generador, el propio generador) el boton vuelve a «Generar Libro 1»,
//      el aviso de avance desaparece y se muestra un mensaje de error.
// Escala reducida a proposito para que corra en pocos segundos. La medicion a escala real vive fuera del repo.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const FIRMAS = path.join(SRV, 'suite-revision-firmas');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = process.env.SV_PYTHON_FIRMAS || 'python';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 11370; for (let p = d; p < d + 10; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const CLAVE = 'clave-de-prueba-1';
const BOTON = 'Generar Libro 1';

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'rf_libro_'));
  const dbPath = path.join(tmp, 'rf.db');
  const env = { ...process.env, RF_DB_PATH: dbPath, RF_AUTH_SECRET_KEY: 'secreto-de-prueba-' + 'x'.repeat(30), RF_PBKDF2_ITERS: '1000',
    RF_SUPERADMIN_USERNAME: 'superprueba', RF_SUPERADMIN_PASSWORD: CLAVE, RF_SUPERADMIN_EMAIL: 'super@example.com', RF_SUPERADMIN_DISPLAY: 'Superusuario de prueba',
    RF_APP_BASE_URL: 'http://127.0.0.1:' + port, BRIDGE_API_KEY: 'clave-puente-de-prueba', RESEND_API_KEY: '', DATABASE_URL: '', ENV: 'development' };
  delete env.RF_DATABASE_URL;
  const log = fs.openSync(path.join(tmp, 'firmas.log'), 'w');
  const srv = spawn(PY, ['-u', '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(port)], { cwd: FIRMAS, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor de Firmas aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const api = async (metodo, ruta, data) => {
      const r = await ctx.request.fetch(base + ruta, { method: metodo, data, headers: { 'Content-Type': 'application/json' } });
      return { status: r.status(), body: await r.text() };
    };
    ok((await api('POST', '/auth/login', { username: 'superprueba', password: CLAVE })).status === 200, 'login del superadmin');
    await api('POST', '/auth/set-pin', { pin: '123456', current_pin: '' });

    // ---- Siembra: proyecto con documentos de texto, todos sellados (se marcan en la base, como los dejaria el sellado) ----
    const PID = 'LIB-001';
    ok((await api('POST', '/projects', { id: PID })).status === 200, 'proyecto creado');
    const pkg = { client: 'Cliente de prueba', systemName: 'Sistema sintetico', code: 'SIS-001', systemVersion: '1.0', consultant: 'DRP Assurance' };
    const texto = (t, k) => ({ tipo: 'texto', titulo: t, bloques: Array.from({ length: k }, (_, j) => ({ subtitulo: 'Bloque ' + j, texto: 'Texto de relleno para ocupar paginas. '.repeat(40), bullets: ['uno', 'dos', 'tres'] })) });
    for (const t of ['HLRA', 'VP', 'URS', 'FRS', 'RA', 'PIQ', 'IIQ', 'POQ']) {
      const r = await api('PUT', `/projects/${PID}/documents/${t}`, { json_data: { type: t, package: pkg, document: { titleEs: 'Documento ' + t, code: t + '-001', version: '1.0', status: 'APROBADO' }, secciones: [texto('Seccion 1', 8), texto('Seccion 2', 8)] } });
      if (r.status !== 200) ok(false, 'carga de ' + t + ' (' + r.status + ')');
    }
    const lock = 'import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);c.execute("UPDATE rf_documents SET locked=1 WHERE project_id=?",(sys.argv[2],));c.commit()';
    execFileSync(PY, ['-c', lock, dbPath, PID]);

    const nuevaPagina = async () => {
      const p = await ctx.newPage();
      const errores = [];
      p.on('pageerror', e => errores.push(String(e)));
      await p.goto(base + '/app/dashboard.html');
      await p.waitForFunction(() => typeof selectProject === 'function');
      await p.evaluate((id) => selectProject(id), PID);
      await p.waitForSelector('#btn-book1', { timeout: 15000 });
      return { p, errores };
    };
    const estadoBoton = (p) => p.evaluate(() => ({
      boton: document.getElementById('btn-book1').textContent.replace(/^\s*\S*\s*/, m => m).trim(),
      deshabilitado: document.getElementById('btn-book1').disabled,
      aviso: !!document.getElementById('book1-progress'),
      error: (document.getElementById('project-action-error') || {}).textContent || '',
      errorVisible: document.getElementById('project-action-error') ? document.getElementById('project-action-error').classList.contains('visible') : false
    }));
    const esperarFin = async (p, ms) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { const s = await estadoBoton(p); if (!s.boton.includes('Generando') && !s.deshabilitado) return s; await esperar(300); }
      return null;
    };

    // ---- 1. Camino feliz: se genera, hay avance visible, el PDF es liviano ----
    {
      const { p, errores } = await nuevaPagina();
      await p.evaluate(() => {
        window.__avance = [];
        new MutationObserver(() => { const b = document.getElementById('book1-progress'); if (b && b.textContent && window.__avance[window.__avance.length - 1] !== b.textContent) window.__avance.push(b.textContent); })
          .observe(document.body, { subtree: true, childList: true, characterData: true });
      });
      const descargas = [];
      p.on('download', async d => { const f = path.join(tmp, 'libro-' + descargas.length + '.pdf'); await d.saveAs(f); descargas.push({ f, nombre: d.suggestedFilename() }); });
      await p.click('#btn-book1');
      const durante = await estadoBoton(p);
      ok(durante.boton.includes('Generando') && durante.deshabilitado, 'mientras arma, el boton dice «Generando…» y esta deshabilitado');
      const fin = await esperarFin(p, 180000);
      ok(!!fin, 'el boton vuelve a su estado normal al terminar');
      if (fin) {
        ok(fin.boton.includes(BOTON), 'el boton vuelve a decir «' + BOTON + '» (' + fin.boton + ')');
        ok(!fin.aviso, 'el aviso de avance desaparece');
        ok(!fin.errorVisible, 'sin mensaje de error (' + fin.error + ')');
      }
      await esperar(1500);
      const avance = await p.evaluate(() => window.__avance);
      ok(avance.length >= 3, 'el indicador de avance mostro varias etapas (' + avance.length + ')');
      ok(avance.some(t => /1 de 2/.test(t)) && avance.some(t => /2 de 2/.test(t)), 'el avance distingue las dos pasadas de armado');
      ok(descargas.length === 1, 'se descargo exactamente un PDF (' + descargas.length + ')');
      if (descargas.length) {
        const bytes = fs.readFileSync(descargas[0].f);
        ok(bytes.slice(0, 5).toString() === '%PDF-', 'el archivo es un PDF');
        const imagenes = (bytes.toString('latin1').match(/\/Subtype \/Image/g) || []).length;
        const paginas = (bytes.toString('latin1').match(/\/Type \/Page\b(?!s)/g) || []).length;
        // El logo del encabezado va una sola vez (antes: una copia por aparicion, cientos en este mismo libro).
        ok(imagenes <= 4, 'los logos no se duplican en el PDF (' + imagenes + ' imagenes en ' + paginas + ' paginas)');
        ok(bytes.length < 8 * 1024 * 1024, 'el PDF pesa poco (' + (bytes.length / 1048576).toFixed(1) + ' MB, ' + paginas + ' paginas)');
      }
      ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ': ' + errores[0] : ''));
      await p.close();
    }

    // ---- 2. Error del servidor al traer el paquete ----
    {
      const { p } = await nuevaPagina();
      await p.route('**/book-package', r => r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"falla simulada"}' }));
      await p.click('#btn-book1');
      const fin = await esperarFin(p, 20000);
      ok(!!fin && fin.boton.includes(BOTON), 'error del servidor: el boton se recupera');
      ok(!!fin && fin.errorVisible && fin.error.length > 5, 'error del servidor: hay mensaje (' + (fin && fin.error) + ')');
      ok(!!fin && !fin.aviso, 'error del servidor: no queda el aviso de avance');
      await p.close();
    }

    // ---- 3. Falla la carga del generador de PDF ----
    {
      const { p } = await nuevaPagina();
      await p.route('**/core/book-builder.js*', r => r.abort());
      await p.click('#btn-book1');
      const fin = await esperarFin(p, 20000);
      ok(!!fin && fin.boton.includes(BOTON), 'falla de carga del generador: el boton se recupera');
      ok(!!fin && fin.errorVisible && /book-builder/.test(fin.error), 'falla de carga del generador: mensaje claro (' + (fin && fin.error) + ')');
      await p.close();
    }

    // ---- 4. El generador falla ya en marcha ----
    {
      const { p } = await nuevaPagina();
      await p.route('**/core/book-builder.js*', async r => {
        const resp = await r.fetch();
        await r.fulfill({ response: resp, body: (await resp.text()) + '\n;window.ValidationSuite.bookBuilder.generate = async function (d, o) { o.onProgress("Armando…"); await new Promise(x => setTimeout(x, 400)); throw new Error("falla simulada del generador"); };' });
      });
      await p.click('#btn-book1');
      const fin = await esperarFin(p, 30000);
      ok(!!fin && fin.boton.includes(BOTON), 'falla del generador: el boton se recupera');
      ok(!!fin && fin.errorVisible && /falla simulada del generador/.test(fin.error), 'falla del generador: muestra el motivo (' + (fin && fin.error) + ')');
      ok(!!fin && !fin.aviso, 'falla del generador: no queda el aviso de avance');
      await p.close();
    }

    // ---- 5. Un error no capturado durante el armado no deja el boton colgado ----
    {
      const { p } = await nuevaPagina();
      await p.route('**/core/book-builder.js*', async r => {
        const resp = await r.fetch();
        await r.fulfill({ response: resp, body: (await resp.text()) + '\n;window.ValidationSuite.bookBuilder.generate = function () { setTimeout(() => { throw new Error("evento sin capturar"); }, 300); return new Promise(() => {}); };' });
      });
      await p.click('#btn-book1');
      const fin = await esperarFin(p, 30000);
      ok(!!fin && fin.boton.includes(BOTON), 'error no capturado: el boton se recupera (no queda «Generando…»)');
      ok(!!fin && fin.errorVisible && /evento sin capturar/.test(fin.error), 'error no capturado: mensaje con el motivo (' + (fin && fin.error) + ')');
      await p.close();
    }
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e));
    fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { process.kill(srv.pid); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) {}
    try { fs.closeSync(log); } catch (_) {}
    await esperar(500);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos === 0 ? '\nTODO OK' : '\n' + fallos + ' FALLA(S)');
  process.exit(fallos === 0 ? 0 : 1);
})();
