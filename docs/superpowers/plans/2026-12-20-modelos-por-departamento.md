# Modelos y límites por departamento Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Una cuenta admin decide qué modelos y qué límite tienen las cuentas de cada departamento, el servidor lo garantiza en toda llamada, y cada respuesta dice qué modelo la dio.

**Architecture:** Cada departamento guarda una regla (`all`, `local` o `list`). El backend manda al runtime la lista de reglas de toda la rama y un modelo solo sirve si cumple **todas**: así «el más estricto gana» sale solo, sin calcular intersecciones. El runtime las aplica en `candidates()`, por donde pasan chat, tareas, visión, voz y respaldos, y otra vez al cambiar de modelo por tamaño.

**Tech Stack:** Go (chi, pgx), Python 3.12 (FastAPI, pydantic, pytest), Next.js 15 / React 19, Postgres 16. Pruebas en Docker con `scripts/dev/dtest.sh`.

**Spec:** `docs/superpowers/specs/2026-12-20-chatgpt-privado-design.md` (§5.3 y §6.1)

## Global Constraints

- Un subdepartamento puede quitar modelos, nunca añadirlos.
- Falla cerrado: si las reglas no se pueden leer, o ningún modelo las cumple, no se envía nada a ningún modelo.
- La regla es la del **departamento principal de la cuenta** que pide, use el asistente que use. Trabajo programado: la cuenta que lo creó. Sin persona: el departamento base del asistente. Cuenta sin departamento: las reglas de General.
- «Local» = `providers.is_local_endpoint(cfg)`, nunca el id del proveedor por sí solo.
- Sin ninguna regla guardada, el comportamiento es idéntico al de hoy.
- Solo una cuenta admin (`canEditRouting`: dueño o admin con la función de plataforma) cambia modelos, tamaños y cupos. Un líder no. Los cambios de modelos se auditan como `settings.model_access` y los de cupo como `settings.person_quota`.
- Mensaje exacto: «El modelo de tu departamento no está disponible ahora. Inténtalo en unos minutos o avisa a TI.»
- Ningún texto técnico en pantalla; textos en `es.json`, `en.json` y `pt.json` (`npm run check:i18n`).
- Migraciones desde la 1670, idempotentes, con RLS como en `1660_dept_model_tier_caps.sql` y su `down`.
- Una carpeta «Solo modelo local» añade `{local}` a todo trabajo que lea su contenido, sea de quien sea la cuenta. Solo la marca o desmarca un admin.
- El límite por cuenta es el cupo mensual de `internal/personquota`; no se crea otro sistema. El presupuesto total del departamento (`budget_dept.go`) no cambia.

## Review Focus

- Un chat lee un documento de una carpeta marcada y tres mensajes después se pregunta otra cosa: sigue en local (Task 8).
- Legal «Solo locales» y el modelo local caído: error claro, nunca respaldo a la nube (Task 2).
- Ollama apuntado a una dirección pública en un departamento «Solo locales»: rechazado (Task 2).
- Una cuenta de RR. HH. usa un asistente de otro departamento: siguen mandando las reglas de RR. HH. (Task 3).
- A una cuenta la cambian de departamento: desde su siguiente mensaje valen las reglas nuevas (Task 3).
- Falla la lectura de reglas en la base de datos: no sale nada (Task 3).

---

### Task 1: Guardar la regla de cada departamento

**Files:**
- Create: `backend/internal/application/modelaccess.go`, `backend/internal/infrastructure/memory/modelaccess.go`, `backend/internal/infrastructure/postgres/modelaccess.go`
- Create: `backend/internal/infrastructure/postgres/migrations/1670_dept_model_access.sql`, `backend/migrations/down/1670_dept_model_access_down.sql`
- Modify: `backend/internal/tenantdata/routing_tables_test.go` y el registro de tablas que esa prueba vigila
- Test: `backend/internal/application/modelaccess_test.go`, `backend/internal/infrastructure/postgres/modelaccess_pg_test.go`

**Interfaces:**
- Produces:

