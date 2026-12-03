// Utilidades compartidas por las pruebas a_..e_ de tests/defectos (servidor aislado, proyecto sembrado, contadores).
// No toca el servidor del usuario ni su base: DB_PATH y DATA_DIR van a una carpeta temporal nueva y el puerto es libre.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');

const SRV = path.resolve(__dirname, '..', '..');
// Documentos de ejemplo de las pruebas (tests/fixtures) y plantillas vacias de la aplicacion (js/validation-suite/fixtures).
const FIX = path.join(SRV, 'tests', 'fixtures');
const FIX_APP = path.join(SRV, 'js', 'validation-suite', 'fixtures');
const PY = require('../_playwright.cjs').pythonExe();
const TMP_BASE = require('../_playwright.cjs').tmpBase('dedit');

const esperar = (ms) => new Promise(r => setTimeout(r, ms));
// Puerto libre; con SV_PORT_MIN/SV_PORT_MAX se busca dentro de ese rango (por defecto, uno cualquiera libre).
const libre = async () => {
  const min = parseInt(process.env.SV_PORT_MIN || '0', 10), max = parseInt(process.env.SV_PORT_MAX || '0', 10);
  const probar = (puerto) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(0)); s.listen(puerto, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
  if (min && max >= min) { for (let p = min; p <= max; p++) { const ok = await probar(p); if (ok) return ok; } throw new Error('sin puertos libres en ' + min + '-' + max); }
  return probar(0);
};
const rutaFixture = (nombre) => [FIX, FIX_APP].map(d => path.join(d, nombre + '.json')).find(f => fs.existsSync(f)) || path.join(FIX, nombre + '.json');
const fixture = (nombre) => JSON.parse(fs.readFileSync(rutaFixture(nombre), 'utf8'));
// Todos los .json de documentos de ejemplo (de pruebas) y plantillas (de la aplicacion).
const todosLosFixtures = () => [FIX, FIX_APP].flatMap(d => fs.readdirSync(d).filter(f => f.endsWith('.json')).map(f => path.join(d, f)));

function contadores(titulo) {
  const c = { fallos: 0 };
  c.ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) c.fallos++; };
  c.info = (msg) => console.log('INFO ' + msg);
  c.fin = () => { console.log(c.fallos ? titulo + ': FALLARON ' + c.fallos : titulo + ': TODO OK'); return c.fallos ? 1 : 0; };
  return c;
}

async function levantar() {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  fs.mkdirSync(TMP_BASE, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(TMP_BASE, 'def_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let arriba = false;
  for (let i = 0; i < 80; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
  if (!arriba) { try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) {} throw new Error('servidor no arranco, ver ' + tmp); }
  const detener = async () => {
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    return !sigue;
  };
  return { base, port, tmp, detener };
}

// Crea un proyecto con snapshot y, opcionalmente, documentos del paquete (se guardan tambien en la tabla documents).
async function crearProyecto(base, datos, docs) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear ' + datos.name + ': ' + JSON.stringify(j));
  const packageDocs = (docs || []).map(d => ({ type: d.type, code: d.document.code, version: d.document.version, title: d.document.titleEs,
    data: d, fileName: d.type + '.json', loadedAt: new Date().toISOString() }));
  const snap = { version: '3.0', systemInfo: { systemName: datos.system_name || '', gampCategory: datos.gamp_category || '', cliente: datos.cliente || '' },
    protocols: [], groups: [], tests: [], projectData: {}, packageDocs };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ snapshot: snap, projectName: datos.name, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

async function docServidor(base, id, tipo) {
  const r = await fetch(`${base}/api/projects/${id}/documents/${tipo}`);
  if (!r.ok) return null;
  const j = await r.json();
  let c = j.document && j.document.content;
  if (c && c.data && c.data.type && !c.secciones) c = c.data; // forma envuelta del snapshot
  return c;
}

// Abre el marco nuevo en el proyecto y devuelve {p, marco}; el marco es el iframe con la pagina clasica.
async function abrirMarco(ctx, base, id, seccion) {
  const p = await ctx.newPage();
  await p.goto(`${base}/#proyecto/${id}/${seccion || 'documentos'}`, { waitUntil: 'domcontentloaded' });
  // Documentos abre en la lista nueva: el editor de siempre esta en la pestana "Editor clásico".
  if ((seccion || 'documentos') === 'documentos') {
    const pestana = p.getByText('Editor clásico', { exact: true }).first();
    await pestana.waitFor({ state: 'visible', timeout: 30000 });
    await pestana.click();
  }
  await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
  const marco = p.frames().find(f => f !== p.mainFrame());
  return { p, marco };
}

// Abre la pagina clasica sola (sin marco) con el proyecto activo: switchTo recarga la pagina.
async function abrirClasica(ctx, base, id) {
  const p = await ctx.newPage();
  await p.goto(`${base}/index.html?embed=1`, { waitUntil: 'domcontentloaded' });
  await p.waitForFunction(() => window.SVLegacy && document.readyState === 'complete', null, { timeout: 60000 });
  await esperar(1500);
  const ya = await p.evaluate(() => window.SVLegacy.activeProjectId());
  if (ya !== id) {
    await p.evaluate((i) => { window.SVLegacy.switchProject(i); }, id);
    await p.waitForNavigation({ waitUntil: 'load', timeout: 60000 }).catch(() => {});
    await p.waitForFunction((i) => window.SVLegacy && window.SVLegacy.activeProjectId() === i, id, { timeout: 60000 });
  }
  await p.waitForFunction(() => !document.querySelector('.app-toolbar .tb-dropdown'), null, { timeout: 60000 });
  await esperar(1000);
  return p;
}

module.exports = { chromium, SRV, FIX, FIX_APP, rutaFixture, todosLosFixtures, esperar, fixture, contadores, levantar, crearProyecto, docServidor, abrirMarco, abrirClasica };
