// Prueba e2e de "Eliminar" en Proyectos (login real, base aislada, puerto libre). Datos inventados.
// El permiso lo decide el servidor (borrar_proyecto, solo superadministrador); la interfaz solo oculta el boton.
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');
const { execFileSync } = require('child_process');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;

const PX = '11111111-1111-4111-8111-111111111111';
const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid, name, code in spec['projects']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, name, code, 'Cliente de prueba', 'in_progress', now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    for pid in u.get('projects', []):
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'write', now))
c.commit(); c.close()
`;
// Manuales del lector sembrados directo en la base (el superadministrador no puede darlos de alta por la API).
const SEMILLA_MANUALES = `
import sqlite3, sys, json, time, uuid
db, pid, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
c = sqlite3.connect(db, timeout=10)
now = time.time()
for i in range(n):
    c.execute("INSERT INTO lector_documentos (id,project_id,codigo,codigo_clave,titulo,version,nombre_archivo,paginas,tamano_bytes,huella_archivo,autorizado_por,autorizado_en,autorizacion_texto,autorizacion_version,creado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uuid.uuid4().hex, pid, 'MAN-%03d' % i, 'man-%03d' % i, 'Manual de prueba', None, 'manual.pdf', 5, 1000, 'a' * 64, 'adm', now, 'texto', 'v1', now))
c.commit(); c.close()
`;
const SPEC = {
  pass: A.PASS,
  projects: [[PX, 'Planilla de estabilidad', 'PLA-001']],
  users: [
    { u: 'sup', d: 'Superusuario de prueba', role: 'admin', sa: true },
    { u: 'adm', d: 'Administrador uno', role: 'admin', projects: [PX] },
    { u: 'ana', d: 'Analista uno', role: 'analyst', projects: [PX] }
  ]
};
const SESION = { db: null };
const cookieDe = (usuario) => execFileSync(A.PY, ['-c',
  'import sys; sys.path.insert(0, sys.argv[1]); import _permisos_helper as h; print(h.cookie_para(sys.argv[2], sys.argv[3], sys.argv[4])["smart_token"])',
  path.join(A.SRV, 'tests'), SESION.db, 'test-secret-' + 'x'.repeat(40), usuario], { encoding: 'utf8' }).trim();

(async () => {
  const s = await A.arrancar({ auth: true });
  SESION.db = s.dbPath;
  let browser;
  try {
    ok(true, 'servidor aislado con autenticacion real arriba en ' + s.port);
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify(SPEC)]);
    const malos = A.archivosLimpios(['ui/screens/proyectos.js']);
    ok(malos.length === 0, 'proyectos.js sin innerHTML, style=, handlers inline, alert/confirm/prompt ni colores literales' + (malos.length ? ': ' + malos.join(' | ') : ''));

    browser = await A.chromium.launch();
    let nativos = 0;
    const abrir = async (usuario) => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookieDe(usuario), url: s.base }]);
      const p = await ctx.newPage();
      p.errores = []; p.pedidos = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      p.on('dialog', d => { nativos++; d.dismiss().catch(() => {}); });
      p.on('request', r => p.pedidos.push(r.method() + ' ' + new URL(r.url()).pathname));
      await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
      await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });
      await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
      return p;
    };
    const crear = (p, name) => p.evaluate(async (n) => { const r = await fetch('/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: n, cliente: 'Cliente de prueba' }) }); return (await r.json()).id; }, name);
    const recargar = async (p) => { await p.reload({ waitUntil: 'domcontentloaded' }); await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 }); };
    const fila = (p, texto) => p.locator('table.sv-tabla tbody tr').filter({ hasText: texto });
    const lista = (p) => p.evaluate(async () => (await (await fetch('/api/projects')).json()).projects.map(x => x.id));
    const borrar = (p, id) => p.evaluate(async (i) => (await fetch('/api/projects/' + i, { method: 'DELETE' })).status, id);

    // ===================== superadministrador =====================
    const sup = await abrir('sup');
    const N1 = 'Proyecto a borrar de prueba', N2 = 'Proyecto que se queda';
    const id1 = await crear(sup, N1), id2 = await crear(sup, N2);
    ok(!!id1 && !!id2, '(SA) se crearon dos proyectos de prueba');
    await recargar(sup);
    const cab = (await sup.locator('table.sv-tabla thead th').allInnerTexts()).map(t => t.trim());
    ok(cab[cab.length - 1].toLowerCase() === 'acciones', '(SA) la tabla tiene la columna Acciones al final: ' + cab.join('|'));
    ok(await sup.locator('button[data-eliminar]').count() === 3, '(SA) hay un boton Eliminar por proyecto');
    const hashAntes = await sup.evaluate(() => location.hash);
    await fila(sup, N1).getByRole('button', { name: 'Eliminar' }).click();
    await sup.waitForSelector('dialog[open]', { timeout: 5000 });
    ok(await sup.evaluate(() => location.hash) === hashAntes, '(SA) el clic en Eliminar no navega al proyecto');
    ok(await sup.evaluate(() => document.activeElement && document.activeElement.tagName === 'INPUT' && !!document.activeElement.closest('dialog[open]')), '(SA) el foco queda en el campo del dialogo');
    ok(/Se borra el proyecto "Proyecto a borrar de prueba"/.test(await sup.locator('dialog[open]').innerText()), '(SA) el dialogo nombra el proyecto');
    const confirmar = sup.locator('dialog[open]').getByRole('button', { name: 'Eliminar definitivamente' });
    const campo = sup.locator('dialog[open] input');
    ok(await confirmar.isDisabled(), '(SA) confirmar deshabilitado con el campo vacio');
    await campo.fill('Proyecto a borrar');
    ok(await confirmar.isDisabled(), '(SA) confirmar deshabilitado con el nombre mal escrito');
    await campo.fill('proyecto a borrar de prueba');
    ok(await confirmar.isDisabled(), '(SA) la comparacion distingue mayusculas');
    ok(!sup.pedidos.includes('DELETE /api/projects/' + id1), '(SA) no se envio ningun DELETE todavia');
    // Escape cancela y devuelve el foco a un control vivo
    await sup.keyboard.press('Escape');
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 3000 });
    ok((await lista(sup)).includes(id1), '(SA) cancelar no borra nada');
    await fila(sup, N1).getByRole('button', { name: 'Eliminar' }).click();
    await sup.waitForSelector('dialog[open]', { timeout: 5000 });
    await sup.locator('dialog[open] input').fill(N1);
    ok(await sup.locator('dialog[open]').getByRole('button', { name: 'Eliminar definitivamente' }).isEnabled(), '(SA) con el nombre exacto se habilita');
    await sup.locator('dialog[open]').getByRole('button', { name: 'Eliminar definitivamente' }).click();
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 15000 });
    await sup.waitForFunction((n) => !document.querySelector('table.sv-tabla').innerText.includes(n), N1, { timeout: 15000 });
    ok(sup.pedidos.includes('DELETE /api/projects/' + id1), '(SA) se envio el DELETE');
    ok(await fila(sup, N2).count() === 1, '(SA) la tabla se recargo y el otro proyecto sigue');
    const ids = await lista(sup);
    ok(!ids.includes(id1) && ids.includes(id2), '(SA) el servidor ya no devuelve el proyecto borrado y si el otro');
    ok(await sup.evaluate(() => document.activeElement && document.activeElement.tagName === 'H1'), '(SA) tras borrar el foco queda en el titulo');
    const aud = await sup.evaluate(async () => (await (await fetch('/admin/audit-events?accion=project_delete')).json()));
    ok(aud.ok && aud.eventos.some(e => e.action === 'project_delete' && /Proyecto a borrar de prueba/.test(e.detail || '')), '(SA) queda un evento project_delete en la auditoria');

    // El cuadro avisa cuantos manuales del lector se borran (nada si no hay; singular con uno)
    const sembrar = (id, n) => execFileSync(A.PY, ['-c', SEMILLA_MANUALES, s.dbPath, id, String(n)]);
    const dlgDe = async (nombreProyecto) => {
      await recargar(sup);
      await fila(sup, nombreProyecto).getByRole('button', { name: 'Eliminar' }).click();
      await sup.waitForSelector('dialog[open]', { timeout: 5000 });
      await esperar(600);
      return sup.locator('dialog[open]');
    };
    const cierra = async () => { await sup.keyboard.press('Escape'); await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 3000 }); };
    const N3 = 'Proyecto Alfa de prueba', N4 = 'Proyecto Beta de prueba';
    const id3 = await crear(sup, N3), id4 = await crear(sup, N4);
    sembrar(id3, 2); sembrar(id4, 1);
    let d3 = await dlgDe(N3);
    ok(/También se borran 2 manuales del lector\./.test(await d3.innerText()), '(SA) con dos manuales el cuadro dice "También se borran 2 manuales del lector."');
    await cierra();
    let d4 = await dlgDe(N4);
    ok(/También se borra 1 manual del lector\./.test(await d4.innerText()), '(SA) con un manual el cuadro dice "También se borra 1 manual del lector." (singular)');
    await cierra();
    let d2 = await dlgDe(N2);
    ok(!/manual/i.test(await d2.innerText()), '(SA) sin manuales el cuadro no menciona manuales');
    await cierra();
    // si el pedido del conteo falla, el cuadro funciona igual y el borrado sigue andando
    await sup.route('**/borrado-previo', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"x"}' }));
    let d3b = await dlgDe(N3);
    ok(!/manual/i.test(await d3b.innerText()), '(SA) si falla el conteo no aparece la linea de manuales');
    await d3b.locator('input').fill(N3);
    await d3b.getByRole('button', { name: 'Eliminar definitivamente' }).click();
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 15000 });
    ok(!(await lista(sup)).includes(id3), '(SA) con el conteo caido el proyecto igual se borra');
    await sup.unroute('**/borrado-previo');
    const audM = await sup.evaluate(async () => (await (await fetch('/admin/audit-events?accion=project_delete')).json()));
    ok(audM.eventos.some(e => /2 manuales del lector/.test(e.detail || '')), '(SA) el evento de borrado sigue contando los manuales');

    // Nombre con HTML: se muestra como texto y se puede borrar
    const NH = '<img src=x onerror=window.__xss=1>';
    const idh = await crear(sup, NH);
    await recargar(sup);
    ok(await sup.locator('table.sv-tabla img').count() === 0 && await fila(sup, NH).count() === 1, '(SA) el nombre con HTML se muestra como texto, sin elementos');
    await fila(sup, NH).getByRole('button', { name: /Eliminar/ }).click();
    await sup.waitForSelector('dialog[open]', { timeout: 5000 });
    ok(await sup.locator('dialog[open] img').count() === 0 && (await sup.locator('dialog[open]').innerText()).includes(NH), '(SA) en el dialogo tambien es texto');
    await sup.locator('dialog[open] input').fill(NH);
    await sup.locator('dialog[open]').getByRole('button', { name: 'Eliminar definitivamente' }).click();
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 15000 });
    ok(!(await lista(sup)).includes(idh), '(SA) el proyecto con HTML en el nombre se borro');
    ok(await sup.evaluate(() => window.__xss === undefined), '(SA) no se ejecuto nada del nombre');
    ok(sup.errores.length === 0, '(SA) sin errores de JavaScript' + (sup.errores.length ? ': ' + sup.errores.join(' | ') : ''));
    await sup.context().close();

    // ===================== administrador y analista =====================
    for (const [u, rol] of [['adm', 'administrador'], ['ana', 'analista']]) {
      const p = await abrir(u);
      const cabs = (await p.locator('table.sv-tabla thead th').allInnerTexts()).map(t => t.trim());
      ok(!cabs.includes('Acciones') && await p.locator('button[data-eliminar]').count() === 0 && await p.getByRole('button', { name: /Eliminar/ }).count() === 0, '(' + rol + ') sin columna Acciones ni boton Eliminar: ' + cabs.join('|'));
      ok(await borrar(p, PX) === 403, '(' + rol + ') DELETE directo responde 403');
      ok((await lista(p)).includes(PX), '(' + rol + ') el proyecto sigue ahi');
      ok(p.errores.length === 0, '(' + rol + ') sin errores de JavaScript');
      await p.context().close();
    }
    ok(nativos === 0, 'ningun dialogo nativo en toda la prueba');
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await s.detener();
    ok(parado, 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
