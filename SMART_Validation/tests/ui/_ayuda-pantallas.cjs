// Ayudas compartidas de las pruebas e2e de Documentos y Resumen: servidor aislado (puertos 13050-13099),
// Firmas simulado y siembra de datos inventados. Este archivo solo exporta funciones.
const { spawn, execFileSync } = require('child_process');
const http = require('http');
const fs = require('fs'), path = require('path'), net = require('net');
const pw = require('../_playwright.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = pw.pythonExe();
const PASS = 'clave-de-prueba-1';
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const usados = new Set();
async function puertoLibre() {
  const d = Number(process.env.SV_PUERTO_BASE) || 13050;
  const tope = process.env.SV_PUERTO_BASE ? d + 50 : 13100;
  for (let p = d; p < tope; p++) if (!usados.has(p) && await prueba(p)) { usados.add(p); return p; }
  throw new Error('sin puerto libre desde ' + d);
}

const SEMILLA = [
  'import sqlite3, sys, json, os, hashlib, time, uuid',
  'db, spec = sys.argv[1], json.loads(sys.stdin.buffer.read().decode("utf-8"))',
  'def h(p):',
  '    salt = os.urandom(16)',
  "    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())",
  'c = sqlite3.connect(db, timeout=10)',
  'now = time.time()',
  "for pr in spec['projects']:",
  "    pid, name = pr[0], pr[1]; code = pr[2] if len(pr) > 2 else 'SYS-' + pr[0][:4]",
  '    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, name, code, \'Cliente\', \'in_progress\', now, now))',
  "for u in spec.get('users', []):",
  '    uid = str(uuid.uuid4())',
  '    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (uid, u[\'u\'], u[\'d\'], None, h(spec[\'pass\']), u[\'role\'], 1, 0, 0, 0, None, now, now))',
  "    for pr in spec['projects']:", "        pid = pr[0]",
  '        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, \'write\', now))',
  "for i, d in enumerate(spec.get('docs', [])):",
  '    c.execute("INSERT INTO documents (id,project_id,doc_type,code,title,version,rev,status,json_data,created_by,created_at,updated_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (str(uuid.uuid4()), d[\'p\'], d[\'t\'], d[\'code\'], d[\'title\'], 1, d.get(\'rev\', 1), \'draft\', json.dumps(d[\'json\']) if \'json\' in d else \'{}\', \'maria\', now - 1000 + i, d.get(\'by\', \'maria\'), d[\'at\']))',
  "for e in spec.get('exec', []):",
  '    c.execute("INSERT INTO test_executions (id,project_id,test_id,status,notes,observations,evidence_ids,finalized,executed_by,executed_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (e[\'p\'] + \'_\' + e[\'id\'], e[\'p\'], e[\'id\'], e[\'status\'], \'\', \'\', \'[]\', e.get(\'fin\', 0), \'maria\', now, now))',
  'c.commit(); c.close()'
].join('\n');
const sembrar = (dbPath, spec) => execFileSync(PY, ['-c', SEMILLA, dbPath], { input: JSON.stringify(spec) });   // por la entrada estandar: en Windows los argumentos topan en ~32 KB

// Entradas que "devuelve" Firmas.
const sellado = (t) => ({ doc_type: t, status: 'locked', locked: true, review_closed: true, approval_round: 'sealed', sealed_at: '2026-12-02T15:04:05+00:00', json_hash: 'a'.repeat(64), signers_total: 2, signers_signed: 2 });
const enRevision = (t) => ({ doc_type: t, status: 'in_review', locked: false, review_closed: false, approval_round: null, sealed_at: null, json_hash: null, signers_total: 0, signers_signed: 0 });
const enAprobacion = (t) => ({ doc_type: t, status: 'in_review', locked: false, review_closed: false, approval_round: 'open', sealed_at: null, json_hash: null, signers_total: 3, signers_signed: 1 });

const { esperarListo } = require('../_listo.cjs');
const matar = (pid) => { try { execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) {} };
// opciones: { auth: bool, conFirmas: bool }. firmas.docs[idProyecto] = lista de entradas; firmas.modo = 'ok' | 'caido'.
async function arrancar(opciones) {
  const o = opciones || {};
  const baseTmp = pw.tmpBase('ui');
  fs.mkdirSync(baseTmp, { recursive: true });
  const CLAVE = 'clave-puente-' + Math.random().toString(16).slice(2);
  const firmas = { modo: 'ok', docs: {}, firmantes: {} };
  let firmasSrv = null;
  if (o.conFirmas) {
    firmasSrv = http.createServer((req, res) => {
      const ms = /^\/bridge\/projects\/([^/]+)\/sealed-signers$/.exec(req.url);   // firmantes sellados (firmas.firmantes[idProyecto])
      if (ms && req.headers['x-bridge-key'] === CLAVE && firmas.modo !== 'caido') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        return res.end(JSON.stringify({ ok: true, entries: firmas.firmantes[decodeURIComponent(ms[1])] || [] }));
      }
      const m = /^\/bridge\/projects\/([^/]+)\/documents-status$/.exec(req.url);
      if (req.headers['x-bridge-key'] !== CLAVE || !m) { res.writeHead(401, { 'Content-Type': 'application/json' }); return res.end('{"detail":"no"}'); }
      if (firmas.modo === 'caido') { res.writeHead(503, { 'Content-Type': 'application/json' }); return res.end('{"detail":"caido"}'); }
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ok: true, documents: firmas.docs[decodeURIComponent(m[1])] || [] }));
    });
    await new Promise((r) => firmasSrv.listen(0, '127.0.0.1', r));
  }
  let port, tmp, dbPath, srv, base;
  for (let intento = 1; ; intento++) {
    port = await puertoLibre();
    if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
    tmp = fs.mkdtempSync(path.join(baseTmp, 'sv_pant_'));
    dbPath = path.join(tmp, 't.db');
    const env = { ...process.env, ...(o.env || {}), DB_PATH: dbPath, DATA_DIR: tmp, DATABASE_URL: '', RESEND_API_KEY: '', PORT: String(port),
      SV_SIN_DOTENV: '1',   // un servidor de prueba nunca lee el .env local
      FIRMAS_BASE_URL: firmasSrv ? 'http://127.0.0.1:' + firmasSrv.address().port : '', BRIDGE_API_KEY: firmasSrv ? CLAVE : '',
      FIRMA_STATUS_TTL_S: '1', FIRMA_STATUS_TTL_FALLO_S: '1' };
    delete env.ALLOW_NO_AUTH_LAN;
    if (o.auth) { delete env.ALLOW_NO_AUTH; env.AUTH_SECRET_KEY = 'test-secret-' + 'x'.repeat(40); }
    else { env.ALLOW_NO_AUTH = 'true'; delete env.AUTH_SECRET_KEY; }
    const logPath = path.join(tmp, 'server.log');
    const log = fs.openSync(logPath, 'w');
    srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
    base = `http://127.0.0.1:${port}`;
    let r;
    try { r = await esperarListo(srv, base, port, logPath, 60000); } catch (e) { matar(srv.pid); if (firmasSrv) { try { firmasSrv.close(); } catch (_) {} } throw e; }
    if (r === 'ok') break;
    matar(srv.pid);                                  // otro servidor se quedo con el puerto: se prueba con otro
    if (intento >= 5) { if (firmasSrv) { try { firmasSrv.close(); } catch (_) {} } throw new Error('no se consiguio un puerto propio tras 5 intentos'); }
  }
  const detener = async () => {
    matar(srv.pid);
    if (firmasSrv) { try { firmasSrv.close(); } catch (_) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    return !sigue;
  };
  return { base, port, pid: srv.pid, tmp, dbPath, firmas, detener };
}

