// Resuelve Playwright para los e2e_*.cjs sin depender de un único camino.
// Candidatos, en orden: (1) el camino histórico (skill gxp-evidencias, relativo a la raíz del repo),
// (2) @playwright/test / playwright en node_modules subiendo directorios desde este archivo
// (cubre un worktree anidado bajo .worktrees/), (3) la raíz del checkout principal.
const path = require('path');
const fs = require('fs');

function candidatos() {
  const lista = [];
  const raiz = path.resolve(__dirname, '..', '..');
  lista.push(path.resolve(raiz, '.claude/skills/gxp-evidencias/node_modules/playwright'));
  let dir = __dirname;
  for (;;) {
    for (const mod of ['@playwright/test', 'playwright']) lista.push(path.join(dir, 'node_modules', mod));
    const sup = path.dirname(dir);
    if (sup === dir) break;
    dir = sup;
  }
  const principal = 'C:/Users/fjbon/OneDrive/Escritorio/SMART Validation';
  lista.push(path.join(principal, '.claude/skills/gxp-evidencias/node_modules/playwright'));
  for (const mod of ['@playwright/test', 'playwright']) lista.push(path.join(principal, 'node_modules', mod));
  return lista;
}

function cargarPlaywright() {
  const probados = [];
  for (const c of candidatos()) {
    probados.push(c);
    if (!fs.existsSync(c)) continue;
    try { const m = require(c); if (m && m.chromium) return m; } catch (_) { /* siguiente */ }
  }
  throw new Error('No se encontro Playwright. Candidatos probados:\n  ' + probados.join('\n  '));
}

module.exports = cargarPlaywright();
