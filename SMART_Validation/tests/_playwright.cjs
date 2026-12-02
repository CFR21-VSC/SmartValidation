// Resuelve Playwright, Python y carpetas de trabajo para las pruebas e2e, sin rutas fijas de ninguna maquina.
// Playwright, en orden: (1) variable SV_NODE_MODULES (carpeta node_modules), (2) el camino historico (skill
// gxp-evidencias, relativo a la raiz del repo), (3) node_modules subiendo directorios desde este archivo (cubre un
// worktree anidado bajo .worktrees/), (4) la raiz comun de git (`git rev-parse --git-common-dir` -> carpeta padre =
// checkout principal), donde suele vivir node_modules cuando se trabaja en un worktree.
// Python: SV_PYTHON, o el .venv de SMART_Validation (de este checkout o del principal), o `python` del sistema.
const path = require('path');
const fs = require('fs');
const os = require('os');
const { execFileSync } = require('child_process');

const repoRoot = path.resolve(__dirname, '..', '..');
const svDir = path.resolve(__dirname, '..');

let _principal;
function checkoutPrincipal() {
  if (_principal !== undefined) return _principal;
  _principal = null;
  try {
    const out = execFileSync('git', ['rev-parse', '--git-common-dir'], { cwd: __dirname, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    if (out) _principal = path.dirname(path.resolve(__dirname, out));
  } catch (_) { /* sin git: se usan los otros candidatos */ }
  return _principal;
}

function candidatos() {
  const lista = [];
  const mods = ['@playwright/test', 'playwright'];
  if (process.env.SV_NODE_MODULES) for (const m of mods) lista.push(path.join(process.env.SV_NODE_MODULES, m));
  lista.push(path.resolve(repoRoot, '.claude/skills/gxp-evidencias/node_modules/playwright'));
  let dir = __dirname;
  for (;;) {
    for (const m of mods) lista.push(path.join(dir, 'node_modules', m));
    const sup = path.dirname(dir);
    if (sup === dir) break;
    dir = sup;
  }
  const principal = checkoutPrincipal();
  if (principal) {
    lista.push(path.join(principal, '.claude/skills/gxp-evidencias/node_modules/playwright'));
    for (const m of mods) lista.push(path.join(principal, 'node_modules', m));
  }
  return lista;
}

function cargarPlaywright() {
  const probados = [];
  for (const c of candidatos()) {
    probados.push(c);
    if (!fs.existsSync(c)) continue;
    try { const m = require(c); if (m && m.chromium) return m; } catch (_) { /* siguiente */ }
  }
  throw new Error('No se encontro Playwright (defini SV_NODE_MODULES). Candidatos probados: ' + probados.join(' | '));
}

function pythonExe() {
  if (process.env.SV_PYTHON) return process.env.SV_PYTHON;
  const rel = process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python'];
  const cands = [path.join(svDir, '.venv', ...rel)];
  const principal = checkoutPrincipal();
  if (principal) cands.push(path.join(principal, 'SMART_Validation', '.venv', ...rel));
  return cands.find((p) => fs.existsSync(p)) || 'python';
}

// Carpeta temporal propia (os.tmpdir()/sv_tests_<nombre>); quien la usa crea subcarpetas con mkdtemp y las borra.
function tmpBase(nombre) {
  return process.env.SV_TMP_BASE || path.join(os.tmpdir(), 'sv_tests_' + nombre);
}

const pw = cargarPlaywright();
module.exports = { chromium: pw.chromium, playwright: pw, repoRoot, svDir, pythonExe, tmpBase, checkoutPrincipal };