```go
type ModelAccessRule struct {
	Mode   string   `json:"mode"`             // "all" | "local" | "list" | "deny"
	Models []string `json:"models,omitempty"` // "provider/model" o "provider/*"; solo con "list"
}
type DeptModelAccessStore interface {
	ListDeptModelAccess(ctx context.Context, orgID string) (map[string]ModelAccessRule, error)
	PutDeptModelAccess(ctx context.Context, orgID, officeID string, r ModelAccessRule, by string) error
	DeleteDeptModelAccess(ctx context.Context, orgID, officeID string) error
}
func NormalizeAccess(r ModelAccessRule) (ModelAccessRule, error) // domain.ErrInvalid si no es válida
func BranchAccess(rules map[string]ModelAccessRule, chain []string) []ModelAccessRule // omite "all" y repetidas
```

- [ ] **Step 1: Pruebas que fallan**

```go
func TestNormalizeAccess(t *testing.T) {
	// "list" vacía -> ErrInvalid; "list" con "sin-barra" -> ErrInvalid; "deny" y "otra" -> ErrInvalid (deny es interno)
	// {list, ["OpenAI/gpt-4.1","openai/gpt-4.1"]} -> {list, ["openai/gpt-4.1"]}
	// {local, ["openai/x"]} -> {local, nil}
}
func TestBranchAccessKeepsEveryRuleOfTheBranch(t *testing.T) {
	rules := map[string]ModelAccessRule{"fin": {Mode: "local"}, "cxp": {Mode: "all"}, "prov": {Mode: "list", Models: []string{"ollama/*"}}}
	got := BranchAccess(rules, []string{"prov", "cxp", "fin"})
	want := []ModelAccessRule{{Mode: "list", Models: []string{"ollama/*"}}, {Mode: "local"}}
	// reflect.DeepEqual(got, want)
}
```

En `modelaccess_pg_test.go`: guardar, leer, reemplazar y borrar; otra organización no ve la fila (RLS).

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/application/ -run 'Access'` — Expected: no compila.
- [ ] **Step 3: Implementar.** Tabla `dept_model_access(org_id, office_id, mode CHECK IN ('local','list'), models JSONB DEFAULT '[]', updated_by, updated_at, PRIMARY KEY(org_id, office_id))`. Guardar `all` borra la fila.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go ./internal/application/ ./internal/tenantdata/` y `scripts/dev/dtest.sh gopg ./internal/infrastructure/postgres/ -run ModelAccess` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(models): each department stores which models it may use`

### Task 2: El runtime solo usa modelos permitidos

**Files:**
- Create: `agent-runtime/app/model_access.py`
- Modify: `agent-runtime/app/providers.py` (`ProviderPolicy`, `policy_from_request`, `candidates`), `agent-runtime/app/crewai_engine.py:722` (armado de `plan_` y `usage`), `agent-runtime/app/models.py` (campo de petición y `Usage`)
- Test: `agent-runtime/tests/test_model_access.py`

**Interfaces:**
- Consumes: JSON `model_access: [{"mode","models"}]` en cada petición.
- Produces:

```python
@dataclass(frozen=True)
class AccessRule:
    mode: str                      # local | list | deny
    models: tuple[str, ...] = ()

def rules_from_request(raw: object) -> tuple[AccessRule, ...]  # ausente -> (); malformada -> (AccessRule("deny"),)
def permits(cfg: ProviderConfig, rules: tuple[AccessRule, ...]) -> bool
def fit(cfg: ProviderConfig, rules: tuple[AccessRule, ...]) -> ProviderConfig | None
```

`ProviderPolicy.access: tuple[AccessRule, ...] = ()`; `ERR_DEPT_MODEL = "department_model_unavailable"` (HTTP 422); `Usage.local: bool | None`.

- [ ] **Step 1: Pruebas que fallan**

```python
LOCAL = ProviderConfig("ollama", "openai/llama3.2:3b", base_url="http://10.0.0.5:11434/v1")
PUBLIC = ProviderConfig("ollama", "openai/llama3.2:3b", base_url="https://ollama.example.com/v1")
CLOUD = ProviderConfig("openai", "openai/gpt-4.1", "k")
ONLY_LOCAL = (AccessRule("local"),)

def test_no_rules_changes_nothing():
    assert [c.id for c in candidates([CLOUD, LOCAL], ProviderPolicy())] == ["openai", "ollama"]

