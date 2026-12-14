// Prueba del diccionario de acciones de la auditoria (ui/auditoria-comun.js): los eventos del lector tienen texto en castellano.
const path = require('path');
const fs = require('fs');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
(async () => {
  // el modulo no importa nada: se carga desde su texto (el paquete no declara type: module)
  const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'auditoria-comun.js'), 'utf8');
  const M = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  const ESPERADOS = {
    lector_autorizacion: 'Autorizó la lectura de un manual',
    lector_documento_alta: 'Dio de alta un manual del proveedor',
    lector_reduccion: 'Redujo un manual a secciones',
    lector_seleccion: 'Guardó las secciones elegidas de un manual',
    lector_propuesta_reutilizada: 'Reutilizó una propuesta de Reedi ya guardada',
    lector_descripcion_aceptada: 'Aceptó la descripción del sistema propuesta por Reedi',
    lector_lectura_vencida: 'Una lectura de Reedi venció y se cerró como fallida',
    agente_corrida: 'Corrió un agente de IA'
  };
  for (const [clave, texto] of Object.entries(ESPERADOS)) {
    ok(M.esAccionConocida(clave), clave + ' es una accion conocida (sin la leyenda "Acción sin descripción")');
    ok(M.accionLegible(clave) === texto, clave + ' se muestra como "' + texto + '"');
  }
  ok(!M.esAccionConocida('accion_que_no_existe'), 'una accion desconocida sigue sin descripcion');
  process.exit(fallos ? 1 : 0);
})();
