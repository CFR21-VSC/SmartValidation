// Prueba e2e de «Redactar documentos» para el RA (análisis de riesgos): login real, base aislada y proveedor SIMULADO (AGENTES_GUION);
// nunca el proveedor real ni los puertos reservados. Datos inventados. El servidor de prueba se detiene siempre al terminar.
// Un solo servidor y un solo navegador. Cinco proyectos con HLRA, URS y FRS guardados, todo por caminos reales de la pantalla (sin tocar la base para forzar hallazgos):
//   PA: recorrido completo de la pantalla y guardado directo.
//   PB: la persona elige la detección residual 1 (menor que D) en un riesgo sin control existente (residual_sin_control): hallazgo CON corrección; «Aplicar corrección» guarda.
//   PD: cinco riesgos de nivel medio: hallazgo SIN corrección (aplanamiento); solo «Guardar igual».
//   PE: la lectura del documento entero señala una exclusión: bloque «Consolidación», aviso en la fila, hallazgo con «Guardar igual».
//   PF: lo señalado se rehace (riesgo en lugar de la exclusión, control sumado) y lo de infraestructura queda pendiente para el IRA.
//   PC: el proyecto se cierra antes de guardar (409): se ve el motivo y no se ofrece «Guardar igual».
// El armador, el cálculo, los pisos y la autoverificación son los de producción; no hay ningún gancho en el código de producto.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PA = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', PB = 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', PC = 'cccccccc-3333-4333-8333-cccccccccccc', PD = 'dddddddd-4444-4444-8444-dddddddddddd', PE = 'eeeeeeee-5555-4555-8555-eeeeeeeeeeee', PF = 'ffffffff-6666-4666-8666-ffffffffffff';
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [PA, PB, PC, PD, PE, PF] }];
const proyectos = [[PA, 'Sistema de muestras A', 'LAB-031'], [PB, 'Sistema de muestras B', 'LAB-032'], [PC, 'Sistema de muestras C', 'LAB-033'], [PD, 'Sistema de muestras D', 'LAB-034'], [PE, 'Sistema de muestras E', 'LAB-035'], [PF, 'Sistema de muestras F', 'LAB-036']];
const CAPTURAS = process.env.SV_CAPTURA_DIR || '';
const IA = /asistencia de (la )?IA|asistido por IA|revisad[oa] por (una )?persona|generad[oa] (por|con) (IA|inteligencia)|redactad[oa] con IA/i;

