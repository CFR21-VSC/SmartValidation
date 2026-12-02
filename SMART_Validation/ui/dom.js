// Constructor de nodos. Los hijos de tipo texto se agregan siempre como nodos de texto, nunca como marcado.
export function el(tag, attrs, ...hijos) {
  const nodo = document.createElement(tag);
  if (attrs) {
    for (const [clave, valor] of Object.entries(attrs)) {
      if (valor === null || valor === undefined || valor === false) continue;
      if (clave === 'class') nodo.className = valor;
      else if (clave === 'on') {
        for (const [evento, fn] of Object.entries(valor)) nodo.addEventListener(evento, fn);
      } else if (clave === 'dataset') {
        for (const [k, v] of Object.entries(valor)) nodo.dataset[k] = String(v);
      } else if (clave === 'hidden') nodo.hidden = true;
      else if (/^on/i.test(clave) || clave === 'style') {
        throw new Error('Atributo no permitido: ' + clave);
      } else if (clave === 'href' && /^\s*(javascript|data):/i.test(String(valor))) {
        continue;
      } else nodo.setAttribute(clave, valor === true ? '' : String(valor));
    }
  }
  agregar(nodo, hijos);
  return nodo;
}

function agregar(padre, hijos) {
  for (const h of hijos) {
    if (h === null || h === undefined || h === false) continue;
    if (Array.isArray(h)) agregar(padre, h);
    else if (h instanceof Node) padre.appendChild(h);
    else padre.appendChild(document.createTextNode(String(h)));
  }
}

export function vaciar(nodo) {
  while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
}
