// Superficie global de la pantalla clasica (etapa 2: se parte js/logica-modular.js en js/gestor/*.js).
// Abre index.html en un servidor aislado (base temporal, modo desarrollo) y verifica:
//  1. Sin errores de carga (pageerror / ReferenceError) al abrir la pagina.
//  2. Cada funcion global (las que audit-trail.js envuelve por window[nombre] y las que usan los onclick=) sigue
//     siendo `function`: se compara con tests/fixtures/superficie-clasica.json (capturado antes de partir el archivo).
//     Los nombres nuevos se permiten; los que desaparecen o cambian de tipo, no.
//  3. Los let/const de primer nivel del gestor (ambito lexico global, no son propiedades de window) siguen visibles
//     por nombre desnudo desde otros scripts.
//  4. Todo nombre que se llama desde un onclick=/onchange=/oninput=... (de index.html y de las plantillas en js/)
//     es una funcion global.
// Para regenerar la fotografia (solo cuando el cambio es intencional): SV_ACTUALIZAR_SUPERFICIE=1
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const { fuenteGestor } = require('../_fuentes-gestor.cjs');
const PY = pythonExe();
const FOTO = path.join(SRV, 'tests', 'fixtures', 'superficie-clasica.json');
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12930; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

// Nombres de let/const/var de primer nivel del gestor (a columna 0), tomados del texto.
function lexicalesDelGestor() {
  const out = new Set();
  for (const l of fuenteGestor().split(/\r?\n/)) {
    const m = /^(?:let|const|var)\s+([A-Za-z_$][\w$]*)\b/.exec(l);
    if (m) out.add(m[1]);
  }
  return [...out].sort();
}

// Nombres invocados desde atributos on*= (index.html y plantillas de js/).
const PALABRAS = new Set(['if', 'for', 'while', 'switch', 'catch', 'function', 'return', 'typeof', 'new', 'void', 'else', 'do', 'in', 'of', 'await', 'async']);
function archivosJs(dir, acc = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) archivosJs(p, acc); else if (e.name.endsWith('.js')) acc.push(p);
  }
  return acc;
}
function llamadasEnHandlers(texto) {
  const nombres = new Set();
  const re = /\bon(?:click|change|input|submit|keydown|keyup|keypress|blur|focus|dblclick|mousedown|mouseup|mouseover|mouseout|contextmenu|dragstart|dragover|drop)\s*=\s*\\?(["'])((?:(?!\1)[\s\S]){0,600}?)\\?\1/g;
  let m;
  while ((m = re.exec(texto))) {
    let v = m[2].replace(/\\(["'])/g, '$1').replace(/\$\{[^}]*\}/g, '').replace(/'\s*\+[\s\S]*?\+\s*'/g, "''");
    for (const c of v.matchAll(/(^|[^\w$.])([A-Za-z_$][\w$]*)\s*\(/g)) {
      if (!PALABRAS.has(c[2])) nombres.add(c[2]);
    }
  }
  return nombres;
}

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_sup_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });

    // Nombres propios del navegador en este mismo origen (para descontarlos de window): una pagina sin scripts.
    const vacia = await ctx.newPage();
    await vacia.goto(base + '/health');
    const propios = new Set(await vacia.evaluate(() => Object.getOwnPropertyNames(window)));
    await vacia.close();

    const pag = await ctx.newPage();
    const errores = [];
    pag.on('pageerror', (e) => errores.push(String(e.message).slice(0, 200)));
    await pag.goto(base + '/index.html', { waitUntil: 'load' });
    await pag.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 40000 });
    await esperar(2500);
    ok(errores.length === 0, 'sin errores de pagina al cargar index.html' + (errores.length ? ': ' + errores.join(' | ') : ''));

    // 2. Funciones globales
    const funciones = await pag.evaluate((propios) => {
      const set = new Set(propios);
      const out = {};
      for (const k of Object.getOwnPropertyNames(window)) {
        if (set.has(k)) continue;
        let t; try { t = typeof window[k]; } catch (_) { continue; }
        if (t === 'function') out[k] = 'function';
      }
      return out;
    }, [...propios]);
    ok(Object.keys(funciones).length > 300, 'funciones globales de la aplicacion: ' + Object.keys(funciones).length);

    // 3. let/const del gestor visibles por nombre desnudo
    const lex = lexicalesDelGestor();
    const lexicales = await pag.evaluate((nombres) => {
      const out = {};
      for (const n of nombres) { try { out[n] = new Function('return typeof ' + n)(); } catch (e) { out[n] = 'error'; } }
      return out;
    }, lex);

    if (process.env.SV_ACTUALIZAR_SUPERFICIE === '1') {
      const orden = (o) => Object.fromEntries(Object.entries(o).sort(([a], [b]) => a < b ? -1 : 1));
      fs.writeFileSync(FOTO, JSON.stringify({ funciones: orden(funciones), lexicales: orden(lexicales) }, null, 1) + '\n');
      console.log('Fotografia escrita en ' + FOTO);
    }
    const foto = JSON.parse(fs.readFileSync(FOTO, 'utf8'));
    const perdidas = Object.keys(foto.funciones).filter((n) => funciones[n] !== 'function');
    ok(perdidas.length === 0, 'ninguna funcion global desaparecio o cambio de tipo (' + Object.keys(foto.funciones).length + ' en la fotografia)' + (perdidas.length ? ': ' + perdidas.join(', ') : ''));
    const cambiadas = Object.entries(foto.lexicales).filter(([n, t]) => lexicales[n] !== t).map(([n, t]) => n + ' era ' + t + ' y ahora es ' + lexicales[n]);
    ok(cambiadas.length === 0, 'los let/const globales del gestor (' + Object.keys(foto.lexicales).length + ') siguen visibles con el mismo tipo' + (cambiadas.length ? ': ' + cambiadas.join(', ') : ''));

    // 4. onclick= y similares
    const usados = new Set();
    for (const f of [path.join(SRV, 'index.html'), ...archivosJs(path.join(SRV, 'js'))]) {
      for (const n of llamadasEnHandlers(fs.readFileSync(f, 'utf8'))) usados.add(n);
    }
    const sinFuncion = [...usados].filter((n) => !(n in funciones) && !propios.has(n));
    const CONOCIDAS_AUSENTES = new Set(JSON.parse(fs.readFileSync(path.join(SRV, 'tests', 'fixtures', 'superficie-handlers-conocidos.json'), 'utf8')));
    const nuevasAusentes = sinFuncion.filter((n) => !CONOCIDAS_AUSENTES.has(n));
    ok(usados.size > 100, 'nombres llamados desde on*= : ' + usados.size);
    ok(nuevasAusentes.length === 0, 'todo nombre llamado desde un on*= es una funcion global' + (nuevasAusentes.length ? ': ' + nuevasAusentes.join(', ') : ''));
    if (sinFuncion.length) console.log('(ya ausentes antes de partir el archivo: ' + sinFuncion.filter((n) => CONOCIDAS_AUSENTES.has(n)).join(', ') + ')');
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill();
  }
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.log('FALLA excepcion: ' + (e && e.stack || e)); process.exit(1); });
