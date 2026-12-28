"""
Matriz de cumplimiento regulatorio GxP.
Mapea los requisitos normativos aplicables al paquete de validación
contra los documentos presentes.

Normativas cubiertas:
  ANMAT Disposición 4159/2023, Anexo 6       (Argentina; texto y puntos salen del catálogo normativo)
  ISPE GAMP 5 (2.ª edición)                  (industria global; solo títulos del índice público)
  ICH Q9(R1)                                 (gestión de riesgos)
  21 CFR Part 11 (FDA)                       (registros electrónicos EE.UU.)
  EU GMP Anexo 11 (versión 2011)             (sistemas informatizados UE)
  PIC/S PI 011-3                             (guía de buenas prácticas para sistemas computarizados; no es el Anexo 11 de PE 009)

El nombre y los puntos citados de las normas internacionales salen del catálogo normativo
(js/normativa-catalogo.json); una prueba falla si la matriz cita un punto que el catálogo no tiene.
"""

from typing import Any
from .models import RegRequirement
from .normativa import cita, cita_anmat, punto_existe, texto_punto

_ANMAT = cita_anmat()   # 'Disposición ANMAT 4159/2023, Anexo 6 (Sistemas Informatizados)', del catálogo
ID_EU, ID_CFR, ID_ICH = 'eu-gmp-anexo11-2011', 'us-fda-21cfr11', 'ich-q9'
ID_GAMP, ID_PICS = 'ispe-gamp5', 'pics-pi011-3'

# ── Definición de requisitos normativos ──────────────────────────────────────
# docs_required : TODOS deben estar presentes → satisfied
# docs_any      : AL MENOS UNO debe estar presente → satisfied
# severity      : gravedad si no se cumple (CRITICO / MAYOR / MENOR)

