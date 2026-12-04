// Espera de "servidor de prueba listo" compartida por los arneses de Node. Ver tests/_arranque.py (misma idea y mismo criterio).
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const pw = require('./_playwright.cjs');
const PY = pw.pythonExe();
const ARRANQUE_PY = path.join(__dirname, '_arranque.py');
const esperar = (ms) => new Promise(r => setTimeout(r, ms));

// Espera de "servidor listo para sembrar": el proceso sigue vivo, el log propio ya dijo que armo la base ("Usuarios
// registrados", se imprime antes de abrir el puerto), /health responde y en el puerto escucha SOLO este servidor (y no
// otro de una corrida en paralelo que se quedo con el puerto: en Windows el servidor no falla por eso y /health
// responderia desde el ajeno). Devuelve 'ok', 'ocupado' (hay que reintentar con otro puerto) o lanza con el log.
async function esperarListo(srv, base, port, logPath, tope) {
  const fin = Date.now() + tope;
  let ultimo = 'sin respuesta';
  while (Date.now() < fin) {
    if (srv.exitCode !== null) throw new Error('el servidor de prueba termino antes de estar listo (codigo ' + srv.exitCode + '):\n' + cola(logPath));
    const log = fs.readFileSync(logPath, 'utf8');
    if (/\[startup\] ERROR/.test(log)) throw new Error('el servidor de prueba no pudo armar la base:\n' + cola(logPath));
    if (/Usuarios registrados:/.test(log)) {
      let sano = false;
      try { sano = (await fetch(base + '/health')).ok; } catch (_) {}
      if (sano) {
        let estado = 'nadie';
        try { estado = execFileSync(PY, [ARRANQUE_PY, String(srv.pid), String(port)], { encoding: 'utf8', timeout: 20000 }).trim(); } catch (_) { estado = 'sin_netstat'; }
        if (estado === 'propio' || estado === 'sin_netstat') return 'ok';
        if (estado === 'compartido' || estado === 'ajeno') return 'ocupado';
        ultimo = 'el servidor todavia no abrio el puerto';
      } else ultimo = '/health sin respuesta';
    } else ultimo = 'la base todavia no esta armada (el log no dice "Usuarios registrados")';
    await esperar(200);
  }
  throw new Error('el servidor de prueba no estuvo listo en ' + Math.round(tope / 1000) + ' s (' + ultimo + '):\n' + cola(logPath));
}
function cola(logPath) { try { return fs.readFileSync(logPath, 'utf8').slice(-1500); } catch (_) { return '(sin log)'; } }

// Para los arneses que no reintentan: true si esta listo; si otro servidor se quedo con el puerto, falla con un mensaje claro.
async function listoOFalla(srv, base, port, logPath, tope) {
  const r = await esperarListo(srv, base, port, logPath, tope || 60000);
  if (r !== 'ok') throw new Error('el puerto ' + port + ' lo comparte otro servidor (corrida en paralelo): reintentar la prueba');
  return true;
}

module.exports = { esperarListo, listoOFalla };
