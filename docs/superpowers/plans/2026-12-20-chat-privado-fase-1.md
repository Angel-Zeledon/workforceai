# Chat privado, fase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Office se ve y se entiende como el ChatGPT privado de la empresa: asistentes sin cara, pasos en vivo, fuentes numeradas, modelo visible y sin oficina 3D.

**Architecture:** Cambio de presentación sobre el servidor actual. La lógica nueva va en módulos puros de `frontend/src/lib` con prueba propia; los componentes del chat simple solo la pintan. En el servidor cambian solo los nombres de los asistentes.

**Tech Stack:** Next.js 15, React 19, zustand, Tailwind, `node --test`; Go y Postgres 16 para los nombres.

**Spec:** `docs/superpowers/specs/2026-12-20-chatgpt-privado-design.md` (§5, §7, §9; filas 1 a 7 de §6)

**Requiere:** `2026-12-20-modelos-por-departamento.md` terminado (`model_provider`, `model_local`, `model_scope` y la página «Modelo de IA», fila 4 de §6).

## Global Constraints

- Blanco puro, azul #0A66C2, IBM Plex Sans, esquinas de ~10 px, nada infantil.
- La IA es «asistente». Nunca empleado, contratar, puesto, cara ni nombre de persona. Los textos sobre empleados humanos no se tocan.
- Ningún texto técnico en pantalla: ni nombres de herramientas, ni ids, ni el nombre técnico del modelo.
- Todo texto en `es.json`, `en.json` y `pt.json`, con las mismas claves (`npm run check:i18n`).
- La traza, las aprobaciones y la auditoría siguen a un clic, igual que hoy.
- Cada `*.test.mjs` nuevo se añade a `test:unit` en `frontend/package.json`; el que se borra, se quita.

## Review Focus

- Se corta la conexión a media respuesta: los pasos no se quedan «trabajando» para siempre (Task 1).
- Un evento con `activity` técnica (`fs.search`): se muestra una frase genérica, nunca el código (Task 1).
- Una cifra citada aparece dos veces o no aparece en el texto: un solo número, o la fuente solo al pie (Task 2).
- Un asistente renombrado a mano con un nombre que está en la lista de nombres: se respeta (Task 4).
- Alguien abre un marcador viejo de `/shop` u `/office`: llega al chat, no a un error (Task 5).

---

### Task 1: Pasos en vivo mientras responde

**Files:**
- Create: `frontend/src/lib/liveStepsLogic.ts`, `frontend/src/lib/liveStepsLogic.test.mjs`, `frontend/src/components/simple/LiveSteps.tsx`
- Modify: `frontend/src/components/simple/SimpleHome.tsx:354` (sustituye a `TypingNow`), `frontend/src/lib/store.ts` (guardar pasos por agente), i18n

**Interfaces:**
- Produces:

```ts
export interface StepEvent { type: string; ts: number; agentId: string; requestId?: string; activity?: string; file?: string; folder?: string; taskTitle?: string; ok?: boolean }
export interface LiveStep { id: string; key: string; vars: Record<string, string | number>; state: "doing" | "done" | "failed" }
export function stepsOf(events: StepEvent[], now: number): LiveStep[];
export function LiveSteps(p: { agentId: string }): JSX.Element | null;
```

- [ ] **Step 1: Pruebas que fallan**

```js
test("reading three files folds into one line", () => {
  const s = stepsOf(["a.pdf", "b.pdf", "c.pdf"].map((file, i) => ({ type: "file.activity", ts: i, agentId: "x", file })), 10);
  assert.deepEqual(s.map((x) => [x.key, x.vars.count]), [["steps.read", 3]]);
});
test("technical activity never reaches the screen", () => {
  const [s] = stepsOf([{ type: "agent.state_changed", ts: 0, agentId: "x", activity: "fs.search" }], 1);
  assert.equal(s.key, "steps.working");
  assert.deepEqual(s.vars, {});
});
test("a step left without news for 90 s stops spinning", () => {
  const [s] = stepsOf([{ type: "agent.state_changed", ts: 0, agentId: "x" }], 90_001);
  assert.equal(s.state, "failed");
});
```

