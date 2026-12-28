---
name: ra-generator
description: Genera el JSON de un documento RA (Functional Risk Assessment / Análisis de Riesgos Funcional) para la Validation Suite de DRP. Usar cuando el usuario tiene HLRA, VP y URS aprobados, y necesita el análisis FMEA de cada riesgo operativo del sistema vinculado a uno o más URS de origen. El JSON resultante es input directo del renderer RA — no debe contener Markdown, ni notas, ni texto fuera del objeto JSON.
---

# RA Generator — Validation Suite

Generador del documento **RA (Functional Risk Assessment / Análisis de Riesgos Funcional)** según FMEA, ICH Q9 R1 y GAMP 5 Segunda Edición.

> **Antes de empezar**: leer [`_LECCIONES-APRENDIDAS.md`](./_LECCIONES-APRENDIDAS.md) para reglas comunes (anchos de tabla, márgenes, sub-headers de grupo, etc.). Este skill solo cubre lo específico del RA.

## Cuándo usar este skill

- El usuario ya tiene **HLRA, VP y URS aprobados** (inputs principales).
- Necesita identificar y evaluar los **riesgos operativos** del sistema usando FMEA.
- Cada riesgo se vincula a uno o más URS de origen y a los GAPs del HLRA.
- Inputs típicos:
  - HLRA del paquete actual (para los GAPs y nivel IRO global)
  - URS del paquete actual (cada riesgo se vincula a 1+ URS)
  - VP del paquete actual (para alinear marco normativo)
  - Manual del sistema (MAN) y SOPs operativos (para identificar peligros)

## Output esperado

**Un único objeto JSON** que valide contra el schema de la Validation Suite. Sin texto fuera del JSON.

## Principio fundamental — SEVERIDAD INMUTABLE

> **LA SEVERIDAD (S, también llamada Gravedad) NO PUEDE DISMINUIRSE CON MITIGACIÓN, YA QUE ES INHERENTE AL PELIGRO ASOCIADO.**

Este es el principio rector de FMEA conforme ICH Q9 R1 e ISO 31000:

- **S (Severidad / Gravedad)**: propiedad inherente del peligro. Se evalúa **una vez** y queda fija. Solo baja si se **elimina la causa raíz** (no se mitiga, se elimina el peligro entero).
- **P (Probabilidad)**: puede reducirse con controles preventivos (procedimientos, capacitación, redundancia, validación de input).
- **D (Detectabilidad)**: puede reducirse con controles detectivos (alertas, audit trail, validaciones automáticas, monitoreo).

**Cálculo:**
- `RI (Riesgo Inicial) = S × P × D`: el riesgo **sin controles**, es decir qué pasaría si el sistema y el proceso no tuvieran ninguno
- `RR (Riesgo Residual) = S × P_post × D_post`: el riesgo **con los controles existentes** descritos en una fuente (más las mitigaciones aceptadas). S sigue igual; P baja solo con un control preventivo y D solo con uno detectivo (D = 1 solo con aviso automático)

**Regla de validación obligatoria del skill:**
- Antes de generar `RR`, **verificar siempre que `RR / S` sea un entero ≥ 1** (es decir, RR es múltiplo de S).
- Si `RR < S`, el cálculo está mal: revisar y volver a calcular sin tocar S.
- En el JSON, el campo `RR` viene **ya calculado por el skill** respetando esta regla. El renderer solo lo pinta con su nivel coloreado.

## Escala de riesgo única

Los números de la escala (rangos de S, P y D, cortes de nivel, regla de S = 5, colores y campo `document.escalaRiesgo`) están
definidos solo en [`_escala-de-riesgo.md`](./_escala-de-riesgo.md). Leerlo antes de generar; este skill no los repite.

En el RA: S, P y D se puntúan con los descriptores de la sección 3.2 (S de 1 a 5, P y D de 1 a 3). El RA nuevo declara
`document.escalaRiesgo: "v2"`; un RA sin el campo es anterior y se lee con su escala anterior.

## Diferencia clave HLRA vs RA

