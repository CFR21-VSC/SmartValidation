---
name: ira-generator
description: Genera el JSON de un documento IRA (Infrastructure Risk Assessment / Análisis de Riesgos de Infraestructura) para la Validation Suite de DRP. Usar cuando el usuario tiene HLRA, RA, URS y SOP-ADM aprobados, y necesita evaluar los riesgos individuales de cada componente técnico (software, infraestructura, seguridad) para determinar el alcance del PIQ. El JSON resultante es input directo del renderer IRA — no debe contener Markdown, ni notas, ni texto fuera del objeto JSON.
---

# IRA Generator — Validation Suite

Generador del documento **IRA (Infrastructure Risk Assessment / Análisis de Riesgos de Infraestructura)** según GAMP 5 (2.ª edición) e ICH Q9 R1.

> **Antes de empezar**: leer [`_LECCIONES-APRENDIDAS.md`](./_LECCIONES-APRENDIDAS.md) para reglas comunes (anchos de tabla, márgenes, sub-headers de grupo, etc.). Este skill solo cubre lo específico del IRA.

## Cuándo usar este skill

- El usuario ya tiene **HLRA, RA, URS aprobados** y **SOP-ADM** del sistema.
- Necesita identificar los **componentes técnicos** del sistema y evaluar el riesgo individual de cada uno para determinar la profundidad del IQ.
- Inputs típicos:
  - HLRA del paquete actual
  - RA del paquete actual
  - URS del paquete actual
  - SOP-ADM (procedimiento de administración) — **fuente principal de componentes**
  - MAN del sistema (sección de requisitos / arquitectura)
  - Topología de infraestructura del cliente (especialmente importante en on-premise)

## Output esperado

**Un único objeto JSON** que valide contra el schema de la Validation Suite. Sin texto fuera del JSON.

## Diferencia clave RA vs IRA

| | RA (Functional Risk Assessment) | IRA (Infrastructure Risk Assessment) |
|---|---|---|
| Pregunta que responde | ¿Qué riesgos operativos tiene cada función? | ¿Qué tan crítico es cada componente y qué profundidad de IQ necesita? |
| Granularidad | 1 fila por modo de fallo | 1 fila por componente técnico |
| Metodología | FMEA: `S × P × D` | La misma: `S × P × D` (escala única, ver `_escala-de-riesgo.md`) |
| Niveles | BAJO / MEDIO / ALTO | Los mismos, con la misma función y los mismos colores |
| Mitigación | Sí (RR pre-calculado) | No — el IQ mismo "mitiga" verificando |
| Output operativo | Test cases priorizados para POQ | Alcance del PIQ (cuántos TCs y de qué profundidad) |
| Sub-headers | Por módulo funcional | Por categoría: Software / Infraestructura / Seguridad |

## Escala de riesgo y metodología del IRA

> **Leer primero [`_escala-de-riesgo.md`](./_escala-de-riesgo.md).** Ahí están, y solo ahí, los rangos de S, P y D, los cortes de
> nivel, la regla de S = 5, los colores y el campo `document.escalaRiesgo`. Este skill no repite esos números: explica **cómo
> puntuar S, P y D para un componente de infraestructura**.

Todo IRA nuevo declara `document.escalaRiesgo: "v2"` y puntúa cada componente con **S × P × D**. Un IRA sin ese campo es
anterior (escala `P × G × I`): se lee con su escala anterior y no se recalcula ni se migra.

### Qué cambió respecto del IRA anterior (para quien lo compare)

| IRA anterior (P × G × I, 1-3 cada uno) | IRA actual (S × P × D) |
|---|---|
| P — Proceso GxP (¿está vinculado a un proceso GxP?) | Pasa a ser una de las tres dimensiones de **S** |
| G — Gravedad de fallo (continuidad del servicio) | Pasa a ser una de las tres dimensiones de **S** |
| I — Integridad de datos GxP | Pasa a ser una de las tres dimensiones de **S** |
| (no existía) | **P** — Probabilidad de fallo del componente (1-3) |
| (no existía) | **D** — Detectabilidad del fallo (1-3, 3 = difícil de detectar) |

Las tres dimensiones del IRA anterior eran, las tres, medidas del **impacto** de un fallo; por eso ahora se agrupan en la
Severidad. La Probabilidad y la Detectabilidad son factores nuevos para el IRA.

