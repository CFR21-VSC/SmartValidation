/* ====================================================================
   BOOK UI — modal informativo del Libro de Validación.
   ==================================================================== */
(function (global) {
    'use strict';

    // ====================================================================
    // MODAL INFORMATIVO: ¿qué es el Libro de Validación?
    // ====================================================================
    global.showBookInfoModal = function () {
        const modal = document.getElementById('modalBookInfo');
        if (modal) {
            modal.style.display = 'flex';
            return;
        }
        // Fallback si el modal no está en el DOM (shouldn't happen)
        alert([
            'LIBRO DE VALIDACIÓN',
            '',
            'Entregable maestro que compila todo el paquete de validación en un único PDF tipo libro.',
            '',
            'Contiene:',
            '  · Portada con identificación del sistema y del paquete',
            '  · Prefacio',
            '  · Índice maestro navegable (TOC) con todos los docs',
            '  · Registro maestro de firmas (consolidado del ciclo)',
            '  · Cascada documental: HLRA → VP → URS → ... → VSR',
            '  · Cada doc con su contenido completo + firmas',
            '  · Numeración global de páginas',
            '',
            'Es el documento que un auditor regulatorio (ANMAT, FDA, EMA) recibe como evidencia única de la validación del sistema.'
        ].join('\n'));
    };

    // La generacion y la vista previa del libro viven en book-preview.js (previewBookInline, downloadBookCompleto, etc.).

})(window);