_REQS = [

    # ════════════════════════════════════════════════════════════════════════
    # ANMAT Disposición 4159/2023 — Anexo 6 (Sistemas Informatizados)
    # 'article' = punto o numeral REAL del Anexo 6 (ver js/normativa-catalogo.json; lo verifica un test).
    # ════════════════════════════════════════════════════════════════════════
    {
        'regulation': _ANMAT,
        'article':    'Principio',
        'requirement': 'Alcance y justificación de aplicación: el documento define a qué sistemas aplica y por qué',
        'docs_required': ['vp'],
        'docs_any':   [],
        'severity':   'MAYOR',
        'gap_msg':    'El VP debe incluir el alcance del sistema y la justificación de aplicación de la Disposición 4159/2023.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.1',
        'requirement': 'Plan de Validación (VP) como documento rector del ciclo, firmado y aprobado',
        'docs_required': ['vp'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'El VP es el documento rector obligatorio. Sin él, el ciclo carece de alcance, criterios de aceptación y asignación de responsabilidades.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.4',
        'requirement': 'Especificación de Requerimientos de Usuario (URS) formalmente documentada y aprobada',
        'docs_required': ['urs'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'El URS es la base de toda la trazabilidad. Su ausencia impide verificar que el sistema cumple con los requerimientos del negocio y del usuario.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.1',
        'requirement': 'Especificación de Requerimientos Funcionales (FRS) para sistemas GAMP 4/5',
        'docs_required': [],
        'docs_any':   ['frs'],
        'severity':   'MENOR',
        'gap_msg':    'El FRS es requerido para sistemas GAMP 4 (configurables) y GAMP 5 (a medida). Para GAMP 3 puede omitirse con justificación explícita en el VP.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.3',
        'requirement': 'Especificación de Diseño del Sistema (DS) para sistemas GAMP 4/5',
        'docs_required': [],
        'docs_any':   ['ds'],
        'severity':   'MENOR',
        'gap_msg':    'El DS documenta la arquitectura técnica y las configuraciones. Requerido para GAMP 4/5; puede omitirse para GAMP 3 con justificación en el VP.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 1.1',
        'requirement': 'Análisis de Riesgo de Alto Nivel (HLRA) documentado como fundamento del ciclo',
        'docs_required': [],
        'docs_any':   ['hlra', 'ra', 'ira'],
        'severity':   'CRITICO',
        'gap_msg':    'Al menos un documento de análisis de riesgo debe existir y ser aprobado antes del inicio de los protocolos de calificación.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 1.1',
        'requirement': 'Análisis de Riesgo detallado (RA) con evaluación de controles y mitigaciones',
        'docs_required': ['ra'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'El RA debe identificar, evaluar y proponer controles para cada riesgo identificado sobre los requerimientos del URS.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 1.1',
        'requirement': 'Registro de Riesgo Residual (RRM) post-aplicación de controles',
        'docs_required': [],
        'docs_any':   ['rrm'],
        'severity':   'MENOR',
        'gap_msg':    'El RRM documenta los riesgos que permanecen tras la aplicación de controles y su aceptabilidad para el uso GxP.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 1.1',
        'requirement': 'Análisis de Riesgos de Infraestructura (IRA) para sistemas con múltiples módulos',
        'docs_required': [],
        'docs_any':   ['ira'],
        'severity':   'MENOR',
        'gap_msg':    'El IRA es recomendado cuando el sistema tiene múltiples componentes o módulos con riesgos diferenciados por instalación.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.7',
        'requirement': 'Protocolo de Calificación de Instalación (IQ) — documenta que el sistema se instaló correctamente',
        'docs_required': [],
        'docs_any':   ['piq', 'iiq', 'riq'],
        'severity':   'CRITICO',
        'gap_msg':    'La IQ es obligatoria para todos los sistemas informatizados. Falta al menos uno de: PIQ (protocolo), IIQ (informe), RIQ (reporte de liberación de etapa).',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.7',
        'requirement': 'Protocolo de Calificación Operacional (OQ) — verifica el funcionamiento bajo condiciones operacionales',
        'docs_required': [],
        'docs_any':   ['poq', 'ioq', 'roq'],
        'severity':   'MAYOR',
        'gap_msg':    'La OQ verifica que el sistema opera correctamente dentro de los parámetros de diseño. Puede omitirse sólo para sistemas GAMP 3 con IRO bajo y justificación explícita en el VP.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.7',
        'requirement': 'Protocolo de Calificación de Desempeño (PQ) cuando el sistema tiene métricas de performance GxP críticas',
        'docs_required': [],
        'docs_any':   ['ppq', 'ipq', 'rpq'],
        'severity':   'MENOR',
        'gap_msg':    'La PQ aplica cuando el sistema tiene métricas de desempeño críticas para la calidad (ej. tiempos de proceso, capacidad de lotes). No requerida para GAMP 3 sin requisitos de performance.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.1',
        'requirement': 'Informe de ejecución o Reporte de Liberación de Etapa por cada protocolo de calificación',
        'docs_required': [],
        'docs_any':   ['iiq', 'ioq', 'ipq', 'riq', 'roq', 'rpq'],
        'severity':   'MAYOR',
        'gap_msg':    'Cada protocolo ejecutado debe tener su informe/reporte de cierre. Sin cierre formal, el protocolo no puede considerarse completado ni el sistema declarado calificado.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.4',
        'requirement': 'Matriz de Trazabilidad de Requerimientos (MTR) que relacione cada URS con sus casos de prueba',
        'docs_required': ['mtr'],
        'docs_any':   [],
        'severity':   'MAYOR',
        'gap_msg':    'La MTR es la evidencia documentada de cobertura completa de requerimientos. Su ausencia es una No Conformidad mayor en cualquier auditoría regulatoria.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.1',
        'requirement': 'Informe Final de Validación (VSR) que cierra el ciclo',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'El VSR cierra formalmente el ciclo de validación y declara el sistema apto para uso GxP. Sin él, el sistema no puede considerarse validado bajo la disposición.',
    },
    {
        'regulation': _ANMAT,
        'article':    'Punto 4.2',
        'requirement': 'Gestión de No Conformidades y Desviaciones documentada (NCR)',
        'docs_required': [],
        'docs_any':   ['ncr'],
        'severity':   'MENOR',
        'gap_msg':    'Las desviaciones y no conformidades detectadas durante el ciclo deben documentarse en NCRs. Un ciclo sin NCR puede ser observado en auditoría como "demasiado limpio" o no representativo.',
    },

    # ════════════════════════════════════════════════════════════════════════
    # Normas internacionales. Cada fila lleva 'norma' (id del catalogo) y 'puntos' (puntos o numerales
    # REALES de esa norma, js/normativa-catalogo.json): 'regulation' y 'article' se arman desde el catalogo
    # al final del archivo, y una prueba falla si algun punto no existe. 'sin_numeral' = no hay cita
    # verificada para esa fila: se cita la norma sin numeral.
    # ════════════════════════════════════════════════════════════════════════

    # ── ISPE GAMP 5 (2.ª edición): solo títulos del índice público; el contenido de cada sección no se verificó
    {
        'norma': ID_GAMP, 'puntos': ['M4'],
        'requirement': 'Categorización GAMP del sistema (1/3/4/5) documentada y justificada',
        'docs_required': ['hlra'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'Sin HLRA no hay categorización GAMP documentada. La categoría GAMP determina el alcance documental completo del ciclo.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['3.1'],
        'requirement': 'Ciclo de vida del sistema documentado: desde el HLRA hasta el VSR, con cada etapa trazable',
        'docs_required': [],
        'docs_any':   ['vp', 'vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'El VP y el VSR son los delimitadores del ciclo de vida. Sin ambos, el ciclo no tiene inicio ni cierre formales.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['5'],
        'requirement': 'Evaluación de riesgos con identificación, análisis y evaluación de riesgos para la calidad',
        'docs_required': ['ra'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'El RA con criterios S×P×D es el fundamento del testing basado en riesgo. Su ausencia invalida la justificación del alcance de todos los protocolos.',
    },
    {
        'norma': ID_GAMP, 'puntos': [], 'sin_numeral': 'Sin numeral (el IRA es un documento del producto, no un título de la guía)',
        'requirement': 'Análisis de Riesgos de Infraestructura (IRA) para sistemas GAMP 4/5',
        'docs_required': [],
        'docs_any':   ['ira'],
        'severity':   'MENOR',
        'gap_msg':    'El IRA descompone el riesgo a nivel de componente. Recomendado para GAMP 4/5; puede omitirse para GAMP 3.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['5'],
        'requirement': 'Control del riesgo: controles implementados y riesgo residual documentado (RRM)',
        'docs_required': [],
        'docs_any':   ['rrm'],
        'severity':   'MENOR',
        'gap_msg':    'El RRM cierra el ciclo de gestión de riesgos documentando los riesgos residuales aceptados.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['D1', 'D3'],
        'requirement': 'Especificación de requerimientos funcionales y de diseño para sistemas GAMP 4/5',
        'docs_required': [],
        'docs_any':   ['frs', 'ds'],
        'severity':   'MENOR',
        'gap_msg':    'FRS y DS se esperan en este paquete para GAMP 4/5. Para GAMP 3, el URS es suficiente con justificación.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['D5', '8.5'],
        'requirement': 'Testing basado en riesgo con trazabilidad URS→TC documentada en protocolos',
        'docs_required': [],
        'docs_any':   ['piq', 'poq', 'ppq'],
        'severity':   'CRITICO',
        'gap_msg':    'Sin protocolos de calificación no existe evidencia de testing en el paquete.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['M5'],
        'requirement': 'Matriz de Trazabilidad de Requerimientos (MTR) que demuestre cobertura de todos los requerimientos',
        'docs_required': ['mtr'],
        'docs_any':   [],
        'severity':   'MAYOR',
        'gap_msg':    'La MTR es la evidencia de que el testing cubre todos los requerimientos del URS.',
    },
    {
        'norma': ID_GAMP, 'puntos': ['M7'],
        'requirement': 'Informe Final de Validación (VSR) con declaración de estado validado del sistema',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'El VSR declara el sistema apto para uso GxP y es el entregable final del ciclo.',
    },

    # ── ICH Q9(R1) — Gestión de Riesgos para la Calidad
    {
        'norma': ID_ICH, 'puntos': ['4'],
        'requirement': 'Proceso de gestión de riesgos formalmente documentado e integrado al ciclo de vida',
        'docs_required': [],
        'docs_any':   ['hlra', 'ra'],
        'severity':   'CRITICO',
        'gap_msg':    'El ciclo debe tener un proceso de gestión de riesgos documentado que justifique las decisiones de testing y alcance.',
    },
    {
        'norma': ID_ICH, 'puntos': ['4.3'],
        'requirement': 'Identificación sistemática de peligros y sus causas raíz (parte de la evaluación del riesgo)',
        'docs_required': [],
        'docs_any':   ['hlra', 'ra'],
        'severity':   'MAYOR',
        'gap_msg':    'El análisis de riesgo debe incluir identificación explícita de peligros, no sólo evaluación numérica.',
    },
    {
        'norma': ID_ICH, 'puntos': ['4.3'],
        'requirement': 'Análisis del riesgo con criterios definidos (en este paquete: Severidad, Probabilidad y Detectabilidad)',
        'docs_required': ['ra'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'El RA debe incluir un análisis con criterios definidos (S×P×D o equivalente). Sin análisis formal, no puede justificarse el nivel de testing.',
    },
    {
        'norma': ID_ICH, 'puntos': ['4.4'],
        'requirement': 'Control del riesgo: medidas de mitigación y controles documentados por cada riesgo identificado',
        'docs_required': ['ra'],
        'docs_any':   [],
        'severity':   'MAYOR',
        'gap_msg':    'Cada riesgo en el RA debe tener su medida de control documentada. Sin controles, el control del riesgo no puede ser verificado.',
    },
    {
        'norma': ID_ICH, 'puntos': ['4.6'],
        'requirement': 'Revisión del riesgo: evaluación del riesgo residual al cierre del ciclo de validación',
        'docs_required': [],
        'docs_any':   ['rrm', 'vsr'],
        'severity':   'MENOR',
        'gap_msg':    'El VSR o el RRM deben incluir una revisión del riesgo residual post-ejecución para confirmar aceptabilidad.',
    },
    {
        'norma': ID_ICH, 'puntos': ['4.5'],
        'requirement': 'Comunicación del riesgo: documentación que comunique el riesgo residual a las partes interesadas',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'MENOR',
        'gap_msg':    'El VSR debe comunicar el estado final del riesgo residual y la declaración de aceptabilidad para uso GxP.',
    },

    # ════════════════════════════════════════════════════════════════════════
    # 21 CFR Part 11 (FDA) — Electronic Records / Electronic Signatures
    # ════════════════════════════════════════════════════════════════════════
    {
        'norma': ID_CFR, 'puntos': ['11.10(a)'],
        'requirement': 'Validación del sistema para garantizar exactitud, confiabilidad y rendimiento consistente',
        'docs_required': [],
        'docs_any':   ['vp', 'piq', 'poq', 'mtr', 'vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'FDA exige que los sistemas que manejan registros electrónicos GxP sean validados. El ciclo IQ+OQ+MTR+VSR es la evidencia de validación para inspectores FDA.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(b)'],
        'requirement': 'Capacidad de generar copias exactas y completas de registros en formato humano legible o electrónico',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'MAYOR',
        'gap_msg':    'El URS debe incluir el requisito de generación de copias exactas de registros, y el OQ debe verificar esa capacidad.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(c)'],
        'requirement': 'Protección de registros para garantizar su exactitud y disponibilidad durante el período de retención',
        'docs_required': [],
        'docs_any':   ['urs', 'vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'El URS debe documentar los requisitos de retención y protección de registros electrónicos.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(d)'],
        'requirement': 'Limitación de acceso al sistema a personas autorizadas mediante controles de acceso verificados',
        'docs_required': [],
        'docs_any':   ['urs', 'piq'],
        'severity':   'MAYOR',
        'gap_msg':    'El control de acceso debe estar documentado como requisito en el URS y verificado durante el IQ. Es un punto de inspección crítico FDA.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(e)'],
        'requirement': 'Audit trail seguro y con fecha y hora de las entradas y acciones, sin ocultar datos previos',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'CRITICO',
        'gap_msg':    'El audit trail debe estar en el URS como requisito no funcional y verificado en el OQ. Su ausencia o deficiencia es un hallazgo crítico para este ciclo.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(f)'],
        'requirement': 'Controles del sistema que exijan la secuencia permitida de pasos y eventos',
        'docs_required': [],
        'docs_any':   ['poq'],
        'severity':   'MENOR',
        'gap_msg':    'El OQ debe verificar que el sistema exige la secuencia permitida de pasos y eventos (§11.10(f)).',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(g)'],
        'requirement': 'Authority checks: verificación de autorización antes de realizar operaciones críticas',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'MAYOR',
        'gap_msg':    'Los authority checks (perfiles de usuario, roles, aprobaciones) deben estar en el URS y verificados en el OQ.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.10(j)'],
        'requirement': 'Políticas documentadas sobre responsabilidad de firmas electrónicas y consecuencias de uso indebido',
        'docs_required': [],
        'docs_any':   ['vp', 'urs'],
        'severity':   'MAYOR',
        'gap_msg':    'El VP o el URS deben incluir las políticas de uso de firmas electrónicas, responsabilidades y consecuencias de uso no autorizado.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.50'],
        'requirement': 'Cada firma electrónica debe incluir nombre del firmante, fecha/hora y significado (rol)',
        'docs_required': [],
        'docs_any':   ['piq', 'poq', 'vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'Los documentos firmados electrónicamente deben incluir nombre, fecha/hora y el significado de la firma (Ejecutor, Revisor, Aprobador). Verificar en el sistema de firma.',
    },
    {
        'norma': ID_CFR, 'puntos': ['11.70'],
        'requirement': 'Vinculación firma-registro: la firma debe estar ligada al documento de forma que no pueda transferirse',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'MENOR',
        'gap_msg':    'La firma electrónica debe estar técnicamente vinculada al documento firmado. Verificar que el sistema de firma cumpla este requisito técnico.',
    },

    # ════════════════════════════════════════════════════════════════════════
    # EU GMP Anexo 11 (versión 2011) — Computerised Systems
    # ════════════════════════════════════════════════════════════════════════
    {
        'norma': ID_EU, 'puntos': ['1'],
        'requirement': 'Gestión de riesgos aplicada a lo largo del ciclo de vida del sistema informatizado',
        'docs_required': [],
        'docs_any':   ['hlra', 'ra'],
        'severity':   'CRITICO',
        'gap_msg':    'El punto 1 del Anexo 11 trata la gestión de riesgos. Sin RA documentado, no hay base para las decisiones de validación.',
    },
    {
        'norma': ID_EU, 'puntos': ['4.1'],
        'requirement': 'Documentación de validación completa que cubra todo el ciclo de vida del sistema',
        'docs_required': [],
        'docs_any':   ['vp', 'vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'El punto 4.1 pide que la documentación y los informes de validación cubran las etapas del ciclo de vida. VP y VSR son sus delimitadores en este paquete.',
    },
    {
        'norma': ID_EU, 'puntos': ['4.7'],
        'requirement': 'Métodos y escenarios de prueba documentados (en este paquete: protocolos IQ y OQ)',
        'docs_required': [],
        'docs_any':   ['piq', 'poq'],
        'severity':   'CRITICO',
        'gap_msg':    'El punto 4.7 del Anexo 11 trata los métodos y escenarios de prueba. Faltan protocolos IQ y/u OQ que los documenten.',
    },
    {
        'norma': ID_EU, 'puntos': ['4.6'],
        'requirement': 'Sistemas a medida: evaluación formal de calidad y desempeño en todas las etapas del ciclo de vida',
        'docs_required': [],
        'docs_any':   ['frs', 'ds'],
        'severity':   'MENOR',
        'gap_msg':    'Para sistemas a medida (punto 4.6), FRS y DS documentan la especificación sobre la que se evalúa el sistema. Si el sistema es GAMP 3, documentar esta exclusión en el VP.',
    },
    {
        'norma': ID_EU, 'puntos': ['5'],
        'requirement': 'Datos: controles incorporados para la entrada y el procesamiento correctos y seguros cuando se intercambian datos con otros sistemas',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'CRITICO',
        'gap_msg':    'Los controles de entrada y procesamiento de datos deben estar como requisito en el URS y verificados en el OQ.',
    },
    {
        'norma': ID_EU, 'puntos': ['7'],
        'requirement': 'Protección y accesibilidad de los datos almacenados durante el período de retención, y copias de seguridad',
        'docs_required': [],
        'docs_any':   ['urs', 'piq'],
        'severity':   'MAYOR',
        'gap_msg':    'Los requisitos de almacenamiento y retención deben estar en el URS y verificados en el IQ.',
    },
    {
        'norma': ID_EU, 'puntos': ['9'],
        'requirement': 'Registro de auditoría GMP: considerar, según una evaluación de riesgo, un registro de los cambios y borrados, con motivo del cambio documentado y revisión del registro',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'CRITICO',
        'gap_msg':    'El punto 9 pide considerar un registro de auditoría según el riesgo. La decisión y el alcance deben estar en el URS y verificarse en el OQ.',
    },
    {
        'norma': ID_EU, 'puntos': ['10'],
        'requirement': 'Procedimiento de gestión de cambios y configuración documentado para modificaciones post-validación',
        'docs_required': [],
        'docs_any':   ['ncr', 'vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'El VSR debe incluir los criterios que activan una revalidación, y el NCR documenta los cambios ocurridos durante el ciclo.',
    },
    {
        'norma': ID_EU, 'puntos': ['11'],
        'requirement': 'Evaluación periódica que confirme que el sistema permanece en estado validado',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'MENOR',
        'gap_msg':    'El VSR debe indicar la periodicidad de revalidación y los criterios para activar una evaluación del estado validado.',
    },
    {
        'norma': ID_EU, 'puntos': ['12'],
        'requirement': 'Controles de acceso físico y lógico documentados y verificados',
        'docs_required': [],
        'docs_any':   ['urs', 'piq'],
        'severity':   'MAYOR',
        'gap_msg':    'Los controles de acceso deben estar como requisito en el URS y verificados durante el IQ.',
    },
    {
        'norma': ID_EU, 'puntos': ['14'],
        'requirement': 'Firma electrónica con el mismo valor que la manuscrita, ligada al registro, con fecha y hora',
        'docs_required': [],
        'docs_any':   ['piq', 'poq', 'vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'Las firmas electrónicas en documentos GMP deben cumplir el punto 14 del Anexo 11. Verificar que el sistema de firma las ligue al registro con fecha y hora.',
    },
    {
        'norma': ID_EU, 'puntos': ['16'],
        'requirement': 'Plan de continuidad de negocio documentado ante fallos del sistema informatizado',
        'docs_required': [],
        'docs_any':   ['urs', 'vsr'],
        'severity':   'MENOR',
        'gap_msg':    'El URS debe incluir requisitos de continuidad/contingencia, y el VSR debe confirmar que están implementados.',
    },
    {
        'norma': ID_EU, 'puntos': ['17'],
        'requirement': 'Plan de archivo de registros electrónicos en formato legible durante el período regulatorio',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'MAYOR',
        'gap_msg':    'El VSR debe incluir o referenciar el plan de archivo y retención de todos los registros electrónicos generados por el sistema.',
    },

    # ════════════════════════════════════════════════════════════════════════
    # PIC/S PI 011-3 — Good Practices for Computerised Systems in Regulated GXP Environments
    # (guía de buenas prácticas; no es el Anexo 11 de PE 009)
    # ════════════════════════════════════════════════════════════════════════
    {
        'norma': ID_PICS, 'puntos': ['7'],
        'requirement': 'Planificación y gestión del ciclo de vida: documentación del ciclo completo, desde el plan hasta el informe final',
        'docs_required': [],
        'docs_any':   ['vp', 'vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'La sección 7 de PI 011-3 trata la planificación y gestión del ciclo de vida. VP y VSR son los documentos que lo delimitan en este paquete.',
    },
    {
        'norma': ID_PICS, 'puntos': ['9', '10'],
        'requirement': 'Especificación de requisitos de usuario (URS) y especificación funcional (FS) documentadas según la categoría del sistema',
        'docs_required': ['urs'],
        'docs_any':   [],
        'severity':   'CRITICO',
        'gap_msg':    'PI 011-3 trata el URS (sección 9) y la especificación funcional (sección 10). El URS es la base mínima para todos los sistemas; FRS y DS se esperan para sistemas más complejos.',
    },
    {
        'norma': ID_PICS, 'puntos': [], 'sin_numeral': 'Sin sección propia (la evaluación de riesgo se menciona dentro de otras secciones)',
        'requirement': 'Gestión de riesgos integrada al ciclo de vida del sistema informatizado',
        'docs_required': [],
        'docs_any':   ['hlra', 'ra'],
        'severity':   'CRITICO',
        'gap_msg':    'Un enfoque de gestión de riesgos documentado justifica el alcance y la profundidad de la validación. PI 011-3 no tiene una sección propia sobre el tema.',
    },
    {
        'norma': ID_PICS, 'puntos': ['13', '14'],
        'requirement': 'Validación documentada con protocolos de prueba y evidencia de ejecución',
        'docs_required': [],
        'docs_any':   ['piq', 'poq', 'mtr'],
        'severity':   'CRITICO',
        'gap_msg':    'PI 011-3 trata las pruebas (sección 13) y las estrategias de validación (sección 14). Sin IQ+OQ ni MTR, la validación no puede considerarse completa en este paquete.',
    },
    {
        'norma': ID_PICS, 'puntos': ['19'],
        'requirement': 'Seguridad del sistema, incluido el control de acceso, documentada y verificada',
        'docs_required': [],
        'docs_any':   ['urs', 'piq'],
        'severity':   'MAYOR',
        'gap_msg':    'Los controles de acceso deben estar documentados como requisito y verificados durante la calificación de instalación.',
    },
    {
        'norma': ID_PICS, 'puntos': ['20'],
        'requirement': 'Cambios en los datos: audit trail y entrada de datos críticos',
        'docs_required': [],
        'docs_any':   ['urs', 'poq'],
        'severity':   'MAYOR',
        'gap_msg':    'La sección 20 de PI 011-3 trata los cambios en los datos y el audit trail. El OQ debe verificar su funcionamiento.',
    },
    {
        'norma': ID_PICS, 'puntos': ['17', '18'],
        'requirement': 'Gestión y control de cambios post-validación documentados con evaluación de impacto',
        'docs_required': [],
        'docs_any':   ['ncr'],
        'severity':   'MAYOR',
        'gap_msg':    'Cualquier cambio al sistema validado debe seguir un procedimiento formal (secciones 17 y 18) con evaluación de impacto en la validación.',
    },
    {
        'norma': ID_PICS, 'puntos': ['19.5', '19.6'],
        'requirement': 'Copias de seguridad validadas y recuperación del sistema, documentadas y verificadas',
        'docs_required': [],
        'docs_any':   ['urs', 'vsr'],
        'severity':   'MENOR',
        'gap_msg':    'Los requisitos de copias de seguridad y recuperación deben estar en el URS y confirmados en el VSR como implementados.',
    },
    {
        'norma': ID_PICS, 'puntos': ['14.1', '23.10'],
        'requirement': 'Poder demostrar el estado de validación del sistema; el Informe Final de Validación (VSR) es la evidencia en este paquete',
        'docs_required': [],
        'docs_any':   ['vsr'],
        'severity':   'CRITICO',
        'gap_msg':    'El VSR declara formalmente el estado validado del sistema. Sin él, el ciclo no tiene cierre en este paquete.',
    },
]


def _etiqueta(id_norma: str, punto: str) -> str:
    """Prefijo con que se escribe un punto en la matriz ('Punto 4.7', '§11.10(e)', 'Apéndice M4', 'Cap. 3 §3.1')."""
    if id_norma == ID_CFR:
        return f'§{punto}'
    if id_norma == ID_EU:
        return f'Punto {punto}'
    if id_norma == ID_GAMP:
        if punto[0] in 'MDOSG' and punto[1:].isdigit():
            return f'Apéndice {punto}'
        return f'Cap. {punto}' if '.' not in punto else f'Cap. {punto.split(".")[0]} §{punto}'
    return f'Sección {punto}'


def _armar_cita(req: dict) -> None:
    """Completa 'regulation' y 'article' de una fila que trae 'norma' y 'puntos' (todo sale del catálogo)."""
    nid = req['norma']
    req['regulation'] = cita(nid)
    if not req['puntos']:
        req['article'] = req['sin_numeral']
        return
    partes = []
    for p in req['puntos']:
        if not punto_existe(nid, p):
            raise ValueError(f'{nid}: el punto {p!r} no existe en el catálogo normativo')
        base = _etiqueta(nid, p)
        partes.append(base if nid == ID_CFR else f'{base} — {texto_punto(nid, p)}')
    req['article'] = ' y '.join(partes)


for _r in _REQS:
    if 'norma' in _r:
        _armar_cita(_r)


def build_reg_matrix(documents: dict[str, Any]) -> list[RegRequirement]:
    """
    Evalúa cada requisito normativo contra los documentos presentes en el paquete.
    Devuelve una lista ordenada por normativa y artículo.
    """
    present_types = {k.lower() for k in documents if documents.get(k)}
    result: list[RegRequirement] = []

    for req in _REQS:
        required = req['docs_required']
        any_of   = req['docs_any']

        if required:
            present   = [d for d in required if d in present_types]
            satisfied = len(present) == len(required)
        else:
            present   = [d for d in any_of if d in present_types]
            satisfied = bool(present)

        result.append(RegRequirement(
            regulation   = req['regulation'],
            article      = req['article'],
            requirement  = req['requirement'],
            docsRequired = required if required else any_of,
            docsAny      = any_of if not required else [],
            docsPresent  = present,
            satisfied    = satisfied,
            severity     = req['severity'],
            gap          = '' if satisfied else req['gap_msg'],
        ))

    return result