Más: `task.completed` pasa el paso a `done`; `task.failed` a `failed`; `file.activity` con `folder` da `steps.searching`.

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/liveStepsLogic.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Textos: `steps.searching` «Buscando en la carpeta {folder}», `steps.read` «Leí {count} documentos» (con singular), `steps.task` «Trabajando en: {title}», `steps.working` «Preparando la respuesta», `steps.stalled` «Está tardando más de lo normal», `steps.summary` «{count} pasos · ver». Una marca al terminar cada paso y todo plegado al llegar la respuesta. `role="status"` y `aria-live="polite"`; sin animación con `reduceMotion`.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(chat): show in plain words what the assistant is doing`

### Task 2: Fuentes numeradas

**Files:**
- Create: `frontend/src/lib/citeLogic.ts`, `frontend/src/lib/citeLogic.test.mjs`, `frontend/src/components/answer/CitedText.tsx`
- Modify: `frontend/src/components/evidence/OutputSources.tsx`, `frontend/src/components/answer/AnswerSources.tsx`, el componente que pinta el texto de un mensaje en `chats/ChatsView.tsx`

**Interfaces:**
- Consumes: `Citation` de `frontend/src/lib/evidenceLogic.ts`.
- Produces:

```ts
export type CitePart = { text: string } | { cite: number };
export function citeParts(text: string, citations: Citation[]): CitePart[]; // número tras la primera aparición exacta de `value`
```

- [ ] **Step 1: Pruebas que fallan:** `citeParts("El plazo es de 30 días.", [{value:"30 días",…}])` da `[{text:"El plazo es de 30 días"},{cite:1},{text:"."}]`; un valor repetido lleva un solo número; un valor ausente no toca el texto; `30` no coincide dentro de `1300`; dos cifras de la misma fuente comparten número.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/citeLogic.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Implementar.** `[n]` es un botón que abre el pasaje resaltado como ya hace `AnswerSources`; la lista del pie usa los mismos números. `aria-label`: «Fuente {n}: {title}».
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(chat): numbered sources that open the passage`

### Task 3: Asistentes sin cara, pie con el modelo e inicio con ideas

**Files:**
- Create: `frontend/src/components/simple/AssistantIcon.tsx`, `frontend/src/lib/assistantLogic.ts`, `frontend/src/lib/assistantLogic.test.mjs`, `frontend/src/components/simple/ModelBadge.tsx`
- Modify: `frontend/src/components/chat/ChatThread.tsx:36` (`Avatar` usa `AssistantIcon`; sus 17 usos no cambian), `frontend/src/components/simple/AnswerFoot.tsx`, `frontend/src/components/simple/SimpleHome.tsx`, `frontend/src/lib/types.ts` (`ChatMessage`), `frontend/src/lib/home.ts`, i18n
- Delete: `frontend/src/components/simple/DeptOffice.tsx`

**Interfaces:**
- Consumes: `model_provider`, `model_local`, `model_scope`.
- Produces:

```ts
export function assistantIcon(role: string): IconName;  // legal, accounting, hr…; desconocido -> "bot"
export function modelText(m: { model_provider?: string; model_local?: boolean }): { key: string; vars?: Record<string, string> } | null;
export function scopeText(scope?: "local_only" | "may_use_external"): string | null; // clave i18n
```

- [ ] **Step 1: Pruebas que fallan:** cada plantilla de `backend/internal/roles/templates/*.json` tiene icono propio o `bot`; `modelText({model_provider:"ollama",model_local:true})` da `model.local`; `openai` y `false` da `model.external` con `provider: "OpenAI"`; sin datos da `null`; `scopeText(undefined)` da `null`.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/assistantLogic.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Pie: «Respondió: {assistant} · {department} · Modelo local» o «· Modelo externo: {provider}», con el nombre completo del asistente (hoy se corta en la primera palabra). `ModelBadge` arriba a la derecha: «Solo modelo local» o «Puede usar un modelo externo». Selector: «Asistente general» en lugar de «automático». Inicio vacío: saludo, «¿En qué te ayudo hoy?» y las sugerencias que ya existen.
- [ ] **Step 4: `/` abre la biblioteca de pedidos.** Escribir `/` en el campo vacío del chat simple abre `RequestLibrary`; Escape la cierra y deja el `/`. Los comandos que ya empiezan por `/` siguen funcionando al escribir más letras.
- [ ] **Step 5: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 6: Commit** — `feat(chat): assistants by function, with the model that answered`

