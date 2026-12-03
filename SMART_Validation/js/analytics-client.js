'use strict';

/* ====================================================================
   SMART Validation — Analytics Client
   Conecta el frontend con el motor de análisis, que vive DENTRO del
   servidor de SMART Validation (no hay un servicio ni un puerto aparte).

   Siempre habla con el mismo origen: /api/analytics/...
   Las llamadas incluyen `credentials: 'include'` para enviar la cookie
   de sesión automáticamente; el servidor decide los permisos.
   ==================================================================== */

(function (global) {
    const VS = global.ValidationSuite = global.ValidationSuite || {};

    const BASE = '/api/analytics';

    VS.Analytics = {

        /**
         * Envía los documentos al motor Python y devuelve el análisis.
         * @param {string} projectId
         * @param {Object} documents  - mapa { urs: {...}, piq: {...}, ... }
         * @param {string|null} executionExcelB64 - base64 del Excel de ejecución (opcional)
         * @returns {Promise<Object>} AnalyzeResponse
         */
        async analyze(projectId, documents, executionExcelB64 = null) {
            const res = await fetch(`${BASE}/analyze`, {
                method:      'POST',
                headers:     { 'Content-Type': 'application/json' },
                credentials: 'include',
                body:        JSON.stringify({ projectId, documents, executionExcelB64 }),
            });

            if (res.status === 401) {
                (window.SVNav ? SVNav.toTop('/login.html') : window.location.replace('/login.html'));
                throw new Error('Sesión expirada');
            }
            if (!res.ok) {
                // El servidor responde {ok:false, error:"..."} en castellano; si no, un mensaje común.
                let msg = '';
                try { const j = await res.json(); msg = (j && typeof j.error === 'string') ? j.error : ''; } catch (_) { /* sin cuerpo JSON */ }
                throw new Error(msg || `El servidor no pudo analizar el ciclo (error ${res.status}).`);
            }
            return res.json();
        },

        /** Construye el mapa de documentos desde los docs aprobados del ciclo. */
        buildDocMap(approvedDocs) {
            return { ...approvedDocs };
        },
    };

})(typeof window !== 'undefined' ? window : global);