### S — Severidad del fallo del componente (1 a 5)

Para puntuar S, evaluar las tres dimensiones del impacto y **tomar la de mayor gravedad**:

| Dimensión | Pregunta |
|---|---|
| Vínculo con el proceso GxP | ¿Qué proceso GxP sostiene el componente y qué pasa con ese proceso si el componente falla? |
| Continuidad del servicio | ¿El fallo interrumpe parcialmente o por completo el servicio? |
| Integridad de datos GxP | ¿Los datos GxP quedan comprometidos, y se pueden recuperar? |

| S | Nivel | Descripción (componente de infraestructura) |
|---|---|---|
| 1 | Muy baja | El fallo del componente no afecta la continuidad del servicio ni la integridad de datos GxP, y el componente no se vincula con un proceso GxP. |
| 2 | Baja | Impacto indirecto en el proceso GxP: el fallo interrumpe parcialmente una función de soporte; el resultado auditable queda comprometido parcialmente. Sin pérdida de datos GxP. |
| 3 | Media | Impacto directo en la validez de un registro, la integridad de datos o la continuidad de un proceso GxP, corregible antes de afectar al producto (interrupción parcial del servicio, dato que se puede corregir). |
| 4 | Alta | Impacto directo en la calidad del producto o en registros GxP críticos: servicio GxP no disponible, datos alterados o perdidos pero recuperables (restauración desde un respaldo verificado), o una decisión de calidad basada en un resultado incorrecto. |
| 5 | Muy alta | Impacto directo en la seguridad del paciente, o pérdida o alteración no recuperable de datos GxP críticos (sin respaldo válido o con el audit trail comprometido). |

### P — Probabilidad de fallo del componente (1 a 3)

Se puntúa por las características del propio componente, no por lo que pasaría si falla.

| P | Nivel | Criterio para un componente de infraestructura |
|---|---|---|
| 1 | Baja | Fallo improbable: componente estándar y maduro, configuración simple y documentada, con soporte vigente y redundancia o respaldo. |
| 2 | Media | El fallo puede ocurrir ocasionalmente: configuración manual o compleja, cambios frecuentes, o exposición a redes externas sin redundancia. |
| 3 | Alta | Fallo probable o ya ocurrido en componentes similares: desarrollo propio o sin soporte del proveedor, versión fuera de soporte, sin redundancia ni mantenimiento. |

### D — Detectabilidad del fallo (1 a 3, 3 = difícil de detectar)

Se puntúa por los controles que **ya existen** para ver que el componente falló o se degradó.

| D | Nivel | Criterio para un componente de infraestructura |
|---|---|---|
| 1 | Alta detección | El fallo se detecta de inmediato y de forma automática: monitoreo con alertas, chequeos de estado, registros revisados. |
| 2 | Media detección | El fallo se detecta con controles periódicos o manuales: revisión programada de registros, chequeos de rutina o verificación en el uso. |
| 3 | Baja detección | El fallo puede no detectarse hasta impactar un proceso GxP posterior: sin monitoreo, falla silenciosa (por ejemplo un respaldo que no se puede restaurar). |

### Niveles y profundidad de la verificación en el IQ

El nivel sale del índice `S × P × D` con la función única (BAJO / MEDIO / ALTO). La profundidad de las pruebas de IQ se dimensiona
por **nivel**, con el mismo criterio que OQ y PQ, adaptado a la instalación:

| Nivel | Verificación en el IQ | `profundidad` del TC-IQ |
|---|---|---|
| ALTO | Verificación positiva (instalado y configurado como se especificó), verificaciones negativas (configuración incorrecta, permiso indebido, componente ausente) y casos límite (versión mínima, capacidad, valores extremos) | Exhaustiva |
| MEDIO | Prueba dedicada del componente con al menos una verificación negativa | Estándar |
| BAJO | Cubierto por una verificación general (inventario o lista de chequeo de instalación) | Básica |

## Principio de Severidad inmutable (analogía con RA)

Igual que en el RA, **la Severidad (S) en el IRA es propiedad inherente del componente y no se reduce**. La verificación
exhaustiva en el IQ no "baja S": solo confirma que el componente está bien instalado y configurado. No hay análisis de
mitigación en el IRA.