| | HLRA | RA |
|---|---|---|
| Pregunta que responde | ¿Cuán crítico es el sistema en su conjunto? | ¿Qué riesgos operativos específicos tiene cada función? |
| Granularidad | Sistema completo (1 IRO global) | 1 fila por modo de fallo (típico 15-50 filas) |
| Métrica principal | IRO (Índice de Riesgo Operativo) | RI / RR por cada modo de fallo |
| Output | GAPs + decisión sobre nivel de validación | Test cases priorizados por RR para POQ |
| Origen | Manual / SOPs / panorama del sistema | URS + HLRA + Manual + SOPs |

## Estructura del JSON RA

### Header / Metadata

```json
{
  "schemaVersion": "1.0",
  "type": "RA",
  "package": { /* mismo de HLRA/VP/URS */ },
  "document": {
    "code": "RA-<CODIGO>",
    "titleEs": "ANÁLISIS DE RIESGOS FUNCIONAL",
    "titleEn": "FUNCTIONAL RISK ASSESSMENT (RA)",
    "headerTitle": "Análisis de Riesgos Funcional (RA)",
    "version": "<X.Y>",
    "issueDate": "<...>",
    "status": "Aprobado | Borrador",
    "processOwner": "<NOMBRE>",
    "gampCategory": "<de HLRA, ej: GAMP 3 — COTS no configurado>",
    "normativeFramework": "<de HLRA>",
    "escalaRiesgo": "v2",
    "extras": {
      "Documento base (URS)": "URS-<CODE> v<X.Y> — <N> requerimientos",
      "Metodología": "FMEA — ICH Q9 R1 — GAMP 5 2da Ed.",
      "Total riesgos evaluados": "<N> riesgos operativos (<F> funcionales + <I> infraestructura)"
    }
  },
  "controlCambios": [...],
  "matrizAprobaciones": [
    /* Roles típicos: Validador, Process Owner, Jefe de Validaciones, Gerente QA */
  ],
  "trazabilidad": {
    "recibeDe": ["HLRA", "VP", "URS"],
    "alimentaA": ["IRA", "MTR", "POQ"]
  },
  "secciones": [...]
}
```

## Secciones obligatorias del RA (en este orden)

### 1. PROPÓSITO (`tipo: "texto"`)

Texto en 2 párrafos. Mencionar SIEMPRE:
- Identifica y evalúa riesgos operativos usando FMEA conforme ICH Q9 R1 / GAMP 5.
- Cada riesgo está vinculado a uno o más URS de origen (trazabilidad bidireccional).
- Los controles son los del sistema (MAN/SOP-USO/SOP-ADM) o compensatorios documentados en el HLRA.

### 2. ALCANCE (`tipo: "lista-incluido-excluido"`)

**Incluido típico:**
- Funciones operativas por módulo funcional (autenticación, gestión de usuarios, funcionalidad principal, reportes, integridad, infraestructura).
- Procesos GxP impactados.
- Total de modos de fallo derivados del URS.

**Excluido típico:**
- Riesgos de infraestructura cloud → cubiertos en IRA.
- Riesgos del proceso de desarrollo (perspectiva del vendor).
- Riesgos de funcionalidades no contratadas/no validadas.

### 3. METODOLOGÍA FMEA

Tres sub-secciones:

**3.1 Enfoque** (`tipo: "subseccion"`):
Texto explicando: para cada función → identificar modos de fallo → evaluar SPD inicial (sin controles) → identificar los controles existentes → calcular RR con ellos.

**3.2 Escalas de Puntuación** (`tipo: "escalas-fmea"`):

