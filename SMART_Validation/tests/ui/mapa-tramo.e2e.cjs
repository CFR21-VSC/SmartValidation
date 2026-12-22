// e2e de «Quitar un tramo» (E1b): elegir el tramo, vista previa, enganches, nuevo inicio, huecos, impacto, quitar y deshacer.
// Login real, base aislada, proveedor SIMULADO que nunca se consume. Datos inventados. El servidor se detiene siempre al terminar.
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');
const { crear } = require('./_mapa-api.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const XSS = 'Control <img src=x onerror=window.__xss=1>';
const URS = { document: { code: 'URS-001', version: '1' }, secciones: [{ tipo: 'tabla', filas: [['URS-004', 'Mapa PR1 P3', 'Texto', 'M', 'Alta'], ['URS-005', 'Mapa P2', 'Texto', 'M', 'Alta']] }] };

const sql = (dbPath, consulta, args) => execFileSync(A.PY, ['-c', 'import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); c.execute(sys.argv[2], json.loads(sys.argv[3])); c.commit()', dbPath, consulta, JSON.stringify(args || [])]);

async function servidor(avanzada) {
  const s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '1', MAPEADOR_EDICION_AVANZADA_HABILITADA: avanzada, ANTHROPIC_API_KEY: '' } });
  A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
    users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }], docs: [{ p: P1, t: 'URS', code: 'URS-001', title: 'URS', at: 1, json: URS }], exec: [] });
  return s;
}

async function abrir(browser, s) {
  const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
  const p = await c.newPage();
  p.errores = [];
  p.on('pageerror', (e) => p.errores.push(String(e)));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) p.errores.push(m.text()); });
  await p.goto(s.base + '/', { waitUntil: 'domcontentloaded' });
  return p;
}

// PR1 con 8 pasos en linea (P4 pasa a ser una decision: si -> P5, no -> P7). Todos confirmados salvo P4.
async function armar(p, api) {
  const r = await p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/mapeador/procesos/editar', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin', body: JSON.stringify({ version: 0, operaciones: [{ op: 'agregar', nombre: 'Muestras' }] }) })).status, P1);
  if (r !== 200) throw new Error('no se pudo crear PR1: ' + r);
  let rev = await api.lineal(8, { textos: [null, XSS] });
  const d = await api.llamar('/editar', { rev, operaciones: [{ op: 'marcar_decision', paso: 'P4', valor: '¿Cumple?', salidas: [{ etiqueta: 'si', destino: 'P5' }, { etiqueta: 'no', destino: 'P7' }] }] });
  if (d.estado !== 200) throw new Error('decision ' + d.estado + ' ' + JSON.stringify(d).slice(0, 200));
  return d.rev;
}

