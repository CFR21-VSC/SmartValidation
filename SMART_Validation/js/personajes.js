// Personajes de los agentes (Gampi, Reedi, Mapi, Requi, Riski). UNA sola fuente para las dos interfaces:
//  - los dibujos son archivos estaticos en img/personajes/ (un .svg completo y otro compacto por agente);
//  - este archivo arma el elemento y lo expone como global (`window.Personajes`, pagina clasica) y como
//    `module.exports` (pruebas). El marco nuevo (ui/, modulos ES) lo carga con `import '/js/personajes.js'` y usa el global.
// Sin innerHTML ni estilos en linea (CSP): el tamano sale de las clases de css/personajes.css.
(function (raiz) {
    'use strict';
    var AGENTES = { gampi: 'Gampi', reedi: 'Reedi', mapi: 'Mapi', requi: 'Requi', riski: 'Riski' };
    // chico: encabezado plegado (usa la variante compacta); mediano: junto a la conversacion; grande: estados vacios.
    var TAMANOS = { chico: { px: 36, archivo: '-chico' }, mediano: { px: 88, archivo: '' }, grande: { px: 160, archivo: '' } };

    function ruta(id, tamano) { return API.base + id + TAMANOS[tamano].archivo + '.svg'; }

    /**
     * Arma el personaje: <span class="pj pj-<tamano>"><img alt="Nombre"> [<span class="pj-puntos">…]</span>.
     * opciones.decorativo: alt vacio y aria-hidden (cuando el nombre ya esta al lado en texto).
     * opciones.pensando: agrega los tres puntitos (solo se muestran en el mediano) y la clase pj-pensando.
     */
    function crear(id, tamano, opciones) {
        if (!AGENTES[id]) throw new Error('personaje desconocido');
        if (!TAMANOS[tamano]) throw new Error('tamano desconocido');
        var o = opciones || {};
        var doc = raiz.document;
        var caja = doc.createElement('span');
        caja.className = 'pj pj-' + tamano + ' pj-' + id;
        var img = doc.createElement('img');
        img.className = 'pj-img';
        img.src = ruta(id, tamano);
        img.width = TAMANOS[tamano].px;
        img.height = Math.round(TAMANOS[tamano].px * (tamano === 'chico' ? 1 : 1.25));
        img.alt = o.decorativo ? '' : AGENTES[id];
        img.decoding = 'async';
        img.draggable = false;
        if (o.decorativo) caja.setAttribute('aria-hidden', 'true');
        caja.appendChild(img);
        var puntos = doc.createElement('span');
        puntos.className = 'pj-puntos';
        puntos.setAttribute('aria-hidden', 'true');
        for (var i = 0; i < 3; i++) puntos.appendChild(doc.createElement('i'));
        caja.appendChild(puntos);
        pensando(caja, !!o.pensando);
        return caja;
    }

    /** Enciende o apaga el estado «pensando» (puntitos con CSS; sin animacion si la persona pidio menos movimiento). */
    function pensando(caja, si) { caja.classList.toggle('pj-pensando', !!si); }

    var API = { base: '/img/personajes/',   // carpeta de los dibujos (la hoja de muestra, fuera del servidor, la cambia)
        crear: crear, pensando: pensando, ruta: ruta, AGENTES: AGENTES, TAMANOS: TAMANOS };
    if (typeof module !== 'undefined' && module.exports) module.exports = API;
    raiz.Personajes = API;
})(typeof window !== 'undefined' ? window : globalThis);
