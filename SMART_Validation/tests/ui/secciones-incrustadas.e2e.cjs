// Prueba e2e: cada seccion del marco que muestra la pagina clasica incrustada muestra solo lo suyo.
//  - el arbol de pruebas solo se ve en Ejecucion; en las demas, la ventana propia de la seccion ocupa el area;
//  - al cambiar de seccion no queda abierta ninguna ventana de la anterior;
//  - en un proyecto recien creado, Ejecucion no muestra "Suite de Proyectos";
//  - no aparecen los textos "null" ni "[undefined]"; el encabezado del protocolo no depende de un tipo inexistente;
//  - la ventana de una seccion cerrada deja un estado vacio con un boton para volver a abrirla;
//  - una ventana entra en el alto del iframe con el pie de botones a la vista.
// Servidor de prueba propio (puerto desde 12710, base temporal, autenticacion real), un solo navegador, todo cerrado al terminar.
process.env.SV_PUERTO_BASE = process.env.SV_PUERTO_BASE || '12710';
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';

const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
uid = str(uuid.uuid4())
c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (uid, 'adm', 'Usuario de prueba', None, h(spec['pass']), 'admin', 1, 0, 0, 0, None, now, now))
for pid, nombre, cod in spec['proyectos']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, nombre, cod, 'Cliente de prueba', 'in_progress', now, now))
    c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'read', now))
