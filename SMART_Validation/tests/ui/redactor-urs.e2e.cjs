// Prueba e2e del flujo del URS dentro de la pantalla «Redactar documentos» (#proyecto/<id>/redactor-urs, alias de redactar con el URS elegido): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. Los servidores de prueba se detienen siempre al terminar.
// Una cosa pesada por vez: primero el servidor con el redactor apagado, se lo detiene, y recién después el encendido.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';   // completo, sin URS: modo nuevo
const P2 = '22222222-2222-4222-8222-222222222222';   // incompleto: faltan requisitos previos
const P3 = '33333333-3333-4333-8333-333333333333';   // completo, con URS: modo agregar
const P4 = '44444444-4444-4444-8444-444444444444';   // completo, sin consentimiento
const CAPTURA = process.env.SV_CAPTURA_REDACTOR || '';
const sembrarProyecto = (db, pid, guion, ...banderas) => execFileSync(A.PY, ['-I', path.join(__dirname, '_sembrar_redactor_urs.py'), db, pid, guion, ...banderas], { stdio: 'pipe' });
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await A.esperar(paso); } return null; };

async function memoriaLibreGb() {
  try {
    const out = execFileSync('powershell', ['-NoProfile', '-Command', '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'], { encoding: 'utf8' });
    return Number(out.trim()) / 1048576;
  } catch (_) { return 99; }
}

function envServidor(guion, extra) {
  return { AGENTES_HABILITADOS: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
    AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', ...extra };
}
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1, P2, P3, P4] }, { u: 'ana', d: 'Analista', role: 'analyst', projects: [P1, P2, P3, P4] }];
const proyectos = [[P1, 'Planilla de estabilidad', 'LAB-014'], [P2, 'Proyecto incompleto', 'LAB-015'], [P3, 'Proyecto con URS', 'LAB-016'], [P4, 'Sin consentimiento', 'LAB-017']];

async function ir(p, base, pid) { await p.goto('about:blank'); await p.goto(base + '/#proyecto/' + pid + '/redactor-urs', { waitUntil: 'domcontentloaded' }); }

async function abrirPagina(browser, s, usuario) {
  const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, usuario), url: s.base }]);
  const pg = await c.newPage();
  pg.errores = [];
  pg.on('pageerror', (e) => pg.errores.push(String(e)));
  pg.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) pg.errores.push(m.text()); });
  return pg;
}

