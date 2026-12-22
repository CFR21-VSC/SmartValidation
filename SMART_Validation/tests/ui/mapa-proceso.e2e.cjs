// Prueba e2e corta de la pantalla «Mapa del proceso» (#proyecto/<id>/mapa): login real, base aislada y proveedor SIMULADO
// (AGENTES_GUION); nunca el proveedor real. Datos inventados. El servidor se detiene siempre al terminar.
const fs = require('fs'), path = require('path'), os = require('os');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const K = ['op', 'paso', 'paso_b', 'campo', 'valor', 'accion_dato', 'fuera_sistema', 'despues_de', 'hasta', 'salidas', 'fuente', 'cita', 'funcion_id', 'motivo'];
const op = (o) => ({ ...Object.fromEntries(K.map((k) => [k, null])), fuente: 'propuesto', ...o });
const RESP = {
  operaciones: [
    op({ op: 'agregar_paso', paso: 'n1', valor: 'Recibir la muestra', fuente: 'persona', cita: 'recibimos la muestra' }),
    op({ op: 'modificar_paso', paso: 'n1', campo: 'quien', valor: 'Recepción', fuente: 'persona', cita: 'recepcion' }),
    op({ op: 'modificar_paso', paso: 'n1', campo: 'donde', valor: 'Planilla de ingreso', fuera_sistema: true, fuente: 'persona', cita: 'planilla' }),
    op({ op: 'modificar_paso', paso: 'n1', campo: 'dato', valor: 'Datos de la muestra', accion_dato: 'crea' }),
    op({ op: 'agregar_paso', paso: 'n2', valor: 'Revisar el resultado <img src=x onerror=window.__xss=1>', despues_de: 'n1' }),
    op({ op: 'marcar_fin', paso: 'n2' })],
  pregunta: { texto: '¿Quién revisa el resultado?', sobre_paso: 'n2', campo: 'quien', opciones: ['Calidad', 'Producción'] },
  resumen_para_confirmar: 'La muestra se recibe en Recepción.'
};
const esperar = A.esperar;

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-logica.js', 'ui/mapa-diagrama.js', 'ui/mapa-exportar.js', 'ui/screens/mapa-proceso.js']);
    ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_mapa_'));
    const guion = path.join(tmp, 'guion.json');
    fs.writeFileSync(guion, JSON.stringify([RESP]), 'utf8');
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '0', MAPEADOR_EDICION_AVANZADA_HABILITADA: '0', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000', AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }, { u: 'ana', d: 'Analista', role: 'analyst', projects: [P1] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const abrir = async (u) => {
      const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, u), url: s.base }]);
      const pg = await c.newPage();
      pg.errores = [];
      pg.on('pageerror', (e) => pg.errores.push(String(e)));
      pg.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) pg.errores.push(m.text()); });
      return pg;
    };
    const p = await abrir('adm');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-nav a:has-text("Mapa del proceso")').count()) === 1, 'con el interruptor encendido la seccion aparece en el menu');
    ok((await p.locator('.sv-mapa-chat textarea').isDisabled()) && (await p.locator('button:has-text("Ver y dar el consentimiento")').count()) === 1,
      'sin consentimiento no se puede conversar y la pantalla ofrece darlo');
    await p.click('button:has-text("Ver y dar el consentimiento")');
    await p.click('dialog button:has-text("Doy el consentimiento")');
    await p.locator('.sv-mapa-chat textarea:enabled').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-mapa-burbuja--mapi').first().textContent()).includes('qué proceso querés mapear'), 'Mapi abre preguntando qué proceso mapear');
    ok((await p.locator('.sv-mapa-consumo').textContent()).startsWith('Turnos de hoy: 0 de 300 · Gastado en este proyecto: USD 0'), 'el consumo se ve antes de cualquier turno');
    await p.fill('.sv-mapa-chat textarea', 'Recibimos la muestra en recepcion y la anotamos en la planilla');
    await p.click('.sv-mapa-chat__botones .sv-btn--primario');
    await p.locator('svg.sv-mapa-svg [data-paso="P1"]').waitFor({ timeout: 20000 });
    ok((await p.locator('svg.sv-mapa-svg [data-paso]').count()) === 2, 'el diagrama dibuja los dos pasos');
    const vis = await p.evaluate(() => {
      const lista = document.querySelector('.sv-mapa-chat__lista'), ult = lista.lastElementChild, a = ult.getBoundingClientRect(), l = lista.getBoundingClientRect();
      return { dentro: a.top >= l.top - 1 && a.bottom <= l.bottom + 1, enVentana: a.top >= 0 && a.bottom <= window.innerHeight, foco: document.activeElement === document.querySelector('.sv-mapa-chat textarea'), y: window.scrollY, vacia: document.querySelector('.sv-mapa-chat textarea').value === '' };
    });
    ok(vis.dentro && vis.enVentana, 'despues del turno la ultima pregunta de Mapi esta a la vista ' + JSON.stringify(vis));
    ok((await p.locator('.sv-mapa-consumo').textContent()).startsWith('Turnos de hoy: 1 de 300'), 'despues del turno el consumo se actualiza');
    ok(vis.foco && vis.vacia, 'el foco queda en el campo de respuesta, vacio, y la pagina no saltó ' + JSON.stringify(vis));
    ok((await p.locator('.sv-mapa-nodo--fuera').count()) === 1, 'el paso fuera del sistema tiene su marca propia');
    ok((await p.locator('.sv-mapa-chat__opciones button').count()) === 2, 'la pregunta de Mapi ofrece sus opciones');
    ok(await p.evaluate(() => window.__xss === undefined), 'el texto con etiqueta HTML no se ejecuta');
    await p.click('svg.sv-mapa-svg [data-paso="P2"]');
    ok(await p.locator('.sv-mapa-detalle').count() === 1, 'al elegir un paso se ve su detalle con el origen de cada dato');
    ok((await p.locator('.sv-mapa-detalle').textContent()).includes('Propuesto por Mapi: falta confirmar'), 'lo propuesto por Mapi se marca como pendiente de confirmar');
    ok((await p.locator('.sv-mapa-detalle button:has-text("Conectar con"), .sv-mapa-detalle button:has-text("Unir con"), .sv-mapa-detalle button:has-text("Mover")').count()) === 0,
      'con la edicion avanzada apagada no hay botones de conectar, unir ni mover (como en E1)');
    await p.click('.sv-mapa__pestana:has-text("Revisiones")');
    await p.locator('.sv-mapa__huecos li').first().waitFor({ timeout: 10000 });
    ok((await p.locator('.sv-mapa__huecos li').count()) >= 1, 'la pestana de revisiones lista el historial');
    await p.click('.sv-mapa__pestana:has-text("Diagrama")');
    // exportar: cada boton produce su descarga
    const bajar = async (texto) => { const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 20000 }), p.click('.sv-mapa__exportar >> text="' + texto + '"')]); return dl; };
    const leer = async (dl) => fs.readFileSync(await dl.path());
    const dsvg = await bajar('Diagrama (SVG)');
    ok(/^LAB-014_mapa_\d{4}-\d{2}-\d{2}\.svg$/.test(dsvg.suggestedFilename()), 'el SVG se llama con el codigo del proyecto y la fecha: ' + dsvg.suggestedFilename());
    const xml = (await leer(dsvg)).toString('utf8');
    const analizado = await p.evaluate((t) => { const d = new DOMParser().parseFromString(t, 'image/svg+xml'); return { error: !!d.querySelector('parsererror'), pasos: d.querySelectorAll('[data-paso]').length, externos: /https?:\/\/(?!www\.w3\.org)/.test(t), scripts: d.querySelectorAll('script').length, relleno: d.querySelector('[data-paso] rect, [data-paso] polygon').getAttribute('fill') }; }, xml);
    ok(!analizado.error && analizado.pasos === 2 && !analizado.externos && analizado.scripts === 0 && /^rgb/.test(analizado.relleno), 'el SVG parsea como XML, tiene los pasos, estilos en linea y ningun recurso externo ' + JSON.stringify(analizado));
    const dpng = await bajar('Diagrama (PNG)');
    const png = await leer(dpng);
    ok(dpng.suggestedFilename().endsWith('.png') && png.slice(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])), 'el PNG empieza con la firma PNG');
    ok((await bajar('Tabla (CSV)')).suggestedFilename().endsWith('.csv') && (await bajar('Para agentes (CSV)')).suggestedFilename().endsWith('.csv'), 'los dos CSV se siguen descargando');
    await p.evaluate(() => { window.__imprimio = 0; window.print = () => { window.__imprimio += 1; window.dispatchEvent(new Event('beforeprint')); }; });
    await p.click('.sv-mapa__exportar button:has-text("Imprimir")');
    const imp = await p.evaluate(() => ({ n: window.__imprimio, cab: document.querySelector('.sv-mapa-impresion__cab').textContent, borrador: !!document.querySelector('.sv-mapa-impresion__borrador'), pasos: document.querySelectorAll('.sv-mapa-impresion [data-paso]').length, filas: document.querySelectorAll('.sv-mapa-impresion tbody tr').length }));
    ok(imp.n === 1 && imp.cab.includes('LAB-014') && imp.borrador && imp.pasos === 2 && imp.filas === 2, 'la vista de impresion trae encabezado, Borrador, diagrama y tabla ' + JSON.stringify(imp));
    await p.emulateMedia({ media: 'print' });
    ok(!(await p.locator('.sv-mapa-chat').isVisible()) && await p.locator('.sv-mapa-impresion').isVisible(), 'al imprimir se oculta la pantalla y se ve la vista de impresion');
    await p.emulateMedia({ media: 'screen' });
    await p.evaluate(() => window.dispatchEvent(new Event('afterprint')));
    ok((await p.locator('svg.sv-mapa-svg [data-paso]').count()) === 2, 'tras imprimir el diagrama no queda duplicado');
    if (process.env.SV_CAPTURA_MAPA) await p.screenshot({ path: process.env.SV_CAPTURA_MAPA });
    await p.click('button:has-text("Tabla de 5 columnas")');
    ok((await p.locator('.sv-mapa__tabla tbody tr').count()) === 2, 'la tabla de 5 columnas lista los pasos');
    await p.click('button:has-text("Huecos")');
    ok((await p.locator('.sv-mapa-hueco--falta').count()) > 0, 'la lista de huecos muestra lo que falta');
    ok(await p.locator('button:has-text("Cerrar el mapa")').isDisabled(), 'no se puede cerrar el mapa con huecos');
    ok(p.errores.length === 0, 'sin errores de la página ni de la consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    const pa = await abrir('ana');
    await pa.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await pa.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok(await pa.locator('.sv-mapa-chat textarea').isDisabled(), 'el analista ve el mapa pero no puede conversar ni editar');
    ok(pa.errores.length === 0, 'sin errores para el analista');
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
