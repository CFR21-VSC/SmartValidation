// Prueba e2e de la pantalla «Redactar documentos» (#proyecto/<id>/redactar): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. Los servidores de prueba se detienen siempre al terminar.
// Una cosa pesada por vez: primero un servidor con solo el URS encendido, se lo detiene, y recién después el de URS y HLRA.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PU = '11111111-1111-4111-8111-111111111111';   // URS listo, sin URS previo
const PH = '22222222-2222-4222-8222-222222222222';   // HLRA listo (GAMP 4), con un VP anterior
const PF = '44444444-4444-4444-8444-444444444444';   // FRS listo (GAMP 4, URS guardado, ficha con una interfaz)
const PG = '55555555-5555-4555-8555-555555555555';   // FRS: categoria GAMP 3 (no aplica)
const PS = '66666666-6666-4666-8666-666666666666';   // FRS: sin URS guardado
const PX = '33333333-3333-4333-8333-333333333333';   // HLRA listo pero que ya tiene HLRA; el VP es anterior
const CAPTURAS = process.env.SV_CAPTURA_DIR || '';
const py = (script, ...args) => execFileSync(A.PY, ['-I', path.join(__dirname, script), ...args], { stdio: 'pipe' });

async function memoriaLibreGb() {
  try {
    const out = execFileSync('powershell', ['-NoProfile', '-Command', '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'], { encoding: 'utf8' });
    return Number(out.trim()) / 1048576;
  } catch (_) { return 99; }
}
const envServidor = (guion, extra) => ({ AGENTES_HABILITADOS: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
  AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', VERIFICADOR_HABILITADO: '0', ...extra });      // la segunda lectura apagada: esta prueba ve la pantalla de siempre
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [PU, PH, PX, PF, PG, PS] }, { u: 'adm2', d: 'Otro administrador', role: 'admin', projects: [PU, PH, PX, PF, PG, PS] }];   // una sola sesión por usuario
const proyectos = [[PU, 'Planilla de estabilidad', 'LAB-014'], [PH, 'Sistema de muestras', 'LAB-015'], [PX, 'Sistema con HLRA', 'LAB-016'], [PF, 'Sistema de requisitos', 'LAB-017'], [PG, 'Planilla simple', 'LAB-018'], [PS, 'Sistema sin URS', 'LAB-019']];
const ir = async (p, base, pid, doc) => { await p.goto('about:blank'); await p.goto(base + '/#proyecto/' + pid + '/redactar' + (doc ? '?doc=' + doc : ''), { waitUntil: 'domcontentloaded' }); };

async function abrirPagina(browser, s, usuario) {
  const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, usuario), url: s.base }]);
  const pg = await c.newPage();
  pg.errores = [];
  pg.on('pageerror', (e) => pg.errores.push(String(e)));
  pg.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) pg.errores.push(m.text()); });
  return pg;
}
// Elige, en cada selector sin valor de una fila, la primera opción real (lo que haría la persona) y la acepta.
async function elegirYAceptar(art) {
  const sels = art.locator('select');
  for (let i = 0, n = await sels.count(); i < n; i++) if ((await sels.nth(i).inputValue()) === '') await sels.nth(i).selectOption({ index: 1 });
  await art.locator('button:has-text("Aceptar")').click();
  await art.locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
}
const docElegido = (p) => p.locator('.sv-redactar-doc--activo .sv-redactar-doc__nombre').innerText();