async function login(base, usuario) {
  // El servidor cierra la conexion tras cada respuesta; con la maquina cargada un pedido puede toparse con una conexion
  // ya cerrada ("fetch failed"). Un fallo de red (no una respuesta del servidor) se reintenta; el pedido no llego a procesarse.
  let r;
  for (let intento = 1; ; intento++) {
    try { r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: usuario, password: PASS }) }); break; }
    catch (e) { if (intento >= 3) throw e; await esperar(300); }
  }
  if (!r.ok) throw new Error('login ' + usuario + ' ' + r.status);
  const m = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '');
  if (!m) throw new Error('sin cookie para ' + usuario);
  return m[1];
}

// Reglas de la interfaz nueva sobre los archivos indicados (rutas relativas a SMART_Validation/).
function archivosLimpios(archivos) {
  const malos = [];
  for (const f of archivos) {
    const t = fs.readFileSync(path.join(SRV, f), 'utf8');
    for (const [nombre, re] of [['innerHTML', /innerHTML|outerHTML|insertAdjacentHTML/], ['style=', /style\s*=/], ['.style.', /\.style\b/],
      ['onclick=', /\bon[a-z]+\s*=/i], ['alert(', /\balert\s*\(/], ['confirm(', /\bconfirm\s*\(/], ['prompt(', /\bprompt\s*\(/],
      ['color literal', /#[0-9a-fA-F]{3,8}\b/]]) if (re.test(t)) malos.push(f + ': ' + nombre);
  }
  return malos;
}

module.exports = { SRV, PY, PASS, esperar, arrancar, sembrar, login, sellado, enRevision, enAprobacion, archivosLimpios, chromium: pw.chromium, pw };
