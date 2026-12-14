# Completitud por departamento: qué es obligatorio y qué falta (2026-12-14)

Encargo del dueño: «cada departamento tenga todo lo que necesite; si hay extras son opcionales, pero todo lo obligatorio deberíamos tenerlo». Este documento define, para 13 departamentos de un corporativo grande, lo **obligatorio** (sin lo cual el departamento no hace su trabajo central con fricción cero), lo **opcional**, y el estado de cada punto contra el código.

## 0. Cómo leer este documento

- **Base:** código de `main` (commit `c384d39c`) más las ramas `worktree-agent-*` que lo adelantan. Documentos de base: `CLAUDE.md`, `2026-12-13-como-trabaja-cada-departamento.md`, los cinco informes de `departamentos/`, `docs/competitive-review-2026-12-no-tecnicos.md` y `docs/compliance/gaps.md`. Las regulaciones (BOE, DOF, SAT, AEAT, AI Act) vienen de esos informes y están marcadas allí como pendientes de confirmar con el texto oficial; **ningún agente debe citarlas a un cliente sin confirmarlas**.
- **Estados:** HECHO (con ruta en `main`), EN RAMA (existe en una rama, pendiente de fusionar; se nombra la rama), PARCIAL (existe una parte; se dice qué falta), FALTA (no hay nada).
- **Dos listas por departamento:** *transversales* (X1 a X12: lo que todo departamento necesita, evaluado por separado para cada uno) y *específicas* (lo propio de su oficio). El resumen cuenta ambas.
- **Operaciones, TI, atención y compras:** pedí localizar las ramas de «operaciones/TI», «pantallas de compras» y «pantallas de ventas y servicio». Resultado: **no existe ninguna rama ni cambio sin confirmar con trabajo de Operaciones o de TI** (solo el paquete y el rol de TI, que vienen en la rama de «paquetes por departamento / primera semana»). Las pantallas de compras (`components/finance/FinanceP2P.tsx`, rama `worktree-agent-a4013408fed5c14ba`) y las de ventas y atención (`components/department-home/sales/*`, rama `worktree-agent-ac74d026aa8d8a1ff`) existen **sin confirmar** (archivos sin versionar en esos árboles de trabajo), así que cuentan como EN RAMA con ese aviso.
- **Estado de `main` al escribir esto:** `main` está en medio de la fusión de la rama `worktree-agent-af2ff0286f2ff3b5c` (paquetes de Marketing, TI y Dirección, primera semana, datos de ejemplo, criterios de éxito, campeones): ya están en el índice, sin confirmar. Se cuentan como EN RAMA, no como HECHO.
- **Ramas con trabajo que cuenta aquí:**
  - `worktree-agent-afeead4a55ae2a577`: finanzas (CFDI/Facturae, formatos bancarios, conciliación, pólizas, contabilidad electrónica, informe financiero y panel de archivos).
  - `worktree-agent-a4013408fed5c14ba`: compra a pago (cotejo de tres vías, deberes de segregación, matriz de autoridad, gastos, paquete del auditor, 7 perfiles de ERP). Parte de sus cambios aún no está confirmada.
  - `worktree-agent-aa860b5a1fdef8678`: Marketing y Dirección (revisor de afirmaciones, voz de marca, calendario editorial, registro de IA, acuerdos, OKR, portafolio, paquete de consejo sellado, captura de presupuesto). Sin pantallas.
  - `worktree-agent-ac74d026aa8d8a1ff`: Ventas y Atención (lista de precios, matrices de descuento y compensación, CRM, casos con SLA, CSAT/NPS, base de conocimiento, queja PROFECO, renovaciones, pronóstico, traspasos). Pantallas sin confirmar.
  - `worktree-agent-af2ff0286f2ff3b5c`: paquetes de Marketing, TI y Dirección, primera semana, modo práctica, criterios de éxito, campeón, datos de ejemplo de 10 profesiones.
  - `worktree-agent-a42e4d5486ed6692a`: Slack, complemento de Gmail y API propia con aplicaciones. No es de ningún departamento en particular (ver «Transversales no departamentales»).

## 1. Resumen: obligatorios por departamento

Total = 12 transversales + los específicos de cada departamento.

| Departamento | Obligatorios | HECHO | EN RAMA | PARCIAL | FALTA | % listo en `main` (HECHO) |
|---|---:|---:|---:|---:|---:|---:|
| Dirección / PMO | 19 | 6 | 9 | 3 | 1 | 32 % |
| Finanzas / Contabilidad | 25 | 9 | 12 | 4 | 0 | 36 % |
| Tesorería | 18 | 3 | 2 | 9 | 4 | 17 % |
| Compras | 20 | 4 | 8 | 7 | 1 | 20 % |
| RR. HH. (nómina, reclutamiento, formación) | 24 | 16 | 3 | 4 | 1 | 67 % |
| Legal | 20 | 15 | 3 | 2 | 0 | 75 % |
| Cumplimiento / Riesgos / Auditoría interna | 21 | 7 | 1 | 8 | 5 | 33 % |
| Ventas / Comercial | 20 | 5 | 12 | 2 | 1 | 25 % |
| Atención al cliente | 20 | 7 | 11 | 1 | 1 | 35 % |
| Marketing / Comunicación | 21 | 3 | 13 | 3 | 2 | 14 % |
| Operaciones / Logística / Cadena de suministro | 20 | 4 | 3 | 7 | 6 | 20 % |
| Calidad y Seguridad e Higiene (EHS) | 18 | 2 | 0 | 2 | 14 | 11 % |
| TI / Service desk | 20 | 5 | 5 | 6 | 4 | 25 % |
| **Total** | **266** | **86** | **82** | **58** | **40** | **32 %** |

Solo los obligatorios **específicos** (sin las 12 transversales):

| Departamento | Específicos | HECHO | EN RAMA | PARCIAL | FALTA |
|---|---:|---:|---:|---:|---:|
| Dirección / PMO | 7 | 2 | 5 | 0 | 0 |
| Finanzas / Contabilidad | 13 | 2 | 8 | 3 | 0 |
| Tesorería | 6 | 1 | 2 | 2 | 1 |
| Compras | 8 | 0 | 3 | 5 | 0 |
| RR. HH. (nómina, reclutamiento, formación) | 12 | 8 | 0 | 3 | 1 |
| Legal | 8 | 7 | 0 | 1 | 0 |
| Cumplimiento / Riesgos / Auditoría interna | 9 | 5 | 1 | 2 | 1 |
| Ventas / Comercial | 8 | 1 | 7 | 0 | 0 |
| Atención al cliente | 8 | 2 | 6 | 0 | 0 |
| Marketing / Comunicación | 9 | 1 | 8 | 0 | 0 |
| Operaciones / Logística / Cadena de suministro | 8 | 1 | 0 | 4 | 3 |
| Calidad y Seguridad e Higiene (EHS) | 6 | 0 | 0 | 1 | 5 |
| TI / Service desk | 8 | 2 | 1 | 4 | 1 |
| **Total** | **110** | **32** | **41** | **25** | **12** |

Lectura rápida:

- **Los dos departamentos con más cobertura hoy** son RR. HH. y Legal (el trabajo de `hrlegal/` ya está en `main` y tiene pantalla). Finanzas, Compras, Ventas y Atención están casi completos **en ramas**: la tarea es fusionar y poner pantalla.
- **Sin nada en ninguna parte:** Calidad y EHS (no hay profesión, paquete, rol, ciclo ni objeto); Operaciones tiene paquete genérico pero no S&OP, conteo, carta porte ni conexión a SAP MM/WM; TI tiene paquete en rama pero no flujo joiner-mover-leaver con disparador, ITSM ni activos; Tesorería y Cumplimiento/Auditoría interna **no existen como profesión**.
- **Transversales débiles:** calendario de ciclos solo para 5 profesiones de 10 con paquete; glosario no cubre Atención, Marketing ni Dirección; los pedidos del paquete no usan formularios guiados.

## 2. Obligatorios transversales (lo que todo departamento necesita)

Matriz de estado por departamento (H = HECHO, R = EN RAMA, P = PARCIAL, F = FALTA). La evidencia de cada fila está debajo.

| # | Transversal | Dir | Fin | Tes | Com | RRHH | Leg | Cum | Ven | Ate | Mkt | Ope | Cal | TI |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| X1 | Paquete listo | R | H | P | H | H | H | P | H | H | R | P | F | R |
| X2 | Primera semana y campeón | R | R | F | R | R | R | F | R | R | R | R | F | R |
| X3 | Datos de ejemplo | R | H | P | R | R | R | F | R | R | R | R | F | R |
| X4 | Glosario | F | H | P | H | H | H | P | H | F | F | H | P | H |
| X5 | Calendario de ciclos | H | H | P | F | H | H | P | F | H | F | F | F | F |
| X6 | Cadena de aprobación | P | R | P | R | H | H | P | R | R | R | F | F | F |
| X7 | Métricas de éxito | R | R | F | R | R | R | F | R | R | R | R | F | R |
| X8 | Pantalla en Mi departamento | P | R | P | R | H | H | P | R | R | P | F | F | F |
| X9 | Sugerencias en el chat | H | H | P | P | H | H | P | P | H | P | P | F | P |
| X10 | Trazabilidad | H | H | H | H | H | H | H | H | H | H | H | H | H |
| X11 | Mi plantilla | H | H | H | H | H | H | H | H | H | H | H | H | H |
| X12 | Formularios guiados en el paquete | P | P | F | P | P | P | F | P | P | P | P | F | P |

### X1. Paquete listo: rol + 7-8 pedidos + 4 tareas recurrentes, en 3 idiomas

