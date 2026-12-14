// Prueba e2e del aviso `ficha-cambio`: la ficha del marco nuevo (app.html) se relee cuando la clásica (iframe) avisa que cambió.
// Servidor aislado sin autenticación; datos inventados. El aviso solo vale desde el iframe, del mismo origen y para el proyecto abierto.
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 20000, paso = 150) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const NOTA = 'La ficha cambió desde el panel de agentes.';
const NOTA_EDICION = 'La ficha cambió desde el panel de agentes. Al guardar vas a ver qué cambió.';
const J = { 'Content-Type': 'application/json' };

async function crearProyecto(base, datos) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: J, body: JSON.stringify(datos) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear el proyecto');
  const snap = { version: '3.0', systemInfo: { systemName: datos.system_name, gampCategory: '4', cliente: 'Cliente' }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: J, body: JSON.stringify({ snapshot: snap, projectName: datos.name, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

// Agrega una fila a «Documentos del cliente» por la API (como lo hace el alta del lector).
async function altaDocumento(base, pid, codigo) {
  const g = await (await fetch(base + '/api/projects/' + pid + '/ficha')).json();
  const previas = ((g.ficha && g.ficha.listas && g.ficha.listas.documentos_cliente) || []).map((f) => ({ id: f.id, datos: f.datos }));
  const cuerpo = { base_rev: g.rev, motivo: 'Alta del manual de prueba.', cambios: { listas: { documentos_cliente: previas.concat([{ id: null, datos: { codigo, titulo: 'Manual ' + codigo, version: '1.0' } }]) } } };
  const r = await fetch(base + '/api/projects/' + pid + '/ficha', { method: 'POST', headers: J, body: JSON.stringify(cuerpo) });
  const j = await r.json().catch(() => ({}));
  if (r.status !== 200 || !j.ok) throw new Error('no se pudo dar de alta: ' + r.status);
}

(async () => {
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    const PID = await crearProyecto(s.base, { name: 'Planilla de aviso', system_name: 'AVI-001' });
    const OTRO = await crearProyecto(s.base, { name: 'Otro proyecto', system_name: 'AVI-002' });
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    let gets = 0;
    p.on('pageerror', (e) => errores.push(String(e)));
    p.on('request', (r) => { if (r.method() === 'GET' && new URL(r.url()).pathname === '/api/projects/' + PID + '/ficha') gets++; });
    const marcoClasica = () => p.frames().find((f) => f !== p.mainFrame());
    const avisoDelMarco = (id) => marcoClasica().evaluate((x) => parent.postMessage({ sv: 'ficha-cambio', projectId: x }, location.origin), id);
    const estable = async () => { await esperar(1500); return gets; };
    const textoFicha = () => p.locator('.sv-ficha').innerText();

    // Se abre una sección clásica para que exista el iframe, y después la ficha.
    await p.goto(s.base + '/app.html#proyecto/' + PID + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    ok(await p.locator('iframe').count() === 1, 'hay un iframe de la clásica');
    await p.evaluate((id) => { location.hash = '#proyecto/' + id + '/ficha'; }, PID);
    await p.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    ok(!(await textoFicha()).includes('MAN-AVISO'), 'la ficha todavía no tiene el documento nuevo');
    const base0 = await estable();

    // 1) aviso válido desde el iframe: la fila nueva aparece sin tocar «Actualizar».
    await altaDocumento(s.base, PID, 'MAN-AVISO');
    ok(!(await textoFicha()).includes('MAN-AVISO'), 'sin aviso, la pantalla no se entera sola');
    await avisoDelMarco(PID);
    ok(!!(await hasta(async () => (await textoFicha()).includes('MAN-AVISO'))), 'con el aviso del iframe aparece la fila nueva');
    ok((await textoFicha()).includes(NOTA) && !(await textoFicha()).includes(NOTA_EDICION), 'muestra la nota «' + NOTA + '»');
    ok(gets === base0 + 1, 'el aviso dispara un solo GET de la ficha');

    // 2) avisos que no cuentan: otro proyecto, o desde la ventana de arriba.
    const antes = await estable();
    await avisoDelMarco(OTRO);
    await p.evaluate((id) => window.postMessage({ sv: 'ficha-cambio', projectId: id }, location.origin), PID);
    await marcoClasica().evaluate((x) => parent.postMessage({ sv: 'ficha-cambio', projectId: 123 }, location.origin), PID);
    await marcoClasica().evaluate(() => parent.postMessage({ sv: 'ficha-cambio' }, location.origin));
    await marcoClasica().evaluate((x) => parent.postMessage({ sv: 'otra-cosa', projectId: x }, location.origin), PID);
    ok(await estable() === antes, 'un aviso de otro proyecto, de la ventana de arriba o mal formado no dispara ningún GET');

    // 3) modo edición: no se recarga ni se pierde lo tecleado; se suma la nota de atención.
    await p.locator('.sv-ficha-acciones button', { hasText: 'Editar' }).click();
    await p.locator('.sv-ficha-edicion').waitFor();
    const campo = p.locator('.sv-ficha-fila[data-clave="proveedor.razon_social"] .sv-ficha-fila__dato').locator('input, textarea').first();
    await campo.fill('Texto a medio escribir');
    const enEdicion = await estable();
    await altaDocumento(s.base, PID, 'MAN-SEGUNDO');
    await avisoDelMarco(PID);
    ok(!!(await hasta(async () => (await textoFicha()).includes(NOTA_EDICION))), 'en edición aparece la nota de atención');
    ok(await campo.inputValue() === 'Texto a medio escribir', 'en edición no se pierde lo tecleado');
    ok(await estable() === enEdicion && !(await textoFicha()).includes('MAN-SEGUNDO'), 'en edición el aviso no recarga la ficha');
    ok(await p.locator('.sv-ficha-notas .sv-aviso--atencion').filter({ hasText: NOTA_EDICION }).count() === 1, 'la nota de edición tiene el tono de atención');

    await avisoDelMarco(PID);
    await avisoDelMarco(PID);
    await esperar(500);
    ok(await p.locator('.sv-ficha-notas .sv-aviso--atencion').filter({ hasText: NOTA_EDICION }).count() === 1, 'dos avisos en edición dejan una sola nota de atención');

    // 4) al salir de la sección y volver, un aviso dispara un solo GET (el oyente anterior se quitó).
    await p.evaluate((id) => { location.hash = '#proyecto/' + id + '/ejecucion'; }, PID);
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    await p.evaluate((id) => { location.hash = '#proyecto/' + id + '/ficha'; }, PID);
    await p.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    await hasta(async () => (await textoFicha()).includes('MAN-SEGUNDO'));
    const vuelta = await estable();
    await avisoDelMarco(PID);
    await hasta(async () => (await textoFicha()).includes(NOTA));
    ok(await estable() === vuelta + 1, 'tras salir y volver, un aviso dispara un solo GET');

    // 4b) ráfaga de tres avisos: aparece la fila nueva y hay a lo sumo dos GET.
    await altaDocumento(s.base, PID, 'MAN-RAFAGA');
    const antesRafaga = await estable();
    await avisoDelMarco(PID); await avisoDelMarco(PID); await avisoDelMarco(PID);
    ok(!!(await hasta(async () => (await textoFicha()).includes('MAN-RAFAGA'))), 'tras una ráfaga de avisos aparece la fila nueva');
    ok(await estable() <= antesRafaga + 2, 'la ráfaga de tres avisos produce a lo sumo dos GET');

    // 4c) aviso con la carga en curso: la GET en curso trae datos viejos y el aviso no se pierde.
    let demorar = false, soltar = null, tomada = null;
    const esperaTomada = new Promise((r) => { tomada = r; });
    await p.route('**/api/projects/' + PID + '/ficha', async (route) => {
      if (!demorar || route.request().method() !== 'GET') return route.continue();
      demorar = false;
      const vieja = await route.fetch();
      tomada();
      await new Promise((r) => { soltar = r; });
      await route.fulfill({ response: vieja });
    });
    try {
      demorar = true;
      await p.locator('.sv-ficha-acciones button', { hasText: 'Actualizar' }).click();
      await esperaTomada;
      await altaDocumento(s.base, PID, 'MAN-CARGA');
      await avisoDelMarco(PID);
      await esperar(300);
      soltar();
      ok(!!(await hasta(async () => (await textoFicha()).includes('MAN-CARGA'))), 'un aviso durante la carga no se pierde: al terminar se ve el dato nuevo');
    } finally {
      await p.unroute('**/api/projects/' + PID + '/ficha');   // aunque algo falle, la ruta no queda armada
    }

    // 5) fuera de la ficha el aviso no hace nada.
    await p.evaluate((id) => { location.hash = '#proyecto/' + id + '/ejecucion'; }, PID);
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    const fuera = await estable();
    await avisoDelMarco(PID);
    ok(await estable() === fuera, 'con otra sección abierta el aviso no pide la ficha');

    ok(errores.length === 0, 'sin errores de página' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } catch (e) { ok(false, 'la prueba terminó con error: ' + (e && e.message)); }
  finally {
    if (browser) await browser.close();
    ok(await s.detener(), 'el servidor de prueba quedó apagado');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