## IRA con riesgo residual (el que arma la aplicación desde la ficha)

La aplicación arma el IRA por código desde la ficha del sistema. El renderer usa esta disposición **solo si alguna fila de la matriz
trae `Pres`**; sin `Pres`, la disposición descripta más abajo no cambia (incluidos los IRA ya guardados).

- **Fila de `tabla-componentes-ira`**: `id` (`COMP-SW-NN`, `COMP-INF-NN`, `COMP-SEC-NN`), `tipo`, `componente`, `descripcion`
  (líneas con `\n`: versión, ubicación y a cargo; modo de falla; efecto), `S`, `P`, `D` (inicial, sin controles), `Pres`, `Dres`
  (residual), `motivoS` (por qué la severidad es 2, 3, 4 o 5; se imprime junto a S) y `tcIq: "—"`.
- **Columnas impresas**: ID (tipo debajo) · Componente · S · P · D · Riesgo · P res · D res · RR · Verif. IQ. El índice, los niveles y
  la profundidad los calcula el renderer; la profundidad sale del riesgo inicial y S no baja con ningún control.
- **`tabla-alcance-piq`**: todos los componentes, con `compId`, `componente`, `ira` (índice inicial), `verificacion` (profundidad y
  una línea por evidencia, separadas por `\n`), `criterio` (frase fija) y `tcIq: "—"`. La columna TC-IQ no se imprime: los casos de
  prueba los numera el protocolo.
- **`caja-conclusion`**: `parrafos` con el criterio de aceptación y los grupos (BAJO se acepta; MEDIO se acepta cuando su
  verificación se cumple en el IQ; ALTO no se acepta), con cantidad e ids.

## Estructura del JSON IRA

### Header / Metadata

```json
{
  "schemaVersion": "1.0",
  "type": "IRA",
  "package": { /* mismo de HLRA/RA/URS */ },
  "document": {
    "code": "IRA-<CODIGO>",
    "titleEs": "ANÁLISIS DE RIESGOS DE INFRAESTRUCTURA",
    "titleEn": "INFRASTRUCTURE RISK ASSESSMENT (IRA)",
    "headerTitle": "Análisis de Riesgos de Infraestructura (IRA)",
    "version": "<X.Y>",
    "issueDate": "<...>",
    "status": "Aprobado | Borrador",
    "processOwner": "<NOMBRE>",
    "gampCategory": "<de HLRA>",
    "normativeFramework": "<de HLRA>",
    "escalaRiesgo": "v2",
    "extras": {
      "Componentes evaluados": "<N> (<SW> Software / <INF> Infraestructura / <SEC> Seguridad)",
      "Metodología": "Riesgo = S × P × D (escala de riesgo v2) | GAMP 5 (2.ª edición) | ICH Q9 R1",
      "Fuente de datos": "SOP-ADM-<CODE> v<X> | MAN-<CODE> v<X>"
    }
  },
  "controlCambios": [...],
  "matrizAprobaciones": [...],
  "trazabilidad": {
    "recibeDe": ["HLRA", "VP", "URS", "RA"],
    "alimentaA": ["PIQ", "MTR"]
  },
  "secciones": [...]
}
```

## Secciones obligatorias del IRA (en este orden)

### 1. PROPÓSITO (`tipo: "texto"`)

Texto en 2 párrafos. Mencionar SIEMPRE:
- Evalúa los riesgos individuales de cada componente técnico para determinar el alcance del IQ.
- Complementa al RA (riesgos por función) aportando la dimensión técnica de la instalación.
- Componentes identificados de la documentación fuente oficial (SOP-ADM y MAN).

### 2. METODOLOGÍA: Riesgo = S × P × D (`tipo: "escalas-ira"`)

Sección obligatoria con las 4 escalas (S, P, D, niveles). Las descripciones de S, P y D son **las de las tablas de arriba, tal cual**;
los rangos de `niveles` se copian de `_escala-de-riesgo.md`:

