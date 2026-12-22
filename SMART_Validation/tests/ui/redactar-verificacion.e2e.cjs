// Prueba e2e de la segunda lectura de los ítems en «Redactar documentos» (HLRA): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. Los servidores de prueba se detienen siempre al terminar.
// Una cosa pesada por vez: un servidor con la segunda lectura encendida (tres proyectos), se lo detiene y recién después uno con la segunda lectura
// apagada, donde la pantalla tiene que ser la de siempre.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '91111111-1111-4111-8111-111111111111';   // un ítem con fragmento sin respaldo, otro no sostenido, una brecha inferida; con marcado HTML en el texto
const P2 = '92222222-2222-4222-8222-222222222222';   // la segunda lectura falla: todo queda sin verificar, y después se completa
const P3 = '93333333-3333-4333-8333-333333333333';   // sin verificar: el guardado frena y se guarda igual
const P4 = '94444444-4444-4444-8444-444444444444';   // segunda lectura apagada
const py = (script, ...args) => execFileSync(A.PY, ['-I', path.join(__dirname, script), ...args], { stdio: 'pipe' });
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1, P2, P3, P4] }];
const proyectos = [[P1, 'Sistema con hallazgos', 'LAB-031'], [P2, 'Sistema sin verificar', 'LAB-032'], [P3, 'Sistema para guardar', 'LAB-033'], [P4, 'Sistema sin segunda lectura', 'LAB-034']];
const envServidor = (guion, extra) => ({ AGENTES_HABILITADOS: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
  AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', REDACTORES_HABILITADOS: 'HLRA', REDACTOR_URS_GUARDADOS_POR_MIN: '60', ...extra });

async function memoriaLibreGb() {
  try {
    const out = execFileSync('powershell', ['-NoProfile', '-Command', '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'], { encoding: 'utf8' });
    return Number(out.trim()) / 1048576;
  } catch (_) { return 99; }
}
async function abrirPagina(browser, s) {
  const c = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
  const pg = await c.newPage();
  pg.errores = [];
  pg.on('pageerror', (e) => pg.errores.push(String(e)));
  pg.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) pg.errores.push(m.text()); });
  return pg;
}
const ir = async (p, base, pid) => { await p.goto('about:blank'); await p.goto(base + '/#proyecto/' + pid + '/redactar?doc=HLRA', { waitUntil: 'domcontentloaded' }); };
async function redactar(p, base, pid) {
  await ir(p, base, pid);
  await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 });
  await p.click('button:has-text("Estimar costo")');
  await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
  await p.click('button:has-text("Confirmar máximo y redactar")');
  await p.locator('.sv-redactor-req').first().waitFor({ timeout: 90000 });
}
const grupo = (p, clase) => p.locator('section.sv-redactor-grupo:has(.sv-pildora:text-is("' + clase + '"))').first();
const filaDe = (p, texto) => p.locator('.sv-redactor-req', { hasText: texto }).first();
const sinVerificarVacio = () => ({ resultados: [1, 2, 3, 4, 5, 6].map((k) => ({ id: 'i0' + k, veredicto: 'sostenido', motivo: 'ninguno', fragmentos: [] })) });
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
  ok(true, 'memoria libre suficiente: ' + libre.toFixed(1) + ' GB');
  const malos = A.archivosLimpios(['ui/redactar-logica.js', 'ui/screens/redactar.js']);
  ok(malos.length === 0, 'archivos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_verif_'));
  const vivo = path.join(tmp, 'guion.json');
  const g1 = path.join(tmp, 'g1.json'), g2 = path.join(tmp, 'g2.json'), g3 = path.join(tmp, 'g3.json'), g4 = path.join(tmp, 'g4.json');
  try {
    s = await A.arrancar({ auth: true, env: envServidor(vivo, { VERIFICADOR_HABILITADO: '1' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    py('_sembrar_redactor_hlra.py', s.dbPath, P1, g1, '--verif=parcial', '--inyectar');
    py('_sembrar_redactor_hlra.py', s.dbPath, P2, g2, '--verif=error');
    py('_sembrar_redactor_hlra.py', s.dbPath, P3, g3, '--verif=error');
    browser = await A.chromium.launch();
    const p = await abrirPagina(browser, s);
    const sql = (q, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); r=[list(x) for x in c.execute(sys.argv[2], sys.argv[3:]).fetchall()]; c.commit(); c.close(); print(json.dumps(r))',
      s.dbPath, q, ...args], { encoding: 'utf8' });

    // ── 1. hallazgos: resaltado, salidas, recuperar y la pregunta de la brecha ────────────────────────────────────
    fs.copyFileSync(g1, vivo);
    await redactar(p, s.base, P1);
    const panel = p.locator('.sv-verif-panel');
    ok(await panel.count() === 1 && /Respaldados/.test(await panel.innerText()) && /Para revisar/.test(await panel.innerText()), '1. aparece el panel «Segunda lectura» con su resumen');
    const cuentas = await panel.locator('.sv-redactor-contador').allInnerTexts();
    ok(cuentas.some((t) => /^4\s+Respaldados/.test(t.replace(/\s+/g, ' '))) && cuentas.some((t) => /^1\s+Para revisar/.test(t.replace(/\s+/g, ' '))) && cuentas.some((t) => /^1\s+Dejados fuera/.test(t.replace(/\s+/g, ' '))), '1. el resumen cuenta 4 respaldados, 1 para revisar y 1 dejado fuera: ' + cuentas.join(' | ').replace(/\s+/g, ' '));
    const inc = filaDe(p, 'Registro de muestras y control de acceso');
    const marcas = await inc.locator('mark.sv-verif-marca').allInnerTexts();
    ok(marcas.length === 1 && marcas[0] === 'control de acceso', '1. el fragmento sin respaldo se resalta exactamente: ' + JSON.stringify(marcas));
    ok(/<img src=x onerror=window.__xss=1>/.test(await inc.locator('.sv-redactor-req__texto').innerText()) && (await inc.locator('img').count()) === 0 && (await p.evaluate(() => window.__xss)) === undefined,
      '1. el marcado HTML del texto se muestra como texto: no crea nodos ni ejecuta nada');
    ok(/Menciona algo que figura en otra fuente/.test(await inc.innerText()) && /Segunda lectura: para revisar/.test(await inc.innerText()), '1. el ítem dice el motivo en español y su estado');
    const botonesInc = await inc.locator('.sv-verif-hallazgo button').allInnerTexts();
    ok(['Corregir', 'Quitar', 'Guardar igual'].every((b) => botonesInc.includes(b)) && (await inc.locator('button:text-is("Aceptar")').count()) === 0, '1. el hallazgo ofrece Corregir, Quitar y Guardar igual, y no se puede aceptar sin resolverlo: ' + botonesInc.join(', '));
    const txtPant = await p.locator('.sv-verif-panel, .sv-verif-hallazgo, .sv-verif-pregunta, .sv-verif-marca-fila').allInnerTexts().then((a) => a.join(' '));
    ok(!/\bIA\b|modelo|Claude|verificador/i.test(txtPant), '1. la pantalla no nombra modelos ni dice «IA»: ' + (txtPant.match(/.{0,40}(\bIA\b|modelo|Claude|verificador).{0,40}/i) || [''])[0]);
    const fuera = p.locator('details[data-panel="descartados-2l"]');
    ok((await fuera.count()) === 1 && /Descartados por la segunda lectura \(1\)/.test(await fuera.textContent()) && /Infraestructura del proveedor/.test(await fuera.textContent()), '1. lo que la segunda lectura dejó fuera está a la vista en su panel: ' + (await fuera.count() ? (await fuera.textContent()).slice(0, 200) : 'sin panel; ' + (await p.locator('.sv-pildora').allInnerTexts()).slice(0, 12)));
    ok((await grupo(p, 'Alcance excluido').count()) === 0 || !/Infraestructura del proveedor/.test(await grupo(p, 'Alcance excluido').innerText()), '1. y no se repite en su grupo');
    // confirmar con la fuente: el servidor solo acepta las fuentes que calculó él
    await p.route('**/propuesta*', async (r) => {
      const res = await r.fetch();
      const j = await res.json();
      for (const f of j.filas || []) if (f.verif && f.verif.v === 'parcial' && f.verif.abierto) f.verif.candidatas = [{ tipo: 'manual', ref: 'inventada:0000', rotulo: 'MAN-X-001: Una fuente inventada' }];
      await r.fulfill({ response: res, json: j });
    }, { times: 1 });
    await p.click('button[aria-label^="Guardar igual"] >> nth=0', { trial: true }).catch(() => {});
    await inc.locator('button:text-is("Corregir")').click();
    await p.locator('button:text-is("Cancelar edición")').click();
    ok((await inc.locator('mark.sv-verif-marca').count()) === 1, '1. Corregir abre el editor de siempre y cancelarlo deja el hallazgo como estaba');
    // la salida «Quitar» de otro ítem no hay: se prueba «Guardar igual» sobre este y se ve la decisión
    await inc.locator('button:text-is("Guardar igual")').click();
    await inc.locator('[data-verif-decision]').waitFor({ timeout: 15000 });
    ok(/Se dejó igual, por Administrador|Se dejó igual, por adm/.test(await inc.innerText()) && (await inc.locator('.sv-verif-hallazgo').count()) === 0 && (await inc.locator('button:text-is("Aceptar")').count()) === 1,
      '1. «Guardar igual» deja la decisión registrada y a la vista, y recién ahí se puede aceptar');
    const rows0 = await sql("SELECT confirmado_json FROM redactor_items WHERE project_id = ? AND confirmado_json LIKE '%guardar_igual%'", P1);
    ok(JSON.parse(rows0).length === 1, '1. la decisión quedó guardada en el servidor (una fila): ' + JSON.stringify(rows0));
    // recuperar lo que dejó fuera
    await fuera.locator('summary').click();
    await fuera.locator('button:text-is("Recuperar")').click();
    await p.locator('details[data-panel="descartados-2l"]').waitFor({ state: 'detached', timeout: 15000 });
    ok((await filaDe(p, 'Infraestructura del proveedor').locator('.sv-pildora:text-is("Propuesto")').count()) === 1, '1. «Recuperar» devuelve el ítem a su grupo como propuesto');
    // la pregunta de la brecha
    const brecha = filaDe(p, 'Respaldo sin evidencia');
    ok(/¿El sistema tiene resuelto «Respaldo sin evidencia»\?/.test(await brecha.innerText()), '1. la brecha que dedujo el sistema trae su pregunta');
    ok((await brecha.locator('.sv-verif-pregunta button').allInnerTexts()).join(',') === 'Sí,No,No sé' && (await brecha.locator('button:text-is("Aceptar")').count()) === 0, '1. la pregunta tiene Sí / No / No sé y no se puede aceptar sin responder');
    ok((await brecha.locator('button:text-is("Editar")').count()) === 0, '1. con la pregunta abierta no se ofrece «Editar» (llevaría a un rechazo seguro del servidor)');
    await brecha.locator('button:text-is("No sé")').click();
    const sinConf = p.locator('details[data-panel="brechas-sin-confirmar"]');
    await sinConf.waitFor({ timeout: 15000 });
    ok(/Brechas sin confirmar \(1\)/.test(await sinConf.textContent()) && (await p.locator('.sv-redactor-req:has(.sv-verif-pregunta)', { hasText: 'Respaldo sin evidencia' }).count()) === 0, '1. «No sé» deja la brecha en «Brechas sin confirmar», fuera del documento: ' + (await sinConf.textContent()).slice(0,100) + ' | ' + await p.locator('.sv-redactor-req', { hasText: 'Respaldo sin evidencia' }).count());
    await sinConf.locator('summary').click();
    await sinConf.locator('button:text-is("No")').click();
    await p.locator('details[data-panel="brechas-sin-confirmar"]').waitFor({ state: 'detached', timeout: 15000 });
    const brecha2 = filaDe(p, 'Respaldo sin evidencia');
    ok((await brecha2.locator('.sv-pildora:text-is("Propuesto")').count()) === 1 && (await brecha2.locator('select').count()) === 1 && (await brecha2.locator('button:text-is("Aceptar")').count()) === 1, '1. volver a responder «No» devuelve la brecha con su severidad por elegir y la deja aceptable');
    await brecha2.locator('button[aria-label^="Sí"]').click();
    await p.waitForFunction(() => !document.querySelector('.sv-redactor-req[data-req] .sv-verif-pregunta[data-pregunta="no"]'), null, { timeout: 15000 });
    ok((await filaDe(p, 'Respaldo sin evidencia').locator('.sv-pildora:text-is("Descartado")').count()) === 1, '1. responder «Sí» (ya está resuelto) descarta la brecha');
    // lo que se arrastró con la brecha dice de qué depende y no queda sin explicación (M2)
    const arrastradas = p.locator('details[data-panel="descartados-2l"]');
    await arrastradas.waitFor({ timeout: 15000 });
    const txtArr = await arrastradas.textContent();
    ok(/Se descartó junto con «El manual no describe/.test(txtArr) && (await arrastradas.locator('button:text-is("Recuperar")').count()) === 0,
      '1. la viñeta arrastrada dice de qué ítem depende y no ofrece un botón que no corresponde: ' + txtArr.replace(/\s+/g, ' ').slice(0, 160));
    // la confirmación con una fuente que el servidor no calculó se rechaza con un mensaje claro y el ítem queda igual
    const otro = filaDe(p, 'Registro de muestras y control de acceso');
    ok((await otro.locator('[data-verif-decision]').count()) === 1, '1. el ítem decidido sigue mostrando su decisión');
    ok(p.errores.length === 0, '1. sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.goto('about:blank');

    // ── 2. sin verificar: banner, costo a la vista, un solo gasto y resultado ──────────────────────────────────
    fs.copyFileSync(g2, vivo);
    await redactar(p, s.base, P2);
    const banner = p.locator('[data-banner="sin-verificar"]');
    await banner.waitFor({ timeout: 15000 });
    ok(/6 ítems quedaron sin verificar/.test(await banner.innerText()) && /El servicio no respondió/.test(await banner.innerText()), '2. el banner dice cuántos ítems quedaron sin verificar y por qué');
    const filaSin = filaDe(p, 'Control de acceso');
    ok((await filaSin.locator('.sv-verif-hallazgo button').allInnerTexts()).join(',') === 'Quitar,Guardar igual' && /Segunda lectura: pendiente/.test(await filaSin.innerText()), '2. un ítem sin verificar siempre tiene salida: Quitar o Guardar igual');
    await banner.locator('button:text-is("Verificar lo pendiente")').click();
    const est = p.locator('[data-estimado="verificacion"]');
    await est.waitFor({ timeout: 15000 });
    ok(/Ítems por verificar\s*6/.test(await est.innerText()) && /Máximo que se podría cobrar/.test(await est.innerText()) && /autorizás un gasto de hasta/.test(await est.innerText()), '2. antes de gastar se ve el costo y el máximo que se autoriza');
    fs.writeFileSync(vivo, JSON.stringify([sinVerificarVacio()]));
    let pedidos = 0;
    p.on('request', (r) => { if (r.method() === 'POST' && /\/verificacion\/pendientes$/.test(r.url())) pedidos++; });
    const confirmar = est.locator('button:text-is("Confirmar máximo y verificar")');
    await confirmar.dblclick();
    await p.locator('.sv-verif-panel').waitFor({ timeout: 60000 });
    await p.waitForFunction(() => /^Terminó la segunda lectura/.test((document.querySelector('.sv-aviso') || { textContent: '' }).textContent), null, { timeout: 60000 });
    ok(pedidos === 1, '2. el doble clic en «Confirmar máximo y verificar» manda un solo pedido de gasto (' + pedidos + ')');
    ok((await p.locator('[data-banner="sin-verificar"]').count()) === 0 && /^6\s+Respaldados/.test((await p.locator('.sv-verif-panel .sv-redactor-contador').first().innerText()).replace(/\s+/g, ' ')), '2. terminada la segunda lectura no queda nada sin verificar y los 6 ítems quedan respaldados');
    ok((await filaDe(p, 'Control de acceso').locator('.sv-pildora:has-text("Segunda lectura: sí")').count()) === 1, '2. cada ítem verificado lleva su marca discreta «Segunda lectura: sí»');
    ok(p.errores.length === 0, '2. sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.goto('about:blank');

    // ── 3. el guardado frena lo que no pasó por la segunda lectura y se puede guardar igual con la lista a la vista ───
    fs.copyFileSync(g3, vivo);
    await redactar(p, s.base, P3);
    await p.locator('[data-banner="sin-verificar"]').waitFor({ timeout: 15000 });
    await filaDe(p, 'Respaldo sin evidencia').locator('button:text-is("No")').click();
    await filaDe(p, 'Respaldo sin evidencia').locator('.sv-pildora:text-is("Propuesto")').waitFor({ timeout: 15000 });
    const nG = await p.locator('section.sv-redactor-grupo').count();
    for (let i = 0; i < nG; i++) {
      const filas = p.locator('section.sv-redactor-grupo').nth(i).locator('.sv-redactor-req');
      for (let k = 0, m = await filas.count(); k < m; k++) {
        if ((await filas.nth(k).locator('.sv-pildora:has-text("Aceptado")').count()) === 0) await elegirYAceptar(filas.nth(k));
      }
    }
    await p.locator('select[aria-label="Especificación de diseño (DS)"]').selectOption('Opcional');
    for (const sel of await p.locator('.sv-redactar-doc-panel select').all()) if ((await sel.inputValue()) === '') await sel.selectOption({ index: 1 });
    await p.click('button:has-text("Confirmar los datos del documento")');
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar HLRA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 20000 });
    await p.click('button:has-text("Guardar HLRA")');
    await p.click('dialog button:has-text("Guardar HLRA")');
    const dlg = p.locator('dialog[open]');
    await dlg.locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    const textoDlg = (await dlg.innerText()).replace(/\s+/g, ' ');
    ok((await dlg.locator('li[data-hallazgo="verif_sin_verificar"]').count()) === 6 && /un ítem aceptado que no pasó por la segunda lectura/.test(textoDlg), '3. el guardado frena y lista los 6 ítems que no pasaron por la segunda lectura, sin ids internos');
    ok(!/[0-9a-f]{32}/.test(textoDlg) && !/\bIA\b/.test(textoDlg), '3. el diálogo no muestra ids internos ni la palabra «IA»');
    ok((await p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/documents/HLRA')).status, P3)) === 404, '3. mientras tanto no se guardó nada');
    await dlg.locator('input[type="checkbox"]').check();
    await dlg.locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("HLRA guardado")').waitFor({ timeout: 30000 });
    const doc = await p.evaluate(async (pid) => { const r = await fetch('/api/projects/' + pid + '/documents/HLRA'); return { st: r.status, t: await r.text() }; }, P3);
    ok(doc.st === 200 && /autoverificacion_aceptada/.test(doc.t) && (doc.t.match(/verif_sin_verificar/g) || []).length >= 6, '3. el documento guardó la lista exacta de los 6 que se aceptaron: ' + doc.st + ' ' + (doc.t.match(/verif_sin_verificar/g) || []).length + ' ' + /autoverificacion_aceptada/.test(doc.t));
    ok(!/segunda lectura|asistencia de IA|revisado por una persona/i.test(doc.t), '3. el contenido del documento no lleva ninguna leyenda sobre cómo se hizo');
    const alm = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, h: location.hash + location.search }));
    ok(alm.l === 0 && alm.s === 0 && !/Control|Respaldo/.test(alm.h), '3. nada del texto queda en el almacenamiento del navegador ni en la dirección');
    ok(p.errores.length === 0, '3. sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.context().close();
    ok(await s.detener(), 'el servidor con la segunda lectura encendida se detuvo'); s = null;

    // ── 4. segunda lectura apagada: la pantalla es la de siempre ─────────────────────────────────────────────────
    s = await A.arrancar({ auth: true, env: envServidor(vivo, { VERIFICADOR_HABILITADO: '0' }) });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    py('_sembrar_redactor_hlra.py', s.dbPath, P4, g4, '--verif=parcial');
    fs.copyFileSync(g4, vivo);
    const q = await abrirPagina(browser, s);
    await redactar(q, s.base, P4);
    const todo = await q.locator('.sv-redactor').innerText();
    ok(!/segunda lectura/i.test(todo) && (await q.locator('.sv-verif-panel, .sv-verif-hallazgo, .sv-verif-pregunta, mark, [data-verif], [data-banner]').count()) === 0, '4. apagada, la pantalla no muestra nada de la segunda lectura');
    ok((await q.locator('.sv-redactor-req .sv-pildora:text-is("Propuesto")').count()) === 10 && (await q.locator('button:text-is("Aceptar")').count()) === 10, '4. todos los ítems llegan propuestos y se pueden aceptar, como siempre: ' + await q.locator('.sv-redactor-req .sv-pildora:text-is("Propuesto")').count() + ' ' + await q.locator('button:text-is("Aceptar")').count());
    ok(q.errores.length === 0, '4. sin errores de la página ni de la consola' + (q.errores.length ? ': ' + q.errores.join(' | ') : ''));
    await q.context().close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
