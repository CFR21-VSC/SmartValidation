/* Lector: conversion de un PDF a texto en el navegador (pdf.js a demanda).
   El PDF nunca sale del navegador: solo el texto extraido sale de aca (lo envia la pantalla del lector).
   Nada del contenido del PDF va a la consola, al almacenamiento ni a los mensajes de error (los errores llevan codigos).
   Las funciones puras se declaran con `function nombre(...)` sin constantes externas para poder probarlas aisladas. */
(function () {
  'use strict';

  var VERSION_PDFJS = '3.11.174';
  var MAX_BYTES_DEFECTO = 50 * 1024 * 1024;
  var MAX_MARCADORES = 2000;
  var MAX_NIVEL_MARCADOR = 2;      // niveles 0-based 0..2 (hasta el nivel 3)
  var MAX_TITULO_MARCADOR = 300;
  var MAX_NODOS_VISITADOS = 20000;

  function limitesPorDefecto() {
    return { max_paginas: 2000, max_car_pagina: 20000, max_car_total: 2000000, max_lineas_pagina: 1000, max_car_linea: 2000 };
  }

  function mensajeDeConversion(codigo) {
    var m = {
      demasiado_grande: 'El PDF supera los 50 MB.',
      no_es_pdf: 'El archivo no es un PDF.',
      protegido: 'El PDF tiene contraseña. Pedí una copia sin contraseña.',
      ilegible: 'No se pudo leer el PDF. Probá con otra copia.',
      escaneado: 'Este PDF parece escaneado. Pedí el original con texto.',
      alfabeto_no_soportado: 'El manual está en un alfabeto que el lector todavía no procesa.',
      demasiado_texto: 'El manual tiene más texto del que se puede procesar.',
      biblioteca: 'No se pudo cargar el lector de PDF. Recargá la página.'
    };
    return Object.prototype.hasOwnProperty.call(m, codigo) ? m[codigo] : m.ilegible;
  }

  function empiezaComoPdf(u8) {
    if (!u8 || u8.length < 5) return false;
    return u8[0] === 0x25 && u8[1] === 0x50 && u8[2] === 0x44 && u8[3] === 0x46 && u8[4] === 0x2d;
  }

  function paginaConTexto(lineas) {
    var n = 0;
    for (var i = 0; i < lineas.length; i++) {
      var t = String(lineas[i].t || '').replace(/\s+/g, '');
      n += t.length;
      if (n >= 20) return true;
    }
    return n >= 20;
  }

  function esEscaneado(paginas) {
    if (!paginas || paginas.length === 0) return true;
    var con = 0;
    for (var i = 0; i < paginas.length; i++) if (paginaConTexto(paginas[i].lineas)) con++;
    return con * 100 < paginas.length * 80;
  }

  // Mismos rangos y proporcion que agentes/lector_entrada.py (_RANGOS_CJK, PROPORCION_MAX_CJK): sobre los caracteres no
  // blancos de las lineas ya normalizadas; mas del 20 % -> el servidor respondera 422 alfabeto_no_soportado.
  function proporcionCjk(paginas) {
    var R = [[0x1100, 0x11FF], [0x2E80, 0x2FDF], [0x3040, 0x30FF], [0x3130, 0x318F], [0x31F0, 0x31FF], [0x3400, 0x4DBF],
             [0x4E00, 0x9FFF], [0xA960, 0xA97F], [0xAC00, 0xD7FF], [0xF900, 0xFAFF], [0xFF66, 0xFF9F], [0x20000, 0x2FA1F]];
    var noBlancos = 0, cjk = 0;
    for (var i = 0; i < paginas.length; i++) {
      var lineas = paginas[i].lineas;
      for (var j = 0; j < lineas.length; j++) {
        var t = String(lineas[j].t || '');
        for (var k = 0; k < t.length; k++) {
          var c = t.codePointAt(k);
          if (c > 0xFFFF) k++;
          if (c === 0x20) continue;
          noBlancos++;
          if (c < 0x1100) continue;
          for (var r = 0; r < R.length; r++) if (c >= R[r][0] && c <= R[r][1]) { cjk++; break; }
        }
      }
    }
    return { cjk: cjk, noBlancos: noBlancos };
  }

  function esAlfabetoNoSoportado(paginas) {
    var p = proporcionCjk(paginas);
    return p.noBlancos > 0 && p.cjk * 5 > p.noBlancos;
  }

  function excedeTopes(paginas, limites) {
    var L = limites || {};
    var maxPag = L.max_car_pagina || 20000, maxTotal = L.max_car_total || 2000000, maxLineas = L.max_lineas_pagina || 1000;
    var total = 0;
    for (var i = 0; i < paginas.length; i++) {
      var lineas = paginas[i].lineas, enPagina = 0;
      if (lineas.length > maxLineas) return { pagina: paginas[i].n };
      for (var j = 0; j < lineas.length; j++) enPagina += String(lineas[j].t).length;
      if (enPagina > maxPag) return { pagina: paginas[i].n };
      total += enPagina;
    }
    if (total > maxTotal) return { total: true };
    return null;
  }

  function lineasDePagina(items) {
    var MAX_LINEA = 2000;
    // Parte un texto en trozos de a lo sumo `max` caracteres, cortando en espacios (sin perder texto).
    function partirTexto(texto, max) {
      var salida = [], resto = texto;
      while (resto.length > max) {
        var corte = resto.lastIndexOf(' ', max);
        if (corte <= 0) { salida.push(resto.slice(0, max)); resto = resto.slice(max); }
        else { salida.push(resto.slice(0, corte)); resto = resto.slice(corte + 1); }
      }
      if (resto.length) salida.push(resto);
      return salida;
    }
    var lista = [];
    for (var i = 0; i < (items || []).length; i++) {
      var it = items[i];
      if (!it || typeof it.str !== 'string' || !/\S/.test(it.str)) continue;
      var tr = it.transform || [];
      var x = Number(tr[4]), y = Number(tr[5]);
      var h = Math.abs(Number(tr[3])) || Number(it.height) || 0;
      if (!isFinite(x) || !isFinite(y)) continue;
      if (!isFinite(h) || h < 1) h = 1;
      if (h > 1000) h = 1000;
      var w = Number(it.width);
      lista.push({ s: it.str, x: x, y: y, h: h, w: isFinite(w) ? w : 0 });
    }
    lista.sort(function (a, b) { return b.y - a.y; });
    var grupos = [];
    for (var k = 0; k < lista.length; k++) {
      var g = grupos.length ? grupos[grupos.length - 1] : null;
      if (g && Math.abs(lista[k].y - g.y) <= Math.max(2, 0.5 * g.h)) {
        g.items.push(lista[k]);
        if (lista[k].h > g.h) g.h = lista[k].h;
      } else {
        grupos.push({ y: lista[k].y, h: lista[k].h, items: [lista[k]] });
      }
    }
    var lineas = [];
    for (var m = 0; m < grupos.length; m++) {
      var gr = grupos[m];
      gr.items.sort(function (a, b) { return a.x - b.x; });
      var texto = '', ant = null;
      for (var n = 0; n < gr.items.length; n++) {
        var cur = gr.items[n];
        if (ant) {
          var hueco = cur.x - (ant.x + ant.w);
          var conEspacio = /\s$/.test(ant.s) || /^\s/.test(cur.s);
          if (hueco > 0.15 * gr.h && !conEspacio) texto += ' ';
        }
        texto += cur.s;
        ant = cur;
      }
      // mismos pasos y orden que el servidor: Cf y sustitutos sueltos fuera, controles a espacio, NFKC, colapsar y recortar
      texto = texto.replace(/[\p{Cf}\p{Cs}]/gu, '').replace(/\p{Cc}/gu, ' ').normalize('NFKC');
      texto = texto.replace(/\s+/g, ' ').trim();
      if (!texto) continue;
      var h1 = Math.round(gr.h * 10) / 10;
      if (h1 < 1) h1 = 1;
      var trozos = texto.length > MAX_LINEA ? partirTexto(texto, MAX_LINEA) : [texto];
      for (var q = 0; q < trozos.length; q++) lineas.push({ t: trozos[q], h: h1 });
    }
    return lineas;
  }

  function errorDeConversion(codigo) {
    var e = new Error(codigo);
    e.codigo = codigo;
    return e;
  }

  var promesaBiblioteca = null;

  function cargarBiblioteca() {
    if (promesaBiblioteca) return promesaBiblioteca;
    promesaBiblioteca = new Promise(function (resolver, rechazar) {
      var falla = function () { promesaBiblioteca = null; rechazar(errorDeConversion('biblioteca')); };
      var listo = function () {
        var lib = window.pdfjsLib;
        if (!lib || lib.version !== VERSION_PDFJS) { if (s && s.parentNode) s.parentNode.removeChild(s); return falla(); }
        fetch('lib/pdf.worker.min.js?v=' + VERSION_PDFJS, { credentials: 'same-origin' }).then(function (r) {
          if (!r.ok) throw new Error('worker');
          return r.text();
        }).then(function (texto) {
          lib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(new Blob([texto], { type: 'text/javascript' }));
          resolver(lib);
        }).catch(falla);
      };
      var s = null;
      if (window.pdfjsLib) return listo();
      s = document.createElement('script');
      s.src = 'lib/pdf.min.js?v=' + VERSION_PDFJS;
      s.addEventListener('load', listo);
      s.addEventListener('error', function () { if (s.parentNode) s.parentNode.removeChild(s); falla(); });
      document.head.appendChild(s);
    });
    return promesaBiblioteca;
  }

  async function paginaDeDestino(doc, dest) {
    try {
      var d = typeof dest === 'string' ? await doc.getDestination(dest) : dest;
      if (!Array.isArray(d) || !d.length) return null;
      var idx = typeof d[0] === 'number' ? d[0] : await doc.getPageIndex(d[0]);
      return typeof idx === 'number' && idx >= 0 ? idx + 1 : null;
    } catch (e) {
      return null;
    }
  }

  async function leerMarcadores(doc, numPaginas) {
    var salida = [];
    var arbol;
    try { arbol = await doc.getOutline(); } catch (e) { return salida; }
    if (!Array.isArray(arbol)) return salida;
    var pila = [];
    for (var i = arbol.length - 1; i >= 0; i--) pila.push({ nodo: arbol[i], nivel: 0 });
    var visitados = 0;
    while (pila.length && salida.length < MAX_MARCADORES && visitados < MAX_NODOS_VISITADOS) {
      var actual = pila.pop(), nodo = actual.nodo;
      visitados++;
      var titulo = String((nodo && nodo.title) || '').replace(/[\p{Cf}\p{Cs}]/gu, '').replace(/\p{Cc}/gu, ' ').normalize('NFKC').replace(/\s+/g, ' ').trim().slice(0, MAX_TITULO_MARCADOR).trim();
      var pagina = titulo ? await paginaDeDestino(doc, nodo.dest) : null;
      if (titulo && pagina && pagina >= 1 && pagina <= numPaginas) {
        salida.push({ titulo: titulo, pagina: pagina, nivel: Math.min(9, Math.max(0, actual.nivel)) });
      }
      if (nodo && Array.isArray(nodo.items) && actual.nivel < MAX_NIVEL_MARCADOR) {
        for (var j = nodo.items.length - 1; j >= 0; j--) pila.push({ nodo: nodo.items[j], nivel: actual.nivel + 1 });
      }
    }
    return salida;
  }

  async function convertir(file, opciones) {
    var o = opciones || {};
    var maxBytes = o.maxBytes || MAX_BYTES_DEFECTO;
    var limites = Object.assign(limitesPorDefecto(), o.limites || {});
    var alAvance = typeof o.alAvance === 'function' ? o.alAvance : function () {};

    if (!file || file.size > maxBytes) throw errorDeConversion('demasiado_grande');
    var bytes;
    try { bytes = new Uint8Array(await file.arrayBuffer()); } catch (e) { throw errorDeConversion('ilegible'); }
    if (!empiezaComoPdf(bytes)) throw errorDeConversion('no_es_pdf');
    var huella = await window.VS.Storage.sha256Bytes(bytes);   // antes de entregar los bytes a pdf.js (puede transferirlos)
    await cargarBiblioteca();
    var lib = window.pdfjsLib;      // se lee de la global en cada conversion (la version ya quedo verificada al cargar)

    var doc;
    var tarea = null;
    try {
      tarea = lib.getDocument({ data: bytes, isEvalSupported: false, disableFontFace: true, useSystemFonts: false, verbosity: 0 });
      doc = await tarea.promise;
    } catch (e) {
      try { if (tarea) await tarea.destroy(); } catch (e2) { /* ya liberada */ }   // si no, queda un worker vivo por intento fallido
      throw errorDeConversion(e && e.name === 'PasswordException' ? 'protegido' : 'ilegible');
    }
    try {
      var numPaginas = doc.numPages;
      if (numPaginas > limites.max_paginas) throw errorDeConversion('demasiado_texto');
      var paginas = [], acumulado = 0;
      for (var n = 1; n <= numPaginas; n++) {
        var lineas;
        try {
          var pag = await doc.getPage(n);
          var contenido = await pag.getTextContent();
          lineas = lineasDePagina(contenido.items);
          if (typeof pag.cleanup === 'function') pag.cleanup();
        } catch (e) {
          throw errorDeConversion('ilegible');
        }
        for (var i = 0; i < lineas.length; i++) acumulado += lineas[i].t.length;
        if (acumulado > limites.max_car_total) throw errorDeConversion('demasiado_texto');
        paginas.push({ n: n, lineas: lineas });
        alAvance(n, numPaginas);
      }
      if (esEscaneado(paginas)) throw errorDeConversion('escaneado');
      if (excedeTopes(paginas, limites)) throw errorDeConversion('demasiado_texto');
      if (esAlfabetoNoSoportado(paginas)) throw errorDeConversion('alfabeto_no_soportado');
      var marcadores = await leerMarcadores(doc, numPaginas);
      return { nombre: file.name, tamano: file.size, huella: huella, numPaginas: numPaginas, paginas: paginas, marcadores: marcadores };
    } finally {
      try { await doc.destroy(); } catch (e) { /* ya liberado */ }
    }
  }

  window.LectorPdf = {
    VERSION_PDFJS: VERSION_PDFJS,
    cargarBiblioteca: cargarBiblioteca,
    convertir: convertir,
    mensajeDeConversion: mensajeDeConversion
  };
})();