```json
{
  "tipo": "escalas-ira",
  "titulo": "METODOLOGÍA: Riesgo = S × P × D",
  "escalaS": [
    { "valor": 1, "nivel": "Muy baja", "descripcion": "El fallo del componente no afecta la continuidad del servicio ni la integridad de datos GxP, y el componente no se vincula con un proceso GxP." },
    { "valor": 2, "nivel": "Baja", "descripcion": "Impacto indirecto en el proceso GxP: el fallo interrumpe parcialmente una función de soporte; el resultado auditable queda comprometido parcialmente. Sin pérdida de datos GxP." },
    { "valor": 3, "nivel": "Media", "descripcion": "Impacto directo en la validez de un registro, la integridad de datos o la continuidad de un proceso GxP, corregible antes de afectar al producto (interrupción parcial del servicio, dato que se puede corregir)." },
    { "valor": 4, "nivel": "Alta", "descripcion": "Impacto directo en la calidad del producto o en registros GxP críticos: servicio GxP no disponible, datos alterados o perdidos pero recuperables (restauración desde un respaldo verificado), o una decisión de calidad basada en un resultado incorrecto." },
    { "valor": 5, "nivel": "Muy alta", "descripcion": "Impacto directo en la seguridad del paciente, o pérdida o alteración no recuperable de datos GxP críticos (sin respaldo válido o con el audit trail comprometido)." }
  ],
  "escalaP": [
    { "valor": 1, "nivel": "Baja", "descripcion": "Fallo improbable: componente estándar y maduro, configuración simple y documentada, con soporte vigente y redundancia o respaldo." },
    { "valor": 2, "nivel": "Media", "descripcion": "El fallo puede ocurrir ocasionalmente: configuración manual o compleja, cambios frecuentes, o exposición a redes externas sin redundancia." },
    { "valor": 3, "nivel": "Alta", "descripcion": "Fallo probable o ya ocurrido en componentes similares: desarrollo propio o sin soporte del proveedor, versión fuera de soporte, sin redundancia ni mantenimiento." }
  ],
  "escalaD": [
    { "valor": 1, "nivel": "Alta detección", "descripcion": "El fallo se detecta de inmediato y de forma automática: monitoreo con alertas, chequeos de estado, registros revisados." },
    { "valor": 2, "nivel": "Media detección", "descripcion": "El fallo se detecta con controles periódicos o manuales: revisión programada de registros, chequeos de rutina o verificación en el uso." },
    { "valor": 3, "nivel": "Baja detección", "descripcion": "El fallo puede no detectarse hasta impactar un proceso GxP posterior: sin monitoreo, falla silenciosa (por ejemplo un respaldo que no se puede restaurar)." }
  ],
  "niveles": [
    { "rango": "<BAJO, de _escala-de-riesgo.md>", "nivel": "BAJO", "verificacion": "Verificación Básica" },
    { "rango": "<MEDIO, de _escala-de-riesgo.md>", "nivel": "MEDIO", "verificacion": "Verificación Estándar" },
    { "rango": "<ALTO, de _escala-de-riesgo.md>", "nivel": "ALTO", "verificacion": "Verificación Exhaustiva" }
  ],
  "nota": "El nivel de riesgo determina la profundidad del IQ (no la mitigación). La Severidad (S) es propiedad inherente del componente: nunca se reduce. Un componente con S = 5 nunca queda en BAJO (como mínimo MEDIO)."
}
```

### 3. MATRIZ DE RIESGOS POR COMPONENTE (LA TABLA PRINCIPAL — `tipo: "tabla-componentes-ira"`)

Tabla con 10 columnas, agrupada por categoría usando sub-headers:

```json
{
  "tipo": "tabla-componentes-ira",
  "titulo": "MATRIZ DE RIESGOS POR COMPONENTE",
  "intro": "Componentes identificados de SOP-ADM §X.X y MAN §X.X.",
  "filas": [
    { "subheader": "CATEGORÍA 1 — SOFTWARE DE APLICACIÓN" },
    {
      "id": "COMP-SW-01",
      "tipo": "Software",
      "componente": "App Web Principal",
      "descripcion": "<Texto descriptivo + ubicación + referencia a SOP/MAN>",
      "S": 5, "P": 2, "D": 2,
      "tcIq": "TC-IQ-001"
    },
    ...
    { "subheader": "CATEGORÍA 2 — INFRAESTRUCTURA <CLOUD | ON-PREMISE>" },
    ...
    { "subheader": "CATEGORÍA 3 — CONTROLES DE SEGURIDAD" },
    ...
  ]
}
```

