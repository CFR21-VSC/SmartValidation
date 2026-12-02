// Task 11: el Generador IA y las planillas guardan por la API nueva de documentos (VS.Docs).
// Servidor aislado; no se llama a ningun servicio de IA (se invoca saveDocToProject con documentos armados a mano).
const fs = require('fs'), path = require('path');
const H = require('../defectos/_helper.cjs');
const { ok, sql, getJson, esperar } = H;

const piq = (code, tipo) => ({ type: tipo || 'PIQ', document: { code, version: '1.0', status: 'draft', titleEs: 'Protocolo ' + code },
  secciones: [{ id: 's1', titulo: 'Pruebas', tipo: 'tabla', cabecera: ['ID', 'Prueba'], filas: [['TC-IQ-001', 'Instalar']] }],
  controlCambios: [], matrizAprobaciones: [], trazabilidad: { recibeDe: [], alimentaA: [] } });

(async () => {
  // (c) lectura estatica
  const wiz = fs.readFileSync(path.join(__dirname, '..', '..', 'js', 'excel-validator', 'spreadsheet-wizard.js'), 'utf8');
  ok(!wiz.includes('JSON.stringify({ type: docType, data: docJson })'), 'spreadsheet-wizard ya no manda {type, data}');
  ok(/VS\.Docs\.save/.test(wiz), 'spreadsheet-wizard guarda via VS.Docs.save');
  const ui = fs.readFileSync(path.join(__dirname, '..', '..', 'js', 'ai-generator', 'wizard-ui.js'), 'utf8');
  ok(!/method:\s*'POST'/.test(ui), 'wizard-ui ya no hace POST sueltos a /documents');

  const srv = await H.iniciarServidor('gen');
  const browser = await H.chromium.launch();
  try {
    const page = await browser.newPage();
    const pid = await H.crearProyectoEnApp(page, srv.base, 'Proyecto generadores');
    ok(!!pid, 'proyecto creado: ' + pid);

    // (a) dos PIQ distintos, uno con tipo en minuscula (dato viejo)
    const r1 = await page.evaluate(([p, d]) => window.ValidationSuite.AIGenerator.saveDocToProject(p, d), [pid, piq('PIQ-MOD01')]);
    const r2 = await page.evaluate(([p, d]) => window.ValidationSuite.AIGenerator.saveDocToProject(p, d), [pid, piq('PIQ-MOD02', 'piq')]);
    ok(r1 && r1.ok && r2 && r2.ok, 'saveDocToProject ok para ambos: ' + JSON.stringify([r1, r2]));
    const filas = sql(srv, 'SELECT doc_type, code FROM documents WHERE project_id=? ORDER BY code', [pid]);
    ok(filas.length === 2 && filas.every(f => f.doc_type === 'PIQ') && filas[0].code === 'PIQ-MOD01' && filas[1].code === 'PIQ-MOD02',
      'el servidor tiene ambos PIQ, con doc_type PIQ: ' + JSON.stringify(filas));
    ok(!filas.some(f => /[a-z]/.test(f.doc_type)), 'ninguna fila con doc_type en minuscula o forma de instancia');
    const loc = await page.evaluate(() => window.packageDocs.filter(d => /^PIQ-MOD0[12]$/.test(d.code)).map(d => [d.code, d.serverRev]));
    ok(loc.length === 2 && loc.every(x => x[1] >= 1), 'las entradas locales guardan serverRev: ' + JSON.stringify(loc));

    // guardado identico (changed:false) = correcto
    const r3 = await page.evaluate(([p, d]) => window.ValidationSuite.AIGenerator.saveDocToProject(p, d), [pid, piq('PIQ-MOD01')]);
    ok(r3 && r3.ok, 'guardado identico se trata como correcto: ' + JSON.stringify(r3));

    // (b) PUT forzado a 500: el aviso menciona el codigo y el documento queda en la copia local
    await page.route('**/api/projects/*/documents/**', (route) => {
      if (route.request().method() === 'PUT') return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ ok: false, error: 'boom' }) });
      return route.continue();
    });
    await page.evaluate(([p, d]) => window.ValidationSuite.AIGenerator.saveDocToProject(p, d), [pid, piq('PIQ-MOD03')]).catch(() => {});
    const aviso = await H.hasta(() => page.evaluate(() => {
      const n = [...document.querySelectorAll('#notificationContainer .notification')].map(e => e.textContent).find(t => t.includes('PIQ-MOD03'));
      return n || null;
    }), 4000, 200);
    ok(!!aviso, 'aviso visible menciona el codigo: ' + aviso);
    ok(await page.evaluate(() => window.packageDocs.some(d => d.code === 'PIQ-MOD03')), 'el documento queda en la copia local');
    ok(sql(srv, 'SELECT 1 AS x FROM documents WHERE project_id=? AND code=?', [pid, 'PIQ-MOD03']).length === 0, 'el servidor no recibio PIQ-MOD03');
    await page.unroute('**/api/projects/*/documents/**');

    // resumen de "Guardar en proyecto": nombra los codigos que fallaron y por que
    const res = await page.evaluate(async (p) => {
      const g = window.ValidationSuite.AIGenerator;
      return typeof g._syncResumen === 'function' ? g._syncResumen([{ ok: true, code: 'A' }, { ok: false, code: 'PIQ-MOD03', reason: 'aprobado' }]) : null;
    }, pid);
    ok(typeof res === 'string' && res.includes('PIQ-MOD03') && /aprobad/i.test(res), 'resumen nombra codigo y motivo: ' + res);
  } finally {
    await browser.close();
    H.detener(srv);
    ok(await H.verificarMuerto(srv), 'servidor de prueba detenido');
  }
  process.exit(H.resumen() ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
