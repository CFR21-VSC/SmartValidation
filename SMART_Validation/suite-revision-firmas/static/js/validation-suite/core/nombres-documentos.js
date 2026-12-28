/* Nombres de documento para el navegador. Copia de nombres-documentos.json (la lista unica): no editar uno sin el otro;
   tests/ui/nombres-documentos.test.cjs falla si difieren. Script clasico, que tambien se puede importar desde un modulo. */
(function (raiz) {
    'use strict';
    raiz.SV_NOMBRES_DOCUMENTOS = Object.freeze({
        HLRA: Object.freeze({ es: 'Análisis de Riesgo de Alto Nivel', en: 'High Level Risk Assessment' }),
        VP: Object.freeze({ es: 'Plan de Validación', en: 'Validation Plan' }),
        URS: Object.freeze({ es: 'Especificación de Requerimientos de Usuario', en: 'User Requirements Specification' }),
        FRS: Object.freeze({ es: 'Especificación de Requerimientos Funcionales', en: 'Functional Requirements Specification' }),
        DS: Object.freeze({ es: 'Especificación de Diseño', en: 'Design Specification' }),
        RA: Object.freeze({ es: 'Análisis de Riesgos Funcional', en: 'Functional Risk Assessment' }),
        IRA: Object.freeze({ es: 'Análisis de Riesgos de Infraestructura', en: 'Infrastructure Risk Assessment' }),
        RRM: Object.freeze({ es: 'Matriz de Requerimientos Regulatorios', en: 'Regulatory Requirements Matrix' }),
        MTR: Object.freeze({ es: 'Matriz de Trazabilidad de Requerimientos', en: 'Requirements Traceability Matrix' }),
        PIQ: Object.freeze({ es: 'Protocolo de Calificación de Instalación', en: 'Installation Qualification Protocol' }),
        IIQ: Object.freeze({ es: 'Informe de Calificación de Instalación', en: 'Installation Qualification Report' }),
        RIQ: Object.freeze({ es: 'Reporte de Liberación de Etapa IQ', en: 'IQ Stage Release Report' }),
        POQ: Object.freeze({ es: 'Protocolo de Calificación Operacional', en: 'Operational Qualification Protocol' }),
        IOQ: Object.freeze({ es: 'Informe de Calificación Operacional', en: 'Operational Qualification Report' }),
        NCR: Object.freeze({ es: 'Reporte de No Conformidades y CAPA', en: 'Non-Conformance Report' }),
        ROQ: Object.freeze({ es: 'Reporte de Liberación de Etapa OQ', en: 'OQ Stage Release Report' }),
        PPQ: Object.freeze({ es: 'Protocolo de Calificación de Desempeño', en: 'Performance Qualification Protocol' }),
        IPQ: Object.freeze({ es: 'Informe de Calificación de Desempeño', en: 'Performance Qualification Report' }),
        RPQ: Object.freeze({ es: 'Reporte de Liberación de Etapa PQ', en: 'PQ Stage Release Report' }),
        VSR: Object.freeze({ es: 'Informe Final de Validación', en: 'Validation Summary Report' }),
        AEX: Object.freeze({ es: 'Anexo de Evidencias de Ejecución', en: 'Execution Evidence Annex' }),
        EVRA: Object.freeze({ es: 'Evaluación de Riesgo de Planilla de Cálculo', en: 'Spreadsheet Risk Assessment' }),
        EVPROT: Object.freeze({ es: 'Protocolo de Validación de Planilla de Cálculo', en: 'Spreadsheet Validation Protocol' }),
        EVIR: Object.freeze({ es: 'Informe de Validación de Planilla de Cálculo', en: 'Spreadsheet Validation Report' })
    });
})(typeof window !== 'undefined' ? window : globalThis);
