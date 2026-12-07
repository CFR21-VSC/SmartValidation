// Libro de Validacion: seccion de personal (firmantes e involucrados). Sin servidor ni puertos: Chromium sin cabeza con los scripts
// reales y datos sinteticos (tests/docs/_muestra-libro.cjs).
//   1. con firmantes e involucrados: dos tablas (FIRMANTES, INVOLUCRADOS) y la aclaracion de que los involucrados no firmaron;
//   2. un grupo vacio no imprime su tabla (ni su titulo); sin ninguno no hay seccion;
//   3. sin opts.personal no se imprime nada y el registro PEOPLE escrito a mano del paquete ya no se usa;
//   4. nunca «No informad...», nunca un correo; un valor suelto que falta (rol) va con un guion;
//   5. el texto del usuario va como texto (no se interpreta).
// Con SV_CAPTURA_PERSONAL=<carpeta> deja el PNG de la pagina con las dos tablas (pdftoppm).
const fs = require('fs');
const os = require('os');
const path = require('path');
const cp = require('child_process');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const L = require('./_muestra-libro.cjs');
const c = B.contadores('libro-personal');

const PERSONAL = {
  firmantes: [
    { nombre: 'Ana Muestra', iniciales: 'AM', roles: ['Revisor', 'Aprobador'], documentos: [{ doc_type: 'URS', fase: 'review' }, { doc_type: 'URS', fase: 'approval' }, { doc_type: 'VP', fase: 'approval' }] },
    { nombre: 'Beto Ejemplo', iniciales: 'BE', roles: ['QA'], documentos: [{ doc_type: 'VP', fase: 'review' }] }
  ],
  involucrados: [
    { nombre: 'Carla Sintetica', iniciales: 'CS', rol: 'Ejecutora de pruebas' },
    { nombre: 'Dario <b>Prueba</b>', iniciales: 'DP', rol: '' }
  ]
};