(async () => {
  let s = null, browser = null;
  const libre = await memoriaLibreGb();
  if (libre < 8) { console.log('FALLA memoria libre insuficiente para abrir un navegador: ' + libre.toFixed(1) + ' GB (se piden 8)'); process.exit(1); }
  ok(true, 'memoria libre suficiente: ' + libre.toFixed(1) + ' GB');
  const malos = A.archivosLimpios(['ui/redactar-logica.js', 'ui/screens/redactar.js']);
  ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_red_'));
  const vivo = path.join(tmp, 'guion.json'), gUrs = path.join(tmp, 'urs.json'), gHlra = path.join(tmp, 'hlra.json'), gX = path.join(tmp, 'x.json'), gFrs = path.join(tmp, 'frs.json');
  const siembra = () => { py('_sembrar_redactor_urs.py', s.dbPath, PU, gUrs, '--sin-declarar'); py('_sembrar_redactor_hlra.py', s.dbPath, PX, gX, '--con-hlra', '--vp-viejo'); py('_sembrar_redactor_hlra.py', s.dbPath, PH, gHlra, '--vp-viejo'); };
  try {
    // ── 1. solo el URS encendido: el selector no ofrece el HLRA ──────────────────────────────────────────────
    s = await A.arrancar({ auth: true, env: envServidor(vivo, { REDACTORES_HABILITADOS: 'URS' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    siembra();
    browser = await A.chromium.launch();
    let p = await abrirPagina(browser, s, 'adm');
    await ir(p, s.base, PU, 'HLRA');
    await p.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-redactar-doc').count()) === 1 && (await docElegido(p)) === 'URS', 'con REDACTORES_HABILITADOS=URS el selector muestra solo URS, aunque se pida ?doc=HLRA');
    ok((await p.locator('.sv-nav a:has-text("Redactar")').count()) === 1, 'el menú dice «Redactar»');
    await p.close();
    await p.context().close();
    ok(await s.detener(), 'el servidor con solo URS se detuvo'); s = null;

    // ── 2. URS y HLRA encendidos ─────────────────────────────────────────────────────────────────────────────
    s = await A.arrancar({ auth: true, env: envServidor(vivo, { REDACTORES_HABILITADOS: 'URS,HLRA' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    siembra();
    p = await abrirPagina(browser, s, 'adm');

    // selector con los dos; el alias viejo abre el URS; ?doc=HLRA abre el HLRA
    await ir(p, s.base, PH);
    await p.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-redactar-doc').count()) === 2, 'con REDACTORES_HABILITADOS=URS,HLRA el selector muestra los dos');
    ok((await p.locator('h1').innerText()).trim() === 'Redactar documentos', 'el título es «Redactar documentos»');
    ok((await p.locator('.sv-redactar-doc__nombre').allInnerTexts()).join(',') === 'HLRA,URS', 'el selector respeta el orden del servidor: HLRA primero, URS segundo');
    ok((await docElegido(p)) === 'HLRA', 'sin ?doc se elige el primero que se puede redactar (HLRA)');
    ok(/Sin empezar/.test(await p.locator('.sv-redactar-doc').nth(1).innerText()), 'cada documento muestra su estado («Sin empezar»)');
    ok(/borrador en Documentos/.test(await p.locator('.sv-redactar-recorrido').innerText()) && /mandás a firmar/.test(await p.locator('.sv-redactar-recorrido').innerText()), 'una nota explica el recorrido: borrador en Documentos, ahí se completa, se ve el PDF y se manda a firmar');
    if (CAPTURAS) { fs.mkdirSync(CAPTURAS, { recursive: true }); await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-redactar-selector.png') }); }
    await p.goto('about:blank'); await p.goto(s.base + '/#proyecto/' + PH + '/redactor-urs', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-redactar-doc--activo').waitFor({ timeout: 20000 });
    ok((await docElegido(p)) === 'URS', 'la dirección vieja .../redactor-urs abre «Redactar documentos» con el URS elegido');
    await ir(p, s.base, PH, 'HLRA');
    await p.locator('.sv-redactar-doc--activo').waitFor({ timeout: 20000 });
    ok((await docElegido(p)) === 'HLRA', '?doc=HLRA abre con el HLRA elegido');
    await p.setViewportSize({ width: 720, height: 900 });
    ok(await p.evaluate(() => { const n = document.querySelector('.sv-nav'); return !n || n.scrollWidth <= n.clientWidth; }), 'el menú del proyecto cabe a 720 px');
    ok(await p.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'la pantalla no se desborda a 720 px');
    await p.setViewportSize({ width: 1400, height: 900 });

    // no aplica: el servidor no trae ningún caso hoy (URS y HLRA aplican siempre), se simula en la respuesta de estado
    const pn = await abrirPagina(browser, s, 'adm2');
    await pn.route('**/redactor/estado', async (r) => {
      const resp = await r.fetch(); const j = await resp.json();
      for (const d of j.documentos) if (d.tipo === 'HLRA') d.aplica = { valor: 'no', motivo: 'categoria' };
      await r.fulfill({ response: resp, json: j });
    });
    await ir(pn, s.base, PH, 'HLRA');
    await pn.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    const hl = pn.locator('.sv-redactar-doc[data-doc="HLRA"]');
    ok(await hl.isDisabled() && /No aplica para esta categoría/.test(await hl.innerText()), 'un documento que no aplica por la categoría GAMP no se ofrece y dice por qué');
    ok((await docElegido(pn)) === 'URS', 'si el pedido por ?doc no se puede redactar, se elige otro');
    await pn.context().close();

    // HLRA que ya existe: faltante hlra_existente y aviso del VP en el selector
    await ir(p, s.base, PX, 'HLRA');
    await p.locator('.sv-redactor-req-previo--falta').first().waitFor({ timeout: 20000 }).catch(async (e) => { console.log('DIAGNOSTICO: ' + (await p.locator('main').innerText()).replace(/\s+/g, ' ').slice(0, 600)); throw e; });
    ok(/ya tiene un HLRA/.test(await p.locator('.sv-redactor-panel').first().innerText()), 'con un HLRA ya guardado, «Requisitos previos» lo dice (faltante hlra_existente)');
    ok((await p.locator('button:has-text("Estimar costo")').count()) === 0, 'con hlra_existente no se ofrece estimar');
    ok(/Revisá si el VP sigue vigente: es anterior a este HLRA\./.test(await p.locator('.sv-redactar-doc[data-doc="HLRA"]').innerText()), 'el aviso del VP aparece en el selector');

    // ── URS completo ──────────────────────────────────────────────────────────────────────────────────────────
    fs.copyFileSync(gUrs, vivo);
    await ir(p, s.base, PU, 'URS');
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 20000 });
    await p.click('button:has-text("Estimar costo")');
    await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
    await p.click('button:has-text("Confirmar máximo y redactar")');
    await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
    ok((await p.locator('.sv-redactor-req').count()) === 3, 'URS: la propuesta trae 3 requisitos');
    ok((await p.locator('.sv-redactor-req').first().locator('select').count()) === 2, 'URS: cada requisito pide tipo y criticidad');
    ok(await p.locator('button:has-text("Guardar URS")').isDisabled(), 'URS: guardar queda deshabilitado con pendientes');
    ok(/Pendientes de decidir/.test(await p.locator('.sv-redactor-motivos').innerText()) || /sin decidir/.test(await p.locator('.sv-redactor-motivos').innerText()), 'URS: dice qué falta');
    ok((await p.locator('.sv-redactar-doc-panel').count()) === 0, 'URS: no hay confirmaciones de documento');
    // el tipo y la criticidad regulatorios los elige la persona: sin «Confirmar todos» y con los selectores sin elegir (la sugerencia va al lado)
    ok((await p.locator('button:has-text("Confirmar todos")').count()) === 0, 'URS: no hay «Confirmar todos» porque cada requisito pide tipo y criticidad');
    const selsUrs = p.locator('.sv-redactor-req').first().locator('select');
    ok((await selsUrs.nth(0).inputValue()) === '' && (await selsUrs.nth(1).inputValue()) === '' && /Elegí/.test(await selsUrs.nth(0).innerText()), 'URS: los selectores arrancan en «Elegí…», aunque el agente sugiera un valor');
    ok(/Sugerencia del agente: Obligatorio \(M\)/.test(await p.locator('.sv-redactor-req').first().innerText()), 'URS: la sugerencia del agente se ve al lado como texto');
    await p.locator('.sv-redactor-req').first().locator('button:has-text("Aceptar")').click();
    await p.locator('.sv-redactor-req').first().locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Tipo»/.test(await p.locator('.sv-redactor-req').first().locator('[role="alert"]').innerText()) && (await p.locator('.sv-redactor-req').first().locator('.sv-pildora:has-text("Aceptado")').count()) === 0, 'URS: aceptar sin elegir no confirma nada');
    for (let i = 0; i < 3; i++) await elegirYAceptar(p.locator('.sv-redactor-req').nth(i));
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar URS$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    await p.click('button:has-text("Guardar URS")');
    await p.click('dialog button:has-text("Guardar URS")');
    // la ficha no declara los registros electrónicos: el guardado lo dice y la persona siempre puede «Guardar igual»
    await p.locator('dialog[open] h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok(/se asume que sí/.test(await p.locator('dialog[open]').innerText()), 'URS: el hallazgo de integridad dice que se asume que sí');
    const igual = p.locator('dialog[open] button[type="submit"]:has-text("Guardar igual")');
    ok((await igual.count()) === 1 && await igual.isDisabled(), 'URS: ofrece «Guardar igual», con la casilla sin marcar');
    await p.locator('dialog[open] input[type="checkbox"]').check();
    await igual.click();
    await p.locator('h2:text("URS guardado")').waitFor({ timeout: 30000 });
    ok(/Quedó registrado que se guardó con \d+ inconsistencia\(s\) aceptada\(s\)/.test(await p.locator('body').innerText()), 'URS: queda registrado que se guardó con las inconsistencias aceptadas');
    ok(/URS-001/.test(await p.locator('.sv-redactor-panel--bien').innerText()), 'URS: se guardó con sus ids');
    await p.locator('.sv-redactar-doc[data-doc="URS"] .sv-pildora:has-text("Guardado")').waitFor({ timeout: 20000 });
    ok(/Guardado/.test(await p.locator('.sv-redactar-doc[data-doc="URS"]').innerText()), 'URS: el selector pasa a «Guardado»');
    // puente a Documentos: desde el resultado del guardado y desde el selector (que muestra el estado real del documento).
    // Los proyectos de esta prueba se siembran directo en la base y la clásica no los tiene: acá se comprueba que se llega a Documentos
    // con el documento pedido en la dirección; que el editor lo abra de verdad lo prueba documentos-abrir.e2e.cjs.
    ok(/Borrador/.test(await p.locator('.sv-redactar-doc__existente[data-existente="URS"]').innerText()), 'URS: el selector muestra el estado real del documento («Borrador»)');
    ok((await p.locator('.sv-redactar-doc__existente[data-existente="HLRA"] a').count()) === 1, 'HLRA: este proyecto ya traía un HLRA y el selector también lo deja abrir en Documentos');
    const hrefPanel = await p.locator('[data-foco="abrir"]').getAttribute('href');
    ok(/^#proyecto\/[^/]+\/documentos\?doc=URS/.test(hrefPanel), '«Abrir en Documentos» tras guardar apunta a Documentos con el URS: ' + hrefPanel);
    await p.locator('[data-foco="abrir"]').click();
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').textContent.trim() === 'Documentos', null, { timeout: 20000 });
    ok(true, '«Abrir en Documentos» tras guardar llega a la sección Documentos');
    await ir(p, s.base, PU, 'URS');
    await p.locator('.sv-redactar-doc[data-doc="URS"]').waitFor({ timeout: 20000 });
    const enlace = p.locator('a[data-abrir="URS"]');
    ok(/documentos\?doc=URS$/.test(await enlace.getAttribute('href')), 'el acceso del selector lleva solo el tipo de documento');
    await enlace.click();
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').textContent.trim() === 'Documentos', null, { timeout: 20000 });
    ok(true, '«Abrir en Documentos» desde el selector llega a la sección Documentos');

    // ── HLRA completo ─────────────────────────────────────────────────────────────────────────────────────────
    fs.copyFileSync(gHlra, vivo);
    await ir(p, s.base, PH, 'HLRA');
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 20000 });
    ok(/GAMP 4|Categoría GAMP/.test(await p.locator('.sv-redactor-panel').first().innerText()) && (await p.locator('.sv-redactor-req-previo--falta').count()) === 0, 'HLRA: con todo en orden no falta nada');
    ok(/Revisá si el VP/.test(await p.locator('.sv-redactor-panel').first().innerText()) === false, 'HLRA: sin HLRA guardado todavía no hay aviso del VP');
    await p.click('button:has-text("Estimar costo")');
    await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
    ok(/Tandas\s*1/.test(await p.locator('.sv-redactor-datos').innerText()), 'HLRA: la estimación es de una sola tanda');
    await p.click('button:has-text("Confirmar máximo y redactar")');
    await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
    const clases = await p.locator('.sv-redactor-grupo__cab .sv-pildora').allInnerTexts();
    ok(['Proceso', 'Función crítica', 'Brecha', 'Estrategia', 'Conclusión'].every((c) => clases.includes(c)), 'HLRA: la propuesta trae procesos, funciones, brechas, estrategia y conclusión: ' + clases.join(', '));
    ok((await p.locator('.sv-redactar-doc-panel').count()) === 1 && /Confirmaciones del documento/.test(await p.locator('.sv-redactar-doc-panel').innerText()), 'HLRA: hay un panel «Confirmaciones del documento»');
    ok(await p.locator('button:has-text("Guardar HLRA")').isDisabled(), 'HLRA: guardar está deshabilitado con pendientes');
    const m0 = await p.locator('.sv-redactor-motivos').innerText();
    ok(/sin decidir/.test(m0) && /falta confirmar «Severidad \(S\)»/.test(m0), 'HLRA: dice cuáles son los pendientes (' + m0.replace(/\s+/g, ' ').slice(0, 160) + '…)');
    const grupo = (clase) => p.locator('section.sv-redactor-grupo:has(.sv-pildora:text-is("' + clase + '"))');
    // controles por clase
    const rotulosDe = async (clase) => (await grupo(clase).first().locator('.sv-redactor-req').first().locator('label').allInnerTexts()).map((t) => t.replace(/\s+/g, ' '));
    ok((await rotulosDe('Función crítica')).some((t) => /^Criticidad /.test(t)) && (await rotulosDe('Proceso')).some((t) => /Criticidad del proceso/.test(t)) && (await rotulosDe('Brecha')).some((t) => /Severidad de la brecha/.test(t)), 'HLRA: función, proceso y brecha piden su propia confirmación');
    ok((await grupo('Estrategia').first().locator('.sv-redactor-req').first().locator('select').count()) === 0, 'HLRA: la estrategia no pide confirmar nada por elemento');
    ok(/Impacto/.test(await grupo('Brecha').first().innerText()) && /Control propuesto/.test(await grupo('Brecha').first().innerText()), 'HLRA: la brecha muestra impacto y control propuesto');
    // brecha: cambiar la severidad y aceptar
    const filaBrecha = grupo('Brecha').first().locator('.sv-redactor-req').first();
    for (const c of ['Función crítica', 'Proceso', 'Brecha']) ok((await grupo(c).first().locator('button:has-text("Confirmar todos")').count()) === 0, 'HLRA: el grupo «' + c + '» no tiene «Confirmar todos»');
    ok((await filaBrecha.locator('select').inputValue()) === '' && /Sugerencia del agente: /.test(await filaBrecha.innerText()), 'HLRA: la severidad arranca sin elegir y la sugerencia del agente va al lado');
    await filaBrecha.locator('button:has-text("Aceptar")').click();
    await filaBrecha.locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Severidad de la brecha»/.test(await filaBrecha.locator('[role="alert"]').innerText()) && (await filaBrecha.locator('.sv-pildora:has-text("Aceptado")').count()) === 0, 'HLRA: aceptar sin elegir la severidad no confirma nada');
    await filaBrecha.locator('select').selectOption('critico');
    // mientras hay una acción en curso el selector de documento no se puede cambiar
    await p.route('**/revision', async (r) => { await A.esperar(1500); await r.continue(); }, { times: 1 });
    await filaBrecha.locator('button:has-text("Aceptar")').click();
    await p.waitForFunction(() => [...document.querySelectorAll('.sv-redactar-doc')].every((b) => b.disabled), null, { timeout: 5000 });
    ok(await p.evaluate(() => [...document.querySelectorAll('.sv-redactar-doc')].every((b) => b.disabled)), 'HLRA: con una acción en curso el selector de documento queda deshabilitado');
    await filaBrecha.locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
    await p.waitForFunction(() => [...document.querySelectorAll('.sv-redactar-doc')].some((b) => !b.disabled), null, { timeout: 5000 });
    ok((await docElegido(p)) === 'HLRA', 'HLRA: al terminar la acción el selector vuelve a habilitarse y sigue en el HLRA');
    ok((await filaBrecha.locator('select').inputValue()) === 'critico' && /confirmado/.test(await filaBrecha.innerText()), 'HLRA: la severidad elegida queda confirmada');
    if (CAPTURAS) {
      await p.setViewportSize({ width: 1400, height: 1000 });
      await p.locator('.sv-redactar-doc-panel').scrollIntoViewIfNeeded();
      await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-redactar-revision-hlra.png') });
      await grupo('Brecha').first().scrollIntoViewIfNeeded();
      await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-redactar-revision-hlra-items.png') });
      await p.setViewportSize({ width: 1400, height: 900 });
    }
    // el resto, por grupo
    const n = await p.locator('section.sv-redactor-grupo').count();
    for (let i = 0; i < n; i++) {
      const g = p.locator('section.sv-redactor-grupo').nth(i);
      if (await g.locator('button:has-text("Confirmar todos"):not([disabled])').count()) {
        await g.locator('button:has-text("Confirmar todos")').click();
        await g.locator('.sv-pildora:has-text("Propuesto")').first().waitFor({ state: 'detached', timeout: 15000 });
      } else {
        const filas = g.locator('.sv-redactor-req');
        for (let k = 0, m = await filas.count(); k < m; k++) {
          if ((await filas.nth(k).locator('.sv-pildora:has-text("Aceptado")').count()) === 0) await elegirYAceptar(filas.nth(k));
        }
      }
    }
    ok(await p.locator('button:has-text("Guardar HLRA")').isDisabled(), 'HLRA: con todo decidido, sigue bloqueado por las confirmaciones del documento');
    const m1 = await p.locator('.sv-redactor-motivos').innerText();
    ok(!/sin decidir/.test(m1) && /falta confirmar «Severidad \(S\)»/.test(m1) && /Especificación de Diseño/.test(m1), 'HLRA: ahora los pendientes son solo los del documento');
    // editar la conclusión: corto se rechaza en pantalla
    const filaConc = grupo('Conclusión').first().locator('.sv-redactor-req').first();
    await filaConc.locator('button:has-text("Editar")').click();
    await filaConc.locator('textarea').fill('Muy corto');
    await filaConc.locator('button:has-text("Guardar texto")').click();
    ok(/entre 60 y 600 caracteres/.test(await filaConc.locator('[role="alert"]').innerText()), 'HLRA: un texto demasiado corto se rechaza con un mensaje claro');
    await filaConc.locator('textarea').fill('El sistema se valida con un enfoque proporcional al riesgo, porque sus funciones críticas se verifican y la brecha del respaldo se compensa con un control documentado.');
    await filaConc.locator('button:has-text("Guardar texto")').click();
    await filaConc.locator('.sv-pildora:has-text("Editado")').waitFor({ timeout: 15000 });
    ok(/Editado y aceptado/.test(await filaConc.innerText()) && /enfoque proporcional al riesgo, porque/.test(await filaConc.innerText()), 'HLRA: la conclusión se edita y queda aceptada');
    // confirmaciones del documento: un error cerrado del servidor y después el éxito
    await p.route('**/confirmaciones', (r) => r.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'campo', campo: 'campo', error: 'x' }) }), { times: 1 });
    await p.click('button:has-text("Confirmar los datos del documento")');
    await p.locator('.sv-redactar-doc-panel [role="alert"]').waitFor({ timeout: 15000 });
    ok(/confirmación no es válida/.test(await p.locator('.sv-redactar-doc-panel [role="alert"]').innerText()) && !/>x</.test(await p.locator('.sv-redactar-doc-panel').innerText()), 'HLRA: un 400 de confirmaciones se explica sin mostrar el texto crudo');
    ok(/Sugerencia del agente: 4/.test(await p.locator('.sv-redactar-doc-panel').innerText()) && /sugiere P = 2/.test(await p.locator('.sv-redactar-doc-panel').innerText()), 'HLRA: se muestran las sugerencias (S del agente y P por categoría)');
    await p.click('button:has-text("Confirmar los datos del documento")');
    await p.waitForFunction(() => !/falta confirmar «Severidad \(S\)»/.test((document.querySelector('.sv-redactor-motivos') || { textContent: '' }).textContent), null, { timeout: 15000 });
    const m2 = await p.locator('.sv-redactor-motivos').innerText();
    ok(!/Protocolo, informe y reporte de PQ/.test(m2) && /Especificación de Diseño/.test(m2), 'HLRA: confirmar lo sugerido deja pendiente solo el juicio de DS (el PPQ ya es Obligatorio por defecto en GAMP 4), que no trae sugerencia');
    ok(await p.locator('button:has-text("Guardar HLRA")').isDisabled(), 'HLRA: sigue bloqueado hasta que se elija el juicio');
    await p.locator('select[aria-label="Especificación de Diseño (DS)"]').selectOption('Opcional');
    await p.click('button:has-text("Confirmar los datos del documento")');
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar HLRA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    ok(await p.locator('button:has-text("Guardar HLRA")').isEnabled(), 'HLRA: con todo confirmado, Guardar HLRA se habilita');
    ok((await p.locator('.sv-redactor-motivos').count()) === 0, 'HLRA: ya no quedan pendientes a la vista');
    await p.click('button:has-text("Guardar HLRA")');
    await p.click('dialog button:has-text("Guardar HLRA")');
    await p.locator('h2:text("HLRA guardado")').waitFor({ timeout: 30000 });
    const exito = await p.locator('.sv-redactor-panel--bien').innerText();
    ok(/borrador/.test(exito) && /Revisá si el VP sigue vigente: es anterior a este HLRA\./.test(exito), 'HLRA: tras guardar avisa que el VP es anterior');
    const doc = await p.evaluate(async (pid) => { const r = await fetch('/api/projects/' + pid + '/documents/HLRA'); return { st: r.status, t: await r.text() }; }, PH);
    ok(doc.st === 200 && /enfoque proporcional al riesgo, porque/.test(doc.t), 'HLRA: el documento existe en el servidor con la conclusión editada');
    const alm = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length }));
    ok(alm.l === 0 && alm.s === 0, 'localStorage y sessionStorage quedan vacíos');
    const dir = await p.evaluate(() => ({ hash: location.hash, search: location.search }));
    ok(dir.search === '' && dir.hash === '#proyecto/' + PH + '/redactar?doc=HLRA', 'ningún texto de los documentos viaja en la dirección: solo el tipo de documento (' + dir.hash + ')');
    ok(!/asistencia de IA|revisado por una persona/i.test(await p.locator('body').innerText()) && !/asistencia de IA|revisado por una persona/i.test(doc.t), 'ni la pantalla ni el documento dicen «asistencia de IA» ni «revisado por una persona»');
    // ── bloqueos: documento firmado (solo su tipo) y proyecto cerrado (todo) ────────────────────────────────────
    const db = (sql, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(sys.argv[2], sys.argv[3:]); c.commit(); c.close()', s.dbPath, sql, ...args], { stdio: 'pipe' });
    db("UPDATE documents SET status='approved' WHERE project_id=? AND doc_type='URS'", PU);
    await ir(p, s.base, PU, 'URS');
    await p.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    const urs = p.locator('.sv-redactar-doc[data-doc="URS"]'), hlr = p.locator('.sv-redactar-doc[data-doc="HLRA"]');
    ok(await urs.isDisabled() && /Firmado/.test(await urs.innerText()) && /ya está firmado/i.test(await urs.innerText()), 'con el URS firmado, el URS queda deshabilitado con su leyenda');
    ok(await hlr.isEnabled() && (await docElegido(p)) === 'HLRA', 'con el URS firmado, el HLRA sigue disponible (y se elige en lugar del pedido)');
    ok(/Firmado/.test(await p.locator('.sv-redactar-doc__existente[data-existente="URS"]').innerText()), 'el selector muestra el URS como firmado y deja abrirlo en Documentos');
    db("UPDATE projects SET status='closed' WHERE id=?", PU);
    await ir(p, s.base, PU, 'URS');
    await p.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    ok(await p.evaluate(() => [...document.querySelectorAll('.sv-redactar-doc')].every((b) => b.disabled)), 'con el proyecto cerrado todos los redactores quedan deshabilitados');
    ok(/El proyecto está cerrado/.test(await p.locator('.sv-redactar-doc[data-doc="HLRA"]').innerText()) && /Elegí un documento|Elegí/.test(await p.locator('main').innerText()), 'con el proyecto cerrado el motivo está a la vista');
    ok(p.errores.length === 0, 'sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.context().close();

    // ── 3. FRS (con HLRA y URS encendidos también): el orden del servidor es HLRA, URS, FRS ───────────────────────
    ok(await s.detener(), 'el servidor con URS y HLRA se detuvo'); s = null;
    s = await A.arrancar({ auth: true, env: envServidor(vivo, { REDACTORES_HABILITADOS: 'HLRA,URS,FRS' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    py('_sembrar_redactor_frs.py', s.dbPath, PF, gFrs);
    py('_sembrar_redactor_frs.py', s.dbPath, PG, path.join(tmp, 'g3.json'), '--gamp3');
    py('_sembrar_redactor_frs.py', s.dbPath, PS, path.join(tmp, 'gs.json'), '--sin-urs');
    fs.copyFileSync(gFrs, vivo);
    p = await abrirPagina(browser, s, 'adm');
    await ir(p, s.base, PF, 'FRS');
    await p.locator('.sv-redactar-doc--activo').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-redactar-doc__nombre').allInnerTexts()).join(',') === 'HLRA,URS,FRS', 'FRS: el selector muestra HLRA, URS y FRS en el orden del servidor');
    ok((await docElegido(p)) === 'FRS', 'FRS: ?doc=FRS abre con el FRS elegido');
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 20000 });
    const reqPanel = await p.locator('.sv-redactor-panel').first().innerText();
    ok(/URS guardado/.test(reqPanel) && /Categoría GAMP/.test(reqPanel) && (await p.locator('.sv-redactor-req-previo--falta').count()) === 0, 'FRS: «Requisitos previos» muestra el URS guardado y la categoría, sin faltantes');
    await p.click('button:has-text("Estimar costo")');
    await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
    await p.click('button:has-text("Confirmar máximo y redactar")');
    await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
    const clF = await p.locator('.sv-redactor-grupo__cab .sv-pildora').allInnerTexts();
    ok(['Funcional', 'Interfaz', 'Desempeño'].every((c) => clF.includes(c)), 'FRS: la propuesta trae funcionales, interfaces y desempeño: ' + clF.join(', '));
    const txtF = await p.locator('main').innerText();
    ok(/URS de origen/.test(txtF) && /Criticidad heredada/.test(txtF) && /Tipo heredado/.test(txtF), 'FRS: cada requisito muestra su URS de origen y lo heredado del URS');
    ok((await p.locator('.sv-redactor-req select').count()) === 0, 'FRS: no se pide tipo ni criticidad (los hereda el código del URS)');
    ok(await p.locator('button:has-text("Guardar FRS")').isDisabled(), 'FRS: guardar queda deshabilitado con pendientes');
    const gI = p.locator('section.sv-redactor-grupo:has(.sv-pildora:text-is("Interfaz"))').first();
    ok(/Protocolo/.test(await gI.innerText()) && /A definir/.test(await gI.innerText()), 'FRS: la interfaz muestra el protocolo vacío como «A definir»');
    const filaI = gI.locator('.sv-redactor-req').first();
    await filaI.locator('button:has-text("Editar")').click();
    ok((await filaI.locator('input[type="text"]').count()) === 1 && (await filaI.locator('textarea').count()) === 1, 'FRS: al editar una interfaz aparece el texto y el protocolo');
    await filaI.locator('input[type="text"]').fill('SFTP');
    await filaI.locator('button:has-text("Guardar texto")').click();
    await p.waitForTimeout(1500);
    ok(/protocolo|sigla|origen|Editado/i.test(await filaI.innerText()), 'FRS: un protocolo que no está en ninguna fuente se rechaza con un mensaje claro (o queda editado si la fuente lo cita)');
    const nF = await p.locator('section.sv-redactor-grupo').count();
    for (let i = 0; i < nF; i++) {
      const filas = p.locator('section.sv-redactor-grupo').nth(i).locator('.sv-redactor-req');
      for (let k = 0, m = await filas.count(); k < m; k++) {
        if ((await filas.nth(k).locator('.sv-pildora:has-text("Aceptado")').count()) === 0 && (await filas.nth(k).locator('.sv-pildora:has-text("Editado")').count()) === 0) {
          if (await filas.nth(k).locator('button:has-text("Aceptar")').count()) await elegirYAceptar(filas.nth(k)); else await filas.nth(k).locator('button:has-text("Cancelar")').click().then(() => elegirYAceptar(filas.nth(k)));
        }
      }
    }
    const cob = await p.locator('main').innerText();
    ok(/URS-NF/.test(cob), 'FRS: la cobertura lista los URS no funcionales');
    if (CAPTURAS) { await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-frs-revision.png'), fullPage: true }); }
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar FRS$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    await p.click('button:has-text("Guardar FRS")');
    await p.click('dialog button:has-text("Guardar FRS")');
    await p.locator('h2:text("FRS guardado")').waitFor({ timeout: 30000 });
    ok(/FRS-001/.test(await p.locator('.sv-redactor-panel--bien').innerText()), 'FRS: se guardó con sus ids');
    ok(/^#proyecto\/[^/]+\/documentos\?doc=FRS/.test(await p.locator('[data-foco="abrir"]').getAttribute('href')), 'FRS: «Abrir en Documentos» apunta al FRS');
    const docF = await p.evaluate(async (pid) => { const r = await fetch('/api/projects/' + pid + '/documents/FRS'); return { st: r.status, t: await r.text() }; }, PF);
    ok(docF.st === 200 && /FRS-001/.test(docF.t) && !/asistencia de IA|revisado por una persona/i.test(docF.t), 'FRS: el documento existe y no dice «asistencia de IA»');
    const almF = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, h: location.hash + location.search }));
    ok(almF.l === 0 && almF.s === 0 && almF.h === '#proyecto/' + PF + '/redactar?doc=FRS', 'FRS: sin almacenamiento del navegador y solo el tipo en la dirección');
    // GAMP 3: no aplica; sin URS: faltante
    await ir(p, s.base, PG, 'FRS');
    await p.locator('.sv-redactar-doc').first().waitFor({ timeout: 20000 });
    const fG = p.locator('.sv-redactar-doc[data-doc="FRS"]');
    ok(await fG.isDisabled() && /No aplica para esta categoría/.test(await fG.innerText()), 'FRS: con GAMP 3 el FRS no se ofrece y dice por qué');
    await ir(p, s.base, PS, 'FRS');
    await p.locator('.sv-redactor-req-previo--falta').first().waitFor({ timeout: 20000 });
    ok(/URS/.test(await p.locator('.sv-redactor-req-previo--falta').first().innerText()) && (await p.locator('button:has-text("Estimar costo")').count()) === 0, 'FRS: sin URS guardado lo dice y no deja estimar');
    await p.setViewportSize({ width: 720, height: 900 });
    ok(await p.evaluate(() => { const n = document.querySelector('.sv-nav'); return !n || n.scrollWidth <= n.clientWidth; }), 'FRS: el menú cabe a 720 px con tres documentos');
    ok(p.errores.length === 0, 'FRS: sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.context().close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
