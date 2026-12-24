// Prueba e2e de «Redactar documentos» para el RA (análisis de riesgos): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. El servidor de prueba se detiene siempre al terminar.
// Un solo servidor y un solo navegador. Tres proyectos con HLRA, URS y FRS guardados:
//   PA: recorrido completo de la pantalla; antes de guardar, el URS guardado cambia por SQL (como si lo hubiera editado alguien): un URS pasa a tratar de
//       eventos adversos (piso de severidad 4, con corrección) y aparece un URS en alcance sin riesgo (sin corrección). Se guarda igual.
//   PB: solo el hallazgo con corrección: «Aplicar corrección» guarda.
//   PC: el proyecto se cierra antes de guardar (409): se ve el motivo y no se ofrece «Guardar igual».
// El armador, el cálculo, los pisos y la autoverificación son los de producción; no hay ningún gancho en el código de producto.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PA = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', PB = 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', PC = 'cccccccc-3333-4333-8333-cccccccccccc';
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [PA, PB, PC] }];
const proyectos = [[PA, 'Sistema de muestras A', 'LAB-031'], [PB, 'Sistema de muestras B', 'LAB-032'], [PC, 'Sistema de muestras C', 'LAB-033']];
const CAPTURAS = process.env.SV_CAPTURA_DIR || '';
const IA = /asistencia de (la )?IA|asistido por IA|revisad[oa] por (una )?persona|generad[oa] (por|con) (IA|inteligencia)|redactad[oa] con IA/i;

// Peligros inventados (cada uno identifica su riesgo en pantalla).
const PEL1 = 'Una muestra se registra con un codigo repetido y se confunde con otra del mismo lote';
const PEL2 = 'Una muestra se da de baja sin motivo y nadie avisa al sistema de planta';
const PEL3 = 'Una alarma de temperatura de la camara no suena y el personal no detecta el desvio a tiempo';
const PEL4 = 'Un termometro patron pierde su calibracion y se registran lecturas erroneas en el laboratorio';
const MITIGACION = 'Revision de cada baja por el responsable del laboratorio antes de confirmarla';
const CONTROL_SIN_FUENTE = 'El procedimiento de calibracion mensual del termometro patron';
const MOTIVO = 'La conservacion del registro no tiene un modo de falla funcional propio';
const FUND = 'Afecta la confiabilidad del registro de la muestra en el laboratorio';
const riesgo = (urs, peligro, S, P, D, extra) => ({ urs, peligro, control: '', origenes: [], mitigacion: '', S, P, D, Pres: P, Dres: D, respaldo_residual: 'ninguno', fundamento: FUND, gap: '', fc: '', ...(extra || {}) });
// Una salida por tanda del escenario: T01 (URS-001 y URS-002), T02 (URS-003), T03 (URS-NF-001, exclusión), T04 (URS-NF-002).
const GUION = [
  { riesgos: [riesgo(['URS-001'], PEL1, 4, 3, 2),                                                                   // normal
    riesgo(['URS-002'], PEL2, 3, 2, 3, { mitigacion: MITIGACION, Dres: 2, respaldo_residual: 'mitigacion' })], exclusiones: [] },   // con mitigación escrita
  { riesgos: [riesgo(['URS-003'], PEL3, 2, 2, 2)], exclusiones: [] },                                                // alarmas de temperatura: piso 4, el modelo propone 2
  { riesgos: [], exclusiones: [{ urs: ['URS-NF-001'], motivo: MOTIVO }] },                                            // exclusión con motivo
  { riesgos: [riesgo(['URS-NF-002'], PEL4, 3, 2, 2, { control: CONTROL_SIN_FUENTE })], exclusiones: [] }];           // control que ninguna fuente describe
// Lo que la persona confirma en cada riesgo (reconocido por una parte de su peligro).
const CONF = {
  'codigo repetido': { S: 4, P: 3, D: 2, Pres: 3, Dres: 2 },
  'sin motivo y nadie avisa': { S: 3, P: 2, D: 3, Pres: 2, Dres: 2, mitigacion: 'aceptada' },
  'alarma de temperatura': { S: 4, P: 2, D: 2, Pres: 2, Dres: 2 },
  'termometro patron': { S: 3, P: 2, D: 2, Pres: 2, Dres: 2, mitigacion: 'rechazada' }
};
const ROT = { S: 'Severidad (S)', P: 'Probabilidad (P)', D: 'Detectabilidad (D)', Pres: 'Probabilidad residual', Dres: 'Detección residual', mitigacion: 'Mitigación propuesta' };

