// Prueba e2e de «Redactar documentos» para el IRA, que se arma por código desde la ficha: login real, base aislada, agentes APAGADOS y sin
// ningún proveedor. Datos inventados. El servidor de prueba se detiene siempre al terminar.
//   PA: conteos, armar (un solo pedido aunque se insista), guardado, reemplazo de un borrador con confirmación.
//   PB: faltan datos: lista en español, enlace a la ficha y sin botón de armar.
//   PC: un texto de la ficha dispara hallazgos: «Guardar igual» con motivo obligatorio.
//   PD: el proyecto se cierra antes de armar: motivo a la vista, sin reintento ni «Guardar igual».
//   PE: la ficha cambia antes de armar: aviso y recarga del estado.
//   PF: hallazgos que no admiten «Guardar igual» (respuesta simulada en el navegador: no hay forma de provocarlos con el producto).
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PA = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', PB = 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', PC = 'cccccccc-3333-4333-8333-cccccccccccc',
  PD = 'dddddddd-4444-4444-8444-dddddddddddd', PE = 'eeeeeeee-5555-4555-8555-eeeeeeeeeeee', PF = 'ffffffff-6666-4666-8666-ffffffffffff';
const TODOS = [PA, PB, PC, PD, PE, PF];
const usuarios = [{ u: 'adm', d: 'Administrador', role: 'admin', projects: TODOS }];
const proyectos = TODOS.map((p, i) => [p, 'Sistema de muestras ' + 'ABCDEF'[i], 'LAB-04' + (i + 1)]);
const MOTIVO = 'Es el nombre real del modulo de ejemplo';
const IA = /asistencia de (la )?IA|asistido por IA|revisad[oa] por (una )?persona|generad[oa] (por|con) (IA|inteligencia)|\bagente|consentimiento|Estimar costo/i;

