// Prueba e2e de «Redactar documentos» para el VP (Plan de Validación): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. El servidor de prueba se detiene siempre al terminar.
// Un solo servidor y un solo navegador. Dos proyectos con HLRA guardado, creados por la API (así Documentos los abre de verdad):
//   PA (PPQ obligatorio): requisitos previos, redacción, filas de responsabilidades y cronograma, nombre y fecha que escribe la persona,
//       confirmación del tipo de validación, guardado directo, y el documento abierto en Documentos y dibujado con templates/vp.js.
//   PB (PPQ opcional): la autoverificación avisa (hlra_ppq_no_obligatorio) y la salida es «Guardar igual».
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const CAPTURAS = process.env.SV_CAPTURA_DIR || '';
const IA = /asistencia de (la )?IA|asistido por IA|revisad[oa] por (una )?persona|generad[oa] (por|con) (IA|inteligencia)|redactad[oa] con IA/i;
const NOMBRE = 'Persona Inventada Uno', FECHA = 'Marzo 2027';

// Siembra (Python aislado): las mismas ayudas de las pruebas de rutas del VP. Se escribe en la carpeta temporal.
const SEMBRADOR = [
  'import sys',
  'from pathlib import Path',
  'from types import SimpleNamespace',
  'raiz, db, pid, destino, ppq = sys.argv[1:6]',
  'sys.path.insert(0, raiz); sys.path.insert(0, raiz + "/tests")',
  'from _redactor_helper import sembrar_documento, sembrar_hlra',
  'from _vp_helper import hlra_ejemplo, salida_vp',
  's = SimpleNamespace(db_path=db, ruta_guion=Path(destino), guion=[salida_vp()])',
  'sembrar_hlra(s, pid, gampi=False, levantamiento=False)',
  'doc = hlra_ejemplo()',
  // Un HLRA corregido a mano en Documentos puede dejar el PQ como opcional en GAMP 4: el redactor de HLRA nunca lo arma así.
  'def marcar(n):',
  '    if isinstance(n, dict):',
  '        if str(n.get("documento", ""))[:3] in ("PPQ", "IPQ", "RPQ") and "estado" in n: n["estado"] = ppq',
  '        for v in n.values(): marcar(v)',
  '    elif isinstance(n, list):',
  '        for v in n: marcar(v)',
  'marcar(doc)',
  'sembrar_documento(s, pid, "HLRA", doc)'
].join('\n');

async function memoriaLibreGb() {
  try {
    const out = execFileSync('powershell', ['-NoProfile', '-Command', '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'], { encoding: 'utf8' });
    return Number(out.trim()) / 1048576;
  } catch (_) { return 99; }
}