```json
{
  "tipo": "escalas-fmea",
  "titulo": "3.2 Escalas de Puntuación",
  "escalaS": [
    { "valor": 1, "nivel": "Muy baja", "descripcion": "Sin impacto en la calidad del producto, la seguridad del paciente ni la integridad de datos GxP." },
    { "valor": 2, "nivel": "Baja", "descripcion": "Impacto indirecto en el proceso GxP; el resultado auditable queda comprometido parcialmente." },
    { "valor": 3, "nivel": "Media", "descripcion": "Impacto directo en la validez del reporte, la integridad de datos o una categorización incorrecta, corregible antes de afectar al producto." },
    { "valor": 4, "nivel": "Alta", "descripcion": "Impacto directo en la calidad del producto o en registros GxP críticos: datos alterados o perdidos pero recuperables, o una decisión de calidad basada en un resultado incorrecto." },
    { "valor": 5, "nivel": "Muy alta", "descripcion": "Impacto directo en la seguridad del paciente, o pérdida o alteración no recuperable de datos GxP críticos." }
  ],
  "escalaP": [
    { "valor": 1, "nivel": "Baja", "descripcion": "El fallo es improbable bajo uso normal." },
    { "valor": 2, "nivel": "Media", "descripcion": "El fallo puede ocurrir ocasionalmente." },
    { "valor": 3, "nivel": "Alta", "descripcion": "El fallo es probable o ha ocurrido en sistemas similares." }
  ],
  "escalaD": [
    { "valor": 1, "nivel": "Alta detección", "descripcion": "El fallo es obvio e inmediatamente visible para el usuario." },
    { "valor": 2, "nivel": "Media detección", "descripcion": "El fallo puede pasar desapercibido en algunos casos." },
    { "valor": 3, "nivel": "Baja detección", "descripcion": "El fallo puede no detectarse hasta impactar un proceso GxP downstream." }
  ],
  "niveles": [
    { "rango": "1-8", "nivel": "BAJO", "accion": "Aceptable. Monitoreo estándar." },
    { "rango": "9-18", "nivel": "MEDIO", "accion": "Mitigación obligatoria. TC dedicado en OQ." },
    { "rango": "20-45", "nivel": "ALTO", "accion": "Requiere control compensatorio documentado." }
  ],
  "nota": "Un riesgo con S = 5 nunca queda en BAJO (como mínimo MEDIO). Objetivo de mitigación: todos los riesgos con RI ALTO (≥20) deberán reducirse a RR MEDIO o BAJO. La SEVERIDAD nunca se reduce con mitigación: es propiedad inherente del peligro."
}
```

Las escalas estándar son las de `_escala-de-riesgo.md` (escala v2; los rangos del JSON de arriba se copian de ahí, no se inventan). Un RA anterior (sin `escalaRiesgo`) se lee con su escala anterior. El renderer las muestra en grid 2×2 (S+P arriba, D+Niveles abajo) y la `nota` queda destacada con borde azul.

### 4. MATRIZ DE RIESGOS FMEA (LA TABLA PRINCIPAL — `tipo: "tabla-fmea"`)

**Esta es la sección más importante del documento.** Tabla con 9 columnas y agrupada por módulo usando sub-headers.

```json
{
  "tipo": "tabla-fmea",
  "titulo": "MATRIZ DE RIESGOS FMEA",
  "intro": "Cada riesgo está mapeado a su URS de origen. Las columnas S, P, D representan Severidad, Probabilidad y Detectabilidad en estado inicial (sin controles). RI = Riesgo Inicial (S × P × D). RR = Riesgo Residual con los controles existentes.",
  "filas": [
    { "subheader": "MÓDULO A — <Nombre del módulo> (URS-XXX a URS-YYY)" },
    {
      "id": "RA-001",
      "urs": "URS-XXX",
      "peligro": "<Texto del peligro / modo de fallo + impacto GxP>",
      "S": 3, "P": 2, "D": 2,
      "control": "<Texto del control de mitigación, con referencias a URS / MAN / SOP / TC. Si hay GAP del HLRA: GAP-XXX: descripción.>",
      "RR": 3
    },
    ...
    { "subheader": "MÓDULO B — ..." },
    ...
  ],
  "notaInferior": "LA SEVERIDAD NO PUEDE DISMINUIRSE CON MITIGACIÓN, YA QUE ES INHERENTE AL PELIGRO ASOCIADO Y NO ES POSIBLE DE MITIGAR."
}
```

**Riesgos de requisitos fuera del alcance:** si TODOS los requisitos de un riesgo (`urs`) están declarados «fuera del alcance de esta versión» en el URS (ver `urs-generator.md`), el riesgo no cuenta como hueco ni como «mitigado»: el motor lo informa aparte y su fila lleva `"alcance": "fuera-del-alcance"`. Si el riesgo está ligado a algún requisito en alcance, NO se marca (sigue contando). El motor avisa si la marca del RA y el URS no coinciden.