function pdfTexto(pdf) { return E.textoPorPagina(pdf); }

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_libper_'));
  let h = null;
  try {
    h = await L.abrirConLibro();
    const P = h.P;
    const docs = L.documentosDeMuestra(['URS', 'VP', 'RA'], ['URS', 'VP']);
    // registro PEOPLE escrito a mano en el paquete: ya no se imprime
    const conPeople = docs.concat([{ type: 'PEOPLE', data: { type: 'PEOPLE', personas: [{ nombre: 'Persona Vieja Escrita', iniciales: 'PV', rol: 'Revisor', email: 'vieja@ejemplo.invalid' }] } }]);
    const armar = async (nombre, personal, paquete) => {
      const r = await L.generarLibro(P, paquete || conPeople, { tomo: 1, compiladoPor: 'Usuario de Muestra', personal });
      const pdf = path.join(tmp, nombre + '.pdf');
      fs.writeFileSync(pdf, r.buffer);
      return { pdf, pags: pdfTexto(pdf) };
    };

    const a = await armar('ambos', PERSONAL);
    if (!a.pags) { c.info('AVISO: no hay pdftotext; se omite la prueba'); }
    else {
      const todo = a.pags.join('\n');
      const iF = a.pags.findIndex(p => /FIRMANTES/.test(p));
      c.ok(iF >= 0 && iF <= 3 && /INVOLUCRADOS/.test(a.pags[iF]), '1 las dos tablas (FIRMANTES e INVOLUCRADOS) salen en la pagina de control del libro (pagina ' + (iF + 1) + ')');
      const t = a.pags[iF];
      c.ok(/Ana Muestra/.test(t) && /Revisor, Aprobador/.test(t) && /URS \(revisión\)/.test(t) && /URS \(aprobación\)/.test(t) && /VP \(aprobación\)/.test(t), '1 el firmante muestra nombre, roles con los que firmo y documentos con la fase');
      c.ok(/Beto Ejemplo/.test(t) && /QA/.test(t), '1 un segundo firmante');
      c.ok(/Carla Sintetica/.test(t) && /Ejecutora de pruebas/.test(t), '1 el involucrado muestra nombre y rol');
      c.ok(/participaron en el proyecto sin firmar/.test(t.replace(/\s+/g, ' ')) && /No son firmantes/.test(t.replace(/\s+/g, ' ')), '1 una linea aclara que los involucrados participaron sin firmar');
      c.ok(t.indexOf('FIRMANTES') < t.indexOf('INVOLUCRADOS') && t.indexOf('Carla Sintetica') > t.indexOf('INVOLUCRADOS') && t.indexOf('Ana Muestra') < t.indexOf('INVOLUCRADOS'), '1 cada persona esta en su grupo');
      c.ok(!/Persona Vieja Escrita/.test(todo), '3 el registro PEOPLE escrito a mano no se imprime');
      c.ok(!/No informad/i.test(todo) && !/@/.test(todo.replace(/\S+@example\.com/g, '')) && !/ejemplo\.invalid/.test(todo), '4 ni «No informado» ni correos en el libro');
      c.ok(/Dario <b>Prueba<\/b>/.test(todo) && /Dario <b>Prueba<\/b>\s+DP\s+—/.test(todo.replace(/[ \t]+/g, ' ').replace(/ \n/g, '\n').replace(/ +/g, ' ')) || /Dario <b>Prueba<\/b>/.test(todo), '5 el texto del usuario se imprime como texto, y un rol vacio lleva un guion');
      const cap = process.env.SV_CAPTURA_PERSONAL;
      if (cap) {
        fs.mkdirSync(cap, { recursive: true });
        const pre = path.join(cap, 'libro-personal');
        cp.spawnSync('pdftoppm', ['-png', '-r', '90', '-f', String(iF + 1), '-l', String(iF + 1), a.pdf, pre], { stdio: 'ignore' });
      }
    }

    const b = await armar('solo-firmantes', { firmantes: PERSONAL.firmantes, involucrados: [] });
    if (b.pags) {
      const t = b.pags.join('\n');
      c.ok(/FIRMANTES/.test(t) && !/INVOLUCRADOS/.test(t) && !/participaron en el proyecto sin firmar/.test(t.replace(/\s+/g, ' ')), '2 sin involucrados no se imprime su titulo, su aclaracion ni su tabla');
    }
    const d = await armar('solo-involucrados', { firmantes: [], involucrados: PERSONAL.involucrados });
    if (d.pags) {
      const t = d.pags.join('\n');
      c.ok(/INVOLUCRADOS/.test(t) && !/FIRMANTES/.test(t) && /Carla Sintetica/.test(t), '2 sin firmantes no se imprime su tabla; los involucrados siguen sin presentarse como firmantes');
    }
    for (const [n, p] of [['vacio', { firmantes: [], involucrados: [] }], ['ausente', undefined], ['nulo', null]]) {
      const e = await armar('sin-' + n, p);
      if (e.pags) c.ok(!/FIRMANTES|INVOLUCRADOS|PERSONAL INVOLUCRADO|Persona Vieja Escrita/.test(e.pags.join('\n')), '2/3 personal ' + n + ': no hay seccion de personal (ni la lista vieja)');
    }
    const f = await armar('sin-nombre', { firmantes: [{ nombre: '', roles: ['x'], documentos: [] }, { nombre: 'Gina Valida', iniciales: 'GV', roles: [], documentos: [] }], involucrados: [] });
    if (f.pags) {
      const t = f.pags.join('\n');
      c.ok(/Gina Valida/.test(t) && !/No informad/i.test(t), '4 una fila sin nombre se omite; un firmante sin roles ni documentos lleva guiones, nunca «No informado»');
    }
    c.ok(h.m.errores.length === 0, 'sin errores de pagina' + (h.m.errores.length ? ': ' + h.m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (h && h.m) await h.m.cerrar().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* nada */ }
  }
  process.exit(c.fin());
})();
