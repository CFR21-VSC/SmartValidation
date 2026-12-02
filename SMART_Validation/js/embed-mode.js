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

  var embebido = false;
  try { embebido = new URLSearchParams(window.location.search).get('embed') === '1'; } catch (_) {}
  if (!embebido) return;

  document.documentElement.classList.add('sv-embed');
  var estilo = document.createElement('style');
  estilo.textContent =
    ':root.sv-embed{--h-header:0px;--h-toolbar:0px;--h-body:100vh;}' +
    '.sv-embed .app-header,.sv-embed .app-toolbar,.sv-embed #splashScreen{display:none!important;}' +
    // El aviso de inactividad lo muestra el marco (una sola vez); la logica de cierre de la clasica sigue activa.
    '.sv-embed #_idleWarnToast{display:none!important;}';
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
