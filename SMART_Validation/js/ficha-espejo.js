/* Espejo de la ficha en el formulario clásico «Contexto del sistema».
 *
 * Una sola verdad: la ficha confirmada del proyecto (la que tiene una revisión guardada). Los campos del formulario que
 * figuran en PARES son su espejo:
 *   - traer(): al abrir el proyecto (o al volver a la página clásica) el formulario muestra lo que dice la ficha.
 *   - alCambiar(id): al salir del campo se guarda en la ficha por la misma ruta que usa la pantalla de la ficha
 *     (POST /api/projects/<id>/ficha con base_rev; el servidor decide el autor y el origen). Si el servidor rechaza, el campo
 *     vuelve al valor de la ficha y se avisa; nunca queda el formulario distinto de la ficha sin decirlo.
 * Sin ficha guardada (solo propuesta) o sin poder leerla al abrir, el formulario sigue como siempre, solo local.
 * Para sumar otro campo basta una fila más en PARES. Los valores escritos por la persona nunca van a la consola ni a los avisos.
 */
(function (global) {
    'use strict';

    // id del campo del formulario <-> clave de la ficha (area.campo); `etiqueta` es lo que ve la persona en los avisos.
    var PARES = [
        { id: 'proveedor', area: 'proveedor', campo: 'razon_social', etiqueta: 'Proveedor' },
        { id: 'versionSistema', area: 'identificacion', campo: 'version_sistema', etiqueta: 'Versión' }
    ];
    var FUENTE = { tipo: 'declarado', ref: 'Formulario Contexto del sistema' };
    var MOTIVO = 'Cambio desde el formulario Contexto del sistema';

    function norm(v) { return typeof v === 'string' ? v.trim() : ''; }

    /**
     * deps: {
     *   proyectoActivo(): id | null,
     *   ficha(pid, metodo, subruta, cuerpo): Promise<{status, data} | null>,
     *   leer(id): texto del campo,        escribir(id, valor): pone el valor en el campo y en los datos vivos,
     *   guardar(): Promise (guarda el proyecto en el navegador),   avisar(texto): aviso corto a la persona
     * }
     */
    function crear(deps) {
        var estado = null;      // {pid, rev, vals: {id: texto de la ficha}}: lo último que se sabe de la ficha
        var previo = {};        // último valor del campo antes de empezar a editarlo (solo se usa si la ficha no se puede leer)
        var cola = Promise.resolve();

        function pedir(metodo, cuerpo) {
            return Promise.resolve().then(function () { return deps.ficha(deps.proyectoActivo(), metodo, '', cuerpo); }).catch(function () { return null; });
        }

        // Lee la ficha. {estado: 'ok'|'propuesta'|'sin_permiso'|'error', rev, vals, datos}
        async function leerFicha(pid) {
            var r = await Promise.resolve().then(function () { return deps.ficha(pid, 'GET', ''); }).catch(function () { return null; });
            if (r && r.status === 403) return { estado: 'sin_permiso' };
            if (!r || r.status !== 200 || !r.data || !r.data.ok || !r.data.ficha || !r.data.ficha.areas) return { estado: 'error' };
            if (r.data.es_propuesta !== false) return { estado: 'propuesta' };
            var vals = {}, vacio = {};
            PARES.forEach(function (p) {
                var d = r.data.ficha.areas[p.area] && r.data.ficha.areas[p.area][p.campo];
                vals[p.id] = d && typeof d.valor === 'string' ? d.valor.trim() : '';
                // vacío por haberlo retirado una persona (origen distinto de «pendiente») frente a nunca cargado
                vacio[p.id] = !vals[p.id] && !!(d && d.origen && d.origen.tipo && d.origen.tipo !== 'pendiente');
            });
            return { estado: 'ok', rev: Number(r.data.rev) || 0, vals: vals, retirados: vacio };
        }

        async function traerAhora() {
            var pid = deps.proyectoActivo();
            if (!pid) return;
            var antes = {};
            PARES.forEach(function (p) { antes[p.id] = norm(deps.leer(p.id)); });
            var f = await leerFicha(pid);
            if (f.estado !== 'ok' || deps.proyectoActivo() !== pid) return;
            estado = { pid: pid, rev: f.rev, vals: f.vals };
            var cambio = false;
            PARES.forEach(function (p) {
                var actual = norm(deps.leer(p.id));
                if (actual !== antes[p.id]) { previo[p.id] = actual; return; }       // la persona tecleó mientras tanto: no se pisa
                var v = f.vals[p.id];
                if (!v && !f.retirados[p.id]) { previo[p.id] = actual; return; }     // la ficha nunca tuvo este dato: queda el del formulario
                if (v !== actual) { deps.escribir(p.id, v); cambio = true; }
                previo[p.id] = v;
            });
            if (cambio) await Promise.resolve(deps.guardar()).catch(function () { /* el valor ya está en pantalla */ });
        }

        async function revertir(par, valor, texto) {
            deps.escribir(par.id, valor);
            previo[par.id] = valor;
            await Promise.resolve(deps.guardar()).catch(function () { });
            deps.avisar(texto);
        }

        async function guardarAhora(id) {
            var par = PARES.filter(function (p) { return p.id === id; })[0];
            var pid = deps.proyectoActivo();
            if (!par || !pid) return;
            var nuevo = norm(deps.leer(id));
            if (!estado || estado.pid !== pid) {
                var f0 = await leerFicha(pid);
                if (deps.proyectoActivo() !== pid) return;
                if (f0.estado === 'propuesta') { previo[id] = nuevo; return; }      // sin ficha guardada: solo local, como siempre
                if (f0.estado !== 'ok') {
                    return revertir(par, previo[id] || '', f0.estado === 'sin_permiso'
                        ? 'No tenés permiso para cambiar la ficha: «' + par.etiqueta + '» vuelve a su valor anterior.'
                        : 'No se pudo guardar «' + par.etiqueta + '» en la ficha (sin conexión o sin respuesta): vuelve a su valor anterior.');
                }
                estado = { pid: pid, rev: f0.rev, vals: f0.vals };
            }
            if (nuevo === (estado.vals[id] || '')) { previo[id] = nuevo; return; }
            var reintento = false;
            for (;;) {
                var campos = {};
                campos[par.area + '.' + par.campo] = nuevo ? { valor: nuevo, fuente: { tipo: FUENTE.tipo, ref: FUENTE.ref } } : { valor: '' };
                var r = await pedir('POST', { base_rev: estado.rev, motivo: MOTIVO, cambios: { campos: campos } });
                if (deps.proyectoActivo() !== pid) return;
                if (r && r.status === 200 && r.data && r.data.ok) {
                    estado.rev = Number(r.data.rev) || estado.rev + 1;
                    estado.vals[id] = nuevo; previo[id] = nuevo;
                    return;
                }
                var d = (r && r.data) || {};
                if (r && r.status === 403) {
                    return revertir(par, estado.vals[id] || '', 'No tenés permiso para cambiar la ficha: «' + par.etiqueta + '» vuelve al valor de la ficha.');
                }
                if (r && r.status === 409 && d.reason === 'revision_cambio') {
                    var base = estado.vals[id] || '';
                    var f = await leerFicha(pid);
                    if (deps.proyectoActivo() !== pid) return;
                    if (f.estado === 'ok') {
                        estado = { pid: pid, rev: f.rev, vals: f.vals };
                        // Alguien guardó otra cosa: si este dato no se tocó, se reintenta una vez con la revisión nueva.
                        if (!reintento && (f.vals[id] || '') === base) { reintento = true; continue; }
                        if ((f.vals[id] || '') === nuevo) { previo[id] = nuevo; return; }
                        return revertir(par, f.vals[id] || '', 'La ficha cambió mientras tanto: «' + par.etiqueta + '» vuelve al valor de la ficha.');
                    }
                    return revertir(par, base, 'No se pudo guardar «' + par.etiqueta + '» en la ficha: vuelve al valor de la ficha.');
                }
                if (r && r.status === 400 && typeof d.error === 'string' && d.error) {
                    return revertir(par, estado.vals[id] || '', 'La ficha no aceptó «' + par.etiqueta + '» (' + d.error.replace(/\.$/, '') + '): vuelve al valor de la ficha.');
                }
                return revertir(par, estado.vals[id] || '', 'No se pudo guardar «' + par.etiqueta + '» en la ficha (sin conexión o sin respuesta): vuelve al valor de la ficha.');
            }
        }

        // Todo pasa de a uno, en orden: dos salidas de campo seguidas no se pisan con la misma revisión.
        function encolar(fn) {
            var p = cola.then(fn);
            cola = p.catch(function () { /* el error de uno no frena al siguiente */ });
            return p.catch(function () { });
        }

        return {
            pares: PARES,
            traer: function () { return encolar(traerAhora); },
            alCambiar: function (id) { return encolar(function () { return guardarAhora(id); }); },
            alEntrar: function (id) { previo[id] = norm(deps.leer(id)); }
        };
    }

    global.SVFichaEspejo = { PARES: PARES, crear: crear, activo: null };
})(window);