**Cálculo automático:**
- El renderer calcula `Riesgo = S × P × D` con la función única y lo muestra con su nivel coloreado (BAJO/MEDIO/ALTO).
- La columna "Verif. IQ" se rellena automáticamente del nivel (Básica/Estándar/Exhaustiva).
- El skill solo provee S, P, D, y los textos. **No** escribir el índice ni el nivel en la matriz.

**Colores de niveles** (los de siempre, iguales en todos los documentos de riesgo): BAJO verde `#27AE60`, MEDIO naranja `#E67E22`,
ALTO rojo `#C0392B`. Los rangos están en `_escala-de-riesgo.md`.

### Convención de naming de componentes

Prefijos obligatorios por categoría:
- **Software**: `COMP-SW-NN` (App, Panel Admin, Motor PDF, Audit Trail, Algoritmo, etc.)
- **Infraestructura**: `COMP-INF-NN` (Servidor, BD, Storage, Backup, Red, UPS, Climatización, etc.)
- **Seguridad**: `COMP-SEC-NN` (TLS, Firewall, IAM, VPN, Política de contraseñas, 2FA, etc.)

Test cases referenciados: `TC-IQ-NNN` (formato estándar).

### Categorías típicas por arquitectura

#### Sistema CLOUD (SaaS / PaaS / IaaS)
- **CATEGORÍA 1 — SOFTWARE DE APLICACIÓN**: App principal, Panel admin, Portal verificación, Motor PDF, Motor hash, Audit trail, SMTP, Algoritmos.
- **CATEGORÍA 2 — INFRAESTRUCTURA CLOUD**: Servidor compute (EC2/Azure VM), BD (RDS/Cosmos), Object storage (S3/Blob), Backup automático, Consola IAM, Acceso SSH/RDP.
- **CATEGORÍA 3 — CONTROLES DE SEGURIDAD**: Certificado TLS, Firewall (Security Groups/NSG), Política contraseñas, MFA si aplica.

#### Sistema ON-PREMISE
- **CATEGORÍA 1 — SOFTWARE DE APLICACIÓN**: App, módulos del producto, agentes, conectores.
- **CATEGORÍA 2 — INFRAESTRUCTURA FÍSICA**: Servidores físicos (App / DB / File), Sistema operativo (Windows Server / RHEL), BD (Oracle / SQL Server / PostgreSQL self-hosted), Storage (SAN / NAS / RAID), **UPS y respaldo eléctrico**, **Climatización del datacenter**, **Switches de red**, Backup físico (cintas LTO / appliance), **Sistema de detección de incendios**, Monitoreo (Nagios / Zabbix).
- **CATEGORÍA 3 — CONTROLES DE SEGURIDAD**: Certificado TLS interno (PKI corporativa), Firewall perimetral, VPN site-to-site, Política contraseñas, Active Directory / LDAP, MFA, Hardening OS, Antivirus.

> **Importante para on-premise**: incluir SIEMPRE componentes de facility (UPS, climatización, detección de incendios, cableado estructurado) — son responsabilidad del cliente y suelen olvidarse en sistemas que vienen del mundo cloud.

### 4. RESUMEN DE RESULTADOS (`tipo: "tabla"`)

Tabla con totales por categoría:

```json
{
  "tipo": "tabla",
  "titulo": "RESUMEN DE RESULTADOS",
  "intro": "Distribución de componentes por categoría y nivel de riesgo.",
  "columnas": ["Categoría", "Total", "Riesgo ALTO (<rango>)", "Riesgo MEDIO (<rango>)", "Riesgo BAJO (<rango>)"],
  "widths": [165, 60, 80, 80, 70],
  "filas": [
    ["Software de Aplicación", { "text": "<N>", "alignment": "center" }, ...],
    ["Infraestructura <Cloud | On-Premise>", ...],
    ["Controles de Seguridad", ...],
    [{ "text": "TOTAL", "bold": true, "fillColor": "#EAF1F8" }, ...]
  ]
}
```

Después una `caja-conclusion` con interpretación (ej: "12/16 componentes con IRA ALTO es coherente con la arquitectura SaaS centralizada").

