/**
 * Confirmación del dictamen de un protocolo por el administrador (dentro de "Exportar PDF").
 *
 * El sistema PROPONE el dictamen (funciones puras de js/pdf-exportacion.js); el administrador lo confirma, o elige otro de los
 * cuatro resultados con un comentario obligatorio. La confirmación se guarda en el servidor (POST .../dictamenes/{protocolo}),
 * que decide el permiso, quién y cuándo. Si después cambian los resultados de las pruebas, la confirmación queda "desactualizada".
 * Todo el texto del servidor y de los datos se muestra con textContent (nunca como HTML).
 */
(function () {
    'use strict';

    var estado = { pid: null, infos: [], confs: null, enviando: false };

    function $(id) { return document.getElementById(id); }

    // Solo para mostrar u ocultar el bloque: el permiso real lo decide el servidor en cada pedido. Sin sesion local (modo
    // desarrollo del servidor) se le pregunta quien es.
    async function esAdministrador() {
        try {
            var s = window.VS && VS.auth && VS.auth.getActiveSession && VS.auth.getActiveSession();
            if (!s) {
                var r = await fetch('/auth/session', { credentials: 'include' });
                s = r.ok ? await r.json() : null;
            }
            return !!s && s.role === 'admin' && s.isSuperadmin !== true;
        } catch (e) { return false; }
    }

    // Estado VIVO de la pantalla (no la copia de disco: puede estar vieja si el navegador no tuvo lugar). Solo si la funcion no
    // esta disponible cae a la copia de disco.
    function sesionLiviana() {
        try {
            var p;
            if (typeof window.estadoVivoDelProyecto === 'function') p = JSON.parse(JSON.stringify(window.estadoVivoDelProyecto()));
            else {
                var txt = localStorage.getItem('vscTestsData_v3');
                if (!txt) return null;
                p = JSON.parse(txt);
            }
            return { protocols: p.protocols || [], groups: p.groups || [], tests: p.tests || [], packageDocs: Array.isArray(p.packageDocs) ? p.packageDocs : [] };
        } catch (e) { return null; }
    }

    function mensaje(texto, tipo) {
        var m = $('dictMensaje');
        if (!m) return;
        m.textContent = texto || '';
        m.style.color = tipo === 'error' ? 'var(--sv-error, #b3261e)' : (tipo === 'ok' ? 'var(--sv-bien, #1b7f3b)' : 'var(--vsc-gris, #666)');
    }

    function infoElegida() {
        var sel = $('dictProtocolo');
        if (!sel) return null;
        return estado.infos.filter(function (i) { return i.id === sel.value; })[0] || null;
    }

    function leyendaEstado(info) {
        var d = info.dictamen;
        var base = 'Resultado propuesto por el sistema: ' + (d.etiqueta || 'sin dictamen') + '. ' + _pdfExplicarDictamen(d);
        if (info.estado === 'vigente') {
            return base + ' | ' + _pdfFrasesConfirmacion(info.confirmacion).join(' ');
        }
        if (info.estado === 'desactualizada') {
            return base + ' | La confirmación anterior (' + PDF_DICTAMENES[info.confirmacion.valor] + ', por ' + (info.confirmacion.porNombre || 'un administrador') +
                ') quedó desactualizada porque cambiaron los resultados de las pruebas. Hay que confirmar de nuevo.';
        }
        return base + ' | Todavía sin confirmar.';
    }

    function actualizarFormulario() {
        var info = infoElegida();
        var det = $('dictEstado'), valor = $('dictValor'), btn = $('btnConfirmarDictamen'), com = $('dictComentario');
        if (!info) { if (det) det.textContent = ''; if (btn) btn.disabled = true; return; }
        det.textContent = leyendaEstado(info);
        var propuesto = info.dictamen.clave;
        if (!propuesto) {
            btn.disabled = true;
            mensaje('Este protocolo todavía no tiene pruebas aplicables: no hay un resultado para confirmar.', 'info');
            return;
        }
        valor.value = (info.estado === 'vigente' && info.confirmacion) ? info.confirmacion.valor : propuesto;
        com.value = (info.estado === 'vigente' && info.confirmacion && info.confirmacion.comentario) ? info.confirmacion.comentario : '';
        btn.disabled = estado.enviando || estado.confs === null;
        actualizarObligatorio();
        if (estado.confs === null) mensaje('No se pudo consultar al servidor: ahora no se puede confirmar.', 'error');
        else mensaje('', 'info');
    }

    function actualizarObligatorio() {
        var info = infoElegida();
        var obl = $('dictComentarioObl');
        if (!info || !obl) return;
        var difiere = $('dictValor').value !== info.dictamen.clave;
        obl.textContent = difiere ? '(obligatorio: elegiste un resultado distinto del propuesto)' : '(opcional)';
        obl.style.color = difiere ? 'var(--sv-error, #b3261e)' : 'var(--vsc-gris, #666)';
    }

    async function abrir() {
        var box = $('dictamenAdminBox');
        if (!box) return;
        box.style.display = 'none';
        if (!(await esAdministrador())) return;
        var pid = window.ValidationSuite && ValidationSuite.projects && ValidationSuite.projects.getActiveId && ValidationSuite.projects.getActiveId();
        if (typeof window.vsVaciarGuardadoPendiente === 'function') await window.vsVaciarGuardadoPendiente();
        var ses = sesionLiviana();
        if (!pid || !ses || typeof _pdfInfoProtocolos !== 'function') return;
        estado.pid = pid;
        estado.confs = (window.VS && VS.Storage && typeof VS.Storage.fetchDictamenes === 'function') ? await VS.Storage.fetchDictamenes(pid) : null;
        estado.infos = _pdfInfoProtocolos(ses, ses.tests, estado.confs);
        var sel = $('dictProtocolo');
        sel.textContent = '';
        estado.infos.forEach(function (i) {
            var o = document.createElement('option');
            o.value = i.id;
            o.textContent = i.rotulo;
            sel.appendChild(o);
        });
        if (!estado.infos.length) return;     // sin protocolos con pruebas no hay nada que confirmar: el bloque queda oculto
        box.style.display = 'block';
        actualizarFormulario();
    }

    async function confirmar() {
        var info = infoElegida();
        if (!info || estado.enviando) return;
        var valor = $('dictValor').value, comentario = $('dictComentario').value.trim();
        var propuesto = info.dictamen.clave;
        if (!propuesto) return;
        // Lo que se confirma tiene que ser lo que hay AHORA en pantalla: se vuelve a calcular con los datos vivos y, si el
        // resultado propuesto o la marca de resultados cambiaron desde que se abrio el bloque, se muestra lo nuevo sin enviar.
        if (typeof window.vsVaciarGuardadoPendiente === 'function') await window.vsVaciarGuardadoPendiente();
        var ses = sesionLiviana();
        if (ses && typeof _pdfInfoProtocolos === 'function') {
            var fresco = _pdfInfoProtocolos(ses, ses.tests, estado.confs).filter(function (i) { return i.id === info.id; })[0];
            if (!fresco || fresco.dictamen.clave !== propuesto || fresco.marca !== info.marca) {
                await abrir();
                var sel2 = $('dictProtocolo');
                if (sel2) { sel2.value = info.id; actualizarFormulario(); }
                mensaje('Los resultados de las pruebas cambiaron desde que abriste esta pantalla: revisá el resultado propuesto y confirmá de nuevo.', 'error');
                return;
            }
        }
        if (valor !== propuesto && !comentario) {
            mensaje('Elegiste un resultado distinto del propuesto: escribí el comentario que lo justifica.', 'error');
            $('dictComentario').focus();
            return;
        }
        estado.enviando = true;
        $('btnConfirmarDictamen').disabled = true;
        mensaje('Guardando…', 'info');
        var r = await VS.Storage.confirmarDictamen(estado.pid, info.id, { valor: valor, propuesto: propuesto, comentario: comentario, base: info.marca });
        estado.enviando = false;
        if (!r) { mensaje('No se pudo contactar al servidor. No se guardó la confirmación.', 'error'); $('btnConfirmarDictamen').disabled = false; return; }
        if (r.status === 200 && r.data && r.data.ok) {
            await abrir();
            var sel = $('dictProtocolo');
            if (sel) { sel.value = info.id; actualizarFormulario(); }
            mensaje('Dictamen confirmado.', 'ok');
            return;
        }
        var texto = (r.data && r.data.error) ? String(r.data.error) : 'No se pudo confirmar.';
        if (r.status === 403) texto = 'Tu rol no permite confirmar el dictamen.';
        else if (r.status === 409 && r.data && r.data.reason === 'proyecto_cerrado') texto = 'El proyecto está cerrado: este dictamen ya está confirmado y no se puede cambiar ni volver a confirmar. La corrección se documenta por adenda, fuera del proyecto.';
        else if (r.status === 503) texto = 'No se pudo confirmar ahora si el proyecto está cerrado. No se guardó la confirmación: probá de nuevo en unos minutos.';
        else if (r.status === 404 && r.data && r.data.reason === 'protocolo_no_encontrado') texto = 'El servidor todavía no tiene este protocolo: guardá y sincronizá el proyecto y volvé a intentar.';
        mensaje(texto, 'error');
        $('btnConfirmarDictamen').disabled = false;
    }

    document.addEventListener('click', function (e) {
        var t = e.target;
        if (!t || !t.closest) return;
        if (t.closest('#btnExportarPDF')) abrir();
        else if (t.closest('#btnConfirmarDictamen')) confirmar();
    });
    document.addEventListener('change', function (e) {
        var id = e.target && e.target.id;
        if (id === 'dictProtocolo') actualizarFormulario();
        else if (id === 'dictValor') actualizarObligatorio();
    });

    window.vsDictamenAbrir = abrir;
})();