// Siembra de la ficha por el mismo almacén del producto (Python aislado, en la carpeta temporal).
// argumentos: raiz, base, proyecto, modo (completa | falta | texto | cambiada)
const SEMBRADOR = [
  'import sqlite3, sys',
  'raiz, db, pid, modo = sys.argv[1:5]',
  'sys.path.insert(0, raiz)',
  'from ficha import almacen, esquema',
  'def comp(codigo, tipo, nombre, datos="no", redundancia="no", deteccion="no_se_nota"):',
  '    cat = {"SW": "software", "INF": "infraestructura", "SEC": "seguridad"}[codigo.split("-")[1]]',
  '    return {"codigo": codigo, "categoria": cat, "tipo": tipo, "nombre": nombre, "version": "", "ubicacion": "", "a_cargo": "cliente",',
  '            "guarda_datos_gxp": datos, "detiene_proceso": "no", "redundancia": redundancia, "deteccion_falla": deteccion}',
  'nombre = "Modulo None ISO 9001" if modo == "texto" else "Aplicacion renombrada" if modo == "cambiada" else "Aplicacion de ejemplo"',
  'comps = [comp("COMP-SW-01", "aplicacion", nombre, datos="si"),',
  '         comp("COMP-INF-01", "base_de_datos", "Base de ejemplo", datos="si", redundancia="si", deteccion="aviso_automatico"),',
  '         comp("COMP-SEC-01", "cortafuegos", "Cortafuegos de ejemplo")]',
  'if modo == "falta": comps[0]["redundancia"] = "no_se"',
  'f = esquema.ficha_vacia()',
  'for area, clave, valor in (("respaldo", "restauracion_probada", "si"), ("identificacion", "codigo_sistema", "EJ-001")):',
  '    f["areas"][area][clave] = {"valor": valor, "origen": esquema.origen("declarado")}',
  'f["listas"]["componentes"] = [{"id": "r%d" % k, "datos": d, "origen": esquema.origen("declarado")} for k, d in enumerate(comps)]',
  'con = sqlite3.connect(db, timeout=30)',
  'con.row_factory = sqlite3.Row',
  'con.execute("UPDATE projects SET gamp_category = ?, gamp_origen = ? WHERE id = ?", ("4", "manual", pid))',
  'actual = almacen.leer_actual(con, pid)',
  'almacen.guardar(con, pid, actual["rev"] if actual else 0, f, motivo=None, autor="adm", campos_cambiados=[])',
  'con.commit(); con.close()'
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
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_ira_'));
  const sembrador = path.join(tmp, 'sembrar.py');
  fs.writeFileSync(sembrador, SEMBRADOR);
  const raiz = path.resolve(__dirname, '..', '..');
  try {
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '0', ANTHROPIC_API_KEY: '', REDACTORES_HABILITADOS: 'IRA', REDACTOR_URS_GUARDADOS_POR_MIN: '60' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: proyectos, users: usuarios, docs: [], exec: [] });
    const ficha = (pid, modo) => execFileSync(A.PY, ['-I', sembrador, raiz, s.dbPath, pid, modo], { stdio: 'pipe' });
    for (const pid of TODOS) ficha(pid, pid === PB ? 'falta' : pid === PC ? 'texto' : 'completa');
    const sql = (q, ...args) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(sys.argv[2], sys.argv[3:]); c.commit(); c.close()', s.dbPath, q, ...args], { stdio: 'pipe' });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    await c.addInitScript(() => { window.__csp = []; document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); });
    const p = await c.newPage();
    const errores = [], pedidos = [];
    p.on('pageerror', (e) => errores.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push(m.text()); });
    p.on('request', (r) => { if (r.url().includes('/redactor/')) pedidos.push(r.method() + ' ' + new URL(r.url()).pathname); });

    const abrir = async (pid) => {
      await p.goto('about:blank');
      await p.goto(s.base + '/#proyecto/' + pid + '/redactar?doc=IRA', { waitUntil: 'domcontentloaded' });
      await p.locator('[data-panel]').first().waitFor({ timeout: 30000 });
    };
    const armar = () => p.locator('button[data-foco="armar"]');
    const guardado = () => p.locator('[data-panel="guardado"]');
    const aviso = () => p.locator('.sv-aviso[role="alert"]').first();
    const docIra = (pid) => p.evaluate(async (id) => { const r = await fetch('/api/projects/' + id + '/documents/IRA'); return { st: r.status, t: await r.text() }; }, pid);
    const envios = () => pedidos.filter((x) => x.startsWith('POST ') && x.endsWith('/redactor/IRA/armar')).length;

    // ── PA. Conteos, armado y reemplazo ────────────────────────────────────────────────────────────────────
    await abrir(PA);
    ok((await p.locator('.sv-redactar-doc--activo .sv-redactar-doc__nombre').innerText()) === 'IRA', 'el selector abre con el IRA elegido');
    const conteos = (await p.locator('[data-lista="conteos"]').innerText()).replace(/\s+/g, ' ');
    ok(/Componentes 3 Software 1 Infraestructura 1 Seguridad 1/.test(conteos), 'se ven los conteos por categoría: ' + conteos);
    ok(!IA.test(await p.locator('main').innerText()), 'la pantalla no nombra agentes, consentimiento ni costo');
    let soltar; const traba = new Promise((r) => { soltar = r; });
    await p.route('**/redactor/IRA/armar', async (ruta) => { await traba; await ruta.continue(); });
    await armar().click();
    ok(await armar().isDisabled(), 'con el pedido en curso el botón queda deshabilitado');
    await armar().click({ force: true });
    soltar();
    await guardado().waitFor({ timeout: 30000 });
    await p.unroute('**/redactor/IRA/armar');
    ok(envios() === 1, 'un solo pedido de armado aunque se insista: ' + envios());
    const d1 = await docIra(PA);
    ok(d1.st === 200 && d1.t.includes('COMP-SW-01'), 'el IRA queda guardado');
    ok(/Abrir en Documentos/.test(await guardado().innerText()) && /3 componente/.test(await guardado().innerText()), 'aviso de éxito con acceso al documento');
    ok(!pedidos.some((x) => /IRA\/(estimar|trabajos|precondiciones)/.test(x)), 'el IRA no pide estimación, trabajos ni precondiciones: ' + pedidos.join(' | '));

    await abrir(PA);
    await armar().click();
    await p.locator('dialog[open] button:has-text("Cancelar")').click();
    ok(envios() === 1, 'cancelar la confirmación no manda nada');
    await armar().click();
    await p.locator('dialog[open] button[type="submit"]:has-text("Reemplazar el IRA")').click();
    await guardado().waitFor({ timeout: 30000 });
    ok(envios() === 2, 'al confirmar se manda una vez');
    ok(!/falta_confirmar|inconsistencia/.test(await p.locator('main').innerText()), 'reemplazo sin error');

    // ── PB. Faltan datos ───────────────────────────────────────────────────────────────────────────────────
    await abrir(PB);
    const falta = await p.locator('[data-lista="faltantes"]').innerText();
    ok(/COMP-SW-01: figura «No sé» en si tiene redundancia/.test(falta) && !/redundancia\b.*_|no_se/.test(falta), 'la lista de faltantes es una frase en español: ' + falta);
    ok((await armar().count()) === 0, 'sin botón de armar');
    ok((await p.locator('[data-panel="faltan"] a[data-ir="ficha"]').getAttribute('href')) === '#proyecto/' + PB + '/ficha', 'enlace a la ficha del sistema');

    // ── PC. Hallazgos con «Guardar igual» ──────────────────────────────────────────────────────────────────
    await abrir(PC);
    await armar().click();
    const h = p.locator('[data-panel="hallazgos"]');
    await h.waitFor({ timeout: 30000 });
    ok((await h.locator('li[data-hallazgo]').count()) >= 2 && /COMP-SW-01/.test(await h.innerText()), 'cada hallazgo con su componente');
    ok((await h.locator('a[data-ir="ficha"]').count()) === 1 && (await h.locator('button[data-foco="volver"]').count()) === 1, 'salidas: ficha y volver');
    const igual = h.locator('button[data-foco="guardar-igual"]');
    ok(await igual.isDisabled(), '«Guardar igual» deshabilitado sin motivo');
    await h.locator('textarea').fill('   ');
    ok(await igual.isDisabled(), 'espacios solos no son un motivo');
    ok((await h.locator('textarea').getAttribute('maxlength')) === '300', 'motivo hasta 300 caracteres');
    await h.locator('textarea').fill(MOTIVO);
    await igual.click();
    await guardado().waitFor({ timeout: 30000 });
    ok((await docIra(PC)).t.includes(MOTIVO), 'el motivo queda dentro del documento');
    const rastro = await p.evaluate(() => location.href + JSON.stringify(localStorage) + JSON.stringify(sessionStorage));
    ok(!rastro.includes(MOTIVO) && !pedidos.join(' ').includes('Es%20el'), 'el motivo no queda en la URL ni en el almacenamiento');

    // ── PD. Proyecto cerrado ───────────────────────────────────────────────────────────────────────────────
    await abrir(PD);
    await armar().waitFor({ timeout: 30000 });
    sql('UPDATE projects SET status = ? WHERE id = ?', 'closed', PD);
    await armar().click();
    await p.locator('[data-panel="cerrado"]').waitFor({ timeout: 30000 });
    ok(/cerrado/i.test(await p.locator('[data-panel="cerrado"]').innerText()), 'se ve el motivo');
    ok((await armar().count()) === 0 && (await p.locator('button:has-text("Guardar igual")').count()) === 0, 'sin reintento ni «Guardar igual»');

    // ── PE. La ficha cambió ────────────────────────────────────────────────────────────────────────────────
    await abrir(PE);
    await armar().waitFor({ timeout: 30000 });
    ficha(PE, 'cambiada');
    await armar().click();
    await aviso().waitFor({ timeout: 30000 });
    ok(/cambiaron desde que los viste/.test(await aviso().innerText()), 'avisa que las fuentes cambiaron');
    await armar().click();
    await guardado().waitFor({ timeout: 30000 });
    ok((await docIra(PE)).t.includes('Aplicacion renombrada'), 'con el estado recargado guarda lo nuevo');

    // ── PF. Sin «Guardar igual» (respuesta simulada) ───────────────────────────────────────────────────────
    await abrir(PF);
    await p.route('**/redactor/IRA/armar', (ruta) => ruta.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'autoverificacion',
      error: 'Texto fijo del servidor.', salteable: false, hallazgos: [{ codigo: 'ira_puntaje_distinto', donde: 'COMP-SW-01', componentes: ['COMP-SW-01'] }] }) }));
    await armar().click();
    await h.waitFor({ timeout: 30000 });
    ok(/Texto fijo del servidor/.test(await h.innerText()) && /corregí el dato en la ficha/.test(await h.innerText()), 'texto del servidor e indicación de corregir');
    ok((await h.locator('button[data-foco="guardar-igual"]').count()) === 0 && (await h.locator('textarea').count()) === 0, 'sin «Guardar igual» ni motivo');
    await h.locator('button[data-foco="volver"]').click();
    await armar().waitFor({ timeout: 30000 });
    ok(true, '«Volver» sale del aviso');

    ok((await p.evaluate(() => window.__csp.length)) === 0, 'sin violaciones de CSP');
    ok(errores.length === 0, 'sin errores de página: ' + errores.join(' | '));
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})().catch((e) => { console.error(e); process.exit(1); });