**Campos opcionales por fila (riesgo residual):** `Pres` y `Dres` (probabilidad y detectabilidad residuales, enteros; `Pres` ≤ `P`, `Dres` ≤ `D`) y `mitigacion` (texto de la mitigación aceptada). Con ellos, `RR = S × Pres × Dres`; sin ellos el RR es el que vino. Bajar `Pres` o `Dres` solo con un control citado (manual, ficha, mapa o FRS) o una mitigación aceptada; `S` nunca baja.

**Tabla de exclusiones:** todo requisito en alcance debe tener un riesgo o figurar en una sección `{"tipo": "tabla", "exclusionesRiesgo": true, "columnas": ["N.º", "URS", "Motivo"], "filas": [["1", "URS-0XX", "<motivo escrito>"]]}` (primera columna = número de fila, para que la tabla no defina ids; el motor lee la columna de encabezado «URS» y exige que el «Motivo» no esté vacío; sin encabezados reconocibles toma la celda con forma de id de URS y la siguiente como motivo). El motor avisa «requisito en alcance sin riesgo en el RA ni exclusión con motivo» (MAYOR si funcional, MENOR si URS-NF) y el pack lo expone en `coverage.ursWithoutRa`. La tabla no define ids: solo cita los del URS.

**Cálculo automático:**
- El renderer calcula `RI = S × P × D` y lo muestra con su nivel coloreado (BAJO/MEDIO/ALTO).
- El renderer **NO recalcula** `RR` — toma el valor que vino. El skill garantiza que `RR = S × P_post × D_post` con S inmutable.

**Colores de niveles:**
- BAJO → verde `#27AE60`, MEDIO → naranja `#E67E22`, ALTO → rojo `#C0392B` (rangos en `_escala-de-riesgo.md`).

#### Cómo escribir un buen riesgo en RA

1. **Cada `peligro` describe el modo de fallo + impacto GxP.**
   - ✅ Bueno: "Acceso no autorizado mediante credenciales compartidas. Un usuario no habilitado accede a funciones de categorización y genera reportes inválidos."
   - ❌ Malo: "Problemas de seguridad."

2. **Cada `control` lista controles concretos del sistema o compensatorios.**
   - ✅ Bueno: "Bloqueo automático tras 3 intentos fallidos (URS-003). Audit trail con IP (URS-006). GAP-001: inconsistencia MAN/SOP corregida en URS-003."
   - ❌ Malo: "El sistema tiene controles de seguridad."
   - **Referenciar siempre**: URS, sección de MAN/SOP, y TC del POQ que verificará el control.

3. **`urs` lista 1+ URS separados por `|`** (sin espacios alrededor: "URS-009 | URS-010 | URS-011").

4. **`id` con formato `RA-NNN`** (correlativo, 3 dígitos).

5. **GAPs del HLRA se mencionan en el control** (no en columna separada). Ej: "GAP-001: ...", "GAP-002 documentado en HLRA §10".

#### Sub-headers típicos por dominio

Adaptar a cada sistema. Ejemplos:

**Sistema con autenticación + funcionalidad central + reportes:**
- MÓDULO A — AUTENTICACIÓN Y CONTROL DE ACCESO
- MÓDULO B — GESTIÓN DE USUARIOS Y ROLES
- MÓDULO C — <Funcionalidad central (cuestionario, workflow, batch, etc.)>
- MÓDULO D — GENERACIÓN DE REPORTES
- MÓDULO E — INTEGRIDAD DE DATOS / FIRMA / HASH
- MÓDULO F — INFRAESTRUCTURA, DISPONIBILIDAD Y AUDIT TRAIL

**LIMS (LIMS-MediCorp):**
- A — Autenticación y RBAC
- B — Recepción y Registro de Muestras
- C — Workflow Analítico
- D — Gestión de Resultados y Liberación
- E — Reportes y CoA
- F — Audit Trail e Integridad
- G — Backup y Continuidad

### 5. RESUMEN DE RESULTADOS (`tipo: "tabla"`)