### 5. ALCANCE DE VERIFICACIÓN EN EL PIQ (`tipo: "tabla-alcance-piq"`)

**Sección OPERATIVA principal del IRA.** Tabla detallada componente → TC-IQ → criterio:

```json
{
  "tipo": "tabla-alcance-piq",
  "titulo": "ALCANCE DE VERIFICACIÓN EN EL PIQ",
  "intro": "La siguiente tabla traduce los resultados del IRA en requerimientos de verificación para el PIQ-<CODE>, asignando a cada componente su criterio de aceptación exacto y el TC-IQ correspondiente.",
  "filas": [
    {
      "compId": "COMP-SW-01",
      "componente": "App Web",
      "ira": 20,
      "verificacion": "<Texto: qué se verifica en el IQ, según la profundidad del nivel>",
      "criterio": "<Texto: cuál es el criterio de aceptación específico y verificable>",
      "tcIq": "TC-IQ-001"
    },
    ...
  ]
}
```

El campo `ira` es el **índice `S × P × D`** del componente (el mismo número de la matriz). La verificación escrita debe corresponder
a la profundidad de su nivel (ver "Niveles y profundidad de la verificación en el IQ").

**No hace falta listar todos los componentes** — solo los que requieren verificación en IQ (típicamente los ALTO y algunos MEDIO/BAJO representativos).

### 6. CONCLUSIÓN (`tipo: "caja-conclusion"`)

Lista numerada con:
- Total de componentes evaluados y distribución por nivel.
- Interpretación de la concentración de ALTO (estructural, no hallazgo).
- Trazabilidad URS → IRA → TC.
- Estimación de TCs IQ totales.

### 7. REFERENCIAS

Tabla 2 columnas (`Código | Título`). Incluir SIEMPRE:
- RA del paquete actual
- URS del paquete actual
- HLRA del paquete actual
- SOP-ADM (fuente de componentes)
- MAN del sistema
- GAMP 5 (2.ª edición, 2022)
- ICH Q9 R1 (2023)

## Reglas de contenido

### Cantidad típica de componentes

| Arquitectura | Cantidad típica |
|---|---|
| Cloud SaaS simple | 10-20 componentes |
| Cloud SaaS complejo (multi-microservicio) | 20-40 componentes |
| On-premise simple | 15-30 componentes |
| On-premise enterprise (planta industrial) | 30-60 componentes (incluye facility) |

### Distribución típica por categoría

- Software: 30-50% del total
- Infraestructura: 30-50%
- Seguridad: 15-25%

### Distribución por nivel

No hay porcentajes objetivo por nivel: la distribución sale de puntuar cada componente. Si casi todos los componentes quedan en el
mismo nivel, revisar que P y D se estén puntuando por separado de S (un componente muy crítico pero redundante y monitoreado no es
igual a uno crítico sin respaldo).

### Ejemplos de puntuación (S, P, D)

Los índices se calculan con la escala única; los ejemplos sirven para calibrar el criterio, no son valores fijos.

| Componente | S | P | D | Índice | Nivel | Por qué |
|---|---|---|---|---|---|---|
| Base de datos con datos GxP críticos, sin respaldo verificado | 5 | 2 | 2 | 20 | ALTO | Pérdida no recuperable; configuración manual; se detectaría con revisiones periódicas |
| Base de datos GxP con respaldo verificado y monitoreo | 4 | 2 | 1 | 8 | BAJO | Los datos se pueden restaurar; el fallo se detecta de inmediato |
| Audit trail | 5 | 1 | 3 | 15 | MEDIO | Pérdida irreversible del registro; componente maduro; una falla silenciosa es difícil de ver |
| Respaldo automático de la base GxP | 5 | 1 | 1 | 5 | MEDIO | El índice da BAJO, pero con S = 5 nunca queda en BAJO |
| Certificado TLS con renovación manual y sin alerta de vencimiento | 4 | 3 | 2 | 24 | ALTO | Vence si nadie lo recuerda y se detecta tarde |
| Certificado TLS con renovación automática y monitoreo | 4 | 1 | 1 | 4 | BAJO | Mismo impacto, pero improbable y visible |
| Consola de administración / monitoreo | 2 | 2 | 2 | 8 | BAJO | Función de soporte |
| Servidor de correo de notificaciones (SMTP) | 2 | 2 | 1 | 4 | BAJO | No afecta la categorización ni los datos; se ve si no llega |