// Siembra (Python aislado): reutiliza las ayudas de las pruebas de rutas del RA. Se escribe en la carpeta temporal para no sumar archivos al repositorio.
const SEMBRADOR = [
  'import json, sys',
  'from pathlib import Path',
  'from types import SimpleNamespace',
  'raiz, db, pid, fuente, destino = sys.argv[1:6]',
  'sys.path.insert(0, raiz); sys.path.insert(0, raiz + "/tests")',
  'from _frs_helper import sembrar_frs',
  'from _ra_helper import frs_doc, urs_doc',
  'from _redactor_helper import sembrar_documento',
  'guion = json.loads(Path(fuente).read_text(encoding="utf-8"))',
  's = SimpleNamespace(db_path=db, ruta_guion=Path(destino), guion=guion)',
  'sembrar_frs(s, pid, urs=False)',
  'sembrar_documento(s, pid, "URS", urs_doc())',
  'sembrar_documento(s, pid, "FRS", frs_doc())'
].join('\n');
// Edita el URS guardado: `piso` mete «evento adverso» en el texto de URS-002; `nuevo` agrega URS-005 en alcance.
const EDITOR_URS = [
  'import json, sqlite3, sys',
  'db, pid, piso, nuevo = sys.argv[1:5]',
  'c = sqlite3.connect(db)',
  'j = json.loads(c.execute("SELECT json_data FROM documents WHERE project_id = ? AND doc_type = \'URS\'", (pid,)).fetchone()[0])',
  'sec = next(s for s in j["secciones"] if s.get("titulo") == "REQUERIMIENTOS FUNCIONALES")',
  'for f in sec["filas"]:',
  '    if isinstance(f, list) and isinstance(f[0], dict) and f[0].get("text") == "URS-002" and piso == "1": f[2] = f[2] + " y registrar cada evento adverso"',
  'if nuevo == "1": sec["filas"].append([{"text": "URS-005", "bold": True}, {"text": "MAN §5.5 (pág. 7)", "italics": True}, "exportar el listado de muestras a un archivo", {"text": "D", "bold": True}, {"text": "MEDIO", "bold": True}])',
  'c.execute("UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = \'URS\'", (json.dumps(j), pid))',
  'c.commit(); c.close()'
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
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_ra_'));
  const vivo = path.join(tmp, 'guion.json'), fuente = path.join(tmp, 'fuente.json'), sembrador = path.join(tmp, 'sembrar.py'), editor = path.join(tmp, 'editar.py');
  fs.writeFileSync(fuente, JSON.stringify(GUION)); fs.writeFileSync(sembrador, SEMBRADOR); fs.writeFileSync(editor, EDITOR_URS);
  const raiz = path.resolve(__dirname, '..', '..');
  const py = (script, ...args) => execFileSync(A.PY, ['-I', script, ...args], { stdio: 'pipe' });
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', AGENTES_GUION: vivo, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
      AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', REDACTORES_HABILITADOS: 'RA', REDACTOR_URS_GUARDADOS_POR_MIN: '60', VERIFICADOR_HABILITADO: '0' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    for (const pid of [PA, PB, PC]) py(sembrador, raiz, s.dbPath, pid, fuente, path.join(tmp, 'g_' + pid + '.json'));
    const sql = (q, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(sys.argv[2], sys.argv[3:]); c.commit(); c.close()', s.dbPath, q, ...args], { stdio: 'pipe' });
    const editarUrs = (pid, piso, nuevo) => py(editor, s.dbPath, pid, piso ? '1' : '0', nuevo ? '1' : '0');
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    await c.addInitScript(() => { window.__csp = []; document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); });
    const p = await c.newPage();
    const errores = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push(m.text()); });

    const art = (clave) => p.locator('article.sv-redactor-req', { hasText: clave });
    const sel = (a, k) => a.locator('select[aria-label^="' + ROT[k] + ' del"]');
    const poner = async (a, v) => { for (const k of Object.keys(ROT)) if (v[k] !== undefined) await sel(a, k).selectOption(String(v[k])); };
    const aceptado = (a) => a.locator('.sv-pildora:has-text("Aceptado")').waitFor({ timeout: 15000 });
    const rr = async (a) => Number(/Riesgo residual: (\d+)/.exec(await a.locator('[data-calculo="riesgo"]').innerText())[1]);
    const aTrabajo = async (pid) => {
      fs.copyFileSync(path.join(tmp, 'g_' + pid + '.json'), vivo);
      await p.goto('about:blank');
      await p.goto(s.base + '/#proyecto/' + pid + '/redactar?doc=RA', { waitUntil: 'domcontentloaded' });
      await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 });
      await p.click('button:has-text("Estimar costo")');
      await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
      await p.click('button:has-text("Confirmar máximo y redactar")');
      await p.waitForFunction(() => document.querySelectorAll('article.sv-redactor-req').length === 5, null, { timeout: 90000 });
    };
    const aceptarTodo = async () => {
      for (const clave of Object.keys(CONF)) { const a = art(clave); await poner(a, CONF[clave]); await a.locator('button:has-text("Aceptar")').click(); await aceptado(a); }
      const ex = art('conservacion del registro');
      await ex.locator('button:has-text("Aceptar")').click(); await aceptado(ex);
      await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar RA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    };
    const pedirGuardado = async () => { await p.click('button:has-text("Guardar RA")'); await p.click('dialog button:has-text("Guardar RA")'); };
    const dlg = () => p.locator('dialog[open]');
    const docRa = (pid) => p.evaluate(async (id) => { const r = await fetch('/api/projects/' + id + '/documents/RA'); return { st: r.status, t: await r.text() }; }, pid);
    const idsDe = (t) => [...new Set(t.match(/\bRA-\d{3}\b/g) || [])].sort().join(',');

    // ── PA. La pantalla: selectores, piso, mitigación, cálculo y exclusión ─────────────────────────────────────
    await aTrabajo(PA);
    ok((await p.locator('.sv-redactar-doc--activo .sv-redactar-doc__nombre').innerText()) === 'RA', 'el selector abre con el RA elegido');
    ok((await p.locator('article.sv-redactor-req').count()) === 5, 'la propuesta trae cuatro riesgos y una exclusión');
    const a1 = art('codigo repetido'), a2 = art('sin motivo y nadie avisa'), a3 = art('alarma de temperatura'), a4 = art('termometro patron'), ex = art('conservacion del registro');
    ok(await ex.locator('select').count() === 0 && /Requisito sin riesgo/.test(await p.locator('main').innerText()), 'la exclusión es una fila de «Requisito sin riesgo» sin selectores');
    ok(/Este requisito queda sin riesgo/.test(await ex.innerText()) && (await ex.innerText()).includes(MOTIVO) && /URS: URS-NF-001/.test(await ex.innerText()), 'la exclusión se ve con su motivo y su URS');
    await ex.locator('button:has-text("Aceptar")').click(); await aceptado(ex);
    ok(await ex.locator('.sv-pildora:has-text("Aceptado")').count() === 1, 'la exclusión se acepta sin elegir nada');
    ok(await p.locator('button:has-text("Guardar RA")').isDisabled(), 'guardar queda deshabilitado con riesgos sin decidir');

    // 1. aceptar sin elegir
    await a1.locator('button:has-text("Aceptar")').click();
    await a1.locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Severidad \(S\)»/.test(await a1.locator('[role="alert"]').innerText()) && await a1.locator('.sv-pildora:has-text("Aceptado")').count() === 0, '1. aceptar sin elegir S/P/D/Pres/Dres muestra «Elegí…» y no avanza');
    ok((await sel(a1, 'S').inputValue()) === '' && (await sel(a1, 'Dres').inputValue()) === '', '1. los selectores arrancan sin elegir');
    // 2. piso de severidad
    const opS = async (a) => (await sel(a, 'S').locator('option').evaluateAll((o) => o.map((x) => x.value))).filter((v) => v !== '').map(Number);
    ok((await opS(a3)).join() === '4,5' && Math.min(...await opS(a3)) >= 4, '2. el selector de S del riesgo con piso no ofrece valores menores a 4: ' + (await opS(a3)).join());
    ok(/Piso de severidad: mínimo 4/.test(await a3.locator('[data-piso="severidad"]').innerText()), '2. la pantalla muestra el mínimo («Piso de severidad: mínimo 4…»)');
    ok((await opS(a1)).join() === '1,2,3,4,5' && await a1.locator('[data-piso="severidad"]').count() === 0, '2. sin piso, S va de 1 a 5 y no hay aviso de piso');
    // 3. mitigación
    ok(await sel(a1, 'mitigacion').count() === 0 && await sel(a3, 'mitigacion').count() === 0, '3. los riesgos sin mitigación no la piden');
    ok(await sel(a2, 'mitigacion').count() === 1 && (await sel(a2, 'mitigacion').inputValue()) === '' && (await a2.innerText()).includes(MITIGACION), '3. la mitigación aparece en el riesgo que la trae y arranca sin elegir');
    ok(await sel(a4, 'mitigacion').count() === 1 && (await sel(a4, 'mitigacion').inputValue()) === '', '3. el control sin fuente pasa a mitigación propuesta y también pide decidirla');
    const t4 = await a4.innerText();
    ok(!/Control existente:/.test(t4) && t4.includes(CONTROL_SIN_FUENTE) && /Mitigación propuesta:/.test(t4), '3. el control que ninguna fuente describe no se muestra como control existente');
    await poner(a2, { S: 3, P: 2, D: 3, Pres: 2, Dres: 2 });
    await a2.locator('button:has-text("Aceptar")').click();
    await a2.locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Mitigación propuesta»/.test(await a2.locator('[role="alert"]').innerText()) && await a2.locator('.sv-pildora:has-text("Aceptado")').count() === 0, '3. con la mitigación sin decidir no se acepta el riesgo');
    // 4. cálculo del servidor y efecto de aceptar o rechazar la mitigación sobre el RR
    await poner(a2, { mitigacion: 'rechazada' });
    await a2.locator('button:has-text("Aceptar")').click(); await aceptado(a2);
    const txt2 = await a2.locator('[data-calculo="riesgo"]').innerText();
    ok(/Riesgo inicial: 18 \((Bajo|Medio|Alto)\)/.test(txt2) && /Riesgo residual: \d+ \((Bajo|Medio|Alto)\)/.test(txt2) && /Calculado por el sistema/.test(txt2), '4. se ven el RI (3×2×3 = 18) y el RR con su nivel, calculados por el servidor: ' + txt2);
    const rrRechazada = await rr(a2);
    await a2.locator('button:has-text("Volver a pendiente")').click();
    await a2.locator('button:has-text("Aceptar")').waitFor({ timeout: 15000 });
    await poner(a2, { mitigacion: 'aceptada' });
    await a2.locator('button:has-text("Aceptar")').click(); await aceptado(a2);
    const rrAceptada = await rr(a2);
    ok(rrAceptada < rrRechazada, '4. aceptar la mitigación baja el RR mostrado (rechazada ' + rrRechazada + ', aceptada ' + rrAceptada + ')');
    await poner(a1, CONF['codigo repetido']);
    await a1.locator('button:has-text("Aceptar")').click(); await aceptado(a1);
    ok(/Riesgo inicial: 24 /.test(await a1.locator('[data-calculo="riesgo"]').innerText()), '4. el RI del riesgo normal es S×P×D = 24');
    if (CAPTURAS) { fs.mkdirSync(CAPTURAS, { recursive: true }); await a3.scrollIntoViewIfNeeded(); await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-redactar-ra-revision.png'), fullPage: true }); }
    await poner(a3, CONF['alarma de temperatura']);
    await a3.locator('button:has-text("Aceptar")').click(); await aceptado(a3);
    await poner(a4, CONF['termometro patron']);
    await a4.locator('button:has-text("Aceptar")').click(); await aceptado(a4);
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar RA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    ok(await p.locator('button:has-text("Guardar RA")').isEnabled(), 'con todo decidido, «Guardar RA» se habilita');

    // 6a. dos hallazgos: uno con corrección y otro sin ella; «Guardar igual» exige la casilla
    editarUrs(PA, true, true);
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    const li = (cod) => dlg().locator('li[data-hallazgo="' + cod + '"]');
    ok(await li('severidad_bajo_piso').count() === 1 && await li('urs_sin_riesgo').count() === 1, '6. el diálogo lista la severidad bajo el piso y el requisito sin riesgo');
    ok(await li('severidad_bajo_piso').locator('button[data-corregir]').count() === 1 && await li('urs_sin_riesgo').locator('button[data-corregir]').count() === 0, '6. solo el hallazgo con corrección ofrece «Aplicar corrección»');
    const tdlg = (await dlg().innerText()).replace(/\s+/g, ' ');
    ok(!/severidad_bajo_piso|urs_sin_riesgo/.test(tdlg) && !tdlg.includes(PEL2), '6. el diálogo no muestra códigos internos ni texto libre del documento');
    ok(await dlg().locator('button:has-text("Guardar igual")').count() === 1 && await dlg().locator('button:has-text("Volver a revisar")').count() === 1, '6. se ofrecen «Guardar igual» y «Volver a revisar»');
    ok(await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled(), '6. «Guardar igual» queda deshabilitado hasta marcar la casilla');
    ok((await docRa(PA)).st === 404, '6. no se escribió ningún RA todavía');
    // un hallazgo sin corrección: queda solo «Guardar igual»
    await dlg().locator('button[data-corregir]').click();
    await p.waitForFunction(() => document.querySelectorAll('dialog[open] li').length === 1 && !document.querySelector('dialog[open] button[data-corregir]'), null, { timeout: 30000 });
    ok(await li('urs_sin_riesgo').count() === 1 && await dlg().locator('button:has-text("Aplicar corrección")').count() === 0 && await dlg().locator('button:has-text("Guardar igual")').count() === 1,
      '6. un hallazgo sin corrección ofrece solo «Guardar igual» (y «Volver a revisar»)');
    ok((await docRa(PA)).st === 404, '6. con un hallazgo que queda, nada se guardó');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("RA guardado")').waitFor({ timeout: 30000 });
    const dA = await docRa(PA);
    ok(dA.st === 200 && idsDe(dA.t) === 'RA-001,RA-002,RA-003,RA-004', '7. el RA queda guardado con ids RA-001…RA-004 continuos: ' + idsDe(dA.t));
    ok(/autoverificacion_aceptada/.test(dA.t) && /urs_sin_riesgo/.test(dA.t), '6. el documento deja registrado el hallazgo aceptado');
    ok(!IA.test(await p.locator('body').innerText()) && !IA.test(dA.t), '9. ni la pantalla ni el documento dicen «asistencia de IA» ni «revisado por una persona»');
    const dirA = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, h: location.hash + location.search }));
    ok(dirA.l === 0 && dirA.s === 0 && dirA.h === '#proyecto/' + PA + '/redactar?doc=RA', '9. sin almacenamiento del navegador y solo el tipo de documento en la dirección');

    // ── PB. Solo el hallazgo con corrección: «Aplicar corrección» guarda ───────────────────────────────────────────────
    await aTrabajo(PB);
    await aceptarTodo();
    editarUrs(PB, true, false);
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok(await dlg().locator('li').count() === 1 && await li('severidad_bajo_piso').count() === 1 && /Corrección propuesta: S = 4|S = 4/.test(await dlg().innerText()), '6. un solo hallazgo con su corrección propuesta (S = 4)');
    ok(await dlg().locator('button:has-text("Aplicar corrección")').count() === 1 && await dlg().locator('button:has-text("Guardar igual")').count() === 1, '6. se ofrecen «Aplicar corrección» y «Guardar igual»');
    await dlg().locator('button[data-corregir]').click();
    await p.locator('h2:text("RA guardado")').waitFor({ timeout: 30000 });
    const dB = await docRa(PB);
    ok(dB.st === 200 && idsDe(dB.t) === 'RA-001,RA-002,RA-003,RA-004', '7. «Aplicar corrección» guarda el RA con ids RA-001…RA-004: ' + idsDe(dB.t));
    ok(!/autoverificacion_aceptada/.test(dB.t), '6. con la corrección aplicada no queda ninguna inconsistencia aceptada');
    ok(!IA.test(await p.locator('body').innerText()) && !IA.test(dB.t), '9. el RA corregido tampoco dice «asistencia de IA» ni «revisado por una persona»');

    // ── PC. Proyecto cerrado: se ve el motivo y no se ofrece «Guardar igual» ────────────────────────────────────────────
    await aTrabajo(PC);
    await aceptarTodo();
    sql("UPDATE projects SET status='closed' WHERE id=?", PC);
    await pedirGuardado();
    await p.waitForFunction(() => /cerrado/i.test(document.body.innerText), null, { timeout: 30000 });
    ok(/El proyecto está cerrado/.test(await p.locator('body').innerText()), '8. con el proyecto cerrado la pantalla muestra el motivo');
    ok(await p.locator('button:has-text("Guardar igual")').count() === 0 && (await docRa(PC)).st === 404, '8. no se ofrece «Guardar igual» y no se guardó nada');

    // ── transversales ───────────────────────────────────────────────────────────────────────────────────────────────
    const csp = await p.evaluate(() => window.__csp);
    ok(csp.length === 0 && errores.length === 0, '9. sin errores de CSP, de la página ni de la consola' + (csp.length ? ': ' + csp.join(' | ') : '') + (errores.length ? ': ' + errores.join(' | ') : ''));
    await c.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
