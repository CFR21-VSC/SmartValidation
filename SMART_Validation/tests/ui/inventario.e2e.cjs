// Inventario de funciones: ninguna accion de la pagina clasica queda sin lugar en el marco nuevo con base aislada en un puerto libre; el servidor se detiene siempre al terminar.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');
const { listoOFalla } = require('../_listo.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = require('../_playwright.cjs').pythonExe();
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
// Mapa fijo key -> rotulo de TODAS las acciones de la clasica (generado del estado actual).
// Si cambia el orden de los menus y se corren los indices, esta prueba falla en vez de apuntar a otra funcion.
const MAPA_ESPERADO = {
  "btnSuiteProyectos": "Abrir proyectos",
  "btnCargarPaquete": "Importar docs al proyecto",
  "btnImportarJSON": "Agregar doc al proyecto",
  "btnRestaurarBackup": "Restaurar backup",
  "btnNuevoProtocolo": "Nuevo protocolo",
  "btnNuevaCarpeta": "Nueva carpeta",
  "btnNuevaPrueba": "Nueva prueba",
  "dropSuiteDoc:7": "Documentos asociados",
  "dropSuiteDoc:8": "Abrir editor + preview",
  "dropSuiteDoc:9": "HLRA",
  "dropSuiteDoc:10": "VP",
  "dropSuiteDoc:11": "URS",
  "dropSuiteDoc:12": "FRS",
  "dropSuiteDoc:13": "DS",
  "dropSuiteDoc:14": "IRA",
  "dropSuiteDoc:15": "RA",
  "dropSuiteDoc:16": "NCR",
  "dropSuiteDoc:17": "PIQ",
  "dropSuiteDoc:18": "IIQ",
  "dropSuiteDoc:19": "POQ",
  "dropSuiteDoc:20": "IOQ",
  "dropSuiteDoc:21": "PPQ",
  "dropSuiteDoc:22": "IPQ",
  "dropSuiteDoc:23": "RIQ/ROQ/RPQ",
  "dropSuiteDoc:24": "VSR",
  "dropSuiteDoc:25": "AEX",
  "dropSuiteDoc:26": "Dossier en vivo",
  "dropSuiteDoc:27": "Previsualizar Libro completo",
  "dropSuiteDoc:28": "Descargar Libro completo (PDF)",
  "dropSuiteDoc:29": "Previsualizar Tomo I",
  "dropSuiteDoc:30": "Descargar Tomo I (PDF)",
  "dropSuiteDoc:31": "Previsualizar Tomo II",
  "dropSuiteDoc:32": "Descargar Tomo II (PDF)",
  "dropSuiteDoc:33": "Descargar Tomo III (ZIP)",
  "dropSuiteDoc:34": "Libro completo IQ+OQ+PQ",
  "dropSuiteDoc:35": "Libro IQ (PIQ)",
  "dropSuiteDoc:36": "Libro OQ (POQ)",
  "dropSuiteDoc:37": "Libro PQ (PPQ)",
  "dropSuiteDoc:38": "¿Qué es el Libro?",
  "dropSuiteDoc:39": "Trazabilidad (motor Python)",
  "dropSuiteDoc:40": "Comparar versiones (diff)",
  "btnCapturarPantalla": "Pegar portapapeles (Ctrl+V)",
  "btnSubirImagen": "Subir imagen",
  "btnSubirCarpeta": "Subir carpeta",
  "btnInsertarTabla": "Insertar tabla",
  "btnEvidenciaVacia": "Evidencia vacía",
  "dropSuiteVal:5": "Captura desde móvil",
  "btnImportarFotos": "Importar evidencias reales",
  "btnCargarSesion": "Cargar sesión",
  "btnGuardarSesion": "Guardar sesión",
  "btnExportarAex": "Exportar AEX (suite)",
  "btnTableroExcel": "Tablero de trazabilidad (Excel)",
  "btnActualizarInforme": "Actualizar Informe desde ejecución",
  "btnExportarPDF": "Exportar informe (PDF)",
  "btnExportarExcel": "Exportar Excel",
  "btnExportarJSON": "Exportar datos",
  "dropSuiteVal:13": "Raw Data (ZIP)",
  "btnFinalizarPrueba": "Finalizar prueba",
  "btnFinalizarCarpeta": "Finalizar carpeta",
  "btnFinalizarProyecto": "Finalizar proyecto",
  "btnReabrirProyecto": "Reabrir proyecto",
  "dropSuitePlan:0": "Validar planilla .xlsx",
  "dropSuitePlan:1": "EVRA — Evaluación de Riesgo",
  "dropSuitePlan:2": "EVPROT — Protocolo",
  "dropSuitePlan:3": "EVIR — Informe de Validación",
  "dropSuitePlan:4": "¿Cómo funciona?",
  "dropSuitePlan:5": "Abrir MapeoGxP",
  "dropSuiteAdmin:0": "Audit trail del proyecto",
  "dropSuiteAdmin:1": "Contexto del sistema",
  "dropSuiteAdmin:2": "API Key Anthropic"
};
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

async function crearProyecto(base, datos) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear ' + datos.name + ': ' + JSON.stringify(j));
  // La pagina clasica solo puede abrir un proyecto que tenga snapshot en el servidor.
  const snap = { version: '3.0', systemInfo: { systemName: datos.system_name || '', gampCategory: datos.gamp_category || '', cliente: datos.cliente || '' },
    protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ snapshot: snap, projectName: datos.name, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

(async () => {
  const port = await libre();
  if (port === 11294) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || os.tmpdir();
  fs.mkdirSync(base0, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_inv_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    const idP = await crearProyecto(base, { name: 'Control de calidad Emara', system_name: 'EMQC-001', cliente: 'Emara', gamp_category: '4' });
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));

    // Acciones reales de la pagina clasica
    await p.goto(base + '/index.html?embed=1', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.SVLegacy && window.SVLegacy.listActions().length > 0, null, { timeout: 30000 });
    const acciones = await p.evaluate(() => window.SVLegacy.listActions());
    const etiqueta = new Map(acciones.map(a => [a.key, a.label]));
    ok(acciones.length >= 60, 'la clasica expone ' + acciones.length + ' acciones');

    // (i) cada desplegable: elementos interactivos distintos == acciones listadas para ese menu
    const conteo = await p.evaluate(() => {
      const sel = 'button, a, label, [onclick], [role="menuitem"]';
      return [...document.querySelectorAll('.tb-dropdown')].map((m) => {
        const c = [...m.querySelectorAll(sel)].filter((e) => e.tagName !== 'LABEL' || e.id || e.querySelector('input[type="file"]'));
        const raiz = c.filter((e) => !(e.parentElement && e.parentElement.closest(sel) && m.contains(e.parentElement.closest(sel)) && c.includes(e.parentElement.closest(sel))));
        return { menu: m.id, interactivos: raiz.length };
      });
    });
    ok(conteo.length === 4, '(i) hay 4 desplegables (.tb-dropdown)');
    conteo.forEach((c) => {
      const listadas = acciones.filter((a) => a.menu === c.menu).length;
      ok(c.interactivos === listadas, '(i) ' + c.menu + ': ' + c.interactivos + ' elementos interactivos, ' + listadas + ' acciones listadas');
    });
    // (ii) mapa fijo key -> rotulo
    const actual = Object.fromEntries(acciones.map((a) => [a.key, a.label]));
    const difiere = [...new Set([...Object.keys(actual), ...Object.keys(MAPA_ESPERADO)])].filter((k) => actual[k] !== MAPA_ESPERADO[k]);
    ok(difiere.length === 0, '(ii) key -> rotulo coincide con el mapa fijo (' + Object.keys(MAPA_ESPERADO).length + ' acciones)' + (difiere.length ? ' - DIFIEREN: ' + difiere.map((k) => k + ' esperado "' + MAPA_ESPERADO[k] + '" actual "' + actual[k] + '"').join('; ') : ''));

    // SECCIONES (modulo ES sin imports: se carga por data URL)
    const texto = fs.readFileSync(path.join(SRV, 'ui', 'secciones.js'), 'utf8');
    const { SECCIONES } = await import('data:text/javascript;base64,' + Buffer.from(texto).toString('base64'));
    const usadas = new Set([...Object.values(SECCIONES).flatMap(s => s.acciones)]);

    // (a) toda accion tiene lugar
    const sinLugar = acciones.filter(a => !usadas.has(a.key));
    ok(sinLugar.length === 0, '(a) toda accion de la clasica aparece en alguna seccion' + (sinLugar.length ? ' - FALTAN: ' + sinLugar.map(a => a.key + ' (' + a.label + ')').join(', ') : ''));
    // (b) toda key usada existe
    const inexistentes = [...usadas].filter(k => !etiqueta.has(k));
    ok(inexistentes.length === 0, '(b) toda key usada en SECCIONES existe' + (inexistentes.length ? ' - NO EXISTEN: ' + inexistentes.join(', ') : ''));

    // (c) abrir cada seccion en el marco: hay un boton por accion
    const rutas = {
      gestionar: '#proyectos/gestionar', planillas: '#planillas',
      'admin/usuarios': '#admin/usuarios', 'admin/auditoria': '#admin/auditoria', 'admin/auditoria-local': '#admin/auditoria-local', 'admin/configuracion': '#admin/configuracion'
    };
    ['ficha', 'resumen', 'documentos', 'ejecucion', 'reporte', 'trazabilidad', 'libro', 'accesos', 'auditoria'].forEach(s => { rutas[s] = '#proyecto/' + idP + '/' + s; });
    const m = await ctx.newPage();
    m.on('pageerror', e => errores.push(String(e)));
    await m.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await m.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    for (const [clave, hash] of Object.entries(rutas)) {
      // Usuarios y accesos es solo del superadministrador (Task 4); en modo desarrollo el marco lo devuelve a Proyectos. Lo cubre admin-usuarios.e2e.cjs.
      if (clave === 'admin/usuarios') continue;
      const def = SECCIONES[clave];
      await m.evaluate((h) => { location.hash = h; }, hash);
      await m.waitForFunction((t) => { const h = document.querySelector('h1'); return h && h.innerText === t; }, def.titulo, { timeout: 15000 });
      if (def.nativa) {
        await m.waitForSelector('table.sv-tabla tbody tr, .sv-vacio, .sv-aviso--error, section.sv-tarjeta, section.sv-ficha-area', { timeout: 15000 });
        if (def.acciones.length) {
          // Pantalla nativa que conserva sus acciones clasicas en la vista "Editor clasico" (Documentos): ninguna queda inalcanzable.
          ok(!(await m.locator('iframe').isVisible()), '(c) ' + clave + ': pantalla propia del marco (la lista no muestra la pagina clasica)');
          await m.getByRole('button', { name: 'Editor clásico', exact: true }).click();
          await m.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
          await m.waitForSelector('.sv-cabecera .sv-barra-acciones button', { timeout: 10000 });
          if (await m.locator('.sv-cabecera details.sv-mas summary').count()) await m.locator('.sv-cabecera details.sv-mas summary').click();
          const rot = await m.locator('.sv-cabecera .sv-barra-acciones button').allTextContents();
          const falt = def.acciones.filter(k => !rot.map(x => x.trim()).includes(etiqueta.get(k)));
          ok(falt.length === 0 && await m.locator('iframe').isVisible(), '(c) ' + clave + ': el editor clasico ofrece las ' + def.acciones.length + ' acciones' + (falt.length ? ' - FALTAN: ' + falt.join(', ') : ''));
          continue;
        }
        // Solo se admiten botones propios del marco ('Sumar persona' en Accesos); ninguno de la pagina clasica.
        const propios = (await m.locator('.sv-barra-acciones button').allTextContents()).map(x => x.trim()).filter(x => x !== 'Sumar persona' && x !== 'Nuevo proyecto');
        ok(propios.length === 0 && !(await m.locator('iframe').isVisible()), '(c) ' + clave + ': pantalla propia del marco (sin pagina clasica ni botones clasicos)');
        continue;
      }
      if (def.sinClasica) {
        // Seccion sin pantalla clasica (Firmas): solo el aviso con su enlace; la pagina clasica no se muestra.
        await m.waitForSelector('.sv-aviso a', { timeout: 10000 });
        ok(def.acciones.length === 0 && await m.locator('.sv-barra-acciones button').count() === 0 && !(await m.locator('iframe').isVisible()), '(c) ' + clave + ': sin acciones clasicas ni pagina clasica (solo el aviso)');
        const destino = await m.locator('.sv-aviso a').getAttribute('href');
        ok(/^#proyecto\/.+\/documentos$/.test(destino), '(c) ' + clave + ': el enlace lleva a ' + destino);
        continue;
      }
      await m.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
      if (clave === 'gestionar') await esperar(500);
      const n = await m.locator('.sv-barra-acciones button').count();
      const rotulos = await m.locator('.sv-barra-acciones button').allTextContents();
      const faltan = def.acciones.filter(k => !rotulos.includes(etiqueta.get(k)));
      ok(n === def.acciones.length && faltan.length === 0, '(c) ' + clave + ': ' + n + ' botones para ' + def.acciones.length + ' acciones' + (faltan.length ? ' - FALTAN: ' + faltan.map(k => k + ' (' + etiqueta.get(k) + ')').join(', ') : ''));
      ok(await m.locator('iframe').isVisible(), '(c) ' + clave + ': la pagina clasica esta visible');
      if (def.aviso) {
        const a = m.locator('.sv-aviso a');
        ok(await a.count() === 1 && await a.isVisible(), '(c) ' + clave + ': aviso con enlace visible');
        const destino = await a.getAttribute('href');
        ok(/^#(proyecto\/.+\/(ejecucion|documentos)|admin\/usuarios|admin\/auditoria)$/.test(destino), '(c) ' + clave + ': el enlace lleva a ' + destino);
      } else {
        ok(await m.locator('.sv-aviso').count() === 0, '(c) ' + clave + ': sin aviso (tiene funciones propias)');
      }
    }
    // Proyectos ofrece las acciones de proyectos
    await m.evaluate(() => { location.hash = '#proyectos'; });
    await m.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    await m.getByRole('button', { name: 'Más acciones de proyectos' }).click();
    await m.waitForFunction(() => location.hash === '#proyectos/gestionar', null, { timeout: 5000 });
    ok(true, '(c) "Mas acciones de proyectos" lleva a #proyectos/gestionar');
    ok(errores.length === 0, 'sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    ok(!sigue, 'servidor detenido (puerto ' + port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
