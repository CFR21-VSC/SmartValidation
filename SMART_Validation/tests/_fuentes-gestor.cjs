// Texto de la pantalla clasica ("el gestor") para las pruebas que la leen como fuente.
// El gestor vive en js/logica-modular.js y, a medida que se ordena (etapa 2), tambien en js/gestor/*.js. Esto
// devuelve todo junto, en el orden en que index.html carga los scripts (logica-modular.js primero, despues los
// de js/gestor/ tal como aparecen en index.html; los que no esten en index.html van al final, ordenados por nombre).
const fs = require('fs');
const path = require('path');

const SV = path.resolve(__dirname, '..');

function scriptsDelGestor() {
  const html = fs.readFileSync(path.join(SV, 'index.html'), 'utf8');
  const enIndex = [];
  const re = /<script\s+src="(js\/(?:logica-modular|gestor\/[^"?]+)\.js)(?:\?[^"]*)?"/g;
  let m;
  while ((m = re.exec(html))) enIndex.push(m[1]);
  const dir = path.join(SV, 'js', 'gestor');
  const enDisco = fs.existsSync(dir)
    ? fs.readdirSync(dir).filter((f) => f.endsWith('.js')).sort().map((f) => 'js/gestor/' + f)
    : [];
  const resto = enDisco.filter((f) => !enIndex.includes(f));
  const lista = enIndex.includes('js/logica-modular.js') ? enIndex : ['js/logica-modular.js'].concat(enIndex);
  return lista.concat(resto);
}

// Archivos del gestor (rutas relativas a SMART_Validation/), en orden de carga.
function archivosGestor() { return scriptsDelGestor(); }

// Todo el texto del gestor junto.
function fuenteGestor() {
  return scriptsDelGestor().map((r) => fs.readFileSync(path.join(SV, r), 'utf8')).join('\n');
}

module.exports = { archivosGestor, fuenteGestor };