// Peligros inventados (cada uno identifica su riesgo en pantalla).
const PEL1 = 'Una muestra se registra con un codigo repetido y se confunde con otra del mismo lote';
const PEL2 = 'Una muestra se da de baja sin motivo y nadie avisa al sistema de planta';
const PEL3 = 'Una alarma de temperatura de la camara no suena y el personal no detecta el desvio a tiempo';
const PEL4 = 'Un termometro patron pierde su calibracion y se registran lecturas erroneas en el laboratorio';
const MITIGACION = 'Revision de cada baja por el responsable del laboratorio antes de confirmarla';
const CONTROL_SIN_FUENTE = 'El procedimiento de calibracion mensual del termometro patron';
const PENDIENTE = 'Mitigación propuesta, pendiente de implementar y verificar';
const CRITERIO = 'criterio_de_aceptacion_incumplido', ALTO = 'riesgo_alto_sin_control_ni_mitigacion';
const MOTIVO = 'La conservacion del registro no tiene un modo de falla funcional propio';
const FUND = 'Afecta la confiabilidad del registro de la muestra en el laboratorio';
const riesgo = (urs, peligro, S, P, D, extra) => ({ urs, peligro, control: '', origenes: [], mitigacion: '', S, P, D, Pres: P, Dres: D, respaldo_residual: 'ninguno', fundamento: FUND, gap: '', fc: '', origen_peligro: [{ tipo: 'urs', ref: urs[0] }], contradiccion: false, ...(extra || {}) });
// La última respuesta de cada guion es la lectura del documento entero (consolidación).
const SIN_NADA = { duplicados: [], exclusiones_a_revisar: [], controles_omitidos: [], contradicciones: [], circulares: [] };
// Una salida por tanda del escenario: T01 (URS-001 y URS-002), T02 (URS-003), T03 (URS-NF-001, exclusión), T04 (URS-NF-002).
// La última de cada guion es la coherencia fila por fila: sin nada que corregir salvo en PF.
const coherencia = (n, cambios) => ({ filas: Array.from({ length: n }, (_, i) => ({ id: 'r' + String(i + 1).padStart(2, '0'), inicial_descuenta: 'ninguno', deteccion_inicial: 'evidente', requisitos_ajenos: [], fundamento: '', ...((cambios || {})[i] || {}) })) });
const FUND_NUEVO = 'Afecta el registro de la muestra y nada lo revela hasta que el dato se vuelve a usar';
const GUION = [
  { riesgos: [riesgo(['URS-001'], PEL1, 4, 3, 2),                                                                   // normal
    riesgo(['URS-002'], PEL2, 3, 2, 3, { mitigacion: MITIGACION, Dres: 2, respaldo_residual: 'mitigacion' })], exclusiones: [] },   // con mitigación escrita
  { riesgos: [riesgo(['URS-003'], PEL3, 2, 2, 2)], exclusiones: [] },                                                // alarmas de temperatura: piso 4, el modelo propone 2
  { riesgos: [], exclusiones: [{ urs: ['URS-NF-001'], motivo: MOTIVO }] },                                            // exclusión con motivo
  { riesgos: [riesgo(['URS-NF-002'], PEL4, 3, 2, 2, { control: CONTROL_SIN_FUENTE })], exclusiones: [] },           // control que ninguna fuente describe
  SIN_NADA, coherencia(4)];
// PD: cinco riesgos de nivel medio, sin exclusión ni mitigación: la matriz queda plana (hallazgo sin corrección propuesta).
const GUION_D = [
  { riesgos: [riesgo(['URS-001'], PEL1, 3, 2, 2), riesgo(['URS-002'], PEL2, 2, 3, 3)], exclusiones: [] },
  { riesgos: [riesgo(['URS-003'], 'Una cuenta queda sin bloquear tras varios intentos fallidos y permite el acceso indebido', 4, 2, 2)], exclusiones: [] },
  { riesgos: [riesgo(['URS-NF-001'], 'El registro de auditoria se purga antes del plazo y no se puede reconstruir el historial', 3, 3, 2)], exclusiones: [] },
  { riesgos: [riesgo(['URS-NF-002'], 'Una consulta tarda demasiado y el analista trabaja con datos desactualizados', 2, 2, 3)], exclusiones: [] },
  SIN_NADA, coherencia(5)];
// PE: el pedido dirigido y la lectura de coherencia fallan (dos avisos al guardar, cada uno con su salida).
const GUION_E = [...GUION.slice(0, -2), { ...SIN_NADA, exclusiones_a_revisar: [{ urs: 'URS-NF-001', motivo: 'funcion_central' }] }, { _error: 'limite' }, { _error: 'limite' }];
const PEL_INFRA = 'La caida del servicio en la nube del proveedor deja sin acceso a las consultas';
const CITA_FRS = 'registra cada muestra con su código único';
// En PF una detección inicial 2 se sostiene solo si el fundamento dice cómo se nota; la alarma queda sin decirlo (caso D: el código la sube a 3).
const conSustento = (t) => ({ ...t, riesgos: t.riesgos.map((r) => ({ ...r, fundamento: FUND + ' y la falla se nota al usarlo' })) });
const GUION_F = [conSustento(GUION[0]), GUION[1], GUION[2], conSustento({ riesgos: [...GUION[3].riesgos, riesgo(['URS-NF-002'], PEL_INFRA, 3, 2, 2)], exclusiones: [] }),
  { ...SIN_NADA, exclusiones_a_revisar: [{ urs: 'URS-NF-001', motivo: 'funcion_central' }],
    controles_omitidos: Array.from({ length: 12 }, (_, i) => ({ fila: 'r02', origen: 'c' + String(i + 1).padStart(2, '0'), cita: CITA_FRS })) },   // solo cuenta la fuente que la trae
  conSustento({ riesgos: [riesgo(['URS-NF-001'], 'Un registro de auditoria se purga antes del plazo y no se puede reconstruir el historial', 4, 2, 2)], exclusiones: [] }),
  { filas: [{ id: 'r01', efecto: 'detecta', misma_funcion: false, eludible: false, cita: CITA_FRS, impide_esta_falla: 'no_aplica', revela_esta_falla: 'si' }] }, coherencia(5, { 0: { inicial_descuenta: 'D', fundamento: FUND_NUEVO } })];