def test_local_only_drops_the_cloud_and_public_self_hosted():
    assert [c.id for c in candidates([CLOUD, LOCAL], ProviderPolicy(access=ONLY_LOCAL))] == ["ollama"]
    with pytest.raises(ProviderError) as e:
        candidates([CLOUD, PUBLIC], ProviderPolicy(access=ONLY_LOCAL))
    assert e.value.code == "department_model_unavailable"

def test_every_rule_must_hold():
    rules = (AccessRule("local"), AccessRule("list", ("openai/*",)))
    with pytest.raises(ProviderError):
        candidates([CLOUD, LOCAL], ProviderPolicy(access=rules))

def test_a_listed_model_replaces_the_normal_one():
    p = ProviderPolicy(access=(AccessRule("list", ("openai/gpt-4.1-mini",)),))
    assert candidates([CLOUD], p)[0].model == "openai/gpt-4.1-mini"

def test_malformed_rules_deny():
    assert rules_from_request("x") == (AccessRule("deny"),)
```

Con el motor falso de `test_gateway.py` (`call`), otras dos: `test_a_tier_cannot_pick_a_model_outside_the_list` (tamaño `small`→`gpt-4.1-nano`, lista `openai/gpt-4.1`: se llama a `gpt-4.1`) y `test_local_down_never_reaches_the_cloud` (el local lanza error de conexión: solo se intentó `ollama` y el error final es `department_model_unavailable`).

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh py tests/test_model_access.py -v` — Expected: FAIL, falta el módulo.
- [ ] **Step 3: Implementar.** En `candidates()`, después de `role_model` y antes de residencia: `fit` cada proveedor y quitar los `None`. `fit` devuelve `cfg` si `permits`; si no, el primer modelo concreto de las listas para ese proveedor que cumpla todas las reglas. En `plan_`, omitir el `swapped` que no cumpla `permits`. `usage.local = is_local_endpoint(cfg)` en cada respuesta. Con reglas activas, un `ERR_UNAVAILABLE` o `ERR_TIMEOUT` final se devuelve como `ERR_DEPT_MODEL`.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh py` — Expected: suite completa en PASS.
- [ ] **Step 5: Commit** — `feat(runtime): a department's calls only reach the models it may use`

### Task 3: El backend manda las reglas en toda llamada

**Files:**
- Modify: `backend/internal/application/modelaccess.go`, `backend/internal/application/modelpolicy.go` (campo `Access DeptModelAccessStore`), `backend/internal/infrastructure/runtime/client.go:100-150`, `backend/cmd/server/main.go:163-175`, `backend/cmd/server/docindex.go:66-71`, `backend/internal/application/failure.go`
- Test: `backend/internal/application/modelaccess_test.go`, `backend/internal/infrastructure/runtime/model_access_test.go`

**Interfaces:**
- Consumes: Task 1.
- Produces:

```go
func (s *ModelPolicyService) AccessFor(ctx context.Context, agentID string) []ModelAccessRule
func (s *ModelPolicyService) EmbedAllowed(ctx context.Context, provider string, local bool) bool
// ModelPolicyService.PersonOffice func(ctx context.Context, org, userID string) string // departamento principal; "" = ninguno
// ModelPolicyService.AgentOffice  func(ctx context.Context, org, agentID string) string // departamento base
func (c *Client) WithModelAccess(f func(ctx context.Context, agentID string) []application.ModelAccessRule) *Client
```

- [ ] **Step 1: Pruebas que fallan** (con `routingTree` de `modelrouting_test.go`)

```go
func TestAccessForFollowsTheAccountNotTheAssistant(t *testing.T)        // cuenta de "ventas" (list openai/*), asistente de "fin" (local) -> [{list openai/*}]
func TestAccessForMovedAccount(t *testing.T)                            // PersonOffice pasa de "ventas" a "fin" -> la siguiente llamada da [{local}]
func TestAccessForScheduledWorkUsesItsCreator(t *testing.T)
func TestAccessForNobodyUsesTheAssistantsOffice(t *testing.T)           // actor de sistema, asistente de "fin" -> [{local}]
func TestAccessForAccountWithoutDepartmentUsesGeneral(t *testing.T)
func TestAccessForSubdepartmentInherits(t *testing.T)                   // cuenta de "prov" sin regla, "fin" local -> [{local}]
func TestTierCapFollowsTheAccount(t *testing.T)                         // hoy withDeptCap usa la oficina del pedido; pasa a usar la de la cuenta
func TestAccessForUnknownOffice(t *testing.T)                           // sin persona ni asistente: [{local}] si alguna oficina es local; si no, nil
func TestAccessForStoreErrorDenies(t *testing.T)                        // error al leer -> [{deny}]
func TestEmbeddingsStayInsideWhenADepartmentIsLocalOnly(t *testing.T)   // EmbedAllowed("openai", false)==false; ("ollama", true)==true
```

