// Ayudas compartidas de las pruebas de defectos de sincronizacion de documentos.
// Levanta un servidor aislado (base y carpeta temporales, puerto libre, sin Firmas) y lo mata siempre al terminar.
// Variables opcionales: SV_PYTHON, SV_TMP_BASE, SV_SRV_DIR (carpeta SMART_Validation a probar; por defecto la del worktree),
// SV_FIRMAS_URL (URL de un Firmas falso, para observar lo que el servidor le envia).
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const PY = require('../_playwright.cjs').pythonExe();
const SRV = process.env.SV_SRV_DIR || path.resolve(__dirname, '..', '..');
const TMP_BASE = require('../_playwright.cjs').tmpBase('dsync');

const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
// Topes de espera: ningun pedido de la prueba espera para siempre (la prueba llego a colgarse mas de una hora).
const TOPE_FETCH_MS = Number(process.env.SV_TOPE_FETCH_MS) || 30000;
const TOPE_EVAL_MS = Number(process.env.SV_TOPE_EVAL_MS) || 120000;
const fetchTope = (url, init, ms) => fetch(url, { ...(init || {}), signal: AbortSignal.timeout(ms || TOPE_FETCH_MS) });
// page.evaluate con tope: si la pagina no contesta en TOPE_EVAL_MS, rechaza (la prueba falla en vez de colgarse).
function limitarPagina(page, ms) {
  if (!page || page.__conTope) return page;
  const orig = page.evaluate.bind(page), tope = ms || TOPE_EVAL_MS;
  page.evaluate = (fn, arg) => {
    let t; const corte = new Promise((_, rej) => { t = setTimeout(() => rej(new Error('page.evaluate sin respuesta en ' + tope + ' ms')), tope); });
    return Promise.race([orig(fn, arg), corte]).finally(() => clearTimeout(t));
  };
  page.__conTope = true; return page;
}
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; return !!c; };
const info = (m) => console.log('     ' + m);

async function hasta(fn, ms = 10000, paso = 300) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

async function iniciarServidor(etiqueta, extraEnv) {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido ' + port);
  fs.mkdirSync(TMP_BASE, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(TMP_BASE, (etiqueta || 'def') + '_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: process.env.SV_FIRMAS_URL || '', BRIDGE_API_KEY: process.env.SV_FIRMAS_URL ? 'clave-de-prueba' : '',
    PORT: String(port), ...(extraEnv || {}) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const proc = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let arriba = false;
  for (let i = 0; i < 100; i++) { try { if ((await fetchTope(base + '/health', null, 5000)).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
  if (!arriba) { detener({ proc, port }); throw new Error('el servidor no arranco; ver ' + path.join(tmp, 'server.log')); }
  return { proc, port, base, tmp, db: path.join(tmp, 't.db') };
}

function detener(s) {
  if (!s || !s.proc) return;
  try { execFileSync('taskkill', ['/PID', String(s.proc.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { s.proc.kill(); } catch (_) {} }
}

async function verificarMuerto(s) {
  await esperar(500);
  try { await fetchTope(`http://127.0.0.1:${s.port}/health`, null, 5000); return false; } catch (_) { return true; }
}

// Consulta/modificacion directa a la base AISLADA de la prueba (nunca la real).
function sql(s, consulta, params) {
  const code = 'import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); c.row_factory=sqlite3.Row; ' +
    'p=json.loads(sys.argv[3]); cur=c.execute(sys.argv[2], p); rows=[dict(r) for r in cur.fetchall()] if cur.description else []; c.commit(); print(json.dumps(rows))';
  return JSON.parse(execFileSync(PY, ['-I', '-c', code, s.db, consulta, JSON.stringify(params || [])]).toString());
}

const getJson = async (url, init) => { const r = await fetchTope(url, init); let j = null; try { j = await r.json(); } catch (_) {} return { status: r.status, json: j }; };

// Alta de proyecto en la app clasica (la pagina recarga sola) y espera del id activo.
async function crearProyectoEnApp(page, base, nombre) {
  limitarPagina(page);
  page.on('dialog', d => d.dismiss().catch(() => {}));
  await page.goto(base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
  await page.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
  await esperar(3500);
  await page.waitForLoadState('domcontentloaded');
  const pid = await hasta(() => page.evaluate(() => window.ValidationSuite.projects.getActiveId()), 15000);
  await esperar(1500);
  return pid;
}

// Abre un proyecto del servidor en un navegador limpio (switchTo baja el snapshot y rehidrata los documentos).
async function abrirEnNavegadorLimpio(page, base, pid) {
  limitarPagina(page);
  page.on('dialog', d => d.dismiss().catch(() => {}));
  await page.goto(base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
  await page.evaluate((id) => window.ValidationSuite.projects.switchTo(id).catch(() => {}), pid);
  await esperar(3500);
  await page.waitForLoadState('domcontentloaded'); await esperar(2000);
}

function resumen() {
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  return fallos;
}

// Documento minimo con forma de contrato (secciones/filas) para URS.
function docUrs(code, ids, titulo) {
  return { type: 'URS', package: undefined,
    document: { code, version: '1.0', status: 'draft', titleEs: titulo || ('Especificacion ' + code) },
    secciones: [{ id: 's1', titulo: 'Requisitos', tipo: 'tabla', cabecera: ['ID', 'Requisito'],
      filas: ids.map(i => [i, 'Requisito ' + i]) }],
    controlCambios: [], matrizAprobaciones: [], trazabilidad: { recibeDe: [], alimentaA: [] } };
}

module.exports = { fetchTope, limitarPagina, PY, SRV, TMP_BASE, esperar, hasta, ok, info, iniciarServidor, detener, verificarMuerto, sql, getJson,
  crearProyectoEnApp, abrirEnNavegadorLimpio, resumen, docUrs, chromium: require('../_playwright.cjs').chromium };
