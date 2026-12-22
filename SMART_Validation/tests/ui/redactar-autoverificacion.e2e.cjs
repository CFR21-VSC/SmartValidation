// Prueba e2e del diálogo de autoverificación de «Redactar documentos»: login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. El servidor de prueba se detiene siempre al terminar.
// El hallazgo es REAL: la persona deja el FRS listo para guardar y, antes de guardar, el texto de unos requisitos de la base de prueba se
// cambia por SQL (como si lo hubiera editado alguien) con «undefined», una mención a una sección que no existe o una frase de autoría;
// el armador y la autoverificación de producción hacen el resto. No hay ningún gancho en el código de producción.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PA = '77777777-7777-4777-8777-777777777777';   // FRS: un hallazgo corregible + uno no, y uno nuevo después de aceptar
const PB = '88888888-8888-4888-8888-888888888888';   // FRS: solo un hallazgo corregible
const py = (script, ...args) => execFileSync(A.PY, ['-I', path.join(__dirname, script), ...args], { stdio: 'pipe' });
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [PA, PB] }];
const proyectos = [[PA, 'Sistema de requisitos A', 'LAB-021'], [PB, 'Sistema de requisitos B', 'LAB-022']];
const MARCA1 = 'Marca-libre-uno', MARCA2 = 'Marca-libre-dos', MARCA3 = 'Marca-libre-tres';

async function memoriaLibreGb() {
  try {
    const out = execFileSync('powershell', ['-NoProfile', '-Command', '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'], { encoding: 'utf8' });
    return Number(out.trim()) / 1048576;
  } catch (_) { return 99; }
}
async function elegirYAceptar(art) {
  const sels = art.locator('select');
  for (let i = 0, n = await sels.count(); i < n; i++) if ((await sels.nth(i).inputValue()) === '') await sels.nth(i).selectOption({ index: 1 });
  await art.locator('button:has-text("Aceptar")').click();
  await art.locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
}