const elegir = async (p, desde, hasta) => {
  await p.selectOption('select[aria-label="Primer paso del tramo"]', desde);
  await p.selectOption('select[aria-label="Último paso del tramo"]', hasta);
};
const esperarVista = (p) => p.waitForFunction(() => document.querySelector('.sv-mapa-tramo-panel p.sv-sub[role=status]') === null && /Se retiran/.test(document.querySelector('.sv-mapa-tramo-panel').textContent), null, { timeout: 20000 });

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-tramo-logica.js', 'ui/screens/mapa-proceso.js', 'ui/mapa-diagrama.js']);
    ok(malos.length === 0, 'archivos limpios' + (malos.length ? ': ' + malos : ''));
    s = await servidor('1');
    browser = await A.chromium.launch();
    const p = await abrir(browser, s);
    const api = crear(p, P1, '/procesos/PR1');
    await armar(p, api);
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR1', { waitUntil: 'domcontentloaded' });
    await p.locator('svg.sv-mapa-svg [data-paso="P3"]').waitFor({ timeout: 20000 });
    ok((await p.locator('button:has-text("Elegir tramo")').count()) === 1, 'con la edicion avanzada y un proceso aparece «Elegir tramo»');

    // 1) tramo con un unico destino: enganche prellenado, resaltado e impacto en documentos
    await p.click('button:has-text("Elegir tramo")');
    await elegir(p, 'P2', 'P3');
    await esperarVista(p);
    ok((await p.locator('svg.sv-mapa-svg .sv-mapa-tramo').count()) === 2, 'los pasos del tramo se resaltan en el diagrama');
    ok((await p.locator('select[aria-label="Enganche de P1"]').inputValue()) === 'P4', 'con un unico destino el enganche viene prellenado');
    const panel1 = await p.locator('.sv-mapa-tramo-panel').textContent();
    ok(/2 ítems de documentos guardados citan estos pasos: URS-00[45], URS-00[45]/.test(panel1), 'el panel cuenta los items de documentos que citan los pasos: ' + panel1.replace(/\s+/g, ' ').slice(-400));
    ok(await p.evaluate(() => window.__xss === undefined), 'el texto con marcado no se ejecuta');
    ok((await p.locator('input[aria-label^="Confirmo"]').count()) === 0 && !(await p.locator('button:has-text("Quitar el tramo")').isDisabled()), 'con un documento sin firmar no hace falta confirmar aparte');
    await p.click('button:has-text("Quitar el tramo")');
    await p.locator('.sv-mapa-deshacer-tramo').waitFor({ timeout: 20000 });
    let e = await api.estado();
    ok(e.mapa.pasos.map((x) => x.id).join() === 'P1,P4,P5,P6,P7,P8' && e.mapa.retirados.map((x) => x.id).join() === 'P2,P3', 'se quitaron P2 y P3 y quedaron registrados como retirados');
    ok(e.mapa.conexiones.some((x) => x.desde === 'P1' && x.hasta === 'P4'), 'P1 quedo enganchado a P4');
    const revisiones = await api.llamar('/revisiones');
    ok(revisiones.revisiones[0].tipo === 'tramo', 'el historial tiene la revision de tipo tramo');
    // al recargar la pagina, mientras el tramo siga siendo la revision vigente, el banner de deshacer sigue
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-mapa-deshacer-tramo').waitFor({ timeout: 20000 });
    ok(true, 'tras recargar sigue disponible «Deshacer este cambio de tramo»');
    // deshacer
    await p.click('button:has-text("Deshacer este cambio de tramo")');
    await p.waitForFunction(() => document.querySelectorAll('.sv-mapa-deshacer-tramo').length === 0, null, { timeout: 20000 });
    e = await api.estado();
    ok(e.mapa.pasos.length === 8 && !(e.mapa.retirados || []).length, 'deshacer devuelve el mapa completo');

    // 2) varios destinos: hay que elegir por entrada
    await p.click('button:has-text("Elegir tramo")');
    await elegir(p, 'P4', 'P5');
    await esperarVista(p);
    ok(await p.locator('button:has-text("Quitar el tramo")').isDisabled(), 'con varios destinos el boton queda deshabilitado hasta elegir');
    ok((await p.locator('select[aria-label="Enganche de P3"]').inputValue()) === '', 'el enganche no se prellena si hay mas de un candidato');
    await p.selectOption('select[aria-label="Enganche de P3"]', '__nada__');
    await p.waitForFunction(() => /huecos? que impiden cerrar/.test(document.querySelector('.sv-mapa-tramo-panel').textContent) && !document.querySelector('.sv-mapa-tramo-panel p[role=status]'), null, { timeout: 20000 });
    ok((await p.locator('.sv-mapa-tramo-panel ul[aria-label="Huecos que quedarían"] li').count()) > 0 && (await p.locator('.sv-mapa-tramo-nuevo').count()) > 0,
      'dejar una entrada sin destino muestra los huecos nuevos que quedarian');
    ok(await p.locator('button:has-text("Cerrar el mapa")').isDisabled(), 'el boton Cerrar el mapa sigue deshabilitado');
    // 3) tramo que incluye el inicio: pide el nuevo inicio
    await elegir(p, 'P1', 'P2');
    await esperarVista(p);
    ok((await p.locator('select[aria-label="Nuevo paso de inicio"]').count()) === 1 && await p.locator('button:has-text("Quitar el tramo")').isDisabled(), 'un tramo con el inicio exige elegir el nuevo inicio');
    await p.selectOption('select[aria-label="Nuevo paso de inicio"]', 'P3');
    await p.waitForFunction(() => !document.querySelector('.sv-mapa-tramo-panel p[role=status]'), null, { timeout: 20000 });
    ok(await p.locator('button:has-text("Cancelar")').count() === 1, 'Cancelar siempre esta a la vista');
    await p.click('.sv-mapa-tramo-panel button:has-text("Cancelar")');
    ok((await p.locator('.sv-mapa-tramo-panel').count()) === 0, 'Cancelar cierra el panel sin escribir');
    e = await api.estado();
    ok(e.mapa.pasos.length === 8, 'cancelar no escribio nada');

    // 4) un turno en curso impide aplicar
    sql(s.dbPath, "INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) VALUES ('t1', ?, 'c1', 'en_curso', 0.1, 'adm', strftime('%s','now'), 'PR1')", [P1]);
    await p.click('button:has-text("Elegir tramo")');
    await elegir(p, 'P5', 'P6');
    await p.locator('.sv-mapa-tramo-panel .sv-aviso--error').waitFor({ timeout: 20000 });
    ok(/Mapi está procesando/.test(await p.locator('.sv-mapa-tramo-panel .sv-aviso--error').textContent()) && await p.locator('button:has-text("Quitar el tramo")').isDisabled(), 'con un turno en curso no se puede aplicar');
    ok(p.errores.length === 0, 'sin errores de consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
  } catch (err) {
    ok(false, 'excepcion: ' + err.message);
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  // con la edicion avanzada apagada el boton no existe
  let s2 = null, b2 = null;
  try {
    s2 = await servidor('0');
    b2 = await A.chromium.launch();
    const p = await abrir(b2, s2);
    const api = crear(p, P1, '/procesos/PR1');
    await armar(p, api);
    await p.goto(s2.base + '/#proyecto/' + P1 + '/mapa/PR1', { waitUntil: 'domcontentloaded' });
    await p.locator('svg.sv-mapa-svg [data-paso="P3"]').waitFor({ timeout: 20000 });
    ok((await p.locator('button:has-text("Elegir tramo")').count()) === 0, 'con la edicion avanzada apagada «Elegir tramo» no existe');
  } catch (err) {
    ok(false, 'excepcion (apagado): ' + err.message);
  } finally {
    if (b2) await b2.close().catch(() => {});
    if (s2) ok(await s2.detener(), 'el segundo servidor de prueba se detuvo');
  }
  console.log(fallos ? fallos + ' FALLOS' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