(async () => {
  let s = null, browser = null;
  const libre = await memoriaLibreGb();
  if (libre < 8) { console.log('FALLA memoria libre insuficiente para abrir un navegador: ' + libre.toFixed(1) + ' GB (se piden 8)'); process.exit(1); }
  ok(true, 'memoria libre suficiente: ' + libre.toFixed(1) + ' GB');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_vp_'));
  const vivo = path.join(tmp, 'guion.json'), sembrador = path.join(tmp, 'sembrar.py');
  fs.writeFileSync(sembrador, SEMBRADOR);
  const raiz = path.resolve(__dirname, '..', '..');
  if (CAPTURAS) fs.mkdirSync(CAPTURAS, { recursive: true });
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', AGENTES_GUION: vivo, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
      AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', REDACTORES_HABILITADOS: 'VP', REDACTOR_URS_GUARDADOS_POR_MIN: '60', VERIFICADOR_HABILITADO: '0' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [], users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    await c.addInitScript(() => { window.__csp = []; document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); });
    const p = await c.newPage();
    const errores = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push(m.text()); });
    await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });

    // Proyecto por la API (con su snapshot vacío, para que el editor de Documentos lo conozca) y siembra del HLRA.
    const crear = async (nombre, sistema, ppq) => {
      const pid = await p.evaluate(async ([n, sis]) => {
        const post = async (u, b) => { const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }); return { st: r.status, j: await r.json() }; };
        const a = await post('/api/projects', { name: n, system_name: sis, cliente: 'Cliente de prueba', gamp_category: '4' });
        if (!a.j.ok) throw new Error('no se pudo crear: ' + a.st);
        const snap = { version: '3.0', systemInfo: { systemName: sis }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
        const b = await post('/api/projects/' + a.j.id + '/snapshot', { snapshot: snap, projectName: n, baseRev: 0 });
        if (b.st !== 200) throw new Error('snapshot ' + b.st);
        return a.j.id;
      }, [nombre, sistema]);
      const guion = path.join(tmp, 'g_' + sistema + '.json');
      execFileSync(A.PY, ['-I', sembrador, raiz, s.dbPath, pid, guion, ppq], { stdio: 'pipe' });
      return { pid, guion };
    };
    const A1 = await crear('Sistema de muestras A', 'LAB-041', 'Obligatorio');
    const B1 = await crear('Sistema de muestras B', 'LAB-042', 'Opcional');

    const docVp = (pid) => p.evaluate(async (id) => { const r = await fetch('/api/projects/' + id + '/documents/VP'); return { st: r.status, t: await r.text() }; }, pid);
    const main = () => p.locator('main');
    const grupo = (clase) => p.locator('section.sv-redactor-grupo:has(.sv-redactor-grupo__cab .sv-pildora:text-is("' + clase + '"))');
    const botonGuardar = () => p.locator('button:has-text("Guardar VP")');
    const dlg = () => p.locator('dialog[open]');
    const captura = async (nombre, nodo) => {
      if (!CAPTURAS) return;
      if (nodo) await nodo.evaluate((n) => n.scrollIntoView({ block: 'start' }));
      await p.screenshot({ path: path.join(CAPTURAS, nombre) });
    };
    const redactar = async (proy) => {
      fs.copyFileSync(proy.guion, vivo);
      await p.goto('about:blank');
      await p.goto(s.base + '/#proyecto/' + proy.pid + '/redactar?doc=VP', { waitUntil: 'domcontentloaded' });
      await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 }).catch(async (e) => { console.log('DIAGNOSTICO: ' + (await main().innerText()).replace(/\s+/g, ' ').slice(0, 900)); throw e; });
    };
    const hastaLaPropuesta = async () => {
      await p.click('button:has-text("Estimar costo")');
      await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
      await p.click('button:has-text("Confirmar máximo y redactar")');
      await p.locator('article.sv-redactor-req').first().waitFor({ timeout: 90000 });
    };
    const confirmarTodosLosGrupos = async () => {
      const n = await p.locator('section.sv-redactor-grupo').count();
      for (let i = 0; i < n; i++) {
        const g = p.locator('section.sv-redactor-grupo').nth(i);
        const b = g.locator('button:has-text("Confirmar todos"):not([disabled])');
        if (!(await b.count())) continue;
        await b.click();
        await g.locator('.sv-pildora:has-text("Propuesto")').first().waitFor({ state: 'detached', timeout: 15000 });
      }
    };
    const confirmarTipo = async () => {
      await p.locator('select[aria-label="Tipo de validación"]').selectOption('Prospectiva');
      await p.click('button:has-text("Confirmar los datos del documento")');
      await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar VP$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    };
    const pedirGuardado = async () => { await botonGuardar().click(); await p.click('dialog button:has-text("Guardar VP")'); };

    // ── PA. Requisitos, redacción y revisión ───────────────────────────────────────────────────────────────────
    await redactar(A1);
    ok((await p.locator('.sv-redactar-doc--activo .sv-redactar-doc__nombre').innerText()) === 'VP', '1. el selector ofrece el VP y abre con él elegido');
    ok(/Plan de validación/.test(await p.locator('.sv-redactar-doc[data-doc="VP"]').innerText()), '1. el selector lo nombra «Plan de validación»');
    const req = await p.locator('.sv-redactor-panel').first().innerText();
    ok(/HLRA guardado del proyecto/.test(req) && /Categoría GAMP decidida, igual a la del HLRA/.test(req) && /El proyecto todavía no tiene VP/.test(req)
      && (await p.locator('.sv-redactor-req-previo--falta').count()) === 0, '1. «Requisitos previos» muestra HLRA, categoría y que no hay VP, sin faltantes');
    ok(/No hay URS/.test(req) && /No hay análisis de riesgos/.test(req), '1. avisa que no hay URS ni RA');
    await captura('vp-1-requisitos.png');
    await hastaLaPropuesta();
    const clases = await p.locator('.sv-redactor-grupo__cab .sv-pildora').allInnerTexts();
    ok(['Propósito', 'Alcance incluido', 'Alcance excluido', 'Estrategia', 'Responsabilidad', 'Etapa del cronograma'].every((x) => clases.includes(x)),
      '2. la propuesta trae propósito, alcance, estrategia, responsabilidades y cronograma: ' + clases.join(', '));
    const nResp = await grupo('Responsabilidad').locator('article').count(), nEtapas = await grupo('Etapa del cronograma').locator('article').count();
    ok(nResp === 5 && nEtapas >= 5, '2. cinco responsabilidades y las etapas del cronograma: ' + nResp + ' y ' + nEtapas);
    ok((await grupo('Responsabilidad').locator('article:has-text("Nombre: Pendiente de definir")').count()) === 5
      && (await grupo('Etapa del cronograma').locator('article:has-text("Fecha: Pendiente de definir")').count()) === nEtapas, '3. nombres y fechas vacíos se muestran «Pendiente de definir»');
    ok(/El plan lleva \d+ documento\(s\) según el HLRA\. Sin nombre: 5 responsable\(s\)\. Sin fecha: \d+ etapa\(s\)\./.test(await p.locator('.sv-redactor-cobertura').innerText()),
      '2. la cobertura dice cuántos documentos lleva y lo que falta completar');
    ok(!/undefined|\[object|NaN\b/.test(await main().innerText()), '2. la pantalla no muestra «undefined», «[object» ni «NaN»');
    ok(!/Fuente: *(\n|$)|Sin fuente/.test(await main().innerText()) && /Fuente: Fila fija del plan/.test(await grupo('Responsabilidad').innerText()),
      '2. las filas que pone el sistema lo dicen y ninguna muestra «Sin fuente» ni la fuente vacía');

    // la persona completa un nombre y una fecha
    const editar = async (art, rotulo, valor) => {
      await art.locator('button:has-text("Editar")').click();
      await art.locator('input[aria-label^="' + rotulo + ' del"]').fill(valor);
      await art.locator('button:has-text("Guardar texto")').click();
      await art.locator('.sv-pildora:has-text("Editado")').waitFor({ timeout: 15000 });
    };
    const resp1 = grupo('Responsabilidad').locator('article').first(), etapa1 = grupo('Etapa del cronograma').locator('article').first();
    await editar(resp1, 'Nombre', NOMBRE);
    await editar(etapa1, 'Fecha', FECHA);
    ok((await resp1.innerText()).includes('Nombre: ' + NOMBRE), '3. el nombre escrito queda en la fila');
    ok((await etapa1.innerText()).includes('Fecha: ' + FECHA), '3. la fecha escrita queda en la fila');
    await captura('vp-2-responsables-y-cronograma.png', grupo('Responsabilidad'));

    // ── confirmación del tipo de validación y guardado ─────────────────────────────────────────────────────────
    await confirmarTodosLosGrupos();
    const motivos = await p.locator('.sv-redactor-motivos').innerText();
    ok(await botonGuardar().isDisabled() && /Tipo de validación/i.test(motivos) && !/sin decidir/.test(motivos), '4. con todo aceptado sigue bloqueado hasta confirmar el tipo de validación: ' + motivos.replace(/\s+/g, ' '));
    ok((await p.locator('select[aria-label="Tipo de validación"]').inputValue()) === '', '4. el tipo de validación arranca sin elegir');
    await captura('vp-3-confirmar-tipo.png', p.locator('.sv-redactar-doc-panel'));
    await confirmarTipo();
    ok(await botonGuardar().isEnabled(), '4. confirmado el tipo, «Guardar VP» se habilita');
    await pedirGuardado();
    await p.locator('h2:text("VP guardado")').waitFor({ timeout: 30000 }).catch(async (e) => { console.log('DIAGNOSTICO: ' + (await p.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 1200)); throw e; });
    const dA = await docVp(A1.pid);
    ok(dA.st === 200 && dA.t.includes(NOMBRE) && dA.t.includes(FECHA) && dA.t.includes('Pendiente de definir') && dA.t.includes('Prospectiva'),
      '4. el VP queda guardado con el nombre, la fecha, el tipo y lo pendiente a la vista');
    ok(!/autoverificacion_aceptada/.test(dA.t) && !IA.test(dA.t) && !IA.test(await p.locator('body').innerText()), '4. guardó sin hallazgos y sin leyendas de IA');
    const fin = await p.locator('.sv-redactor-panel--bien').innerText();
    ok(!/con 0 /.test(fin), '4. el resultado no dice «con 0 elementos»: ' + fin.replace(/\s+/g, ' ').slice(0, 200));

    // ── el documento en Documentos, dibujado con templates/vp.js ───────────────────────────────────────────────
    const almacen = () => p.evaluate((n) => ({ dir: decodeURIComponent(location.hash + location.search), claves: [localStorage, sessionStorage].flatMap((a) => Object.keys(a).filter((k) => String(a.getItem(k)).includes(n))) }), NOMBRE);
    const antes = await almacen();
    ok(!antes.claves.length && !antes.dir.includes(NOMBRE), '7. al redactar y guardar, el nombre escrito no queda en el almacenamiento del navegador ni en la dirección');
    await p.locator('[data-foco="abrir"]').click();
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    const marco = p.frames().find((f) => f !== p.mainFrame());
    await marco.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 30000 });
    await marco.waitForFunction(() => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).type === 'VP'; } catch (_) { return false; } }, null, { timeout: 30000 });
    const r = await marco.evaluate(async () => {
      const d = JSON.parse(document.getElementById('vsJsonEditor').value);
      const VS = window.ValidationSuite;
      const textos = [];
      (function ir(n) {
        if (typeof n === 'string') { textos.push(n); return; }
        if (Array.isArray(n)) { n.forEach(ir); return; }
        if (n && typeof n === 'object') { ['text', 'stack', 'columns', 'ul', 'ol'].forEach((k) => { if (n[k] !== undefined) ir(n[k]); }); if (n.table) ir(n.table.body); }
      })(VS.armarContenidoDocumento(JSON.parse(JSON.stringify(d))));
      const blob = await VS.renderDocument(JSON.parse(JSON.stringify(d)), { download: false });
      const titulos = (d.secciones || []).filter((x) => x.titulo && x.numero !== null && x.tipo !== 'subseccion').map((x) => x.titulo);
      const pdf = await new Promise((ok) => { const l = new FileReader(); l.onload = () => ok(String(l.result).split(',')[1] || ''); l.readAsDataURL(blob); });
      return { todo: textos.join('\n'), bytes: blob ? blob.size : 0, titulos, pdf };
    });
    if (CAPTURAS) fs.writeFileSync(path.join(CAPTURAS, 'vp-documento.pdf'), Buffer.from(r.pdf, 'base64'));
    const principales = r.todo.split('\n').filter((t) => /^\d+\. [A-ZÁÉÍÓÚÑ]/.test(t));
    ok(r.bytes > 10000, '6. templates/vp.js arma el PDF del VP guardado: ' + r.bytes + ' bytes');
    ok(r.titulos.every((t) => principales.some((x) => x.endsWith('. ' + t))), '6. salen todos los títulos principales: ' + principales.join(' | '));
    const nums = principales.map((t) => parseInt(t, 10));
    ok(nums.every((n, i) => n === i + 1), '6. la numeración de las secciones es continua: ' + nums.join(','));
    ok(r.todo.indexOf('. CRITERIOS DE ACEPTACIÓN GENERALES') > 0 && r.todo.indexOf('. CRITERIOS DE ACEPTACIÓN GENERALES') < r.todo.indexOf('El sistema se considera VALIDADO'),
      '6. el cartel de validado sale debajo del título de los criterios de aceptación');
    const subs = r.todo.split('\n').filter((t) => /^\d+\.\d+ /.test(t));
    const desfasadas = subs.filter((t) => {
      const n = parseInt(t, 10), padre = principales.find((x) => parseInt(x, 10) === n) || '';
      const esperado = /\((IQ|OQ|PQ)\)|Performance Qualification/.test(t) ? /CALIFICACIÓN/ : /severidad|no conformidad/i.test(t) ? /DESVIACIONES/ : /validación$/i.test(t) && /Durante|Después/.test(t) ? /CAMBIOS/ : /ALCANCE/;
      return !esperado.test(padre);
    });
    ok(subs.length >= 7 && !desfasadas.length, '6. los subtítulos N.M quedan bajo su sección' + (desfasadas.length ? ': ' + desfasadas.join(' | ') : ' (' + subs.length + ')'));
    ok(!/Tipo de seccion desconocido|undefined|\[object|NaN\b/.test(r.todo), '6. el documento no trae «desconocido», «undefined», «[object» ni «NaN»');
    ok(r.todo.includes(NOMBRE) && r.todo.includes(FECHA) && !IA.test(r.todo), '6. el PDF lleva el nombre y la fecha escritos y ninguna leyenda de IA');
    await p.waitForTimeout(800);
    await captura('vp-5-documento.png');

    // ── PB. La autoverificación avisa y la salida es «Guardar igual» ───────────────────────────────────────────
    await redactar(B1);
    await hastaLaPropuesta();
    await confirmarTodosLosGrupos();
    await confirmarTipo();
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok((await dlg().locator('li[data-hallazgo="hlra_ppq_no_obligatorio"]').count()) === 1 && !/hlra_ppq_no_obligatorio|una inconsistencia$/.test(await dlg().locator('li').first().innerText()),
      '5. el diálogo dice el hallazgo en una frase legible: ' + (await dlg().locator('li').first().innerText()).replace(/\s+/g, ' '));
    ok((await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled()) && (await docVp(B1.pid)).st === 404, '5. no se guardó nada y «Guardar igual» pide marcar la casilla');
    await captura('vp-4-hallazgo.png');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("VP guardado")').waitFor({ timeout: 30000 });
    const dB = await docVp(B1.pid);
    ok(dB.st === 200 && /autoverificacion_aceptada/.test(dB.t) && /hlra_ppq_no_obligatorio/.test(dB.t), '5. «Guardar igual» guarda y deja registrado el hallazgo aceptado');

    console.log('INFO  claves del navegador con el nombre tras abrir el documento en el editor clásico: ' + JSON.stringify((await almacen()).claves));
    const csp = await p.evaluate(() => window.__csp);
    ok(csp.length === 0 && errores.length === 0, '7. sin errores de CSP, de la página ni de la consola' + (csp.length ? ': ' + csp.join(' | ') : '') + (errores.length ? ': ' + errores.join(' | ') : ''));
    await c.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})().catch((e) => { console.log('FALLA excepcion: ' + (e && e.stack || e)); process.exit(1); });
