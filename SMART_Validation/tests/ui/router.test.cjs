// Prueba de router.js (Node puro): parseRoute y buildHash.
const path = require('path');
const assert = require('assert');

(async () => {
  // router.js es un modulo ES sin dependencias y no hay package.json con type=module: se importa desde su texto.
  const fuente = require('fs').readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'router.js'), 'utf8');
  const { parseRoute, buildHash } = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  let fallos = 0;
  const caso = (nombre, hash, esperado) => {
    try {
      assert.deepStrictEqual(parseRoute(hash), esperado);
      console.log('OK   parseRoute ' + nombre);
    } catch (e) { console.log('FALLA parseRoute ' + nombre + ': ' + JSON.stringify(parseRoute(hash))); fallos++; }
  };
  caso('vacio', '', { vista: 'proyectos' });
  caso('#proyectos', '#proyectos', { vista: 'proyectos' });
  caso('#proyecto/abc/ficha', '#proyecto/abc/ficha', { vista: 'proyecto', proyectoId: 'abc', seccion: 'ficha' });
  caso('#proyecto/abc/documentos', '#proyecto/abc/documentos', { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos' });
  caso('#proyecto/abc (por defecto ejecucion)', '#proyecto/abc', { vista: 'proyecto', proyectoId: 'abc', seccion: 'ejecucion' });
  caso('seccion inexistente', '#proyecto/abc/inexistente', { vista: 'proyecto', proyectoId: 'abc', seccion: 'ejecucion' });
  caso('id codificado', '#proyecto/a%2Fb/libro', { vista: 'proyecto', proyectoId: 'a/b', seccion: 'libro' });
  caso('redactor-urs es un alias de redactar con el URS', '#proyecto/abc/redactor-urs', { vista: 'proyecto', proyectoId: 'abc', seccion: 'redactar', doc: 'URS' });
  caso('#proyecto/abc/redactar', '#proyecto/abc/redactar', { vista: 'proyecto', proyectoId: 'abc', seccion: 'redactar' });
  caso('redactar con documento', '#proyecto/abc/redactar?doc=HLRA', { vista: 'proyecto', proyectoId: 'abc', seccion: 'redactar', doc: 'HLRA' });
  caso('redactar con documento que no existe se ignora', '#proyecto/abc/redactar?doc=XYZ', { vista: 'proyecto', proyectoId: 'abc', seccion: 'redactar' });
  caso('#proyecto/abc/reporte', '#proyecto/abc/reporte', { vista: 'proyecto', proyectoId: 'abc', seccion: 'reporte' });
  caso('#admin (por defecto usuarios)', '#admin', { vista: 'admin', seccion: 'usuarios' });
  caso('#admin/configuracion', '#admin/configuracion', { vista: 'admin', seccion: 'configuracion' });
  caso('#planillas', '#planillas', { vista: 'planillas' });
  caso('#proyectos/gestionar', '#proyectos/gestionar', { vista: 'gestionar' });
  caso('documentos con doc', '#proyecto/abc/documentos?doc=URS-002', { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos', doc: 'URS-002' });
  caso('doc codificado', '#proyecto/abc/documentos?doc=A%2FB%20C', { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos', doc: 'A/B C' });
  caso('doc vacio se ignora', '#proyecto/abc/documentos?doc=', { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos' });
  caso('doc en otra seccion se ignora', '#proyecto/abc/libro?doc=URS-001', { vista: 'proyecto', proyectoId: 'abc', seccion: 'libro' });
  caso('doc demasiado largo se ignora', '#proyecto/abc/documentos?doc=' + 'x'.repeat(200), { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos' });
  caso('#cualquiera', '#cualquiera', { vista: 'proyectos' });
  caso('proyecto sin id', '#proyecto', { vista: 'proyectos' });
  caso('id mal codificado', '#proyecto/%E0%A4%A/libro', { vista: 'proyectos' });

  const validos = [
    { vista: 'proyectos' }, { vista: 'gestionar' }, { vista: 'planillas' },
    { vista: 'proyecto', proyectoId: 'abc', seccion: 'documentos' },
    { vista: 'proyecto', proyectoId: 'a/b c?#', seccion: 'libro' },
    { vista: 'proyecto', proyectoId: 'abc', seccion: 'reporte' },
    { vista: 'proyecto', proyectoId: 'abc', seccion: 'redactar', doc: 'HLRA' },
    { vista: 'proyecto', proyectoId: 'a/b c?#', seccion: 'documentos', doc: 'URS-002 &?#' },
    { vista: 'admin', seccion: 'auditoria' }, { vista: 'admin', seccion: 'usuarios' }
  ];
  for (const r of validos) {
    try {
      assert.deepStrictEqual(parseRoute(buildHash(r)), r);
      console.log('OK   ida y vuelta ' + buildHash(r));
    } catch (e) { console.log('FALLA ida y vuelta ' + JSON.stringify(r)); fallos++; }
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