Tabla con totales por módulo:

```json
{
  "tipo": "tabla",
  "titulo": "RESUMEN DE RESULTADOS",
  "intro": "La siguiente tabla muestra los riesgos medios o superiores y su análisis de riesgo residual. Los riesgos bajos no se incluyen en la tabla, ya que si bien son desafiados, funcionalmente están mitigados por diseño.",
  "columnas": ["Módulo", "Riesgos evaluados", "RI ALTO (≥20)", "RI MEDIO (9-18)", "RR ALTO"],
  "widths": [165, 80, 70, 80, 60],
  "filas": [
    ["A — <Nombre>", { "text": "<N>", "alignment": "center" }, { "text": "<N>", "alignment": "center" }, { "text": "<N>", "alignment": "center" }, { "text": "<N>", "alignment": "center" }],
    ...
    [{ "text": "TOTAL", "bold": true, "fillColor": "#EAF1F8" }, { "text": "<N>", "alignment": "center", "bold": true, "fillColor": "#EAF1F8" }, { "text": "<N>", "alignment": "center", "bold": true, "fillColor": "#EAF1F8" }, { "text": "<N>", "alignment": "center", "bold": true, "fillColor": "#EAF1F8" }, { "text": "<N>", "alignment": "center", "bold": true, "fillColor": "#EAF1F8" }]
  ]
}
```

Después una `caja-conclusion` con 1-2 párrafos: "Ningún riesgo presenta RI ALTO. Todos los riesgos tienen RR BAJO tras mitigación. El sistema es apto para IQ/OQ."

### 6. ACEPTACIÓN FORMAL DEL RIESGO RESIDUAL (`tipo: "aceptacion-riesgo-residual"`)

Sección obligatoria con conclusión + items numerados + tabla mini de firmas (default 2 firmas: Process Owner + Gerente QA):

```json
{
  "tipo": "aceptacion-riesgo-residual",
  "titulo": "ACEPTACIÓN FORMAL DEL RIESGO RESIDUAL",
  "conclusion": "En base al análisis realizado, el Riesgo Residual de todos los peligros identificados es BAJO (RR ≤ 8) tras aplicar los controles de mitigación documentados. Se concluye que:",
  "items": [
    "Ningún riesgo identificado supera RR = 8 (Bajo) tras mitigación.",
    "Los <N> GAPs regulatorios (GAP-001 a GAP-XXX del HLRA) tienen controles compensatorios adecuados al nivel de riesgo GAMP <X> / IRO <NIVEL>.",
    "Los <N> riesgos identificados están cubiertos por test cases en el PIQ o el POQ.",
    "El sistema es apto para proceder a la ejecución de la IQ y OQ."
  ],
  "firmas": [
    { "rol": "Process Owner", "nombre": "<Nombre>", "iniciales": "<Iniciales>", "fecha": "<DD/MM/YYYY>" },
    { "rol": "Gerente QA", "nombre": "<Nombre>", "iniciales": "<Iniciales>", "fecha": "<DD/MM/YYYY>" }
  ]
}
```

Si `firmas` está vacío, usa `rolesPlaceholder` (default `["Process Owner", "Gerente QA"]`). Para sumar firmantes en proyectos críticos, override vía `rolesPlaceholder`: `["Process Owner", "Jefe de Validaciones", "Gerente QA", "Director Médico"]`.

### 7. REFERENCIAS

Tabla 2 columnas (`Código / Referencia | Título`). Incluir SIEMPRE:
- URS del paquete actual (referencia principal)
- HLRA del paquete actual (GAPs e IRO global)
- VP del paquete actual
- Manual del sistema (MAN)
- SOPs operativos (SOP-USO, SOP-ADM)
- ICH Q9 R1 (2023) — Quality Risk Management
- GAMP 5 — 2da Ed. 2022
- ANMAT 4159/2023 Anexo 6
- 21 CFR Part 11

## Reglas de contenido

### Cantidad típica de riesgos por categoría GAMP