- **Por qué es obligatorio:** Cada departamento arranca con su trabajo ya escrito, no con una página en blanco (auditoría 12-13 §2.1 y cambio #9).
- **Evidencia:** main: `backend/internal/deptpacks/packs/{accounting,hr,legal,operations,procurement,sales,support}.json`; en rama `worktree-agent-af2ff0286f2ff3b5c` (fusión ya en el índice de main, sin confirmar): `direction.json`, `it_support.json`, `marketing.json` + `roles/templates/{marketing,it_support}.json`. Operaciones es genérico (5 pedidos del 12-13 ampliados a 8, sin S&OP, conteo ni carta porte). Tesorería y Auditoría interna solo tienen plantilla de rol (`roles/templates/finance_treasury.json`, `internal_auditor.json`), sin paquete ni profesión (`roles/professions.go`).
- **Estado por departamento:** Dirección EN RAMA; Finanzas HECHO; Tesorería PARCIAL; Compras HECHO; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas HECHO; Atención al cliente HECHO; Marketing EN RAMA; Operaciones PARCIAL; Calidad y Seguridad e Higiene FALTA; TI EN RAMA.

### X2. Primera semana, modo práctica, campeón y retiro de pedidos sin uso

- **Por qué es obligatorio:** Los despliegues que funcionan empiezan por el flujo del propio equipo, con campeones y formación (auditoría 12-13 §2.1 y §2.7; BCG: más de 5 h de formación sube de 67 % a 79 % el uso regular).
- **Evidencia:** Solo en rama `worktree-agent-af2ff0286f2ff3b5c` (en fusión): `backend/internal/deptstart/` (`data/weekone.json` para 10 profesiones: accounting, procurement, hr, sales, support, legal, operations, marketing, it_support, direction), migraciones 1460 y 1461, `frontend/src/components/department-home/StartTab.tsx`, `simple/FirstWeekCard.tsx`. Tesorería, Auditoría interna y Calidad/EHS no tienen profesión, así que no entran.
- **Estado por departamento:** Dirección EN RAMA; Finanzas EN RAMA; Tesorería FALTA; Compras EN RAMA; RR. HH. EN RAMA; Legal EN RAMA; Cumplimiento FALTA; Ventas EN RAMA; Atención al cliente EN RAMA; Marketing EN RAMA; Operaciones EN RAMA; Calidad y Seguridad e Higiene FALTA; TI EN RAMA.

### X3. Datos de ejemplo del departamento (ficticios, que cuadran, con diferencias plantadas)

- **Por qué es obligatorio:** Sin datos de ejemplo el líder no puede probar sin tocar datos reales (auditoría 12-13 §2.1, cambio #10).
- **Evidencia:** main: `backend/internal/demodata/` solo cubre Finanzas (balanza, bancos, intercompañías). Rama `worktree-agent-af2ff0286f2ff3b5c`: `demodata/departments.go` (+ `_en`, `_pt`) para 10 profesiones en CSV, XLSX, DOCX y PDF.
- **Estado por departamento:** Dirección EN RAMA; Finanzas HECHO; Tesorería PARCIAL; Compras EN RAMA; RR. HH. EN RAMA; Legal EN RAMA; Cumplimiento FALTA; Ventas EN RAMA; Atención al cliente EN RAMA; Marketing EN RAMA; Operaciones EN RAMA; Calidad y Seguridad e Higiene FALTA; TI EN RAMA.

### X4. Glosario del oficio por país (MX/ES), editable por el líder e inyectado al agente

- **Por qué es obligatorio:** El jargon es la identidad del oficio; un agente que dice «factura» donde el equipo dice «CFDI de ingreso PPD» se descarta (auditoría 12-13 §2.5).
- **Evidencia:** main: `backend/internal/glossary/starters.go` trae paquetes para Finanzas MX/ES, RR. HH. MX/ES, Legal MX/ES, Ventas MX/ES, Operaciones MX/ES, Compras MX/ES y TI. Faltan Atención al cliente, Marketing, Dirección, Tesorería, Cumplimiento y Calidad/EHS (Operaciones trae algunos términos de seguridad, no un paquete EHS).
- **Estado por departamento:** Dirección FALTA; Finanzas HECHO; Tesorería PARCIAL; Compras HECHO; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas HECHO; Atención al cliente FALTA; Marketing FALTA; Operaciones HECHO; Calidad y Seguridad e Higiene PARCIAL; TI HECHO.

### X5. Calendario de ciclos del departamento por país (con fuente y fecha de revisión) y tareas de un clic

- **Por qué es obligatorio:** Cada departamento vive de su calendario: día 17 fiscal MX, SII a 4 días, corte de nómina, cierre en días hábiles, S&OP mensual (auditoría 12-13 §2.3).
- **Evidencia:** main: `backend/internal/cycles/` (días hábiles y festivos MX, ES, CO, CL, AR, PE en `data/`; plantillas en `templates/{accounting,direction,hr,legal,support}.json`; `InferProfession` en `service.go` solo reconoce RR. HH., Legal, Atención, Finanzas y Dirección). No hay plantilla para Compras, Ventas, Operaciones, Marketing, TI, Tesorería (solo hereda la de Finanzas por palabra clave), Cumplimiento (la de Legal trae el trimestral) ni Calidad/EHS.
- **Estado por departamento:** Dirección HECHO; Finanzas HECHO; Tesorería PARCIAL; Compras FALTA; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas FALTA; Atención al cliente HECHO; Marketing FALTA; Operaciones FALTA; Calidad y Seguridad e Higiene FALTA; TI FALTA.

### X6. Cadena de aprobación que copia cómo se firma hoy (preparador, revisor, firmante; monto y centro de costo; poder)

- **Por qué es obligatorio:** Cada departamento ya tiene su cadena y modelarla desde cero es fricción (auditoría 12-13 §2.4; `aprobaciones-y-control.md` #1 y #2).
- **Evidencia:** main: aprobador por oficina y árbol (`policy/approver.go`, `deptdefaults/`), segregación (`policy/sod.go`), RR. HH.: `application/peopledecision.go`; Legal: matriz de poderes (`hrlegal/signing.go`). En rama `worktree-agent-a4013408fed5c14ba` (cambios sin confirmar en su árbol): matriz de autoridad importable (`policy/authority.go`, `application/authority_flow.go`) y deberes de compra a pago. En rama `worktree-agent-ac74d026aa8d8a1ff` y `worktree-agent-aa860b5a1fdef8678`: matriz de descuentos y de compensaciones (`policy/pricing_ext.go`), revisor de afirmaciones de Marketing (`contentops/claims.go`), paquete de consejo sellado (`directionops/boardpack.go`). Sin cadena propia para Operaciones, TI (CAB) ni Calidad.
- **Estado por departamento:** Dirección PARCIAL; Finanzas EN RAMA; Tesorería PARCIAL; Compras EN RAMA; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas EN RAMA; Atención al cliente EN RAMA; Marketing EN RAMA; Operaciones FALTA; Calidad y Seguridad e Higiene FALTA; TI FALTA.

### X7. Métricas de éxito del departamento precargadas (en el piloto y en «Mi departamento»)

- **Por qué es obligatorio:** No hay fuente de qué miden los corporativos por departamento: los indicadores son de oficio y se validan con el cliente (auditoría 12-13 §2.8).
- **Evidencia:** Rama `worktree-agent-af2ff0286f2ff3b5c`: `deptstart/data/criteria.json` (4 criterios para cada una de 10 profesiones) y `frontend/src/components/direction/PilotsPanel.tsx`. main solo tiene la medición genérica (`outcomes/`, `pilots/`).
- **Estado por departamento:** Dirección EN RAMA; Finanzas EN RAMA; Tesorería FALTA; Compras EN RAMA; RR. HH. EN RAMA; Legal EN RAMA; Cumplimiento FALTA; Ventas EN RAMA; Atención al cliente EN RAMA; Marketing EN RAMA; Operaciones EN RAMA; Calidad y Seguridad e Higiene FALTA; TI EN RAMA.

### X8. Pantalla en «Mi departamento» donde el líder no técnico gestiona lo suyo

- **Por qué es obligatorio:** El líder gestiona su rama; lo que ve lo decide el servidor, la pantalla solo lo presenta (CLAUDE.md, niveles de vista).
- **Evidencia:** main: `frontend/src/components/department-home/` tiene pestañas genéricas (Resumen, Calendario, Gente, Agentes, Archivos, Reglas, Presupuesto, Subdepartamentos, Actividad); la única pantalla propia de un oficio es `/juridico-rrhh` (`components/hrlegal/HrLegalPanel.tsx`, enlazada desde `SummaryTab.tsx`). Dirección: `components/direction/` (adopción, resultados, pilotos, oleadas, SLO, cargos). En rama y sin confirmar: Finanzas `components/finance/FinanceReportPanel.tsx` (`worktree-agent-afeead4a55ae2a577`), cotejo de compras `components/finance/FinanceP2P.tsx` (`worktree-agent-a4013408fed5c14ba`, sin confirmar), Ventas y Atención `components/department-home/sales/*` (`worktree-agent-ac74d026aa8d8a1ff`, sin confirmar). Marketing y Dirección/PMO: solo `frontend/src/lib/bizworkApi.ts` y `bizworkLogic.ts` (`worktree-agent-aa860b5a1fdef8678`), sin pantalla. Operaciones, TI y Calidad/EHS: nada.
- **Estado por departamento:** Dirección PARCIAL; Finanzas EN RAMA; Tesorería PARCIAL; Compras EN RAMA; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas EN RAMA; Atención al cliente EN RAMA; Marketing PARCIAL; Operaciones FALTA; Calidad y Seguridad e Higiene FALTA; TI FALTA.

### X9. Sugerencias en el chat por rol y momento del ciclo

- **Por qué es obligatorio:** El empleado busca la tarea que tiene pendiente esta semana (auditoría 12-13 §2.1; cambio #2).
- **Evidencia:** main: `GET /me/suggestions` y `cycles/suggest.go` solo producen sugerencias para los departamentos con plantilla de ciclo (X5); los demás ven solo la biblioteca de pedidos del paquete.
- **Estado por departamento:** Dirección HECHO; Finanzas HECHO; Tesorería PARCIAL; Compras PARCIAL; RR. HH. HECHO; Legal HECHO; Cumplimiento PARCIAL; Ventas PARCIAL; Atención al cliente HECHO; Marketing PARCIAL; Operaciones PARCIAL; Calidad y Seguridad e Higiene FALTA; TI PARCIAL.

### X10. Trazabilidad: fuente exacta (archivo, página, celda), «qué hizo» y señales de revisión en cada respuesta

- **Por qué es obligatorio:** Auditoría interna pregunta «¿qué preparó, quién revisó y de dónde sale cada cifra?» (auditoría 12-13 #26; revisión competitiva fila 6 y 20).
- **Evidencia:** main (HECHO para todos, es transversal): `backend/internal/evidence/`, `chatread/`, `sessiontrace/`, `audit/chain.go`, fusión 7ce404ec «exact sources verified by the server, review signals per figure, plain Qué hizo trace».
- **Estado por departamento:** Dirección HECHO; Finanzas HECHO; Tesorería HECHO; Compras HECHO; RR. HH. HECHO; Legal HECHO; Cumplimiento HECHO; Ventas HECHO; Atención al cliente HECHO; Marketing HECHO; Operaciones HECHO; Calidad y Seguridad e Higiene HECHO; TI HECHO.

### X11. «Mi plantilla»: el departamento sube su Excel o Word modelo y todo sale en ese formato

- **Por qué es obligatorio:** Excel y Word son el sistema real de Finanzas, Compras, RR. HH., Ventas y Operaciones (auditoría 12-13 §2.2, cambio #4).
- **Evidencia:** main (HECHO para todos): `backend/internal/doctemplate/`, `officedoc/` (PowerPoint y Word con cambios controlados), `frontend/src/components/dept/DeptTemplates.tsx`; fusión b8899fe7 y 23473dcb.
- **Estado por departamento:** Dirección HECHO; Finanzas HECHO; Tesorería HECHO; Compras HECHO; RR. HH. HECHO; Legal HECHO; Cumplimiento HECHO; Ventas HECHO; Atención al cliente HECHO; Marketing HECHO; Operaciones HECHO; Calidad y Seguridad e Higiene HECHO; TI HECHO.

### X12. Los pedidos del paquete como formularios guiados (campos tipados, archivo, lista), no solo huecos de texto

- **Por qué es obligatorio:** Reduce el error del no técnico (revisión competitiva fila 8; auditoría 12-13 cambio #1).
- **Evidencia:** main tiene la capacidad (`requestlib/forms.go`, tipos text, number, date, choice, person, file, department), pero los JSON de `deptpacks/packs/*.json` solo traen `agent_role` y `i18n` (título y texto con `{{huecos}}`): ningún paquete la usa todavía. La rama de ventas añade formularios de traspaso (`handoffs/`).
- **Estado por departamento:** Dirección PARCIAL; Finanzas PARCIAL; Tesorería FALTA; Compras PARCIAL; RR. HH. PARCIAL; Legal PARCIAL; Cumplimiento FALTA; Ventas PARCIAL; Atención al cliente PARCIAL; Marketing PARCIAL; Operaciones PARCIAL; Calidad y Seguridad e Higiene FALTA; TI PARCIAL.

### Transversales no departamentales (contexto)

- Presencia en Teams y complementos de Word, Excel, PowerPoint y Outlook, con aprobación desde el mensaje y el tenant demostrado por un administrador de Microsoft: HECHO en `main` (`backend/internal/m365/`, fusión e2e0f7d8).
- Dictado por voz transcrito por el runtime con la política de proveedor de la empresa (sin llamada directa a Gemini): HECHO (`voice/`, `POST /v1/transcribe`, fusión c384d39c).
- Tareas programadas por la propia persona desde el chat y extracción a tablas desde carpetas vigiladas: HECHO (`mytasks/`, `extractions/`, fusión 3ecf4a1d).
- Slack de doble vía, complemento de Gmail y API propia con aplicaciones, claves, OAuth PKCE y SDK: EN RAMA `worktree-agent-a42e4d5486ed6692a` (`slackapp/`, `gmailaddon/`, `publicapi/`, `entryask/`). `CLAUDE.md` dice que Slack y Gmail «siguen fuera»; según el encargo esta rama está en fusión, así que **hay que actualizar esa frase de `CLAUDE.md`** al fusionar.
- Preparación SOC 2, ISO 27001 e ISO 42001 de la propia plataforma (`docs/compliance/gaps.md`, 23 brechas, 12 de prioridad A): son brechas de proceso nuestras y no cuentan como obligatorios de los departamentos del cliente. Se cruzan solo con Cumplimiento (C1, C3).

## 3. Por departamento: obligatorios específicos, estado y evidencia

### 3.1 Dirección / PMO

Obligatorios: 19 (7 específicos + 12 transversales). HECHO 6, EN RAMA 9, PARCIAL 3, FALTA 1.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| D1 | Acta de reunión a acuerdos con responsable y fecha relativa, seguimiento entre reuniones y compromisos vencidos | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `directionops/agreements.go`, `meetings/relative.go`, `meetings/service_minutes.go`. main: `meetings/` (sala de juntas) sin seguimiento entre reuniones. | La dirección vive de reuniones → acciones → responsables (`marketing-y-direccion.md` §3.7; PMI: informe de estatus automatizado es el mejor punto de entrada). |
| D2 | OKR con métrica, meta, valor desde datos y check-in | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `directionops/okr.go`. main: `goals/` solo guarda el «para qué» de la empresa, sin métrica. | OKR/KPI y cuadro de mando son el eje del comité ejecutivo (`marketing-y-direccion.md` §3.2). |
| D3 | Estatus consolidado de proyectos y portafolio, con importación del plan desde Excel | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `directionops/status.go`, `directionops/planimport.go`, `bizrec/` (migración 1500). main: `projects/` (proyectos largos con trabajo paralelo) sin vista de portafolio. | El PMO se mueve en Excel y Project; el informe consolidado con semáforo es el quick win nº 4 (`2026-12-13` §3.10). |
| D4 | Paquete de consejo sellado, en PowerPoint con la plantilla de la empresa y fuentes por cifra | **EN RAMA** | PowerPoint con plantilla HECHO en main (`officedoc/`, fusión 23473dcb; solicitud «Presentación del consejo (PPTX)» en `deptpacks/packs/direction.json`, rama `worktree-agent-af2ff0286f2ff3b5c`). Sellado y modo «borrador para el secretario»: rama `worktree-agent-aa860b5a1fdef8678` (`directionops/boardpack.go`). | El consejo recibe un paquete firmado y cerrado; la seguridad existe, el flujo no (`marketing-y-direccion.md` §3.3). |
| D5 | Presupuesto anual del negocio: captura por departamento y consolidado con comprobación de sumas | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `directionops/budget.go`. main: `procurement/budget.go` es el presupuesto de uso de la plataforma, no el financiero del cliente; `workflows/budget_planning.json` es narrativo. | Planeación y presupuesto de octubre a diciembre (`2026-12-13` §3.10); ciclo en `cycles/templates/direction.json`. |
| D6 | Vista de toda la empresa: todos los departamentos, adopción, resultados, oleadas, pilotos, cargos y SLO | **HECHO** | `frontend/src/components/direction/` (`AdoptionTab`, `OutcomesPanel`, `RolloutPanel`, `PilotsPanel`, `ChargebackPanel`, `SloPanel`, `DirectionTree`), `components/company-home/`, `backend/internal/{rollout,pilots,outcomes,chargeback,slo}`. | Meta del dueño: Dirección ve todos los departamentos y la oficina General (CLAUDE.md). |
| D7 | Funciones de Dirección asignables sin hacer administrador (negocio, TI, cumplimiento, finanzas) y reglas que bajan por el árbol | **HECHO** | `backend/internal/governance/`, `policy/governance.go`, `offices/approvers.go`, `deptdefaults/`. | Decisión del dueño 2026-12-07 (CLAUDE.md). |

**Transversales de este departamento:** X1 EN RAMA, X2 EN RAMA, X3 EN RAMA, X4 FALTA, X5 HECHO, X6 PARCIAL, X7 EN RAMA, X8 PARCIAL, X9 HECHO, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Tablero de compromisos del consejo con voto y actas sellados por el secretario.
- Plantilla de decisión estratégica con alternativas (registro de decisiones, solo existe como pedido en rama).
- Panel de seguimiento de inversiones o iniciativas con retorno.

### 3.2 Finanzas / Contabilidad

Obligatorios: 25 (13 específicos + 12 transversales). HECHO 9, EN RAMA 12, PARCIAL 4, FALTA 0.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| F1 | Lector de CFDI 4.0 (ingreso, pago 2.0, nómina 1.2) y Facturae a tabla, con marcas y revisión humana | **EN RAMA** | Rama `worktree-agent-afeead4a55ae2a577`: `backend/internal/cfdi/` (`parse.go`, `facturae.go`, `register.go`, `flags.go`, `workbook.go`) y `safexml/`. main no lee XML de CFDI. | El CFDI XML es el documento de Contabilidad y AP en México; sin él el cierre es manual (`finanzas-y-compras.md` §2 y §12 #1). |
| F2 | Extractos bancarios: CSV/xlsx, MT940, CAMT.053, Norma 43, con mapeo recordado por cuenta y saldo verificado | **EN RAMA** | CSV/xlsx HECHO en main (`artifacts/statement_import.go`). MT940, CAMT.053, Norma 43 y mapeo por cuenta en rama `worktree-agent-afeead4a55ae2a577`: `bankstmt/`, migración 1470. | Extractos y layouts propios de cada banco son la entrada diaria de Tesorería y de la conciliación (`finanzas-y-compras.md` §5). |
| F3 | Conciliación determinista en 3 capas (exacta, con tolerancia, dudosa) entregada en el Excel del cliente, con revisión | **EN RAMA** | Rama `worktree-agent-afeead4a55ae2a577`: `recon/` (`recon.go`, `explain.go`, `workbook.go`), `reconreview/`, `finreport/` y acción `fs.finance_report`. main: skill `bank-reconciliation` solo redactada. | El emparejamiento debe ser determinista en código y el modelo solo propone los dudosos (`finanzas-y-compras.md` §6). |
| F4 | Cierre mensual con checklist, estados, excepciones y firmas separadas (preparador ≠ revisor ≠ contralor) | **PARCIAL** | main: `catalog/data/workflows/month_close.json`, `catalog/data/teams/month_close.json`, `policy/sod.go` (separación) y calendario de cierre en `cycles/templates/accounting.json`. Falta el objeto «cierre» con estados por tarea y excepciones (auditoría 12-13 cambio #30). | El 53 % cierra en 6 días hábiles; el cierre es el ciclo central de Finanzas (`2026-12-13` §3.1). |
| F5 | Validación fiscal de clientes y proveedores: RFC/régimen/CP/uso de CFDI (MX) y NIF/CIF/NIE/VIES (ES) | **PARCIAL** | MX HECHO: `finrules/fiscal.go` (`ValidateMX`, con aviso de que no consulta al SAT), `api/fincontrols.go`. ES FALTA: no hay validación de NIF/CIF/NIE ni VIES en main ni en ninguna rama. | España es un mercado objetivo y el alta de proveedor/cliente exige NIF válido (cambio #16 de `2026-12-13`). |
| F6 | Salida de pólizas en el layout de importación del ERP (CONTPAQi, Aspel, SAP, NetSuite) y perfiles de ERP/contabilidad | **EN RAMA** | Rama `worktree-agent-afeead4a55ae2a577`: `polizas/` (`fromcfdi.go`, `polizas.go`). Rama `worktree-agent-a4013408fed5c14ba`: `erpprofiles/profiles_more.go` (CONTPAQi, Aspel, SAP Business One, Oracle Fusion, Business Central, Sage, A3). main: `erpprofiles/profiles.go` (SAP S/4HANA, NetSuite, Dynamics 365, Odoo). | En México dominan CONTPAQi y Aspel y todo se sube al ERP por layout (`finanzas-y-compras.md` §12 #10 y #11). |
| F7 | Pre-validación de contabilidad electrónica (catálogo y balanza) antes del envío | **EN RAMA** | Rama `worktree-agent-afeead4a55ae2a577`: `contelec/`. | Obligación mensual en México, segundo mes posterior (`2026-12-13` §2.3). |
| F8 | Cobranza: antigüedad de saldos, niveles por días y promesas rotas, escalamiento con aprobación | **HECHO** | `backend/internal/finrules/collections.go`, `application/fin_collections.go`, `catalog/data/workflows/collections.json`, pedido «Cuentas por cobrar vencidas» en `packs/accounting.json`. | DSO y cobranza son métrica y ciclo semanal de Finanzas (`finanzas-y-compras.md` §3). |
| F9 | Cuentas por pagar: cotejo factura, orden y recepción, propuesta de pagos y cambio de banco de proveedor con verificación | **EN RAMA** | Cambio de banco HECHO: `workflows/supplier_bank_change.json`, `policy/sod.go`. Cotejo de 3 vías y flujo compra a pago en rama `worktree-agent-a4013408fed5c14ba`: `finrules/threeway.go`, `finrules/matchdocs.go`, `application/p2p.go`, `workflows/purchase_to_pay.json`, `api/finance_p2p.go`. | Fraude de cuenta cambiada y facturas sin OC son los riesgos nº 1 de AP (`finanzas-y-compras.md` §2). |
| F10 | Gastos y viáticos con política por país y lector de recibos | **EN RAMA** | Rama `worktree-agent-a4013408fed5c14ba`: `application/expenses.go`, `finrules/expenses.go`; `finrules/expense_receipt.go` sin confirmar. main: `workflows/expense_audit.json`. | Viáticos y gastos de empleados son volumen alto en todo corporativo (`finanzas-y-compras.md` §9.4). |
| F11 | Estado de resultados desde facturas con cuadre por código | **HECHO** | `backend/internal/invoicepnl/` (`pnl.go`, `sheet.go`). | El número tiene que cuadrar al centavo y el cálculo lo hace el código, no el modelo (principio de `2026-12-13` §3.1). |
| F12 | FP&A: presupuesto contra real, variaciones y consolidado de las plantillas de las áreas | **PARCIAL** | main: pedido «Variaciones contra el presupuesto», skills `budget-vs-actual` y `variance-analysis`, `workflows/budget_planning.json` (narrativo). El consolidado de plantillas es de la rama `worktree-agent-aa860b5a1fdef8678` (`directionops/budget.go`) y cubre captura, no variaciones por centro de costo. | FP&A reporta a dirección cada mes (`finanzas-y-compras.md` §8). |
| F13 | Paquete exportable para el auditor por periodo («qué preparó, quién revisó») | **EN RAMA** | Rama `worktree-agent-a4013408fed5c14ba`: `audit/periodpack.go`, `api/finance_pack.go`. main: `audit/chain.go`, `audit/bundle.go`. | Auditoría pregunta qué tiene permitido aprobar cada sistema y quién revisó (`finanzas-y-compras.md` §12 #16). |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 HECHO, X4 HECHO, X5 HECHO, X6 EN RAMA, X7 EN RAMA, X8 EN RAMA, X9 HECHO, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Consulta viva de estatus del CFDI ante el SAT, listas 69-B y 32-D (conector opcional con revisión mensual).
- Verifactu y factura electrónica B2B de España (fechas contradictorias en las fuentes: no verificado).
- Conciliación de proveedores y clientes contra el estado de cuenta de la contraparte; conciliación intercompañía.
- Facturación de salida y timbrado: se prepara el borrador, el timbrado queda en el ERP o el PAC (no se promete).
- Consolidación multi-entidad y tipo de cambio oficial.

### 3.3 Tesorería

Obligatorios: 18 (6 específicos + 12 transversales). HECHO 3, EN RAMA 2, PARCIAL 9, FALTA 4.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| T1 | Posición de caja diaria a partir del extracto, en cualquier formato, con saldo verificado | **EN RAMA** | Mismos formatos que F2: `bankstmt/` en rama `worktree-agent-afeead4a55ae2a577`; base CSV/xlsx en main. | La posición de caja es el ritmo diario de Tesorería (`finanzas-y-compras.md` §5). |
| T2 | Pronóstico de caja a 13 semanas con supuestos escritos y calendario de pagos | **PARCIAL** | Solo la skill redactada `cash-flow-forecast` (`backend/internal/skills/builtin/es/cash-flow-forecast`). No hay objeto de pronóstico, ni lectura del calendario de pagos del Excel como tabla. | Pronóstico de 13 semanas semanal (`finanzas-y-compras.md` §5, quick win 2). |
| T3 | Propuesta de pagos con firma mancomunada por monto y apoderado, lista de beneficiarios y preparador ≠ liberador; sin escritura al banco | **PARCIAL** | main: `policy/sod.go` (`bank_data`, `bank_approval`), pedido «Propuesta de pagos a proveedores». Rama `worktree-agent-a4013408fed5c14ba`: matriz de autoridad por monto (`policy/authority.go`). Falta la lista de beneficiarios autorizados y los límites por apoderado de tesorería; no hay archivo de pago (pain.001, Cuaderno 34) y no se necesita mientras el pago lo libere el banco. | Firmas mancomunadas con límites por apoderado y doble autorización internacional (`finanzas-y-compras.md` §5). |
| T4 | Movimientos atípicos: repetidos, fuera de horario, a una cuenta nueva, importes redondos | **FALTA** | No hay detección sobre movimientos bancarios. Existen señales de facturas en `cfdi/flags.go` (rama `worktree-agent-afeead4a55ae2a577`), que no sirven para el extracto. | Quick win 3 de Tesorería y control contra fraude (`finanzas-y-compras.md` §5). |
| T5 | Conciliación bancaria diaria | **EN RAMA** | `recon/` y `reconreview/` (rama `worktree-agent-afeead4a55ae2a577`), igual que F3. | Conciliación diaria es control de Tesorería (`finanzas-y-compras.md` §5). |
| T6 | Alerta de fraude por cuenta bancaria cambiada, con verificación por llamada | **HECHO** | `workflows/supplier_bank_change.json`, `policy/sod.go`, `finrules/` (señal reforzada), `application/fin_onboarding.go`. | Fraude de cuenta cambiada es el riesgo principal (`finanzas-y-compras.md` §5 y §12 #23). |

**Transversales de este departamento:** X1 PARCIAL, X2 FALTA, X3 PARCIAL, X4 PARCIAL, X5 PARCIAL, X6 PARCIAL, X7 FALTA, X8 PARCIAL, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 FALTA.

**Extras opcionales (no bloquean la adopción):**

- Archivos de pago bancario (pain.001, Cuaderno 34, layouts de banco MX): hoy la liberación la hace el banco.
- Coberturas, inversiones y financiamiento (límites por política del consejo).
- Confirmaciones bancarias para auditoría.
- Conector a Kyriba, GTreasury o SAP Treasury.

### 3.4 Compras

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 4, EN RAMA 8, PARCIAL 7, FALTA 1.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| P1 | Requisición a solicitud de cotización y comparativo de cotizaciones como tabla estándar | **PARCIAL** | main: pedidos «Solicitud de cotización» y «Comparar cotizaciones de proveedores» (`packs/procurement.json`), skills `rfq-request` y `vendor-comparison`, flujo `supplier_selection.json`. El comparativo sale como texto, no como tabla con criterios (cambio nº 2 de `2026-12-13` §3.2). | Quick wins 1 y 2 de Compras; empezar por cotizaciones y cotejo reduce fricción (Coupa, oct. 2026). |
| P2 | Orden de compra con aprobación por monto y centro de costo (matriz de autoridad con vista «quién aprobaría») | **EN RAMA** | Rama `worktree-agent-a4013408fed5c14ba`: `policy/authority.go`, `application/authority_flow.go` (cambios sin confirmar en su árbol). | En SAP el aprobador sale del centro de costo (`aprobaciones-y-control.md` #1 y #2). |
| P3 | Cotejo de tres vías (orden, recepción, factura) con tolerancias y lista de excepciones | **EN RAMA** | Rama `worktree-agent-a4013408fed5c14ba`: `finrules/threeway.go`, `application/p2p.go`, `workflows/purchase_to_pay.json`, `api/finance_p2p.go`; pantalla `components/finance/FinanceP2P.tsx` sin confirmar. | Cotejo de facturas es el primer caso de uso recomendado en Compras (`finanzas-y-compras.md` §9.3). |
| P4 | Segregación de funciones de compra a pago (solicitar, aprobar, recibir, registrar, pagar; una persona con dos cuentas) | **EN RAMA** | Rama `worktree-agent-a4013408fed5c14ba`: `policy/sod.go`, `application/sod.go`. main solo cubre el lado financiero. | Control SOX y de auditoría interna (`finanzas-y-compras.md` §12 #7). |
| P5 | Alta y evaluación de proveedor: validación fiscal, lista de sanciones, documentos con vigencias y cambio de banco | **PARCIAL** | main: `workflows/supplier_bank_change.json`, `finrules/screening.go` (con listas que carga la empresa; sin lista viva), `finrules/fiscal.go`, `application/fin_onboarding.go`. Falta la ficha de proveedor con documentos y vigencias (cambio nº 5 de `2026-12-13` §3.2). | Alta de proveedor es control de Compras y de Finanzas a la vez (`finanzas-y-compras.md` §9.2). |
| P6 | Contratos marco: consumo, precios y vencimientos, y compras fuera de contrato | **PARCIAL** | Vencimientos y avisos HECHO en main (`hrlegal/contracts.go`, calendario de contratos). Consumo contra contrato, precios pactados y desvíos: FALTA (`finanzas-y-compras.md` §12 #24). | Compras fuera de contrato es el segundo quick win recomendado (`2026-12-13` §3.2). |
| P7 | Perfil del sistema de compras (SAP MM/Ariba, Coupa, Jaggaer, Oracle, Dynamics) sobre el MCP propio de la empresa | **PARCIAL** | main: `erpprofiles/profiles.go` (SAP S/4HANA, NetSuite, Dynamics 365, Odoo); rama `worktree-agent-a4013408fed5c14ba`: Oracle, SAP B1, Business Central, etc. Ariba, Coupa y Jaggaer: FALTA. | Sistemas de registro de Compras (`2026-12-13` §3.2). |
| P8 | Gasto contra presupuesto por centro de costo (control de compromiso) y evaluación mensual de proveedores | **PARCIAL** | Tareas «Evaluación mensual» y «Gasto contra…» en `packs/procurement.json` como texto. El presupuesto de `procurement/budget.go` es el de uso de la plataforma, no el del cliente. | Ritmo mensual de Compras (`2026-12-13` §3.2). |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 FALTA, X6 EN RAMA, X7 EN RAMA, X8 EN RAMA, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Subastas y RFP competitivas con varios proveedores en línea.
- Catálogo de punch-out y compra guiada (Coupa/Ariba).
- Scorecard de riesgo de proveedor con noticias y finanzas.
- Plan de ahorro por categoría con seguimiento (existe como pedido).

### 3.5 RR. HH. (nómina, reclutamiento, formación)

Obligatorios: 24 (12 específicos + 12 transversales). HECHO 16, EN RAMA 3, PARCIAL 4, FALTA 1.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| H1 | Reclutamiento: de vacante a ficha comparable, sin cribado automático, con lenguaje neutro, rango salarial y decisión humana motivada | **HECHO** | `workflows/hiring_process.json`, `finrules/hiring.go`, `application/peopledecision.go` (quien pidió no puede firmar), pedidos «Filtrar candidatos», «Guía de entrevista» y «Descripción de un puesto» en `packs/hr.json`. | Selección es alto riesgo en el AI Act (anexo III) y RGPD art. 22 exige intervención humana real (`2026-12-13` §2.9). |
| H2 | CV y documentos de la carpeta vigilada a tabla | **HECHO** | `backend/internal/extractions/` (fusión 3ecf4a1d), `triggers/`. | Quick win del cambio #9 del informe de RR. HH. (`rrhh-y-legal.md` §5). |
| H3 | Nómina: revisión previa del archivo (CLABE, RFC, CURP, NSS, IBAN, variaciones y cuadre) solo para el responsable, sin calcular nómina; lectura del CFDI de nómina | **PARCIAL** | Revisión previa HECHO: `hrlegal/payroll.go`. Lectura de CFDI de nómina 1.2: rama `worktree-agent-afeead4a55ae2a577` (`cfdi/parse.go`), sin conectar al flujo de nómina. | Sin timbrado el CFDI de nómina no es deducible; el error en nómina es el de mayor costo (`rrhh-y-legal.md` §1.3 y §1.4). |
| H4 | Transparencia a la representación de los trabajadores (ET art. 64.4.d, AI Act art. 26(7)) y checklist de consulta previa | **HECHO** | `hrlegal/transparency.go`, pestaña «Transparencia» en `components/hrlegal/HrLegalPanel.tsx`. | Desbloquea España; hay sentencia por no informar (`2026-12-13` §2.9). |
| H5 | Decisión sobre personas con firma humana, motivo y cola de revisión | **HECHO** | `application/peopledecision.go`, `intake/intake.go` (categoría en la ficha), `peopledecision_flow_test.go`. | RGPD art. 22 y AI Act empleo (`rrhh-y-legal.md` §3). |
| H6 | Enmascarado de identificadores (CURP, RFC, NSS, DNI, IBAN) y lectura de chats solo con base legal registrada | **HECHO** | `backend/internal/piimode/`, `agent-runtime/app/pii.py`, `backend/internal/chatread/`. | Nueva LFPDPPP (DOF 20-mar-2025) y RGPD (`2026-12-13` §2.9). |
| H7 | Casos laborales confidenciales (acoso, investigación, litigio) con círculo cerrado, bitácora de acceso y conservación legal; relato sensible enrutado al canal propio de la empresa | **HECHO** | `hrlegal/cases.go`, `hrlegal/sensitive.go`, `legalhold/`. Decisión del dueño 2026-12-13: el canal de denuncias es el de la empresa; aquí solo se enruta. | Ley 2/2023 (acuse en 7 días, respuesta en 3 meses) y privacidad de casos (`rrhh-y-legal.md` §1.7 y §2.5). |
| H8 | Alta, cambio y baja de personas (onboarding y offboarding) con entrega a TI y Finanzas | **PARCIAL** | RR. HH. HECHO: `workflows/employee_onboarding.json`, `employee_offboarding.json`, `hrlegal/records.go` (checklist de baja). El aviso automático a TI y Finanzas (joiner-mover-leaver) no está: solo pedidos entre departamentos genéricos (`xreq/`). | Flujo RR. HH. → TI → Finanzas (cambio #25 de `2026-12-13`). |
| H9 | Formación: calendario, constancias y vigencias | **HECHO** | `hrlegal/records.go` (cursos y constancias), `academy/`. | Constancias y calendario de formación (`rrhh-y-legal.md` §1.5, C-17). |
| H10 | Ventanilla de dudas de política con cita a la política | **HECHO** | `backend/internal/desk/`, pedido «Responder una duda sobre una política». | Quick win 3 de RR. HH. |
| H11 | Evaluación de desempeño y compensación: borrador, ciclo anual, registro de cambios salariales y guarda NOM-035 | **PARCIAL** | Pedido «Borrador de evaluación de desempeño», ciclo `hr.eval_launch/eval_close` en `cycles/templates/hr.json`, `hrlegal` (`KindSalaryRec`). Faltan bandas de compensación importables y la regla que impide usar la encuesta NOM-035 para evaluar a personas. | NOM-035-STPS-2018 (`2026-12-13` §2.9). |
| H12 | Perfil de HRIS/ATS (Workday, SuccessFactors, ATS locales) sobre el MCP propio, con ruta «exportar y subir» mientras tanto | **FALTA** | La plantilla `roles/templates/hr.json` declara la herramienta `ats`, pero no hay implementación en `backend/internal/tools/` ni perfil en `erpprofiles/`. La ruta «exportar y subir» ya existe (H2). | Sistemas de registro de RR. HH. (`2026-12-13` §2.6; `rrhh-y-legal.md` §3, fila Conectores). |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 HECHO, X6 HECHO, X7 EN RAMA, X8 HECHO, X9 HECHO, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Pruebas de impacto adverso en filtros de CV (solo si algún día se cribara automáticamente; hoy no).
- Conocimiento del convenio colectivo por archivo aprobado (España).
- Encuesta de clima y análisis de comentarios, con tratamiento propio.
- Planificación de plantilla y rotación.
- Conectores HRIS de escritura.

### 3.6 Legal

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 15, EN RAMA 3, PARCIAL 2, FALTA 0.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| L1 | Revisión de contratos y NDA contra el playbook de cláusulas, con redline en Word con control de cambios y comentarios | **HECHO** | `officedoc/edit_docx.go` (cambios controlados), playbook versionado de cláusulas, herramienta de playbook y paso `contract_review` (commit 66cd6ba1, fusión 23473dcb); `workflows/contract_review.json`; pedidos «Clasificar un NDA», «Revisar un contrato de servicios» en `packs/legal.json`. | Cada sugerencia debe remitir a su fuente (plantilla, contrato previo o regla) (Wolters Kluwer, citado en `2026-12-13` §3.6). |
| L2 | Calendario de vencimientos, renovaciones y preaviso de contratos, con fechas clave citadas | **HECHO** | `hrlegal/contracts.go`, `POST /hr-legal/contracts/extract`, pestaña «Contratos» en `HrLegalPanel.tsx`. | Avisos a 90 y 30 días (`2026-12-13` §3.6, quick win 3). |
| L3 | Matriz de poderes y firma electrónica con archivo de la copia firmada | **HECHO** | `hrlegal/signing.go`, `hrlegal/providers.go` (DocuSign, Adobe Sign y webhook genérico con protección de red). | Firma con poder suficiente (`rrhh-y-legal.md` §2.2). |
| L4 | Registro de tratamientos (RoPA), evaluación de impacto por agente y solicitudes de derechos (ARCO/DSAR) | **HECHO** | `hrlegal/records.go`, `/hr-legal/records`, `/hr-legal/dpia`, `/hr-legal/rights`. | RGPD art. 30 y 35; nueva LFPDPPP (`rrhh-y-legal.md` §2.4). |
| L5 | Conservación legal y búsqueda y exportación de cumplimiento con bitácora de cada búsqueda | **HECHO** | `backend/internal/legalhold/`, `compliance/`, `docretention/`, `audit/bundle.go`. | Litigios y requerimientos (`rrhh-y-legal.md` §2.3). |
| L6 | Canal de denuncias: enrutar a la persona al canal propio de la empresa, con plazos visibles | **HECHO** | `hrlegal/sensitive.go` (`ChannelFor`), `cycles/templates/legal.json` (`legal.es_canal_denuncias`). Decisión del dueño 2026-12-13: no somos el canal. | Ley 2/2023: acuse en 7 días, respuesta en 3 meses. |
| L7 | Avisos periódicos (PLD/LFPIORPI, REPSE) y regulatorio sectorial con fuente y plazo | **PARCIAL** | El recordatorio del día 17 está (`legal.mx_avisos` en `cycles/templates/legal.json`). Falta el flujo que prepara «operaciones del mes → lista para el aviso» y el registro de lo presentado (`catalog/data/workflows/` sin flujo de avisos). | LFPIORPI reformada (17-jul-2025), conservación de 10 años (`2026-12-13` §2.9; cambio #33). |
| L8 | Repositorio de contratos de la empresa (SharePoint, Drive o CLM) leído con los permisos de cada persona | **HECHO** | `backend/internal/m365/`, `drive/`, `extdocs/`, permisos por persona (fusión 1dcf8dc2). Conectores propios de CLM (Ironclad, Icertis): no, y son opcionales. | Decisión de integraciones del dueño 2026-12-07 (CLAUDE.md). |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 HECHO, X6 HECHO, X7 EN RAMA, X8 HECHO, X9 HECHO, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Gestión de expedientes y plazos procesales de litigios (muchos corporativos usan despacho externo).
- Conector con CLM (Ironclad, Icertis) y con registros públicos.
- Gobierno societario: libro de actas y de socios, poderes notariales.
- Vigilancia legislativa (propuestas de indemnización por sustitución por IA en México).

### 3.7 Cumplimiento / Riesgos / Auditoría interna

Obligatorios: 21 (9 específicos + 12 transversales). HECHO 7, EN RAMA 1, PARCIAL 8, FALTA 5.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| C1 | Registro de riesgos con dueño, tratamiento y revisión (operativos, de seguridad y de IA por agente) | **PARCIAL** | Skill `risk-register` (redactada), pedido «Registro de riesgos de un proyecto» (Operaciones), ficha del agente con nivel de riesgo (`intake/intake.go`). No hay objeto de registro con dueño, fecha de revisión ni tratamiento (brecha G-01 de `docs/compliance/gaps.md`). | ISO 27001 cl. 6, ISO 42001 cl. 6, SOC 2 CC3; el corporativo lo pide a su propio equipo (`docs/compliance/gaps.md` G-01). |
| C2 | Matriz de controles y pruebas con muestras y evidencia (SOX, ISO 27001/42001) | **PARCIAL** | Skills `internal-control-test` y `audit-evidence-list`, rol `internal_auditor` (solo lectura), `evidence/` (evidencia automática de la plataforma). No hay papeles de trabajo del propio cliente. | Auditoría interna necesita probar controles y guardar la muestra (`finanzas-y-compras.md` §12 #16; G-17). |
| C3 | Hallazgos y acciones correctivas con responsable, plazo y seguimiento | **FALTA** | Solo la skill redactada `audit-findings-report`; sin objeto ni recordatorios (brecha G-12 de `docs/compliance/gaps.md`). | Cierre de hallazgos es el ciclo de Auditoría interna (ISO cl. 10; SOC 2 CC4.2). |
| C4 | Paquete exportable para el auditor por periodo, con rastro a prueba de manipulación | **EN RAMA** | Cadena y paquete HECHO en main (`audit/chain.go`, `audit/bundle.go`); paquete por periodo «qué preparó, quién revisó» en rama `worktree-agent-a4013408fed5c14ba` (`audit/periodpack.go`). | Auditoría interna pregunta qué hizo cada sistema y quién lo revisó (`finanzas-y-compras.md` §12 #16). |
| C5 | Revisión periódica de accesos con certificación del líder | **HECHO** | `backend/internal/accessreview/`, `frontend/src/components/direction/AccessReviewPanel.tsx`. | SOX / ISO 27001 A.5.18 (`operaciones-y-ti.md` §1). |
| C6 | Segregación de funciones en código, con registro de deberes y de la persona con dos cuentas | **HECHO** | `policy/sod.go`, `application/sod.go`; ampliación compra a pago en rama `worktree-agent-a4013408fed5c14ba`. | Control central de cumplimiento financiero. |
| C7 | Gobierno de IA: ficha del agente, categoría de riesgo, decisión sobre personas y paquete de transparencia | **HECHO** | `backend/internal/intake/`, `trust/`, `evalcenter/`, `hrlegal/transparency.go`. | ISO 42001 A.5 y A.6; AI Act (brecha G-20). |
| C8 | Sanciones y PEP: cribado de un cliente o proveedor contra las listas que carga la empresa, sin leer «sin coincidencias» cuando no hay lista | **HECHO** | `backend/internal/finrules/screening.go` (estado «sin verificar» explícito). Conexión a lista viva: opcional. | PLD y sanciones (`rrhh-y-legal.md` §2.6). |
| C9 | Búsqueda y exportación para cumplimiento, conservación legal y retención por tipo de documento | **HECHO** | `compliance/`, `legalhold/`, `docretention/`, `compliance` en las funciones de Dirección. | Cumplimiento es una función asignable (CLAUDE.md). |

**Transversales de este departamento:** X1 PARCIAL, X2 FALTA, X3 FALTA, X4 PARCIAL, X5 PARCIAL, X6 PARCIAL, X7 FALTA, X8 PARCIAL, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 FALTA.

**Extras opcionales (no bloquean la adopción):**

- Conector a lista viva de sanciones (OFAC, UE, ONU).
- Mapa de obligaciones regulatorias por país y sector.
- Simulacro anual de respuesta a incidentes.
- Gestión de proveedores críticos con DPA.

### 3.8 Ventas / Comercial

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 5, EN RAMA 12, PARCIAL 2, FALTA 1.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| V1 | Lista de precios con vigencia y piso, y guarda de precio en la decisión de aprobación | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `pricelist/` (`pricelist.go`, `guard.go`), `policy/pricing.go`, `application/policyflow.go`. | Sin lista de precios el vendedor cotiza en Excel propio; el piso evita márgenes negativos (`ventas-y-servicio.md` C2). |
| V2 | Matriz de descuentos ampliada con margen mínimo, aprobador y paquete de solicitud (deal desk) | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `policy/pricing_ext.go`. main: niveles de descuento en `policy/pricing.go`. | Descuentos y deal desk (`ventas-y-servicio.md` §2.4, C9). |
| V3 | Cotización y propuesta en la plantilla aprobada de la empresa (Word, Excel o PowerPoint), con cálculo en código | **EN RAMA** | Plantilla base HECHO (X11). Rama `worktree-agent-ac74d026aa8d8a1ff`: «quote and forecast through the department's Mi plantilla when mapped» (`api/sales_templates.go`). | La cotización es el entregable del vendedor (`ventas-y-servicio.md` §2.3, C1). |
| V4 | CRM: lectura, cambios propuestos con aprobación, higiene y revisión semanal del pipeline (Salesforce, HubSpot, Dynamics, Zoho) | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `crmsync/` (`crmsync.go`, `hygiene.go`), `erpprofiles/crm_profiles.go`. main: solo el CRM de prueba (`tools/calendar_crm.go`). | El vendedor dedica ~2 h semanales a carga de datos (Salesforce, 4.050 profesionales) (`2026-12-13` §3.4). |
| V5 | Pronóstico (forecast) y cierre del trimestre en las categorías de la empresa | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `salesops/forecast.go`. | Forecast mensual y QBR (`ventas-y-servicio.md` §2.5). |
| V6 | Renovaciones T-120/90/60/30 y plan de cuenta | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `salesops/renewals.go`. | `ventas-y-servicio.md` §2.6 y §2.7, C15. |
| V7 | Traspasos a Finanzas, Legal y Operaciones (alta de cliente y crédito, contrato) con formularios | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `handoffs/`. main: `workflows/new_client.json`, `xreq/`, `finrules/` (onboarding de cliente con sanciones y crédito). | Cambio #25 de `2026-12-13` y C11 de `ventas-y-servicio.md`. |
| V8 | Prospección, preparación de llamada, seguimiento, objeciones y análisis de ganadas y perdidas | **HECHO** | `packs/sales.json` (8 pedidos, 4 tareas), `workflows/proposal.json`. | Quick wins 1, 2 y 5 de Ventas (`2026-12-13` §3.4). |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 FALTA, X6 EN RAMA, X7 EN RAMA, X8 EN RAMA, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Licitaciones públicas (Compras MX / CompraNet).
- Comisiones: borrador con Finanzas.
- Canal WhatsApp Business para ventas.
- Mapa de actores de una cuenta y planes de cuenta estratégicos.
- Búsqueda de prospectos con datos de terceros.

### 3.9 Atención al cliente

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 7, EN RAMA 11, PARCIAL 1, FALTA 1.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| S1 | Caso del cliente con estado, prioridad, SLA con calendario de festivos y traspaso a persona con contexto («hablar con una persona» siempre disponible) | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `cases/` (`cases.go`, `calendar.go`), pantalla `components/department-home/sales/CasesPanel.tsx` sin confirmar. main: `desk/` pasa a persona cuando no encuentra respuesta; sin objeto «caso». | Ley 10/2025: derecho a hablar con una persona y prohibido atender solo con IA (`2026-12-13` §2.9). |
| S2 | Plazos regulatorios precargados (Ley 10/2025 de España, UNE Condusef, PROFECO) | **HECHO** | `cycles/templates/support.json` (`support.es_reclamaciones`, `support.mx_une`), con fuente y fecha de revisión. | Reclamaciones en 15 días hábiles (5 en cobros indebidos); 30 días hábiles en Condusef (`2026-12-13` §3.5). |
| S3 | Flujo de queja ante la autoridad de consumo (PROFECO) con plazos | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `consumer/`. main: `workflows/customer_complaint.json`. | `ventas-y-servicio.md` §3.5, C12. |
| S4 | Base de conocimiento desde tickets y macros, con cita | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `kb/`. main: `desk/` (Ventanilla que responde solo desde documentos publicados), `docindex/`. | Quick win 1 y 5 de Atención. |
| S5 | Lectura del export del sistema de tickets (Zendesk, Freshdesk, ServiceNow o CSV) | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `tickets/`. | Ruta «sin conector todavía» (`2026-12-13` §2.6). |
| S6 | Matriz de devoluciones y compensaciones, con bloqueo de promesas fuera de política | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `policy/pricing_ext.go`. | C10 de `ventas-y-servicio.md`. |
| S7 | Encuestas CSAT/NPS en ciclo cerrado | **EN RAMA** | Rama `worktree-agent-ac74d026aa8d8a1ff`: `cases/survey.go`. main: skills `customer-satisfaction-survey` y `nps-feedback-analysis`. | CSAT/NPS/FCR mensual (`2026-12-13` §3.5). |
| S8 | Entrada por correo reenviado y widget, con clasificación, prioridad y cola | **HECHO** | `backend/internal/inboxes/email.go`, `channels/`, pedido «Clasificar los correos reenviados». | Quick win 3 de Atención. |

**Transversales de este departamento:** X1 HECHO, X2 EN RAMA, X3 EN RAMA, X4 FALTA, X5 HECHO, X6 EN RAMA, X7 EN RAMA, X8 EN RAMA, X9 HECHO, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Canal WhatsApp Business (alto en LatAm; la política actual excluye Slack, Gmail y similares, y el canal queda por decisión del dueño).
- Voz y call center (apagado por decisión).
- Reglas por país de cobros indebidos y devoluciones.
- Panel de calidad de atención por agente humano (cuidado con medir personas).

### 3.10 Marketing / Comunicación

Obligatorios: 21 (9 específicos + 12 transversales). HECHO 3, EN RAMA 13, PARCIAL 3, FALTA 2.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| M1 | Revisor de afirmaciones y biblioteca de afirmaciones aprobadas | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/claims.go`. | Cuello de botella de aprobación legal (`marketing-y-direccion.md` §2.3, C2). |
| M2 | Voz de marca estructurada (ejemplos, palabras prohibidas, prueba de una pieza) | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/voice.go`. main: `houserules/` (reglas de la casa), skill `brand-voice-guide`. | `marketing-y-direccion.md` §2.2, C4. |
| M3 | Calendario editorial con estados, responsables y recurrencia | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/editorial.go`; pedido «Calendario editorial del mes». | `marketing-y-direccion.md` §2.1, C5. |
| M4 | Aprobación de marca y de legal como paso explícito, con registro de quién aprobó | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/comments.go`, pedido «Registro de aprobaciones de una pieza» (`packs/marketing.json`, rama `worktree-agent-af2ff0286f2ff3b5c`). | Aprobación de marca y legal (`2026-12-13` §3.8). |
| M5 | Aviso de contenido generado con IA y registro de piezas con IA (AI Act art. 50) | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/aicontent.go`; pedido «Aviso de contenido generado con IA». | AI Act art. 50 (fechas por confirmar en el DOUE) (`2026-12-13` §3.8). |
| M6 | Clasificador de comentarios y menciones con escalamiento a legal o vocero | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `contentops/comments.go`; pedido «Menciones de la semana y tono». | `marketing-y-direccion.md` §2.4 y §2.5. |
| M7 | Plantillas de proyecto de lanzamiento de campaña, de producto y de evento | **EN RAMA** | Rama `worktree-agent-aa860b5a1fdef8678`: `projects/templates_launch.go`. main: flujos `marketing_campaign.json`, `event_planning.json`. | C18 de `marketing-y-direccion.md`. |
| M8 | Piezas y presentaciones con la plantilla de marca (Word, PowerPoint) | **HECHO** | `officedoc/` (PowerPoint con plantilla, fusión 23473dcb), `doctemplate/`. | Quick win 5 de Marketing. |
| M9 | Resumen del rendimiento a partir de las exportaciones de métricas | **EN RAMA** | Pedido «Resumen de una página del rendimiento» y tarea semanal (`packs/marketing.json`, rama `worktree-agent-af2ff0286f2ff3b5c`). Sin conectores de plataformas de anuncios, por decisión del dueño. | Quick win 3 de Marketing. |

**Transversales de este departamento:** X1 EN RAMA, X2 EN RAMA, X3 EN RAMA, X4 FALTA, X5 FALTA, X6 EN RAMA, X7 EN RAMA, X8 PARCIAL, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Embargo de piezas de prensa visibles solo para Comunicación y vocero.
- Plan de comunicación interna y de crisis.
- Gestión de agencias externas.
- Investigación de mercado y escucha social.
- Conectores de plataformas de anuncios y de redes (excluidos por decisión de integraciones).

### 3.11 Operaciones / Logística / Cadena de suministro

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 4, EN RAMA 3, PARCIAL 7, FALTA 6.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| O1 | Procedimientos (SOP) y listas de verificación como pasos con dueño, versión y vigencia; la Ventanilla solo cita lo vigente | **PARCIAL** | `desk/` y el pedido «Procedimiento operativo paso a paso» (skill `sop-writer`) en main. Falta el importador a pasos (`form`/`board`) y la vigencia de documentos (`operaciones-y-ti.md` D.3 y D.4). | Sin SOP vigente el trabajo en turnos no se sostiene; es punto P1 de `operaciones-y-ti.md` §F. |
| O2 | Reunión de la mañana: lista de excepciones del día (entregas y pedidos en riesgo) y aviso de retraso | **PARCIAL** | Tarea diaria y pedido «Aviso de retraso de una entrega» en `packs/operations.json` como texto; `triggers/schedule.go` permite programarla. No hay calendario operativo del departamento (X5). | Quick win 1 de Operaciones (`2026-12-13` §3.7). |
| O3 | S&OP mensual: pronóstico, pre-S&OP, reunión ejecutiva, con borrador del paquete | **FALTA** | Solo aparece en `deptstart/data/weekone.json` (rama `worktree-agent-af2ff0286f2ff3b5c`) y en el glosario. No hay plantilla, ciclo ni pedido. | S&OP mensual con demanda, oferta, reunión previa y ejecutiva (`2026-12-13` §2.3; `operaciones-y-ti.md` A.1). |
| O4 | Inventarios: reabastecimiento, ABC, conteo cíclico, lectura de la hoja de conteo desde foto y conciliación de diferencias | **PARCIAL** | Pedido «Plan de reabastecimiento» y skill `inventory-reorder-plan`, herramienta `inventory`, visión de imágenes (`agent-runtime/app/vision.py`). Falta la salida estructurada de foto a tabla y la detección de anomalías de conteo. | `operaciones-y-ti.md` A.2 y cambios #14 y #15. |
| O5 | Transporte y comercio exterior: verificación de carta porte 3.1 (MX), DeCA electrónico (ES desde 5-oct-2026), expediente aduanal | **FALTA** | Solo términos en `glossary/starters.go`. No hay lista de verificación ni catálogo de claves del SAT. | Carta porte v3.1 única válida desde 17-jul-2024; DeCA obligatorio en ES desde 5-oct-2026 (`2026-12-13` §2.3). |
| O6 | Perfil del sistema de operaciones (SAP MM/WM/PP/PM, WMS, TMS) sobre el MCP propio | **FALTA** | `erpprofiles/` solo cubre compras y finanzas (más CRM en la rama `worktree-agent-ac74d026aa8d8a1ff`). Nada de material, almacén, producción ni mantenimiento. | Sistemas de registro de Operaciones (`operaciones-y-ti.md` D.9). |
| O7 | Primera línea móvil: voz, foto de un toque, cola sin conexión | **PARCIAL** | Dictado por voz HECHO en main (`voice/`, `POST /v1/transcribe`). Falta botón de foto (no hay `capture=` en `frontend/src`) y cola de envío sin conexión (`frontend/public/sw.js` solo carcasa). | Los turnos de primera línea no usan escritorio (`operaciones-y-ti.md` A.9 y D.1). |
| O8 | Proyectos operativos, registro de riesgos y plan de continuidad | **HECHO** | `packs/operations.json`, `projects/`, skills `risk-register` y `business-continuity-plan`. | Pedidos nativos del paquete. |

**Transversales de este departamento:** X1 PARCIAL, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 FALTA, X6 FALTA, X7 EN RAMA, X8 FALTA, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Producción y mantenimiento: avisos de mantenimiento por voz o foto y creación en SAP PM con aprobación.
- Pronóstico de demanda estadístico propio.
- Gestión de transportistas con scorecard logístico.
- Cola sin conexión para primera línea.

### 3.12 Calidad y Seguridad e Higiene (EHS)

Obligatorios: 18 (6 específicos + 12 transversales). HECHO 2, EN RAMA 0, PARCIAL 2, FALTA 14.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| Q1 | Control documental: procedimientos e instrucciones con dueño, versión, fecha de revisión y vigente/obsoleto | **FALTA** | `docretention/` conserva por tipo, no controla vigencia. Skill `sop-writer` sin ciclo de vida. | ISO 9001 cl. 7.5; el agente solo debe citar lo vigente (`operaciones-y-ti.md` A.6 y D.4). |
| Q2 | No conformidades y acciones correctivas (CAPA): ficha, causa raíz, responsable, fecha y verificación de eficacia | **FALTA** | Solo la skill `incident-postmortem`, pensada para TI. Sin objeto ni seguimiento. | ISO 9001 cl. 10.2 (`operaciones-y-ti.md` A.6). |
| Q3 | Programa de auditorías internas (ISO 9001, 14001, 45001) con checklist y hallazgos | **FALTA** | Solo la skill `audit-findings-report`; sin programa. | ISO 9001 cl. 9.2. |
| Q4 | Seguridad e higiene: reporte de incidentes y cuasi accidentes (desde voz o foto), investigación, inspecciones y EPP | **FALTA** | Nada. Datos de salud: el enmascarado ya cubre CIE-10 (`agent-runtime/app/pii.py`, `piimode/`). | México: STPS (NOM-019 comisiones, NOM-030 servicios preventivos, NOM-035 psicosocial); España: Ley 31/1995 de Prevención de Riesgos Laborales. [general; confirmar texto vigente antes de que un agente lo cite] |
| Q5 | Calendario de simulacros, inspecciones, calibraciones, revisión por la dirección y vencimiento de capacitaciones y certificados | **PARCIAL** | Calendario de formación y constancias genérico en `hrlegal/records.go` (HECHO), pero sin eventos de EHS ni de calidad en `cycles/`. | Obligaciones con fecha de EHS y de ISO (`operaciones-y-ti.md` A.7). |
| Q6 | Indicadores de calidad y seguridad (frecuencia y gravedad de accidentes, partes por millón, no conformidades abiertas) | **FALTA** | Nada. `outcomes/` mide trabajo de agentes, no indicadores de calidad. | Métricas de éxito del área (`operaciones-y-ti.md` §E). |

**Transversales de este departamento:** X1 FALTA, X2 FALTA, X3 FALTA, X4 PARCIAL, X5 FALTA, X6 FALTA, X7 FALTA, X8 FALTA, X9 FALTA, X10 HECHO, X11 HECHO, X12 FALTA.

**Extras opcionales (no bloquean la adopción):**

- Análisis de causa raíz guiado (5 porqués, Ishikawa).
- Calibración de instrumentos y gestión de proveedores certificados.
- Módulo de gestión de contratistas de seguridad.
- Mapa de riesgos por puesto y matriz IPERC.

### 3.13 TI / Service desk

Obligatorios: 20 (8 específicos + 12 transversales). HECHO 5, EN RAMA 5, PARCIAL 6, FALTA 4.

| # | Obligatorio | Estado | Evidencia | Por qué es obligatorio |
|---|---|---|---|---|
| I1 | Triage de tickets (categoría, prioridad, grupo), resumen para escalar y artículo de ayuda desde tickets resueltos | **EN RAMA** | Rama `worktree-agent-af2ff0286f2ff3b5c`: `deptpacks/packs/it_support.json` (8 pedidos, 4 tareas), `roles/templates/it_support.json`; Ventanilla en main (`desk/`); lectura de export de tickets en rama `worktree-agent-ac74d026aa8d8a1ff` (`tickets/`). | Quick wins 1 a 3 de TI (`2026-12-13` §3.9). |
| I2 | Alta, cambio y baja de accesos (joiner-mover-leaver) disparada desde RR. HH. y el directorio, con aprobación de mínimo privilegio y evidencia | **PARCIAL** | SCIM y directorio HECHO en main (`scim/`, `directory/`, `sso/`). Pedidos «Alta», «Cambio de puesto» y «Baja» en rama `worktree-agent-af2ff0286f2ff3b5c`. Falta el flujo con disparador del evento de RR. HH. y la matriz puesto a accesos (`operaciones-y-ti.md` D.7). | Revisiones de acceso y ciclo de vida (Entra) (`2026-12-13` §3.9). |
| I3 | Revisión trimestral de accesos con certificación del líder | **HECHO** | `backend/internal/accessreview/`, `components/direction/AccessReviewPanel.tsx`; tarea trimestral en `it_support.json` (rama `worktree-agent-af2ff0286f2ff3b5c`). | SOX / ISO 27001. |
| I4 | Cambios (RFC), ventanas de cambio, congelamiento y agenda del comité de cambios (CAB) | **PARCIAL** | Pedido «Solicitud de cambio para el comité» (rama `worktree-agent-af2ff0286f2ff3b5c`), skill `change-request`, `controls/hours.go` (horario de operación). Falta el calendario de ventanas y la validación de la solicitud (reversa, pruebas). | CAB para cambios no estándar (ITIL 4) (`operaciones-y-ti.md` B.4). |
| I5 | Perfil del ITSM (ServiceNow, Jira Service Management, Freshservice) con traspaso de ticket completo | **FALTA** | Ninguno; la ruta es el MCP propio. `erpprofiles/crm_profiles.go` (rama de ventas) es la plantilla de cómo hacerlo. | ServiceNow es el sistema de registro de TI en el corporativo grande (`operaciones-y-ti.md` D.8). |
| I6 | Inventario de activos y licencias desde CSV, licencias sin uso y vencimientos | **PARCIAL** | Pedido «Revisar el inventario de activos» en `it_support.json` (rama `worktree-agent-af2ff0286f2ff3b5c`) como texto; sin lectura estructurada ni reporte de licencias. | `operaciones-y-ti.md` B.3. |
| I7 | Incidentes: runbooks, post-mortem y guardia | **PARCIAL** | Pedido «Runbook a partir de las notas» (rama `worktree-agent-af2ff0286f2ff3b5c`), skills `incident-postmortem` y `security-incident-checklist`. Sin guardia ni escalamiento (brecha G-09 es de nuestra propia operación). | `operaciones-y-ti.md` B.5. |
| I8 | Administración de la plataforma por TI: SSO/SAML, SCIM, SIEM, claves propias (BYOK), agentes externos registrados y sin IA en la sombra | **HECHO** | `backend/internal/{sso,scim,siem,kms,byok,extagents,agentid,integrations}`, función «Administración de la plataforma» en Dirección. | Decisión del dueño 2026-12-07 (CLAUDE.md); shadow AI entre 30 % y 71 % (`2026-12-13` §2.7). |

**Transversales de este departamento:** X1 EN RAMA, X2 EN RAMA, X3 EN RAMA, X4 HECHO, X5 FALTA, X6 FALTA, X7 EN RAMA, X8 FALTA, X9 PARCIAL, X10 HECHO, X11 HECHO, X12 PARCIAL.

**Extras opcionales (no bloquean la adopción):**

- Perfil de Entra, Intune y Jamf para lectura de activos.
- Gestión de problemas (ITIL) y de la base de configuración (CMDB).
- Guardia y escalamiento 24x7 del propio servicio de TI.
- Autoservicio con catálogo de servicios.

## 4. Paquetes de trabajo (todo lo PARCIAL y lo FALTA, agrupado y priorizado)

Orden: primero lo que **convierte EN RAMA en HECHO** (mayor cobertura por menor riesgo), luego lo que desbloquea a varios departamentos a la vez con datos y sin migración, y al final lo que es trabajo nuevo de fondo. «Sin migración» = solo JSON embebido, código y frontend; «Con migración» = tabla nueva. Las migraciones ya ocupadas: `main` llega a 1490 (RR. HH. y Legal); las ramas traen 1460, 1461, 1470, 1500, 1510, 1530, 1531 y 1532; los números libres empiezan en 1540. Archivos «probables», no verificados contra un diseño técnico.

### WP-1. Fusionar lo que ya está hecho en ramas (EN RAMA a HECHO)

- **Departamentos:** Finanzas, Tesorería, Compras, Ventas, Atención, Marketing, Dirección/PMO, TI, RR. HH. (CFDI de nómina) y los 10 con paquete (primera semana y datos de ejemplo)
- **Puntos que cierra:** Los 82 puntos EN RAMA: F1, F2, F3, F6, F7, F9, F10, F13; T1, T5; P2, P3, P4; D1 a D5; V1 a V7; S1, S3 a S7; M1 a M7, M9; I1; C4; X1 (3 paquetes), X2, X3, X6, X7, X8.
- **Archivos probables:** Ramas `worktree-agent-afeead4a55ae2a577`, `worktree-agent-a4013408fed5c14ba`, `worktree-agent-ac74d026aa8d8a1ff`, `worktree-agent-aa860b5a1fdef8678`, `worktree-agent-af2ff0286f2ff3b5c` (y `worktree-agent-a42e4d5486ed6692a` si se acepta ampliar Slack y Gmail). Orden sugerido: primero `worktree-agent-af2ff0286f2ff3b5c` (ya en el índice de main; es la base de X1, X2, X3 y X7), luego finanzas, compra a pago, ventas y servicio, marketing y dirección. Cuidar el orden de migraciones 1460, 1461, 1470, 1500, 1510, que no chocan entre sí pero sí con cualquier número nuevo; probar las tablas con `TEST_DATABASE_URL` (sin él las pruebas de Postgres se saltan y la suite parece verde). Actualizar la frase de `CLAUDE.md` sobre Slack y Gmail al fusionar `worktree-agent-a42e4d5486ed6692a`.
- **Migración:** Con migración (ya escritas en las ramas)

### WP-2. Pantalla de oficio en «Mi departamento» para cada profesión

- **Departamentos:** Marketing, Dirección/PMO (sin pantalla), y montar las de Finanzas, Compras, Ventas y Atención en el mismo sitio; después Operaciones, TI, Calidad/EHS y Tesorería
- **Puntos que cierra:** X8 de todos; D1 a D5 y M1 a M7 se vuelven usables solo con esto.
- **Archivos probables:** `frontend/src/components/department-home/DepartmentHome.tsx` y `frontend/src/lib/departmentHomeLogic.ts` (un registro profesión → pestaña propia), nuevos `components/department-home/{marketing,direction,finance,procurement}/*`, `frontend/src/lib/bizworkApi.ts` y `bizworkLogic.ts` (ya en la rama `worktree-agent-aa860b5a1fdef8678`), `components/finance/FinanceReportPanel.tsx`, `FinanceP2P.tsx`, `components/department-home/sales/*`. La regla de siempre: lo que se ve lo decide el servidor, la pantalla solo lo presenta; todo error por `frontend/src/lib/errors.ts`.
- **Migración:** Sin migración (solo frontend)

### WP-3. Calendario de ciclos, sugerencias del chat y glosario para los departamentos que no los tienen

- **Departamentos:** Compras, Ventas, Operaciones, Marketing, TI, Tesorería, Cumplimiento, Calidad/EHS (ciclos y sugerencias); Atención, Marketing, Dirección, Tesorería, Cumplimiento, Calidad/EHS (glosario)
- **Puntos que cierra:** X5 (8 departamentos), X9 (9), X4 (6); O2 y O3 (calendario operativo, S&OP), Q5 (calendario EHS y de calidad).
- **Archivos probables:** `backend/internal/cycles/templates/{procurement,sales,operations,marketing,it_support,treasury,compliance,quality_ehs}.json` y su registro en `cycles/templates.go` y `cycles/service.go` (constantes de profesión y `professionWords`); `backend/internal/glossary/starters.go` (Atención MX/ES, Marketing, Dirección, Tesorería, Cumplimiento, Calidad/EHS). Cada evento con fuente, fecha de revisión y aviso «confirma con tu especialista», como ya hacen los de `accounting.json`. Eventos mínimos: Compras (cierre de recepciones, evaluación de proveedores, contratos marco), Ventas (pipeline semanal, forecast mensual, QBR, renovaciones), Operaciones (reunión de la mañana, S&OP, conteo cíclico, carta porte y DeCA), TI (Patch Tuesday, revisión de accesos, ventana de cambios), Tesorería (posición diaria, 13 semanas, pago de impuestos y nómina), Cumplimiento (hallazgos, revisión de riesgos, avisos), Calidad/EHS (simulacros, inspecciones, revisión por la dirección).
- **Migración:** Sin migración (JSON embebido y código)

### WP-4. Formularios guiados en los pedidos de los paquetes y perfiles de cadena de aprobación por tipo de trabajo

- **Departamentos:** Todos (formularios); Dirección, Tesorería, Cumplimiento, Operaciones, TI, Calidad/EHS (cadena)
- **Puntos que cierra:** X12 (13 departamentos), X6 (Dirección, Tesorería, Cumplimiento, Operaciones, TI, Calidad/EHS).
- **Archivos probables:** `backend/internal/deptpacks/deptpacks.go` (permitir `fields` tipados en cada pedido del paquete, validar con `requestlib/forms.go`), `deptpacks/packs/*.json` (10 paquetes), `deptpacks/deptpacks_test.go`; para la cadena: `backend/internal/deptdefaults/service.go`, `policy/authority.go` (rama `worktree-agent-a4013408fed5c14ba`, debe estar fusionada), `catalog/data/workflows/*.json` con perfiles «cierre mensual», «orden de compra por monto y centro de costo», «contrato», «descuento», «oferta de empleo», «cambio de TI (CAB)», «no conformidad».
- **Migración:** Sin migración (los formularios ya existen en `requestlib`; los perfiles son datos)

### WP-5. Tres profesiones que no existen: Tesorería, Cumplimiento/Riesgos/Auditoría interna y Calidad y EHS (esqueleto completo)

- **Departamentos:** Tesorería, Cumplimiento/Riesgos/Auditoría interna, Calidad y EHS
- **Puntos que cierra:** X1, X2, X3, X7 de esos tres departamentos (hoy FALTA o PARCIAL).
- **Archivos probables:** `backend/internal/roles/professions.go` y `roles/professions_test.go`, `roles/templates/{quality_ehs}.json` (ya existen `finance_treasury.json` e `internal_auditor.json`), `deptpacks/packs/{treasury,compliance,quality_ehs}.json`, `deptstart/data/weekone.json` y `criteria.json`, `demodata/departments.go`, `frontend/src/lib/i18n/{es,en,pt}.json` (el chequeo `npm run check:i18n` exige las tres lenguas). Mantener el nombre en pantalla de la oficina («Tesorería», «Cumplimiento», «Calidad y EHS»).
- **Migración:** Sin migración (depende de que la rama `worktree-agent-af2ff0286f2ff3b5c` esté fusionada)

### WP-6. Operaciones y logística: lo central que falta

- **Departamentos:** Operaciones / Logística / Cadena de suministro
- **Puntos que cierra:** O1 (SOP y vigencia), O3 (S&OP), O4 (conteo y ABC desde foto), O5 (carta porte y DeCA), O6 (perfil SAP MM/WM/PP/PM, WMS, TMS), O7 (foto y cola sin conexión), X5, X6, X8.
- **Archivos probables:** `backend/internal/deptpacks/packs/operations.json` (ampliar a conteo cíclico, acta de recibo, entrega de turno, S&OP), `catalog/data/workflows/` (carta porte y expediente de comercio exterior como lista de verificación con el catálogo de claves del SAT versionado y aviso de confirmar con el agente aduanal; DeCA), `backend/internal/erpprofiles/profiles_ops.go` (nuevo, mismo clasificador por alias de `erpprofiles/classify.go`), `artifacts/` (foto a tabla con marcas de baja confianza), `frontend/src/components/chat/ChatThread.tsx` (botón de foto) y `frontend/public/sw.js` (borradores cifrados con caducidad corta). Sin escritura a SAP en la primera fase.
- **Migración:** Sin migración si la vigencia de documentos reutiliza los registros de trabajo (`bizrec`, migración 1500, rama `worktree-agent-aa860b5a1fdef8678`); con migración si se agregan columnas a los documentos

### WP-7. TI y Service desk: lo que falta sobre el paquete de la rama

- **Departamentos:** TI / Service desk (y RR. HH. para el aviso de alta y baja)
- **Puntos que cierra:** I2 (joiner-mover-leaver con disparador), I4 (ventanas y CAB), I5 (perfil ITSM), I6 (activos y licencias), I7 (runbooks y guardia), H8, X6, X8.
- **Archivos probables:** `catalog/data/workflows/joiner_mover_leaver.json` (nuevo; disparado por el evento de RR. HH. y el directorio en `scim/`), `backend/internal/erpprofiles/itsm_profiles.go` (nuevo; ServiceNow, Jira Service Management, Freshservice, a imagen de `crm_profiles.go` de la rama `worktree-agent-ac74d026aa8d8a1ff`), `backend/internal/controls/hours.go` (ventanas de congelamiento), `artifacts/` (lectura de CSV de Intune/ITAM), `xreq/` (alta de empleado: RR. HH. → TI → Finanzas).
- **Migración:** Sin migración

### WP-8. Registros de calidad, seguridad e higiene y cumplimiento (riesgos, hallazgos, no conformidades, auditorías, incidentes, controles)

- **Departamentos:** Calidad y EHS, Cumplimiento/Riesgos/Auditoría interna, Operaciones (vigencia de documentos), Tesorería (hallazgos)
- **Puntos que cierra:** Q1, Q2, Q3, Q4, Q6; C1, C2, C3; O1 (vigencia); F4 (cierre con estados) si se reutiliza el mismo motor.
- **Archivos probables:** Reutilizar el motor de registros con dueño, fecha, estado y seguimiento de `backend/internal/bizrec/` (rama `worktree-agent-aa860b5a1fdef8678`, migración 1500) en vez de crear un paquete por tema; tipos nuevos: riesgo, hallazgo, no conformidad/CAPA, auditoría interna, incidente EHS, control y prueba. `backend/internal/api/` (rutas), `frontend/src/components/department-home/` (pantallas WP-2), datos versionados de obligaciones EHS por país con fuente y fecha, **sin que un agente las cite hasta confirmarlas con el texto oficial**.
- **Migración:** Sin migración si `bizrec` ya está fusionado y se usa como motor; si no, con migración (>= 1540)

### WP-9. Finanzas, Tesorería y Compras: lo que queda tras fusionar

- **Departamentos:** Finanzas, Tesorería, Compras
- **Puntos que cierra:** F4 (cierre con estados), F5 (NIF/CIF/NIE/VIES), F12 (FP&A consolidado); T2 (13 semanas), T3 (beneficiarios y apoderados), T4 (movimientos atípicos); P1 (comparativo en tabla), P5 (ficha de proveedor con vigencias), P6 (contratos marco), P7 (Ariba, Coupa, Jaggaer), P8 (gasto contra presupuesto).
- **Archivos probables:** `backend/internal/finrules/fiscal.go` (formato de NIF/CIF/NIE; VIES solo si hay conector) y `application/fin_onboarding.go`; `finrules/treasury.go` (nuevo; movimientos atípicos sobre `bankstmt/`), pronóstico de 13 semanas como artefacto en `artifacts/` leyendo el calendario de pagos del Excel; `catalog/data/workflows/month_close.json` con estados; `erpprofiles/` (Ariba, Coupa, Jaggaer); comparativo de cotizaciones como plantilla de `doctemplate/`; `hrlegal/contracts.go` ampliado a consumo y precios de contrato marco. La lista de beneficiarios autorizados puede ir como «Mi plantilla» del departamento para evitar migración.
- **Migración:** Mayormente sin migración; con migración solo si se decide una tabla propia de beneficiarios o de contratos marco

### WP-10. RR. HH. y Legal: lo que queda

- **Departamentos:** RR. HH., Legal
- **Puntos que cierra:** H3 (CFDI de nómina conectado a la revisión), H11 (bandas de compensación y guarda NOM-035), H12 (perfil de HRIS/ATS), L7 (avisos PLD y REPSE).
- **Archivos probables:** `backend/internal/hrlegal/payroll.go` (tomar el CFDI de nómina del paquete `cfdi/` de la rama `worktree-agent-afeead4a55ae2a577`), `policy/` (regla: la encuesta NOM-035 no sirve para evaluar a personas), `erpprofiles/hris_profiles.go` (nuevo; Workday, SuccessFactors, ATS locales), `catalog/data/workflows/pld_notices.json` (nuevo) con `cycles/templates/legal.json`. Implementar o retirar la herramienta `ats` que declara `roles/templates/hr.json`.
- **Migración:** Sin migración

### Qué NO conviene hacer todavía

- No prometer consulta viva al SAT, a la AEAT ni a listas de sanciones: sigue siendo opcional y la validación de formato lo dice («sin verificar»).
- No medir a personas por nombre en Atención, Ventas ni RR. HH. sin pacto con la representación (ya señalado en `adopcion-y-despliegue.md` #6).
- No tocar Slack, Gmail, WhatsApp ni plataformas de anuncios como obligatorio de ningún departamento: la regla de integraciones del dueño (2026-12-07) las deja fuera o como opcionales.

## 5. Lo que no pude verificar

- **Operaciones, TI, pantallas de compras y de servicio:** busqué ramas, historial y archivos sin versionar en los 41 árboles de trabajo `worktree-agent-*` y en `main`. No encontré trabajo de Operaciones ni de TI aparte del paquete y rol de TI. Si hay agentes trabajando en ellos sin haber escrito nada aún, este documento los cuenta como FALTA.
- **Estado en ejecución:** leí código y mensajes de commit; no ejecuté pruebas ni los flujos. EN RAMA significa «el código existe en esa rama», no «funciona»; en particular los archivos sin versionar (pantallas de compras y de ventas, `finrules/expense_receipt.go`, `application/authority_flow.go`) pueden cambiar.
- **Obligatoriedad legal:** NOM-STPS, Ley 31/1995 (España), carta porte 3.1, DeCA, Ley 10/2025, AI Act art. 50 y LFPIORPI vienen de los informes del 2026-12-13, que a su vez las marcan como pendientes de confirmar con el DOF, el BOE o el DOUE. Los puntos de Calidad/EHS (Q4 y Q5) son **conocimiento de oficio**, sin fuente contrastada en esta sesión.
- **Qué cuenta como obligatorio** es criterio de este análisis (lo mínimo para el trabajo central con fricción cero), no una decisión del dueño; los puntos que la regla de integraciones o de privacidad podría mover a opcional son H12, P7, I5 y O6 (conectores de sistemas de registro): sin ellos hay ruta de «exportar y subir», pero el encargo habla de «sistemas de registro».
- **Tesorería, Cumplimiento y Calidad/EHS** no son profesiones del producto hoy. Si el dueño prefiere que sean subdepartamentos de Finanzas, Legal y Operaciones, sus obligatorios se reparten allí y WP-5 se reduce a ciclos, glosario y pedidos dentro de esos paquetes.
