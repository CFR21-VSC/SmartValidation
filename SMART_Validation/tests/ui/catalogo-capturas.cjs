// Catalogo de capturas de TODAS las pantallas del sistema (marco nuevo, clasica incrustada, paginas sueltas).
// No es una prueba: no afirma nada, solo recorre y saca capturas para revisar el aspecto. Solo lectura sobre la aplicacion.
//
// Uso:  node tests/ui/catalogo-capturas.cjs <carpeta-de-salida>
// Levanta un servidor aislado en el puerto 12740 (DB_PATH y DATA_DIR en una carpeta temporal, DATABASE_URL vacio),
// siembra un proyecto de ejemplo y un usuario de cada rol, y por cada rol recorre las rutas que sus permisos le muestran
// (salen de ui/permisos.js, ui/secciones.js y ui/router.js, no estan escritas a mano). Como administrador ademas abre
// las acciones de cada barra, las pestanas internas y las paginas sueltas. Un solo navegador; al terminar lo cierra y
// detiene el servidor (verifica que el puerto ya no responde). Cada pantalla tiene 20 s: si falla, la anota y sigue.
// Salida: <carpeta>/<rol>__<seccion>__<detalle>.png y <carpeta>/_informe.json (datos de cada captura y fallos).
const { spawn, execFileSync } = require('child_process');
const http = require('http');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const pw = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { chromium } = pw;
const PY = pw.pythonExe();
const PUERTO = 12740;
const PASS = 'clave-de-prueba-1';
const LIMITE = 20000;
const PRUEBA_PUERTOS_PROHIBIDOS = [11294, 11295, 8090, 8765];
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
const salida = path.resolve(process.argv[2] || path.join(process.cwd(), 'capturas'));
const informe = { capturas: [], fallos: [], noAlcanzadas: [] };
const log = (...a) => console.log(...a);

const puertoLibre = (p) => new Promise((r) => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const limpio = (s) => String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'x';
const conLimite = (promesa, ms, etiqueta) => Promise.race([promesa, new Promise((_, rech) => setTimeout(() => rech(new Error('tiempo agotado (' + ms / 1000 + ' s): ' + etiqueta)), ms))]);

// ---------- Datos de ejemplo ----------
const PID = '11111111-1111-4111-8111-111111111111';
const NOMBRE = 'Planilla de estabilidad';
const CODIGO = 'PLA-001';
const USUARIOS = [
  { u: 'sup', d: 'Sofia Superadmin', role: 'admin', sa: true, rol: 'superadmin' },
  { u: 'adm', d: 'Lucia Fernandez', role: 'admin', rol: 'administrador' },
  { u: 'ana', d: 'Ana Analista', role: 'analyst', rol: 'analista' },
  { u: 'aud', d: 'Marta Ruiz', role: 'auditor', rol: 'auditor' }
];
const SESION_DE = { superadmin: { role: 'admin', isSuperadmin: true }, administrador: { role: 'admin', isSuperadmin: false },
  analista: { role: 'analyst', isSuperadmin: false }, auditor: { role: 'auditor', isSuperadmin: false } };
const DOCS_FIXTURE = ['hlra', 'vp', 'urs', 'ra', 'piq', 'poq'];

const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid, zlib, struct, base64
db, spec = sys.argv[1], json.load(open(sys.argv[2], encoding='utf-8'))
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
def png(w, hh):
    # imagen de ejemplo: ventana gris con barra de titulo y bloques de color (sin texto, sin datos reales)
    filas = []
    for y in range(hh):
        fila = bytearray([0])
        for x in range(w):
            if y < 36: px = (28, 52, 86)
            elif 60 < y < 90 and 40 < x < w - 40: px = (225, 230, 238)
            elif 120 < y < hh - 40 and 40 < x < 40 + (w - 80) // 3: px = (200, 214, 232)
            elif 120 < y < hh - 40 and 60 + (w - 80) // 3 < x < w - 40: px = (240, 240, 244)
            else: px = (250, 250, 252)
            fila += bytes(px)
        filas.append(bytes(fila))
    raw = b''.join(filas)
    def ch(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\\x89PNG\\r\\n\\x1a\\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, hh, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw)) + ch(b'IEND', b'')