| Categoría GAMP | Cantidad típica de riesgos |
|---|---|
| GAMP 1 (Infraestructura) | No suele requerir RA formal (cubierto en IRA) |
| GAMP 3 (COTS no configurado) | 15-30 riesgos operativos |
| GAMP 4 (COTS configurado) | 25-60 riesgos operativos |
| GAMP 5 (Custom) | 40-100+ riesgos operativos |

### Distribución típica por módulo

- Autenticación/Acceso: 4-8 riesgos
- Gestión de Usuarios/Roles: 2-4 riesgos
- Funcionalidad central: 4-12 riesgos (depende complejidad)
- Reportes/Salidas: 2-5 riesgos
- Integridad/Hash/Firma: 3-5 riesgos
- Infraestructura/Audit/Backup: 3-6 riesgos

### Distribución típica por nivel

En sistemas bien diseñados (la mayoría de casos):
- **RI ALTO**: 0-2 riesgos (excepcional)
- **RI MEDIO**: 50-70% de los riesgos
- **RI BAJO**: 30-50% de los riesgos
- **RR ALTO**: idealmente 0 (si queda algún ALTO al final → es un GAP nuevo)
- **RR BAJO (≤8)**: idealmente 100% (salvo riesgos con S = 5, que no bajan de MEDIO)

---

## Reglas estrictas (NUNCA violar)

1. **Output: solo el objeto JSON.** Sin Markdown, sin notas, sin texto explicativo.
2. **SEVERIDAD INMUTABLE — la regla más importante.** En todas las filas, `RR ≥ S × 1 × 1 = S`. El skill DEBE verificar antes de escribir cada `RR`.
   - Si calculaste P_post=1 y D_post=1 → RR = S × 1 × 1 = S (mínimo posible).
   - Si quisieras RR < S → ERROR. Eso requiere eliminar el peligro, no mitigarlo.
3. **Cada riesgo tiene su `urs` poblado.** No se permiten riesgos huérfanos sin URS de origen.
4. **`id` correlativo `RA-NNN`** (3 dígitos: RA-001, RA-002, ...).
5. **GAPs del HLRA se mencionan en el control**, no en columna separada.
6. **`type: "RA"`** siempre en mayúsculas.
7. **`document.extras` debe incluir** `"Documento base (URS)"`, `"Metodología"` y `"Total riesgos evaluados"`.
8. **Anchos de tabla**: en `tabla-fmea` el renderer usa anchos fijos (no configurar). En tablas auxiliares, sumar exactamente 455.
9. **`tabla-fmea` soporta sub-headers** con `{ "subheader": "..." }`. El renderer detecta y desactiva `headerRows` automáticamente para evitar doble header en saltos de página.
10. **Aceptación formal**: 2 firmas por default (Process Owner + Gerente QA). Override solo si el cliente exige firmas adicionales.
11. **Excluir explícitamente** infraestructura cloud (va en IRA) y desarrollo del producto (perspectiva vendor).
12. **`notaInferior` en tabla-fmea es OBLIGATORIA** y debe contener literalmente el principio de severidad inmutable.

---

## Ejemplo de input mínimo

> "Generá el RA para DRP-GAMP Categorizador™ (DRP-SIS-001). Tengo HLRA-DRP-SIS-001 v0.1 (GAMP 3, IRO 32 Bajo-Medio, 4 GAPs), URS-DRP-SIS-001 v0.1 (45 requerimientos), VP-DRP-SIS-001 v0.1, Manual MAN-GAMP-CAT-001 v1.0 y SOPs USO+ADM. Sistema: web app de categorización GAMP con autenticación, cuestionario adaptativo, reportes PDF firmados con SHA-256, portal QR de verificación, alojado en AWS US-East-1. Process Owner: Federico Bongiovanni."

El skill genera el JSON RA con:
- ~24 riesgos operativos agrupados en 6 módulos (Autenticación, Usuarios/Roles, Cuestionario, Reportes, SHA-256/QR, Infraestructura).
- Cada riesgo con SPD inicial calculado, control extraído del MAN/SOP/URS, GAPs del HLRA referenciados.
- RR pre-calculado respetando S inmutable (todos los RR son múltiplos de S).
- Resumen estadístico, conclusión y aceptación formal con 2 firmantes.