---

## Reglas estrictas (NUNCA violar)

1. **Output: solo el objeto JSON.** Sin Markdown, sin notas, sin texto explicativo.
2. **Cada componente extraído de SOP-ADM o MAN documentados.** No inventar componentes.
3. **Naming obligatorio**: `COMP-SW-NN`, `COMP-INF-NN`, `COMP-SEC-NN`.
4. **`type: "IRA"`** siempre en mayúsculas.
5. **`document.extras` debe incluir** `"Componentes evaluados"`, `"Metodología"` y `"Fuente de datos"`.
6. **El renderer calcula automáticamente** el índice `S × P × D` y el nivel — el skill solo provee S, P, D (cada uno dentro del rango de `_escala-de-riesgo.md`).
7. **Anchos de tabla `tabla-componentes-ira` son fijos** en el renderer (no configurar). Lo mismo `tabla-alcance-piq`.
8. **Sub-headers en tabla-componentes-ira**: usar `{ "subheader": "..." }` para agrupar por categoría. El renderer detecta y desactiva `headerRows` automáticamente.
9. **Para sistemas on-premise**: incluir SIEMPRE componentes de facility (UPS, climatización, detección de incendios). No omitir.
10. **Sin `Pres` no hay análisis de mitigación / RR**: el IRA evalúa estado actual del componente. El residual es solo el de la sección "IRA con riesgo residual".
11. **`tabla-alcance-piq` solo lista componentes que requieren verificación en IQ** — no es necesario duplicar todo lo de la matriz principal. Típicamente todos los ALTO + algunos MEDIO representativos.
12. **`recibeDe`: ["HLRA", "VP", "URS", "RA"]`** y **`alimentaA`: ["PIQ", "MTR"]`**.
13. **`document.escalaRiesgo: "v2"`** en todo IRA nuevo. Las secciones de escalas y la matriz usan S, P, D (no P, G, I).
14. **Cada componente puntúa S, P y D por separado**, con las tablas de este skill. S toma la mayor de las tres dimensiones de impacto; P y D no se deducen de S.
15. **El `ira` de `tabla-alcance-piq` es el índice `S × P × D`** del componente, y el PIQ hereda ese índice como `raScore` y el nivel como `nivel`.

---

## Ejemplo de input mínimo

### Sistema cloud (caso DRP)

> "Generá el IRA para DRP-GAMP Categorizador™ (DRP-SIS-001). Tengo HLRA-DRP-SIS-001, RA-DRP-SIS-001, URS-DRP-SIS-001, SOP-ADM-GAMP-001 v1.0 y MAN-GAMP-CAT-001 v1.0. Sistema SaaS Python/Django en AWS US-East-1, BD SQLite, motor SHA-256, portal de verificación QR, audit trail, TLS Let's Encrypt, firewall AWS Security Groups."

El skill genera el JSON IRA con ~16 componentes en 3 categorías (Software 8, Infraestructura Cloud 5, Seguridad 3), cada uno con S/P/D evaluados, riesgo calculado automáticamente, alcance del PIQ con TCs específicos por componente.

### Sistema on-premise (planta industrial)

> "Generá el IRA para LIMS-FarmaCorp en planta de Pilar. Sistema on-premise: 2 servidores físicos Dell R750 (App + DB Oracle), Storage NAS NetApp, BD Oracle 19c, integración con SAP-MM y equipos HPLC vía LIMS-Bridge, AD corporativo, VPN site-to-site con casa central. Datacenter propio con UPS APC Galaxy, climatización Mitsubishi 24/7, detección de incendios FM-200, Switches Cisco Catalyst, Firewall Fortinet, antivirus McAfee. SOP-ADM-LIMS v2.0 documenta toda la infraestructura."

El skill genera el JSON IRA con ~30 componentes incluyendo: Software (8), Infraestructura física con facility (15: servidores, OS, BD, NAS, switches, UPS, climatización, FM-200, backup LTO), Seguridad (7: TLS interno, Fortinet, AD, VPN, política contraseñas, hardening, antivirus). Cada componente con su S/P/D, nivel de riesgo, y mapeo al PIQ.
