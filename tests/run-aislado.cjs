// Corre toda la suite Playwright de la raiz contra servidores AISLADOS (base temporal,
// puertos libres, sin tocar el 11294 / 8090 / 8765 ni las bases reales).
//   node tests/run-aislado.cjs [args extra de playwright, ej. tests/suite-firmas-phases.spec.js]
// Variables opcionales: SV_PYTHON (python de server.py), FIRMAS_PYTHON (python de Firmas),
// SV_TMP_ROOT (carpeta donde crear la temporal).
const { spawn, spawnSync } = require('child_process');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const http = require('http');

const ROOT = path.resolve(__dirname, '..');
const SV_DIR = path.join(ROOT, 'SMART_Validation');
const FIRMAS_DIR = path.join(SV_DIR, 'suite-revision-firmas');
// Python de server.py: SV_PYTHON, o el .venv del worktree / del checkout principal, o `python`.
const SV_PYTHON = process.env.SV_PYTHON || [
  path.join(SV_DIR, '.venv', 'Scripts', 'python.exe'),
  path.join(ROOT, '..', '..', 'SMART_Validation', '.venv', 'Scripts', 'python.exe'),
].find((p) => fs.existsSync(p)) || 'python';
// Firmas necesita httpx, pypdf, email_validator: el venv de SV puede no tenerlos -> python del sistema.
const FIRMAS_PYTHON = process.env.FIRMAS_PYTHON || 'python';
const BRIDGE_KEY = 'clave-puente-solo-para-pruebas';

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); });
    s.on('error', reject);
  });
}
function httpGet(url) {
  return new Promise((resolve) => {
    const r = http.get(url, (res) => { res.resume(); resolve(res.statusCode); });
    r.on('error', () => resolve(0));
    r.setTimeout(2000, () => { r.destroy(); resolve(0); });
  });
}
async function waitUp(url, name, child, log) {
  for (let i = 0; i < 120; i++) {
    if (child.exitCode !== null) throw new Error(`${name} termino antes de arrancar. Log: ${log}`);
    const st = await httpGet(url);
    if (st > 0) return;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`${name} no respondio en 60 s. Log: ${log}`);
}
function killTree(child) {
  if (!child || child.exitCode !== null) return;
  try { spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) {}
}

(async () => {
  const tmpRoot = process.env.SV_TMP_ROOT || os.tmpdir();
  fs.mkdirSync(tmpRoot, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(tmpRoot, 'sv-aislado-'));
  const children = [];
  let code = 1;
  try {
    const svPort = await freePort();
    const fiPort = await freePort();
    const svUrl = `http://127.0.0.1:${svPort}`;
    const fiUrl = `http://127.0.0.1:${fiPort}`;
    const dataDir = path.join(tmp, 'sv-data');
    fs.mkdirSync(dataDir, { recursive: true });

    // --- Suite de Firmas (FastAPI), con su propia base temporal
    const fiLog = path.join(tmp, 'firmas.log');
    const fiEnv = {
      ...process.env,
      RF_DB_PATH: path.join(tmp, 'revision_firmas.db'),
      RF_AUTH_SECRET_KEY: 'secreto-solo-para-pruebas-aisladas',
      RF_APP_BASE_URL: fiUrl,
      RF_SUPERADMIN_USERNAME: 'adminfirmas',
      RF_SUPERADMIN_PASSWORD: 'Pruebas-aisladas-1',
      RF_SUPERADMIN_EMAIL: 'adminfirmas@example.com',
      RF_PBKDF2_ITERS: '1000',
      BRIDGE_API_KEY: BRIDGE_KEY,
      VALIDACION_BASE_URL: svUrl,
      RESEND_API_KEY: '',
      DATABASE_URL: '',
      ENV: 'development',
    };
    const fi = spawn(FIRMAS_PYTHON, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(fiPort)],
      { cwd: FIRMAS_DIR, env: fiEnv, stdio: ['ignore', fs.openSync(fiLog, 'w'), fs.openSync(fiLog, 'a')] });
    fi.on('error', (e) => console.error('[aislado] no pudo lanzar Firmas:', e.message));
    children.push(fi);

    // --- server.py aislado
    const svLog = path.join(tmp, 'server.log');
    const svEnv = {
      ...process.env,
      ALLOW_NO_AUTH: 'true',
      DB_PATH: path.join(dataDir, 'smart_validation.db'),
      DATA_DIR: dataDir,
      DATABASE_URL: '',
      PORT: String(svPort),
      FIRMAS_BASE_URL: fiUrl,
      BRIDGE_API_KEY: BRIDGE_KEY,
      ENV: 'development',
      PYTHONIOENCODING: 'utf-8',
    };
    delete svEnv.ALLOW_NO_AUTH_LAN;
    const sv = spawn(SV_PYTHON, [path.join(SV_DIR, 'server.py'), String(svPort)],
      { cwd: SV_DIR, env: svEnv, stdio: ['ignore', fs.openSync(svLog, 'w'), fs.openSync(svLog, 'a')] });
    sv.on('error', (e) => console.error('[aislado] no pudo lanzar server.py:', e.message));
    children.push(sv);

    await waitUp(`${svUrl}/api/projects/`, 'server.py', sv, svLog);
    await waitUp(`${fiUrl}/`, 'Suite de Firmas', fi, fiLog);
    console.log(`[aislado] server.py ${svUrl}  |  Firmas ${fiUrl}  |  temporal ${tmp}`);

    const extra = process.argv.slice(2);
    const npx = process.platform === 'win32' ? 'npx.cmd' : 'npx';
    const r = spawnSync(npx, ['playwright', 'test', ...extra], {
      cwd: ROOT, stdio: 'inherit', shell: process.platform === 'win32',
      env: { ...process.env, SV_BASE_URL: svUrl, FIRMAS_BASE_URL: fiUrl, BRIDGE_API_KEY: BRIDGE_KEY,
        FIRMAS_USER: 'adminfirmas', FIRMAS_PASS: 'Pruebas-aisladas-1', SV_HEADED: '' },
    });
    code = r.status === null ? 1 : r.status;
  } catch (e) {
    console.error('[aislado] ERROR:', e.message);
  } finally {
    children.forEach(killTree);
    await new Promise((r) => setTimeout(r, 800));
    try { fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch (e) { console.error('[aislado] no se pudo borrar', tmp, e.message); }
  }
  process.exit(code);
})();
