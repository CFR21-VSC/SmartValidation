// Ayudante de pruebas Node: saca el texto de una funcion (por nombre) de un archivo JS clasico, por balance de llaves.
const fs = require('fs');
function extraerFuncion(fuente, nombre) {
  const BS = String.fromCharCode(92);
  const re = new RegExp('(?:async' + BS + 's+)?function' + BS + 's+' + nombre + BS + 's*' + BS + '(');
  const m = re.exec(fuente);
  if (!m) return null;
  let i = fuente.indexOf('{', m.index + m[0].length), nivel = 0, cadena = null;
  for (let k = i; k < fuente.length; k++) {
    const c = fuente[k], ant = fuente[k - 1];
    if (cadena) { if (c === cadena && ant !== BS) cadena = null; continue; }
    if (c === '/' && fuente[k + 1] === '/') { while (k < fuente.length && fuente[k] !== '\n') k++; continue; }
    if (c === '"' || c === "'" || c === '`') { cadena = c; continue; }
    if (c === '{') nivel++;
    else if (c === '}' && --nivel === 0) return fuente.slice(m.index, k + 1);
  }
  return null;
}
function extraerDeArchivo(ruta, nombres) {
  const f = fs.readFileSync(ruta, 'utf8');
  return nombres.map((n) => extraerFuncion(f, n)).filter(Boolean).join('\n');
}
module.exports = { extraerFuncion, extraerDeArchivo };