En el cliente: el cuerpo recibido por un `httptest.Server` lleva `model_access` también cuando `RuntimePolicy` está vacía, y un `model_access` puesto por quien llama se reemplaza.

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/application/ ./internal/infrastructure/runtime/ -run 'Access|Embeddings'` — Expected: no compila.
- [ ] **Step 3: Implementar.** La persona sale de `application.PersonFrom(ctx)`; su departamento principal, del organigrama (nunca de `secondary_affiliations`). El cliente saca el `agent.id` del cuerpo como hace `cacheScope`. La caché usa el mismo TTL que `capsOf`, pero un error devuelve `deny`. `withDeptCap` usa la misma resolución de departamento que `AccessFor`. Si `OfficeTree` devuelve vacío y hay reglas guardadas, también `deny`. Añadir `department_model_unavailable` a `failure.go`, sin reintento automático.
- [ ] **Step 4: Comprobar que no queda ningún camino suelto.** Run: `grep -rn "RuntimeURL\|/v1/" backend/internal backend/cmd --include=*.go | grep -v _test`. Toda llamada que envíe contenido a un modelo debe pasar por la función del cliente que añade la política; la que no, se corrige aquí con su prueba.
- [ ] **Step 5: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go` — Expected: PASS.
- [ ] **Step 6: Commit** — `feat(models): department model rules travel with every runtime call`

### Task 4: API para leer y cambiar las reglas

**Files:**
- Modify: `backend/internal/api/modelpolicy.go`, `backend/internal/application/modelrouting.go` (`DeptTierCap`, `RoutingGet`), `backend/internal/api/home.go` o el archivo que sirve `GET /me/home`
- Test: `backend/internal/api/modelaccess_test.go`

**Interfaces:**
- Produces:
  - `PUT /settings/model-routing/departments/{id}/access` con `ModelAccessRule`, responde `RoutingView`.
  - `DeptTierCap` gana `access` (propia), `access_effective` (`[]ModelAccessRule`), `access_from` (id del departamento) y `available_models` (`[]string` configurados que cumplen la rama).
  - `RoutingView` gana `models: [{"id":"openai/gpt-4.1","label":"GPT-4.1","local":false}]`.
  - `GET /me/home` gana `model_scope`: `"local_only"` o `"may_use_external"`.
  - `func (s *ModelPolicyService) SetDeptAccess(ctx context.Context, office string, r ModelAccessRule) (RoutingView, error)`

