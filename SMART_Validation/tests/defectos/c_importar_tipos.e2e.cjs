// DEFECTO C — "Importar docs al proyecto descarta tipos".
// HOY FALLA: loadPackageFiles (js/logica-modular.js) solo admite URS, RA, IRA, PIQ, POQ y PPQ; los otros 14 tipos del ciclo (HLRA, VP,
// FRS, DS, RRM, MTR, IIQ, RIQ, IOQ, ROQ, IPQ, RPQ, NCR, VSR) se descartan y solo se avisa con un cartel informativo que dice que "no son
// relevantes para captura de evidencia" y manda a la demo. Esa es la unica puerta de "Cargar paquete" / "Importar JSON" del menu.
// La prueba esta escrita como el comportamiento CORRECTO: cada documento del ciclo cargado por la puerta de importacion queda en el
// paquete del proyecto (parte 1) y en el servidor (parte 2: camino alternativo del editor, vsImportJSON + guardar).
// Ademas informa por consola si el camino alternativo del editor deja el documento en packageDocs y en el servidor.
const fs = require('fs'), path = require('path');
const B = require('./_base_defectos.cjs');
const c = B.contadores('C importar tipos');

const TIPOS = [
  ['HLRA', 'hlra-drp-sis-001'], ['VP', 'vp-drp-sis-001'], ['URS', 'urs-drp-sis-001'], ['FRS', 'frs-lims-medicorp'], ['DS', 'ds-lims-medicorp'],
  ['RA', 'ra-drp-sis-001'], ['IRA', 'ira-drp-sis-001'], ['RRM', 'rrm-drp-sis-001'], ['MTR', 'mtr-drp-sis-001'], ['PIQ', 'piq-drp-sis-001'],
  ['IIQ', 'iiq-drp-sis-001'], ['RIQ', 'riq-drp-sis-001'], ['POQ', 'poq-drp-sis-001'], ['IOQ', 'ioq-drp-sis-001'], ['ROQ', 'roq-drp-sis-001'],
  ['PPQ', 'ppq-drp-sis-001'], ['IPQ', 'ipq-drp-sis-001'], ['RPQ', 'rpq-drp-sis-001'], ['NCR', 'ncr-drp-sis-001'], ['VSR', 'vsr-drp-sis-001'],
];

(async () => {
  const S = await B.levantar();
  let browser;
  const tabla = [], alterno = [];
  try {
    const id = await B.crearProyecto(S.base, { name: 'Proyecto C', system_name: 'C-1', cliente: 'X', gamp_category: '4' }, []);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await B.abrirClasica(ctx, S.base, id);
    p.on('dialog', d => d.accept().catch(() => {}));

    async function recargar() {
      await p.reload({ waitUntil: 'load' });
      await p.waitForFunction(() => window.SVLegacy && !document.querySelector('.app-toolbar .tb-dropdown'), null, { timeout: 60000 });
      await B.esperar(800);
      await p.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
    }
    const rutaFix = (n) => path.join(B.FIX, n + '.json');

    // Parte 1 — la puerta "Cargar paquete" (input #loadPackageInput) con un fixture de cada tipo
    for (const [tipo, fx] of TIPOS) {
      if (B.fixture(fx).type !== tipo) throw new Error('el fixture ' + fx + ' no es de tipo ' + tipo);
      await recargar();
      await p.setInputFiles('#loadPackageInput', rutaFix(fx));
      await B.esperar(1800);
      const r = await p.evaluate(() => ({ tipos: window.packageDocs.map(d => d.type), avisos: window.__avisos.slice() }));
      const aceptado = r.tipos.includes(tipo);
      tabla.push({ tipo, aceptado, aviso: r.avisos.join(' | ').slice(0, 140) });
      c.ok(aceptado, '1) "Cargar paquete" acepta ' + tipo + (aceptado ? '' : ' -> descartado; aviso: ' + (r.avisos[0] || '(ninguno)').slice(0, 110)));
    }

    // Parte 2 — camino alternativo: editor -> importar JSON (input #vsImportFileInput) -> guardar al proyecto
    const descartados = tabla.filter(t => !t.aceptado).map(t => t.tipo);
    for (const tipo of descartados) {
      const fx = TIPOS.find(t => t[0] === tipo)[1];
      await recargar();
      const pedidos = [];
      const alIr = rq => { if (rq.method() !== 'GET' && rq.url().includes('/api/projects/' + id)) pedidos.push(rq.method() + ' ' + new URL(rq.url()).pathname.replace('/api/projects/' + id, '')); };
      p.on('request', alIr);
      await p.evaluate(() => window.openValidationSuite());
      await p.setInputFiles('#vsImportFileInput', rutaFix(fx));
      await B.esperar(1500);
      const enPaquete = await p.evaluate((t) => window.packageDocs.some(d => d.type === t), tipo);
      const habilitado = await p.evaluate(() => !document.getElementById('vsBtnSaveToProject').disabled);
      await p.evaluate(() => document.getElementById('vsBtnSaveToProject').click());
      await B.esperar(10000); // el envio por diferencias sale con retraso; se espera de sobra
      p.off('request', alIr);
      const srv = await B.docServidor(S.base, id, tipo);
      alterno.push({ tipo, enPaquete, habilitado, enServidor: !!srv, pedidos: pedidos.join(', ') || '(ninguno)' });
      c.ok(enPaquete && !!srv, '2) camino editor (importar JSON + guardar) deja ' + tipo + ' en el paquete (' + enPaquete + ') y en el servidor (' + !!srv + '); pedidos: ' + (pedidos.join(', ') || 'ninguno'));
    }

    console.log('\nTABLA 1: tipo | aceptado por "Cargar paquete" | aviso que ve el usuario');
    tabla.forEach(t => console.log(`${t.tipo} | ${t.aceptado ? 'aceptado' : 'DESCARTADO'} | ${t.aviso || '(sin aviso)'}`));
    console.log('\nTABLA 2: tipo descartado | queda en packageDocs (editor) | boton guardar habilitado | queda en servidor | pedidos de escritura');
    alterno.forEach(t => console.log(`${t.tipo} | ${t.enPaquete} | ${t.habilitado} | ${t.enServidor} | ${t.pedidos}`));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await S.detener();
    c.ok(parado, 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