(async () => {
  let s = null, browser = null;
  const libre = await memoriaLibreGb();
  if (libre < 8) { console.log('FALLA memoria libre insuficiente para abrir un navegador: ' + libre.toFixed(1) + ' GB (se piden 8)'); process.exit(1); }
  ok(true, 'memoria libre suficiente: ' + libre.toFixed(1) + ' GB');
  const malos = A.archivosLimpios(['ui/redactar-logica.js', 'ui/screens/redactar.js']);
  ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_rur_'));
  const guionReal = path.join(tmp, 'guion.json'), guionAux = path.join(tmp, 'aux.json');
  try {
    // ── 1. redactor apagado: la sección no existe ────────────────────────────────────────────────────────────
    s = await A.arrancar({ auth: true, env: envServidor(guionReal, { REDACTORES_HABILITADOS: 'NINGUNO' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    sembrarProyecto(s.dbPath, P1, guionReal);
    browser = await A.chromium.launch();
    let p = await abrirPagina(browser, s, 'adm');
    await p.goto(s.base + '/#proyecto/' + P1 + '/ficha', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-nav__item:has-text("Mapa del proceso"), .sv-nav__item:has-text("Resumen")').first().waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-nav a:has-text("Redactar")').count()) === 0, 'con el redactor apagado la entrada no está en el menú');
    await ir(p, s.base, P1);
    await p.waitForFunction(() => !/redactor/.test(location.hash), null, { timeout: 20000 });
    ok(!/redactor/.test(await p.evaluate(() => location.hash)), 'entrar directo por la dirección con el redactor apagado devuelve a otra sección');
    await p.context().close();
    ok(await s.detener(), 'el servidor con el redactor apagado se detuvo'); s = null;

    // ── 2. redactor encendido ─────────────────────────────────────────────────────────────────────────────────
    s = await A.arrancar({ auth: true, env: envServidor(guionReal, { REDACTORES_HABILITADOS: 'URS' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    sembrarProyecto(s.dbPath, P2, guionAux, '--incompleto');
    sembrarProyecto(s.dbPath, P3, guionAux, '--con-urs');
    sembrarProyecto(s.dbPath, P4, guionAux, '--sin-consentimiento');
    sembrarProyecto(s.dbPath, P1, guionReal);                      // el último: el guion de las tandas lleva el id del documento de este proyecto
    p = await abrirPagina(browser, s, 'adm');

    // requisitos faltantes
    await ir(p, s.base, P2);
    await p.locator('.sv-redactor-panel').first().waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-nav a:has-text("Redactar")').count()) === 1, 'con el redactor encendido la entrada aparece en el menú del administrador');
    ok((await p.locator('h1').innerText()).trim() === 'Redactar documentos', 'el título es «Redactar documentos»');
    const faltas = await p.locator('.sv-redactor-req-previo--falta').count();
    ok(faltas >= 4, 'el proyecto incompleto muestra lo que falta (' + faltas + ' requisitos en falta)');
    const textoReq = await p.locator('.sv-redactor-panel').first().innerText();
    ok(/Todavía no hay un mapa del proceso/.test(textoReq) && /HLRA/.test(textoReq) && /consentimiento/i.test(textoReq), 'los faltantes se explican en lenguaje claro, con el consentimiento incluido');
    ok((await p.locator('button:has-text("Estimar costo")').count()) === 0 && (await p.locator('button:has-text("Confirmar máximo y redactar")').count()) === 0, 'con requisitos faltantes no se ofrece estimar ni redactar');
    ok((await p.locator('a:has-text("Ir al mapa del proceso")').count()) === 1, 'cada faltante lleva el enlace a donde se arregla');

    // sin consentimiento
    await ir(p, s.base, P4);
    await p.locator('button:has-text("Ver y dar el consentimiento")').waitFor({ timeout: 20000 });
    ok((await p.locator('button:has-text("Estimar costo")').count()) === 0, 'sin consentimiento tampoco se ofrece redactar y se ofrece darlo');

    // modo agregar: dicho explícitamente
    await ir(p, s.base, P3);
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 20000 });
    ok(/no renumera lo existente/.test(await p.locator('.sv-redactor-panel:has(h2:text("Estimar y confirmar"))').innerText()), 'con un URS existente dice que agrega sin renumerar lo existente');

    // flujo completo en P1
    await ir(p, s.base, P1);
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-redactor-req-previo--falta').count()) === 0 && (await p.locator('.sv-redactor-pasos [aria-current="step"]').innerText()).includes('Estimar'), 'con todo en orden el paso actual es «Estimar y confirmar»');
    ok(/crear desde cero/.test(await p.locator('.sv-redactor-panel:has(h2:text("Estimar y confirmar"))').innerText()), 'sin URS previo dice que se crea desde cero');
    // error con mensaje claro: límite por minuto (429), una sola vez
    await p.route('**/redactor/URS/estimar', (r) => r.fulfill({ status: 429, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'limite', error: 'x' }) }), { times: 1 });
    await p.click('button:has-text("Estimar costo")');
    await p.locator('.sv-aviso--error:has-text("Demasiadas solicitudes")').waitFor({ timeout: 10000 });
    ok(true, 'un 429 muestra «Demasiadas solicitudes» en lugar del texto crudo');
    await p.click('button:has-text("Estimar costo")');
    await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
    const datos = await p.locator('.sv-redactor-datos').innerText();
    ok(/Tandas\s*3/.test(datos) && /Máximo/.test(datos) && /Saldo del proyecto\s*USD/.test(datos) && /Costo estimado\s*USD/.test(datos), 'la estimación muestra tandas, estimado, máximo y saldo: ' + datos.replace(/\s+/g, ' '));
    ok((await p.locator('.sv-redactor-plan li').count()) === 3, 'el plan lista las tres tandas');
    await p.click('button:has-text("Confirmar máximo y redactar")');
    await p.locator('h2:text("Avance")').waitFor({ timeout: 20000 });
    ok(true, 'al confirmar aparece el avance');
    await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
    ok((await p.locator('.sv-redactor-req').count()) === 3 && (await p.locator('.sv-redactor-grupo').count()) === 3, 'terminó y la propuesta tiene 3 requisitos en 3 grupos');
    ok(await p.locator('.sv-redactor-pasos [aria-current="step"]').innerText().then((t) => t.includes('Revisar')), 'el paso actual pasa a «Revisar la propuesta»');
    ok((await p.locator('.sv-redactor-marca:has-text("sin confirmar")').count()) >= 6 && (await p.locator('.sv-redactor-sugerencia:has-text("Sugerencia del agente")').count()) >= 6, 'tipo y criticidad figuran «sin confirmar», con la sugerencia del agente al lado, hasta que la persona los elige');
    ok((await p.locator('button:has-text("Confirmar todos")').count()) === 0, 'no hay «Confirmar todos»: tipo y criticidad se eligen requisito por requisito');
    ok(await p.locator('button:has-text("Guardar URS")').isDisabled(), 'Guardar URS está deshabilitado mientras hay requisitos sin confirmar');
    ok(/Pendientes de decidir/.test(await p.locator('.sv-redactor-contadores').innerText()) && /3\s*Pendientes de decidir/.test(await p.locator('.sv-redactor-contadores').innerText()), 'el contador muestra 3 pendientes de decidir');
    ok(/Cobertura/.test(await p.locator('.sv-redactor-cobertura').innerText()), 'se muestra la cobertura');

    // revisar: aceptar el 1, editar el 2, descartar y volver a pendiente el 3 y confirmar su grupo
    await p.getByRole('button', { name: 'Aceptar requisito 1', exact: true }).click();
    await p.locator('.sv-redactor-req').nth(0).locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Tipo»/.test(await p.locator('.sv-redactor-req').nth(0).locator('[role="alert"]').innerText()), 'aceptar sin elegir tipo y criticidad se rechaza en pantalla');
    await p.getByLabel('Tipo del requisito 1', { exact: true }).selectOption('M');
    await p.getByLabel('Criticidad del requisito 1', { exact: true }).selectOption('ALTO');
    await p.getByRole('button', { name: 'Aceptar requisito 1', exact: true }).click();
    await p.locator('.sv-redactor-req:nth-of-type(1) .sv-pildora:has-text("Aceptado")').first().waitFor({ timeout: 15000 }).catch(() => {});
    ok((await p.locator('.sv-redactor-req').nth(0).innerText()).includes('Aceptado'), 'aceptar deja el requisito 1 como Aceptado');
    ok((await p.locator('.sv-redactor-req').nth(0).locator('.sv-redactor-marca--ok').count()) === 2, 'aceptar confirma tipo y criticidad');
    await p.getByLabel('Tipo del requisito 2', { exact: true }).selectOption('M');
    await p.getByLabel('Criticidad del requisito 2', { exact: true }).selectOption('ALTO');
    await p.getByRole('button', { name: 'Editar requisito 2', exact: true }).click();
    const caja = p.locator('.sv-redactor-edicion textarea');
    await caja.fill('Registrar');
    await p.getByRole('button', { name: 'Guardar texto del requisito 2', exact: true }).click();
    ok(/entre 20 y 300 caracteres/.test(await p.locator('.sv-redactor-edicion [role="alert"]').innerText()), 'un texto de menos de 20 caracteres se rechaza con un mensaje claro');
    await p.locator('.sv-redactor-edicion textarea').fill('Registrar cada muestra recibida con su código único, la fecha y el analista que la recibe');
    await p.getByRole('button', { name: 'Guardar texto del requisito 2', exact: true }).click();
    await p.locator('.sv-redactor-req').nth(1).locator('.sv-pildora:has-text("Editado")').waitFor({ timeout: 15000 });
    ok((await p.locator('.sv-redactor-req').nth(1).innerText()).includes('el analista que la recibe'), 'editar guarda el texto nuevo y lo acepta');
    await p.getByRole('button', { name: 'Descartar requisito 3', exact: true }).click();
    await p.locator('.sv-redactor-req').nth(2).locator('.sv-pildora:has-text("Descartado")').waitFor({ timeout: 15000 });
    ok(true, 'descartar marca el requisito 3');
    await p.getByRole('button', { name: 'Volver a pendiente requisito 3', exact: true }).click();
    await p.locator('.sv-redactor-req').nth(2).locator('.sv-pildora:has-text("Propuesto")').waitFor({ timeout: 15000 });
    await p.getByLabel('Tipo del requisito 3', { exact: true }).selectOption('D');
    await p.getByLabel('Criticidad del requisito 3', { exact: true }).selectOption('MEDIO');
    await p.getByRole('button', { name: 'Aceptar requisito 3', exact: true }).click();
    await p.locator('.sv-redactor-req').nth(2).locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
    ok(/3\s*Aceptados/.test(await p.locator('.sv-redactor-contadores').innerText()) && /0\s*Pendientes de decidir/.test(await p.locator('.sv-redactor-contadores').innerText()), 'aceptar el tercero deja 3 aceptados y 0 pendientes');
    ok(await p.locator('button:has-text("Guardar URS")').isEnabled(), 'con todo confirmado, Guardar URS se habilita');
    if (CAPTURA) { fs.mkdirSync(path.dirname(CAPTURA), { recursive: true }); await p.setViewportSize({ width: 1400, height: 1500 }); await p.locator('h2:text("Revisar la propuesta")').scrollIntoViewIfNeeded(); await p.screenshot({ path: CAPTURA }); await p.setViewportSize({ width: 1400, height: 900 }); }

    // error cerrado del servidor al guardar: se muestra con los ids y no se guarda nada
    await p.route('**/guardar', (r) => r.fulfill({ status: 409, contentType: 'application/json',
      body: JSON.stringify({ ok: false, reason: 'bloqueos_de_coherencia', blockingIssues: [{ code: 'BROKEN_REF', id: 'URS-002' }, { code: 'GAP_SEQ', valor: 'URS-003' }], total_bloqueos: 2, error: 'x' }) }), { times: 1 });
    await p.click('button:has-text("Guardar URS")');
    await p.locator('dialog').waitFor({ timeout: 10000 });
    ok(/3 requisitos/.test(await p.locator('dialog').innerText()), 'el diálogo de guardado confirma el total (3 requisitos)');
    await p.click('dialog button:has-text("Guardar URS")');
    await p.locator('dialog [role="alert"]').waitFor({ timeout: 15000 });
    const err = await p.locator('dialog [role="alert"]').innerText();
    ok(/coherencia/.test(err) && /BROKEN_REF URS-002/.test(err) && /URS-003/.test(err) && !/>x</.test(err), 'los bloqueos de coherencia se explican y listan sus ids: ' + err.replace(/\s+/g, ' '));
    await p.click('dialog button:has-text("Cancelar")');
    ok((await p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/documents/URS')).status, P1)) === 404, 'tras el error no se guardó ningún URS');

    // guardado real
    await p.click('button:has-text("Guardar URS")');
    await p.click('dialog button:has-text("Guardar URS")');
    await p.locator('h2:text("URS guardado")').waitFor({ timeout: 30000 });
    const exito = await p.locator('.sv-redactor-panel--bien').innerText();
    ok(/URS-001/.test(exito) && /URS-003/.test(exito) && /borrador/.test(exito) && (await p.locator('.sv-redactor-panel--bien a:has-text("Abrir en Documentos")').count()) === 1, 'tras guardar indica el documento, los ids y cómo abrirlo en Documentos');
    const doc = await p.evaluate(async (pid) => { const r = await fetch('/api/projects/' + pid + '/documents/URS'); return { st: r.status, t: await r.text() }; }, P1);
    ok(doc.st === 200 && /URS-003/.test(doc.t) && /el analista que la recibe/.test(doc.t), 'el URS existe en el servidor con el texto editado y los tres ids');
    ok((await p.locator('button:has-text("Guardar URS")').count()) === 0, 'tras guardar ya no queda el botón de guardar');
    await p.click('a:has-text("Abrir en Documentos")');
    await p.waitForFunction(() => location.hash.includes('/documentos'), null, { timeout: 20000 });
    await p.locator('h1:text("Documentos")').waitFor({ timeout: 20000 });
    ok(true, 'el enlace abre la sección Documentos');
    const alm = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, claves: Object.keys(localStorage).concat(Object.keys(sessionStorage)) }));
    ok(alm.l === 0 && alm.s === 0, 'localStorage y sessionStorage quedan vacíos' + (alm.claves.length ? ': ' + alm.claves : ''));
    ok(!/redactor|requisito/i.test(await p.evaluate(() => location.href)), 'ningún texto de requisitos viaja en la dirección');
    ok(p.errores.length === 0, 'sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.context().close();

    // analista: sin entrada y sin acceso por dirección
    const pa = await abrirPagina(browser, s, 'ana');
    await pa.goto(s.base + '/#proyecto/' + P1 + '/ficha', { waitUntil: 'domcontentloaded' });
    await pa.locator('.sv-nav__item:has-text("Ficha del sistema")').waitFor({ timeout: 20000 });
    ok((await pa.locator('.sv-nav a:has-text("Redactar")').count()) === 0, 'el analista no ve la entrada «Redactar»');
    await pa.goto(s.base + '/#proyecto/' + P1 + '/redactor-urs', { waitUntil: 'domcontentloaded' });
    await pa.waitForFunction(() => !/redactor/.test(location.hash), null, { timeout: 20000 });
    ok(true, 'el analista que entra por la dirección es devuelto a otra sección');
    ok(pa.errores.length === 0, 'sin errores para el analista');
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