c.commit(); c.close()
`;

// Protocolos sin tipo (como los importados o antiguos): no debe verse "[undefined]".
const SNAP1 = {
  version: '3.0', systemInfo: { systemName: 'PLA-001', gampCategory: '4', cliente: 'Cliente de prueba' },
  protocols: [
    { id: 'pr1', code: 'PIQ-001', name: 'Protocolo de calificación de instalación de la planilla de estabilidad', finalized: false },
    { id: 'pr2', name: 'Protocolo sin código ni tipo', finalized: false }
  ],
  groups: [{ id: 'g1', name: 'Verificación de instalación', protocolId: 'pr1', finalized: false }],
  tests: [{ id: 't1', tcId: 'TC-IQ-001', name: 'Verificación de la versión instalada', groupId: 'g1', finalized: false,
    evidences: [{ step: 1, uid: 'u1', description: 'Pendiente de ejecutar', isEmpty: true }] }],
  projectData: {}, packageDocs: []
};
const SNAP_VACIO = { version: '3.0', systemInfo: { systemName: 'PLA-002', gampCategory: '4', cliente: 'Cliente de prueba' }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };

// clave -> { hash, titulo, clasica, ventana (selector de la ventana propia) | null, vacia (texto del estado vacio) }
const SECCIONES = [
  { clave: 'ejecucion', hash: '#proyecto/' + P1 + '/ejecucion', titulo: 'Ejecución', arbol: true },
  { clave: 'trazabilidad', hash: '#proyecto/' + P1 + '/trazabilidad', titulo: 'Trazabilidad', ventana: '#anaModal' },
  { clave: 'firmas', hash: '#proyecto/' + P1 + '/firmas', titulo: 'Firmas', sinClasica: true },
  { clave: 'libro', hash: '#proyecto/' + P1 + '/libro', titulo: 'Libro de validación', ventana: '#modalDossier > .modal-content' },
  { clave: 'auditoria', hash: '#proyecto/' + P1 + '/auditoria', titulo: 'Auditoría del proyecto', ventana: '#auditTrailViewerModal' },
  { clave: 'admin/configuracion', hash: '#admin/configuracion', titulo: 'Configuración', ventana: '#sysInfoPanel.open' },
  { clave: 'admin/auditoria-local', hash: '#admin/auditoria-local', titulo: 'Registro local de este navegador', ventana: '#auditTrailViewerModal' },
  { clave: 'gestionar', hash: '#proyectos/gestionar', titulo: 'Gestionar proyectos', ventana: '#modalProyectos > .modal-content' },
  { clave: 'planillas', hash: '#planillas', titulo: 'Planillas', vacia: 'Elegí una herramienta de planillas' }
];

(async () => {
  const s = await A.arrancar({ auth: true });
  let browser;
  try {
    ok(true, 'servidor aislado con autenticacion real arriba en ' + s.port);
    ok(s.port >= 12710 && s.port < 12760, 'puerto de prueba en el rango 12710-12759');
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify({ pass: A.PASS, proyectos: [[P1, 'Planilla de estabilidad', 'PLA-001'], [P2, 'Planilla nueva', 'PLA-002']] })]);
    const cookie = await A.login(s.base, 'adm');
    for (const [pid, snap, nombre] of [[P1, SNAP1, 'Planilla de estabilidad'], [P2, SNAP_VACIO, 'Planilla nueva']]) {
      const r = await fetch(s.base + '/api/projects/' + pid + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie, Origin: s.base }, body: JSON.stringify({ snapshot: snap, projectName: nombre, baseRev: 0 }) });
      ok(r.ok, 'proyecto de prueba ' + nombre + ' con snapshot');
    }

    browser = await A.chromium.launch();
    for (const ancho of [1440, 1280]) {
      const ctx = await browser.newContext({ viewport: { width: ancho, height: 800 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
      const p = await ctx.newPage();
      const errores = [];
      p.on('pageerror', e => errores.push(String(e)));
      const frame = () => p.frames().find(f => /index\.html/.test(f.url()));
      await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
      await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });

      // Estado de una ventana o elemento dentro de la clasica: visible y su rectangulo respecto del iframe.
      const medir = async (sel) => {
        const f = frame();
        if (!f) return null;
        return f.evaluate((sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const cs = getComputedStyle(e), b = e.getBoundingClientRect();
          return { visible: cs.display !== 'none' && cs.visibility !== 'hidden' && b.width > 0 && b.height > 0, w: b.width, h: b.height, l: b.left, t: b.top, iw: window.innerWidth, ih: window.innerHeight };
        }, sel);
      };
      const ventanasAbiertas = () => frame().evaluate(() => {
        const abiertas = [];
        document.querySelectorAll('[id^="modal"], #auditTrailViewerModal, #anaModal, #customModal').forEach(e => {
          if (e.parentElement === document.body && getComputedStyle(e).display !== 'none') abiertas.push(e.id);
        });
        const panel = document.getElementById('sysInfoPanel');
        if (panel && panel.classList.contains('open')) abiertas.push('sysInfoPanel');
        return abiertas;
      });
      const textoClasica = () => frame().evaluate(() => document.body.innerText);
      const ir = async (def) => {
        await p.evaluate((h) => { location.hash = h; }, def.hash);
        await p.waitForFunction((t) => { const h = document.querySelector('h1'); return h && h.innerText.trim() === t; }, def.titulo, { timeout: 20000 });
        if (!def.sinClasica) {
          await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
          const clave = def.clave.replace(/\//g, '-');
          await p.waitForFunction((c) => { const f = Array.from(document.querySelectorAll('iframe')).map(x => x.contentDocument).find(Boolean); return f && f.documentElement.classList.contains('sv-sec-' + c); }, clave, { timeout: 20000 });
        }
        await esperar(900);
      };

      for (const def of SECCIONES) {
        const rot = '(' + ancho + ' ' + def.clave + ') ';
        await ir(def);
        if (def.sinClasica) {
          ok(await p.locator('#sv-clasica').isHidden(), rot + 'sin pantalla clasica: no hay iframe visible');
          ok(await p.locator('.sv-aviso').first().isVisible(), rot + 'se ve el aviso propio de la seccion');
          continue;
        }
        const arbol = await medir('#appSidebar');
        const zona = await medir('#workArea');
        if (def.arbol) {
          ok(arbol && arbol.visible, rot + 'Ejecucion: el arbol de pruebas se ve');
          ok(zona && zona.visible, rot + 'Ejecucion: la zona de trabajo se ve');
          const texto = await textoClasica();
          ok(!/menú GESTIÓN|menu GESTION/i.test(texto), rot + 'ya no menciona el menu GESTION');
          ok(/Selecciona una prueba/.test(texto), rot + 'dice que hay que elegir una prueba del arbol');
          // Encabezado del protocolo: sin "[undefined]"; con tipo ausente no hay chip de tipo; el titulo usa el ancho.
          const enc = await frame().evaluate(() => Array.from(document.querySelectorAll('.protocol-header')).map(h => ({
            texto: h.innerText, tipo: h.querySelectorAll('.protocol-type').length, codigo: h.querySelectorAll('.protocol-code').length,
            ancho: h.querySelector('.protocol-name').getBoundingClientRect().width })));
          ok(enc.length === 2, rot + 'se ven los 2 protocolos del proyecto de prueba (' + enc.length + ')');
          ok(enc.every(e => !/undefined|null/.test(e.texto)), rot + 'el encabezado de los protocolos no dice undefined ni null');
          ok(enc.every(e => e.tipo === 0), rot + 'protocolos sin tipo: no hay chip de tipo');
          ok(enc[0] && enc[0].codigo === 1 && enc[1] && enc[1].codigo === 0, rot + 'el chip de codigo solo aparece cuando hay codigo');
          ok(enc.every(e => e.ancho >= 100), rot + 'el titulo del protocolo usa el ancho (' + enc.map(e => Math.round(e.ancho)).join('/') + ' px)');
        } else {
          ok(arbol && !arbol.visible, rot + 'el arbol de pruebas NO se ve');
          ok(zona && !zona.visible, rot + 'la zona de trabajo de ejecucion NO se ve');
          ok(!/Selecciona una prueba|GESTI[ÓO]N/.test(await textoClasica()), rot + 'no aparece "Selecciona una prueba..." ni el menu GESTION');
          if (def.ventana) {
            const v = await medir(def.ventana);
            ok(v && v.visible, rot + 'la ventana propia de la seccion se ve (' + def.ventana + ')');
            ok(v && v.w >= v.iw - 4 && v.h >= v.ih - 4, rot + 'la ventana ocupa el area completa de la clasica (' + (v ? Math.round(v.w) + 'x' + Math.round(v.h) + ' de ' + v.iw + 'x' + v.ih : '-') + ')');
            const vac = await medir('#svSecVacia');
            ok(!vac || !vac.visible, rot + 'no se muestra el estado vacio mientras la ventana esta abierta');
          } else {
            const vac = await medir('#svSecVacia');
            ok(vac && vac.visible && vac.w >= vac.iw - 4, rot + 'se muestra el estado vacio de la seccion a pantalla completa');
            ok(new RegExp(def.vacia).test(await textoClasica()), rot + 'el estado vacio explica que hacer');
          }
        }
        // Textos prohibidos en toda la pagina (marco + clasica).
        const textoMarco = await p.evaluate(() => document.body.innerText);
        const textoCl = await textoClasica();
        ok(!/(^|\n)\s*null\s*($|\n)/.test(textoMarco + '\n' + textoCl), rot + 'no aparece el texto "null" suelto');
        ok(!/\[undefined\]|\bundefined\b/.test(textoMarco + '\n' + textoCl), rot + 'no aparece "[undefined]"');
      }

      // Documentos > Editor clasico: solo el editor (sin editor abierto, estado vacio).
      {
        const rot = '(' + ancho + ' documentos-editor) ';
        await p.evaluate((h) => { location.hash = h; }, '#proyecto/' + P1 + '/documentos');
        await p.waitForSelector('.sv-alternar button', { timeout: 20000 });
        await p.getByRole('button', { name: 'Editor clásico', exact: true }).click();
        await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
        await p.waitForFunction(() => { const d = document.querySelector('iframe').contentDocument; return d && d.documentElement.classList.contains('sv-sec-documentos'); }, null, { timeout: 20000 });
        await esperar(900);
        const arbol = await medir('#appSidebar');
        ok(arbol && !arbol.visible, rot + 'el arbol de pruebas NO se ve');
        const vac = await medir('#svSecVacia');
        ok(vac && vac.visible, rot + 'sin documento abierto se ve el estado vacio del editor');
        ok(!/(^|\n)\s*null\s*($|\n)/.test(await p.evaluate(() => document.body.innerText)), rot + 'no aparece "null" sobre la barra de acciones');
        await frame().evaluate(() => document.querySelector('#svSecVacia .sv-sec-vacia__boton').click());
        await esperar(800);
        const ed = await medir('#modalValidationSuite');
        ok(ed && ed.visible, rot + 'el boton del estado vacio abre el editor');
        ok(!(await medir('#svSecVacia')).visible, rot + 'con el editor abierto desaparece el estado vacio');
      }

      // Al pasar de Audit trail a Ejecucion no queda ninguna ventana abierta.
      {
        const rot = '(' + ancho + ' cambio de seccion) ';
        await ir(SECCIONES.find(d => d.clave === 'auditoria'));
        ok((await ventanasAbiertas()).includes('auditTrailViewerModal'), rot + 'en Auditoria del proyecto hay una ventana abierta');
        await ir(SECCIONES[0]);
        const abiertas = await ventanasAbiertas();
        ok(abiertas.length === 0, rot + 'en Ejecucion no queda ninguna ventana abierta [' + abiertas.join(',') + ']');
        ok(!/Audit Trail - Historial/.test(await textoClasica()), rot + 'el Audit Trail no reaparece sobre Ejecucion');
        // Desde cada seccion con ventana hacia Ejecucion.
        for (const def of SECCIONES.filter(d => d.ventana)) {
          await ir(def);
          await ir(SECCIONES[0]);
          const rest = await ventanasAbiertas();
          ok(rest.length === 0, rot + def.clave + ' -> ejecucion: sin ventanas abiertas [' + rest.join(',') + ']');
        }
      }

      // Ventana cerrada: estado vacio con boton para volver a abrirla.
      {
        const rot = '(' + ancho + ' reabrir) ';
        await ir(SECCIONES.find(d => d.clave === 'libro'));
        await frame().evaluate(() => window.closeDossierPanel());
        await esperar(900);
        const vac = await medir('#svSecVacia');
        ok(vac && vac.visible, rot + 'al cerrar el dossier se ve el estado vacio');
        ok(/dossier en vivo está cerrado/i.test(await textoClasica()), rot + 'el estado vacio lo explica');
        await frame().evaluate(() => document.querySelector('#svSecVacia .sv-sec-vacia__boton').click());
        await esperar(900);
        const v = await medir('#modalDossier > .modal-content');
        ok(v && v.visible && v.w >= v.iw - 4, rot + 'el boton vuelve a abrir el dossier a pantalla completa');
      }

      // En un proyecto recien creado, Ejecucion no muestra "Suite de Proyectos" (ni viniendo de Gestionar proyectos).
      {
        const rot = '(' + ancho + ' proyecto nuevo) ';
        await p.evaluate((h) => { location.hash = h; }, '#proyectos/gestionar');
        await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
        await esperar(1500);
        ok((await ventanasAbiertas()).includes('modalProyectos'), rot + 'en Gestionar proyectos la suite esta abierta (es su pagina)');
        await ir({ hash: '#proyecto/' + P2 + '/ejecucion', titulo: 'Ejecución', clave: 'ejecucion' });
        await esperar(1200);
        const vac = await medir('#modalProyectos');
        ok(!vac || !vac.visible, rot + 'Ejecucion del proyecto nuevo no muestra la ventana Suite de Proyectos');
        ok(!/Suite de Proyectos/.test(await frame().evaluate(() => Array.from(document.querySelectorAll('body *')).filter(e => e.offsetParent !== null || getComputedStyle(e).position === 'fixed').filter(e => getComputedStyle(e).display !== 'none').map(e => e.children.length ? '' : e.textContent).join(' '))), rot + 'no hay texto "Suite de Proyectos" visible');
        const abiertas = await ventanasAbiertas();
        ok(abiertas.length === 0, rot + 'ninguna ventana abierta en Ejecucion [' + abiertas.join(',') + ']');
        // Mismo proyecto activo: de Gestionar proyectos (suite abierta) a Ejecucion de ese mismo proyecto.
        await p.evaluate((h) => { location.hash = h; }, '#proyectos/gestionar');
        await p.waitForFunction(() => { const d = document.querySelector('iframe').contentDocument; return d && d.documentElement.classList.contains('sv-sec-gestionar'); }, null, { timeout: 20000 });
        await esperar(1200);
        await ir({ hash: '#proyecto/' + P2 + '/ejecucion', titulo: 'Ejecución', clave: 'ejecucion' });
        await esperar(800);
        ok((await ventanasAbiertas()).length === 0, rot + 'con el mismo proyecto activo tampoco queda la suite abierta');
      }

      // Una ventana entra en el alto del iframe, con desplazamiento interno y pie de botones a la vista.
      {
        const rot = '(' + ancho + ' ventana alta) ';
        await ir(SECCIONES[0]);
        const r = await frame().evaluate(() => {
          const m = document.getElementById('modalBookCoverConfig');
          m.style.display = 'flex';
          const c = m.querySelector('.modal-content'), pie = document.getElementById('bcfBtnConfirm').getBoundingClientRect();
          const cb = c.getBoundingClientRect();
          const out = { altoVentana: cb.height, alto: window.innerHeight, pieVisible: pie.bottom <= window.innerHeight && pie.top >= 0, scroll: c.scrollHeight > c.clientHeight, dentro: cb.top >= 0 && cb.bottom <= window.innerHeight };
          m.style.display = 'none';
          return out;
        });
        ok(r.dentro, rot + 'la portada del libro entra en el alto del iframe (' + Math.round(r.altoVentana) + ' de ' + r.alto + ' px)');
        ok(r.pieVisible, rot + 'el pie con "Generar libro" queda a la vista');
        const m2 = await frame().evaluate(() => {
          const m = document.getElementById('modalMobileCapture');
          m.style.display = 'flex';
          const c = m.querySelector('.modal-content'), b = document.querySelector('#modalMobileCapture .btn-cancel').getBoundingClientRect(), cb = c.getBoundingClientRect();
          const out = { dentro: cb.top >= 0 && cb.bottom <= window.innerHeight, pie: b.bottom <= window.innerHeight };
          m.style.display = 'none';
          return out;
        });
        ok(m2.dentro && m2.pie, rot + '"Captura desde móvil" entra en el alto y su boton de cierre se ve');
      }

      // Rotulo de la barra lateral.
      await ir(SECCIONES[0]);
      const nav = await p.locator('#sv-nav a.sv-nav__item').allInnerTexts();
      ok(nav.includes('Auditoría del proyecto') && !nav.includes('Audit trail'), '(' + ancho + ') la barra lateral dice "Auditoría del proyecto"');
      ok(errores.length === 0, '(' + ancho + ') sin errores de JavaScript en el marco' + (errores.length ? ': ' + errores[0] : ''));
      await ctx.close();
    }
  } catch (e) {
    ok(false, 'excepcion: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close();
    const cerrado = await s.detener();
    ok(cerrado, 'servidor de prueba detenido');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