c = sqlite3.connect(db, timeout=10)
now = time.time()
pid = spec['pid']
snap = spec['snap']
c.execute("INSERT INTO projects (id,name,system_name,cliente,status,snapshot_json,snapshot_rev,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
          (pid, spec['name'], spec['code'], 'Laboratorio de ejemplo', 'in_progress', json.dumps(snap), now, now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'write', now))
data = png(800, 450)
uri = 'data:image/png;base64,' + base64.b64encode(data).decode()
for t in snap['tests']:
    for e in t.get('evidences', []):
        if e.get('hasImage'):
            cid = (pid + '_' + t['id'] + '_evidence_' + e['uid'])
            c.execute("INSERT INTO evidence_images (compound_id,project_id,data,size_bytes,updated_at,sha256,orig_sha256) VALUES (?,?,?,?,?,?,?)",
                      (cid, pid, uri, len(uri), now, hashlib.sha256(data).hexdigest(), hashlib.sha256(data).hexdigest()))
c.execute("INSERT INTO test_executions (id,project_id,test_id,status,notes,observations,evidence_ids,finalized,executed_by,executed_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
          (pid + '_t1', pid, 't1', 'pass', 'Sin desvios.', 'Ejecucion de ejemplo.', json.dumps([pid + '_t1_evidence_u1']), 0, 'ana', now - 3600, now - 3600))
