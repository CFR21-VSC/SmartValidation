# Escala de riesgo única

Este es el ÚNICO lugar donde se definen los números de la escala de riesgo. Los generadores (RA, IRA, HLRA, EVRA, protocolos,
RRM, MTR, VSR), el motor de análisis (`analytics-service/app/riesgo.py`) y las plantillas (`js/validation-suite/templates/ra.js`,
`VS.riskScale`) remiten a este archivo y no repiten cortes numéricos.

## A qué documentos aplica

Todo documento que evalúa **riesgo** usa esta escala, la misma función y los mismos niveles y colores:

| Documento | Qué evalúa | Cómo se llena S, P y D |
|---|---|---|
| RA | Modos de fallo de las funciones del sistema | `ra-generator.md` |
| IRA | Componentes de infraestructura (software, infraestructura, seguridad) | `ira-generator.md` |
| HLRA | El sistema en su conjunto (IRO) | `hlra-generator.md` |
| EVRA | Riesgos de una planilla de cálculo | `evra-generator.md` |

No son riesgo y quedan fuera: la criticidad o prioridad de los requisitos (URS, FRS, MTR), la clasificación de las no
conformidades (NCR, VSR, VP) y la severidad de los huecos que informa el motor.

## Escala v2 (la que usan todos los documentos nuevos)

| Factor | Rango | Notas |
|---|---|---|
| S (Severidad) | 1 a 5 | Ver descriptores abajo |
| P (Probabilidad) | 1 a 3 | 1 improbable, 3 probable |
| D (Detectabilidad) | 1 a 3 | 3 = difícil de detectar |
| Índice | S × P × D, de 1 a 45 | |

| Nivel | Índice | Color | Acción | Profundidad de prueba |
|---|---|---|---|---|
| BAJO | 1 a 8 | verde `#27AE60` | Aceptable. Monitoreo estándar. | Cubierto por una prueba general |
| MEDIO | 9 a 18 | naranja `#E67E22` | Mitigación obligatoria. TC dedicado en OQ. | Prueba dedicada con al menos un caso negativo |
| ALTO | 20 a 45 | rojo `#C0392B` | Requiere control compensatorio documentado. | Caso positivo, casos negativos y casos límite |

- Son tres niveles. No existe el nivel "CRÍTICO".
- El 19 no se puede obtener con S 1-5, P 1-3 y D 1-3, por eso el ALTO empieza en 20.
- **Regla adicional:** un riesgo con S = 5 nunca queda en BAJO. Si su índice da BAJO (por ejemplo S=5, P=1, D=1 → 5), se clasifica como MEDIO.
- Las pruebas se dimensionan por **nivel** (columna "Profundidad de prueba"), no por número.
- La función que clasifica es una sola: `clasificar_riesgo(S, P, D, escala)` en el motor y `VS.riskScale.clasificarRiesgo` en las plantillas.

### Profundidad de prueba por nivel, adaptada a cada fase

| Nivel | OQ / PQ (funciones) | IQ (instalación de un componente) | Planilla (EVPROT) |
|---|---|---|---|
| ALTO | Caso positivo, casos negativos y casos límite | Verificación positiva (instalado y configurado como se especificó), verificaciones negativas (configuración incorrecta, permiso indebido o componente ausente) y casos límite (versión mínima, capacidad, valores extremos) | Caso positivo, casos negativos y casos límite sobre cada cálculo o control del riesgo |
| MEDIO | Prueba dedicada con al menos un caso negativo | Prueba dedicada del componente con al menos una verificación negativa | Prueba dedicada con al menos un caso negativo |
| BAJO | Cubierto por una prueba general | Cubierto por una verificación general (inventario o lista de chequeo de instalación) | Cubierto por una prueba general de la planilla |

## Descriptores de Severidad (1 a 5)

Descriptores base (los del RA). Cada documento los adapta a lo que evalúa, **manteniendo los cinco niveles y su orden**; la
adaptación va en el generador de ese documento.

| S | Nivel | Descripción |
|---|---|---|
| 1 | Muy baja | Sin impacto en la calidad del producto, la seguridad del paciente ni la integridad de datos GxP. |
| 2 | Baja | Impacto indirecto en el proceso GxP; el resultado auditable queda comprometido parcialmente. |
| 3 | Media | Impacto directo en la validez del reporte, la integridad de datos o una categorización incorrecta, corregible antes de afectar al producto. |
| 4 | Alta | Impacto directo en la calidad del producto o en registros GxP críticos: datos alterados o perdidos pero recuperables, o una decisión de calidad basada en un resultado incorrecto. |
| 5 | Muy alta | Impacto directo en la seguridad del paciente, o pérdida o alteración no recuperable de datos GxP críticos. |

## Descriptores base de P y D (1 a 3)

| Valor | P (Probabilidad) | D (Detectabilidad) |
|---|---|---|
| 1 | Baja: el fallo es improbable bajo uso normal. | Alta detección: el fallo es obvio e inmediatamente visible. |
| 2 | Media: el fallo puede ocurrir ocasionalmente. | Media detección: el fallo puede pasar desapercibido en algunos casos. |
| 3 | Alta: el fallo es probable o ha ocurrido en sistemas similares. | Baja detección: el fallo puede no detectarse hasta impactar un proceso GxP posterior. |

Los generadores de IRA, HLRA y EVRA agregan una guía de puntuación propia de P y D para lo que evalúan.

## Campo de escala

Cada documento nuevo declara `document.escalaRiesgo: "v2"` (RA, IRA, HLRA, EVRA). Los protocolos y sus informes que heredan el
nivel de un análisis (PIQ e IIQ del IRA; POQ, PPQ y sus informes del RA) declaran la misma escala que el documento de origen.

- Sin el campo, el documento se lee con **su escala anterior** (ver "Escalas anteriores"). Un valor desconocido (por ejemplo
  "v3") se trata como la escala anterior en el motor y es error en el validador.
- Los documentos ya emitidos NO se migran ni se recalculan.
- El motor informa en `blockingIssues` (`riesgo_fuera_de_escala`) cualquier S, P o D fuera del rango de la escala declarada.

## Escalas anteriores (solo para leer documentos ya emitidos)

Un documento sin `escalaRiesgo` conserva el cálculo con el que se aprobó. No se usan para documentos nuevos.

| Documento | Cálculo anterior | Niveles anteriores |
|---|---|---|
| RA | S × P × D, cada factor de 1 a 3 (índice 1-27) | BAJO 1-6, MEDIO 7-14, ALTO 15-27 |
| IRA | P (proceso GxP) × G (gravedad de fallo) × I (integridad de datos), cada factor de 1 a 3 (índice 1-27) | BAJO 1-4, MEDIO 5-8, ALTO 9-27 |
| HLRA | IRO = P × G × D × I × PR × S, cada factor de 1 a 3 (índice 1 a 486 según el generador anterior) | BAJO 1-50, BAJO-MEDIO o MEDIO 51-200, ALTO 201-486 |
| EVRA | Matriz Probabilidad × Severidad de tres niveles (Baja, Media, Alta) | Ver matriz abajo |

Matriz anterior del EVRA:

| | Baja severidad | Media severidad | Alta severidad |
|---|---|---|---|
| **Alta probabilidad** | Medio | Alto | Alto |
| **Media probabilidad** | Bajo | Medio | Alto |
| **Baja probabilidad** | Bajo | Bajo | Medio |
