/* Marca de la organizacion: aplica el nombre y el logo guardados (ConfigStore) a la interfaz.
   El cartel de configuracion inicial se retiro: ya no se muestra nada al abrir.
   API: SetupWizard.init() | .applyConfig(config)    */

(function (root) {
    'use strict';

    // ── Aplicar config al DOM ────────────────────────────────────────────
    function applyConfig(config) {
        if (!config || !config.organizacion) return;
        var org = config.organizacion;

        // Elementos declarados con data-config="organizacion.nombre"
        document.querySelectorAll('[data-config="organizacion.nombre"]').forEach(function (el) {
            if (org.nombre) el.textContent = org.nombre;
        });

        // Título del documento
        if (org.nombre) {
            document.title = 'Validation Suite | ' + org.nombre;
        }

        // Logo en documentos (document-renderer.js usa VS.templateBase)
        if (org.logo) {
            var VS = root.ValidationSuite;
            if (VS && VS.templateBase && typeof VS.templateBase.setLogoDataUrl === 'function') {
                VS.templateBase.setLogoDataUrl(org.logo);
            }
        }
    }

    function init() {
        var config = root.ConfigStore ? root.ConfigStore.load() : null;
        if (config) applyConfig(config);
    }

    root.SetupWizard = { init: init, applyConfig: applyConfig };

})(typeof window !== 'undefined' ? window : global);