### Task 4: Nombres de función en el servidor

**Files:**
- Modify: `backend/internal/application/hire.go:97-114`, `backend/internal/roles/roles.go:236` (`name_pool` deja de ser obligatorio)
- Create: `backend/internal/application/agentrename.go`; migración `1673_agent_function_names.sql` con la marca por organización de que ya se hizo, y su `down`
- Test: `backend/internal/application/agentrename_test.go`, `hire_test.go`

**Interfaces:**
- Produces: `func defaultName(t roles.Template, loc string, used map[string]bool) string`; `func (o *Orchestrator) RenameToFunctions(ctx context.Context) (renamed int, err error)`

- [ ] **Step 1: Pruebas que fallan:** crear sin nombre da el título de la plantilla; el segundo igual da «{título} 2»; un nombre del `name_pool` sin cambio de nombre en el historial se renombra y queda en el historial del agente y en auditoría como `agent.renamed_to_function`; uno que alguien cambió a mano se respeta; ejecutarlo dos veces no cambia nada la segunda.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/application/ -run 'DefaultName|RenameToFunctions'` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Se ejecuta al arrancar, una vez por organización. `name_pool` se queda en las plantillas: sirve para reconocer los nombres viejos.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go` y `scripts/dev/dtest.sh gopg ./internal/infrastructure/postgres/` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(agents): assistants are named after what they do`

### Task 5: Fuera la oficina 3D y la tienda

**Files:**
- Delete: `frontend/src/components/office/`, `frontend/src/components/shop/`, `frontend/src/components/presence/{PeopleLayer,PersonTag}.tsx`, `frontend/src/components/department-home/DeptScene.tsx`, `frontend/src/components/nav/Office3dNotice.tsx`, `frontend/src/lib/officeView*.ts`, el recorrido `tour/tours/shop`
- Modify: `frontend/src/components/nav/{RoutedPages,AppShell,ActivationChecklist}.tsx`, `components/OfficeSettings.tsx`, `components/settings/SettingsView.tsx`, `components/company-home/SideCard.tsx`, el `SummaryTab` de `department-home`, `components/onboarding/WelcomeOverlay.tsx`, `lib/preferences.ts`, `lib/navLogic.ts` (quitar `office` de `MoreId`, `ORDER` y `BASE_MORE`), `lib/navLogic.test.mjs`, `lib/store.ts`, `package.json`

- [ ] **Step 1: Prueba que falla.** En `navLogic.test.mjs`: `moreTools` nunca devuelve `"office"`, para ningún perfil. En `navBridge.test.mjs`: `/shop`, `/office` y `/` llevan a `/asistente`.
- [ ] **Step 2: Comprobar que falla.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/navLogic.test.mjs src/lib/navBridge.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Borrar.** Antes de quitar cada carpeta, `grep` de quién la importa desde fuera; lo que no sea 3D y siga en uso se mueve a `lib/`. En Resumen y en Empresa, el hueco del 3D lo ocupan las cifras y la actividad que ya muestran. Las monedas (`CoinCounter`) desaparecen. Una preferencia `office3d` guardada se ignora.
- [ ] **Step 4: Quitar dependencias:** `three`, `@types/three`, `@react-three/*`, `postprocessing` y `pixi.js`, si `grep` confirma que nadie más las usa.
- [ ] **Step 5: Comprobar.** Run: `scripts/dev/dtest.sh fe && scripts/dev/dtest.sh ferun npm run build` — Expected: PASS, y `grep -rn "@react-three\|from \"three\"\|pixi" frontend/src` vacío.
- [ ] **Step 6: Commit** — `feat(web): remove the 3D office and the furniture shop`

### Task 6: «Crear asistente» y vocabulario

**Files:**
- Create: `frontend/src/lib/assistantWords.test.mjs`
- Modify: los tres i18n; `frontend/src/components/agents/AgentBuilder.tsx`; puntos de entrada de `HireWizard` (Settings, DepartmentHome, OrgPage, OfficePage, PositionsScreen) hacia `/crear-agente`; textos visibles del backend que digan «contratar» sobre un agente (`internal/i18nguard`)
- Delete: `frontend/src/components/agents/HireWizard.tsx` (en la ruta donde esté) y las claves `hire.*` y `hire2.*` sin uso

- [ ] **Step 1: Prueba que falla.** `assistantWords.test.mjs` recorre los tres i18n y falla si una clave fuera de una lista explícita `HUMAN_KEYS` contiene `/emplead[oa]s? de IA|contratar|contratad|prueba de empleado/i` (es), `/AI employee|\bhire\b|hiring|employee test/i` (en) o `/funcionário de IA|contratar|teste de funcionário/i` (pt). `HUMAN_KEYS` lleva cada clave que habla de personas reales (RR. HH., legal), revisada una a una.
- [ ] **Step 2: Comprobar que falla.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/assistantWords.test.mjs` — Expected: FAIL con la lista de claves.
- [ ] **Step 3: Cambiar los textos.** Contratar → Crear; empleado de IA → asistente; «Prueba de empleado» → «Prueba del asistente»; especialidad/puesto de un agente → función. El nivel «Empleado» de la persona no cambia. En en: *assistant*, *create*; en pt: *assistente*, *criar*.
- [ ] **Step 4: Unir los dos caminos.** `AgentBuilder` acepta `?office=` y `?template=` para lo que `HireWizard` recibía de su punto de entrada. Un puesto vacío del organigrama abre `/crear-agente` con su oficina ya elegida y al crear queda ocupado.
- [ ] **Step 5: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe && scripts/dev/dtest.sh go ./internal/i18nguard/` — Expected: PASS.
- [ ] **Step 6: Commit** — `feat(web): create assistants instead of hiring employees`

### Task 7: Confirmar antes de actuar, dentro del chat

**Files:**
- Create: `frontend/src/components/simple/ActionCard.tsx`, `frontend/src/lib/actionCardLogic.ts`, `frontend/src/lib/actionCardLogic.test.mjs`
- Modify: `frontend/src/components/simple/SimpleHome.tsx`, i18n

**Interfaces:**
- Consumes: aprobaciones del store (`approval.*`) y su API actual de aprobar y rechazar.
- Produces: `cardOf(a: Approval, me: { id: string; canDecide: boolean }): { mode: "decide" | "waiting" | "done"; titleKey: string; vars: Record<string, string> }`

- [ ] **Step 1: Pruebas que fallan:** quien puede decidir ve `decide`; quien no, `waiting` con el nombre del responsable; una ya decidida o caducada es `done` y no ofrece botones; un tipo de acción desconocido usa `action.generic`.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/actionCardLogic.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Implementar.** «Quiero enviar este correo a {to}. ¿Lo envío?» con [Enviar] [Cambiar] [No]; genérico: «Quiero hacer esto fuera del chat: {what}. ¿Sigo?» con [Sí, sigue] [Cambiar] [No]; en espera: «Esperando a {name}». «Cambiar» abre un campo, rechaza la acción con ese texto como motivo y lo manda al chat para rehacerla. Los botones se bloquean al primer toque.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(chat): ask before acting outside the chat`

### Task 8: Verlo funcionando

- [ ] **Step 1:** Levantar la app con `scripts/dev/e2e/stack.sh up` y actualizar los pasos de `scripts/dev/e2e/tour.sh` que pasaban por la oficina 3D, la tienda o «Contratar».
- [ ] **Step 2:** Recorrido con cuenta normal, líder y admin, a 1280 y 375 px, en es y en: preguntar, ver pasos, abrir una fuente, leer el pie, confirmar un envío (con conector simulado), crear un asistente y poner Legal en «Solo locales». Guardar capturas.
- [ ] **Step 3:** Run: `scripts/dev/dtest.sh go && scripts/dev/dtest.sh gopg && scripts/dev/dtest.sh py && scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 4: Commit** — `test(e2e): tour of the private chat`
