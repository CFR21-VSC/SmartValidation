// Confirmacion del dictamen por el administrador, de punta a punta: pantalla "Exportar PDF" + servidor real y aislado.
// Servidor de prueba propio (base y carpeta temporales, puerto libre, modo desarrollo = administrador); un solo navegador.
// Comprueba: el bloque aparece solo para el administrador; sin comentario no se confirma un resultado distinto del propuesto;
// la confirmacion se guarda en el servidor con el nombre visible; si cambian los resultados queda "desactualizada";
// el texto del comentario no se interpreta como HTML.
// Uso: node SMART_Validation/tests/docs/dictamen-confirmacion.e2e.cjs
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('dictamen-confirmacion');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const id = await B.crearProyecto(S.base, { name: 'Proyecto Dictamen', system_name: 'DICT-1', cliente: 'X', gamp_category: '4' }, []);
    const test = (n, resultado) => ({ id: 'test_' + n + '_x', name: 'Prueba ' + n, groupId: 'group_1_a', tcId: 'TC-OQ-00' + n, evidences: [], finalized: true, resultado, executor: 'Analista 1', protocolGuidance: {} });
    const estadoLocal = (r2) => ({ version: '3.0', systemInfo: { nombreSistema: 'Sistema de prueba' }, executor: 'Analista 1',
      protocols: [{ id: 'protocol_1_a', code: 'POQ-1', name: 'Protocolo operativo', type: 'POQ' }],
      groups: [{ id: 'group_1_a', protocolId: 'protocol_1_a', name: 'Carpeta A' }],
      tests: [test(1, 'PASA'), test(2, r2)], projectData: {}, packageDocs: [] });
    // el servidor tiene que conocer el protocolo (la ruta valida que sea de este proyecto)
    const rev = (await (await fetch(S.base + '/api/projects/' + id + '/rev')).json()).rev;
    const sn = await fetch(S.base + '/api/projects/' + id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ snapshot: estadoLocal('PASA'), projectName: 'Proyecto Dictamen', baseRev: rev }) });
    c.ok(sn.ok, 'el proyecto de prueba queda con su protocolo en el servidor (' + sn.status + ')');

    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);
    const errores = [];
    pg.on('pageerror', (e) => errores.push(String(e.message || e)));
    const pedidos = [];
    pg.on('request', (rq) => { if (rq.method() !== 'GET' && rq.url().includes('/dictamenes/')) pedidos.push(rq.method() + ' ' + new URL(rq.url()).pathname); });
    // El dictamen se calcula con el estado VIVO de la pantalla (no con la copia de disco): se cambia lo que hay en memoria.
    const poner = (r2) => pg.evaluate((st) => {
      protocols.length = 0; groups.length = 0; tests.length = 0;
      st.protocols.forEach((x) => protocols.push(x)); st.groups.forEach((x) => groups.push(x)); st.tests.forEach((x) => tests.push(x));
    }, estadoLocal(r2));
    const abrir = async () => { await pg.evaluate(() => window.vsDictamenAbrir()); };
    const visible = () => pg.evaluate(() => document.getElementById('dictamenAdminBox').style.display !== 'none');
    const texto = (sel) => pg.evaluate((s) => document.getElementById(s).textContent, sel);
    const srv = async () => (await (await fetch(S.base + '/api/projects/' + id + '/dictamenes')).json()).dictamenes || {};

    await poner('PASA');
    await pg.evaluate(() => showModal('modalExportSummary'));
    await abrir();
    c.ok(await visible(), 'el administrador ve el bloque del dictamen');
    c.ok(/Resultado propuesto por el sistema: Cumple\./.test(await texto('dictEstado')) && /Todavía sin confirmar/.test(await texto('dictEstado')), 'muestra el resultado propuesto y que todavía no está confirmado: ' + (await texto('dictEstado')).slice(0, 160));
    c.ok((await pg.evaluate(() => document.getElementById('dictValor').value)) === 'CUMPLE', 'el resultado a confirmar arranca con el propuesto');
    c.ok(/opcional/.test(await texto('dictComentarioObl')), 'con el resultado propuesto, el comentario es opcional');

    // un resultado distinto sin comentario: no se envía
    await pg.selectOption('#dictValor', 'NO_CUMPLE');
    c.ok(/obligatorio/.test(await texto('dictComentarioObl')), 'al elegir otro resultado el comentario pasa a ser obligatorio');
    await pg.click('#btnConfirmarDictamen');
    c.ok(/escrib. el comentario/.test(await texto('dictMensaje')) && pedidos.length === 0, 'sin comentario no se confirma y no sale ningún pedido al servidor: ' + await texto('dictMensaje'));

    // con comentario (con marcado: tiene que verse como texto)
    const coment = 'Falla que el sistema no ve <img src=x onerror="window.__xss=1">';
    await pg.fill('#dictComentario', coment);
    await pg.click('#btnConfirmarDictamen');
    await pg.waitForFunction(() => /Dictamen confirmado\./.test(document.getElementById('dictMensaje').textContent), null, { timeout: 15000 });
    const g = (await srv()).protocol_1_a;
    c.ok(g && g.valor === 'NO_CUMPLE' && g.propuesto === 'CUMPLE' && g.comentario === coment && /^[0-9a-f]+$/.test(g.base), 'el servidor guardó valor, propuesto, comentario y la marca de resultados: ' + JSON.stringify(g));
    c.ok(g && typeof g.porNombre === 'string' && g.porNombre.length > 0 && typeof g.cuando === 'number', 'guardó quién (nombre visible) y cuándo: ' + (g && g.porNombre));
    c.ok(pedidos.length === 1 && /POST .*\/dictamenes\/protocol_1_a$/.test(pedidos[0]), 'un solo pedido de confirmación: ' + pedidos.join(' | '));
    const det = await texto('dictEstado');
    c.ok(/Dictamen confirmado por/.test(det) && /Resultado propuesto por el sistema: Cumple\./.test(det) && /No cumple/.test(await pg.evaluate(() => document.getElementById('dictValor').selectedOptions[0].textContent)), 'la pantalla pasa a "Dictamen confirmado por <nombre> el <fecha>" y recuerda el propuesto: ' + det.slice(0, 200));
    c.ok(!(await pg.evaluate(() => window.__xss)) && (await pg.evaluate(() => document.querySelectorAll('#dictamenAdminBox img').length)) === 0, 'el comentario con marcado no se interpreta como HTML');

    // cambian los resultados: queda desactualizada
    await poner('NO PASA');
    await abrir();
    const det2 = await texto('dictEstado');
    c.ok(/desactualizada/.test(det2) && /Resultado propuesto por el sistema: No cumple/.test(det2), 'si cambian los resultados la confirmación queda desactualizada y se vuelve al propuesto: ' + det2.slice(0, 200));
    c.ok((await pg.evaluate(() => document.getElementById('dictValor').value)) === 'NO_CUMPLE', 'el formulario vuelve a proponer el resultado actual');
    await pg.click('#btnConfirmarDictamen');                      // confirmar el propuesto, sin comentario
    await pg.waitForFunction(() => /Dictamen confirmado\./.test(document.getElementById('dictMensaje').textContent), null, { timeout: 15000 });
    const g2 = (await srv()).protocol_1_a;
    c.ok(g2 && g2.valor === 'NO_CUMPLE' && g2.propuesto === 'NO_CUMPLE' && g2.base !== g.base, 'volver a confirmar reemplaza la confirmación (con la marca nueva)');
    c.ok(/Coincide con el resultado propuesto/.test(await texto('dictEstado')), 'queda vigente y coincide con el propuesto');

    // otro rol: el bloque no aparece
    await pg.evaluate(() => { window.VS = window.VS || {}; VS.auth = { getActiveSession: () => ({ role: 'analyst', username: 'x' }) }; });
    await abrir();
    c.ok(!(await visible()), 'un analista no ve el bloque');
    await pg.evaluate(() => { window.VS = window.VS || {}; VS.auth = { getActiveSession: () => ({ role: 'admin', isSuperadmin: true, username: 'sa' }) }; });
    await abrir();
    c.ok(!(await visible()), 'el superadministrador tampoco (no trabaja dentro de los proyectos)');

    c.ok(errores.length === 0, 'sin errores de página' + (errores.length ? ': ' + errores[0] : ''));
    await pg.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    const muerto = await S.detener();
    c.ok(muerto, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})().catch((e) => { console.error(e); process.exit(2); });
