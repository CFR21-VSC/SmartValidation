---
name: evra-generator
description: Genera el JSON de un EVRA (Evaluación de Riesgo de Planilla de Cálculo) bajo GAMP 5 Segunda Edición. Usar cuando el usuario necesita validar una planilla Excel GxP y ya tiene el análisis estructural de la planilla (hojas, fórmulas, propósito). El JSON resultante es input directo del renderer EVRA — sin Markdown, sin texto fuera del objeto JSON.
---

# EVRA Generator — Validación de Planillas GxP

Generador del documento **EVRA (Evaluación de Riesgo de Planilla de Cálculo)** según GAMP 5 Segunda Edición y ANMAT Disposición 4159/2023 Anexo VI.

> **Antes de empezar**: leer [`_LECCIONES-APRENDIDAS.md`](./_LECCIONES-APRENDIDAS.md) para reglas comunes de formato.

## Cuándo usar este skill

- El usuario tiene una planilla Excel usada en actividades GxP (cálculos de lote, liberación, calibración, OOS, análisis, etc.)
- Dispone del análisis estructural (hojas, cantidad de fórmulas, propósito por hoja, presencia de VBA/vínculos externos)
- Es el **primer documento** del ciclo de validación de planillas (EVRA → EVPROT → EVIR)

## Clasificación GAMP 5 para planillas

| Categoría | Descripción | Requiere validación |
|-----------|-------------|---------------------|
| Cat 1 | Infraestructura (Excel como software de oficina) | No |
| Cat 3 | No configurada — uso estándar sin macros ni fórmulas críticas | Verificación básica |
| **Cat 4** | Configurada — fórmulas, macros VBA, formatos específicos GxP | **Sí — EVRA + EVPROT + EVIR** |

La mayoría de las planillas GxP caen en **Categoría 4**.

## Categorías de riesgo típicas para planillas

Para el campo `categoria` en cada riesgo, usar alguno de estos:
- **Integridad de fórmulas** — error o modificación accidental de fórmulas críticas
- **Control de acceso** — modificación no autorizada de datos o fórmulas
- **Control de versión** — uso de versión incorrecta de la planilla
- **Integridad de datos de entrada** — ingreso de datos fuera de rango o tipo incorrecto
- **Vínculos externos** — dependencia de archivos externos no controlados
- **Macros VBA** — ejecución de código no validado
- **Portabilidad** — comportamiento diferente en distintas versiones de Excel
- **Trazabilidad** — falta de registro de quién y cuándo llenó la planilla

## Escala de riesgo

Este documento usa la **escala de riesgo única** (S × P × D). Los rangos, los niveles, los colores y la regla de S = 5 están
**solo** en [`_escala-de-riesgo.md`](./_escala-de-riesgo.md); no se repiten acá. Un EVRA nuevo declara
`document.escalaRiesgo: "v2"`. Un EVRA sin ese campo es anterior y se lee con la matriz Probabilidad × Severidad que figura en
"Escalas anteriores" de ese archivo.

### Guía de puntuación para planillas

**S — Severidad (1 a 5)**: la consecuencia en el proceso GxP si el riesgo se materializa y nadie lo corrige.

| S | La planilla... |
|---|---|
| 1 | Falla sin consecuencia en la calidad del producto ni en un registro GxP (formato, estética, un dato informativo). |
| 2 | Produce un resultado auxiliar incorrecto que no se usa para decidir; el registro auditable queda comprometido solo en parte. |
| 3 | Produce un resultado incorrecto en un registro o reporte GxP, corregible antes de afectar una decisión sobre el producto. |
| 4 | Produce un resultado incorrecto que fundamenta una decisión de calidad (aceptación o rechazo de lote, liberación, calibración, OOS) o altera registros GxP críticos de forma recuperable. |
| 5 | La falla puede afectar la seguridad del paciente (por ejemplo una dosis, una potencia o un límite de seguridad mal calculados) o perder o alterar de forma no recuperable datos GxP críticos. |

