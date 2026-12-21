/* Modo incrustado de la pagina clasica.
   - SVNav.toTop(url): navega la ventana de mas arriba (si es del mismo origen). Siempre definido.
   - Con ?embed=1: oculta cabecera/toolbar/splash y expone window.SVLegacy para el marco nuevo. */
(function () {
  'use strict';

  var SVNav = window.SVNav = window.SVNav || {};
  SVNav.toTop = function (url) {
    var destino = window;
    try {
      if (window.top && window.top !== window && window.top.location.origin === window.location.origin) {
        destino = window.top;
      }
    } catch (_) { destino = window; }
    destino.location.replace(url);
  };

  // SVVista: ¿la clasica esta a la vista? Pestana visible y, si va dentro del marco, con su iframe mostrado (un iframe
  // con display:none conserva su tamano, asi que se mira el propio iframe y un IntersectionObserver). Los sondeos
  // periodicos se pausan mientras no lo esta (visible()) y vuelven con una consulta inmediata (alVolver) al mostrarse.
  // No depende de que el marco avise: lo deduce la propia pagina.
  var SVVista = window.SVVista = window.SVVista || {};
  var _alVolver = [];
  var _estabaVisible = true;
  var _ioVisible = true;
  var _enMarco = false;
  try { _enMarco = window.self !== window.top; } catch (_) { _enMarco = true; }
  SVVista.visible = function () {
    try {
      if (document.visibilityState === 'hidden') return false;
      if (_enMarco) {
        if (!_ioVisible) return false;
        var fe = window.frameElement;   // mismo origen: se ve si el iframe esta mostrado
        if (fe && fe.getClientRects().length === 0) return false;
      }
    } catch (_) {}
    return true;
  };
  SVVista.alVolver = function (f) { if (typeof f === 'function') _alVolver.push(f); };
  function _revisarVista() {
    var ahora = SVVista.visible();
    if (ahora && !_estabaVisible) {
      _alVolver.slice().forEach(function (f) { try { f(); } catch (_) {} });
    }
    _estabaVisible = ahora;
  }
  _estabaVisible = SVVista.visible();
  document.addEventListener('visibilitychange', _revisarVista);
  window.addEventListener('pageshow', _revisarVista);
  if (_enMarco && typeof IntersectionObserver === 'function') {
    try {
      new IntersectionObserver(function (es) {
        _ioVisible = !!es[es.length - 1].isIntersecting;
        _revisarVista();
      }).observe(document.documentElement);
    } catch (_) {}
  }

  var embebido = false;
  try { embebido = new URLSearchParams(window.location.search).get('embed') === '1'; } catch (_) {}
  if (!embebido) return;

  document.documentElement.classList.add('sv-embed');
  var estilo = document.createElement('style');
  estilo.textContent =
    ':root.sv-embed{--h-header:0px;--h-toolbar:0px;--h-body:100vh;}' +
    '.sv-embed .app-header,.sv-embed .app-toolbar,.sv-embed #splashScreen{display:none!important;}' +
    // El aviso de inactividad lo muestra el marco (una sola vez); la logica de cierre de la clasica sigue activa.
    '.sv-embed #_idleWarnToast{display:none!important;}' +
    // El proyecto lo elige el marco: la clasica no ofrece el aviso "el servidor tiene el proyecto...".
    '.sv-embed #_serverSyncBanner{display:none!important;}';
  document.head.appendChild(estilo);

  function texto(el) {
    return (el.textContent || '').replace(/\s+/g, ' ').trim();
  }

  var CANDIDATOS = 'button, a, label, [onclick], [role="menuitem"]';

  function esAccion(el) {
    if (el.tagName === 'LABEL') return !!el.id || !!el.querySelector('input[type="file"]');
    return true;
  }

  function elementos() {
    var salida = [];
    // initSplitButtons mueve los desplegables al body: no estan dentro de .app-toolbar en ejecucion.
    var menus = document.querySelectorAll('.tb-dropdown');
    for (var i = 0; i < menus.length; i++) {
      var menu = menus[i];
      var todos = Array.prototype.slice.call(menu.querySelectorAll(CANDIDATOS)).filter(esAccion);
      var otros = 0;
      var indiceBA = 0; // indice entre button/a: mantiene estables las keys historicas "<menu>:<n>"
      for (var j = 0; j < todos.length; j++) {
        var el = todos[j];
        var propio = el.matches('button, a');
        var n = propio ? indiceBA++ : -1;
        // un elemento dentro de otra accion (p. ej. un button dentro de un label) cuenta una sola vez
        var contenedor = el.parentElement && el.parentElement.closest(CANDIDATOS);
        if (contenedor && menu.contains(contenedor) && todos.indexOf(contenedor) !== -1) continue;
        var key = el.id ? el.id : (menu.id + ':' + (propio ? n : 'x' + (otros++)));
        salida.push({ key: key, menu: menu.id, label: texto(el) || el.getAttribute('title') || '', el: el });
      }
    }
    return salida;
  }

  function proyectoActivo() {
    try {
      var VS = window.ValidationSuite;
      return (VS && VS.projects && VS.projects.getActiveId && VS.projects.getActiveId()) || null;
    } catch (_) { return null; }
  }


  // ---- Secciones del marco ----
  // El marco le dice a la clasica en que seccion esta (SVLegacy.setSection). La clasica es una sola pantalla
  // (arbol de pruebas + zona de ejecucion + ventanas); en cada seccion se muestra solo lo propio:
  //  - 'ventana': la ventana de la seccion, que pasa a ocupar el area como una pagina (ver css/tema/incrustada.css).
  //  - 'abierta': como saber si esa ventana esta abierta; 'abrir': accion (key de listActions) que la abre.
  //  - 'mensaje' / 'boton': texto y boton del estado vacio (ventana cerrada o seccion sin ventana).
  // Ejecucion es la unica que muestra el arbol y la zona de trabajo.
  var SECCIONES = {
    ejecucion: null,
    gestionar: { ventana: '#modalProyectos', abrir: 'btnSuiteProyectos', mensaje: 'La suite de proyectos está cerrada.', boton: 'Abrir la suite de proyectos' },
    trazabilidad: { ventana: '#anaModal', abrir: 'dropSuiteDoc:39', mensaje: 'El análisis de trazabilidad está cerrado.', boton: 'Abrir trazabilidad' },
    libro: { ventana: '#modalDossier', abrir: 'dropSuiteDoc:26', mensaje: 'El dossier en vivo está cerrado.', boton: 'Abrir el dossier en vivo' },
    auditoria: { ventana: '#auditTrailViewerModal', abrir: 'dropSuiteAdmin:0', mensaje: 'El audit trail está cerrado.', boton: 'Abrir el audit trail' },
    'admin-auditoria-local': { ventana: '#auditTrailViewerModal', abrir: 'dropSuiteAdmin:0', mensaje: 'El registro local está cerrado.', boton: 'Abrir el registro local' },
    'admin-configuracion': { ventana: '#sysInfoPanel.open', abrir: 'dropSuiteAdmin:1', mensaje: 'El contexto del sistema está cerrado.', boton: 'Abrir el contexto del sistema' },
    documentos: { ventana: '#modalValidationSuite', abrir: null, mensaje: 'No hay ningún documento abierto en el editor. Elegí uno de la lista o abrí el editor con los botones de arriba.', boton: 'Abrir el editor', abrirBoton: 'dropSuiteDoc:8', auto: false },
    firmas: { ventana: null, mensaje: 'Las firmas de cada documento se gestionan desde su ficha en Documentos.' },
    planillas: { ventana: null, mensaje: 'Elegí una herramienta de planillas con los botones de arriba.' }
  };

  var seccionActual = null;
  var vacia = null;
  var reloj = null;
  var graciaHasta = 0; // mientras se abre sola la ventana de la seccion no se muestra el estado vacio

  function claveSegura(clave) {
    return String(clave || '').toLowerCase().replace(/[^a-z0-9-]+/g, '-');
  }

  function ventanaAbierta(def) {
    if (!def || !def.ventana) return false;
    var e = document.querySelector(def.ventana);
    if (!e) return false;
    var cs = window.getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden';
  }

  // Cierra toda ventana o panel que haya quedado abierto. Usa el cierre propio de cada una (los datos del editor
  // y de los formularios no se descartan: cerrarlas solo las oculta) y, si queda alguna, la oculta.
  function cerrarTodo() {
    var intentar = function (f) { try { f(); } catch (_) {} };
    intentar(function () { if (typeof window.closeProjectsModal === 'function') window.closeProjectsModal(); });
    intentar(function () { if (typeof window.closeDossierPanel === 'function') window.closeDossierPanel(); });
    intentar(function () { if (typeof window.closeComparisonMatrix === 'function') window.closeComparisonMatrix(); });
    intentar(function () { if (typeof window.closeValidationSuite === 'function') window.closeValidationSuite(); });
    intentar(function () { var a = document.getElementById('auditTrailViewerModal'); if (a) a.remove(); });
    intentar(function () { var c = document.getElementById('customModal'); if (c) c.remove(); });
    intentar(function () { var p = document.getElementById('sysInfoPanel'); if (p) p.classList.remove('open'); });
    intentar(function () {
      var resto = document.querySelectorAll('[id^="modal"]');
      for (var i = 0; i < resto.length; i++) {
        var e = resto[i];
        if (e.parentElement !== document.body) continue;
        if (window.getComputedStyle(e).display !== 'none') e.style.display = 'none';
      }
    });
    actualizarVacia();
  }

  function crearVacia() {
    if (vacia || !document.body) return;
    vacia = document.createElement('div');
    vacia.id = 'svSecVacia';
    vacia.setAttribute('role', 'status');
    var texto = document.createElement('p');
    texto.className = 'sv-sec-vacia__texto';
    var boton = document.createElement('button');
    boton.type = 'button';
    boton.className = 'sv-sec-vacia__boton';
    boton.addEventListener('click', function () {
      var def = SECCIONES[seccionActual];
      var clave = def && (def.abrirBoton || def.abrir);
      if (clave) window.SVLegacy.runAction(clave);
      setTimeout(actualizarVacia, 50);
    });
    vacia.appendChild(texto);
    vacia.appendChild(boton);
    document.body.appendChild(vacia);
  }

  function actualizarVacia() {
    var raiz = document.documentElement;
    var def = seccionActual ? SECCIONES[seccionActual] : null;
    if (!def) { raiz.classList.remove('sv-sec-vacia'); return; }
    crearVacia();
    if (!vacia) return;
    var abierta = ventanaAbierta(def);
    if (abierta) graciaHasta = 0; // ya se abrio: si ahora se cierra, corresponde el estado vacio
    var sinVentana = !def.ventana || (!abierta && Date.now() > graciaHasta);
    // Este repaso corre cada 400 ms: se escribe solo si el valor cambio (escribir textContent siempre invalida el layout).
    var texto = vacia.querySelector('.sv-sec-vacia__texto');
    if (texto.textContent !== (def.mensaje || '')) texto.textContent = def.mensaje || '';
    var boton = vacia.querySelector('.sv-sec-vacia__boton');
    if (boton.textContent !== (def.boton || '')) boton.textContent = def.boton || '';
    boton.hidden = !(def.boton && (def.abrirBoton || def.abrir));
    raiz.classList.toggle('sv-sec-vacia', sinVentana);
  }

  function fijarSeccion(clave) {
    var nueva = claveSegura(clave);
    var raiz = document.documentElement;
    var cambio = nueva !== seccionActual;
    Array.prototype.slice.call(raiz.classList).forEach(function (c) {
      if (c.indexOf('sv-sec-') === 0 && c !== 'sv-sec-vacia') raiz.classList.remove(c);
    });
    if (cambio) { graciaHasta = 0; cerrarTodo(); }
    seccionActual = nueva || null;
    if (nueva) raiz.classList.add('sv-sec-' + nueva);
    raiz.classList.toggle('sv-sec-pagina', !!(nueva && SECCIONES[nueva]));
    raiz.classList.toggle('sv-sec-ejecucion', nueva === 'ejecucion');
    var def = SECCIONES[nueva];
    if (def && def.ventana && def.abrir && def.auto !== false && cambio) { graciaHasta = Date.now() + 3000; window.SVLegacy.runAction(def.abrir); }
    actualizarVacia();
    clearInterval(reloj);
    if (def) reloj = setInterval(actualizarVacia, 400);
    return true;
  }

  window.SVLegacy = {
    listActions: function () {
      return elementos().map(function (a) { return { key: a.key, menu: a.menu, label: a.label }; });
    },
    runAction: function (key) {
      var lista = elementos();
      for (var i = 0; i < lista.length; i++) {
        if (lista[i].key === key) { lista[i].el.click(); return true; }
      }
      return false;
    },
    // Seccion del marco en la que esta la clasica (ver SECCIONES). Cierra las ventanas de la seccion anterior.
    setSection: fijarSeccion,
    closeAll: cerrarTodo,
    // Vuelve a leer la ficha del proyecto (proveedor y versión del formulario son su espejo): el marco lo pide al mostrar la clásica.
    refrescarFicha: function () {
      try { var E = window.SVFichaEspejo && window.SVFichaEspejo.activo; if (E) return E.traer(); } catch (_) {}
      return null;
    },
    activeProjectId: proyectoActivo,
    // Promesa con el nombre del proyecto activo (de IndexedDB) o null.
    activeProjectName: function () {
      try {
        var VS = window.ValidationSuite;
        if (!VS || !VS.projects || !VS.projects.getActive) return Promise.resolve(null);
        return Promise.resolve(VS.projects.getActive()).then(function (p) {
          var nombre = p && (p.name || p.projectName || p.nombre);
          return nombre ? String(nombre) : null;
        }, function () { return null; });
      } catch (_) { return Promise.resolve(null); }
    },
    // Misma limpieza local que handleLogout de auth-ui.js (el POST /auth/logout lo hace el marco).
    logoutLocal: function () {
      try {
        var VS = window.ValidationSuite;
        if (VS && VS.auth && VS.auth.logout) VS.auth.logout();
      } catch (_) {}
    },
    // Abre un documento del proyecto activo en el editor + preview. Promesa: { ok: true } o { ok: false, reason }.
    openDocument: function (opts) {
      if (typeof window.vsOpenProjectDocument !== 'function') {
        return Promise.resolve({ ok: false, reason: 'editor_no_disponible' });
      }
      return Promise.resolve(window.vsOpenProjectDocument(opts)).catch(function () {
        return { ok: false, reason: 'error' };
      });
    },
    switchProject: function (id) {
      var VS = window.ValidationSuite;
      if (!VS || !VS.projects || !VS.projects.switchTo) {
        return Promise.reject(new Error('Gestor de proyectos no disponible'));
      }
      return Promise.resolve(VS.projects.switchTo(id));
    }
  };

  function avisarListo() {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ sv: 'legacy-ready', projectId: proyectoActivo() }, window.location.origin);
      }
    } catch (_) {}
  }
  // Actividad del usuario dentro del iframe -> marco (1 mensaje cada 5 s) para su temporizador de inactividad.
  var ultimoAviso = 0;
  ['mousemove', 'keydown', 'mousedown', 'click', 'scroll', 'touchstart'].forEach(function (ev) {
    document.addEventListener(ev, function (e) {
      if (!e.isTrusted) return; // los eventos que genera el propio marco no rebotan
      var ahora = Date.now();
      if (ahora - ultimoAviso < 5000) return;
      ultimoAviso = ahora;
      try {
        if (window.parent && window.parent !== window) window.parent.postMessage({ sv: 'actividad' }, window.location.origin);
      } catch (_) {}
    }, { passive: true, capture: true });
  });
  // Actividad en el marco -> se simula un evento de los que escucha el temporizador clasico.
  window.addEventListener('message', function (e) {
    if (e.origin !== window.location.origin || e.source !== window.parent) return;
    if (!e.data || e.data.sv !== 'actividad') return;
    document.dispatchEvent(new Event('mousemove'));
  });

  // La clasica termina de enlazar sus botones despues del evento load (initUI es asincrono); initSplitButtons es el
  // ultimo paso que mueve los desplegables fuera de la toolbar. Recien ahi runAction() es confiable.
  function iniciada() {
    return !document.querySelector('.app-toolbar .tb-dropdown');
  }
  function cuandoIniciada() {
    var desde = Date.now();
    (function revisar() {
      if (iniciada() || Date.now() - desde > 60000) avisarListo();
      else setTimeout(revisar, 100);
    })();
  }
  if (document.readyState === 'complete') cuandoIniciada();
  else window.addEventListener('load', cuandoIniciada);
})();