for i, d in enumerate(spec['docs']):
    c.execute("INSERT INTO documents (id,project_id,doc_type,code,title,version,rev,status,json_data,created_by,created_at,updated_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (str(uuid.uuid4()), pid, d['type'], d['code'], d['title'], 1, d.get('rev', 1), 'draft', json.dumps(d['json']), 'lucia', now - 90000 + i, 'lucia', now - 7200 * (i + 1)))
c.commit(); c.close()
`;

function snapshotEjemplo() {
  return {
    version: '3.0',
    systemInfo: { systemName: NOMBRE, systemCode: CODIGO, gampCategory: '4', cliente: 'Laboratorio de ejemplo' },
    protocols: [{ id: 'pr1', code: 'PIQ-001', name: 'Protocolo de calificación de instalación', finalized: false }],
    groups: [{ id: 'g1', name: 'Verificación de instalación', protocolId: 'pr1', finalized: false }],
    tests: [
      { id: 't1', tcId: 'TC-IQ-001', name: 'Verificación de la versión instalada', groupId: 'g1', finalized: false,
        evidences: [{ step: 1, uid: 'u1', description: 'Versión visible en la pantalla de inicio', isEmpty: false, hasImage: true },
                    { step: 2, uid: 'u2', description: '', isEmpty: true }] },
      { id: 't2', tcId: 'TC-IQ-002', name: 'Verificación de macros habilitadas', groupId: 'g1', finalized: false,
        evidences: [{ step: 1, uid: 'u3', description: 'Pendiente de ejecutar', isEmpty: true }] }
    ],
    projectData: {}, packageDocs: []
  };
}

function documentosEjemplo() {
  const docs = [];
  for (const f of DOCS_FIXTURE) {
    try {
      const j = JSON.parse(fs.readFileSync(path.join(SRV, 'tests', 'fixtures', f + '-drp-sis-001.json'), 'utf8'));
      const d = j.document || {};
      docs.push({ type: String(j.type || f).toUpperCase(), code: d.code || (f.toUpperCase() + '-001'), title: d.headerTitle || d.titleEs || f.toUpperCase(), json: j });
    } catch (e) { informe.fallos.push({ pantalla: 'siembra de ' + f, error: String(e.message || e) }); }
  }
  return docs;
}

// ---------- Servidor y Firmas simulado ----------
function firmasSimulado(clave) {
  const sellado = (t) => ({ doc_type: t, status: 'locked', locked: true, review_closed: true, approval_round: 'sealed', sealed_at: '2026-12-02T15:04:05+00:00', json_hash: 'a'.repeat(64), signers_total: 2, signers_signed: 2 });
  const enRev = (t) => ({ doc_type: t, status: 'in_review', locked: false, review_closed: false, approval_round: null, sealed_at: null, json_hash: null, signers_total: 0, signers_signed: 0 });
  const enApr = (t) => ({ doc_type: t, status: 'in_review', locked: false, review_closed: false, approval_round: 'open', sealed_at: null, json_hash: null, signers_total: 3, signers_signed: 1 });
  const srv = http.createServer((req, res) => {
    const m = /^\/bridge\/projects\/([^/]+)\/documents-status$/.exec(req.url);
    if (req.headers['x-bridge-key'] !== clave || !m) { res.writeHead(401, { 'Content-Type': 'application/json' }); return res.end('{"detail":"no"}'); }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, documents: decodeURIComponent(m[1]) === PID ? [sellado('HLRA'), enApr('VP'), enRev('URS'), enRev('RA')] : [] }));
  });
  return srv;
}

async function login(base, usuario) {
  const r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: usuario, password: PASS }) });
  if (!r.ok) throw new Error('login ' + usuario + ' ' + r.status);
  const m = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '');
  if (!m) throw new Error('sin cookie para ' + usuario);
  return m[1];
}

async function cargarModulos() {
  const leer = (f) => fs.readFileSync(path.join(SRV, 'ui', f), 'utf8');
  const imp = (f) => import('data:text/javascript;base64,' + Buffer.from(leer(f)).toString('base64'));
  return { permisos: await imp('permisos.js'), secciones: await imp('secciones.js'), router: await imp('router.js') };
}

// ---------- Capturas ----------
let cuenta = {};
let ctxAdmin = null;
async function asentar(pagina, esClasica) {
  // La clasica incrustada tarda en abrir el proyecto: se espera a "listo" (hasta 20 s) y un respiro para que pinte.
  if (esClasica) {
    try { await pagina.waitForFunction(() => { const c = document.getElementById('sv-clasica'); return c && !c.hidden && c.dataset.estado === 'listo'; }, null, { timeout: LIMITE - 4000 }); }
    catch (_) { informe.fallos.push({ pantalla: pagina.url(), error: 'la clasica no llego a "listo" en el tiempo' }); }
    await esperar(1500);
  } else await esperar(900);
}

async function alturaContenido(pagina) {
  return pagina.evaluate(() => {
    const cont = document.getElementById('sv-contenido');
    let h = cont ? cont.scrollHeight : document.documentElement.scrollHeight;
    try {
      const f = document.querySelector('#sv-clasica:not([hidden]) iframe');
      if (f && f.contentDocument) { const d = f.contentDocument; h = Math.max(h, f.getBoundingClientRect().top + Math.max(d.documentElement.scrollHeight, d.body ? d.body.scrollHeight : 0)); }
    } catch (_) { /* otro origen */ }
    return Math.ceil(h);
  }).catch(() => 900);
}

async function foto(pagina, rol, seccion, detalle, extra) {
  const base = limpio(rol) + '__' + limpio(seccion) + '__' + limpio(detalle || 'pantalla');
  cuenta[base] = (cuenta[base] || 0) + 1;
  const archivo = base + (cuenta[base] > 1 ? '-' + cuenta[base] : '') + '.png';
  const ancho = (extra && extra.ancho) || 1440, alto = (extra && extra.alto) || 900;
  let h = alto;
  if (!(extra && extra.fija)) h = Math.min(Math.max(alto, await alturaContenido(pagina)), 3200);
  if (h > alto + 40) await pagina.setViewportSize({ width: ancho, height: h });
  try { await esperar(h > alto + 40 ? 500 : 0); await pagina.screenshot({ path: path.join(salida, archivo), fullPage: !!(extra && extra.pagina), timeout: LIMITE }); }
  finally { if (h > alto + 40) await pagina.setViewportSize({ width: ancho, height: alto }).catch(() => {}); }
  const dato = await pagina.evaluate(() => {
    const txt = (e) => (e && e.textContent || '').replace(/\s+/g, ' ').trim();
    const vis = (e) => !!(e.offsetWidth || e.offsetHeight);
    const f = document.querySelector('#sv-clasica:not([hidden]) iframe');
    return {
      url: location.href, titulo: document.title, h1: txt(document.querySelector('h1')),
      nav: [...document.querySelectorAll('#sv-nav a.sv-nav__item')].map(txt),
      avisos: [...document.querySelectorAll('.sv-aviso, [role=alert]')].filter(vis).map(txt).slice(0, 4),
      botones: [...document.querySelectorAll('#sv-vista .sv-barra-acciones button, #sv-vista summary')].filter(vis).map(txt).slice(0, 30),
      clasica: !!f
    };
  }).catch(() => ({}));
  informe.capturas.push({ archivo, rol, seccion, detalle: detalle || 'pantalla', ...dato, erroresJs: (pagina._errores || []).splice(0).slice(0, 6) });
  log('  captura ' + archivo);
  return archivo;
}

// Ejecuta un paso con limite de 20 s; si falla lo anota. Si se cuelga, la pagina se reemplaza (devuelve la nueva).
async function paso(ctxRol, etiqueta, fn) {
  try {
    await conLimite(fn(ctxRol.pagina), LIMITE + 3000, etiqueta);
    return true;
  } catch (e) {
    informe.fallos.push({ pantalla: etiqueta, error: String(e && e.message || e).split('\n')[0] });
    log('  FALLO ' + etiqueta + ': ' + String(e && e.message || e).split('\n')[0]);
    try { await ctxRol.pagina.close({ runBeforeUnload: false }); } catch (_) {}
    ctxRol.pagina = await ctxRol.nueva();
    return false;
  }
}

async function nuevoContexto(browser, base, cookie, vp) {
  const ctx = await browser.newContext({ viewport: vp || { width: 1440, height: 900 }, acceptDownloads: false });
  if (cookie) await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
  const registrar = (p) => {
    p._errores = [];
    p.setDefaultTimeout(LIMITE);
    p.on('pageerror', (e) => p._errores.push('JS: ' + String(e).slice(0, 200)));
    p.on('console', (m) => { if (m.type() === 'error') p._errores.push('consola: ' + m.text().slice(0, 200)); });
    p.on('response', (r) => { try { if (r.status() >= 400 && r.url().startsWith(base) && !/favicon/.test(r.url())) p._errores.push('HTTP ' + r.status() + ' ' + r.url().replace(base, '')); } catch (_) {} });
    p.on('dialog', (d) => { p._dialogos = (p._dialogos || []).concat(d.type() + ': ' + d.message().slice(0, 120)); d.dismiss().catch(() => {}); });
    p.on('filechooser', (fc) => { p._dialogos = (p._dialogos || []).concat('selector de archivo'); fc.setFiles([]).catch(() => {}); });
    return p;
  };
  const nueva = async () => registrar(await ctx.newPage());
  return { ctx, nueva, pagina: await nueva() };
}

async function irA(pagina, base, hash) {
  // Recarga completa en cada pantalla: la clasica incrustada conserva sus ventanas abiertas entre secciones y
  // contaminaria la captura siguiente (eso se anota aparte como hallazgo, aqui se quiere ver cada pantalla limpia).
  await pagina.goto('about:blank');
  await pagina.goto(base + '/app.html' + hash, { waitUntil: 'domcontentloaded' });
  await pagina.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: LIMITE - 2000 });
  await pagina.waitForSelector('#sv-vista h1, #sv-clasica:not([hidden])', { timeout: LIMITE - 2000 });
  const clasica = await pagina.evaluate(() => { const c = document.getElementById('sv-clasica'); return !!c && !c.hidden; });
  await asentar(pagina, clasica);
}

function rutasDelRol(M, sesion, codigoDoc) {
  const { permisos: P, secciones: S, router: R } = M;
  const rutas = [];
  const g = P.navegacionGeneral(sesion);
  rutas.push({ hash: '#proyectos', seccion: 'proyectos', clave: null });
  if (P.puede(sesion, 'crear_proyecto')) rutas.push({ hash: R.buildHash({ vista: 'gestionar' }), seccion: 'gestionar', clave: 'gestionar' });
  if (g.planillas) rutas.push({ hash: R.buildHash({ vista: 'planillas' }), seccion: 'planillas', clave: 'planillas' });
  for (const s of g.admin) rutas.push({ hash: R.buildHash({ vista: 'admin', seccion: s }), seccion: 'admin-' + s, clave: 'admin/' + s });
  if (g.admin.includes('auditoria')) rutas.push({ hash: R.buildHash({ vista: 'admin', seccion: 'auditoria-local' }), seccion: 'admin-auditoria-local', clave: 'admin/auditoria-local' });
  for (const s of P.seccionesProyecto(sesion)) {
    rutas.push({ hash: R.buildHash({ vista: 'proyecto', proyectoId: PID, seccion: s }), seccion: 'proy-' + s, clave: s });
  }
  if (P.seccionesProyecto(sesion).includes('documentos') && codigoDoc) {
    rutas.push({ hash: R.buildHash({ vista: 'proyecto', proyectoId: PID, seccion: 'documentos', doc: codigoDoc }), seccion: 'proy-documentos', clave: 'documentos', detalle: 'documento-abierto' });
  }
  return rutas.filter((r) => !!r.hash && !!S);
}

// Barra de acciones visible: etiquetas de los botones directos y de "Mas acciones".
async function etiquetasBarra(pagina) {
  return pagina.evaluate(() => {
    const txt = (e) => (e.textContent || '').replace(/\s+/g, ' ').trim();
    const vis = (e) => !!(e.offsetWidth || e.offsetHeight);
    const barras = [...document.querySelectorAll('#sv-vista .sv-barra-acciones')].filter(vis);
    const salida = [];
    for (const b of barras) {
      [...b.querySelectorAll(':scope > button')].forEach((x) => salida.push({ etiqueta: txt(x), mas: false }));
      [...b.querySelectorAll('.sv-mas__panel button')].forEach((x) => salida.push({ etiqueta: txt(x), mas: true }));
    }
    return salida;
  });
}

// ---------- Programa ----------
(async () => {
  fs.mkdirSync(salida, { recursive: true });
  const SOLO = process.env.SV_SOLO === 'sueltas'; // SV_SOLO=sueltas: solo las paginas fuera del marco (no borra lo anterior)
  if (!SOLO) for (const f of fs.readdirSync(salida)) if (/\.png$/.test(f) || f === '_informe.json') fs.unlinkSync(path.join(salida, f));
  if (PRUEBA_PUERTOS_PROHIBIDOS.includes(PUERTO)) throw new Error('puerto prohibido');
  if (!(await puertoLibre(PUERTO))) throw new Error('el puerto ' + PUERTO + ' ya esta en uso: no se toca');
  const M = await cargarModulos();
  const docs = documentosEjemplo();
  const tmp = fs.mkdtempSync(path.join(process.env.SV_TMP_BASE || os.tmpdir(), 'sv_catalogo_'));
  const dbPath = path.join(tmp, 'catalogo.db');
  if (!dbPath.startsWith(tmp)) throw new Error('DB_PATH fuera de la carpeta temporal');
  const clave = 'clave-puente-' + Math.random().toString(16).slice(2);
  const firmas = firmasSimulado(clave);
  await new Promise((r) => firmas.listen(0, '127.0.0.1', r));
  const env = { ...process.env, DB_PATH: dbPath, DATA_DIR: tmp, DATABASE_URL: '', RESEND_API_KEY: '', PORT: String(PUERTO),
    FIRMAS_BASE_URL: 'http://127.0.0.1:' + firmas.address().port, BRIDGE_API_KEY: clave, FIRMA_STATUS_TTL_S: '1', FIRMA_STATUS_TTL_FALLO_S: '1',
    AUTH_SECRET_KEY: 'test-secret-' + 'x'.repeat(40) };
  delete env.ALLOW_NO_AUTH; delete env.ALLOW_NO_AUTH_LAN;
  const logSrv = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(PUERTO)], { cwd: SRV, env, stdio: ['ignore', logSrv, logSrv] });
  const base = 'http://127.0.0.1:' + PUERTO;
  let browser = null;
  try {
    let arriba = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    if (!arriba) throw new Error('el servidor no arranco (ver ' + path.join(tmp, 'server.log') + ')');
    log('servidor aislado en ' + base + ' (datos en ' + tmp + ')');
    const specPath = path.join(tmp, 'semilla.json');
    fs.writeFileSync(specPath, JSON.stringify({ pid: PID, name: NOMBRE, code: CODIGO, pass: PASS, snap: snapshotEjemplo(), docs, users: USUARIOS }));
    execFileSync(PY, ['-c', SEMILLA, dbPath, specPath]);
    const codigoDoc = (docs.find((d) => d.type === 'PIQ') || docs[0] || {}).code || null;

    browser = await chromium.launch();

    // ===== 1) Todas las rutas del marco, por rol =====
    for (const U of SOLO ? [] : USUARIOS) {
      log('== ' + U.rol);
      const cookie = await login(base, U.u);
      const R = await nuevoContexto(browser, base, cookie);
      R.ctxNav = R.ctx;
      const sesion = SESION_DE[U.rol];
      const rutas = rutasDelRol(M, sesion, codigoDoc);
      const esAdmin = U.rol === 'administrador';
      for (const ruta of rutas) {
        await paso(R, U.rol + ' ' + ruta.hash, async (p) => {
          await irA(p, base, ruta.hash);
          await foto(p, U.rol, ruta.seccion, ruta.detalle || 'pantalla');
        });
        if (!esAdmin) continue;
        // Pestanas internas de la pantalla (p. ej. Lista / Editor clasico) y recorrido de acciones, solo como administrador.
        await paso(R, U.rol + ' pestañas ' + ruta.hash, async (p) => {
          const tabs = await p.evaluate(() => [...document.querySelectorAll('#sv-vista .sv-tabs button, #sv-vista [role=tab]')].map((b) => (b.textContent || '').trim()).filter(Boolean));
          for (const t of tabs) {
            const b = p.locator('#sv-vista .sv-tabs button, #sv-vista [role=tab]', { hasText: t }).first();
            if ((await b.getAttribute('aria-pressed')) === 'true' || (await b.getAttribute('aria-selected')) === 'true') continue;
            await b.click();
            await asentar(p, await p.evaluate(() => { const c = document.getElementById('sv-clasica'); return !!c && !c.hidden; }));
            await foto(p, U.rol, ruta.seccion, 'pestana-' + t);
          }
        });
        if (ruta.detalle) continue;
        const accionesDe = ruta.clave && M.secciones.SECCIONES[ruta.clave];
        if (!accionesDe && ruta.seccion !== 'proy-documentos') continue;
        // Barra de funciones: se abre cada accion partiendo de la pantalla recien cargada.
        let lista = [];
        const modoClasicaDocs = ruta.seccion === 'proy-documentos';
        await paso(R, U.rol + ' lista de acciones ' + ruta.hash, async (p) => {
          await irA(p, base, ruta.hash);
          if (modoClasicaDocs) { await p.locator('#sv-vista .sv-tabs button', { hasText: 'Editor clásico' }).first().click(); await asentar(p, true); }
          lista = await etiquetasBarra(p);
          if (modoClasicaDocs) {
            const propias = await p.evaluate(() => [...document.querySelectorAll('#sv-vista .sv-lista-doc .sv-barra-acciones button')].map((b) => b.textContent.trim()));
            informe.capturas.push({ archivo: null, rol: U.rol, seccion: ruta.seccion, detalle: 'acciones-de-la-lista', botones: propias });
          }
        });
        log('  ' + ruta.seccion + ': ' + lista.length + ' acciones');
        let n = 0;
        for (const a of lista) {
          n++;
          await paso(R, U.rol + ' accion "' + a.etiqueta + '" en ' + ruta.seccion, async (p) => {
            await irA(p, base, ruta.hash);
            if (modoClasicaDocs) { await p.locator('#sv-vista .sv-tabs button', { hasText: 'Editor clásico' }).first().click(); await asentar(p, true); }
            p._dialogos = [];
            const barra = p.locator('#sv-vista .sv-barra-acciones:visible').last();
            if (a.mas) { await barra.locator('details.sv-mas > summary').first().click(); await esperar(200); }
            const boton = a.mas ? barra.locator('.sv-mas__panel button', { hasText: a.etiqueta }).first() : barra.locator(':scope > button', { hasText: a.etiqueta }).first();
            await boton.click({ timeout: 8000 });
            await esperar(2200);
            const f = await foto(p, U.rol, ruta.seccion, 'accion-' + String(n).padStart(2, '0') + '-' + a.etiqueta, { fija: true });
            const ult = informe.capturas[informe.capturas.length - 1];
            if (ult && ult.archivo === f) { ult.accion = a.etiqueta; ult.dialogos = (p._dialogos || []).slice(); }
            // Pestanas o secciones internas de lo que se abrio (dentro de la clasica incrustada).
            const marco = p.frameLocator('#sv-clasica iframe');
            const tabs = await marco.locator('body').evaluate(() => {
              const vis = (e) => !!(e.offsetWidth || e.offsetHeight);
              return [...document.querySelectorAll('[role=tab], .ana-tab, .tab-btn, .modal-tab, .dossier-tab, .ve-tab')].filter(vis)
                .map((e) => ({ t: (e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40), c: (e.className || '').toString(), act: /active|selected/.test(e.className) || e.getAttribute('aria-selected') === 'true' }))
                .filter((x) => x.t);
            }).catch(() => []);
            let k = 0;
            for (const t of tabs.slice(0, 10)) {
              if (t.act) continue;
              try {
                await marco.locator('[role=tab], .ana-tab, .tab-btn, .modal-tab, .dossier-tab, .ve-tab', { hasText: t.t }).first().click({ timeout: 4000 });
                await esperar(1200);
                await foto(p, U.rol, ruta.seccion, 'accion-' + String(n).padStart(2, '0') + '-' + a.etiqueta + '--pestana-' + (++k) + '-' + t.t, { fija: true });
              } catch (e) { informe.fallos.push({ pantalla: U.rol + ' pestaña "' + t.t + '" de ' + a.etiqueta, error: String(e.message).split(/\r?\n/)[0] }); }
            }
          });
        }
      }
      if (U.rol === 'administrador') ctxAdmin = R;
      else await R.ctx.close();
    }

    // ===== 2) Paginas sueltas =====
    await paginasSueltas(browser, base, await login(base, 'adm'));
    // Un cierre ordenado del contexto del administrador.
    if (ctxAdmin) await ctxAdmin.ctx.close().catch(() => {});
  } catch (e) {
    informe.fallos.push({ pantalla: 'script', error: String(e && e.stack || e) });
    log('ERROR: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    try { firmas.close(); } catch (_) {}
    await esperar(800);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    informe.puertoLiberado = !sigue;
    log(sigue ? 'ATENCION: el puerto ' + PUERTO + ' sigue respondiendo' : 'servidor detenido: el puerto ' + PUERTO + ' ya no responde');
    fs.writeFileSync(path.join(salida, SOLO ? '_informe-sueltas.json' : '_informe.json'), JSON.stringify(informe, null, 1));
    const porRol = {};
    informe.capturas.filter((c) => c.archivo).forEach((c) => { porRol[c.rol] = (porRol[c.rol] || 0) + 1; });
    log('capturas por rol: ' + JSON.stringify(porRol) + ' | fallos: ' + informe.fallos.length);
    process.exit(0);
  }
})();

// Paginas fuera del marco: login, clasica suelta (con sus desplegables), captura movil, mapa de procesos, muestra, etc.
async function paginasSueltas(browser, base, cookie) {
  // Sin sesion
  const anon = await nuevoContexto(browser, base, null);
  const otras = [
    ['login', '/login.html', 'pantalla'],
    ['sesion-terminada', '/session-ended.html', 'pantalla'],
    ['sin-acceso', '/sin-acceso.html', 'sin-sesion'],
    ['app-sin-sesion', '/app.html', 'redirige-al-login']
  ];
  for (const [clave, url, det] of otras) {
    await paso(anon, 'suelta ' + url, async (p) => {
      await p.goto(base + url, { waitUntil: 'domcontentloaded' });
      await esperar(1800);
      await foto(p, 'anonimo', clave, det, { fija: true, pagina: true });
    });
  }
  await paso(anon, 'login con error', async (p) => {
    await p.goto(base + '/login.html', { waitUntil: 'domcontentloaded' });
    await esperar(800);
    await p.locator('#username').fill('nadie'); await p.locator('#password').fill('incorrecta');
    await p.locator('#loginBtn').click();
    await esperar(1500);
    await foto(p, 'anonimo', 'login', 'credenciales-incorrectas', { fija: true, pagina: true });
  });
  await paso(anon, 'login movil (con ?mobile=)', async (p) => {
    await p.goto(base + '/?mobile=token-de-ejemplo', { waitUntil: 'domcontentloaded' });
    await esperar(1500);
    await foto(p, 'anonimo', 'login', 'con-parametro-mobile', { fija: true, pagina: true });
  });
  await anon.ctx.close();

  // Con sesion de administrador
  const A = await nuevoContexto(browser, base, cookie);
  const sueltas = [
    ['muestra', '/ui/muestra.html', 'pantalla'],
    ['process-map', '/process-map.html', 'pantalla'],
    ['sin-acceso', '/sin-acceso.html', 'con-sesion'],
    ['validator-book', '/validator-book.html', 'pantalla'],
    ['captura-movil', '/captura/', 'sin-token']
  ];
  for (const [clave, url, det] of sueltas) {
    await paso(A, 'suelta ' + url, async (p) => {
      await p.goto(base + url, { waitUntil: 'domcontentloaded' });
      await esperar(2000);
      await foto(p, 'administrador', clave, det, { fija: true, pagina: true });
    });
  }
  // Captura desde celular: sesion real creada por el servidor y vista en pantalla de telefono.
  let token = null;
  await paso(A, 'crear sesion movil', async () => {
    const r = await fetch(base + '/sync/session', { method: 'POST', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie },
      body: JSON.stringify({ project_id: PID, session_data: { projectName: NOMBRE, tests: [{ id: 't2', tcId: 'TC-IQ-002', name: 'Verificación de macros habilitadas', evidences: [{ step: 1, description: 'Pendiente' }] }] } }) });
    const j = await r.json();
    token = j.token || null;
    if (!token) throw new Error('sin token movil: ' + JSON.stringify(j).slice(0, 120));
  });
  if (token) {
    const T = await nuevoContexto(browser, base, null, { width: 390, height: 844 });
    await paso(T, 'captura movil con token', async (p) => {
      await p.goto(base + '/captura/?mobile=' + encodeURIComponent(token), { waitUntil: 'domcontentloaded' });
      await esperar(3000);
      await foto(p, 'anonimo', 'captura-movil', 'celular-con-token-390x844', { fija: true, ancho: 390, alto: 844, pagina: true });
    });
    await T.ctx.close();
  } else informe.noAlcanzadas.push({ pantalla: 'captura movil con token', motivo: 'no se pudo crear la sesion movil' });

  // Clasica suelta: pantalla inicial, con el proyecto abierto y cada desplegable de la barra superior.
  await paso(A, 'clasica suelta', async (p) => {
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await esperar(5000);
    await foto(p, 'administrador', 'clasica-suelta', 'inicio', { fija: true });
  });
  await paso(A, 'clasica suelta con proyecto', async (p) => {
    await p.evaluate((id) => window.ValidationSuite.projects.switchTo(id), PID);
    await esperar(7000);
    await foto(p, 'administrador', 'clasica-suelta', 'proyecto-abierto', { fija: true });
  });
  const menus = ['dropSuiteDoc', 'dropSuiteVal', 'dropSuitePlan', 'dropSuiteAdmin'];
  for (const m of menus) {
    await paso(A, 'clasica suelta menu ' + m, async (p) => {
      await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
      await esperar(4000);
      await p.locator('[data-dropdown="' + m + '"]').first().click({ timeout: 8000 });
      await esperar(700);
      await foto(p, 'administrador', 'clasica-suelta', 'menu-' + m, { fija: true });
    });
  }
  // Movil de la clasica suelta no aplica. Paginas que se registran como no alcanzadas.
  informe.noAlcanzadas.push({ pantalla: 'suite-revision-firmas (portal de Firmas)', motivo: 'es otro servicio (carpeta suite-revision-firmas/), no corre con este servidor' });
  await A.ctx.close();
}