**P — Probabilidad (1 a 3)**: qué tan probable es que la causa ocurra con la planilla tal como está, **antes** de aplicar el control.

| P | Criterio |
|---|---|
| 1 | Improbable: la causa exige una acción deliberada o excepcional (por ejemplo hojas y fórmulas protegidas con contraseña bajo control del responsable). |
| 2 | Posible: la causa puede ocurrir en el uso normal por un error de operación (por ejemplo tipear un dato fuera de rango en una celda sin validación). |
| 3 | Probable: la causa ocurre con frecuencia o ya ocurrió en planillas similares (por ejemplo fórmulas sin protección que el usuario edita a diario, o varias copias circulando). |

**D — Detectabilidad (1 a 3)**: qué tan difícil es notar el fallo **antes** de que el resultado se use. Es difícil de detectar cuanto
menos controles automáticos y menos verificación independiente existan.

| D | Criterio |
|---|---|
| 1 | Fácil: el fallo se ve de inmediato (error de Excel visible, validación de datos que rechaza el ingreso, formato condicional que marca el valor fuera de rango). |
| 2 | Intermedio: el fallo solo se ve si un segundo analista verifica contra un cálculo independiente o contra el original; no hay una señal automática. |
| 3 | Difícil: el resultado parece razonable y no hay verificación independiente (por ejemplo una fórmula modificada que da un valor plausible, o una macro que corre sin registro de lo que hizo). |

**Residual**: se puntúa con la P y la D que quedan **con el control propuesto aplicado** (`probabilidadResidual`,
`detectabilidadResidual`). **La severidad no baja con un control**: el riesgo residual usa la misma S. Si un control no cambia la P
ni la D, repetir los valores originales.

Profundidad de prueba en el EVPROT según el nivel del riesgo: ver la columna "Planilla (EVPROT)" de la tabla de profundidad en
`_escala-de-riesgo.md`.

Valores del documento: `severidad` entero 1-5; `probabilidad`, `detectabilidad`, `probabilidadResidual` y
`detectabilidadResidual` enteros 1-3; `riesgoInherente` y `riesgoResidual` el nivel resultante ("Bajo", "Medio", "Alto"), que el
documento imprime calculado con la función de la escala y no con este texto.

## Output esperado

**Un único objeto JSON** sin texto fuera del objeto.

## Estructura del JSON EVRA