const CONF_D = { 'codigo repetido': { S: 3, P: 2, D: 2, Pres: 2, Dres: 2 }, 'sin motivo y nadie avisa': { S: 2, P: 3, D: 3, Pres: 3, Dres: 3 },
  'acceso indebido': { S: 4, P: 2, D: 2, Pres: 2, Dres: 2 }, 'historial': { S: 3, P: 3, D: 2, Pres: 3, Dres: 2 }, 'datos desactualizados': { S: 2, P: 2, D: 3, Pres: 2, Dres: 3 } };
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
  const vivo = path.join(tmp, 'guion.json'), fuente = path.join(tmp, 'fuente.json'), sembrador = path.join(tmp, 'sembrar.py');
  const fuenteD = path.join(tmp, 'fuente_d.json'), fuenteE = path.join(tmp, 'fuente_e.json'), fuenteF = path.join(tmp, 'fuente_f.json');
  fs.writeFileSync(fuenteF, JSON.stringify(GUION_F));
  fs.writeFileSync(fuenteE, JSON.stringify(GUION_E));
  fs.writeFileSync(fuente, JSON.stringify(GUION)); fs.writeFileSync(fuenteD, JSON.stringify(GUION_D)); fs.writeFileSync(sembrador, SEMBRADOR);
  const raiz = path.resolve(__dirname, '..', '..');
  const py = (script, ...args) => execFileSync(A.PY, ['-I', script, ...args], { stdio: 'pipe' });
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', AGENTES_GUION: vivo, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000',
      AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000', REDACTORES_HABILITADOS: 'RA', REDACTOR_URS_GUARDADOS_POR_MIN: '60', VERIFICADOR_HABILITADO: '0' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    for (const pid of [PA, PB, PC, PD, PE, PF]) py(sembrador, raiz, s.dbPath, pid, pid === PD ? fuenteD : pid === PE ? fuenteE : pid === PF ? fuenteF : fuente, path.join(tmp, 'g_' + pid + '.json'));
    const sql = (q, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(sys.argv[2], sys.argv[3:]); c.commit(); c.close()', s.dbPath, q, ...args], { stdio: 'pipe' });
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
    const rr = async (a) => Number(/Riesgo residual \(con los controles existentes\): (\d+)/.exec(await a.locator('[data-calculo="riesgo"]').innerText())[1]);
    const aTrabajo = async (pid, filas = 5) => {
      fs.copyFileSync(path.join(tmp, 'g_' + pid + '.json'), vivo);
      await p.goto('about:blank');
      await p.goto(s.base + '/#proyecto/' + pid + '/redactar?doc=RA', { waitUntil: 'domcontentloaded' });
      await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 });
      await p.click('button:has-text("Estimar costo")');
      await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
      await p.click('button:has-text("Confirmar máximo y redactar")');
      await p.waitForFunction((n) => document.querySelectorAll('article.sv-redactor-req').length === n, filas, { timeout: 90000 });
    };
    const aceptarTodo = async (conf, conExclusion) => {
      for (const clave of Object.keys(conf)) { const a = art(clave); await poner(a, conf[clave]); await a.locator('button:has-text("Aceptar")').click(); await aceptado(a); }
      if (conExclusion) { const ex = art('conservacion del registro'); await ex.locator('button:has-text("Aceptar")').click(); await aceptado(ex); }
      await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar RA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    };
    const pedirGuardado = async () => { await p.click('button:has-text("Guardar RA")'); await p.click('dialog button:has-text("Guardar RA")'); };
    const dlg = () => p.locator('dialog[open]');
    const li = (cod) => dlg().locator('li[data-hallazgo="' + cod + '"]');
    const conAvisos = () => dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    const codigos = async () => (await dlg().locator('li[data-hallazgo]').evaluateAll((l) => l.map((x) => x.dataset.hallazgo))).filter((c, i, t) => t.indexOf(c) === i).join();
    const guardarIgual = async () => {
      await dlg().locator('input[type="checkbox"]').check();
      await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
      await p.locator('h2:text("RA guardado")').waitFor({ timeout: 30000 });
    };
    const docRa = (pid) => p.evaluate(async (id) => { const r = await fetch('/api/projects/' + id + '/documents/RA'); return { st: r.status, t: await r.text() }; }, pid);
    const idsDe = (t) => [...new Set(t.match(/\bRA-\d{3}\b/g) || [])].sort().join(',');

    // ── PA. La pantalla: selectores, piso, mitigación, cálculo y exclusión ─────────────────────────────────────
    await aTrabajo(PA);
    ok((await p.locator('.sv-redactar-doc--activo .sv-redactar-doc__nombre').innerText()) === 'RA', 'el selector abre con el RA elegido');
    ok((await p.locator('article.sv-redactor-req').count()) === 5, 'la propuesta trae cuatro riesgos y una exclusión');
    const sinRiesgo = p.locator('.sv-redactor-cobertura');
    ok(/Lo que quedó sin riesgo/.test(await sinRiesgo.innerText()) && await sinRiesgo.locator('summary:has-text("Funciones críticas del HLRA sin riesgo")').count() === 1
      && await sinRiesgo.locator('summary:has-text("Brechas y puntos abiertos sin riesgo")').count() === 1, 'la revisión muestra el bloque «Lo que quedó sin riesgo»');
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
    ok(!/Control existente:/.test(t4) && t4.includes(CONTROL_SIN_FUENTE) && t4.includes(PENDIENTE + ': ' + CONTROL_SIN_FUENTE),
      '3. el control que ninguna fuente describe no se muestra como control existente sino como mitigación pendiente: ' + t4.replace(/\s+/g, ' ').slice(0, 300));
    await poner(a2, { S: 3, P: 2, D: 3, Pres: 2, Dres: 2 });
    await a2.locator('button:has-text("Aceptar")').click();
    await a2.locator('[role="alert"]').waitFor({ timeout: 10000 });
    ok(/Elegí «Mitigación propuesta»/.test(await a2.locator('[role="alert"]').innerText()) && await a2.locator('.sv-pildora:has-text("Aceptado")').count() === 0, '3. con la mitigación sin decidir no se acepta el riesgo');
    // 4. cálculo del servidor y efecto de aceptar o rechazar la mitigación sobre el RR
    await poner(a2, { mitigacion: 'rechazada' });
    await a2.locator('button:has-text("Aceptar")').click(); await aceptado(a2);
    const txt2 = await a2.locator('[data-calculo="riesgo"]').innerText();
    ok(/Riesgo inicial \(sin controles\): 18 \((Bajo|Medio|Alto)\)/.test(txt2) && /Riesgo residual \(con los controles existentes\): \d+ \((Bajo|Medio|Alto)\)/.test(txt2) && /Calculado por el sistema/.test(txt2), '4. se ven el RI (3×2×3 = 18) y el RR con su nivel, calculados por el servidor: ' + txt2);
    const rrRechazada = await rr(a2);
    await a2.locator('button:has-text("Volver a pendiente")').click();
    await a2.locator('button:has-text("Aceptar")').waitFor({ timeout: 15000 });
    await poner(a2, { mitigacion: 'aceptada' });
    await a2.locator('button:has-text("Aceptar")').click(); await aceptado(a2);
    const rrAceptada = await rr(a2);
    ok((await a2.innerText()).includes('Mitigación propuesta: ' + MITIGACION), '4. la mitigación aceptada que baja el residual conserva su rótulo: ' + (await a2.innerText()).replace(/\s+/g, ' ').slice(0, 260));
    ok(rrAceptada < rrRechazada, '4. aceptar la mitigación baja el RR mostrado (rechazada ' + rrRechazada + ', aceptada ' + rrAceptada + ')');
    await poner(a1, CONF['codigo repetido']);
    await a1.locator('button:has-text("Aceptar")').click(); await aceptado(a1);
    ok(/Riesgo inicial \(sin controles\): 24 /.test(await a1.locator('[data-calculo="riesgo"]').innerText()), '4. el RI del riesgo normal es S×P×D = 24');
    if (CAPTURAS) { fs.mkdirSync(CAPTURAS, { recursive: true }); await a3.scrollIntoViewIfNeeded(); await p.screenshot({ path: path.join(CAPTURAS, 'pantalla-redactar-ra-revision.png'), fullPage: true }); }
    await poner(a3, CONF['alarma de temperatura']);
    await a3.locator('button:has-text("Aceptar")').click(); await aceptado(a3);
    await poner(a4, CONF['termometro patron']);
    await a4.locator('button:has-text("Aceptar")').click(); await aceptado(a4);
    await p.waitForFunction(() => { const b = [...document.querySelectorAll('button')].find((x) => /^Guardar RA$/.test(x.textContent)); return b && !b.disabled; }, null, { timeout: 15000 });
    ok(await p.locator('button:has-text("Guardar RA")').isEnabled(), 'con todo decidido, «Guardar RA» se habilita');

    // sin inconsistencias de armado, quedan los dos avisos del criterio del documento: se listan y «Guardar igual» lo registra
    await pedirGuardado();
    await conAvisos();
    const tCrit = (await li(CRITERIO).allInnerTexts()).join(' '), tAlto = (await li(ALTO).allInnerTexts()).join(' ');
    ok((await codigos()) === [CRITERIO, ALTO].join(), '6. guardar avisa solo el criterio de aceptación y el riesgo alto sin control: ' + (await codigos()));
    ok(['RA-001', 'RA-003', 'RA-004'].every((i) => tCrit.includes(i)) && !tCrit.includes('RA-002') && tAlto.includes('RA-001') && !/RA-00[234]/.test(tAlto),
      '6. cada aviso nombra sus riesgos: ' + (tCrit + ' | ' + tAlto).replace(/\s+/g, ' '));
    ok(await dlg().locator('button[data-corregir]').count() === 0 && (await docRa(PA)).st === 404, '6. sin corrección automática y todavía no se guardó nada');
    await guardarIgual();
    const dA = await docRa(PA);
    ok(dA.t.includes('autoverificacion_aceptada') && dA.t.includes(CRITERIO) && dA.t.includes(ALTO), '6. la decisión queda registrada en el documento');
    ok(dA.st === 200 && idsDe(dA.t) === 'RA-001,RA-002,RA-003,RA-004', '7. el RA queda guardado con ids RA-001…RA-004 continuos: ' + idsDe(dA.t));
    ok(!IA.test(await p.locator('body').innerText()) && !IA.test(dA.t), '9. ni la pantalla ni el documento dicen «asistencia de IA» ni «revisado por una persona»');
    const dirA = await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, h: location.hash + location.search }));
    ok(dirA.l === 0 && dirA.s === 0 && dirA.h === '#proyecto/' + PA + '/redactar?doc=RA', '9. sin almacenamiento del navegador y solo el tipo de documento en la dirección');

    // ── PB. Hallazgo CON corrección: detección residual 1 sin control existente (residual_sin_control, corrección D = 2) ──────────────
    await aTrabajo(PB);
    await aceptarTodo({ ...CONF, 'codigo repetido': { S: 4, P: 3, D: 2, Pres: 3, Dres: 1 } }, true);
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 }).catch(async (e) => { console.log('DIAGNOSTICO: ' + (await p.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 900)); throw e; });
    ok(await li('residual_sin_control').count() === 1 && !/residual_sin_control/.test(await dlg().innerText()), '6. el diálogo lista el residual sin control en una frase legible: ' + (await dlg().locator('li').first().innerText()).replace(/\s+/g, ' ').slice(0, 160));
    ok(await li('residual_sin_control').locator('button[data-corregir]').count() === 1 && await dlg().locator('button:has-text("Guardar igual")').count() === 1 && await dlg().locator('button:has-text("Volver a revisar")').count() === 1,
      '6. el hallazgo con corrección ofrece «Aplicar corrección», «Guardar igual» y «Volver a revisar»');
    ok(await dlg().locator('button[type="submit"]:has-text("Guardar igual")').isDisabled(), '6. «Guardar igual» queda deshabilitado hasta marcar la casilla');
    ok((await docRa(PB)).st === 404, '6. no se escribió ningún RA todavía');
    await dlg().locator('button[data-corregir]').click();
    // aplicada la corrección, el diálogo vuelve con lo que queda para decidir
    await li('residual_sin_control').waitFor({ state: 'detached', timeout: 30000 });
    await conAvisos();
    ok((await codigos()) === [CRITERIO, ALTO].join() && (await docRa(PB)).st === 404, '7. tras «Aplicar corrección» quedan solo los avisos del criterio y no se guardó todavía: ' + (await codigos()));
    await guardarIgual();
    const dB = await docRa(PB);
    ok(dB.st === 200 && idsDe(dB.t) === 'RA-001,RA-002,RA-003,RA-004', '7. el RA corregido se guarda con ids RA-001…RA-004: ' + idsDe(dB.t));
    ok(dB.t.includes(CRITERIO) && !dB.t.includes('residual_sin_control') && !IA.test(await p.locator('body').innerText()) && !IA.test(dB.t), '6. lo corregido no queda como inconsistencia aceptada ni hay leyenda de IA');

    // ── PD. Hallazgo SIN corrección: matriz plana (aplanamiento); queda solo «Guardar igual» ──────────────────────────────────
    await p.goto('about:blank');
    fs.copyFileSync(path.join(tmp, 'g_' + PD + '.json'), vivo);
    await p.goto(s.base + '/#proyecto/' + PD + '/redactar?doc=RA', { waitUntil: 'domcontentloaded' });
    await p.locator('button:has-text("Estimar costo")').waitFor({ timeout: 30000 });
    await p.click('button:has-text("Estimar costo")');
    await p.locator('button:has-text("Confirmar máximo y redactar")').waitFor({ timeout: 20000 });
    await p.click('button:has-text("Confirmar máximo y redactar")');
    await p.waitForFunction(() => document.querySelectorAll('article.sv-redactor-req').length === 5, null, { timeout: 90000 });
    await aceptarTodo(CONF_D, false);
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok((await codigos()) === ['aplanamiento', CRITERIO].join() && await dlg().locator('button[data-corregir]').count() === 0 && await dlg().locator('button:has-text("Aplicar corrección")').count() === 0,
      '6. un hallazgo sin corrección no ofrece «Aplicar corrección»');
    ok(await dlg().locator('button:has-text("Guardar igual")').count() === 1 && (await docRa(PD)).st === 404, '6. ofrece solo «Guardar igual» (y «Volver a revisar») y no se guardó nada');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("RA guardado")').waitFor({ timeout: 30000 });
    const dD = await docRa(PD);
    ok(dD.st === 200 && idsDe(dD.t) === 'RA-001,RA-002,RA-003,RA-004,RA-005' && /autoverificacion_aceptada/.test(dD.t), '6/7. «Guardar igual» guarda con ids RA-001…RA-005 y deja registrado el hallazgo aceptado: ' + idsDe(dD.t));
    ok(!IA.test(await p.locator('body').innerText()) && !IA.test(dD.t), '9. el RA guardado igual tampoco dice «asistencia de IA» ni «revisado por una persona»');

    // ── PE. Consolidación: el bloque, el aviso en la fila y el hallazgo con su salida ──────────────────────────────────
    await aTrabajo(PE);
    const bloque = p.locator('[data-panel="consolidacion"]');
    ok(/Consolidación/.test(await bloque.innerText()) && /Se leyó el documento entero/.test(await bloque.innerText())
      && await bloque.locator('summary:has-text("Exclusiones señaladas (1)")').count() === 1, '10. la revisión muestra el bloque «Consolidación» con la exclusión señalada');
    ok(/Esta exclusión quedó señalada/.test(await art('conservacion del registro').locator('[data-consolidacion="fila"]').innerText()), '10. la fila de la exclusión queda señalada');
    await aceptarTodo(CONF, true);
    await pedirGuardado();
    await dlg().locator('h2:has-text("El sistema encontró una inconsistencia")').waitFor({ timeout: 30000 });
    ok(await li('exclusion_indebida').count() === 1 && (await docRa(PE)).st === 404, '10. guardar avisa la exclusión señalada y no guarda todavía');
    ok(await li('coherencia_no_realizada').count() === 1, '12. si la lectura de coherencia falla, guardar también lo avisa');
    ok(await li(CRITERIO).count() === 3 && await li(ALTO).count() === 1, '10. junto a eso se listan el criterio de aceptación y el riesgo alto sin control');
    await dlg().locator('input[type="checkbox"]').check();
    await dlg().locator('button[type="submit"]:has-text("Guardar igual")').click();
    await p.locator('h2:text("RA guardado")').waitFor({ timeout: 30000 });
    ok((await docRa(PE)).st === 200, '10. «Guardar igual» guarda el RA');

    // ── PF. Lo señalado se rehace y la infraestructura queda para el IRA ─────────────────────────────────────────
    await aTrabajo(PF, 6);      // cuatro riesgos, el redactado en lugar de la exclusión y la exclusión descartada
    const bloqueF = p.locator('[data-panel="consolidacion"]');
    for (const d of await bloqueF.locator('summary').all()) await d.click();
    const tBloque = await bloqueF.innerText();
    ok(/URS-NF-001: .*se redactó un riesgo/.test(tBloque) && /Controles leídos \(1\)/.test(tBloque) && /se sumó el control/.test(tBloque), '11. el bloque dice qué se rehízo: ' + tBloque.replace(/\s+/g, ' ').slice(0, 300));
    ok(/se redactó porque la lectura del documento entero/.test(await art('purga antes del plazo').locator('[data-consolidacion="fila"]').innerText()), '11. el riesgo nuevo dice por qué se redactó');
    ok(/El control se sumó después/.test(await art('sin motivo y nadie avisa').locator('[data-consolidacion="fila"]').innerText()), '11. la fila con el control sumado lo dice');
    const cobF = p.locator('.sv-redactor-cobertura');
    for (const d of await cobF.locator('summary').all()) await d.click();
    ok(/Pendiente para el IRA \(1\)/.test(await cobF.innerText()) && (await cobF.innerText()).includes(PEL_INFRA) && await art(PEL_INFRA).count() === 0, '11. lo de infraestructura no es una fila: queda pendiente para el IRA');

    ok(/1 fundamento\(s\) reescrito\(s\)/.test(await bloqueF.innerText()) && /2 valor\(es\) inicial\(es\) corregido\(s\)/.test(await bloqueF.innerText()), '12. el bloque dice cuánto corrigió la lectura de coherencia');
    const conCoh = p.locator('[data-coherencia="fila"]');
    const porLectura = await art('purga antes del plazo').locator('[data-coherencia="fila"]').innerText();
    ok(await conCoh.count() === 2 && /pasó de 2 a 3: el valor propuesto descontaba un control/.test(porLectura) && /El fundamento se reescribió/.test(porLectura), '12. la fila corregida explica qué cambió');
    const porCodigo = await art('alarma de temperatura').locator('[data-coherencia="fila"]').innerText();
    ok(/pasó de 2 a 3: no hay sustento de que la falla se note por sí sola/.test(porCodigo) && !/descontaba/.test(porCodigo), '12. la detección 2 sin sustento pasa a 3 y la fila dice por qué');

    // ── PC. Proyecto cerrado: se ve el motivo y no se ofrece «Guardar igual» ────────────────────────────────────────────
    await aTrabajo(PC);
    await aceptarTodo(CONF, true);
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