- [ ] **Step 1: Pruebas que fallan:** una cuenta normal y un líder reciben 403; el admin guarda y el hijo muestra `access_from` del padre; guardar una regla que deja sin modelos al departamento o a un descendiente responde 422 con código `department_without_model` y no guarda; auditoría `settings.model_access` con `before` y `after`; `model_scope` es `local_only` solo si las reglas de la persona excluyen todo modelo externo.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/api/ -run ModelAccess` — Expected: FAIL (404).
- [ ] **Step 3: Implementar** `SetDeptAccess` y la ruta con el mismo permiso que `putModelRoutingDept`.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go ./internal/api/ ./internal/application/` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(api): read and set the models of each department`

### Task 5: Cupo por cuenta según su departamento

**Files:**
- Create: `backend/internal/infrastructure/postgres/migrations/1671_dept_account_quota.sql` y su `down`
- Modify: `backend/internal/personquota/{personquota,memstore,pg}.go`, `backend/internal/api/person_quota.go`, `backend/internal/api/router.go`, `frontend/src/lib/personQuotaLogic.ts` y las pantallas que dejan al líder editar cupos o aprobar aumentos
- Test: `backend/internal/personquota/dept_quota_test.go`, `backend/internal/api/person_quota_api_test.go`, `backend/internal/infrastructure/postgres/person_quota_pg_test.go`

**Interfaces:**
- Produces:

```go
// Store gana:
DeptQuotas(ctx context.Context, org string) (map[string]float64, error) // oficina -> USD al mes por cuenta
SetDeptQuota(ctx context.Context, org, office string, usd *float64, by string) error // nil la quita
// chain: departamento principal de la cuenta y sus superiores, el más cercano primero
func BaseQuota(cfg Config, override *float64, dept map[string]float64, chain []string) (usd float64, from string) // from: "account" | id de oficina | "company"
```

  `PUT /quota/departments/{id}` con `{monthly_usd: number|null}`; `POST /quota/departments/{id}/requests` con `{note: string}` (líder de esa oficina); `Request` gana `scope` (`account` | `department`) y `note`; aprobar una de departamento recibe `{monthly_usd: number}`. `GET /quota/people` gana `departments: [{office_id, own_usd, effective_usd, from}]`.

- [ ] **Step 1: Pruebas que fallan**

```go
func TestBaseQuotaOrder(t *testing.T) {
	cfg := Config{DefaultUSD: 50}
	dept := map[string]float64{"rh": 20, "rh-nomina": 30}
	// excepción 5            -> 5, "account"
	// chain [rh-nomina, rh]  -> 20, "rh"      (el más estricto de la rama gana)
	// chain [rh-seleccion, rh] -> 20, "rh"
	// chain [ventas]         -> 50, "company"
}
```

En la API: el líder recibe 403 en `PUT /quota/people/{id}`, `PUT /quota/departments/{id}` y al aprobar un aumento; el admin puede los tres; «Pedir más» aparece en «Te necesitan» del admin y no en el del líder; el líder sigue viendo el gasto de su gente. El líder pide para su departamento (202) y no para otro (403); una cuenta normal no puede pedir para un departamento (403); al aprobarla, el admin fija el nuevo cupo del departamento y todas sus cuentas lo tienen; pedir dos veces con una pendiente devuelve la misma.

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/personquota/ ./internal/api/ -run Quota` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Tabla `dept_account_quotas(org_id, office_id, monthly_usd CHECK >= 0, set_by, updated_at, PRIMARY KEY(org_id, office_id))` con RLS. Un 0 en un departamento significa «sin límite propio» y no gana a un superior. `leader_max_usd` deja de usarse y no se borra. Las pruebas viejas que daban ese permiso al líder se cambian al nuevo comportamiento.
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go`, `scripts/dev/dtest.sh gopg ./internal/infrastructure/postgres/ -run Quota` y `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(quota): monthly limit per account by department, set only by an admin`

### Task 6: Cada respuesta recuerda qué modelo la dio

**Files:**
- Create: `backend/internal/infrastructure/postgres/migrations/1672_message_model.sql` y su `down`
- Modify: `domain.Message` y los `AddMessage`/lecturas de mensajes en `memory` y `postgres`; `backend/internal/application/chat.go:846-890` y `:1088`; `backend/internal/api/chat_history.go`; el tipo Go del uso del runtime
- Test: `backend/internal/application/chat_model_test.go`, prueba de Postgres junto a las de mensajes

**Interfaces:**
- Consumes: `Usage.provider`, `Usage.local` (Task 2).
- Produces: `chat.message` y el historial llevan `model_provider` (string) y `model_local` (bool), ausentes si no se conocen.

- [ ] **Step 1: Pruebas que fallan:** una respuesta con `provider:"ollama", local:true` llega con esos campos en el evento y en el historial; tras un respaldo se guarda el proveedor que respondió, no el primero; una respuesta de reserva (`fallbackReply`) no lleva ninguno.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/application/ -run ChatModel` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Columnas `model_provider TEXT NOT NULL DEFAULT ''` y `model_local BOOLEAN` (nula si no se conoce).
- [ ] **Step 4: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go` y `scripts/dev/dtest.sh gopg ./internal/infrastructure/postgres/` — Expected: PASS.
- [ ] **Step 5: Commit** — `feat(chat): each answer says which model gave it`

### Task 7: Página «Modelo de IA»

**Files:**
- Create: `frontend/src/components/admin/AiModelPage.tsx`, `frontend/src/components/admin/DeptModelsTable.tsx`, `frontend/src/lib/deptModelsLogic.ts`, `frontend/src/lib/deptModelsLogic.test.mjs`
- Modify: `frontend/src/lib/modelRoutingApi.ts`, `frontend/src/lib/modelRoutingLogic.ts`, `frontend/src/lib/companyHomeLogic.ts` (sección `model` dentro de `platform`), `frontend/src/components/company-home/TabPanels.tsx`, `frontend/src/components/admin/AdminModelRouting.tsx` (pasa a «Avanzado»), `frontend/src/lib/errorsCore.ts`, `frontend/package.json` (`test:unit`), los tres i18n

**Interfaces:**
- Consumes: Task 4; Task 5 (`/quota/departments/{id}`); `ModelProviderSettings` (elegir proveedor y probar).
- Produces: `/empresa?tab=plataforma&s=modelo` (usar el slug real de `TAB_SLUG`).

```ts
export type AccessMode = "all" | "local" | "list";
export interface AccessRule { mode: AccessMode; models?: string[] }
export interface DeptRow { id: string; name: string; depth: number; own: AccessRule | null; inheritedFrom: string; available: string[] }
export function deptRows(v: RoutingView): DeptRow[];                       // orden de árbol
export function selectableModels(v: RoutingView, office: string): string[]; // solo lo que permite la rama de arriba
export function accessSummary(r: DeptRow): { key: string; vars?: Record<string, string | number> };
```

- [ ] **Step 1: Pruebas que fallan:** los hijos salen debajo de su padre con `depth` mayor; con el padre en `local`, `selectableModels` del hijo no ofrece ninguno externo; `accessSummary` da `dmodel.inherited` con el nombre del padre, `dmodel.local`, `dmodel.all` y `dmodel.list` con `count`.
- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh ferun node --test src/lib/deptModelsLogic.test.mjs` — Expected: FAIL.
- [ ] **Step 3: Implementar la página.** Arriba, dos tarjetas: «En la nube» y «En nuestros servidores», cada una filtra `ModelProviderSettings` por `local`; botón «Probar». Debajo, la tabla con tres columnas: «Modelos permitidos», «Tamaño máximo» y «Límite por cuenta al mes», editable ahí mismo, más un enlace al presupuesto total del departamento. Al final, «Avanzado» plegado con `AdminModelRouting`. Textos: «Todos los de la empresa», «Solo locales», «Elegir modelos», «Heredado de {name}». Sin permiso de edición, todo en solo lectura.
- [ ] **Step 4: Errores.** `department_model_unavailable` usa el mensaje de Global Constraints; `department_without_model`: «Así, {name} se quedaría sin ningún modelo. Elige al menos uno.»
- [ ] **Step 5: Comprobar que pasan.** Run: `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 6: Commit** — `feat(web): AI model page with models and limits per department`

### Task 8: Carpetas «Solo modelo local»

**Files:**
- Create: `backend/internal/localonly/{localonly,memstore,pg}.go`, `backend/internal/infrastructure/postgres/migrations/1674_local_only_folders.sql` y su `down`, `backend/internal/api/local_only.go`, `frontend/src/components/files/LocalOnlyToggle.tsx`
- Modify: `backend/internal/drive/{service,agent,chunksearch,ocr,vision,edit}.go`, `backend/internal/docindex` (elección de embeddings por archivo), `backend/internal/application/modelaccess.go`, `backend/internal/infrastructure/runtime/client.go`, el guardado de memorias, los puntos que entregan archivos a MCP, API pública y agentes externos, `FilesScreen.tsx`, `SimpleHome.tsx`, i18n
- Test: `backend/internal/localonly/localonly_test.go`, `backend/internal/api/local_only_test.go`, prueba de Postgres

**Interfaces:**
- Consumes: `ModelAccessRule`, `AccessFor` (Task 3).
- Produces:

```go
type Work struct{ Kind, ID string } // "conversation" | "request"
type Service struct{ /* Store, Folders */ }
func (s *Service) SetFolder(ctx context.Context, org, folderID string, on bool, by string) error
func (s *Service) FileMarked(ctx context.Context, org, fileID string) (bool, error) // propia, o de cualquier carpeta de arriba
func (s *Service) MarkWork(ctx context.Context, org string, w Work) error           // no se puede desmarcar
func (s *Service) WorkMarked(ctx context.Context, org string, w Work) (bool, error)
func WithWork(ctx context.Context, w Work) context.Context
```

  `PUT /files/folders/{id}/local-only` con `{on: bool}` (solo admin). Los mensajes ganan `local_only: true`.

- [ ] **Step 1: Pruebas que fallan**

```go
func TestSubfolderInheritsTheMark(t *testing.T)
func TestReadingAMarkedFileMarksTheConversation(t *testing.T)     // y la siguiente llamada lleva {local}, aunque ya no lea nada
func TestTasksOfAMarkedRequestStayLocal(t *testing.T)             // incluida una tarea reanudada tras reiniciar
func TestFilesWrittenByMarkedWorkAreMarked(t *testing.T)          // aunque se guarden fuera de la carpeta
func TestMemoryFromMarkedWorkIsNotRecalledElsewhere(t *testing.T)
func TestMarkedFileIsNeverSentToAnExternalAgentOrMCP(t *testing.T)
func TestMarkedFileEmbedsLocallyOrByKeywords(t *testing.T)        // al marcar se borran sus vectores externos
func TestStoreErrorCountsAsMarked(t *testing.T)
func TestOnlyAdminMarks(t *testing.T)                             // líder y cuenta normal: 403; auditoría "folder.local_only"
func TestAccountWithoutLocalModelIsTold(t *testing.T)             // código "local_only_not_allowed" con el texto del spec
```

- [ ] **Step 2: Comprobar que fallan.** Run: `scripts/dev/dtest.sh go ./internal/localonly/ ./internal/api/ -run 'Local|Marked|Subfolder|OnlyAdmin'` — Expected: no compila.
- [ ] **Step 3: Implementar.** La marca del trabajo se escribe **antes** de devolver el contenido leído; si no se puede escribir, la lectura falla. El cliente del runtime consulta `WorkMarked` en cada llamada. Un adjunto subido al chat no está marcado, salvo que venga de una carpeta marcada.
- [ ] **Step 4: Buscar caminos sueltos.** Listar con `grep` toda función que lea el contenido de un archivo del drive y comprobar que pasa por el punto que marca; añadir una prueba que falle si aparece un lector nuevo fuera de esa lista.
- [ ] **Step 5: Pantalla.** Candado y «Solo modelo local» en la carpeta; el interruptor solo lo ve el admin. En el chat: «Este chat usa solo el modelo local porque leyó un documento protegido.»
- [ ] **Step 6: Comprobar que pasan.** Run: `scripts/dev/dtest.sh go`, `scripts/dev/dtest.sh gopg` y `scripts/dev/dtest.sh fe` — Expected: PASS.
- [ ] **Step 7: Commit** — `feat(files): folders whose content only reaches a local model`

### Task 9: Prueba de punta a punta y documentación

**Files:**
- Modify: `docs/onprem/modelos.md`
- Create: `backend/internal/api/modelaccess_e2e_test.go`

- [ ] **Step 1: Prueba** `TestLegalOnlyLocalEndToEnd`: con un runtime falso que registra peticiones, Legal en `local` y Marketing con `openai/*`. Una cuenta de cada departamento pregunta al **mismo** asistente; la de Legal llega con `[{local}]`, la de Marketing con su lista, y una tarea de proyecto creada por la cuenta de Legal también llega con `[{local}]`.
  Segunda prueba, `TestSharedLegalFolderStaysLocal`: la cuenta de Marketing abre una carpeta marcada de Legal y ninguna llamada sale con un modelo externo.
- [ ] **Step 2: Ejecutarla.** Run: `scripts/dev/dtest.sh go ./internal/api/ -run 'EndToEnd|SharedLegal'` — Expected: PASS. Si falla, se corrige el camino que perdió la regla.
- [ ] **Step 3: Documentar** en `docs/onprem/modelos.md`: las tres opciones, la herencia, qué cuenta como local, qué pasa con el índice de documentos y qué ve la persona si el modelo local cae.
- [ ] **Step 4: Suite completa.** Run: `scripts/dev/dtest.sh go && scripts/dev/dtest.sh gopg && scripts/dev/dtest.sh py && scripts/dev/dtest.sh fe` — Expected: PASS (las intermitentes conocidas se repiten solas).
- [ ] **Step 5: Commit** — `docs(onprem): models and limits per department`
