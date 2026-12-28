// Prueba e2e de la espera del guardado en «Redactar documentos»: cartel que bloquea con el tiempo transcurrido, corte de la conexión con el
// documento ya guardado (se informa éxito) y corte sin que el pedido llegue (mensaje y reintento). Login real, base aislada y proveedor
// SIMULADO (AGENTES_GUION); nunca el proveedor real ni los puertos reservados. Datos inventados.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const P3 = '33333333-3333-4333-8333-333333333333';
const py = (script, ...args) => execFileSync(A.PY, ['-I', path.join(__dirname, script), ...args], { stdio: 'pipe' });
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1, P2, P3] }];
const proyectos = [[P1, 'Sistema uno', 'LAB-021'], [P2, 'Sistema dos', 'LAB-022'], [P3, 'Sistema tres', 'LAB-023']];

// Deja el trabajo redactado y revisado, con el diálogo de guardado abierto.
async function hastaElDialogo(p, base, pid) {
  await p.goto('about:blank');
  await p.goto(base + '/#proyecto/' + pid + '/redactar?doc=URS', { waitUntil: 'domcontentloaded' });
  await p.locator('button:has-text("Estimar costo")').click({ timeout: 20000 });
  await p.locator('button:has-text("Confirmar máximo y redactar")').click({ timeout: 20000 });
  await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
  for (let i = 0; i < 3; i++) {
    const art = p.locator('.sv-redactor-req').nth(i);
    const sels = art.locator('select');
    for (let k = 0, n = await sels.count(); k < n; k++) if ((await sels.nth(k).inputValue()) === '') await sels.nth(k).selectOption({ index: 1 });
    await art.locator('button:has-text("Aceptar")').click();
    await art.locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
  }
  await p.locator('button:has-text("Guardar URS"):not([disabled])').click({ timeout: 15000 });
  await p.locator('dialog button:has-text("Guardar URS")').waitFor({ timeout: 10000 });
}

(async () => {
  let s = null, browser = null;
  const malos = A.archivosLimpios(['ui/redactar-logica.js', 'ui/screens/redactar.js', 'ui/dialogo.js']);
  ok(malos.length === 0, 'sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_esp_'));
  const guion = path.join(tmp, 'guion.json');
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
      AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', VERIFICADOR_HABILITADO: '0', REDACTORES_HABILITADOS: 'URS' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    // cada proyecto tiene su guion (lleva el id de su manual): antes de redactarlo se copia al que lee el servidor
    const guiones = [P1, P2, P3].map((pid, i) => { const g = path.join(tmp, 'g' + i + '.json'); py('_sembrar_redactor_urs.py', s.dbPath, pid, g); return g; });
    const usar = (i) => fs.copyFileSync(guiones[i], guion);
    usar(0);
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    const p = await c.newPage();
    const errores = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    let pedidos = 0;
    p.on('request', (r) => { if (r.method() === 'POST' && /\/guardar$/.test(r.url())) pedidos++; });
    const cartel = p.locator('dialog.sv-espera');
    const reloj = p.locator('.sv-espera__reloj');

    // ── 1. el guardado tarda: cartel con contador, sin poder cerrarlo ni guardar otra vez ───────────────────
    await hastaElDialogo(p, s.base, P1);
    await p.route('**/guardar', async (r) => { await A.esperar(4000); await r.continue(); }, { times: 1 });
    await p.click('dialog:not(.sv-espera) button:has-text("Guardar URS")');
    await cartel.waitFor({ timeout: 5000 });
    ok(/Guardando y verificando el documento…/.test(await cartel.locator('[role="status"]').innerText()), 'el cartel dice «Guardando y verificando el documento…»');
    ok(/No cierres esta ventana ni vuelvas a guardar/.test(await cartel.innerText()), 'el cartel pide no cerrar ni volver a guardar');
    ok(/^\d\d:\d\d$/.test((await reloj.innerText()).trim()), 'el tiempo transcurrido se ve como mm:ss');
    await p.waitForFunction(() => { const r = document.querySelector('.sv-espera__reloj'); return r && r.textContent !== '00:00'; }, null, { timeout: 4000 });
    ok(true, 'el contador avanza');
    await p.keyboard.press('Escape');
    await p.keyboard.press('Escape');
    await p.keyboard.press('Tab');
    await p.keyboard.press('Enter');
    ok((await cartel.isVisible()) && await p.evaluate(() => !!document.activeElement.closest('dialog.sv-espera')), 'Escape, Tab y Enter no lo cierran y el foco queda en el cartel');
    await p.locator('h2:text("URS guardado")').waitFor({ timeout: 30000 });
    ok((await cartel.count()) === 0 && pedidos === 1, 'al terminar el cartel se va y se pidió guardar una sola vez');

    // ── 2. se corta la conexión y el documento quedó guardado: se informa éxito ─────────────────────────────
    pedidos = 0;
    usar(1);
    await hastaElDialogo(p, s.base, P2);
    await p.route('**/guardar', async (r) => { await r.fetch(); await A.esperar(1500); await r.abort('connectionaborted'); }, { times: 1 });
    await p.click('dialog:not(.sv-espera) button:has-text("Guardar URS")');
    await cartel.waitFor({ timeout: 5000 });
    await p.locator('h2:text("URS guardado")').waitFor({ timeout: 30000 });
    ok(/El guardado tardó más de lo esperado, pero el documento quedó guardado/.test(await p.locator('.sv-aviso:visible').first().innerText()), 'avisa que tardó y que quedó guardado');
    ok(/revisión 1/.test(await p.locator('.sv-redactor-panel--bien').innerText()) && (await p.locator('dialog').count()) === 0 && pedidos === 1, 'queda el mismo resultado de un guardado exitoso, sin diálogos abiertos');

    // ── 3. el pedido nunca llega: después de esperar, mensaje claro y reintento ─────────────────────────────
    pedidos = 0;
    await p.clock.install();
    usar(2);
    await hastaElDialogo(p, s.base, P3);
    await p.route('**/guardar', (r) => r.abort('connectionaborted'), { times: 1 });
    const consulta = p.waitForResponse((r) => r.request().method() === 'GET' && /\/redactor\/URS\/trabajos\/[^/?]+$/.test(r.url()), { timeout: 15000 });
    await p.click('dialog:not(.sv-espera) button:has-text("Guardar URS")');
    await consulta;
    ok((await cartel.isVisible()) && (await p.locator('dialog [role="alert"]:visible').count()) === 0, 'tras el corte todavía no muestra error: sigue esperando y preguntando');
    await p.clock.fastForward(130000);
    await p.locator('dialog [role="alert"]:visible').waitFor({ timeout: 20000 });
    ok(/no figura guardado. Podés volver a intentarlo/.test(await p.locator('dialog [role="alert"]:visible').innerText()) && (await cartel.count()) === 0, 'vencido el plazo dice que no quedó guardado y deja reintentar');
    await p.click('dialog button:has-text("Guardar URS")');
    await p.locator('h2:text("URS guardado")').waitFor({ timeout: 30000 });
    ok(pedidos === 2, 'el reintento guarda (un pedido por intento)');
    ok(errores.length === 0, 'sin errores de página' + (errores.length ? ': ' + errores.join(' | ').slice(0, 300) : ''));
  } catch (e) {
    ok(false, 'excepción: ' + (e && e.stack ? e.stack : e));
  } finally {
    if (browser) await browser.close();
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fallos ? fallos + ' falla(s)' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