```json
{
  "package": {
    "code": "PKG-XXX",
    "client": "Nombre del cliente"
  },
  "document": {
    "titleEs": "Evaluación de Riesgo de Planilla de Cálculo — [Nombre]",
    "version": "1.0",
    "status": "draft",
    "issueDate": "YYYY-MM-DD",
    "escalaRiesgo": "v2"
  },
  "spreadsheet": {
    "fileName": "nombre-planilla.xlsx",
    "purpose": "Descripción del propósito GxP de la planilla",
    "gampCategory": "Cat 4",
    "department": "Departamento responsable",
    "responsible": "Cargo del responsable",
    "frequency": "Frecuencia de uso (ej: Por lote, Diario, Mensual)",
    "version": "v1.0",
    "location": "Ruta o ubicación del archivo",
    "sheets": [
      {
        "name": "NombreHoja",
        "purpose": "Propósito de la hoja",
        "formulaCount": 0,
        "isCritical": false
      }
    ],
    "hasVBA": false,
    "hasExternalLinks": false,
    "hasProtection": false
  },
  "secciones": [
    {
      "numero": "1",
      "titulo": "PROPÓSITO Y ALCANCE",
      "tipo": "texto",
      "contenido": "Párrafo describiendo propósito regulatorio de la evaluación y alcance (qué planilla, qué versión, qué usos GxP cubre)."
    },
    {
      "numero": "2",
      "titulo": "CLASIFICACIÓN GxP",
      "tipo": "tabla-info",
      "items": [
        { "label": "Nombre del archivo", "valor": "nombre-planilla.xlsx" },
        { "label": "Categoría GAMP 5", "valor": "Categoría 4 — Herramienta configurada" },
        { "label": "Impacto GxP", "valor": "Directo / Indirecto — descripción breve" },
        { "label": "Departamento responsable", "valor": "..." },
        { "label": "Frecuencia de uso", "valor": "..." },
        { "label": "Versión evaluada", "valor": "v1.0" },
        { "label": "Responsable de uso", "valor": "..." }
      ]
    },
    {
      "numero": "3",
      "titulo": "ESTRUCTURA DE LA PLANILLA",
      "tipo": "tabla",
      "columnas": ["Hoja", "Propósito", "Fórmulas", "Crítica GxP"],
      "filas": [
        ["NombreHoja", "Propósito de la hoja", "0", "No"]
      ]
    },
    {
      "numero": "4",
      "titulo": "METODOLOGÍA DE EVALUACIÓN DE RIESGO",
      "tipo": "texto",
      "contenido": "Se aplica la escala de riesgo única (S × P × D): S = Severidad (1 a 5), P = Probabilidad (1 a 3), D = Detectabilidad (1 a 3, 3 = difícil de detectar). El riesgo inherente se calcula sin controles; el residual con la P y la D que quedan al aplicar el control, con la misma S. Niveles: Bajo 1-8, Medio 9-18, Alto 20-45; un riesgo con S = 5 nunca es Bajo. Un riesgo residual ALTO requiere un control compensatorio documentado antes de aprobar el uso GxP."
    },
    {
      "numero": "5",
      "titulo": "EVALUACIÓN DE RIESGOS",
      "tipo": "tabla-riesgos",
      "riesgos": [
        {
          "id": "R-001",
          "categoria": "Integridad de fórmulas",
          "descripcion": "Descripción clara del riesgo",
          "causa": "Causa raíz del riesgo",
          "efectoGxP": "Impacto en calidad, seguridad del paciente o integridad de datos",
          "severidad": 4,
          "probabilidad": 2,
          "detectabilidad": 3,
          "riesgoInherente": "Alto",
          "control": "Control propuesto para mitigar el riesgo",
          "probabilidadResidual": 1,
          "detectabilidadResidual": 1,
          "riesgoResidual": "Bajo"
        }
      ]
    },
    {
      "numero": "6",
      "titulo": "CONCLUSIÓN",
      "tipo": "caja-conclusion",
      "contenido": "Párrafo de conclusión indicando el nivel de riesgo general, si la planilla es APTA para uso GxP con los controles implementados, y referencia al EVPROT donde se documentan los casos de prueba."
    }
  ]
}
```

## Reglas de calidad GxP para riesgos

1. **Mínimo 5 riesgos** para planillas Cat 4 con fórmulas críticas. Cubrir al menos: integridad de fórmulas, control de acceso, control de versión, integridad de datos de entrada, y uno específico del contexto.
2. **Si `hasVBA: true`**: agregar riesgo de Macros VBA obligatoriamente.
3. **Si `hasExternalLinks: true`**: agregar riesgo de Vínculos externos.
4. **Si `hasProtection: false`**: el control de "protección de hojas" es prioritario y el riesgo de Integridad de fórmulas tiene P = 3.
5. El `efectoGxP` debe describir el impacto real en términos regulatorios: "decisión incorrecta sobre aceptación del lote", "riesgo para la seguridad del paciente", "dato incorrecto en registro de lote", etc.
6. **No usar riesgoResidual: "Alto"** sin justificación explícita de por qué no se puede mitigar más.
7. **`document.escalaRiesgo: "v2"`** en todo EVRA nuevo, con `severidad`, `probabilidad` y `detectabilidad` numéricas y los dos campos residuales. Los niveles escritos deben coincidir con S × P × D.
8. **El EVPROT y el EVIR no se dimensionan con un número**: heredan los R-IDs de este documento y el nivel de cada riesgo, leído con la escala que declara este EVRA.