(async () => {
  let s = null, browser = null;
  const libre = await memoriaLibreGb();
  if (libre < 8) { console.log('FALLA memoria libre insuficiente para abrir un navegador: ' + libre.toFixed(1) + ' GB (se piden 8)'); process.exit(1); }
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_av_'));
  const vivo = path.join(tmp, 'guion.json');
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', AGENTES_GUION: vivo, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
      AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', REDACTORES_HABILITADOS: 'FRS', REDACTOR_URS_GUARDADOS_POR_MIN: '60' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    py('_sembrar_redactor_frs.py', s.dbPath, PA, vivo);
    py('_sembrar_redactor_frs.py', s.dbPath, PB, path.join(tmp, 'b.json'));
    const sql = (q, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); r=[list(x) for x in c.execute(sys.argv[2], sys.argv[3:]).fetchall()]; c.commit(); c.close(); print(json.dumps(r))',
      s.dbPath, q, ...args], { encoding: 'utf8' });
    // cambia el texto de la n-ésima exigencia funcional del proyecto (lo que el armador va a escribir en el documento)
    const alterar = (pid, n, texto) => sql("UPDATE redactor_items SET texto = ?, texto_editado = ? WHERE id = (SELECT id FROM redactor_items WHERE project_id = ? AND clase = 'funcional' ORDER BY orden, id LIMIT 1 OFFSET ?)",
      texto, texto, pid, String(n));
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    const p = await c.newPage();
    const errores = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push(m.text()); });

    const llegarAGuardar = async (pid) => {
      await p.goto('about:blank');
      await p.goto(s.base + '/#proyecto/' + pid + '/redactar?doc=FRS', { waitUntil: 'domcontentloaded' });
      await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 });
      await p.click('button:has-text("Estimar costo")');
      await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
      await p.click('button:has-text("Confirmar máximo y redactar")');
      await p.locator('.sv-redactor-req').first().waitFor({ timeout: 60000 });
      const nF = await p.locator('section.sv-redactor-grupo').count();
      for (let i = 0; i < nF; i++) {
        const filas = p.locator('section.sv-redactor-grupo').nth(i).locator('.sv-redactor-req');
        for (let k = 0, m = await filas.count(); k < m; k++) {
          if ((await filas.nth(k).locator('.sv-pildora:has-text("Aceptado")').count()) === 0) await elegirYAceptar(filas.nth(k));
        }
      }
      await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar FRS$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    };
    const pedirGuardado = async () => { await p.click('button:has-text("Guardar FRS")'); await p.click('dialog button:has-text("Guardar FRS")'); };
    const dlg = () => p.locator('dialog[open]');
    const textoDialogo = async () => (await dlg().innerText()).replace(/\s+/g, ' ');
    const docGuardado = (pid) => p.evaluate(async (id) => { const r = await fetch('/api/projects/' + id + '/documents/FRS'); return { st: r.status, t: await r.text() }; }, pid);

    // ── A. dos hallazgos: uno corregible y uno no ───────────────────────────────────────────────────────────────
    await llegarAGuardar(PA);
    alterar(PA, 0, MARCA1 + ' registro de cada muestra con su código undefined');
    alterar(PA, 1, MARCA2 + ' control de acceso según lo indicado en la sección 40 («REQUERIMIENTOS DE INTERFAZ»)');
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    let t = await textoDialogo();
    ok(/un texto roto/.test(t) && /una mención a una sección que no existe/.test(t), '1. el diálogo lista los hallazgos en frases legibles: ' + t.slice(0, 200));
    ok(!/texto_basura|mencion_seccion|frase_prohibida/.test(t) && !t.includes(MARCA1) && !t.includes(MARCA2) && !/registro de cada muestra/.test(t), '1. sin códigos internos ni texto libre del documento');
    ok(/Corrección propuesta: 7|Corrección propuesta: \d+/.test(t) && (await dlg().locator('button:has-text("Aplicar corrección")').count()) === 1, '1. solo el hallazgo corregible ofrece «Aplicar corrección»');
    ok(await dlg().evaluate((d) => d.contains(document.activeElement)), '1. el foco queda dentro del diálogo');
    ok(await dlg().locator('button:has-text("Volver a revisar")').count() === 1 && await dlg().locator('button:has-text("Guardar igual")').count() === 1, '1. ofrece «Volver a revisar» y «Guardar igual»');
    await p.keyboard.press('Escape');
    await p.waitForFunction(() => !document.querySelector('dialog[open]'), null, { timeout: 5000 });
    ok((await p.locator('button:has-text("Guardar FRS")').count()) >= 1 && (await p.locator('h2:text("FRS guardado")').count()) === 0, '1. Escape cierra el diálogo y vuelve a la revisión sin guardar nada');
    ok((await docGuardado(PA)).st === 404, '1. no se escribió ningún documento');
    // 2 y 3. reabrir; guardar igual deshabilitado hasta marcar la casilla; aplicar la corrección deja un solo hallazgo
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok(await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled(), '2. «Guardar igual» está deshabilitado hasta marcar la casilla');
    await dlg().locator('button:has-text("Aplicar corrección")').click();
    await dlg().locator('li').first().waitFor({ timeout: 30000 });
    await p.waitForFunction(() => document.querySelectorAll('dialog[open] li').length === 2 && !document.querySelector('dialog[open] button[data-corregir]'), null, { timeout: 30000 });
    t = await textoDialogo();
    ok(/un texto roto/.test(t) && /un término \(sigla, número o dato entre marcas\)/.test(t) && !/una mención a una sección/.test(t), '3. «Aplicar corrección» resolvió la mención y quedaron el texto roto y el término sin fuente que trae el propio texto de la prueba (no se guardó: todavía hay algo)');
    ok((await docGuardado(PA)).st === 404, '3. con un hallazgo que queda, nada se escribió');
    ok(await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled(), '3. el diálogo reabierto vuelve a pedir la casilla');
    // 4. aparece uno nuevo antes de aceptar: el diálogo se reabre con la lista nueva
    alterar(PA, 2, MARCA3 + ' texto redactado con asistencia de IA');
    await dlg().locator('input[type="checkbox"]').check();
    ok(await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isEnabled(), '2. con la casilla marcada «Guardar igual» se habilita');
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.waitForFunction(() => /Apareció algo que no habías visto/.test((document.querySelector('dialog[open]') || { textContent: '' }).textContent), null, { timeout: 30000 });
    t = await textoDialogo();
    ok((await dlg().locator('li').count()) >= 2 && /Apareció algo que no habías visto/.test(t) && /una frase que no puede ir en el documento/.test(t), '4. un hallazgo nuevo reabre el diálogo con la lista nueva y lo avisa');
    ok((await docGuardado(PA)).st === 404 && await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled(), '4. no se guardó y vuelve a pedir la confirmación');
    // 5. cabe a 720 px y sin texto libre
    await p.setViewportSize({ width: 720, height: 900 });
    ok(await dlg().evaluate((d) => { const r = d.getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth && d.scrollWidth <= d.clientWidth; }), '5. el diálogo cabe a 720 px');
    await p.setViewportSize({ width: 1400, height: 900 });
    ok(!(await textoDialogo()).includes('Marca-libre'), '4. la lista nueva tampoco muestra texto libre');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("FRS guardado")').waitFor({ timeout: 30000 });
    const avisoTxt = await p.locator('.sv-aviso[role="status"]').innerText();
    ok(/\d+ inconsistencia\(s\) aceptada\(s\)/.test(avisoTxt), '2. al guardar anuncia que quedaron hallazgos aceptados: ' + avisoTxt);
    const d = await docGuardado(PA);
    const json = JSON.parse(d.t);
    const jd = json.document && json.document.json_data;
    const cuerpo = typeof jd === 'string' ? JSON.parse(jd) : (jd || json.document);
    const acept = cuerpo && cuerpo.autoverificacion_aceptada;
    ok(d.st === 200 && Array.isArray(acept) && [...new Set(acept.map((x) => x.codigo))].sort().join() === 'frase_prohibida,termino_sin_fuente,texto_basura', '2. el documento guardado trae autoverificacion_aceptada con sus tres códigos: ' + JSON.stringify(acept));
    const plano = JSON.stringify(cuerpo);
    ok(!/sección 40/.test(plano) && /sección \d+ \(«REQUERIMIENTOS DE INTERFAZ»\)/.test(plano), '3. la corrección quedó escrita en el documento (la mención apunta a una sección que existe)');
    const aud = JSON.parse(sql("SELECT action, detail FROM audit_events WHERE project_id = ? AND action LIKE 'redactor_frs_autoverificacion%' ORDER BY id", PA));
    ok(aud.some((a) => a[0] === 'redactor_frs_autoverificacion_aceptada') && aud.some((a) => a[0] === 'redactor_frs_autoverificacion_corregida') && !aud.some((a) => /Marca-libre|undefined|registro de cada/.test(a[1])), '2. la auditoría registra la aceptación y la corrección solo con códigos: ' + aud.map((a) => a[0]).join(','));
    ok((await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, h: location.hash + location.search }))).h === '#proyecto/' + PA + '/redactar?doc=FRS', '5. la dirección lleva solo el tipo de documento');

    // ── B. un hallazgo corregible y otro que no (el texto de la prueba cita un título entre marcas que las fuentes no traen): «Aplicar corrección» corrige el primero y deja el otro ──
    fs.copyFileSync(path.join(tmp, 'b.json'), vivo);
    await llegarAGuardar(PB);
    alterar(PB, 0, MARCA2 + ' control de acceso según lo indicado en la sección 40 («REQUERIMIENTOS DE INTERFAZ»)');
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok((await dlg().locator('li').count()) === 2 && (await dlg().locator('button:has-text("Aplicar corrección")').count()) === 1, '3. con un hallazgo corregible y otro que no, el diálogo ofrece «Aplicar corrección» una sola vez');
    await dlg().locator('button:has-text("Aplicar corrección")').click();
    await p.waitForFunction(() => document.querySelectorAll('dialog[open] li').length === 1 && !document.querySelector('dialog[open] button[data-corregir]'), null, { timeout: 30000 });
    ok(/un término \(sigla, número o dato entre marcas\)/.test(await textoDialogo()) && (await docGuardado(PB)).st === 404, '3. la corrección dejó solo el término sin fuente y no se guardó nada');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("FRS guardado")').waitFor({ timeout: 30000 }).catch(async (e) => { console.log('DIAGNOSTICO: ' + (await p.locator('dialog[open]').count() ? await textoDialogo() : (await p.locator('.sv-aviso').allInnerTexts()).join(' | '))); throw e; });
    const dB = await docGuardado(PB);
    const jB = JSON.parse(dB.t).document.json_data;
    const planoB = JSON.stringify(typeof jB === 'string' ? JSON.parse(jB) : jB);
    ok(dB.st === 200 && /autoverificacion_aceptada/.test(planoB) && !/sección 40/.test(planoB) && /sección \d+ \(«REQUERIMIENTOS DE INTERFAZ»\)/.test(planoB), '3. quedó guardado con la mención corregida y solo el término aceptado');

    // sin almacenamiento del navegador ni errores
    const alm = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length }));
    ok(alm.l === 0 && alm.s === 0, '5. localStorage y sessionStorage quedan vacíos');
    ok(errores.length === 0, '5. sin errores de la página ni de la consola' + (errores.length ? ': ' + errores.join(' | ') : ''));
    await c.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
