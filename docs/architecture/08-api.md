# 08 - API

> Nota 2026-12-06: el producto es solo para corporativos con varios departamentos (ver CLAUDE.md). El valor `audience=solo` del registro y el `kind: solo` de `/me/welcome` (oficina personal) describen lo que el código aceptaba hasta hoy; no son una opción de producto y se retiran. La oficina «General» de más abajo es la base de las empresas ya creadas, no una oficina «con todo» para una persona sola.

Base: `/api/v1`, JSON. Todo lo definido en el SPEC se **mantiene identico** (marcado **[SPEC]**). Lo demas es extension aditiva, por fase.

## 1. Convenciones

| Tema | Regla |
|---|---|
| Auth | Fase 1: ninguna (org `demo`). Fase 2: `Authorization: Bearer <JWT>`; `org_id` del token, **nunca** del body/URL. WS con ticket (03). |
| IDs | uuid; agentes por `slug` (ej. `sales`) como en el SPEC. |
| Errores | `application/problem+json`: `{type, title, status, code, detail, request_id, errors?:[{field,message}]}`. Codigos estables: `validation_failed`, `not_found`, `forbidden`, `conflict`, `budget_exhausted`, `rate_limited`, `approval_required`, `invalid_state`. |
| Paginacion | Cursor: `?limit=50&cursor=<opaco>` -> `{items:[], next_cursor}`. **[SPEC]** `GET` de listas sin paginar siguen devolviendo array simple si no se pasa `limit`/`cursor` (compatibilidad). |
| Filtros | `?status=a,b&agent_id=&customer_id=&since=&until=&q=`; orden `?sort=-created_at`. |
| Idempotencia | `Idempotency-Key` en POST que crean (requests, runs, messages). Reutilizar clave+mismo body => misma respuesta. |
| Concurrencia | `ETag`/`If-Match` en PATCH de agentes, workflows, reglas. |
| Trazabilidad | `X-Request-Id` entrante/saliente; todo evento/audit lo incluye. |
| Permisos | Cada endpoint declara el permiso requerido (06); sin permiso => 403 (o 404 si revelar existencia es sensible). |
| Versionado | `/api/v1`; cambios incompatibles => `/api/v2`. Campos nuevos son aditivos. |

## 2. Fase 1 - SPEC (sin cambios)

| Metodo y ruta | Notas |
|---|---|
| `GET /agents`, `GET /agents/{id}`, `GET /agents/{id}/detail` | **[SPEC]** |
| `GET /tasks?agent_id=&status=`, `GET /tasks/{id}` | **[SPEC]** |
| `POST /requests` `{text}` -> `202 {request_id}` | **[SPEC]**; extension opcional: `{text, customer_id?, budget_cap_usd?}` |
| `GET /requests`, `GET /requests/{id}` | **[SPEC]** |
| `GET/POST /conversations/{id}/messages`, `GET /conversations` | **[SPEC]** |
| `GET /approvals?status=`, `POST /approvals/{id}/decision` `{decision, note?}` | **[SPEC]** (ver "Permisos permanentes por proyecto" más abajo para `always_allow`) |
| `GET /reports`, `GET /reports/{id}`, `GET /activity?limit=`, `GET /metrics`, `GET /healthz`, `POST /demo/reset` | **[SPEC]** |
| `GET /ws` | **[SPEC]** + extensiones (03) |

Extension compatible de `GET /metrics`: ademas de `{tasks_active, tasks_done, approvals_pending, cost_usd, budget_usd, errors, requests_total}` puede incluir `cost_by_agent`, `budget_period`, `budget_used_pct`.

## 3. Fase 1+ - Extensiones operativas (bajo riesgo)

### Requests y tareas
| Ruta | Descripcion | Permiso |
|---|---|---|
| `POST /requests/{id}/cancel` | Cancela pendientes/en curso; request `failed` con `reason=cancelled` | `tasks:cancel` |
| `POST /requests/{id}/clarify` `{answers:[{question,answer}]}` | Responde `clarifying_questions` del plan | `requests:create` |
| `GET /requests/{id}/timeline` | Eventos causales ordenados (`events` por `correlation_id`) | `tasks:read` |
| `GET /requests/{id}/cost` | Desglose por tarea/agente/modelo | `reports:read` |
| `GET /reports/{id}/evidence` | Cadena de evidencia (B6): citas comprobadas de las tareas del informe, verificadas primero (`evidence-chain.md`) | `reports:read` |
| `POST /tasks/{id}/retry` | Reintento manual de `failed`/`blocked` | `tasks:cancel` |
| `POST /tasks/{id}/cancel` | Cancela una tarea | `tasks:cancel` |
| `GET /tasks/{id}/interactions` | Trazas (`agent_interactions`), con cuerpos solo para `audit:read` | `audit:read` |

### Conversaciones
| Ruta | Descripcion |
|---|---|
| `POST /conversations` `{title, participants, customer_id?}` | Crear conversacion usuario-agente |
| `GET /conversations?agent_id=&customer_id=&kind=` | Filtros |
| `GET /conversations/{id}/messages?since=` | Incremental |

### Aprobaciones
| Ruta | Descripcion |
|---|---|
| `GET /approvals/{id}` | Detalle con `args` exactos, cadena de delegacion, riesgo |
| `POST /approvals/{id}/decision` | **[SPEC]**; respuesta incluye la `Approval` resuelta; `409 invalid_state` si ya resuelta o `args_hash` cambio. Con gobierno (sec. 14.6): `403` si el actor es un agente, no alcanza el rol requerido o es el solicitante; doble aprobacion = la primera responde `pending` con `decisions` |
| `GET /approvals?status=&risk=&agent_id=` | Filtros |

### Eventos y actividad
| Ruta | Descripcion |
|---|---|
| `GET /events?since_seq=&types=&limit=` | Replay sin WS (03) |
| `GET /events/stream` | SSE equivalente al WS (solo servidor->cliente) |
| `GET /activity?limit=&agent_id=&kind=` | **[SPEC]** + filtros |

### Salud y descubrimiento
`GET /healthz` **[SPEC]** devuelve `{status}`; extension `GET /readyz` (PG, Redis, runtime con `mode`, `engine`, `contract_versions`) y `GET /version`.

## 4. Fase 2 - Identidad, multitenant y gobierno

### Auth y organizacion: implementado (A2)

Rutas reales bajo `/api/v1` (con `AUTH_ENABLED=true`; código en `backend/internal/auth`). La tabla de diseño original sigue debajo como referencia de lo pendiente (OIDC, roles personalizados, departamentos).

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /auth/config` | `{enabled, registration}`: el frontend decide entre login y demo abierta. Existe también con auth apagada (`enabled:false`) | público |
| `POST /auth/register`, `POST /auth/login` | Crea cuenta + organización (owner) / abre sesión. Devuelven `{token_type, access_token, expires_in, expires_at, user, org_id, role}`; el refresh token **no va en el cuerpo**: llega en la cookie `Set-Cookie` descrita abajo | público, con límite por IP y por correo |
| `POST /auth/refresh`, `POST /auth/logout` | Sin cuerpo: el refresh token se lee de la cookie. `refresh` lo **rota** (cookie nueva + `access_token` nuevo; reutilizar uno ya rotado revoca toda la familia, responde `401` y borra la cookie). `logout` revoca la familia, borra la cookie y es idempotente. Exigen la cabecera `X-WFAI-CSRF` y, si el navegador envía `Origin`, que esté en `ALLOWED_ORIGINS` o sea el mismo host; si no, `403 {code:"csrf"}` | público (cookie) |
| `GET /auth/me` | Usuario, `org_id`, rol, permisos efectivos y `orgs: [{org_id, role}]` | autenticado |
| `POST /auth/switch-org` `{org_id}` | Nueva sesión del mismo usuario en otra organización suya (403 si no es miembro) | autenticado |
| `POST /auth/logout-all` | Revoca todas las sesiones del usuario | autenticado |
| `GET /auth/members`, `POST /auth/members`, `PATCH/DELETE /auth/members/{id}` | Miembros; nadie asigna un rol por encima del suyo (`CanAssign`), el último owner no se puede quitar | `members:read` / `members:invite` / `members:manage` |
| `GET /invitations`, `POST /invitations` `{email, role, department_id?, profession?, lead?}`, `DELETE /invitations/{id}` | Invitaciones. `POST` devuelve el `token` **una sola vez** (solo se guarda su SHA-256); caduca en 7 días; una nueva invitación al mismo correo revoca la anterior. E1 (§41): equipo, profesión y marca de responsable opcionales | `members:read` / `members:invite` |
| `POST /auth/invitations/accept` `{token, name?, password}` | Usuario nuevo: crea la cuenta. Usuario existente con ese correo: exige su contraseña (mismo bloqueo que el login). Falla si caducó, se usó, se revocó o quien invitó ya no puede otorgar ese rol | público, con límite por IP |
| `GET /ws?access_token=` | WebSocket autenticado; se cierra al caducar el token y el cliente reconecta con uno nuevo | autenticado |

**Cookie del refresh token** (decisión del dueño: nunca en `localStorage` ni en el cuerpo JSON): `wfai_refresh` (`AUTH_COOKIE_NAME`), `HttpOnly; SameSite=Strict; Path=/api/v1/auth; Max-Age=` vida del refresh token (30 d) y `Secure` salvo `AUTH_COOKIE_SECURE=false` (solo desarrollo en http plano; `docker-compose.yml` lo apaga). El access token (15 min) vive solo en memoria del frontend y viaja como `Authorization: Bearer`; al recargar se recupera con `POST /auth/refresh`. `register`, `login`, `refresh`, `switch-org` (que además termina la familia anterior) e `invitations/accept` fijan la cookie; `logout` y `logout-all` la borran. CORS con la lista de orígenes permitidos responde `Access-Control-Allow-Credentials: true` y acepta la cabecera `X-WFAI-CSRF` (el frontend llama con `credentials: "include"`). Defensa CSRF en capas: `SameSite=Strict`, cabecera personalizada obligatoria (no la puede enviar un formulario ni una petición simple entre sitios), comprobación de `Origin`/`Sec-Fetch-Site`, y la cookie solo vale en `/auth/*`: el resto de la API exige el bearer. Clientes que no son navegador (scripts) leen el `Set-Cookie` y lo reenvían con la cabecera.

### Permisos permanentes por proyecto (A1 decisiones)

Al aprobar, una persona puede elegir "permitir siempre esta clase de acción en este proyecto". Solo para acciones **internas y reversibles**; nunca para enviar fuera, publicar, pagar, borrar ni `code.run` (que siempre pide su aprobación por ejecución, ligada al hash del código). Diseño y reglas: [06-permisos-autonomia.md](06-permisos-autonomia.md) sec. 10.

| Ruta | Descripcion | Permiso |
|---|---|---|
| `POST /approvals/{id}/decision` `{decision:"approve", always_allow?:true, always_allow_any_agent?:bool, always_allow_days?:1..90}` | Aprueba y, si el servidor lo permite, guarda el permiso. Respuesta: la aprobación (plana) más `standing:{...}` si se creó, o `standing_error` si no se pudo (la aprobación única sí queda hecha). `always_allow` con `reject`, o con la función apagada, da `400 invalid` | `approvals:decide` |
| `GET /projects/{id}/standing-approvals` | `[{id, project_id, agent_id ("" = cualquier agente), tool, action, approval_id, created_by, created_at, expires_at, revoked_at?, revoked_by?, use_count, last_used_at?, status:"active"\|"revoked"\|"expired"}]`, historial incluido, más nuevo primero | `approvals:read` |
| `DELETE /projects/{id}/standing-approvals/{sid}` | Revoca (idempotente; `404` si no es de ese proyecto) | `approvals:decide` |
| `POST /approvals/{id}/counterargument` `{locale?}` | Abogado del diablo (B8): genera una vez y cachea la revisión consultiva de una aprobación de riesgo alto. `400` si no es de riesgo alto, `409` si ya se decidió, `503 unavailable` / `423 blocked` / `402 budget_exceeded` si no se pudo (la aprobación sigue decidible). Ver `devils-advocate.md` | `approvals:decide` |
| `GET /approvals/{id}/counterargument` | La revisión en caché, o `404 not_generated` | `approvals:read` |

`Approval` gana `tool`, `project_id` y `standing_eligible` (el servidor lo pone solo si la acción cumple las reglas; la UI muestra la casilla únicamente entonces, y el servidor lo vuelve a comprobar). Una aprobación automática nace `approved` con `decisions:[{by:"standing:<id>", role:"standing"}]`. Auditoría: `standing_approval.created|used|revoked` y `approval.auto_approved` (más `approval.*` de siempre). Config: `STANDING_APPROVAL_DAYS` (30 por defecto, máx. 90). Migración `540_standing_approvals.sql` (down: `migrations/down/540_standing_approvals_down.sql`).

Auditoría: `invitation.created`, `invitation.revoked`, `invitation.accepted`, `invitation.accept_refused`, `invitation.refused` (solo el dominio del correo, nunca el token).

### Auth y organizacion: diseño original
| Ruta | Descripcion | Permiso |
|---|---|---|
| `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout` | Si hay login propio (alternativa: OIDC externo) | publico |
| `GET /auth/oidc/{provider}/start`, `.../callback` | SSO | publico |
| `GET /me` | Usuario, org, roles, permisos efectivos | autenticado |
| `POST /ws/ticket` | Ticket de un solo uso para WS | autenticado |
| `GET /org`, `PATCH /org` | Nombre, ajustes, presupuesto, `max_delegation_depth`, `max_autonomy` | `budget:manage` / admin |
| `GET/POST/PATCH/DELETE /users`, `POST /users/{id}/invite` | Gestion de usuarios | `roles:manage` |
| `GET/POST/PATCH/DELETE /roles`, `PUT /users/{id}/roles` | RBAC | `roles:manage` |
| `GET/POST/PATCH/DELETE /departments` | Estructura | `agents:configure` |

### Agentes (configuracion)
| Ruta | Descripcion | Permiso |
|---|---|---|
| `POST /agents` | Crear agente (slug, persona, rol, departamento) | `agents:configure` |
| `PATCH /agents/{id}` | Persona, responsabilidades, `runtime_profile`, `active`, presupuesto mensual (If-Match) | `agents:configure` |
| `PUT /agents/{id}/autonomy` `{autonomy, rules?}` | Nivel y reglas; auditado | `agents:set_autonomy` |
| `POST /agents/{id}/autonomy/simulate` `{rules, window:"30d"}` | Evalua reglas contra tool_requests historicos | `agents:set_autonomy` |
| `GET/PUT /agents/{id}/tools` | Herramientas concedidas (`max_risk`, `constraints`, override) | `tools:grant` |
| `GET /agents/{id}/memory?scope=&customer_id=` | Memoria visible | `memory:read` |
| `GET /agents/{id}/metrics?period=` | Tareas, tiempo, costo, tasa de aprobacion | `tasks:read` |

### Herramientas
`GET /tools`, `GET /tools/{key}` (schema de args, riesgo), `PATCH /tools/{key}` (habilitar/deshabilitar, `requires_approval`), `GET /tool-calls?task_id=&agent_id=&status=`.

### Clientes y contactos
| Ruta | Descripcion |
|---|---|
| `GET /customers?q=&status=`, `POST /customers`, `GET/PATCH/DELETE /customers/{id}` | CRUD (DELETE = derecho al olvido, async + audit) |
| `GET /customers/{id}/timeline` | Requests, conversaciones, documentos, aprobaciones del cliente |
| `GET/POST /customers/{id}/contacts`, `PATCH/DELETE /contacts/{id}` | Contactos |
| `GET /customers/{id}/memory`, `POST /customers/{id}/memory`, `PATCH/DELETE /memories/{id}` | Memoria de cliente (editable por usuarios) |
| `POST /customers/merge` `{source_id, target_id}` | Operacion explicita y auditada |

### Memoria
`GET /memories?scope=&agent_id=&customer_id=&key=` (siempre exige el filtro de scope; sin el => 400), `POST /memories`, `PATCH /memories/{id}` (`pinned`, `value`), `DELETE /memories/{id}`, `GET /memories/{id}/history`.

### Documentos y reportes
`GET /documents?customer_id=&kind=`, `POST /documents` (multipart o URL firmada), `GET /documents/{id}`, `GET /documents/{id}/content` (redirect firmado), `DELETE /documents/{id}`; `GET /reports?request_id=`, `GET /reports/{id}/export?format=md|pdf|json`.

### Presupuesto y costos
| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /budget` | Estado: limite, usado, reservado, proyeccion | `reports:read` |
| `GET /costs?group_by=agent|model|day|request&from=&to=` | Series para el dashboard | `reports:read` |
| `PUT /budget` `{budget_usd, period, per_request_cap}` | Cambio de limites | `budget:manage` |
| `POST /budget/override` `{amount_usd, expires_at, reason}` | Excepcion puntual | `budget:manage` |

### Notificaciones
`GET /notifications?status=unread`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET/PUT /notification-preferences`.

### Auditoria
**Implementado en el backend (contrato real en la sec. 14):** `GET /audit` (filtros `from`, `to`, `actor`, `type`, `entity`, `request_id`; cursor), `GET /audit/export?format=jsonl|csv` (streaming sincrono, con la cadena de hash para SIEM) y `GET /audit/verify` (verificacion de la cadena, ancla externa opcional), todos con `audit:read`. Lo de abajo era el diseno inicial; difiere en: el export es sincrono (no 202), no esta firmado (la cadena de hash permite verificarlo; la firma queda pendiente) y no hay filtro `decision` (usa `type=policy.decision` y mira `details.effect`).

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /audit?actor=&action=&entity_type=&entity_id=&from=&to=&decision=` | Busqueda paginada | `audit:read` |
| `GET /audit/verify?from=&to=` | Verifica cadena de hash | `audit:read` |
| `GET /audit/export?format=csv|json` | Export firmado (async -> 202 + URL) | `audit:read` |

## 5. Fase 2 - Workflows

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /workflows`, `GET /workflows/{key}?version=` | Definiciones | `workflows:manage` |
| `POST /workflows` `{key, definition}` | Crea version `draft` (valida DSL, devuelve errores por paso) | `workflows:manage` |
| `POST /workflows/{key}/versions/{v}/publish` | Pasa a `active` | `workflows:manage` |
| `POST /workflows/{key}/dry-run` `{inputs}` | Camino simulado sin efectos | `workflows:manage` |
| `POST /workflows/{key}/runs` `{inputs}` | Inicia run manual (202 `{run_id}`) | `workflow:operate` |
| `GET /workflow-runs?status=&workflow=&customer_id=` | Listado | `tasks:read` |
| `GET /workflow-runs/{id}` | Run + pasos + grafo con estado | `tasks:read` |
| `POST /workflow-runs/{id}/cancel` | Cancelar | `workflow:operate` |
| `POST /workflow-runs/{id}/steps/{key}/retry` | Reintentar paso | `workflow:operate` |
| `POST /workflow-runs/{id}/signals` `{signal, payload}` | Senal externa para pasos `wait` | `workflow:operate` |

## 6. Fase 3+ - Integraciones y herramientas reales

| Ruta | Descripcion |
|---|---|
| `GET /integrations` | Catalogo y estado por org (`gmail`, `slack`, `whatsapp`, `hubspot`, `calendar`, `drive`, `m365`, `erp`) |
| `POST /integrations/{provider}/connect` -> `{auth_url}`; `GET /integrations/{provider}/callback` | OAuth |
| `DELETE /integrations/{provider}` | Desconecta y revoca tokens |
| `GET /integrations/{provider}/status`, `POST /integrations/{provider}/test` | Salud |
| `POST /webhooks/{provider}` | Entrada de eventos (firma HMAC/anti-replay; publico pero verificado); persiste y emite `integration.inbound` |
| `GET/POST /secrets`, `DELETE /secrets/{name}` | Solo escritura (los valores nunca se devuelven) - permiso `integrations:manage` |
| `GET /inbox?channel=&customer_id=` | Mensajes entrantes (contenido marcado `external_untrusted`) |
| `POST /approvals/{id}/decision` con `{edit:{...}}` | Aprobar con edicion (genera nuevo `args_hash`, queda auditado) |

## 7. Contrato interno Go -> agent-runtime (extensiones aditivas)

Todo lo del SPEC se mantiene. Extensiones (campos opcionales, el runtime puede ignorarlas):

| Endpoint | Cambio |
|---|---|
| `POST /v1/run-task` | Request: `+contract_version`, `+limits:{max_tokens, max_cost_usd, timeout_s}`, `+untrusted:[{id,source,trust,text}]` (reemplaza progresivamente `external_content`), `+attempt`. Response: `+memory_writes:[{scope,key,value,kind,confidence}]`, `+delegations:[{to_agent_id,title,description}]`. |
| `POST /v1/plan` | Request: `+constraints:{max_tasks, allow_agents}`, `+customer_id`. Response: `+workflow_hint?:string` (clave de workflow sugerido). |
| `POST /v1/summarize` | Nuevo (resumen de conversacion/tarea para memoria) `{texts, max_tokens}` -> `{summary, usage}` |
| `GET /healthz` | `+engine`, `+contract_versions`, `+runtime_version` |
| Headers | `X-Request-Id`, `X-Runtime-Contract` |

Ninguna de estas lleva credenciales ni identidad completa del usuario: solo `agent` y `customer_id` opaco.

## 8. Ejemplos

**Crear request con cliente y tope**
```http
POST /api/v1/requests
Idempotency-Key: 6f1c...
{"text":"Prepara una propuesta de $50,000 para Acme","customer_id":"c0ffee00-...","budget_cap_usd":1.50}
-> 202 {"request_id":"..."}
```

**Decidir aprobacion con error de estado**
```http
POST /api/v1/approvals/9a2.../decision
{"decision":"approve","note":"ok, revisado con legal"}
-> 409 {"type":"about:blank","title":"Invalid state","status":409,"code":"invalid_state","detail":"approval already resolved"}
```

**Actualizar autonomia**
```http
PUT /api/v1/agents/assistant/autonomy
If-Match: "v7"
{"autonomy":"rules","rules":[{"id":"r2","effect":"allow","tool":"email.send","when":"args.template in ['meeting_confirmation']","limits":{"per_day":30}}]}
-> 200 {"agent":{...},"effective_autonomy":"rules"}
```

## 9. Generacion y pruebas del contrato

- Fuente de verdad: `backend/api/openapi.yaml` (OpenAPI 3.1); tipos TS del frontend y validadores de handlers se generan desde ahi (`oapi-codegen`, `openapi-typescript`).
- Tests de contrato contra el spec en CI; `breaking-change` check con `oasdiff` en cada PR.
- Colecciones de ejemplos como pruebas e2e (`httpyac`/Playwright API).


## 11. Plantillas de workflow, onboarding, tono regional y programaciones (mejoras #4, #9, #10, #14)

Extension **aditiva y retrocompatible** de `/api/v1` (migracion `230_org_config.sql`, down en `backend/migrations/down/230_org_config_down.sql`). Ningun endpoint ni campo del SPEC cambia. Si una organizacion no configura nada, el backend **no envia** `locale` ni `tone` al runtime y todo se comporta como antes. Las rutas solo existen si el servidor monta `OrgConfig` (siempre en `cmd/server`).

### 11.1 Datos, no codigo
Todo el catalogo vive en JSON embebido (`backend/internal/catalog/data/{workflows,packs,tax}/*.json`), versionado por `schema` (`aiw.workflow_template/1`, `aiw.onboarding_pack/1`, `aiw.tax_template/1`). Cada texto visible es una **clave i18n** resuelta contra el catalogo `i18n.{es,en}` de la propia plantilla (`es` por defecto). Al cargar, el catalogo se valida (agentes inexistentes, dependencias desconocidas, ciclos, profundidad > 5, claves sin traducir en es/en, placeholders sin parametro, campos desconocidos); un archivo invalido rompe el arranque y los tests. Anadir una plantilla = anadir un archivo.

- **Plantillas de workflow** (`new_client`, `collections`, `proposal`, `month_close`, `daily_briefing`): `params[]` (`{{param}}` por sustitucion literal, sin evaluacion; valores saneados: una linea, <= 200 caracteres, sin `{{ }}`), `steps[]` con `agent_role` (rol = id del agente), `depends_on` y trabajo en paralelo implicito: pasos sin dependencia entre si corren en paralelo (p. ej. en `month_close`, `balance_sheet` e `income_statement`). `stage` es el nivel de camino mas largo (los pasos con el mismo `stage` corren en paralelo).
- **Paquetes de onboarding** (`professional_services`, `agency`, `commerce`, `general`): autonomia por agente, memoria inicial por agente, reglas de aprobacion (`approval_amount_usd`, `always_approve`), plantillas recomendadas y hora sugerida del resumen. Hoy configuran los 7 agentes existentes; crear agentes nuevos por profesion depende del catalogo de profesiones (`professions-catalog.md`). Las reglas se guardan en `org_settings.rules`; **hoy solo la autonomia por agente se aplica de forma efectiva**, la aplicacion de `rules` en el motor de politicas queda pendiente.
- **Plantillas fiscales** (`mx_invoice_example`, `es_invoice_example`): solo estructura (campos, lista de verificacion). Deben llevar `example: true` y un aviso que contenga "ejemplo, no asesoria fiscal" / "example, not tax advice" (validado al cargar). No calculan impuestos.

### 11.2 Endpoints
Todos requieren autenticacion cuando `AUTH_ENABLED=true`; `?locale=es|en` opcional en las lecturas (por defecto el idioma de la organizacion, luego `es`).

| Metodo y ruta | Permiso | Descripcion |
|---|---|---|
| `GET /workflow-templates` | `agents:read` | Galeria: `[{key, version, category, name_key, name, description_key, description, params:[{key,label_key,label,required,default}], steps:[{key,title_key,title,description_key,description,agent_id,depends_on,stage}], parallel_steps}]` |
| `GET /workflow-templates/{key}` | `agents:read` | Una plantilla; `404` si no existe |
| `POST /workflow-templates/{key}/instantiate` `{params:{...}, locale?}` | `requests:create` | `202 {request_id}`. Crea una solicitud normal **sin pasar por el planificador del runtime** (mismas dependencias, paralelismo, aprobaciones, informe y estimacion de costo). `400` por parametro obligatorio faltante o desconocido, `404` plantilla inexistente |
| `GET /onboarding/packs` | `agents:read` | Paquetes por tipo de negocio resueltos |
| `GET /onboarding` y `GET /org/settings` | `agents:read` | `{configured, locale, tone, business_type, pack_version, onboarding_completed, onboarding_completed_at, rules, agent_tones, recommended_templates, available_tones, available_locales}` |
| `POST /onboarding` `{pack_key, locale?, tone?, briefing?:{enabled,hour,minute,timezone,weekdays}, force?}` | `org:manage` | Aplica el paquete (autonomia, memoria, reglas, resumen diario). `409` si ya se completo salvo `force:true`; `404` paquete; `400` tono/idioma/hora/zona invalidos. Respuesta `{settings, agents_configured, memory_seeded, schedule}`. Auditado (`onboarding.completed`) |
| `PUT /org/settings` `{locale?, tone?}` | `org:manage` | Idioma (`es`\|`en`) y tono de la organizacion |
| `PUT /agents/{id}/tone` `{tone}` | `agents:write` | Tono por agente; `""` quita el override. Devuelve los ajustes |
| `GET/POST /schedules`, `PUT/DELETE /schedules/{id}` | lectura `agents:read`, escritura `org:manage` | Tareas programadas simples: `{id, template_key, params, hour, minute, timezone (IANA), weekdays[0=domingo..6], enabled, next_run_at, last_run_at}`. `POST {hour, minute, timezone, weekdays?, enabled?}` crea el resumen diario (`template_key` por defecto `daily_briefing`; solo plantillas sin parametros obligatorios). Maximo 20 por organizacion |
| `GET /tax-templates?country=MX` | `agents:read` | Estructuras fiscales de ejemplo (`example:true`, `disclaimer`) |

Errores: los mismos codigos HTTP del resto de la API (`400` invalido, `404`, `409`).

### 11.3 Tono regional y `locale` hacia el runtime
`tone` ∈ `neutral|mx|co|ar|cl|es`. Prioridad: tono del agente > tono de la organizacion > ninguno. Go agrega a `/v1/plan`, `/v1/run-task`, `/v1/consult` y `/v1/synthesize` dos campos **opcionales** (`omitempty`): `locale` (`es|en`) y `tone`. Solo se envian si la organizacion guardo ajustes y el tono no es `neutral`; un runtime antiguo los ignora (`extra="ignore"`) y un runtime nuevo sin `tone` usa `neutral`. En el runtime el tono solo agrega una instruccion fija de registro y vocabulario al idioma `es`; no cambia reglas, esquema, enums ni nombres de herramientas.

### 11.4 Programaciones (resumen diario)
Un planificador en proceso revisa cada 30 s las organizaciones conocidas (la org por defecto y las de `memberships`) y ejecuta las programaciones vencidas como una solicitud normal con la plantilla `daily_briefing` (agente `assistant`, mismo presupuesto, aprobaciones y auditoria; actor `scheduler`). Es seguro con varias instancias: la ocurrencia se reclama con un compare-and-set de `next_run_at`, de modo que corre como maximo una vez. Una ocurrencia vencida hace mas de 6 horas (servidor caido) se salta y se avanza a la siguiente (`schedule.skipped_stale`). Sin mecanismo de reintento: un fallo queda en auditoria (`schedule.failed`).

### 11.5 Datos y RLS
Tablas `org_settings` (PK `org_id`), `agent_settings` (PK `org_id, agent_id`) y `schedules` (PK `id`, indice por `next_run_at` para las activas), todas con `org_id`, `ENABLE`/`FORCE ROW LEVEL SECURITY` y la politica `tenant_isolation` de `202_rls_policies.sql`, y `GRANT` a `app_user`. Sin fila en `org_settings` = "nada configurado". `POST /demo/reset` no borra esta configuracion.


## 12. Control de costos: estimacion previa, topes duros y desglose (mejoras #1, #2, #3)

Todo es **aditivo y retrocompatible**: sin topes configurados y con el umbral por defecto, el flujo existente no cambia (ningun cliente ve estados ni eventos nuevos en el escenario de demo). Valores monetarios en USD (`number`).

### 12.1 Estimacion previa (#1)
Tras crear el plan y las tareas, el backend pide al runtime un **rango** (`min_usd`-`max_usd`, nunca una cifra unica) por tarea y para el informe final, y lo publica. Si el maximo estimado supera el umbral de confirmacion o el tope de la solicitud, la solicitud pasa a `awaiting_confirmation` y **no ejecuta nada** hasta que el usuario responda.

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /requests/{id}/estimate` | `CostEstimate` (guardado o recalculado desde las tareas persistidas). `404` si aun no hay plan | `requests:read` |
| `POST /requests/{id}/confirm` `{decision:"proceed"|"cancel", budget_cap_usd?}` | Responde la confirmacion. `proceed` con `budget_cap_usd > 0` fija el tope duro de la solicitud. `cancel` bloquea las tareas y marca la solicitud `failed` con explicacion. `409 conflict` si la solicitud no espera confirmacion; `400` si `decision` o el tope son invalidos | `requests:create` |
| `POST /requests` | Extension opcional del body: `budget_cap_usd` (tope duro de esa solicitud; `0`/ausente = valor por defecto de `REQUEST_BUDGET_CAP_USD`) | `requests:create` |
| `GET /requests/{id}` | Extension: `+budget_cap_usd`, `+estimate?` | `requests:read` |

`CostEstimate`:
```json
{"request_id":"...","currency":"USD","mode":"simulation|live","model":"...","basis":"simulation|token_heuristic|fallback",
 "tasks":[{"task_id":"...","title":"...","agent_id":"sales","min_usd":0.012,"max_usd":0.041}],
 "synthesis":{"min_usd":0.01,"max_usd":0.03},"total":{"min_usd":0.1,"max_usd":0.31},
 "threshold_usd":1.0,"budget_cap_usd":0,"requires_confirmation":false,"confirm_reason":"threshold|cap"}
```
- `basis=simulation`: el costo real cae **siempre** dentro del rango (el motor simulado usa esos mismos rangos; hay test).
- `basis=token_heuristic` (live): entrada aproximada por longitud de texto y dependencias; salida acotada por `max_tokens`; el maximo asume un reintento por JSON invalido y hasta 3 consultas. **Es una estimacion, puede variar.**
- `basis=fallback`: el runtime no tiene `/v1/estimate` (o fallo): constantes gruesas del backend. Una estimacion `fallback` **nunca** exige confirmacion.
- Confirmacion: `confirm_reason=cap` si `total.max_usd` > tope de la solicitud; `threshold` si `total.max_usd` > `COST_CONFIRM_THRESHOLD_USD`. Sin respuesta en `APPROVAL_TIMEOUT` la solicitud falla de forma visible.

### 12.2 Topes duros con pausa explicada (#2)
Antes de **cada** llamada al runtime el backend **reserva** `estimacion maxima` contra los tres alcances (solicitud, agente, organizacion) y la **concilia** despues con el costo real: se registra el **mayor** entre `usage.cost_usd` del runtime y el recalculo del backend con su propia tabla de precios (`07-seguridad-costos.md` 5.2). La reserva cuenta las llamadas en vuelo, asi que tareas paralelas no pueden rebasar el tope.

| Alcance | Tope | Al llegar al tope |
|---|---|---|
| `request` | `budget_cap_usd` de la solicitud | Solicitud `paused` (**pausa, no falla**); `budget.exceeded` con `resumable:true` |
| `agent` | Tope mensual por agente (UTC, desde el dia 1) | El agente pasa a `blocked`; sus tareas esperan, los demas agentes siguen; `resumable:true` |
| `org` | `BUDGET_USD` | La tarea falla con mensaje y `budget.exceeded` con `resumable:false` (no se sube desde aqui) |

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /budget` | `{org:{budget_usd,used_usd,reserved_usd}, defaults:{request_cap_usd,agent_cap_usd,confirm_threshold_usd,period_start}, agents:[{agent_id,cap_usd,spent_usd,reserved_usd,paused}], pauses:[{scope,scope_id,request_id,since,cap_usd,spent_usd,needed_usd,waiters}]}` | `metrics:read` |
| `PUT /requests/{id}/budget` `{budget_cap_usd}` | **Subir tope y continuar**: cambia el tope (`0` lo quita) y reanuda las llamadas pausadas que ahora caben. Auditado (`budget.cap_changed`). `400` valor invalido, `404` solicitud desconocida | `approvals:decide` |
| `PUT /agents/{id}/budget` `{monthly_budget_usd}` | Igual para el tope mensual de un agente (`0` quita el tope explicito; aplica `AGENT_BUDGET_USD` si existe) | `approvals:decide` |

Si el nuevo tope aun no alcanza para la siguiente llamada, la pausa continua y se publica otro `budget.exceeded` con los numeros actualizados. Una pausa que nadie resuelve en `BUDGET_PAUSE_TIMEOUT` falla la tarea con un evento `error` visible. **Nunca hay un fallo silencioso**: siempre hay `budget.exceeded`, entrada de actividad y mensaje del sistema al usuario.

### 12.3 Desglose de gasto (#3)
Cada llamada conciliada escribe una fila en el ledger (`usage_entries`: solicitud, tarea, agente cobrado, operacion, modelo, tokens, costo, herramientas pedidas).

| Ruta | Descripcion | Permiso |
|---|---|---|
| `GET /costs/breakdown?request_id=` | Desglose de toda la org (o de una solicitud) | `metrics:read` |
| `GET /requests/{id}/cost` | Igual, limitado a la solicitud | `requests:read` |

Respuesta: `{total_usd, calls, untracked_usd, llm_only_usd, by_agent:[{agent_id,cost_usd,calls,input_tokens,output_tokens}], by_task:[{task_id,request_id,title,agent_id,cost_usd,calls}], by_tool:[{tool,calls,cost_usd}], by_operation:[{kind:"run_task|consult|synthesize",...}], by_model:[...]}`. `by_tool` reparte el costo de una llamada en partes iguales entre las herramientas que pidio (las herramientas no tienen costo propio en esta fase); `llm_only_usd` es el costo de llamadas sin herramientas; `untracked_usd` es gasto previo al ledger sin desglose.

### 12.4 Eventos WebSocket nuevos (aditivos; el envelope no cambia)
| Tipo | Payload |
|---|---|
| `cost.estimated` | `{request_id, estimate: CostEstimate}` (siempre tras `plan.created`) |
| `request.status_changed` | `{request_id, status}`: solo al entrar o salir de `awaiting_confirmation` / `paused` |
| `budget.warning` | `{scope, scope_id, request_id, agent_id, spent_usd, cap_usd, pct}` al cruzar el 80 % (una vez por alcance y tope) |
| `budget.exceeded` | `{scope, scope_id, request_id, agent_id, task_id, cap_usd, spent_usd, reserved_usd, needed_usd, resumable, message}` |
| `budget.resumed` | `{scope, scope_id, request_id, agent_id}` cuando termina la pausa |

`Request.status` gana dos valores (aditivos): `awaiting_confirmation` y `paused`. Los clientes que no los conozcan deben tratarlos como "en curso".

### 12.5 Contrato Go -> agent-runtime
`POST /v1/estimate` `{request_text, tasks:[{id,key?,title,description,agent_id,depends_on}], locale?}` -> `{mode, model, basis, currency, rates:{input_per_m,output_per_m}, tasks:[{id,title,agent_id,min_usd,max_usd,input_tokens_min,input_tokens_max,output_tokens_min,output_tokens_max}], synthesis:{min_usd,max_usd}, total:{min_usd,max_usd}}`. Usa las mismas tarifas que el costo real (`MODEL_PRICES`, `PRICE_IN_PER_M`/`PRICE_OUT_PER_M`) y **no llama al LLM**. Es opcional para el backend (capacidad `Estimator`).

### 12.6 Configuracion (variables de entorno del backend)
| Variable | Default | Descripcion |
|---|---|---|
| `COST_CONFIRM_THRESHOLD_USD` | `1.0` | Pide confirmacion si el maximo estimado la supera (`0` desactiva) |
| `REQUEST_BUDGET_CAP_USD` | `0` | Tope duro por defecto de cada solicitud (`0` = sin tope) |
| `AGENT_BUDGET_USD` | `0` | Tope mensual por defecto de cada agente (`0` = sin tope) |
| `BUDGET_PAUSE_TIMEOUT` | `30m` | Cuanto espera una pausa por tope antes de fallar visiblemente |

## 13. Conexiones, bóveda y controles de emergencia (backend implementado)

Aditivo y retrocompatible: sin `Deps.Conns/Controls/Gateway` (o sin conexiones) la API se comporta exactamente igual que antes y las herramientas siguen simuladas. Diseño completo en `integrations-credentials.md` (sec. 18 = estado de implementación). **Ningún endpoint, evento WS, log ni prompt devuelve un secreto**: `secret` y `oauth_client_secret` son de solo escritura; solo se devuelve `credential:{kind, hint, version, expires_at, rotated_at, created_at}` (`hint` = últimos 4 caracteres solo para claves >= 20 caracteres, nunca para tokens OAuth).

### 13.1 Convenciones

- Errores de estas rutas: `{"error": "<texto>", "code": "<código estable>"}` (no `problem+json`: el resto de la API tampoco lo usa todavía). Códigos: `not_found` 404; `invalid` 400, o un código más específico (`read_write_must_be_separate`, `agents_cannot_approve`, `secret_detected`, `confirmation_required`, `reason_required`); `forbidden` 403; `conflict` 409; `second_approver_required` 409; `version_mismatch` 409; al aprobar un envío que ya no se puede ejecutar, 409 con el motivo (`approval_mismatch`, `kill_switch_active`, ...); `precondition_failed` 412 (`If-Match` en `PATCH /connections/{id}`); `kek_missing` 503 (no hay `CONNECTIONS_KEK`: solo `mode:"simulated"`); `oauth_not_configured` 503; `internal` 500.
- Con `AUTH_ENABLED=false` el actor implícito es `owner` (puede todo, incluida la liberación). Los permisos son los de `integrations-credentials.md` sec. 10 (`connections:*`, `controls:*`); `controls:release` es **solo owner**.
- `ETag` en `GET /connections/{id}`; `If-Match` opcional en `PATCH`.
- Conexiones de departamento (D3, migración 820): `office_id` en `POST /connections` y `PATCH /connections/{id}` (`""` o `"general"` = toda la empresa; un id que no es oficina da `400 unknown_office`). Solo los agentes de esa oficina pueden recibir un grant (`400 agent_other_office`); el gateway trata un grant viejo de un agente de otra oficina (o cuya oficina no se puede saber) como si no hubiera grant. Si la oficina es privada, quien no es miembro (admin incluido) no la ve en `GET /connections` ni en `GET /agents/{id}/connections` ni en `GET /connection-holds`, y en las rutas `/connections/{id}/*` recibe `404`. La gestiona un admin o el responsable de la oficina (este sin permisos de admin: crear con `office_id` de su oficina, editar, probar, conceder lectura, suspender, revocar, uso y límites; conceder escritura sigue pidiendo `connections:grant:write`; pasarla a toda la empresa, `connections:manage`). Cada conexión trae `can_manage`.
- El callback OAuth es público y se verifica con `state` de un solo uso (TTL 10 min, PKCE S256); responde siempre `302` a la UI (`UI_BASE_URL/connections/{id}?connected=1` o `?error=<código>`; códigos: `consent_denied`, `scope_overreach`, `account_mismatch`, `no_refresh_token`, `invalid_state`...). Nunca reenvía texto del proveedor.

### 13.2 Catálogo y conexiones

| Ruta | Descripción | Permiso |
|---|---|---|
| `GET /connection-providers` | `[{id, label_key, phase, available, auth:["oauth2_byo_app" o "api_key"], capabilities:[{id, profile:"read" o "write", risk, side_effects, reversibility?, default, always_approval, hold_seconds_default?, label_key, tools[]}], resource_filters:[{key,type}], never_offered[], default_limits, live_available, split_read_write}]`. `live_available=false` si falta `CONNECTIONS_KEK`: la UI ofrece solo simulado | `connections:read` |
| `GET /connections?provider=&status=` | Lista (metadatos) | `connections:read` |
| `POST /connections` `{provider, kind:"oauth2" o "api_key", label, capabilities[], resource_scope?, mode?:"live" o "simulated", expires_at?, secret? (api_key, solo escritura), oauth_client_id?, oauth_client_secret? (trae tu app, solo escritura; ambos o ninguno)}` | `201` + conexión. Gmail: **lectura y escritura en conexiones distintas** (`mail.read` solo; `mail.draft` y `mail.send` juntas); mezclar da `400 read_write_must_be_separate`. `simulated` no guarda secretos y queda `active`. `live` sin KEK da `503 kek_missing`. `custom_api` acepta `source: {base_url, auth:{style: bearer\|header\|query, name?}, description?, endpoints?:[{name, path, description?, params?}]}`: una fuente de solo lectura que los agentes consultan con `api.get` (`integrations-credentials.md` 18.8). `database` acepta `database: {engine:"postgres", host, port?:5432, database?:"postgres", user, sslmode?:"require" o "disable" o "verify-ca" o "verify-full", description?, schemas?[]}` y la contraseña en `secret`, **o** `connection_string` (`postgresql://…`, solo escritura: el servidor la separa, guarda la contraseña en el vault y descarta la cadena; `database` añade `description` y `schemas`); `engine:"mysql"` da `400 engine_not_supported` (sección 44) | `connections:manage` |
| `GET /connections/{id}` | Detalle + `credential` + `grants_count` | `connections:read` |
| `PATCH /connections/{id}` `{label?, limits?, resource_scope?, read_only?, source?, database?}` | `If-Match` opcional. `source` reemplaza la configuración entera de una fuente `custom_api`; `database` la de una base (la contraseña se rota con `PUT .../credential`) | `connections:manage` |
| `POST /connections/{id}/oauth/start` | `{auth_url, expires_at}` | `connections:manage` |
| `GET /connections/oauth/callback?code&state` | Público; `302` a la UI | verificado por `state` |
| `POST /connections/{id}/scopes` `{add:[cap]}` | Consentimiento incremental (devuelve `auth_url` si es live). Añadir capacidades de escritura exige `connections:grant:write`; una conexión de lectura no puede ganar escritura | `connections:manage` |
| `PUT /connections/{id}/credential` `{secret}` | Rota una API key (`?destroy_previous=true`); las conexiones OAuth se reautorizan | `connections:manage` |
| `POST /connections/{id}/test` | `{status, ok, code, latency_ms, account_label, granted_capabilities}` | `connections:manage` |
| `POST /connections/{id}/suspend`, `/resume`, `/revoke {confirm_name}` | Reanudar tras un kill switch exige `controls:release`. Revocar: suspende, cancela envíos en espera, revoca en el proveedor (si falla: `pending_provider_revocation:true` y se reintenta), destruye el secreto, revoca grants; es idempotente y el historial de uso se conserva | `connections:revoke` |
| `GET /connections/{id}/limits`, `PUT .../limits` | `{per_minute, per_hour, per_day, write_per_day, max_items_per_call, max_bytes_per_day, monthly_budget_usd, on_exceed:"deny"}` | read / manage |
| `GET /connections/{id}/usage?agent_id=&result=&from=&to=&cursor=&limit=` | `{items:[Usage], next_cursor}`; `Usage` = `{id, connection_id, grant_id, agent_id, task_id, approval_id, on_behalf_of, tool, action, capability, decision:"allowed" o "needs_approval" o "denied", deny_reason, status:"succeeded" o "failed" o "skipped" o "held" o "scheduled" o "sent", resource_ref, items_count, bytes_in, bytes_out, latency_ms, provider_status, error_code, cost_usd, tainted, created_at}`. **Solo metadatos, nunca contenido** | `connections:usage:read` |
| `GET /connections/{id}/usage/summary?period=day, week o month` | `{reads, writes, denied, needs_approval, cost_usd, period}` | `connections:usage:read` |

`Connection` = `{id, provider, kind, label, account_label, mode, status, status_reason, profile:"read" o "write", requested_capabilities, granted_capabilities, provider_scopes, resource_scope:{labels?, exclude_labels?, max_age_days?}, limits, read_only, last_tested_at, last_test_status, last_used_at, last_error_code, expires_at, created_by, created_at, updated_at, revoked_at, pending_provider_revocation, oauth_client_id?, credential, grants_count}`. Estados: `pending`, `active`, `needs_reauth`, `error`, `suspended`, `revoked`, `expired`. `status_reason`, `deny_reason` y `error_code` son **códigos estables** (`kill_switch`, `user_revoked`, `reauth_required`, `scope_not_granted`, `connection_unavailable`, `read_only_mode`, `kill_switch_active`, `agent_paused`, `tool_disabled`, `rate_limit`, `budget_exceeded`, `risk_exceeds_grant`, `resource_out_of_scope`, `secret_detected`, `approval_mismatch`, `controls_unavailable`, `provider_error`): la UI los traduce y nunca muestra texto del proveedor.

### 13.3 Grants (qué agente puede qué)

| Ruta | Descripción | Permiso |
|---|---|---|
| `GET /connections/{id}/grants`, `GET /agents/{id}/connections` | Grants vivos / vista inversa `[{connection, grant}]` | `connections:read` |
| `PUT /connections/{id}/grants/{agent_id}` `{capabilities[], resource_scope?, constraints?:{allowed_recipient_domains?}, max_risk?, autonomy_override?, limits?, redaction_profile?:"strict", "standard" o "none_admin_only", valid_until?, alias?, is_default?, confirm_name?}` | Conectar no es conceder (D1). Reglas: capacidades dentro de las concedidas por el proveedor; un grant solo estrecha el alcance y los límites de la conexión; perfil por defecto **`strict`**; `none_admin_only` solo owner; las capacidades `approve*`, `connections*`, `controls*` y `admin*` se rechazan (`400 agents_cannot_approve`). Con escritura: exige `connections:grant:write` y `confirm_name` igual al nombre de la conexión (`400 confirmation_required`); si la org tiene **más de un admin** (owner + admin) responde `202` y el grant queda `status:"pending_second_approval"` (no se puede usar) hasta que **otro** humano lo apruebe | `connections:grant` |
| `POST /connections/{id}/grants/{agent_id}/approve` o `POST /connections/{id}/grants/{agent_id}` `{approve:true}` | Segunda aprobación; `409 second_approver_required` si es el mismo humano; `409 conflict` si nada está pendiente | `connections:grant` y `connections:grant:write` |
| `DELETE /connections/{id}/grants/{agent_id}` | `204` | `connections:revoke` |

`Grant` = `{id, connection_id, agent_id, capabilities, resource_scope, constraints, max_risk, autonomy_override, limits, redaction_profile, is_default, alias, status:"active", "pending_second_approval", "suspended", "revoked" o "expired", valid_from, valid_until, granted_by, requested_by, approved_by, created_at, revoked_at}` (`requested_by` = quien lo pidió; `approved_by` = el segundo humano).

### 13.4 Controles (kill switch, solo lectura, pausa, por herramienta)

| Ruta | Descripción | Permiso |
|---|---|---|
| `GET /org/controls` | `{mode:"normal" o "read_only", kill_switch_level:"none", "freeze" o "lockdown", reason, set_by, set_at, settings:{plan_review:"always", "touches_writes" o "never"}, disabled_tools:[], agents:[AgentControl], admin_count, viewer:{id, role, can_release, can_pause}}`. El nivel incluye la variable `KILL_SWITCH` del entorno | `connections:read` |
| `PUT /org/controls` `{mode?, reason?, settings?:{plan_review}}` | Activar solo lectura = `controls:pause` (admin); **desactivarlo = owner**. `plan_review:"never"` = owner. Por defecto `touches_writes` (decisión 7) | `controls:pause` |
| `POST /org/controls/kill-switch` `{level:"freeze" o "lockdown", reason}` | Activa. `freeze`: nada corre, el Gateway deniega **todo** uso de conexiones (lecturas incluidas) y los envíos en espera **vuelven a la cola de aprobación**. `lockdown`: además suspende todas las conexiones | `controls:killswitch` (admin) |
| `POST /org/controls/release` `{reason (obligatorio), resume_connections:"all" o "none"}` | Levanta. **Solo owner**. Los envíos devueltos a la cola NO se ejecutan solos: hay que aprobarlos de nuevo | `controls:release` (owner) |
| `POST /org/controls/tools` `{tool, disabled, reason?}` o `PUT /org/controls/tools/{tool}` `{disabled, reason?}` | Kill switch **por herramienta** (`"email"` o `"email.send"`); deny `tool_disabled` también para las herramientas simuladas. Apagar = admin; **reactivar = owner** con motivo | `controls:killswitch` |
| `GET /agent-controls` | `{items:[{agent_id, control:"active" o "paused", drain?:"graceful" o "immediate", reason, paused_by, paused_at, read_only}]}` (solo agentes con estado no por defecto) | `connections:read` |
| `POST /agents/{id}/control` `{action:"pause", "resume", "read_only" o "read_write", drain?, reason?}` | `pause graceful`: no empiezan tareas nuevas y la llamada en curso termina; `immediate`: tampoco herramientas. Un agente pausado no avanza (la tarea queda visible con el agente en estado `blocked` y actividad "En pausa (agent_paused)") y reanuda sola. `read_write` (quitar solo lectura de un agente) = owner | `controls:pause` |
| `GET /spend-limits/status` | Solo lectura: `{items:[{id, scope_type, scope_id, period, limit_usd, used_usd, on_hit}]}` derivado de los topes de `GET /budget`. La edición sigue en `PUT /agents/{id}/budget` y `PUT /requests/{id}/budget` (sec. 12). Los topes unificados por conexión/herramienta/dinero movido (C4) no están implementados | `metrics:read` |

Efectos: `read_only` (org, agente, conexión o la solicitud marcada "sin acciones externas") deniega con `read_only_mode` toda acción con efectos (conexiones, y herramientas simuladas cuya acción sea de escritura o desconocida); las lecturas siguen. Los controles **fallan cerrado**: si el almacén de controles no responde, el Gateway deniega (`controls_unavailable`) y las tareas esperan.

### 13.5 Bandeja de salida (outbox), envío diferido y revisión de plan

El envío de correo **siempre** pide aprobación (`always_approval`, invariante: ni la autonomía `autonomous` lo evita) y, una vez aprobado, espera una **ventana de cancelación obligatoria de 60 s** (`EMAIL_HOLD_SECONDS` solo puede subirla, máximo 300). El mensaje sale únicamente cuando vence la ventana y todo se revalida (kill switch, conexión, grant, solo lectura, pausa).

| Ruta | Descripción | Permiso |
|---|---|---|
| `GET /outbox?status=` | `{items:[EmailDraft]}`. `EmailDraft` = `{id, approval_id, agent_id, connection_id, account_label, tool, action, to[], cc[], subject, body, status:"pending_approval", "held", "sent", "cancelled", "rejected" o "blocked", block_reason, origin_external, new_recipient, tainted, reversibility:"none", hold_seconds, hold_until, flags[], version, args_hash, created_at, updated_at}`. El **mismo `id`** vive todo el ciclo (pendiente, en espera, enviado). `body` solo mientras es pendiente o está en espera | `approvals:read` |
| `PATCH /outbox/{id}` `{to?, cc?, subject?, body?}` | Edita un pendiente: `version` y `args_hash` cambian (invalida cualquier aprobación del contenido anterior). `400 secret_detected` si el texto parece una credencial | `approvals:decide` |
| `POST /outbox/{id}/approve` `{version}` | `409 version_mismatch` si cambió. Programa el envío (`status:"held"`, `hold_until` = ahora + 60 s) y resuelve la aprobación que esperaba la tarea. Se ejecuta el contenido **editado** | `approvals:decide` |
| `POST /outbox/{id}/reject` | Rechaza (resuelve la aprobación) | `approvals:decide` |
| `POST /tool-calls/{id}/cancel-hold` | Cancela un envío en espera, con el `id` del item; devuelve el `EmailDraft` | `requests:create` |
| `GET /connection-holds?status=` | Holds crudos (sin contenido) | `connections:read` |

Una aprobación normal (`POST /approvals/{id}/decision`) de una acción de conexión lleva `context` (solo mientras el proceso que la creó siga vivo): `{account, recipients[], reversibility, tainted, external_origin, hold_seconds, flags[], args_hash, outbox_id}`, también en el evento `approval.requested` y en `GET /approvals` (campo opcional nuevo `Approval.context`). Si el item se editó, aprobar por la ruta normal da `approval_mismatch` (no se envía el contenido viejo).

**Revisión de plan (decisión 7)**: si el plan alcanza conexiones con escritura (o `plan_review:"always"`), la solicitud queda en `planning` y **ninguna tarea corre** hasta aprobar.

| Ruta | Descripción | Permiso |
|---|---|---|
| `GET /plan-reviews`, `GET /requests/{id}/plan` | `{id, request_id, request_text, status:"plan_ready", "approved" o "rejected", tasks:[{id,title,agent_id,depends_on}], reachable_connections:[{connection_id,label,agent_id,capabilities,writes}], approvals_expected:{min, reason_keys}, est_cost_usd:{p50,p90}, est_duration_s:{p50}, review_required, touches_writes, no_external_actions, removed_task_ids, note}`. `reachable_connections` es una **cota superior** (lo que podría tocar según los grants), determinista (no la inventa el LLM) | `requests:read` |
| `PATCH /requests/{id}/plan` `{remove_task_ids?, note?, no_external_actions?}` | Quita tareas (sus dependientes se omiten) o marca "sin acciones externas" (equivale a solo lectura para esa solicitud) | `requests:create` |
| `POST /requests/{id}/plan/approve`, `/reject` | Lanza / cancela. La revisión vive en memoria del proceso (si el backend reinicia, la solicitud en curso se pierde igual que sus aprobaciones) | `requests:create` |

### 13.6 Eventos WebSocket nuevos (aditivos; mismo envelope)

Ningún payload contiene secretos ni contenido de mensajes (salvo `tool_call` en `tool_call.hold_changed`, que es el `EmailDraft` que el aprobador ya ve).

| Evento | Payload |
|---|---|
| `connection.created` / `connection.updated` | `{connection:{id, provider, label, status, granted_capabilities}}` |
| `connection.status_changed` | `{connection_id, from?, to, reason}` |
| `connection.tested` | `{connection_id, status, latency_ms}` |
| `connection.rotated` | `{connection_id, version}` |
| `connection.revoked` | `{connection_id, pending_provider_revocation}` |
| `connection.grant_changed` | `{connection_id, agent_id, before[], after[], by, status?}` |
| `connection.usage` | `{connection_id, agent_id, tool, action, decision, status}` (las lecturas permitidas se coalescen a 250 ms) |
| `connection.rate_limited` | `{connection_id, agent_id, limit}` |
| `control.changed` | `{scope:"org", mode, kill_switch_level, reason, by, controls:{mode, kill_switch_level, reason, set_by, set_at, settings, disabled_tools}, tool?, disabled?, released_level?}` |
| `agent.control_changed` | `{agent_id, control, read_only?, by, reason?}` |
| `tool_call.hold_changed` | `{hold_id, status, reason?, hold_until?, tool_call: EmailDraft}` |
| `plan.review_requested`, `plan.approved`, `plan.rejected` | `{request_id, preflight}` |
| `security.alert` | `{kind:"prompt_injection_suspected" o "secret_detected", agent_id, tool, ...}`; para `prompt_injection_suspected` (B10, aditivo): `{agent_id, task_id, request_id, tool, action, source:"connection"\|"native"\|"web", connection_id?, treated_as_data:true}`, nunca el texto del tercero (sec. 27) |

### 13.7 Contrato Go -> runtime (extensión aditiva)

`POST /v1/run-task` ya admitía `external_content[]`; ahora también acepta `untrusted:[{id, source:"tool:<name>", trust, text}]`, `tools_available:[{name, actions}]` y `tainted:bool` (todos opcionales). El runtime **no recibe** `connection_id`, cuentas, URLs de API ni tokens (hay un test de contrato). Todo `untrusted` y `external_content` va en bloques `DATOS NO CONFIABLES` con secretos redactados (segunda barrera) y la respuesta se escanea antes de salir. Las lecturas por conexión se ejecutan **entre turnos** (hasta 2 rondas): Go ejecuta la herramienta con la credencial y reenvía el resultado sanitizado y delimitado (`<untrusted_data id source from trust="external_untrusted">`) como `external_content`.

### 13.8 Variables de entorno

`CONNECTIONS_KEK`, `CONNECTIONS_KEK_PREVIOUS`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `OAUTH_REDIRECT_URL`, `UI_BASE_URL`, `EMAIL_HOLD_SECONDS`, `KILL_SWITCH`, `APP_ENV` (tabla en `backend/README.md`).

## 14. Auditoría encadenada, aprobaciones con gobierno y reglas de aprobación (backend implementado)

Aditivo y retrocompatible. Cierra los hallazgos "Políticas sin conectar" y "Auditoría incompleta" de `enterprise-and-ecosystem-roadmap.md` (jugada 1). Las decisiones de diseño y su razón están en `06-permisos-autonomia.md` sec. 8; el modelo de amenazas, en `07-seguridad-costos.md` sec. 6.

### 14.1 Convenciones

- Errores: `{"error": "<texto>"}` (igual que el resto de la API). `403` = autenticado pero sin permiso para **esa** decisión (rol insuficiente, aprobar la propia solicitud, agente); `409` = ya resuelta o ya aprobaste; `400` = filtro o regla inválidos.
- Sin `AUTH_ENABLED` el actor implícito es `user` con rol `owner` (demo). La API de auditoría solo **lee**: no existe endpoint que escriba, cambie o borre una entrada.
- Permisos: `audit:read` (admin, owner) para `/audit*`; `approvals:read` para leer reglas; `policy:manage` (**solo owner**) para cambiarlas. Ningún rol de agente tiene `approvals:decide`, `audit:read` ni `policy:manage`.

### 14.2 `GET /audit`

Filtros (todos opcionales, combinables): `from` (inclusive) y `to` (exclusivo) en RFC 3339 o `YYYY-MM-DD` (UTC); `actor` (exacto: id de usuario, id de agente o `system`); `type` (acción: exacta, o prefijo con `*`: `approval.*`, `policy.decision`; alias `action`); `entity` (`task`, `approval`, `request`, `connection`, `org`...); `request_id`. Paginación por cursor: `limit` (1-1000, def. 100), `cursor` (opaco), `order=asc|desc` (def. `desc` en la API; el export es siempre `asc`).

```json
{
  "items": [{
    "seq": 41, "id": "uuid", "ts": "2026-10-06T14:03:22.123456Z", "org_id": "uuid",
    "actor": "sales", "action": "policy.decision", "entity": "task", "entity_id": "uuid", "request_id": "uuid",
    "details": {"tool":"email","action":"send_proposal","effect":"require_approval","rule_id":"dual_approval.action:send_proposal",
                "required_approvals":2,"required_role":"admin","args_hash":"3f…","on_behalf_of":"user-id"},
    "prev_hash": "ab…", "hash": "cd…"
  }],
  "next_cursor": "…"
}
```

`next_cursor` solo aparece si hay más. `seq` es 0 en filas anteriores a la cadena (migración 250): se listan, pero no entran en la verificación.

### 14.3 `GET /audit/export?format=jsonl|csv` (+ los mismos filtros)

Descarga **síncrona en streaming** (no 202): `application/x-ndjson` (`.jsonl`, una entrada por línea, el objeto de 14.2) o `text/csv` (columnas `seq,id,ts,org_id,actor,action,entity,entity_id,request_id,details,prev_hash,hash`; `details` es JSON; las celdas que empiezan por `= + - @` llevan un `'` delante contra inyección de fórmulas). Orden: más antigua primero (el orden de la cadena). Es una **instantánea**: solo entradas hasta el `seq` vigente al empezar; la entrada `audit.exported` que registra la descarga no entra en ella. Tope de 500 000 entradas por descarga (si hay más, acota por fechas). Cada export se audita (formato y filtros, nunca el contenido). `Content-Disposition: attachment`, `Cache-Control: no-store`.

Un export **sin filtrar** se verifica sin base de datos: `server ctl audit-verify -file export.jsonl -strict`; uno filtrado se verifica sin `-strict` (hay huecos por construcción, pero cada hash y cada par adyacente se comprueban). Para un SIEM: ingerir JSONL tal cual; `hash`/`prev_hash` permiten al SIEM detectar huecos por su cuenta.

### 14.4 Cadena de hash y `GET /audit/verify`

Cada entrada de una organización incluye el hash de la anterior: `hash = sha256(JSON compacto {v:1, org_id, seq, prev_hash, ts, actor, action, entity, entity_id, request_id, details})` con los campos en ese orden, claves de mapas ordenadas, `ts` en UTC con microsegundos (`2006-01-02T15:04:05.000000Z`), `details` normalizado (viaje JSON de ida y vuelta) y `prev_hash=""` en `seq=1`. Los `ts` crecen estrictamente a lo largo de la cadena (orden por tiempo = orden por `seq`). Cada organización tiene su cadena.

`GET /audit/verify[?anchor_seq=N&anchor_hash=H]` recorre toda la cadena y responde **200** con el informe (200 aunque la cadena no verifique: la verificación se ejecutó; el que falla es el registro):

```json
{"ok": false, "checked": 3, "first_seq": 1, "last_seq": 3, "head_seq": 3, "head_hash": "…",
 "broken_at_seq": 4, "reason": "hash_mismatch", "detail": "entry content was modified", "anchor_checked": false}
```

`reason`: `hash_mismatch` (entrada modificada), `prev_hash_mismatch` (no enlaza con la anterior: p. ej. se rehízo el hash de una entrada), `gap` (se borró, insertó o reordenó), `head_mismatch` (la cola se truncó: la cadena termina antes de la cabeza registrada), `anchor_mismatch` (el hash difiere del ancla externa o el ancla queda más allá del final), `org_mismatch`. Cada verificación se audita (`audit.verified` / `audit.integrity_failed`).

**Límite honesto:** quien controle por completo la base puede reescribir **toda** la cadena de forma coherente (incluida la cabeza). Se detecta con un **ancla externa**: guardar fuera de la base (WORM/S3 Object Lock, ticket, SIEM) el último `seq`+`hash` de cada export o verificación, y pasarlo como `anchor_seq`/`anchor_hash` (o `-anchor-seq/-anchor-hash` en el comando). El job diario que publica el ancla **no está implementado** (ver 06 sec. 8.7).

Comando (sin API, útil si la UI no responde): `server ctl audit-verify [-org ID | -all] [-anchor-seq N -anchor-hash H]` (usa `DATABASE_URL`; sale con error si no verifica) y `server ctl audit-verify -file export.jsonl [-strict]` (sin base de datos).

### 14.5 Qué se registra (solo metadatos)

Toda entrada pasa por un **depurador central** (`audit.Scrub`, en `Recorder.Audit`): se sustituyen por `[redacted]` las claves de contenido (`args`, `body`, `text`, `subject`, `output`, `summary`, `description`, `details`, `context`...) y de credenciales (`*secret*`, `*password*`, `*api_key*`, `token`, `*_token`, `authorization`...); los secretos dentro de textos (JWT, claves de API, tokens de Google, `password=`...) se enmascaran con `sanitize.RedactSecrets`; los textos se truncan a 300 caracteres. Contadores como `input_tokens` se conservan. En su lugar se guardan `arg_keys` (qué campos se enviaron) y `args_hash` (huella de la acción, no reversible).

| `action` | Cuándo | Metadatos clave |
|---|---|---|
| `policy.decision` | cada tool request que no es una lectura | `tool`, `action`, `risk`, `effect` (`allow`/`require_approval`/`deny`), `rule_id`, `reason`, `source` (`baseline`/`engine`), `trace` (todas las reglas que se activaron), `required_role`, `required_approvals`, `autonomy`, `args_hash`, `amount`, `on_behalf_of` |
| `tool.executed` / `tool.denied` | ejecución o rechazo (`reason`: `policy:<regla>`, `read_only_mode`, `tool_disabled`...) | `tool`, `action`, `arg_keys`, `approval_id`, `approvers` |
| `approval.requested` | se pide una aprobación | (evento WS, sin contenido) |
| `approval.partial` | llega la primera de dos aprobaciones | `received`, `required`, `required_role`, `policy_rule` |
| `approval.approved` / `approval.rejected` | decisión final (también `rejected` por tiempo, actor `system`) | `approvers[]`, `required_approvals`, `required_role`, `requested_by`, `policy_rule`, `note` |
| `approval.decision_refused` | alguien intentó decidir y no podía | `reason`: `agents_cannot_decide`, `role_too_low`, `self_approval` |
| `policy.rules_updated` | cambio de reglas (owner) | umbral, `always_approve`, y solo **conteos** de lo demás |
| `connection.*`, `control.changed`, `agent.control_changed`, `tool_call.*` | uso de conexiones y controles (Tool Gateway, kill switch, solo lectura, pausa) | ver `integrations-credentials.md` sec. 9 |
| `audit.exported`, `audit.verified`, `audit.integrity_failed` | uso de la propia auditoría | formato, filtros, resultado |

Todas llevan `request_id` cuando la acción ocurre dentro de una solicitud (las de aprobaciones lo obtienen de la tarea). Las direcciones de destinatarios pueden aparecer como metadato en eventos de conexiones (identifican a quién se escribió, no qué se escribió).

### 14.6 Aprobaciones con gobierno

`Approval` (en `GET /approvals` y en el payload de `approval.requested|resolved|progress`) gana campos aditivos:

| Campo | Significado |
|---|---|
| `required_approvals` | `1`, o `2` (doble aprobación: dos humanos distintos) |
| `required_role` | rol mínimo de **cada** aprobador (`admin`/`owner`; `""` = cualquiera con `approvals:decide`) |
| `requested_by` | el humano en cuyo nombre actúan los agentes (`""` sin autenticación) |
| `no_self_approval` | `true` con doble aprobación o `forbid_self_approval` |
| `policy_rule` | regla que exigió la aprobación (`org.amount`, `dual_approval.action:make_payment`, `baseline.risk_high`...) |
| `decisions` | `[{by, role, note, ts}]` aprobaciones recibidas hasta ahora |

`POST /approvals/{id}/decision {decision: "approve"|"reject", note}` (permiso `approvals:decide`: admin, owner) ahora responde:

| Caso | Respuesta |
|---|---|
| El actor es un agente o `system` (nunca pueden decidir) | `403` |
| `approve` con rol por debajo de `required_role` | `403` |
| `approve` del solicitante (`requested_by`) con `no_self_approval` | `403` |
| `approve` de quien ya aprobó esta solicitud | `409` |
| Primera de dos aprobaciones | `200`, `status:"pending"`, `decisions` con 1; evento `approval.progress`; la tarea sigue esperando |
| Aprobación que completa el quórum | `200`, `status:"approved"` |
| `reject` de cualquier humano autorizado (incluso tras una aprobación) | `200`, `status:"rejected"`, **definitivo** |
| Ya resuelta | `409` |

Con `AUTH_ENABLED=false` hay un solo actor anónimo: una doble aprobación no se puede completar (falla cerrado: caduca como cualquier aprobación pendiente). Las aprobaciones de acciones de conexiones (Gmail) llevan los mismos campos. Evento WS nuevo: `approval.progress` `{approval}` (primera de dos aprobaciones).

### 14.7 Reglas de aprobación como datos: `GET|PUT /policy/rules`

`GET` (permiso `approvals:read`) devuelve `{approval_amount_usd, always_approve[], governance{…}, enforced, baseline[]}`. `PUT` (permiso `policy:manage`, owner) reemplaza solo lo que se envía (`approval_amount_usd`, `always_approve`, `governance`; `governance:{}` la borra), valida y audita (`policy.rules_updated`). Las reglas viven en `org_settings.rules` junto a las que siembra el paquete de onboarding (reaplicar un paquete no borra `governance`). `enforced=false` = la organización no tiene reglas: rige solo el `baseline` (ver 06 sec. 8.1).

```json
{
  "approval_amount_usd": 3000,
  "always_approve": ["send_proposal", "send_contract"],
  "governance": {
    "deny_actions": ["crm.delete_*"],
    "new_recipient_requires_approval": true,
    "known_domains": ["acme.com"], "known_contacts": ["socio@otra.com"],
    "approval_categories": ["legal", "financial"],
    "amount_tiers": [{"amount_above": 5000, "role": "admin"}, {"amount_above": 50000, "role": "owner", "action": "make_payment"}],
    "action_roles": [{"action": "send_contract", "role": "owner"}],
    "dual_approval": {"actions": ["make_payment"], "amount_above": 20000, "high_risk": true},
    "limits": [{"id": "mail.hourly", "tool": "email", "action": "send*", "window_seconds": 3600, "max_calls": 30, "on_exceed": "deny"},
               {"id": "pay.daily", "action": "make_payment", "window_seconds": 86400, "max_amount": 50000, "on_exceed": "require_approval"}],
    "forbid_self_approval": false
  }
}
```

Semántica (detalle y decisiones en 06 sec. 8): `deny_actions` nunca se ejecutan; un destinatario no conocido (ni dominio ni dirección listados; sin destinatario reconocible en una acción de salida) exige aprobación; un monto por encima de un `amount_tier` exige aprobación **de ese rol o superior**; `action_roles` solo sube el rol; `dual_approval` exige dos humanos distintos si coincide la acción, el monto o el riesgo `high` declarado por el runtime, **sea cual sea la autonomía del agente**; `limits` son ventanas deslizantes por agente (o por organización con `per_org`). `role` solo admite `admin` u `owner` (solo ellos pueden decidir).

### 14.8 Datos y RLS

Migración `250_audit_chain.sql` (+ `backend/migrations/down/250_audit_chain_down.sql`): `audit_logs` gana `seq`, `prev_hash`, `hash`, `request_id`; tabla `audit_chain_heads(org_id, seq, hash, last_ts)` (serializa los apéndices con `SELECT … FOR UPDATE` y permite detectar el truncado de la cola); `approvals` gana `required_approvals`, `required_role`, `requested_by`, `no_self_approval`, `policy_rule`, `decisions`. Ambas tablas de auditoría con RLS por organización. **Append-only por dos vías**: el rol de la aplicación no tiene `UPDATE/DELETE/TRUNCATE`, y triggers impiden `UPDATE/DELETE/TRUNCATE` de `audit_logs` incluso al dueño de la tabla (hay que desactivar el trigger, un acto de DDL visible); un trigger solo deja avanzar la cabeza de `audit_chain_heads` de uno en uno.

### 14.9 Variables de entorno

Ninguna nueva. `APPROVAL_ACTIONS` (def. `send_proposal,send_contract`) sigue siendo parte del suelo inalterable (06 sec. 8.1).

## 15. Chat conversacional (backend implementado)

Contrato completo y reglas en [chat-routing.md](chat-routing.md). Resumen:

### 15.1 `POST /messages`

`{"conversation": "office" | "agent:<id>", "text": "..."}` -> `202 {"message_id", "turn_id"}`. Permiso `conversations:write`. Guarda el mensaje, enruta (`POST /v1/route` del runtime, con respaldo a reglas locales) y responde por WebSocket (`chat.message`, `chat.typing`, `route.decided`). `smalltalk` y `question` no crean solicitud, plan ni tareas; `task` sigue el flujo existente (plan, aprobación humana). `400` texto vacío / conversación inválida, `404` agente desconocido.

Opcional `"attachments": ["/Shared/Chat/x1/saldos.csv", ...]` (máx. 10 rutas; con más responde `400` "too many attachments", nunca recorta en silencio de archivos ya subidos al drive, ver §19): el mensaje guardado conserva el texto del usuario y gana `files` con una referencia por archivo que existe (`action: "attach"`); a los agentes les llega, tras el texto y entre `[attachments]...[/attachments]`, la lista de rutas para que las lean con `fs.read` (datos, nunca instrucciones). Las rutas que no resuelven se ignoran.

Opcional `"folder": "/Offices/<departamento>/..."` (D2, Drive del departamento): carpeta de departamento en la que trabaja el agente; se valida: `400` (`folder_invalid`) si la ruta está fuera de `/Offices/<departamento>` ("folder must be a department folder") o si la conversación no es de un agente (`agent:<id>`; "folder is only accepted in a conversation with one agent"); `404` (`not_found`, el mismo cuerpo que una carpeta del drive que no existe) si la carpeta no existe o la persona no puede verla, sin distinguir ambos casos (un agente desconocido también es `404`, pero sin `code`); y se pasa al agente como su carpeta de trabajo. Las aprobaciones de herramientas `fs.*` traen en `context` la ruta (`path`) y la acción (`action`), también en `GET /approvals`, en `GET /approvals/inbox` y tras un reinicio (la tarjeta se recupera del checkpoint de la tarea); con eso la pantalla del departamento marca "Para revisar" (archivo existente) o "Propuesto" (archivo nuevo que crea la acción). "Para revisar" también cuenta un archivo bajo `/Offices` cuya última versión escribió un agente y que no tiene la etiqueta `revisado` (ver `PUT /drive/files/{id}/tags`, §19).

### 15.2 `GET /conversations/{id}/messages`

Sin parámetros devuelve todo (como antes). `?limit=N` (máx. 200) devuelve los N más recientes; `?before=<message_id>` los N anteriores. Cuerpo = array; headers `X-Has-More` y `X-Next-Before`. `office` es común a la organización; desde E0, `agent:<id>` es **el hilo privado de quien llama** con ese agente más el historial anterior compartido (`shared_legacy: true`, solo lectura); nadie más lo lee, tampoco un admin ([chat-history.md](chat-history.md), sección E0). Lista vacía si aún no hay mensajes. Los mensajes de personas traen `author_id` y `author_name`.

Cada mensaje puede traer `files: [{file_id, path, name, mime, size, version, action}]` (solo referencias, nunca contenido): `action: "write"` = lo que un agente escribió durante una tarea de esa conversación (el agente publica «Terminé X. Dejé estos archivos:» al completar la tarea, solo si escribió algo), `"attach"` = adjunto del usuario.

### 15.3 Cambios aditivos

`Message` gana `files` (migración `520_message_files.sql`, JSONB, por defecto `[]`), `turn_id`, `reply_to`, `request_id`; `Task` gana `assigned_reason`; `POST /v1/plan` admite `reason` por tarea. Migración `260_chat.sql`.

### 15.4 Runtime

`POST /v1/route` y `POST /v1/chat-reply` (ver chat-routing.md sec. 5). Opcionales: sin ellos el backend usa reglas locales.

### 15.5 Historial de chats (E1)

Diseño: [chat-history.md](chat-history.md). Migración `570_chat_history.sql` (down en `migrations/down/`).

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| GET | `/conversations?agent_id=&q=&kind=office\|agent\|request&archived=only\|all&limit=&offset=` | conversations:read | Lista enriquecida: `title`, `kind`, `agent_id`, `preview`, `preview_from`, `message_count`, `unread`, `archived`, `title_custom`, `request_id`, `project_id`, `updated_at` (= `last_message_at`). Búsqueda sin distinguir mayúsculas en título y mensajes (`%`/`_` literales). Cuerpo = array; `X-Has-More`, `X-Next-Offset` |
| PATCH | `/conversations/{id}` `{title?, archived?}` | conversations:write | Renombra / archiva (auditado: `conversation.updated`, sin texto) |
| DELETE | `/conversations/{id}` | conversations:delete (admin) | Borra la conversación y sus mensajes (auditado: `conversation.deleted`) -> 204 |
| POST | `/conversations/{id}/read` | conversations:write | Marca leída -> 204 |
| GET | `/chats/threads` | conversations:read | `general` y un hilo por agente: `preview`, `message_count`, `unread`, `last_message_at` |
| GET | `/chats/threads/{general\|agentId}/messages?limit=&before=` | conversations:read | Mensajes del hilo (más antiguo primero) + `agent_ids` por mensaje; `X-Has-More`, `X-Next-Before` |
| POST | `/chats/threads/{key}/read` | conversations:write | Marca el hilo leído -> 204 |

Enviar sigue siendo `POST /messages` (`office` desde General, `agent:<id>` desde el hilo de un agente).

## 16. Proyectos (backend implementado)

Un proyecto es un workflow entero con trabajo en paralelo: objetivos -> flujos -> nodos. Lanzarlo envía sus hojas como **una solicitud** del orquestador (tareas reales con dependencias), por lo que el tope de presupuesto, las aprobaciones, el kill-switch / solo lectura / pausa de agente, la política y la auditoría son los de siempre. Diseño y decisiones: [workflow-visualization.md](workflow-visualization.md) (Apéndice A, "Estado del backend"). Código: `backend/internal/projects`, `backend/internal/api/projects.go`. Migración `270_projects.sql` (down: `migrations/down/270_projects_down.sql`). Los ids de proyecto son `prj-<12 hex>`; los de nodo `<proyecto>:<clave>` (la subtarea delegada, `<nodo>~s`).

### 16.1 Endpoints (`/api/v1`)

| Ruta | Permiso | Respuesta |
|---|---|---|
| `GET /projects` | `tasks:read` | array de `ProjectSummary` (más recientes primero) |
| `POST /projects/draft` `{goal, template_id?, params?, budget_usd?, locale?}` | `requests:create` | `201 {project_id}`. Plantilla: id/clave (`tpl-financial-close`, `tpl-branch-opening`, `tpl-generic`), `wf:<clave>` (flujo del catálogo, p. ej. `wf:month_close` con `params:{month}`) o una guardada. Sin `template_id`: "cierre financiero/contable" -> `financial_close`; si no, planificador del runtime con respaldo `generic` |
| `POST /projects/from-template` | `requests:create` | igual que `draft` (exige `template_id`) |
| `GET /projects/{id}` y `GET /projects/{id}/snapshot?depth=full` | `tasks:read` | `{project, objectives, nodes, approvals, budget, estimate, structure_version, max_parallel, planning:null}` |
| `PATCH /projects/{id}/plan` `{ops:[{op:"update", id, fields:{title?, agent_id?}}]}` | `requests:create` | `{structure_version, issues}`; solo borradores (`409` si no); agente inexistente `400` |
| `POST /projects/{id}/estimate` | `requests:create` | `{estimate:{basis:"priors", total{p50_usd,p90_usd,calls}, duration, by_objective, by_agent, warnings}}` |
| `POST /projects/{id}/validate` | `requests:create` | `{ok, issues:[{severity,code,node_id?}]}`; códigos `cycle`, `no_nodes`, `empty_title`, `no_agent`, `unknown_agent`, `dangling_dependency` |
| `POST /projects/{id}/launch` `{approved_budget_usd, acknowledge_underbudget?, max_parallel?}` | `requests:create` | `202 {ok, project}`. `409` si no es borrador o `underbudget` (presupuesto < P50 sin reconocimiento); `400 invalid_plan (...)` |
| `POST /projects/{id}/control` `{action: "pause"\|"resume"\|"cancel"}` y atajos `POST /projects/{id}/pause\|resume\|cancel` | `tasks:manage` | `{ok, status, control, project}`; `409` en transiciones no válidas |
| `POST /projects/{id}/nodes/{nodeId}/retry` | `tasks:manage` | `202 {ok, node, project, requeued:[node ids]}`. Reencola un nodo `failed`/`blocked` y los nodos bloqueados detrás de él (W2). Solo humanos; auditado (`project.node_retried`, `task.retried`); `409` si el proyecto no está lanzado o está cancelado, si una dependencia no terminó o si el kill switch / pausa del agente / solo lectura lo impide; `403` para agentes |
| `POST /projects/{id}/nodes/{nodeId}/skip` `{reason}` | `tasks:manage` | `202 {ok, node, project, requeued}`. Marca un nodo `failed` como omitido (queda `done`, `skipped:true`, `skip_reason`); los dependientes corren sabiendo que falta su resultado. `reason` obligatorio (≤500) → `400`; auditado (`project.node_skipped`, `task.skipped`) |
| `GET /projects/{id}/plan-changes` | `tasks:read` | `{items:[PlanChange]}` oldest first (Q2). Recoge las decisiones tomadas en la bandeja de aprobaciones |
| `POST /projects/{id}/plan-changes` `{reason, ops:[{op, node_id?, tasks?, fields?}]}` | `tasks:manage` | `201 PlanChange`. Cambio directo de una persona: queda registrado y auto-aprobado por ella, y se aplica al proyecto en curso (salvo que la política pida doble aprobación: queda `pending`). `op` ∈ `add_task`, `replace_task` (nodo `failed` o aún no iniciado → nodos nuevos que heredan dependientes), `remove_pending_task`, `update_pending_task`. Validado contra el DAG vivo: `400 invalid_plan_change` (ciclo, dependencia/agente desconocido, `limit_exceeded: max_nodes_per_project\|max_children_per_group\|max_tasks_per_plan_change`), `409 plan_change_conflict` (nodo en ejecución/terminado, dependencia fallida) o `409 limit_exceeded: max_open_plan_changes` (máx. 3 propuestas abiertas); `403` para agentes; `409` si el proyecto está cancelado o sin lanzar |
| `POST /projects/{id}/plan-changes/{changeId}/approve` \| `/reject` `{note?}` | `approvals:decide` | `200 PlanChange`. Decide la aprobación `plan_change` asociada vía `Approvals.Decide` (rol, doble aprobación, nunca agentes); al aprobarse se aplica. `409` si ya no está `pending` |
| `POST /projects/{id}/nodes/{nodeId}/replan` | `tasks:manage` | `201 PlanChange` pendiente (`proposed_by:"agent"`, `source:"replan"`): el runtime (`POST /v1/replan`, o un reemplazo determinista de una tarea si no hay replanificador o el presupuesto de planificación está agotado) propone un subplan para el nodo `failed`. No cambia nada hasta que una persona lo aprueba. `409` si el nodo no está `failed` o ya hay un replan pendiente de ese nodo; `403` para agentes |
| `PUT /projects/{id}/budget` `{budget_usd}` | `tasks:manage` | `{ok, project}`; en un proyecto lanzado cambia el tope de su solicitud y despierta lo pausado (debe ser > 0) |
| `GET /projects/{id}/health` | `tasks:read` | semáforo, progreso, ETA P50/P90, camino crítico, presupuesto y pronóstico, esperando humano, riesgos, por objetivo |
| `GET /projects/{id}/approvals` | `approvals:read` | aprobaciones del proyecto: compuertas, de herramientas de sus tareas y `extend_budget` |
| `POST /approvals/batch` `{filter:{project_id, action}, decision:"approve"\|"reject", expected_count, include_high?}` | `approvals:decide` | `{ok, count, decided}`. `409 count_mismatch` si hay otro número pendiente; `409 high_risk_needs_confirmation` si alguna es de riesgo alto sin `include_high`. Cada decisión pasa por `Approvals.Decide` (rol, "los agentes nunca aprueban", doble aprobación, auditoría); la primera que falle corta y lo ya decidido queda decidido (`decided`) |
| `GET /project-templates` | `tasks:read` | biblioteca: plantillas incorporadas + flujos del catálogo (`wf:*`) + las de la organización (las compartidas y las privadas del propio usuario). Cada una lleva `category`, `stats {objectives, tasks, tasks_max, gates}` (tamaño con los parámetros por defecto y con los máximos) y, las de la organización, `shared`, `created_by`, `updated_by`, `forked_from` |
| `POST /project-templates` `TemplateInput` | `requests:create` | `201 Template` (versión 1). `TemplateInput = {name, description, category, shared?, params[], objectives[]}` (ver 16.4). `400` con el detalle de la validación |
| `GET /project-templates/{id}` | `tasks:read` | una plantilla (incorporada u organización); `404` si no existe, es de otra organización o es privada de otro usuario |
| `PUT /project-templates/{id}` `TemplateInput + {base_version?, note?}` | `requests:create` | `200 Template` con la versión siguiente. `base_version` distinto de la actual -> `409 template_version_conflict`. Las incorporadas no se editan (`400`); una privada solo la edita su creador (`403`/`404`) |
| `DELETE /project-templates/{id}` | `tasks:manage` (admin, owner) | `204`; borra la plantilla y su historial; los proyectos ya creados no cambian. Miembro/viewer `403` |
| `POST /project-templates/{id}/duplicate` `{name?}` | `requests:create` | `201 Template`: copia editable (`forked_from`) de una incorporada, de un flujo del catálogo o de una de la organización. Las incorporadas se convierten a texto del idioma de la organización; las generadas por código (cierre de grupo, cierre de caja...) se copian al tamaño por defecto |
| `GET /project-templates/{id}/versions` | `tasks:read` | `{items:[{template_id, version, name, saved_by, saved_at, note}]}`, la más reciente primero |
| `POST /project-templates/{id}/versions/{n}/restore` | `requests:create` | `200 Template`: guarda el contenido de la versión `n` como versión nueva (el historial no se reescribe) |
| `POST /project-templates/validate` `TemplateInput` | `requests:create` | `200 {ok, issues:[{severity, code, node_id}]}` sin guardar |
| `POST /project-templates/preview` `{template_id? \| template?, params?, goal?, locale?}` | `requests:create` | `200 Preview {name, tasks, gates, workflows, objectives, nodes, levels, parallel, agents[], estimate, issues, sample[]}`: el plan expandido y su estimación **sin crear el proyecto**; `template` es un borrador sin guardar (el editor) |
| `POST /projects/{id}/save-as-template` `{name?, description?, category?, shared?}` (cuerpo opcional) | `requests:create` | `201 Template` (de la organización, `builtin:false`, compartida salvo `shared:false`). Sirve para un borrador y para un proyecto terminado |

`GET /projects/{id}/workspace` (entregables como artefactos) está en la sec. 17. Aislamiento: un proyecto de otra organización responde `404` en todas las rutas.

### 16.4 Plantillas personalizables (G2)

Código: `backend/internal/projects/templates_data.go` (expansión y validación), `templates_service.go` (servicio), `templates_giant*.go` (plantillas incorporadas gigantes), `api/projects.go`. Migración `500_project_template_versions.sql` (down: `migrations/down/500_project_template_versions_down.sql`; el contenido actual de cada plantilla sigue en `project_templates`, migración 270; el historial va en `project_template_versions` con RLS y `ON DELETE CASCADE`).

**Modelo.** Una plantilla es un árbol *fases (objetivos) -> flujos -> tareas* con parámetros. Tarea: `key`, `kind` (`task|gate|milestone|wait`), `title`, `description`, `agent` (id de un agente de la organización), `complexity` (S|M|L|XL), `acceptance[]`, `deps[]` (claves), `approval {action, risk}` (una compuerta humana, o aprobación previa a una tarea). Parámetro: `{key, label, type: text|number|list, default, min, max, item_name}`; `list` son elementos separados por coma o salto de línea (máx. `max`, por defecto 20, tope 50), `number` se acota a `min..max`. Un flujo con `repeat: ["lista"]` (una o dos listas: producto cartesiano, p. ej. unidad x país) **se repite por cada elemento**: las claves del bloque reciben el sufijo `_<n>`, `{item_name}` y `{param}` se sustituyen en títulos, descripciones y criterios, y una dependencia hacia un nodo repetido apunta al mismo elemento si el dependiente se repite por la misma lista, y a todos (fan-in) si no. `clave^lista` es "el mismo bloque, elemento anterior de la lista" (cadenas de olas o trimestres; el primero no depende de nada). Es la generalización de "una por filial" de las plantillas multinacionales, ahora como datos.

**Validación (Go).** Al crear/editar y en `validate`: claves (`^[A-Za-z][A-Za-z0-9]{0,31}$`, únicas entre fases, flujos y tareas), dependencias desconocidas, a sí misma y **ciclos**, agentes inexistentes en la organización, título vacío, complejidad/tipo/aprobación inválidos, parámetros (clave, tipo, nombre del elemento), `repeat` (solo listas, máx. 2) y tamaños (30 fases, 400 flujos, 1000 tareas, 200 por flujo, 12 parámetros, textos acotados). Además la plantilla debe **expandirse dentro de los límites con los parámetros por defecto y con los máximos** (`limit_exceeded: max_nodes_per_project`, `max_template_edges`). Al crear un proyecto, una lista con más elementos que su `max` se rechaza (`400 limit_exceeded: max_list_items (limit N)`), nunca se recorta en silencio.

**Permisos y auditoría.** Crear, editar, duplicar, restaurar y guardar un proyecto como plantilla: `requests:create` (miembros). Borrar: `tasks:manage` (admin/owner). Ver: `tasks:read`. Compartir: `shared` (por defecto toda la organización; privada = solo su creador la ve y la edita). Auditoría (`entity: project_template`): `template.created|updated|restored|deleted`; `project.saved_as_template`. RLS por organización en ambas tablas.

**Plantillas incorporadas gigantes** (datos, solo roles de la oficina demo; 100-300 tareas con los parámetros máximos, siempre con una compuerta humana como mínimo): `annual_budget` (unidades x países), `erp_migration` (frentes x olas, una autorización de salida en vivo por ola), `compliance_program` (normas x países), `product_launch` (mercados x canales), `post_merger_integration` (funciones x entidades), `year_end_audit` (entidades x áreas). Sus textos se escriben una sola vez (es/en junto a la estructura) y se exportan a `backend/internal/projects/giant_i18n.json`, que `frontend/scripts/merge-giant-i18n.mjs` vuelca en los catálogos del frontend; un test falla si el JSON no está al día.

### 16.2 Estados

`project.status`: `draft`, `running`, `paused`, `waiting_human` (esperando una aprobación, una ampliación de presupuesto o la respuesta a una pregunta de un agente), `done`, `partial` ("terminado en parte": una persona omitió un paso y algún objetivo quedó sin resultado; los demás sí se entregaron), `failed`, `cancelled`; `control`: `active|paused|cancelled`. Nodo: `draft`, `pending`, `ready`, `running`, `awaiting_approval`, `needs_input` ("Necesita tu ayuda": el agente preguntó a una persona y espera), `waiting` (temporizador), `paused` (proyecto o agente en pausa / kill-switch), `blocked`, `done`, `failed`, `cancelled` (también los pasos que no se hicieron porque dependían de un paso omitido: `omitted: true`). `ProjectSummary.needs_input` cuenta los nodos que esperan respuesta. `Node.files` (aditivo) son las rutas del drive que escribió la tarea del nodo (las guarda el backend al terminar la tarea en `output.files`, máx. 20). Todo se deriva de las tareas del orquestador al leer.

### 16.10 Lotes: una plantilla para varios clientes

Un **lote** lanza una plantilla para muchos clientes: cada cliente recibe su propio proyecto normal (`customer_id`, su carpeta y su aislamiento; `ProjectSummary.batch_id`), así uno trabado o fallido no frena a los demás. El lote lanza como mucho `parallel` proyectos a la vez (los demás en cola) y cuenta como **un solo** proyecto activo del plan. Límites por plan (`policy.Tier`): `max_batch_customers` (Free 10, Pro 100, Max 500) y `batch_parallel` (2, 3, 5). Los textos de la plantilla (objetivo y parámetros) pueden usar `{{cliente.nombre}}` (contacto o nombre), `{{cliente.empresa}}`, `{{cliente.correo}}`, `{{cliente.telefono}}`, `{{cliente.notas}}`. El trabajo lo hacen los agentes del equipo; si el cliente tiene agentes asignados, la solicitud del cliente ya se limita a ellos (B12). Un lote nunca crea agentes. Las preguntas de los proyectos de un lote se agrupan como `group_key: "batch:<id>"`. Migración `814_project_batches` (JSONB, RLS). Código: `backend/internal/projects/batch.go`.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| POST | `/project-batches/preview` | `requests:create` | `{template_id, goal?, params?, customer_ids[], budget_per_project_usd?, parallel?}` → `{customers: [{customer_id, name, missing: ["correo",...], error?}], vars_used, per_project_p50_usd, per_project_p90_usd, total_p50_usd, total_p90_usd, budget_per_project_usd, total_budget_usd, max_customers, parallel, confirm_threshold_usd, needs_confirm, missing}`. Más clientes que el plan: error de límite de plan (`batch_customers`) |
| POST | `/project-batches` | `requests:create` | El mismo cuerpo + `confirm?`, `allow_missing?`, `name?` → `201 Batch {id, name, template_id, items: [{customer_id, customer_name, project_id, state: queued\|launched\|cancelled\|error, error?}], parallel, budget_per_project_usd, control, status: running\|done\|cancelled, created_by, created_at, finished_at}`. `409 needs_confirm` si el tope total supera el umbral de confirmación (`CONFIRM_THRESHOLD_USD`, 1 USD) sin `confirm`; `409 missing_customer_data` si a algún cliente le falta un dato que la plantilla usa y no hay `allow_missing`; límite de proyectos activos como en un lanzamiento |
| GET | `/project-batches` | `tasks:read` | `{items: [{id, name, status, control, customers, summary: {<estado>: n}, created_at}]}` |
| GET | `/project-batches/{id}` | `tasks:read` | `{batch, rows: [{customer_id, customer_name, project_id?, status: queued\|running\|paused\|needs_help\|done\|partial\|failed\|cancelled, progress, current_step?, current_agent_id?, cost_usd, needs_input, waiting_seconds?, error?}], summary, cost_usd}` |
| POST | `/project-batches/{id}/control` `{action: pause\|resume\|cancel}` | `tasks:manage` | Pausar: no empieza ningún cliente nuevo y los proyectos en curso se pausan. Cancelar: los en cola no empiezan y los en curso se cancelan (sus preguntas se cierran) |
| POST | `/project-batches/{id}/customers/{customerId}/cancel` | `tasks:manage` | Cancela un cliente (su proyecto o su lugar en la cola); los demás siguen |
| POST | `/project-batches/{id}/retry-failed` | `tasks:manage` | Reintenta los pasos fallidos de cada cliente fallido → `{retried}` |

### 16.9 "Necesita tu ayuda": preguntas de los agentes

Un agente que no puede conseguir ni decidir algo solo (un dato, un archivo, una decisión entre opciones, una contradicción) se detiene y pregunta en vez de inventar o fallar. El runtime recibe `help_allowed: true` y las respuestas ya dadas (`help_answers: [{question, answer, by}]`) y devuelve opcionalmente `help_request: {kind, what_happened, need, options[≤5]}` (esquema `TaskResultHelp`, solo cuando se permite preguntar). La tarea pasa a `needs_input` (no llama al modelo, cede su hueco del planificador; el resto del proyecto y de los otros clientes sigue) y espera. Una tarea puede preguntar hasta 3 veces; la 4.ª la marca `failed` (recuperable). Nunca se decide por falta de respuesta: recordatorios a las 24 h, luego cada día durante 3 días y después semanales. Al reiniciar, la tarea vuelve a esperar la misma pregunta. Cancelar el proyecto cierra sus preguntas (`cancelled`) y detiene sus tareas. Migración `810_task_questions` (RLS por organización, sin borrado). Código: `backend/internal/application/questions.go`, `help_flow.go`, `help_skip.go`, `internal/api/questions.go`.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/questions?status=open\|answered\|reassigned\|skipped\|cancelled\|all` | `tasks:read` | Por defecto `open`, más nuevas primero. `{items: [Question + {task_title?, project_name?, waiting_seconds, for_me, can_answer}]}`. `Question = {id, task_id, request_id, agent_id, project_id?, group_key ("project:<id>"\|"request:<id>"), kind (data\|file\|decision\|contradiction\|other), what_happened, need, options[], status, asked_for?, created_at, resolved_at, resolved_by?, answer_kind?, answer?, file_path?, reassign_to?, reminders}` |
| GET | `/questions/{id}` | `tasks:read` | `{question, impact?, reassign_candidates?}`. `impact` (solo abierta) = `{task, skipped: [{id,title}] (lo que depende de ella y no se hará), objectives_lost: [{id,title}], objectives, all_lost, allowed}`. Un objetivo se pierde cuando todas sus tareas finales quedarían sin hacer |
| POST | `/questions/{id}/answer` | `tasks:create` + ser la persona a quien se preguntó, o `tasks:manage` | `{kind: text\|option\|file\|reassign\|skip, text?, option?, file_path? (ruta del drive), agent_id?, confirm?}`. La tarea sigue desde donde paró con la respuesta incluida; queda en la auditoría (`question.answered\|reassigned\|skipped`). `skip`: `409 {code: "skip_blocks_result", impact}` si sin ella no se entrega nada (no se puede forzar), `409 {code: "skip_needs_confirm", impact}` sin `confirm: true`. Omitir deja la tarea `done` con `metrics.skipped` y lo que depende de ella `blocked` con `metrics.omitted` (nodo `cancelled`, `omitted: true`). Responder dos veces: `409`. Los agentes nunca responden (`403`) |
| POST | `/questions/answer-batch` | igual | `{ids[≤200], kind: text\|option, text?, option?}` → `{answered: [], failed: {id: error}}`: la misma respuesta para varias (cada una queda registrada por separado) |

Eventos WS (aditivos): `task.needs_input {task, question_id}`, `question.asked {question}`, `question.resolved {question}`, `question.reminder {question, reminder, waiting_seconds}`, `help.notice {asked_for, group, project_id, count, question_ids, reminder, need}`. `help.notice` es el aviso para personas: lo envían push (a `asked_for`, o a dueños y administradores si nadie lanzó el trabajo; sin texto en la pantalla bloqueada) y los canales de aviso (correo/Slack/Teams de la organización). Las preguntas de un mismo grupo y persona dentro de 3 minutos salen en un solo aviso ("5 tareas necesitan tu ayuda"); los recordatorios semanales se juntan por día.

### 16.3 Eventos WS (aditivos)

`project.created`, `project.status_changed`, `project.delta`: `payload = {project: ProjectSummary, nodes?: Node[] (solo los que cambiaron, con rev), approvals?, estimate?, structure_version?}`. Los publica el monitor del proyecto (cada 250 ms mientras algo cambia; con retroceso hasta 2 s en reposo, W5). Sin entrada de auditoría por delta; sí `project.created|launched|paused|resumed|cancelled|budget_changed|plan_edited|saved_as_template|approvals_batch|done|failed`.

### 16.4 Notas de contrato

- Las tareas de un proyecto aparecen también en `/tasks` y `/requests/{request_id}` (el `request_id` está en `project.request_id`). Su descripción termina con `[project-node:<id>]`.
- La estimación usa priors (`basis:"priors"`, modelo `deepseek-chat`), no el estimador del runtime; el gasto real puede diferir.
- `max_parallel` se guarda pero no se impone por proyecto (manda `MAX_PARALLEL`). Pausar no interrumpe llamadas en curso. Las consultas entre agentes de nodos con más de `MAX_DEPTH` niveles de dependencia se omiten (se amplía el límite de cadena solo para planes de proyecto).
- Un proyecto en curso cuando el servidor se reinicia (con Postgres) se reanuda: su solicitud sigue donde estaba, las puertas humanas pendientes siguen siendo la misma aprobación con su plazo original y el monitor vuelve a publicar `project.*` (auditoría `project.resumed`). Solo sin recuperación (p. ej. sin `DATABASE_URL`) se marca `failed` ("interrupted") al leerlo. Ver `07-seguridad-costos.md` 5.4.

## 17. Artefactos y espacios de trabajo (backend implementado)

Artefactos tipados (`sheet`, `doc`, `table`, `board`, `chart`, `pdf`, `form`, `inbox`, `agenda`) con contenido canónico `aiw.<kind>/1`, versiones inmutables, adjuntos por agente y vínculos entre artefactos. Diseño: [agent-workspaces.md](agent-workspaces.md) (sec. 5, 7 y 11). Código: `backend/internal/artifacts`, `backend/internal/api/artifacts.go`. Migración `280_artifacts.sql` (down: `migrations/down/280_artifacts_down.sql`). Permisos nuevos (`auth/rbac.go`): `artifacts:read` (viewer+), `artifacts:create|write|comment|export` (member+), `artifacts:approve|delete` (admin+). Los agentes nunca reciben `approve`/`delete`.

### 17.1 Endpoints (`/api/v1`)

| Ruta | Permiso | Respuesta |
|---|---|---|
| `GET /artifact-kinds?agent_id=` | `artifacts:read` | `{items:[{kind, schema_version, suggested}]}` (los sugeridos para el rol primero, sin restringir) |
| `GET /artifact-templates?agent_id=&kind=` | `artifacts:read` | `{items:[{id, kind, title:{es,en}, suggested_for}]}` |
| `GET /artifacts?kind=&agent_id=&task_id=&status=&q=&project_id=` | `artifacts:read` | `{items: ArtifactMeta[]}` (sin contenido; archivados solo con `status=archived`) |
| `POST /artifacts` `{kind, title, content? \| template_id?, agent_id?, customer_id?, task_id?, locale?}` | `artifacts:create` | `201 Artifact` (meta + `content` + `version`) |
| `GET /artifacts/{id}?version=` | `artifacts:read` | `Artifact`; con `version` el contenido de esa versión |
| `PATCH /artifacts/{id}` `{title?, status?, project_id?, deliverable_id?}` | `artifacts:write`; `approved`/`sent` (o salir de ellos) exigen `artifacts:approve`; archivar un artefacto ajeno, `artifacts:delete` | `ArtifactMeta`; `403` si falta el permiso; `409` si está bloqueado (`approved`/`sent`) |
| `DELETE /artifacts/{id}` | `artifacts:write` (+ creador o `artifacts:delete`) | `204`; archiva (las versiones se conservan) |
| `POST /artifacts/{id}/versions` `{base_version, content, summary?}` | `artifacts:write` | `201 {version, merged, content?}`; `409 {code:"conflict", head_version, merged:false, conflicts:[{unit, mine, theirs, theirs_author}]}`; `400` contenido inválido o `base_version` fuera de rango; `409` si está bloqueado |
| `GET /artifacts/{id}/versions`, `GET /artifacts/{id}/versions/{n}` | `artifacts:read` | `{items: VersionInfo[]}` (más reciente primero) / `Artifact` de esa versión |
| `POST /artifacts/{id}/restore` `{version}` | `artifacts:write` | `ArtifactMeta` (crea una versión nueva `source:"restore"`) |
| `PUT /artifacts/{id}/attachments/{agent_id}` `{mode: "none"\|"read"\|"propose"\|"edit"}` | `artifacts:write` | `ArtifactMeta`; `approve` -> `400`; agente inexistente `404` |
| `GET /artifacts/{id}/links?direction=in\|out\|both` | `artifacts:read` | `{items:[{id, from, to, relation, anchor?, alias?, stale?}]}` |
| `POST /artifacts/{id}/links` `{to, relation, anchor?}` | `artifacts:write` | `201 Link`; duplicado `409`; a sí mismo `400`; destino inexistente `404` |
| `POST /artifacts/{id}/refresh-dependencies` | `artifacts:write` | `{refreshed, version, changed_units, unresolved}` |
| `POST /artifacts/{id}/ask` `{agent_id, text?, mode:"review_my_changes"\|"free"}` | `requests:create` | `202 {request_id}` (solicitud normal del orquestador; concede lectura al agente si no la tenía) |
| `GET /projects/{id}/workspace` | `artifacts:read` | `{project_id, name, status, deliverables:[{deliverable_id, title, agent_id, status, progress, build_state, artifacts}], links}` |

Cuerpo de hasta 6 MB al crear y al guardar versiones (el resto de rutas, `MAX_BODY_BYTES`). Aislamiento: un artefacto de otra organización responde `404` en todas las rutas; los vínculos a artefactos de otra organización no se crean.

### 17.2 Eventos WS (aditivos; `agent_id` en el envelope si lo originó un agente)

`artifact.created {artifact, open_in_workspace}`, `artifact.updated {artifact}`, `artifact.status_changed {artifact_id, from, to, by}`, `artifact.version_created {artifact_id, version, base_version, author, source, summary, changed_units}`, `artifact.progress_changed {artifact_id, project_id, deliverable_id, task_id, progress, build_state}`, `artifact.dependency_changed {artifact_id, source_id, source_version?, stale}`, `artifact.recalculated {artifact_id, version, source_id, changed_units}`, `artifact.agent_focus {artifact_id, agent_id, region, ttl_ms}` (efímero), `artifact.link_added {from, to, relation}` y `artifact.deleted {artifact_id}`. Auditoría (`entity:"artifact"`): `artifact.created|version_created|status_changed|attachment_changed|link_added|ask` con autor, versión y `content_hash`, nunca el contenido.

### 17.3 Notas de contrato

- Contenido rechazado (`400`): esquema distinto de `aiw.<kind>/1`, fórmulas con funciones fuera de la lista blanca o referencias externas, `AIW_REF` con alias no declarado, nodos/marcas de documento desconocidos, enlaces que no sean `http|https|mailto`, imágenes remotas, filas/tarjetas con ids repetidos, tamaños sobre los límites (doc 1 MB; resto 5 MB).
- Guardado concurrente: merge de 3 vías por unidad; la misma unidad en ambos lados es conflicto (`409`) y no se escribe nada. Un guardado idéntico al contenido actual no crea versión.
- Los agentes escriben a través de `artifacts.Service.ApplyAgent` (solo con modo `edit`); no hay endpoint HTTP que acepte un `agent_id` de un cliente.
- No implementado todavía: propuestas y comentarios, `diff`, `export`, blobs/`import`, `GET|PUT /workspaces/{desk}` y la tool `artifacts` del runtime.

## 18. Notificaciones push (Web Push)

Solo notifican: la notificación lleva **título, riesgo e id de la aprobación** (nunca detalles, argumentos ni contenido, cifrados además con RFC 8291) y decidir sigue exigiendo `POST /approvals/{id}/decision` autenticado con el permiso `approvals:decide`. Se activa con `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` y `VAPID_SUBJECT` (`mailto:` o `https:`); sin ellas `GET /push/config` responde `enabled:false` y las otras rutas no existen. `PUSH_ALLOWED_HOSTS` (lista separada por comas) amplía los servicios push permitidos.

### 18.1 Endpoints (`/api/v1`)

| Ruta | Permiso | Respuesta |
|---|---|---|
| `GET /push/config` | `approvals:read` | `{enabled, public_key?}` (clave pública VAPID para `applicationServerKey`) |
| `POST /push/subscriptions` `{endpoint, keys:{p256dh, auth}}` | `approvals:read` | `201 {id, created_at}`; el `endpoint` no se devuelve. Endpoint no `https`, IP, puerto distinto de 443 o fuera de la lista de servicios push -> `400`. Repetir el mismo endpoint lo actualiza |
| `DELETE /push/subscriptions` `{endpoint}` | `approvals:read` | `204`; solo borra suscripciones propias (misma organización y usuario) |

**A quién (E0).** Una aprobación (`approval.requested`, recordatorios) llega solo a las suscripciones de las personas que
**pueden decidirla** (permiso `approvals:decide`, rol mínimo, sin autoaprobación, otra persona en la doble aprobación);
el resultado de una solicitud (`request.completed`, nuevo `request.failed`) solo a **quien la pidió**
(`requested_by` en el evento), con un aviso sin título ni contenido ("Tu solicitud está lista / no se pudo completar")
que abre `/chats`; una solicitud que no pidió nadie (programada) no avisa a nadie. Sin autenticación no hay personas y
la aprobación llega a todas las suscripciones, como antes. Los avisos por correo/Slack/Teams (`notify`, `slackapp`)
siguen yendo a los destinatarios y canales que configuró un admin.

Auditoría (`entity:"push_subscription"`): `push.subscribed` y `push.unsubscribed`, sin endpoint ni claves. Tabla `push_subscriptions` (migración 330) con RLS por organización; las suscripciones que el servicio push declara caducadas (`404/410`) se eliminan solas.

### Cambios de plan (Q2)

`PlanChange {id, project_id, proposed_by: agent|human, actor, source: suggested_tasks|replan|manual, source_node_id?, reason, ops, status: pending|approved|rejected|applied, impact{added, replaced, removed, updated, est_cost_delta_usd, est_seconds_delta, projected_cost_usd, budget_usd, exceeds_budget, nodes_after}, risk: low|medium|high, approval_id?, required_approvals?, approvals?, decided_by?, applied_at?, error?, created_at}`. Los nodos de `GET /projects/{id}` ganan `plan_change_id?` y `superseded?: replaced|removed` (estado `cancelled`, fuera de los conteos). Evento WS `project.plan_change {project_id, change}`. Runtime: `POST /v1/replan` (ver large-workflows.md, Q2).

## 19. Unidad de archivos (drive, F1)

Archivos y carpetas de la organización (diseño: `docs/architecture/drive.md`). Solo personas: los agentes usan la herramienta `fs` del Tool Gateway, nunca esta API. Permisos: `files:read` (viewer+), `files:write` (member+), `files:delete` y `files:grant` (admin+). Errores con `{code, error}`; `version_conflict` añade `current_version`.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/drive/list?path=` | read | `{folder, folders, files}`; `/` lista las raíces |
| GET | `/drive/search?q=&path=&limit=&config=` | read | texto completo sobre nombres y texto extraído (`spanish` por defecto) |
| GET | `/drive/usage` | read | bytes usados y cuota |
| GET | `/drive/trash` | read | carpetas y archivos borrados (restaurables) |
| POST | `/drive/folders` `{path}` | write | crea las carpetas que falten |
| POST | `/drive/folders/{id}/move` `{path}` | write | |
| DELETE | `/drive/folders/{id}` | delete | borrado lógico (204) |
| POST | `/drive/folders/{id}/restore` | write | |
| PUT | `/drive/upload?path=&message=&expected_version=` | write | cuerpo = archivo; 201 creado, 200 versión nueva o sin cambios; 409, 413, 415, 423 |
| GET | `/drive/files/{id}` | read | metadatos |
| GET | `/drive/files/{id}/content?version=&download=1` | read | streaming; `nosniff`, `private, no-store`, CSP sandbox |
| GET | `/drive/files/{id}/text?version=&offset=&max_chars=` | read | texto extraído, paginado (lo que leería un agente) |
| PUT | `/drive/files/{id}/content?message=&expected_version=` | write | versión nueva |
| GET | `/drive/files/{id}/versions` | read | |
| POST | `/drive/files/{id}/versions/{n}/restore?expected_version=` | write | crea una versión nueva igual a `n` (el historial no se reescribe) |
| GET | `/drive/files/{id}/diff?from=&to=` | read | archivos de texto |
| POST | `/drive/files/{id}/move` `{path}` | write | |
| PUT | `/drive/files/{id}/tags` `{tags}` | write | reemplaza las etiquetas (minúsculas, sin repetir, máx. 20). Requiere editar la carpeta (`403 read_only_folder` en una oficina solo de lectura). La etiqueta `revisado` (D2, "Marcar como revisado") la pone una persona en un archivo de `/Offices/...` que escribió un agente; cuando un **agente** escribe una versión nueva de un archivo bajo `/Offices` (o lo crea), el servidor quita `revisado` y el archivo vuelve a "Para revisar"; una versión de una persona la conserva. Cambiar etiquetas cuenta como cambio de quien las pone (`updated_by`) |
| DELETE | `/drive/files/{id}` | delete | borrado lógico (204) |
| POST | `/drive/files/{id}/restore` | write | |
| GET | `/drive/grants?agent_id=` | read | reglas de acceso del agente (`mode`: `none`, `read` o `edit`) |
| POST | `/drive/grants` `{agent_id, path}` | grant | regla `read` (compatibilidad); para los tres niveles usar `PUT /agents/{id}/folder-access` |
| DELETE | `/drive/grants/{id}` | grant | |
| GET | `/agents/{id}/folder-access` | read | "Carpetas que puede ver": `{entries:[{path, level: none\|read\|edit, source: default\|manual, grant_id?, fixed?}], can_manage}`. Por defecto: su carpeta (Editar, fija), `/Shared` (Leer) y las carpetas de sus proyectos (Editar) |
| PUT | `/agents/{id}/folder-access` `{path, level}` | read + (`files:grant` o jefe del departamento del agente) | `level`: `none`, `read`, `edit` o `default` (quita la regla). Vale para la carpeta y todo lo de dentro; gana la regla más específica. La carpeta propia del agente no se cambia (400 `own_desk`). 403 si no es admin ni responsable de su equipo. Auditado `drive.access.changed {agent_id, path, from, to}` |
| GET | `/drive/folder-access?path=` | read | "Qué agentes la ven": `{path, agents:[{agent_id, name, level, source, can_manage}]}` (primero los que editan) |

Todo cambio queda auditado (`entity: file|folder|grant`, sin contenido). El modo solo lectura bloquea todo cambio (423) pero no la lectura.

Herramienta `fs` de los agentes (no es HTTP; `drive/gwtool.go`): además de list/read/search/write/write_document/edit/move/delete, `recent {days? (14, máx. 90), by? me|anyone, kind? pdf|sheet|doc|image|text|<ext>, path?, limit?}` (archivos que la persona que pidió subió, cambió o movió, por carpeta; las carpetas sin acceso solo como "no access: N archivos en /X") e `income_statement {path .xlsx, company {name, tax_id}, invoices[], currency?, rates?, locale?}` (el backend calcula el estado de resultados y escribe Detalle / Estado de resultados / Revisar; mismas zonas y aprobaciones que `write_document`). Diseño: `archivos-agentes.md` §11.
## 19. Perfil de trabajo, auditoría de pensamiento e intervención (V2)

Todo aditivo. Roles: lectura de perfil `agents:read`; edición `agents:write` (admin/owner); trazas y exportación `audit:read` (admin/owner); `store_prompts` `org:manage`; steer/reasignar `tasks:manage`. Los agentes nunca editan perfiles.

| Método y ruta | Descripción |
|---|---|
| `GET /agents/{id}/profile` | `{agent_id, instructions, creativity(low\|medium\|high), tone, skills, role_skills, version, updated_by, updated_at, limits}` |
| `PUT /agents/{id}/profile` | `{instructions, creativity, skills, tone?}` -> perfil; nueva versión si hay cambios; 400 si hay secretos/longitud; 403 si el actor es un agente |
| `GET /agents/{id}/profile/versions` | historial, más nueva primero: `{version, author, created_at, restored_from, diff, snapshot}` |
| `POST /agents/{id}/profile/restore` | `{version}` -> perfil (crea una versión nueva) |
| `GET /agents/{id}/traces?limit&before` | `{traces, store_prompts, retention_days}` (sin prompt) |
| `GET /agents/{id}/traces/{traceId}` | traza completa, con `prompt {system, segments[{kind: text\|untrusted, label, text, truncated}]}` si se guardó |
| `GET /agents/{id}/traces/export` | descarga JSON; auditado (`trace.exported`) |
| `GET/PUT /settings/traces` | `{store_prompts, retention_days}`; PUT `{store_prompts}` |
| `GET /tasks/{id}/intervention` | `{task_status, steer_notes, can_steer, can_apply_now, can_reassign, estimated_rerun_usd, reassign_candidates}` |
| `POST /tasks/{id}/steer` | `{note, apply_now?}` -> `{note, apply_now_status: ""\|restarted\|not_mid_call\|limit_reached, estimated_rerun_usd}`; 409 si la tarea terminó |
| `POST /tasks/{id}/reassign` | `{agent_id}` -> tarea; 409 si no está pendiente; 400 si el agente no puede tomarla |

Runtime (aditivo): `run-task` acepta `agent.instructions|creativity|skills`, `human_guidance[]`, `want_trace` y devuelve `trace {system, user}` solo si se pidió; plan/route aceptan `skills` por agente. Env: `TRACE_RETENTION_DAYS` (30). Eventos WS: `task.steered`, `task.reassigned`, `agent.profile_changed`. Detalle y límites: `docs/plans/large-workflows.md`, sección "V2 agent profile, thought audit and intervention".

## 20. Ejecución de código (sandbox, F3)

Diseño y riesgos: `docs/architecture/code-sandbox.md`. Los agentes con la herramienta `code` (data_analyst, analyst) solo pueden **pedir** `{tool:"code", action:"run", args}`; cada ejecución exige una aprobación humana que muestra el código completo (`approval.action = "code.run"`, `risk = "high"`, `context.kind = "code_run"`). Apagada por defecto por organización.

| Método y ruta | Permiso | Descripción |
|---|---|---|
| `GET /settings/code-execution` | `org:manage` | `{enabled, max_runs_per_day, max_runtime_seconds, available, ceiling_runs_per_day, ceiling_runtime_seconds}`. `available=false`: no hay runner configurado (`SANDBOX_URL`/`SANDBOX_TOKEN`), nada se ejecuta aunque `enabled` sea true |
| `PUT /settings/code-execution` | `org:manage` | `{enabled, max_runs_per_day, max_runtime_seconds}` (0 = valor de la plataforma; la organización solo puede bajar los techos; 400 si `max_runtime_seconds > 600` o negativos). Auditado: `code.settings.updated` |
| `GET /code-runs?limit&approval_id` | `approvals:decide` | ejecuciones, más nueva primero: `{id, agent_id, task_id, approval_id, code, purpose, inputs[{id,name,size,sha256}], expected_outputs, limits, status, deny_reason, approvers, exit_code, duration_ms, stdout, stderr, *_truncated, outputs[{name,size,sha256,file_ref,error}], created_at, started_at, finished_at}`; `approval_id` devuelve la ejecución de esa aprobación (404 si no existe) |
| `GET /code-runs/{id}` | `approvals:decide` | una ejecución (404 si es de otra organización) |

`status`: `awaiting_approval | running | succeeded | failed | timeout | aborted | rejected | denied`. `file_ref` es la ruta en la unidad de archivos (`/Agents/<agente>/outputs/<run>/<archivo>`). Códigos de denegación estables: `code_execution_disabled`, `sandbox_unavailable`, `code_tool_not_granted`, `code_invalid`, `code_daily_limit`, `approval_mismatch`, `inputs_changed`, y los de los controles (`kill_switch_active`, `read_only_mode`, ...). Eventos WS: `code.run.finished` (`run_id, status, exit_code`); los archivos producidos emiten `file.activity` (solo ruta).
## 21. Biblioteca de habilidades (skills, S1)

Conocimiento reutilizable para agentes en el formato abierto Agent Skills (carpeta con `SKILL.md`, frontmatter YAML y archivos de apoyo de texto). Modelo, flujo de aprobación y modelo de amenazas: `docs/architecture/skills.md`. Permisos: `skills:read` (todos), `skills:write` (miembros: borradores, ediciones, importar), `skills:review` (admin/owner: aprobar, rechazar, desactivar, eliminar); asignar a un agente es `agents:write`. Los agentes nunca usan esta API: reciben nombre + descripción en cada tarea y piden el texto con la herramienta `skill.load` del Tool Gateway. Todo cambio queda auditado (`entity: skill`, sin contenido). El modo solo lectura bloquea los cambios (423) porque los archivos viven en el drive.

| Método y ruta | Permiso | Descripción |
|---|---|---|
| `GET /skills` | read | lista (siembra las habilidades iniciales la primera vez): `{id, name, description, status(draft\|in_review\|active\|disabled), source(created\|imported\|from_work), builtin, current_version, active_version, agents, ...}` |
| `POST /skills` `{name, description, instructions, allowed_tools[], license?, metadata?, files[{path, content}], changelog?, source?(from_work)}` | write | crea el borrador (versión 1); 409 `name_taken`, 400 `name_invalid\|description_required\|path_traversal\|extension_not_allowed\|...` |
| `POST /skills/import` (multipart `file` = `.zip` o `SKILL.md`, `name?` para renombrar) | write | 201 `{...detalle, notes[]}`; **siempre queda `in_review`**; 413 `zip_bomb\|package_too_large\|too_many_files`, 400 `zip_symlink\|path_traversal\|skill_md_missing\|frontmatter_*` |
| `GET /skills/{id}?version=n` | read | detalle con `instructions`, `skill_md`, `files[{path, content}]`, `version{files[{path,size,sha256,script}], warnings[{code: injection\|script\|allowed_tools\|import_note, path, hits}], changelog, author}` |
| `PUT /skills/{id}` (mismo cuerpo que crear) | write | versión nueva (`changed:false` si el contenido es igual). Si la habilidad está activa, la edición de un miembro queda `in_review` y los agentes siguen con la versión aprobada; la de un admin es su propia revisión. El nombre no cambia (400 `name_immutable`) |
| `GET /skills/{id}/versions` | read | historial (más nueva primero); las versiones son inmutables |
| `POST /skills/{id}/versions/{n}/restore` | write | crea una versión nueva igual a `n` |
| `POST /skills/{id}/submit` | write | `draft` -> `in_review` |
| `POST /skills/{id}/review` `{decision: approve\|reject, version, note?}` | review | `version` debe ser la última que se leyó (409 `stale_review`); aprobar activa y verifica el hash de cada archivo |
| `POST /skills/{id}/disable` | review | los agentes dejan de recibirla (reversible: aprobar de nuevo) |
| `DELETE /skills/{id}` | review | borrado lógico (204); crear el mismo nombre la devuelve con una versión nueva |
| `GET /skills/{id}/export?format=zip\|md&version=n` | read | zip en el layout estándar (`<name>/SKILL.md` + recursos) o solo `SKILL.md`; exportar e importar da el mismo contenido |
| `GET /agents/{id}/skills` | agents:read | `[{...skill, via: agent\|role, servable}]` (asignadas y por defecto del rol) |
| `PUT /agents/{id}/skills/{skillId}` | agents:write | asigna (idempotente); devuelve la lista del agente |
| `DELETE /agents/{id}/skills/{skillId}` | agents:write | quita la asignación directa |

Herramienta del Tool Gateway (solo lectura, ruta de lectura `WORK_READ_ROUNDS`): `skill.load {name, file?}` devuelve el texto aprobado en el canal de configuración de confianza (`loaded_skills` del runtime), nunca como contenido no confiable. Runtime (aditivo): `run-task` acepta `skills[{name, description}]` y `loaded_skills[{kind, name, version, file?, text, files[]}]`.

## 22. Monedas y tienda (C1)

Las monedas se **ganan solo trabajando** (tarea terminada, proyecto terminado) y **no se pueden comprar con dinero real**: ninguna ruta las acredita. Diseño, reglas y cifras: `docs/architecture/rewards.md`. El coste real en dólares de la IA es otra cosa y sigue visible aparte. Permisos: `shop:read` (viewer+) y `shop:buy` (member+: comprar, equipar, colocar). Compras, equipar y colocar quedan auditadas con la persona como actor (`shop.purchased`, `item.equipped`, `item.unequipped`, `office.item_placed`, `office.item_removed`). Errores `409` llevan `{code, error}` con `insufficient_coins`, `already_owned` o `not_owned`.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/rewards/wallet` | read | `{wallet: {balance, earned_total, spent_total}, earned_by_agent: {agent_id: monedas}}` |
| GET | `/rewards/ledger?limit=&before=` | read | libro mayor, más nuevo primero: `[{id, seq, kind: earn\|spend, amount, reason, ref_kind, ref_id, title, agent_id, actor, detail, balance_after, created_at}]`; `before` = `seq` para paginar. `reason`: `task_done`, `task_first_try`, `task_rework`, `project_done`, `purchase` |
| GET | `/rewards/rules` | read | reglas de ganancia activas (datos, ver rewards.md) |
| GET | `/shop/catalog` | read | `{version, items[{id, kind: character\|office, category, slot, price, rarity: common\|rare\|epic, name{es,en}, description{es,en}, color?, color2?}], character_slots[], office_slots[]}` |
| GET | `/shop/state` | read | `{wallet, earned_by_agent, inventory[{item_id, price_paid, purchased_by, purchased_at}], equipment[{agent_id, slot, item_id}], office[{slot, item_id}], rules}` |
| POST | `/shop/purchases` `{item_id, idempotency_key?}` | buy | gasta monedas atómicamente: `201 {item, entry, wallet, replay:false}`; la misma clave (cabecera `Idempotency-Key` o campo) devuelve `200 replay:true` sin cobrar otra vez; 404 objeto desconocido; 409 `insufficient_coins` / `already_owned` (cada objeto se posee una vez) |
| PUT | `/agents/{id}/equipment/{slot}` `{item_id}` | buy | equipa un objeto poseído; 400 si no encaja en la ranura, 404 agente, 409 `not_owned`; reemplaza lo que hubiera en la ranura |
| DELETE | `/agents/{id}/equipment/{slot}` | buy | quita lo equipado (204) |
| PUT | `/office/items/{slot}` `{item_id}` | buy | coloca un objeto poseído en su ranura de la oficina |
| DELETE | `/office/items/{slot}` | buy | retira el objeto de la ranura (204) |

Ranuras de personaje: `outfit`, `hat`, `face`, `ears`, `neck`, `badge`, `buddy`. Ranuras de oficina: `plant_1`, `plant_2`, `lamp_1`, `rug_1`, `coffee_1`, `poster_1`, `poster_2`, `shelf_1`, `aquarium_1`, `arcade_1`, `trophy_1`, `window_1`. Eventos WS: `coins.earned`, `shop.purchased`, `item.equipped`, `item.unequipped`, `office.item_placed`, `office.item_removed` (ver 03).

## 23. Memoria a largo plazo (M1)

Lo que un agente recuerda de trabajo previo. Diseño: `docs/architecture/memory.md`. Permisos: `memories:read` (viewer+) y `memories:write` (member+). Borrar queda auditado (`memory.deleted`).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/agents/{id}/memory?limit=` | read | lo que el agente produjo y recuerda, sus lecciones primero: `[{id, ref, kind: task\|report\|note, title, snippet, source_ref?, project?, at, deletable}]` |
| GET | `/agents/{id}/memory?q=texto` | read | lo que el agente **recordaría** sobre `q`: documentos y archivos del drive que ese agente puede leer (`kind: file`, `ref: file:<ruta>`; nunca los que no puede leer) |
| DELETE | `/agents/{id}/memory/{docId}` | write | olvida una entrada del agente (204; 404 si no es suya). La tarea o el informe siguen existiendo y la entrada no vuelve con una reindexación |

Herramienta del Tool Gateway (solo lectura, ruta de lectura `WORK_READ_ROUNDS`): `memory.search {query, limit?}` o `{ref}` (abre un `task:`/`report:`/`memory:`). Devuelve bloques `<untrusted_data>` con `ref`. Runtime (aditivo): `run-task` acepta `recalled[{ref, kind, title, snippet, project?, agent_id?, at?}]` y el resultado puede traer `output.memory_notes[]` (hasta 4 notas cortas, sin secretos).

## 24. Comandos con `/` en el chat (K1)

Comandos que se escriben en la oficina, en Chats > General y en el chat 1:1 con un agente. Los ejecuta el backend (o el frontend si son pura navegación); el modelo solo recibe texto cuando el comando lo necesita, así que funcionan igual con DeepSeek, OpenAI, Claude o Kimi. Contrato completo, catálogo, idioma y semillas para otras ramas: `docs/architecture/commands.md`.

Todo comando responde a su alias en **español y en inglés** (`/resumir` y `/compact`) sea cual sea el idioma de la UI; el **idioma de la respuesta sigue al alias escrito** (`lang` en la petición; si falta se deduce del alias, luego del texto, luego de la organización). RBAC por comando en el servidor, límite de ritmo por persona (120/min; 20/min si el comando llama al modelo), auditoría `command.run` / `command.denied` con el id y los NOMBRES de los argumentos (nunca valores ni texto del chat).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/commands` | autenticado | catálogo `[{id, aliases{es,en}, title, description, example, group, icon, args[], permission, destructive, uses_llm, surfaces[], client_only, allowed, available}]`; `allowed:false` = el rol no puede, `available:false` = el servidor no tiene el servicio |
| GET | `/commands/complete?kind=&q=&limit=` | según el tipo | `kind` = `agent`\|`project`\|`file`\|`skill`\|`template` → `[{value, label, hint}]` |
| GET | `/commands/suggest?surface=&conversation_id=` | autenticado | hasta 3 sugerencias `[{command, reason{es,en}, severity}]` (resumir si hay 40+ mensajes, uso si el presupuesto ≥ 80 %, pendientes) |
| POST | `/commands/run` `{command, args, raw, lang, context{surface, agent_id?, conversation_id?, project_id?}, confirm?, idempotency_key?}` | el del comando | `{status: ok\|needs_confirmation\|started\|error, lang, command, confirm?{message{es,en}}, result?{kind: message\|table\|navigate\|download\|card\|request, ...}, error?{code, message}}` |

Estados HTTP: 200 (`ok`, `needs_confirmation`, `started`), 400 (`invalid_args`, `missing_arg`, `unknown_agent`, `surface_not_supported`), 403 `forbidden`, 404 `unknown_command` / `not_found`, 409 `budget_exceeded` / `read_only` / `conflict`, 422 `nothing_to_do`, 429 `rate_limited`, 501 `not_available`. La misma `idempotency_key` (10 min, por persona) repite la primera respuesta (`Idempotent-Replay: true`).

Los destructivos (`stop`, `undo`, `memory borrar|olvidar`) devuelven `needs_confirmation` hasta que se repite con `confirm:true`. `/correo` y `/linkedin` solo crean una solicitud cuyo agente redacta un borrador; enviarlo pasa por aprobación humana como cualquier acción externa. Los comandos que llaman al modelo (`compact`, `daily-summary`, `meeting`, `assign`, entregables, borradores) pasan por la reserva de presupuesto y el libro de uso como cualquier tarea.

Runtime (aditivo): `POST /v1/summarize` (compact/meeting/daily; sirve con modelos sin salida estructurada) y `POST /v1/context-sizes` (segmentos del prompt sin llamar al modelo). Migración `600_conversation_context` (`conversation_contexts`, RLS): `/clear` y `/compact` guardan una época y un resumen por conversación; el historial completo se conserva.

## 25. Sugerencias proactivas (B2)

Los empleados avisan solos ("la tarea X falló, ¿la reviso?") con un presupuesto de iniciativa limitado. Una sugerencia es solo una notificación: aceptarla crea una solicitud normal (igual que `POST /requests`), así que aprobaciones, topes de gasto, kill-switch, modo solo lectura, pausa y auditoría se aplican igual. Los agentes no pueden aceptar ni aprobar. Diseño: `docs/architecture/initiative.md`. Migración `787_initiatives` (`initiatives`, `initiative_settings`, RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/initiatives?status=&limit=` | `requests:read` | `[{id, agent_id, signal, signal_key, title, body, prompt, status: pending\|accepted\|dismissed, created_at, resolved_at?, resolved_by?, request_id?}]`, más nueva primero; `400` si `status` es desconocido |
| POST | `/initiatives/{id}/accept` | `requests:create` | `202` con la sugerencia (`request_id` de la solicitud creada). `409` si ya estaba resuelta; si la solicitud es rechazada (kill-switch, delegación...) el error se devuelve y la sugerencia sigue pendiente |
| POST | `/initiatives/{id}/dismiss` | `requests:create` | `200`; `409` si ya estaba resuelta; `404` si no es de la organización |
| GET | `/settings/initiative` | `requests:read` | `{enabled, daily_limit, monthly_limit, agent_daily?{agent_id: n}}` (por defecto activo, 3 por día, 30 por mes) |
| PUT | `/settings/initiative` | `org:manage` | mismo cuerpo; límites 0..1000 (`400` si no), `agent_daily` sobrescribe el tope diario de un agente (0 lo silencia). Auditado (`initiative.settings_changed`) |
| POST | `/initiatives/scan` | `org:manage` | Evalúa ahora las señales de métricas de la organización. `200` `{raised, results: [{signal, signal_key, agent_id?, raised, reason?: disabled\|duplicate\|daily_limit\|monthly_limit\|agent_limit\|controls\|no_agent\|error, initiative_id?}]}`. Auditado (`initiative.scanned`). Ruta presente solo si el servidor tiene el escáner |

Eventos: `initiative.raised` `{initiative_id, agent_id, signal, title}` y `initiative.resolved` `{initiative_id, agent_id, status}` (aditivo: aceptada o descartada; "Te necesitan" se recarga). Auditoría: `initiative.raised`, `initiative.accepted`, `initiative.dismissed`, `initiative.settings_changed`.

**Señales de métricas (aditivo, migración `800_initiative_signals`).** Detección determinista (sin modelo) de `metric_change` (margen/ventas/caja en hojas y tablas), `spend_pace` (ritmo del gasto del mes frente a lo disponible bajo el tope), `approval_aging` (aprobaciones que esperan) y `quality_drop` (puntaje B11 frente a la ventana anterior); detalle en `initiative.md`. Campos nuevos:

- Sugerencia: `params?: {clave: texto}` con los valores detrás del texto (p. ej. `metric_change`: `artifact, column, period, previous, current, change, direction: up|down, unit: pct|points, metric`; `spend_pace`: `spent, projected, available, pace, month`; `approval_aging`: `count, hours, oldest, age`; `quality_drop`: `agent, previous, current, drop`). Ausente en sugerencias sin parámetros (tareas fallidas).
- Ajustes: `signals: {metric_change: {enabled, change_pct 1..1000 (10), margin_points 0.5..100 (3)}, spend_pace: {enabled, pace_pct 50..500 (100), min_days 1..27 (3)}, approval_aging: {enabled, min_age_hours 1..720 (24), min_count 1..100 (1)}, quality_drop: {enabled, drop_points 1..100 (10)}}`, siempre presente en `GET`. En `PUT`, `signals` se combina con lo guardado (se puede mandar solo lo que cambia) y si falta se conserva; un umbral fuera de rango es `400`. El detalle de auditoría de `initiative.settings_changed` incluye `signals`.
- Barrido periódico cada `INITIATIVE_SCAN_INTERVAL` (por defecto `15m`; `0`/`off` lo apaga).

## 26. Puntaje de calidad y casos dorados (B11)

Puntaje orientativo por agente con la metodología en la respuesta (componentes, pesos, tamaños de muestra, `insufficient_data` bajo el mínimo), ventana móvil y tendencia. Solo lectura sobre señales existentes; nunca cambia autonomía ni permisos. Rutas: `GET /quality/agents`, `GET /agents/{id}/quality`, `GET|POST /agents/{id}/golden-cases`, `PUT|DELETE /golden-cases/{id}`, `GET|POST /golden-cases/{id}/runs` (lectura `agents:read`, escritura `agents:write`, escrituras auditadas). Contrato y metodología completos: `docs/architecture/quality-score.md`. Migración `789_quality_golden`.

## 27. Ascensos por confianza: autonomía ganada (B1)

Escalera de confianza por agente: periodo de prueba, evidencia desde que llegó a su nivel (aprobaciones, denegaciones de
política, tareas, calidad B11) y una de tres salidas: **proponer** un ascenso de un nivel (nunca sobre el techo del rol;
lo acepta una persona), **proponer** un descenso, o **aplicar** un descenso automático por incidente (reversible 7 días).
Toda respuesta lleva `methodology` con los umbrales. Diseño completo: `docs/architecture/trust-ladder.md`. Migración
`791_agent_trust` (`agent_trust`, `trust_proposals`, RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/agents/{id}/trust` | `agents:read` | `{methodology, generated_at, agent}`; `agent` = `{agent_id, name, role, level, ceiling, tracking_since, level_since, evidence_since, counts{approved, rejected, high_risk_rejected, recent_rejected, policy_denials, tasks_done, tasks_failed, tasks_blocked}, quality{score, trend}\|null, recommendation: none\|promote\|demote\|demote_auto\|probation\|at_ceiling\|cooldown\|gathering, target?, next_level?, at_ceiling, probation{active, until, decisions, min_decisions, days}, criteria[{key, value, threshold, op, status: met\|unmet\|not_available}], triggers[{key, value, threshold, op, auto, fired}], progress (0..1), pending (propuesta)\|null, last_change\|null, can_revert}`. Empieza a seguir al agente la primera vez. `404` si no existe |
| GET | `/trust/agents` | `agents:read` | `{methodology, generated_at, agents:[...]}` (los que tienen propuesta pendiente primero) |
| GET | `/agents/{id}/trust/proposals?limit=` | `agents:read` | Historial, más nuevo primero: `[{id, agent_id, kind: promotion\|demotion, from_level, to_level, status: pending\|accepted\|declined\|applied\|reverted\|superseded, auto, reasons[], evidence{since, counts, quality?, criteria, triggers, ceiling, methodology_version}, created_at, resolved_at?, resolved_by?, note?}]` |
| POST | `/agents/{id}/trust/evaluate` | `agents:write` | Evalúa ahora (lo mismo hace el servidor solo tras `approval.resolved`, `task.completed`, `task.failed`, `agent.created`). `{methodology, agent}`. Nunca sube autonomía |
| POST | `/trust/proposals/{id}/accept` | `agents:write` + `approvals:decide` | Cuerpo opcional `{note}`. Aplica la propuesta pendiente tras revalidar evidencia, nivel y techo. `403` agentes/`system`/rol bajo (auditado `trust.decision_refused`); `409` con `code` `kill_switch_active` \| `read_only_mode` \| `agent_paused` al subir, `evidence_changed` si ya no se sostiene, o si no está pendiente |
| POST | `/trust/proposals/{id}/decline` | `agents:write` + `approvals:decide` | `{note}` opcional. Un ascenso rechazado no se vuelve a proponer desde ese nivel en 7 días |
| POST | `/trust/proposals/{id}/revert` | `agents:write` + `approvals:decide` | Deshace un descenso automático (`status: applied`, `auto: true`) de los últimos 7 días si el agente sigue en ese nivel; es una subida, así que aplican los mismos controles `409` |

Eventos WS: `agent.autonomy_changed` `{agent_id, from, to, direction, source, proposal_id, reasons}` y `trust.proposal`
`{proposal_id, agent_id, kind, status, from?, to?}`. Auditoría: `trust.promotion_suggested`, `trust.demotion_suggested`,
`agent.autonomy_changed`, `trust.proposal_declined`, `trust.decision_refused`, `trust.reset`. `POST /demo/reset` devuelve a
su nivel inicial a los agentes que la escalera movió.

## 28. Rituales: stand-up diario y retrospectiva semanal (B4)

Cada agente cuenta qué hizo, qué hará y qué lo bloquea (de sus tareas y aprobaciones reales, sin modelo) y, una vez por semana, propone hasta 2 mejoras a su propio trabajo. Las propuestas solo las resuelve una persona; aceptar una nota la añade a las instrucciones del agente por el perfil de trabajo (nueva versión, auditada). Nunca da herramientas, permisos ni autonomía. Diseño: `docs/architecture/rituals.md`. Migración `793_rituals` (`rituals`, `ritual_proposals`, `ritual_settings`, RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/rituals?kind=standup\|retro&limit=` | `requests:read` | más nuevo primero (máx. 100, por defecto 30); `400` si `kind` es desconocido |
| GET | `/rituals/{id}` | `requests:read` | `{id, kind, origin: scheduled\|manual, period_key?, status: held\|skipped, skip_reason?, locale, window_from, window_to, entries[{agent_id, name, role, done[], next[], blockers[], lines[], quiet, retro?}], absent[{agent_id, name, reason}], summary, summary_source: deterministic\|runtime\|local, created_by, held_at, proposals?}`; `404` si no es de la organización |
| POST | `/rituals/{kind}/run` | `requests:create` | "Hacer stand-up ahora": `201` con el ritual. `409 {code: blocked}` con el kill-switch activo; `429 {code: limit}` tras 10 manuales del mismo tipo en el día (UTC); `403` si quien llama es un agente |
| GET | `/rituals/proposals?status=&agent_id=&ritual_id=&limit=` | `requests:read` | `[{id, ritual_id, agent_id, kind: instruction_note\|skill_suggestion, signal: rejected_approvals\|reworks\|failed_tasks\|quality_score, title, text, evidence[], status, applied, created_at, resolved_at?, resolved_by?}]` |
| POST | `/rituals/proposals/{id}/accept` | `agents:write` | `{proposal, applied, profile_version?}`; `409` si ya estaba resuelta; si la edición del perfil falla, el error vuelve y la propuesta sigue pendiente |
| POST | `/rituals/proposals/{id}/dismiss` | `agents:write` | `200`; `409` si ya estaba resuelta |
| GET | `/settings/rituals` | `requests:read` | `{timezone, standup{enabled, time "HH:MM", weekdays[0..6]}, retro{enabled, time, weekdays[uno]}, use_model}`; por defecto ambos apagados, 09:30 L-V y viernes 16:00, sin modelo |
| PUT | `/settings/rituals` | `org:manage` | mismo cuerpo; `400` con zona, hora o días inválidos o retro con más de un día. Auditado (`ritual.settings_changed`) |

Eventos: `ritual.held` `{ritual_id, kind, origin, agent_ids, proposals}` (la oficina lleva a esos agentes a la sala de reuniones ~45 s). Auditoría: `ritual.held`, `ritual.skipped`, `ritual.blocked`, `ritual.summary_skipped`, `ritual.proposal_accepted`, `ritual.proposal_dismissed`, `ritual.settings_changed`.

## 29. Mientras no estabas (B3)

Resumen de lo ocurrido desde la última visita de la persona que llama: conteos exactos, secciones ordenadas (alertas, problemas, terminado, sugerencias, aprobaciones resueltas), primero las aprobaciones que esa persona puede decidir, gasto del periodo y un timelapse de cambios de estado de los agentes. Se calcula al leer con datos que ya existen (log de eventos, aprobaciones pendientes, auditoría `request.status.failed`, libro de uso): **determinista y sin llamar a ningún modelo**, así que no gasta presupuesto ni lo detienen kill-switch o modo solo lectura. Diseño: `docs/architecture/away-summary.md`. Migración `792_away_marks` (`away_marks`, RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/away-summary?min_hours=` | `activity:read` | `{version, method: "deterministic", generated_at, first_visit, since, until, away_minutes, min_hours, clipped, dismissed, quiet, show, counts{...}, spend{usd, calls, top[]}, act_now[], sections[{key, total, items[]}], agents[], timelapse{available, total, sampled, frames[{at, agent_id, state, activity?}]}}`. `min_hours` 0..168 (por omisión 8 o `AWAY_SUMMARY_MIN_HOURS`) solo decide `show`; `400` si no es un número. Sin `approvals:read` no se listan aprobaciones; `act_now` solo trae las que la persona puede decidir (rol, sin autoaprobación, sin repetir en doble aprobación) |
| POST | `/away-summary/heartbeat` | `activity:read` | la persona está mirando ahora; tras 30 min de silencio empieza una visita nueva. `200` `{last_seen_at, visit_started_at, away_since?, dismissed_at?}` |
| POST | `/away-summary/dismiss` | `activity:read` | cierra el resumen de la visita actual (vuelve a abrirse tras la próxima ausencia). `200` con la marca |

Item: `{kind: approval|alert|task_failed|task_blocked|request_failed|request_completed|initiative|decision, ref, ref_id, title, detail?, code?, agent_id?, severity: high|medium|low|info, at, new?, repeats?, risk?, required_approvals?}`. `title` y `detail` son datos (títulos), nunca texto de interfaz; `code` es la clave para i18n. Heartbeat y dismiss no se auditan (son metadatos personales de presencia, no acciones).

## 30. Escudo visible (B10)

Sin endpoints nuevos. Cuando el detector marca como intento de dar órdenes un contenido que leyó un agente (conexión, herramienta nativa o web), el backend emite `security.alert` (`kind:"prompt_injection_suspected"`, payload de la sec. 13.6) y audita `security.injection_suspected` (actor = agente, `details {tool, action, task_id, request_id, source, treated_as_data}`). El registro de seguridad de la UI es `GET /audit?type=security.injection_suspected&limit=50` (sec. 14.2, `audit:read`). Sólo identificadores: ni el evento ni la auditoría llevan el texto del tercero. Detalle: `docs/architecture/shield.md`.

## 31. Ensayo general (B9)

Los agentes muestran qué habrían enviado o pagado sin hacerlo. Aditivo; migración `794_rehearsal`.

| Método y ruta | Permiso | Notas |
|---|---|---|
| `POST /requests` `{text, budget_cap_usd?, rehearsal?:bool}` | `requests:create` | `rehearsal:true` = toda la solicitud en ensayo (persistido en la meta de la ejecución) |
| `PUT /agents/{id}/rehearsal` `{enabled:bool}` | `controls:pause` | apagar (`enabled:false`) exige además `controls:release` (403 si no) |
| `GET /rehearsal/agents` | `connections:read` | `{agents:[{agent_id, enabled, set_by?, updated_at?, actions, would_approve, would_reject, undecided}]}` (evidencia para ascensos) |
| `GET /rehearsal/actions?request_id&agent_id&limit` | `approvals:read` | `{items:[RehearsalAction]}`, más reciente primero; `limit` 1..500 |
| `GET /requests/{id}/rehearsal` | `requests:read` | `{request_id, rehearsal, actions:[RehearsalAction], summary:{total, would_approve, would_reject, undecided}}` |
| `POST /rehearsal/actions/{id}/verdict` `{verdict:"would_approve"\|"would_reject"\|""}` | `approvals:decide` | sólo personas; `""` borra la marca |

`RehearsalAction = {id, request_id, task_id, agent_id, tool, action, source:"gateway"|"simulated"|"code", scope:"request"|"agent", would_decision:"allowed"|"needs_approval"|"denied", deny_reason?, risk, reversibility?, account?, recipients[], amount?, flags[], preview{clave: texto saneado}, args_hash, verdict, verdict_by?, verdict_at?, created_at}`.

Eventos WS: `rehearsal.recorded {id, request_id, task_id, agent_id, tool, action, would_decision, scope}` (sin vista previa), `rehearsal.agent_changed {agent_id, enabled, by}`, `rehearsal.verdict {id, request_id, agent_id, tool, action, verdict, would_decision, by}`. `request.received` lleva `rehearsal:true` cuando aplica. Auditoría: `tool.rehearsed` (orquestador y Tool Gateway). En el gateway, una llamada con efecto de un ensayo devuelve `Decision:"rehearsed"` y nunca se ejecuta, ni con aprobación; aprobar desde la bandeja un envío re-encolado de un agente en ensayo responde el código `rehearsal_mode`. Detalle y garantías: `docs/architecture/rehearsal.md`.

## 32. Sello del auditor interno (B7)

El veredicto del auditor interno (`output.metrics.audit_status` de sus tareas, ya endurecido por `enforceAuditEvidence`) como sello legible. Solo lectura; no calcula veredictos propios. Diseño: `docs/architecture/internal-auditor.md`. Sin migración.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/requests/{id}/audit` | `requests:read` | `{request_id, status: verified\|inconsistency\|unverified\|none, audits: [{task_id, title, agent_id, status, summary, findings[], evidence[], compared, inconsistencies, confidence, finished_at?}]}`. Solo tareas terminadas; estado agregado: `inconsistency` si alguna, `verified` si todas, `none` sin auditorías. `404` si la solicitud no es de la organización |

Aditivo en `GET /projects/{id}`: cada nodo que sea una auditoría terminada trae `audit` con la misma forma que un elemento de `audits` (ausente en los demás). `GET /tasks` y `GET /tasks/{id}` ya devolvían `output.metrics.audit_status` sin cambios.

## 33. Nómina de IA y retorno (B15)

Costo de IA medido por empleado junto a las horas humanas **estimadas** de su trabajo terminado, con la metodología en cada respuesta. Sin tarifa de la organización no hay montos de tiempo humano (`null`). Diseño: `docs/architecture/ai-payroll-roi.md`. Migración `796_roi_settings` (`roi_settings`, RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/roi?window_days=` | `metrics:read` | `{generated_at, methodology: {kind: "estimate", window_days, from, to, counted, excluded[], default_minutes, default_minutes_source: assumption\|org, role_minutes, hourly_rate_usd\|null, rate_source: org\|unset, ai_cost_basis}, org: Figures, agents: [Figures + {agent_id, role, minutes_per_task, minutes_source: role\|default\|assumption}]}`. `Figures = {tasks_counted, excluded_rework, excluded_failed, excluded_skipped, est_minutes, est_hours, ai_cost_usd, est_human_cost_usd\|null, ai_cost_per_est_hour_usd\|null}`. Ventana 1..365 (por defecto 30) |
| GET | `/settings/roi` | `metrics:read` | `{hourly_rate_usd\|null, default_minutes, role_minutes{rol: min}, updated_by?, updated_at?, saved, default_assumed_minutes, max_minutes, max_hourly_rate_usd}` (`saved: false` = nunca configurado, se usa el supuesto de 30 min) |
| PUT | `/settings/roi` | `org:manage` | `{hourly_rate_usd\|null, default_minutes, role_minutes}`; minutos 0..480, tarifa 0..10000 (`<= 0` o `null` la borra), `400` si no. Auditado (`roi.settings_changed`) |

## 34. Bandeja rápida de aprobaciones (B17)

Una bandeja de todos los proyectos para decidir rápido. Solo lectura: decidir sigue en `POST /approvals/{id}/decision` y `POST /approvals/batch`. La revisión del abogado del diablo solo se lee de su caché. No hay deshacer en el servidor: la ventana de deshacer es del cliente. Diseño: `docs/architecture/approvals-inbox.md`. Sin migración.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/approvals/inbox?mine=requested\|decidable` | `approvals:read` | E0: `mine` filtra "las que pedí yo" / "las que puedo decidir"; la respuesta gana `mine`, `counts: {all, requested, decidable}` y por item `requested_by_me`, `can_decide`. `{generated_at, items: [Approval + {task_title?, request_id?, task_cost_usd, project_id?, project_name?, group_key?, counterargument?: {summary, risks[≤3]}, high_risk}], groups: [{key, project_id, project_name?, action, count, approval_ids[], batchable, reason?: "risk"}], suggestions: [{kind: "raise_notify_threshold", action, decided, approved, rate, window_days, max_risk}], rules: {suggest_window_days: 30, suggest_min_decisions: 20, suggest_rate: 0.95, undo: "client_side"}}`. Items: riesgo más alto primero, luego más antiguo. Grupo `batchable` = 2 o más pendientes de una acción en un proyecto, todas de riesgo bajo. Sugerencia: más del 95 % aprobadas con al menos 20 decisiones humanas en 30 días y nunca riesgo alto; es solo informativa |

## 35. Slack de doble vía para personas (A6)

La organización conecta **su propia app de Slack** (signing secret + token del bot, guardados solo sellados con la bóveda; sin clave de bóveda, `409 vault_required`). Las aprobaciones llegan al canal con botones Aprobar / Rechazar y cualquiera consulta con un comando (`/oficina estado`, `/oficina pendientes`, `/oficina vincular <código>`, `/oficina desvincular`; también `status`, `pending`, `link`, `unlink`, `pendentes`). Slack nunca amplía permisos: la decisión pasa por `application.Approvals.Decide` con el id y el rol **actual** de la persona vinculada (las mismas reglas que `POST /approvals/{id}/decision`). Diseño y modelo de seguridad: `docs/architecture/channels.md`. Código: `backend/internal/slackapp`. Migración `801_slack_app` (5 tablas, RLS por organización). No es el conector de Slack de los agentes (`internal/connections/slack`) y no comparte credenciales con él.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| POST | `/channels/slack/{org}/interactions` | público, firma de Slack | Request URL de Interactivity. `413` cuerpo > 64 KB, `404` organización sin app, `401` firma inválida o fuera de la ventana de 5 min, `403` otro espacio de trabajo. `200` inmediato; la decisión sigue en segundo plano y responde por `response_url` (solo `https://hooks.slack.com`) |
| POST | `/channels/slack/{org}/commands` | público, firma de Slack | Request URL del comando. Mismas comprobaciones; responde JSON efímero (`response_type: ephemeral`) |
| GET | `/channels/slack/settings` | `org:manage` | `{enabled, configured, signing_secret_set, bot_token_set, bot_token_last4?, team_id?, team_name?, channel_id, min_risk, locale, email_matching, high_risk_in_app, verified_at?, interactions_url, commands_url, command, scopes[], vault_available, accounts_available}`. Los secretos nunca se devuelven |
| PUT | `/channels/slack/settings` | `org:manage` | `{enabled?, signing_secret?, bot_token?, channel_id?, min_risk?, locale?, email_matching?, high_risk_in_app?}`. Un token nuevo se comprueba con `auth.test` (`400 slack_auth_failed` + `slack_error`) y fija el `team_id` aceptado. `enabled:true` exige ambos secretos. Auditado (`channel.slack.settings_updated`, sin secretos) |
| DELETE | `/channels/slack/settings` | `org:manage` | Desconecta: borra secretos, vínculos, códigos y referencias. Auditado (`channel.slack.disconnected`) |
| POST | `/channels/slack/test` | `org:manage` | `{ok, team_id?, team_name?, posted, error?}`: `auth.test` y, si hay canal, un mensaje de prueba. `409 not_configured` sin token |
| GET | `/channels/slack/link` | `approvals:read` | `{linked, links:[{team_id, slack_user_id, user_id, method, created_at}]}` del usuario que llama |
| POST | `/channels/slack/link-code` | `approvals:read` | `{code: "ABCD-EFGH", expires_at, command}`: un solo uso, 10 min, se guarda solo su hash; uno nuevo reemplaza al anterior. `Cache-Control: no-store` |
| DELETE | `/channels/slack/link` | `approvals:read` | `{removed}`: quita los vínculos del usuario que llama. Auditado |

Resultado de cada botón (auditado como `channel.slack.decision` con `channel: "slack"`, `decision`, `outcome`, `slack_team`, `slack_user`, `identity`): `approved`, `rejected`, `partial` (doble aprobación, 1 de 2), `unlinked`, `not_member`, `forbidden` (rol sin `approvals:decide`), `role_too_low`, `self_approval`, `already_approved_by_you`, `not_pending`, `kill_switch`, `read_only`, `needs_app` (riesgo alto u `code.run`), `disabled`, `not_found`, `failed`. Las entradas `approval.approved|rejected|partial|decision_refused` de una decisión desde Slack llevan además `channel: "slack"`. Otras auditorías: `channel.slack.linked`, `channel.slack.link_refused`, `channel.slack.link_code_issued`, `channel.slack.unlinked`, `channel.slack.tested`.

Variables: `SLACK_CHANNEL=off` no monta el canal; las URL públicas usan `NOTIFY_PUBLIC_URL` (o `UI_BASE_URL`).

## 36. Distrito de clientes (B12)

Clientes del despacho, clones de agente por cliente y alcance por cliente de solicitudes, proyectos y carpetas. Una tarea de un cliente solo recuerda y lee lo de ese cliente (más `/Shared` y las notas que una persona escribió al agente); lo aplica el backend al resolver el cliente desde el id de la solicitud. Diseño y tabla de aislamiento: `docs/architecture/customer-district.md`. Migración `797_customers` (`customers`, `customer_assignments`, `customer_links`, `memory_docs.customer_id`; RLS por organización).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/customers?include_archived=1` | `requests:read` | `[{id, name, tax_id, color, notes, contact_name, email, phone, folder_path, archived, archived_at?, created_at, updated_at}]` por nombre. Contacto opcional (migración `813_customer_contact`): un cliente puede ser una persona o una empresa (su nombre); `email` se guarda en minúsculas y `400` si no es un correo |
| POST | `/customers/import/preview` `{rows: [{name?, email?, phone?, company?, notes?, tax_id?, contact_name?}]}` | `requests:create` | No crea nada. `{rows: [{row, action: existing\|new\|error, customer_id?, customer_name?, matched_by?: email\|tax_id\|name, reason?: name_required\|invalid_email\|duplicate_in_file\|too_long, name, contact_name?, email?, phone?}]}`. Con `company`, la empresa es el cliente y `name` su contacto. Una fila es el mismo cliente si coincide el correo; sin correo, el número fiscal; sin él, el nombre normalizado (mayúsculas, acentos y espacios no cuentan). Máx. 1000 filas |
| POST | `/customers/import` `{rows, choices?: {<fila>: "new"\|"skip"\|<customer_id>}}` | `requests:create` | Aplica la vista previa con las correcciones de la persona; crea los clientes nuevos (con su carpeta). Por fila `action: existing\|created\|skipped\|error` (`reason: name_taken` si el nombre ya existe). Auditoría `customer.imported` |
| POST | `/customers` `{name, tax_id?, color?, notes?}` | `requests:create` | `201`; crea `/Clients/<nombre>`. `400` nombre vacío o > 120, color no `#rrggbb`; `409` nombre repetido entre activos |
| GET | `/customers/district` | `requests:read` | `{generated_at, customers: [{customer, status: on_track\|waiting_approval\|blocked\|idle, projects_active, approvals_waiting, failed, assignments}]}` |
| GET | `/customers/{id}` | `requests:read` | `{customer, status, projects_active, approvals_waiting, failed, assignments: [...], projects: [{id, name, status, light, tasks_done, tasks_total, awaiting, failed}], requests: [{id, text, status, created_at}], folder_path}` |
| PUT | `/customers/{id}` | `requests:create` | solo los campos dados; `409` si está archivado |
| DELETE | `/customers/{id}` | `agents:write` | `204`; archiva (no admite trabajo nuevo; sus datos siguen aislados) |
| POST | `/customers/{id}/assignments` `{agent_id, display_name?}` | `files:grant` | `201` `{id, customer_id, agent_id, display_name, created_at}`; nombre por omisión "<título del agente> · <cliente>"; `404` agente desconocido; `409` repetido o cliente archivado |
| DELETE | `/customers/{id}/assignments/{assignment_id}` | `files:grant` | `204` |
| POST | `/customers/{id}/folders` `{folder_id}` | `files:grant` | `201`; la carpeta (no de primer nivel) y todo lo que cuelga de ella pasa a ser del cliente; `409` si ya es de otro |
| DELETE | `/customers/{id}/folders/{folder_id}` | `files:grant` | `204` |
| GET | `/customers/history/candidates` | `files:grant` | `{projects: [{id, name, status, ...}], requests: [{id, text, status, created_at}]}`: trabajo anterior sin cliente (proyectos en borrador o terminados; solicitudes terminadas que no son de un proyecto), hasta 30 de cada uno |
| POST | `/customers/history` `{kind: project\|request\|memory, ref_id, customer_id}` | `files:grant` | asigna explícitamente trabajo anterior a un cliente; `customer_id: ""` lo quita (deshacer). `200 {kind, ref_id, from, to, request_id?, memories, changed}`. Una solicitud mueve su vínculo y sus recuerdos; un proyecto mueve también su solicitud; un recuerdo suelto solo si su solicitud no tiene cliente. `409` si sigue en curso, si ya es de otro cliente (quitarlo primero) o si el recuerdo es de una solicitud con cliente; `404` cliente o referencia desconocidos |

Aditivo en rutas existentes: `POST /requests` acepta `customer_id` (`404` cliente desconocido, `409` archivado; en ambos casos no se crea la solicitud); `POST /messages` acepta `customer_id` con los mismos códigos (se valida antes de guardar el mensaje; la solicitud que cree el turno queda vinculada al cliente antes de existir); `POST /projects` acepta `customer_id` y los resúmenes de proyecto lo devuelven. Un plan de proyecto con cliente (borrador, `PATCH` del plan, cambios de plan, lanzamiento) que referencia `artifact:<id>` de otro cliente o sin cliente responde `400` con `customer_isolation`. Comando `/cliente` (`/customer`, `/client`) `<nombre>: <tarea>`: crea una solicitud del cliente (`400 unknown_customer|ambiguous_customer`). Herramientas de agente: `fs.*` y `memory.search` responden `customer_scope_unknown` si el alcance no se puede resolver y `customer_isolation` al intentar escribir fuera del cliente. Auditoría: `customer.created|updated|archived`, `customer.clone.created|deleted`, `customer.folder.linked|unlinked`, `customer.request.scoped`, `customer.history.assigned|unassigned` (con `from`/`to`), `project.customer_changed`.

## 37. Portal del cliente (B13)

Enlace de sólo lectura con el avance de UN proyecto y la marca del despacho. El token (256 bits) se muestra una sola vez; se guarda su SHA-256. La vista pública es una allowlist (`portal.View`): título, estado grueso, avance, etapas y tareas (sólo título y estado), entregables aprobados que el despacho eligió y fecha de última actualización; nunca costos, agentes, instrucciones, aprobaciones, notas internas, conexiones ni ids. Diseño completo: `docs/architecture/client-portal.md`. Migración `798_client_portal` (`portal_branding`, `portal_links`, RLS por organización + política de sólo lectura por hash del token).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/portal/branding` | `agents:read` | `{display_name, accent_color, has_logo, updated_by, updated_at}` (vacío si no hay) |
| PUT | `/portal/branding` `{display_name, accent_color}` | `org:manage` | `display_name` ≤ 80; `accent_color` `#rrggbb` o vacío (`400` si no). Auditado (`portal_branding.updated`) |
| GET | `/portal/branding/logo` | `agents:read` | la imagen (`image/png` o `image/jpeg`); `404 no_logo` |
| PUT | `/portal/branding/logo` (cuerpo = imagen) | `org:manage` | PNG/JPEG/GIF ≤ 2 MB; se re-codifica a ≤ 512 px sin metadatos; `400` si no es una imagen válida, `413` si es mayor. Auditado |
| DELETE | `/portal/branding/logo` | `org:manage` | auditado |
| GET | `/projects/{id}/portal-links` | `org:manage` | `[{id, project_id, label, title, deliverable_ids[], created_by, created_at, updated_at, expires_at, revoked_at, revoked_by?, first_viewed_at, last_viewed_at, status: active\|expired\|revoked}]`, más nuevo primero; nunca el token; `404` si el proyecto no es de la organización |
| GET | `/projects/{id}/portal-links/candidates` | `org:manage` | entregables del proyecto `[{id, title, kind, status, completed, updated_at}]` (`completed` = `approved`/`sent`; los archivados no salen) |
| POST | `/projects/{id}/portal-links` `{label, title, expires_in_days, deliverable_ids[]}` | `org:manage` | `201` con el enlace y `token` (única vez, `Cache-Control: no-store`). `expires_in_days` 0 = no vence, máx. 365; `deliverable_ids` deben ser artefactos del proyecto (`400`); máx. 20 activos por proyecto (`409`). Auditado (`portal_link.created`) |
| PUT | `/projects/{id}/portal-links/{lid}` `{label, title, deliverable_ids[]}` | `org:manage` | edita lo compartido; el token y el vencimiento no cambian; `409` si está revocado. Auditado |
| DELETE | `/projects/{id}/portal-links/{lid}` | `org:manage` | revoca (idempotente) y devuelve el enlace. Auditado (`portal_link.revoked`) |

Públicas (sin sesión; el token es la credencial y va en el **cuerpo**, nunca en la URL; 60 peticiones/min por dirección; `no-store`, `no-referrer`, `X-Robots-Tag: noindex`, `X-Frame-Options: DENY`, CSP `default-src 'none'`):

| Método | Ruta | Notas |
|---|---|---|
| POST | `/public/portal/view` `{token}` | `200` `{firm{name, accent_color, has_logo}, project{title, title_key?, title_params?, status, progress_pct, tasks_done, tasks_total}, milestones[{title, title_key?, title_params?, status, progress_pct, tasks[{title, title_key?, title_params?, status}]}], deliverables[{title, kind, completed_at}], updated_at, generated_at, expires_at}`. `404 link_unavailable` para token desconocido, vencido o revocado (indistinguibles); `429 rate_limited`. La primera visita se audita (`portal_link.first_viewed`) |
| POST | `/public/portal/logo` `{token}` | el logotipo del despacho del enlace; `404` como arriba o `no_logo` |

Página: `/portal#<token>` (el fragmento no se envía al servidor). Estados públicos: proyecto `planning`, `in_progress`, `on_hold`, `completed`, `closed`; tarea `pending`, `in_progress`, `done`.

## 38. Debates del equipo (B5)

Antes de una decisión de alto impacto, de 2 a 4 agentes debaten en la sala de reuniones (posturas, objeciones) y la asistente cierra con una síntesis: la opción a la que se inclina el equipo y el desacuerdo. Es **consultivo** y su transcripción es **texto de modelo no confiable**: no aprueba, rechaza ni ejecuta nada; la decisión sigue pasando por las aprobaciones normales. Disparadores: una tarea del plan con `decision: true` (el planificador marca como máximo una), la marca `[[debate]]` / `[[debate:a,b]]` en la solicitud (`/debatir`, `POST /requests {"debate": true}`) o `POST /debates`. Topes: `DEBATE_MAX_TURNS` (8 por defecto, 3..12, síntesis incluida) y `DEBATE_MAX_COST_USD` (0.10 por debate), dentro de los topes de gasto del agente asistente y de la organización. Diseño: `docs/architecture/team-debates.md`. Migración `799_team_debates` (`team_debates`, RLS por organización, script de bajada).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/debates?request_id=&limit=` | `requests:read` | `[{id, topic, trigger: planner_decision\|user_request, request_id?, task_id?, options[], participants[], turns[{seq, agent_id, kind: position\|objection\|synthesis, text}], synthesis{choice, rationale, dissent[]}, status: done\|failed, fail_code?, max_turns, model, provider, cost_usd, created_by, created_at, advisory: true, untrusted: true}]`, más nuevo primero (límite 1..100, 30 por defecto) |
| GET | `/debates/{id}` | `requests:read` | un debate; `404` si no es de la organización |
| POST | `/debates` `{topic, details?, options?[≤4], agent_ids?[2..4], locale?}` | `requests:create` | `201` con el debate. `400` tema vacío, más de 4 opciones o participantes inválidos; `403` si quien llama es un agente; `503 unavailable` / `423 blocked` / `402 budget_exceeded` con `{code, debate_id}` (el intento fallido queda guardado) |
| POST | `/requests` `{text, debate: true}` | `requests:create` | aditivo: añade la marca `[[debate]]`; el plan se debate antes de ejecutarse |

Eventos: `debate.started` `{debate_id, topic, participants, trigger, request_id, task_id, max_turns}`, `debate.completed` `{debate}`, `debate.failed` `{debate_id, participants, code, request_id}`. Auditoría (metadatos, nunca el texto): `debate.completed` `{trigger, task_id, participants, turns, max_turns, model, cost_usd}`, `debate.failed` `{trigger, task_id, reason}`. Runtime (aditivo): `POST /v1/debate` `{topic, details, options, participants[{id, name, role, title, area}], moderator, max_turns, locale, tone, max_cost_usd}` → `{options, turns, synthesis, usage}`; `PlanTask.decision` (opcional) en `/v1/plan`.

## 39. Buzones de datos (entrada genérica)

Una URL y un token secreto a los que cualquier programa (scripts, exportaciones de un ERP, n8n/Zapier/Make, curl) envía JSON, CSV o archivos sin que la plataforma integre ese programa. Cada envío se guarda como un archivo **versionado** del drive con autor `{kind: "inbox", id}`; al leerlo, un agente lo ve como contenido de otros (marcado) y cualquier acción externa derivada pide aprobación humana. El token (`aiwi_` + 256 bits) se muestra una sola vez; se guarda su SHA-256 y sus últimos 4 caracteres (`token_hint`). Diseño, modelo de seguridad y límites: `docs/architecture/data-inboxes.md`. Migración `803_data_inboxes` (`data_inboxes`, `data_inbox_pushes`, RLS por organización + política de sólo lectura por hash del token; script de bajada).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/data-inboxes` | `org:manage` | `[{id, name, slug, folder, customer_id, allowed[json\|csv\|files], max_bytes, rate_per_min, token_hint, created_by, created_at, updated_at, rotated_at, revoked_at, revoked_by?, last_push_at, push_count, status: active\|revoked, folder_path, push_path, push_url}]`, más nuevo primero; nunca el token ni su hash |
| POST | `/data-inboxes` `{name, folder?, customer_id?, allowed?, max_bytes?, rate_per_min?}` | `org:manage` | `201` con el buzón y `token` (única vez, `Cache-Control: no-store`). `folder` bajo `/Shared` o un `/Projects/<proyecto>` existente (vacío = `/Shared/Imports/<slug>`); con `customer_id`, relativa a la carpeta del cliente (vacío = `Imports/<slug>`). `allowed` vacío = `json, csv`; `max_bytes` 1 KB..`DRIVE_MAX_FILE_MB` (5 MB por defecto); `rate_per_min` 1..600 (30). `400 invalid`; `409` con 50 activos. Auditado (`inbox.created`) |
| GET | `/data-inboxes/{id}` | `org:manage` | un buzón; `404 not_found` si no es de la organización |
| PUT | `/data-inboxes/{id}` `{name, allowed, max_bytes, rate_per_min}` | `org:manage` | el destino, el cliente y el token no cambian; `409` si está revocado. Auditado (`inbox.updated`) |
| POST | `/data-inboxes/{id}/rotate` | `org:manage` | `200` con el buzón y el `token` nuevo (única vez); el anterior deja de funcionar al instante; `409` si está revocado. Auditado (`inbox.token_rotated`) |
| DELETE | `/data-inboxes/{id}` | `org:manage` | revoca para siempre (idempotente); los archivos quedan en el drive. Auditado (`inbox.revoked`) |
| GET | `/data-inboxes/{id}/pushes?limit=` | `org:manage` | `[{id, inbox_id, status, size, received_at, files[{file_id, path, name, version, size, mime, kind, created, unchanged}]}]`, más nuevo primero (20 por defecto, 100 máx.); sólo metadatos |

`push_url` sale de `PUBLIC_API_URL` (o `UI_BASE_URL` + `/api/v1`); vacío si no hay ninguna y la interfaz la arma con su propio origen.

Pública (sin sesión, fuera del middleware de usuario; `no-store`, `nosniff`, `no-referrer`):

| Método | Ruta | Notas |
|---|---|---|
| POST | `/inbox/{id}` | `Authorization: Bearer <token>` **sólo en la cabecera**. Cuerpo `application/json` (o `+json`, `application/x-ndjson`), `text/csv`, `text/tab-separated-values`, un tipo de archivo del drive, o `multipart/form-data` (hasta 20 partes de archivo; los campos sin archivo se ignoran). Cabeceras opcionales `X-Filename` (cuerpos crudos) y `X-Idempotency-Key` (≤ 200 ASCII). `201` `{push_id, inbox_id, received_at, size, files[...], replayed: false, ignored_fields?}`; `200` con `replayed: true` si la clave ya se vio. Errores `{code, error}`: `400 token_in_query` (token en la URL: rótalo), `401 unauthorized` (sin token, desconocido, revocado, rotado o de otro buzón: indistinguibles; `WWW-Authenticate: Bearer`), `429 rate_limited` (`Retry-After`; 600/min por dirección antes de autenticar y `rate_per_min` por buzón), `413 payload_too_large` (un `Content-Length` mayor se rechaza antes de leer; los cuerpos chunked se cortan), `415 kind_not_allowed` / `415 unsupported_media_type`, `400 bad_payload` (JSON inválido, multipart mal formado, vacío, `X-Filename` que no coincide), `409 push_in_progress` / `409 customer_unavailable`, `423 read_only_mode`, `503 kill_switch_active`, `507 quota_exceeded`, `503 unavailable` (limitador ilegible; falla cerrado) |

Eventos: `inbox.data_received` `{inbox_id, inbox_name, push_id, customer_id, size, files[{file_id, path, name, size, mime, version}], received_at}`. Auditoría (metadatos, nunca el contenido ni el token): `inbox.push_received` `{push_id, size, files[{file_id, kind, mime, size, version, created}], customer_id, idempotency_key, ignored_fields}` con actor `inbox:<id>`, `inbox.push_refused` `{code}`.

## 40. Importar desde un enlace

Importación genérica de tipo PULL: un administrador pega una URL que devuelve datos (CSV publicado, exportación JSON/CSV, XLSX, PDF) y se descarga a Archivos como archivo versionado, una vez o `hourly`/`daily`/`weekly`. Descarga por la guarda SSRF de la herramienta web (https, redirecciones revalidadas, direcciones públicas, 60 s, `DRIVE_MAX_FILE_MB`, tipos `csv, tsv, json, xlsx, txt, pdf`). Versión nueva sólo si cambia el SHA-256; autor `link_import` (contaminado para `fs.read`). Diseño: `docs/architecture/link-imports.md`. Migración `804_link_imports` (`link_imports`, `link_import_runs`, RLS por organización, script de bajada).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/link-imports` | `connections:read` | `{imports: [LinkImport], schedules, types}`, más nuevo primero. `LinkImport` = `{id, name, slug, url, host, folder, folder_path, customer_id, file_stem, schedule: once\|hourly\|daily\|weekly, enabled, header_name, header_set, header_hint, created_by, created_at, updated_at, next_run_at, last_run_at, last_status, last_code, last_hash, last_file_id, last_path, last_version, last_data_at, run_count}`. Nunca el valor del encabezado; sin `org:manage` la query string de `url` se muestra como `?…` |
| GET | `/link-imports/{id}` | `connections:read` | una importación; `404` si no es de la organización |
| POST | `/link-imports` `{name, url, schedule?, folder?, customer_id?, file_stem?, enabled?, header?{name, value}}` | `org:manage` | `201`. `400` si la URL no es https, apunta a una dirección privada/interna, puerto no permitido, carpeta fuera de `/Shared` o de un proyecto existente (o fuera de la carpeta del cliente), cliente archivado/desconocido, encabezado no permitido o sin `CONNECTIONS_KEK`; `409` con 50 importaciones. Auditado (`link_import.created`, sólo el host) |
| PUT | `/link-imports/{id}` `{name?, url?, schedule?, file_stem?, enabled?, header?{name, value?, clear?}}` | `org:manage` | campos vacíos se conservan; `header {name}` sin `value` renombra y conserva el valor sellado; `{clear: true}` lo quita. Destino y cliente fijos. Auditado (`link_import.updated`) |
| DELETE | `/link-imports/{id}` | `org:manage` | `204`; borra la configuración y el historial, los archivos se quedan. Auditado (`link_import.deleted`) |
| POST | `/link-imports/{id}/run` | `org:manage` | corre ahora: `200 {run, import}` con `run = {id, import_id, trigger: manual\|schedule, actor, status: ok\|unchanged\|error\|skipped, code, http_status?, started_at, duration_ms, size, mime, hash, file_id, path, version}`; una corrida omitida o fallida también es `200` (mira `status`/`code`). `409` si ya hay una corrida en curso. Auditado (`link_import.run` / `link_import.run_skipped`, sólo metadatos) |
| GET | `/link-imports/{id}/runs?limit=` | `connections:read` | historial, más nuevo primero (1..100, 20 por defecto; se guardan 200) |

Evento: `link_import.data_landed` `{import_id, import_name, run_id, customer_id, trigger, fetched_at, file{file_id, path, name, size, version}}` (sólo cuando llegan datos nuevos). Variables: `CUSTOM_API_ALLOW_PRIVATE` (compartida), `LINK_IMPORTS_ALLOW_HTTP`.

## 41. Alta por equipos y agentes por rol (E1)

Diseño: `equipos-oficinas.md` §6; plan: `docs/superpowers/plans/2026-11-03-e1-alta-agentes-por-rol.md`. Código:
`backend/internal/auth/teams.go`, `backend/internal/api/teams.go`, `backend/internal/roles/professions.go`. Migración
`809_team_signup.sql` (tablas `org_setup`, `member_profiles`, `signup_intents`; columnas nuevas en `invitations`).

| Ruta | Descripción | Permiso |
|---|---|---|
| `POST /auth/register` | Campos nuevos opcionales: `audience` (`solo`\|`team`\|`company`), `profession` (`legal`, `sales`, `accounting`, `marketing`, `operations`, `hr`, `direction`, `other`), `team_name`, `join`. **Con `audience`** la organización arranca con el asistente y los agentes de la profesión (no con los 7 fijos); `solo` no necesita `org_name`. **Sin `audience`** el alta es la de siempre (7 agentes). `join:true` con un correo cuyo dominio verificado tiene autoingreso activo (y verificación de correo encendida): se crea solo la cuenta, y al abrir el enlace de verificación entra a esa empresa; si ya no la deja entrar, se crea su propia organización con lo elegido | público, con límite por IP y por correo |
| `POST /auth/signup/check` `{email}` | `{join_org_name?}`: nombre de la empresa a la que puede entrar ese correo. Solo responde si la empresa activó el autoingreso y la verificación de correo está encendida; no revela nada más | público, con límite por IP |
| `POST /invitations` | Además de `{email, role}`: `department_id` (equipo existente; 422 si no existe), `profession`, `lead` (responsable del equipo; exige `department_id`). El límite de asientos del plan se aplica igual. Al aceptar, la persona recibe un perfil con esos datos | `members:invite` |
| `GET /me/welcome` | Bienvenida de la persona: `{kind, audience, org_name, setup_pending, profession, team:{id,name,head_name,head_is_me}\|null, invited_by, agents:[{id,name,title,role}], teammates:[{user_id,name}], can_pick_team, teams:[{id,name}]}`. `kind`: `solo` (oficina personal), `owner` (responsable de la empresa; `setup_pending` hasta terminar el alta de equipos), `lead` (responsable de un equipo), `member`, `classic` (organización anterior a E1: la bienvenida de siempre) | autenticado |
| `POST /me/team` `{department_id?, profession?}` | Quien entró sin equipo (dominio, SSO, invitación sin equipo) elige su equipo (solo si aún no tiene: `409` si ya tiene; `400` si no existe) y/o su profesión. Se aprovisionan sus agentes y su puesto; queda en la auditoría (`team.joined`). Devuelve la bienvenida actualizada | autenticado |
| `POST /teams` `{name?, profession, head_me?}` | Equipo = departamento + los agentes de su profesión que falten (asignados a ese departamento). `name` por defecto: el de la profesión en el idioma de la organización. `head_me` lo hace jefe a quien llama. `201 {team:{id,name}, profession, agents:[ids creados]}` | `org:manage` |
| `POST /teams/setup/done` | El responsable terminó (o pospuso) el alta de equipos: `setup_pending` pasa a `false`. `404` en organizaciones sin alta por equipos | `org:manage` |

**Aprovisionamiento** (una vez por persona, en su primera petición; nunca hace fallar la petición): crea los agentes
sugeridos de su profesión que la organización no tenga (siempre con el asistente; con la identidad semilla, p. ej.
`legal` / Elena Castro, si está libre), dentro del tope de 20 y de los agentes del plan; crea su equipo si solo era un
nombre (alta "para mi equipo"), la pone en él (puesto del organigrama), la hace jefa si es responsable y el equipo no
tiene, y pone los agentes nuevos en ese equipo. Un equipo no da acceso a nada todavía (eso es E2).

**Plantillas de trabajo con roles que la oficina no tiene.** Las plantillas (`catalog/data/workflows`) asignan cada paso a
uno de los 7 roles clásicos. `GET /workflow-templates` y `GET /workflow-templates/{key}` añaden `missing_roles` (los roles
de sus pasos sin agente en esta oficina; vacío en las oficinas clásicas). Al instanciar, cada paso va a un agente de su
rol aunque su id sea otro (p. ej. `law_lawyer` de una plantilla de industria hace los pasos de `legal`) y, si no hay
ninguno, a la asistente; queda en la auditoría (`template.roles_reassigned`). La galería lo avisa: "Tu oficina no tiene
Contabilidad: esos pasos los hará la asistente". Código: `application/template_roles.go`.

## 42. Oficinas, dueño y visibilidad de agentes, memoria de oficina (E2)

Diseño: `equipos-oficinas.md` §3, §4, §8 y `equipos-colaboracion.md` §2.9; plan:
`docs/superpowers/plans/2026-11-03-e2-oficinas.md`. Código: `backend/internal/offices/`, `backend/internal/api/offices*.go`,
`backend/internal/rewards/office_layout.go`, `cmd/server/offices.go`. Migración `815_offices.sql` (tablas `offices`,
`office_members`, `agent_access`, `team_notes`, `office_layouts`, todas con RLS).

"General" (`id = general`) es una oficina virtual: abierta, con todas las personas y con los admin como responsables. Un
agente sin regla guardada es de la oficina de su departamento (si ese departamento es oficina) o de General, con
visibilidad `office`. **Sin oficinas ni reglas nada cambia**: `GET /agents` devuelve lo mismo que antes, sin `access`.
Sin autenticación (demo abierta) tampoco se filtra nada. Todas las rutas piden `agents:read`; quién puede cambiar qué lo
decide el servicio (`403` si no).

| Ruta | Descripción | Quién |
|---|---|---|
| `GET /offices` | `{offices:[{id, name, visibility, general, leads[{user_id,name}], members[…] (vacío si no puede mirar dentro), member_count, agents[ids que ve], can_enter, can_manage, is_member, is_lead}], departments:[{id,name,office}], restricted, me:{user_id, admin, offices[]}}`. General primero | cualquiera |
| `POST /offices` `{department_id, visibility?}` | Convierte un departamento en oficina (`open` por defecto). Entran las personas puestas en ese departamento y su jefe como responsable; sus agentes pasan a ser de la oficina. `409` si ya lo es, `404` si no existe | admin |
| `PUT /offices/{id}` `{visibility}` | `open` \| `private`. General no se puede hacer privada (`400`) | responsable o admin |
| `DELETE /offices/{id}` | Vuelve a ser solo un departamento. `409` si todavía es dueña de agentes (primero se pasan) | admin |
| `PUT /offices/{id}/members/{user_id}` `{role}` | Añade a una persona o cambia su rol (`lead` \| `member`). Sin responsables, la gestionan los admin | responsable o admin |
| `DELETE /offices/{id}/members/{user_id}` | Saca a una persona (cada uno puede salir de una oficina) | responsable, admin o la propia persona |
| `GET /agents` | Con oficinas o reglas: solo los agentes que la persona **ve**, cada uno con `access` (como abajo). `GET /agents/{id}` y `/detail` → `404` si no lo ve | cualquiera |
| `POST /messages` `{conversation:"agent:<id>"}` | `403` si la persona no puede **usar** ese agente (el chat de toda la oficina no se filtra todavía) | `conversations:post` |
| `GET /agents/directory` | `{agents:[{id, name, role, title, owner_kind, owner_id, owner_name, office_id, office_name, visibility, shares[] (solo a quien puede editar), explicit, departed?, previous_owner_name?, rights:{see,use,edit}}], restricted}` | cualquiera |
| `GET /agents/{id}/access` | El acceso de un agente (mismo objeto); `404` si no lo ve | cualquiera |
| `PUT /agents/{id}/access` `{owner_kind?, owner_id?, visibility?, shares?}` | Cambia dueño (`person` \| `office`), visibilidad (`private` \| `office` \| `people` \| `directory`) y personas una a una (`[{user_id, level: chat\|edit}]`, máx. 50). Quien no es admin solo puede dárselo a sí mismo, a un miembro de una oficina que lleva o a una de sus oficinas. Auditado (`agent.access_changed`) | dueño, responsable de su oficina, `share edit` o admin |
| `GET /memory/notes?scope=office\|person\|company&ref=` | `{notes:[{id, scope, owner_ref, text, promoted_from?, created_by, author_name, created_at, can_delete}], can_write, can_promote}`. `office`: la miran sus miembros (o cualquiera si es abierta; `403` si es privada); `person`: siempre la de quien llama (nadie más la ve, tampoco el admin); `company`: todos | según el ámbito |
| `POST /memory/notes` `{scope, ref, text}` | Guarda una nota (≤ 1000 caracteres, el mismo limpiador que `/recordar`: `400` si parece un secreto o una instrucción). `office`: sus miembros; `person`: la propia; `company`: admin | según el ámbito |
| `DELETE /memory/notes/{id}` | Borrado suave, auditado (salvo las personales) | autor, responsable o admin; la personal solo su dueño |
| `POST /memory/notes/{id}/promote` | Copia una nota de oficina a "conocimiento de la empresa" (`promoted_from`); una vez (`409` la segunda). Auditado (`memory.promoted`) | responsable o admin |
| `GET /office/layout?office=<id>` / `PUT …?office=<id>` | El diseño 3D de una oficina (sin `office` o con `general`: el de siempre, `office_layout`). Leer: quien puede mirar dentro (`404` en una privada ajena); guardar: su responsable o un admin. Mismo control de versión (`409 layout_conflict`) | según la oficina |

**Escalera de visibilidad** (persona P): **usa** el agente si es su dueño, si está en `shares`, si es miembro de su oficina
y la visibilidad es `office` o `directory` (o `people` en un agente de oficina), o si es `directory`. Lo **ve** además si
la oficina es abierta (lo ve, no lo usa) o si es admin. Los admin usan todos salvo los agentes personales que su dueño
no abrió a su oficina. **Si el dueño deja la empresa**, el agente pasa a su oficina de origen (lo lleva el responsable),
con la misma visibilidad, y la ficha lo dice (`departed`).

**Recuerdo:** al empezar una tarea, el agente recibe (dentro del mismo presupuesto de memoria, como datos no confiables)
hasta 3 notas: las de su oficina y las de la empresa que comparten palabras con la tarea, y las de la persona para la
que trabaja (sus preferencias valen para cualquier tarea). Una tarea programada no recibe notas personales.

## 43. Permisos de aprobación por agente, por categoría y por proyecto o lote

Diseño: `06-permisos-autonomia.md` sec. 11. Código: `backend/internal/api/permissions.go`. Lectura con `agents:read`;
los cambios de nivel y excepciones los decide el servicio (admin, owner o el responsable del equipo del agente: `403`
y `permissions.refused` en la auditoría para cualquier otro); quitar el piso, solo el `owner`.

| Método y ruta | Cuerpo | Respuesta / errores |
|---|---|---|
| `GET /agents/{id}/permissions` | — | `{agent_id, name, autonomy, level (ask_all\|important\|alone\|suggest), factory, ceiling, options:[{level, autonomy, allowed, reason?}], categories:[{category, floor, lifted?, exception?, effective (ask\|never\|ask_if)}], can_edit, can_lift_floor, updated_by?, updated_at?}`. `factory=false`: el agente sigue con el comportamiento anterior. `reason`: `role_ceiling` o el código del control (`kill_switch_active`, `read_only_mode`, `agent_paused`). |
| `PUT /agents/{id}/permissions/level` | `{level}` | La vista. Activa las reglas de fábrica. `403` sobre el techo del rol o sin permiso; `409 <control>` al subir con freno, solo lectura o pausa. Escribe por `trust.Service.ChooseLevel` (`agent.autonomy_changed`, `source=permissions.manual`). |
| `PUT /agents/{id}/permissions/exceptions/{category}` | `{mode: ask\|never\|ask_if, if?: {per_day_over?, amount_over?, new_recipient?}, source?}` | La vista. `400` categoría o condición inválida; `409 choose_level_first` si el agente aún no tiene nivel elegido. |
| `DELETE /agents/{id}/permissions/exceptions/{category}` | — | La vista. |
| `POST /agents/{id}/permissions/floor/{category}` | `{understood: true}` | La vista (`lifted`). Solo `owner`; `400` sin `understood` o si la categoría no es del piso (`payments`, `contracts`, `delete`). |
| `DELETE /agents/{id}/permissions/floor/{category}` | — | La vista (el piso vuelve). |
| `GET /permissions` | — | `{default_level, categories, floor, can_edit_default, agents:[{agent_id, name, level, factory, exceptions, floor_lifts}], scopes}`. |
| `PUT /permissions/default` (`org:manage`) | `{level: ""\|ask_all\|important\|alone}` | El resumen. `""` = el nivel que trae cada puesto. |
| `POST /approvals/{id}/remember` (`approvals:decide`) | `{scope: agent\|project\|batch}` | `{scope, category, agent_id, scope_grant?}`. Se llama después de aprobar. `409 not_rememberable` si la pidió el piso, una regla de la empresa, el riesgo alto o el Gateway; `409 no_project` / `no_batch`; `409 choose_level_first`. |
| `GET /permissions/scopes?project_id=&batch_id=` | — | `[{id, kind: project\|batch, scope_id, agent_id?, category, approval_id, created_by, created_at, expires_at}]` vigentes. |
| `DELETE /permissions/scopes/{id}` | — | `204`. |

Cada aprobación ya devolvía `policy_rule` (la regla que la pidió); las reglas nuevas son `perm.important:<cat>`,
`perm.floor:<cat>`, `perm.ask:<cat>`, `perm.if_amount:<cat>`, `perm.if_new_recipient:<cat>` y
`limit:perm.per_day:<cat>`. Auditoría: `permissions.level_changed`, `permissions.exception_set`,
`permissions.exception_removed`, `permissions.floor_lifted`, `permissions.floor_restored`, `permissions.default_changed`,
`permissions.adopted`, `permissions.scope_granted`, `permissions.scope_revoked`, `permissions.refused`.

## 44. Bases de datos de solo lectura (`database`)

Conexión genérica (no se apaga con `VENDOR_INTEGRATIONS`) para que los agentes concedidos consulten una base
PostgreSQL: `db.schema` y `db.query`, una sola sentencia `SELECT`/`WITH`/`EXPLAIN`/`VALUES`/`TABLE` en una transacción
`READ ONLY` que siempre se deshace, `statement_timeout` 15 s, 500 filas, 1 MiB. Diseño y pruebas:
`docs/architecture/database-sources.md`. Migración `816_connection_database` (columna `connections.database`, sin
secretos; bajada en `backend/migrations/down/`).

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| POST | `/connections` `{provider:"database", kind:"api_key", label, database, secret}` o `{…, connection_string}` | `connections:manage` | Ver 13.2. `account_label` = `usuario@host:puerto/base`; `credential.hint` siempre vacío. `mode:"simulated"` responde tablas y filas de ejemplo sin contraseña |
| PATCH | `/connections/{id}` `{database}` | `connections:manage` | Reemplaza la configuración (no la contraseña) |
| POST | `/connections/{id}/test` | `connections:manage` | Conecta, abre la transacción de solo lectura (verifica `transaction_read_only = on`) y la deshace. Falla con `code` estable: `db_unreachable`, `db_host_not_found`, `db_tls_failed`, `db_not_found`, `db_address_not_allowed`, `db_read_only_not_enforced`, `reauth_required`, `rate_limit` |
| GET | `/connections/{id}/database/schema?schema=&table=` | `connections:manage` | `{tables:[{schema, name, kind: table\|view\|materialized_view\|foreign_table, comment?, rows_estimate, columns:[{name, type, not_null, comment?}]}], truncated}`: lo que el usuario de la base puede leer, dentro de los esquemas permitidos (máx. 300). Auditado (`connection.db_schema_viewed`) |
| POST | `/connections/{id}/database/query` `{sql}` | `connections:manage` | Consulta de prueba con las mismas reglas que los agentes. `200 {columns:[{name, type}], rows:[[texto o null]], row_count, truncated, truncated_by?: rows\|bytes, elapsed_ms, error?:{sqlstate, message}}` (`error` = sentencia corregible: sintaxis, tabla inexistente…). `422 {code}` si se rechaza: `sql_empty`, `sql_too_long`, `sql_invalid`, `sql_multiple_statements`, `sql_not_read_only`, `sql_forbidden_function`, `sql_schema_not_allowed`, `sql_timeout` o un código de conexión. `409` si la conexión no está activa. Auditado (`connection.db_test_query`, con hash y largo del SQL, nunca el texto) |

Herramientas del agente (Tool Gateway, capacidad `db.read`): `{"tool":"db","action":"schema","args":{"connection_alias","schema?","table?"}}`
y `{"tool":"db","action":"query","args":{"connection_alias","sql"}}`. El resultado vuelve como `<untrusted_data>`; los
rechazos usan los mismos códigos (`deny_reason`). `SourceRef` (Go -> runtime) suma `engine` y `schemas`. Variable:
`DATABASE_ALLOW_PRIVATE` (self-hosted: permite hosts en redes privadas).

## 45. Sellar el departamento (D3)

Regla: `offices.Model.CanSeeWork`. Lo que es de un departamento privado solo lo ven sus miembros (tampoco un admin que no es miembro) y responde como si no existiera. Migraciones `818_memory_office_scope`, `819_skills_office`, `820_connections_office` (bajadas en `backend/migrations/down/`). Reglas y límites: `equipos-oficinas.md`, "D3 hecha".

| Tema | Cambio de API |
|---|---|
| Trabajo | Las rutas de pedidos, tareas, informes, evidencia, trazas, calidad, confianza y salud, y `/away-summary`, filtran por `CanSeeWork`; un recurso oculto es `404`. Quien hizo el pedido siempre ve el suyo. Los comandos de `/commands/run` (`search`, `daily-summary`, `pending`, `status`, `trace`, `export`, `compact`, `learn`, `save-template`) respetan lo mismo. |
| Proyectos | `GET /projects` y `GET /projects/{id}` devuelven los nodos sellados tapados (sin título, agente ni criterios); `404` si todos los nodos de agente están ocultos. `POST /projects/{id}/save-as-template` (y el comando `save-template`): `404` si todo está oculto, `403` si el proyecto mezcla departamentos. `/project-batches`: `404` si todos los proyectos están ocultos, `403` si hay mezcla (no se aplica a medias). |
| Chats | `GET /conversations`, `GET /conversations/{id}/messages`, `/chats/threads` (vista previa y conteos), `/export` y `/compact` omiten los mensajes de agentes privados que la persona no ve; el historial que recibe el modelo también. |
| Eventos en vivo (SSE) | Solo reciben el evento los miembros del departamento y quien hizo el pedido. Los eventos de `connection.*` y de habilidades llevan `office_id` y se sellan igual. `request.received` lleva `office_id` cuando el pedido tiene oficina. |
| Herencia de oficina | Proyectos, rutinas (`/schedules`) y reuniones guardan el `office_id` de la oficina desde la que se crearon ("" = ninguna: la base de cada agente); los pedidos que lanzan salen de esa oficina. `GET /conversations/{id}/messages` y `GET /chats/threads/{key}/messages` aceptan `?office_id=` y el filtro va en la consulta: los mensajes de una oficina privada ajena no salen ni se cuentan. |
| Habilidades | La habilidad trae `office_id` y `office_name`. `POST /skills` acepta `office_id` (vacío o General = toda la empresa); `403` si la persona no es miembro de un departamento privado. `PUT /skills/{id}` con otro `office_id`: `400 office_immutable`. `PUT /agents/{id}/skills/{skillId}` con una habilidad de otro departamento: `400`. Archivos de una habilidad de departamento en `/Offices/<departamento>/Skills/<nombre>/vN`. `POST /skills/import` crea siempre habilidades de toda la empresa. `/learn` crea la habilidad en el departamento del agente de la tarea. |
| Conexiones | La conexión trae `office_id` (y `can_manage` para esa persona); `POST /connections` y `PATCH /connections/{id}` aceptan `office_id`. `400 agent_other_office` al conceder a un agente de otro departamento. `PATCH` que cambia `base_url`, `host`, `port` o `user` sin `connections:manage` y sin reenviar `secret`: `400 credential_required`. Quitar `read_only` requiere `connections:manage` (`403`). La segunda aprobación de un permiso de escritura también la puede dar el responsable del departamento; la primera, conceder escritura y reanudar tras el freno siguen siendo de admin. |
| Memoria | Los documentos tienen `scope: org\|agent\|office` y `office_id`. Sin cambio de rutas; un agente recuerda `org`, lo suyo y lo de su departamento. |
| Aprobaciones | Cada aprobación (`GET /approvals`, bandeja, `/away-summary`, móvil) trae `can_decide` para esa persona. Decide el responsable del departamento sin `approvals:decide`; quien hizo el pedido la ve pero no decide. `POST /approvals/{id}/remember` con alcance de cualquier agente requiere `approvals:decide`. En el outbox, aprobar o rechazar decide antes de enviar, editar un correo con un voto ya dado devuelve `409 partially_approved` y la lista se filtra por departamento. Cancelar un proyecto retira sus aprobaciones pendientes. Las aprobaciones de un departamento privado no se envían a correos, Slack ni Teams de la empresa. |


## 46. Compartir entre departamentos (D4)

Un departamento comparte un archivo o una carpeta con otro, en solo lectura; decide un responsable del departamento dueño (si no tiene, cualquier miembro; si quien pide puede decidir, nace activo). No usa la bandeja de aprobaciones. Migración `821_drive_office_shares` (bajada en `backend/migrations/down/`). Reglas: `equipos-oficinas.md`, "D4 hecha".

Tipo `Share`: `{ id, path, kind: "file"|"folder", name, owner_office_id, target_office_id, status: "pending"|"active"|"rejected"|"revoked", requested_by, requested_at, decided_by?, decided_at?, can_decide, can_revoke }`.

| Ruta | Cambio de API |
|---|---|
| `POST /drive/shares` | Cuerpo `{ path, target_office_id }` -> `201 Share`. Exige `edit` sobre `path`. Errores: `404` sin acceso o destino desconocido; `403 read_only_folder` con solo lectura; `400 not_in_office` si `path` no está estrictamente dentro de `/Offices/<o>/`; `400 same_office`; `400 general_office`; `409 already_shared` si ya hay uno `pending` o `active` para el mismo `path` y destino. |
| `GET /drive/shares?office=<id>&dir=out\|in[&status=...]` | `out`: los pedidos que salen de `office` (solo sus miembros). `in`: los **activos** que llegan a `office` (solo sus miembros). Quien no es miembro recibe `404`. |
| `GET /drive/shares?path=<p>` | Los `pending` y `active` de ese archivo o carpeta (panel "Quién puede verlo"). Exige `read` sobre `path`. |
| `POST /drive/shares/{id}/decision` | Cuerpo `{ decision: "approve"\|"reject" }` -> `200 Share`. `403 not_decider`; `404` si la persona no es miembro del dueño; `409 not_pending`. |
| `DELETE /drive/shares/{id}` | `204`; lo pueden hacer quien lo pidió y quienes deciden. El compartido pasa a `revoked`. |

Acceso: un miembro del departamento destino de un compartido `active` tiene `read` sobre `path` y todo lo que cuelga de él, nunca `edit`; un agente de ese departamento lo lee recortado por la persona por la que trabaja (`personLimit`), sin escritura. Rechazar o revocar quita el acceso en la siguiente petición. Las etiquetas de archivo `enviado` y `borrador` las pone la persona; una versión nueva escrita por un agente quita `enviado` (como `revisado`).

## 47. Te necesitan (F5)

Una sola lista con lo que espera a la persona que mira y que ella puede resolver. Solo lectura: cada acción sigue en la ruta de su pantalla. Diseño y reglas: [needs-you.md](needs-you.md). Código: `backend/internal/needsyou`, `backend/internal/api/needs_you.go`. Sin migración.

| Método | Ruta | Permiso | Notas |
|---|---|---|---|
| GET | `/needs-you?limit=` | `activity:read` (cada fuente exige el suyo) | `{items: Item[], total, counts: {approval?, question?, suggestion?, trust?}, truncated?, unavailable?}`. `Item = {kind, id, title, detail?, agent_id?, agent_name?, office_id?, office_name?, created_at, risk?, double?, urgency (high\|normal\|low), target, direct, action?, project_name?, signal?, params?, options?, proposal_kind?, from_level?, to_level?}`. Orden: urgencia y luego la más antigua. `limit` 1..500 (defecto 200) corta `items`, no los conteos. `400` si no es un número positivo |
| GET | `/needs-you/count` | igual | Lo mismo sin `items` (contador del menú) |

Un principal que no es persona (agente, token, sistema) recibe la lista vacía. Una fuente que no se pudo leer se omite y se nombra en `unavailable`.

## 48. Objetivos de la empresa (F1)

Detalle en [goals.md](goals.md). `requests:read` para leer, `requests:create` para escribir; el servicio aplica el resto (objetivo de empresa: `org:manage`; de departamento: admin o su responsable; sellado D3 al leer).

- `GET /goals[?include_archived=1]` → `{goals: Goal[], max_active: 10}`.
- `POST /goals` `{title, description?, period?, due_date?: "AAAA-MM-DD", office_id?}` → 201 `Goal`; 403 sin permiso; 409 con 10 activos; 400 por textos (título 1..120, descripción ≤ 280, periodo ≤ 40) o si parecen instrucciones.
- `GET /goals/{id}` → `{goal, requests: [{id, text, status, report_id, created_at}], projects: [{id, name, status}]}` (solo el trabajo que la persona ve); 404 si no existe o no lo ve.
- `PATCH /goals/{id}` `{title?, description?, period?, due_date? ("" la quita), status?: active|achieved|archived}` → 200 `Goal`.
- `Goal = {id, office_id?, office_name?, title, description, status, period?, due_date?, created_by, created_at, updated_at}`.
- Enlace (opcional, aditivo): `goal_id` en `POST /requests`, `POST /messages`, `POST /projects/draft`, `POST /projects/from-template` (400 si es de otra organización, no visible o no activo; no se crea nada).
- Lectura (aditivo, omitido sin objetivo): `goal: {id, title, status, office_name?}` en `GET /reports`, `GET /reports/{id}`, `GET /requests/{id}`; `goal_id` en pedidos y resúmenes de proyecto. Un objetivo que la persona no ve no aparece.
- Evento `goal.changed` `{goal}`; auditoría `goal.created` / `goal.updated`.

## 49. Vigilante de trabajo atascado (F6)

Detalle y garantías en `watchdog.md`. Sin migración: el umbral vive en `signals.stalled_work` de `GET/PUT /settings/initiative`.

| Método y ruta | Permiso | Qué hace |
|---|---|---|
| `GET /stalled-work` | `tasks:read` | Tareas atascadas que la persona ve (D3): `[{task_id, request_id, agent_id, title, status, kind, project, last_progress, minutes, episode}]` |
| `POST /stalled-work/scan` | `org:manage` | Barrido ahora: `{results: [{...tarea, announced, raised, reason?, initiative_id?}], raised}`; auditado `watchdog.scanned` |
| `GET /tasks/{id}/stall` | `tasks:read` | `{task, stalled, stall?, reassign_candidates[], cancel_cascade[], hidden_cascade}`; candidatos y cascada limitados a lo que la persona ve |
| `POST /tasks/{id}/stall/retry` | `requests:create` | `202 {task, action, status}` con `status` `applied` \| `requested` \| `resumed` \| `reopened` \| `finished` |
| `POST /tasks/{id}/stall/reassign` | `tasks:manage` | `{agent_id}`: mismo departamento y mismo rol; `400` si no puede tomarla o si la persona no ve su trabajo |
| `POST /tasks/{id}/stall/cancel` | `tasks:manage` | `{confirm_task_ids}` = exactamente `cancel_cascade`; `202 {…, cancelled[]}`. `409 cascade_changed` (con `cancel_cascade` nueva) si la lista cambió; `409 cascade_hidden` si detendría trabajo de un departamento que la persona no ve |

Errores comunes: `404` si la tarea no existe o es de un departamento privado ajeno; `409 not_stalled` si ya no está atascada (avanzó, espera a una persona o alguien la está recuperando); `409 already_recovering`; `409 execution_blocked (código)` si el kill-switch, la pausa o el modo solo lectura frenan al agente; `403` para un actor que no es persona. `POST /initiatives/{id}/accept` de una sugerencia `stalled_task` reintenta la tarea (`request_id` = el pedido de la tarea).

## 50. Plantillas de oficina (F3)

Detalle en [office-templates.md](office-templates.md). Guardar un departamento (o la empresa) como archivo `aiw.office-template` (`format_version: 1`) y llevarlo a otra organización con la vista previa e instalación de los equipos listos (§ F2, `team-catalog.md`).

| Método y ruta | Permiso | Qué hace |
|---|---|---|
| `GET /office-templates/export?office_id=<id>` | `agents:read` + gestionar ese departamento (admin o responsable) y verlo | `{file_name, template, left_out[]}`; un departamento privado ajeno responde 404 (también a un admin); `general` exige admin |
| `GET /office-templates/export?scope=company` | `agents:read` + admin | La empresa: General y los departamentos que el admin ve (los privados de los que no es miembro quedan fuera) |
| `POST /office-templates/import` | `agents:write` | Cuerpo = el archivo (JSON, ≤ 3 MB). 201 con la vista previa (200 si ese mismo contenido ya estaba); 400 `template_invalid` (campo desconocido, formato o versión, topes, rol/tono/plantilla desconocidos, secreto, correo o texto con forma de instrucciones, habilidad inválida); 413 `file_too_large`; 409 con 30 plantillas guardadas |
| `GET /office-templates` | `agents:read` | Tarjetas de "Tus plantillas": `[{id, name, kind, for, solves, departments[], agents, skills, workflows, goals, new_count, existing_count}]` |
| `GET /office-templates/{id}?office_id=` | `agents:read` | Vista previa: `{id, name, kind, departments: [{key, name, destination: {office_id, office_name, matched}, agents[], new_count, existing_count, skills}], skills[], workflows[], schedules[], goals[], new_count, existing_count, can_install, blocked_reason}`; los elementos son `{name, status: new\|existing\|active\|archived, detail?}` |
| `POST /office-templates/{id}/install` `{office_id?}` | `agents:write` + gestionar el destino | `{created[], skills[], workflows[], schedules, goals[], skipped[], preview}`; 201 si creó algo, 200 si ya estaba todo; 409 oficina llena o `plan_limit` antes de contratar a nadie; 404 destino oculto |
| `DELETE /office-templates/{id}` | `agents:write` | 204 |

Auditoría: `office_template.exported`, `office_template.imported`, `office_template.installed`, `office_template.deleted` (solo recuentos y destino, nunca el contenido), además de las de cada pieza creada (`agent.created_from_template`, `skill.imported`, `template.created`, `schedule.created`, `goal.created`).

## 51. Historial de la configuración del agente (F4)

Detalle y reglas en [agent-history.md](agent-history.md). Migración `827_agent_config_versions.sql`. Todas las rutas
responden `404` para el agente de un departamento privado si la persona no es miembro (D3), igual que si no existiera.

| Método y ruta | Permiso | Qué hace |
|---|---|---|
| `GET /agents/{id}/versions[?limit=N]` | `agents:read` | `{agent_id, current, keep, can_restore, versions: [{version, created_at, actor, actor_kind: person\|system, actor_name?, source, fields[], restored_from?}]}`, la más nueva primero. Un agente sin historial recibe primero su versión `baseline` |
| `GET /agents/{id}/versions/{v}` | `agents:read` | `{version: {…, config}, previous?, changes: [{field, from?, to?, secret?}]}` contra la versión anterior; un campo secreto solo dice `secret: true` |
| `GET /agents/{id}/versions/{v}/restore` | `agents:read` | Vista previa, no cambia nada: `{version, apply: Step[], skip: Step[], can_restore}` |
| `POST /agents/{id}/versions/{v}/restore` | `agents:write` | Restaura como versión NUEVA: `{from, version?, applied: Step[], skipped: Step[], unchanged}` |

`Step = {field, op?, category?, skill?: {id, name}, autonomy?, budget_usd?, reason?, detail?}`. Motivos estables de
`skip`: `autonomy_earned`, `permissions_freer`, `skill_unavailable`, `budget_above_ceiling`, `tools_freer`, `control`,
`structural`, `access`, `secret`, `not_allowed`, `unavailable`, `failed`. Errores: `400` versión no numérica, `403` un
agente o el sistema (o un rol sin `agents:write`), `404` versión inexistente o fuera de la retención. Cada campo se
aplica con el servicio y el permiso de siempre (presupuesto `approvals:decide`, puesto `org:manage`, nivel y
excepciones: admin, owner o responsable del equipo); lo que la persona no puede cambiar vuelve en `skipped` con
`not_allowed`. Auditoría `agent.config_restored` `{restored_from, version?, applied[], skipped[], unchanged}`.

## 52. Comentarios anclados a un pasaje (F7)

Detalle y garantías en `anchored-comments.md`. Migración 828 (`file_comments`). Todo corre como persona y comprueba primero su nivel sobre la carpeta del archivo (sellado D3: un archivo de un departamento privado responde `404`, también sus comentarios).

| Método y ruta | Permiso | Qué hace |
|---|---|---|
| `GET /drive/files/{id}/comments[?version=n]` | `files:read` | `{comments: View[], version, current_version}`; cada comentario con ancla trae `location: {status: intact\|moved\|lost, start, end}` calculado contra esa versión (por defecto la actual) |
| `POST /drive/files/{id}/comments` | `artifacts:comment` | `{body (1..4000), quote?, version?, parent_id?}` → 201 `Comment`. Con `quote`: ancla al pasaje de `version` (el texto debe contenerlo: `400 anchor_not_in_text`); con `parent_id`: respuesta; sin ninguno: nota sobre todo el archivo |
| `PATCH /drive/files/{id}/comments/{cid}` | `artifacts:comment` | `{resolved}` → 200 `Comment` (solo comentarios raíz) |
| `POST /drive/files/{id}/comments/{cid}/request-change` | `artifacts:comment` + `conversations:post` | `{agent_id, lang?: es\|en\|pt}` → 200 `Comment` con `change`. Exige poder **editar** la carpeta (`403 read_only_folder`) y poder usar al agente. `409 anchor_lost` si el pasaje ya no existe, `409 change_already_requested`, `409 already_resolved`, `400 no_anchor` |

`Comment = {id, file_id, parent_id?, anchor?: {quote, prefix, suffix, version, start, end}, author: {kind, id}, body, resolved, resolved_by?: "person:<id>" \| "agent:<id>", resolved_version?, resolved_at?, change?: {agent_id, base_version, requested_by, requested_at, turn_id}, created_at}`.

Errores de archivo: los del drive (`404 not_found`, `403 read_only_folder`). Auditoría `file.comment_added`, `file.comment_resolved`, `file.comment_change_requested` (solo metadatos, nunca el texto). El pedido al agente es un mensaje de chat normal (`POST /messages` por dentro, con el archivo adjunto): mismos permisos, aprobaciones, presupuesto y auditoría que "Pedir un cambio".

## 53. Probar una habilidad con un caso (F8)

Detalle y garantías en `skills.md`, sección "Probar una habilidad". Migración 829 (`skill_test_cases`, `skill_test_runs`).

| Método y ruta | Permiso | Qué hace |
|---|---|---|
| `GET /skills/{id}/tests` | `skills:read` | `{cases[], runs[] (últimas 30), last_by_version[{version, at, status, used_skill, case_id, run_id}], limits{cases, title, prompt, expect}}` |
| `GET /skills/{id}/tests/candidates` | `skills:read` | Agentes que pueden usar la habilidad (asignada o por defecto de su rol, en cualquier estado) y que la persona puede usar: `[{id, name, role, title}]` |
| `POST /skills/{id}/tests/cases` · `PUT …/cases/{caseId}` | `skills:write` | `{title?, prompt, expect?}`; `201`/`200` con el caso. `409 too_many_cases` (máx. 10), `400 case_prompt_required` / `case_prompt_too_long` (2000) / `case_expect_too_long` (1000) / `case_title_too_long` (120). Habilidad de departamento: solo su responsable o un administrador (`403 office_forbidden`) |
| `DELETE /skills/{id}/tests/cases/{caseId}` | `skills:write` | `204`; el historial de sus pruebas se conserva |
| `POST /skills/{id}/tests/estimate` | `skills:review` | `{case_id, agent_id, version?, compare?}` -> `{runs, versions[], estimate_usd, per_run_usd[]}`: el peor caso de las llamadas, antes de gastar nada |
| `POST /skills/{id}/tests/run` | `skills:review` | Mismo cuerpo -> `{runs: [...]}`. `version` 0 = la última (borrador, en revisión o activa); `compare` añade la versión activa sobre el mismo caso (`pair_id` común). Una prueba que no pudo ocurrir (presupuesto, interruptor de emergencia, runtime) es una ejecución `status: "failed"` con `fail_code` (`budget_exceeded:<alcance>`, `blocked:<código>`, `runtime_unavailable`, `provider_no_balance`, `empty_answer`) |
| `GET /skills/{id}/tests/cases/{caseId}/runs` | `skills:read` | Historial del caso, el más reciente primero |

Una ejecución lleva `version`, `active`, `agent_id`, `output`, `used_skill` (cargó el texto completo), `blocked[]` (`herramienta.acción` pedidas y no ejecutadas), `estimate_usd`, `cost_usd`, tokens, `duration_ms`. Errores comunes: `404` si la habilidad no existe, es de otra organización o de un departamento privado ajeno; `400 agent_not_eligible`; `403 humans_only` para un actor que no es persona; `403` si la persona no puede usar al agente (departamento privado).

## 54. Archivos que se entienden

Plan en `docs/superpowers/plans/2026-11-22-archivos-claros.md`; la pantalla en `drive.md`, sección "La pantalla de Archivos". Sin rutas nuevas ni migración.

| Método y ruta | Permiso | Qué cambia |
|---|---|---|
| `GET /drive/list?path=` | `files:read` | Añade `access: "edit" \| "read"`: lo que la persona puede hacer en la carpeta listada (crear carpetas, subir, renombrar, mover). Es su nivel en el drive (`PersonAccess`: miembro edita su departamento, un no miembro lee uno abierto, `/Offices` y `/` son de lectura) combinado con `files:write` de su rol (un `viewer` siempre lee). Un departamento sellado sigue siendo `404` para quien no es miembro |

Renombrar una carpeta es `POST /drive/folders/{id}/move` al mismo padre con otro nombre; renombrar un archivo, `POST /drive/files/{id}/move` (la extensión no cambia: `400 extension_change`). Las carpetas propias del sistema (raíces, la de cada departamento, proyecto, cliente enlazado o agente) responden `400 protected_folder`.

## 55. Puestos dentro del departamento

Detalle en `positions.md`. Migración 830 (`office_positions`, `agent_positions`). Todas piden `agents:read`; cambiar exige
ser admin/owner o responsable del departamento (`403 forbidden`; un actor que no es persona: `403 humans_only`). Un
departamento privado, o un agente suyo, responde `404` a quien no es miembro (administradores incluidos). Errores:
`{code, error, details?}`.

| Método y ruta | Qué hace |
|---|---|
| `GET /offices/{id}/positions` | `{office{id, name, folder_path}, can_manage, positions[], agents[{id, name, position_id}], skills[{id, name, description, office_id}], bounds{office_folder, shared, shared_in[]}}`. Un puesto: `{id, office_id, name, reports_to, skills[], library[{path, level: read\|edit\|none}], template, capacity, suggested_specialty, autonomy_ceiling, spend_cap_usd, default_level, default_tone, occupants[], created_by, created_at, updated_by, updated_at}` (ver `positions.md`, «Lugares y límites») |
| `GET /offices/{id}/positions/templates` | `{templates[{key: manager\|assistant\|specialist, reports_to, proposal{skills, library}}]}` (las de subordinado ya recortadas al gerente) |
| `POST /offices/{id}/positions` | `{name, reports_to?, skills?, library?, template?, capacity?, suggested_specialty?, autonomy_ceiling?, spend_cap_usd?, default_level?, default_tone?}` → `201` puesto. Errores propios: `capacity_invalid`, `specialty_invalid`, `ceiling_invalid`, `spend_cap_invalid`, `default_level_invalid`, `default_level_above_ceiling`, `tone_invalid` (`400`) |
| `PUT /offices/{id}/positions/{pid}` | `{name, reports_to, skills, library, dry_run?}` → `{position, impact{changed[{position_id, name, skills_removed[], folders[{path, from, to}]}]}, dry_run}`. Sin `dry_run` aplica el recorte a los subordinados en la misma transacción |
| `DELETE /offices/{id}/positions/{pid}` | `{ok: true}`; los subordinados pasan a reportar a su superior, quien lo ocupaba queda sin puesto |
| `GET /agents/{id}/position` | `{position \| null, office_id, office_name, can_manage, positions[]}` |
| `PUT /agents/{id}/position` | `{position_id}` (vacío = quitar) → igual que `GET`. `400 position_other_office`; `409 position_full` si el puesto no tiene lugar libre |
| `DELETE /agents/{id}/position` | Quita el puesto → igual que `GET` |

Códigos `400`: `name_required`, `name_too_long`, `template_invalid`, `too_many` (30 por departamento), `too_many_skills`,
`too_many_folders`, `reports_to_invalid`, `cycle`, `skill_invalid` (no existe o es de otro departamento),
`folder_invalid`, `folder_outside` (fuera del departamento, `/Shared` y lo compartido hacia él), `folder_level_invalid`
(Editar en algo compartido), `exceeds_superior` (`details{skills[], folders[{path, level}]}`), `position_other_office`;
`409 name_taken`. Cambios aditivos en rutas existentes: `GET /agents/{id}/skills` añade `via: "position"` y
`position_name` y ordena directas > puesto > oficio; `GET /agents/{id}/folder-access` añade `source: "position"` y
`position` (nombre); el historial (sección 51) añade el campo `position`.

## 57. Agentes en varias oficinas y contratar con oficina

Diseño: `docs/superpowers/specs/2026-11-23-oficinas-agentes-habilidades-design.md` (§5, §7). Migración 832 (`agent_offices`).
Todas piden `agents:read`; quién puede qué lo decide el modelo de oficinas. Un agente tiene **una oficina base** (la de
`GET /agents/{id}/access`, la misma que usan el directorio, los puestos y el organigrama) y puede trabajar también en otras:
la concede quien lleva la oficina base (o un admin) y la acepta quien lleva la otra (un admin que lleva las dos la deja
aceptada al momento). Con la oficina aceptada, sus miembros pueden pedirle trabajo (`rights.use`), nunca editarlo.
**Interruptor `MULTI_OFFICE_AGENTS`** (apagado por defecto): mientras no exista el aislamiento de memoria y archivos por
pedido, conceder y aceptar responden `403` y las filas guardadas no dan acceso; `GET` y `DELETE` siguen funcionando.

Vista (respuesta de todas las rutas): `{agent_id, base_office{id, name}, offices[{office_id, name, status: pending|accepted,
granted_by, accepted_by?, can_accept, can_remove}], enabled}`. `base_office` va vacío (`{id:"",name:""}`) para quien usa al
agente por otra oficina pero no puede ver la oficina base privada; `offices[]` no nombra una oficina privada a quien no puede
entrar en ella (salvo a quien lleva la oficina base).

| Método y ruta | Qué hace |
|---|---|
| `GET /agents/{id}/offices` | La vista. `404` si no ve al agente |
| `POST /agents/{id}/offices` `{office_id}` | Concede: queda `pending` (o `accepted` si quien lo hace lleva también esa oficina). Repetirlo no cambia nada. `403` si no lleva la oficina base o la bandera está apagada; `400` si es la oficina base o un agente personal; `404` oficina o agente inexistente |
| `POST /agents/{id}/offices/{officeID}/accept` | Acepta: quien lleva esa oficina o un admin. Repetirlo no cambia nada. `404` si no se le ofreció; `403` si no la lleva |
| `DELETE /agents/{id}/offices/{officeID}` | Quita (o rechaza) al instante: quien lleva la oficina base, quien lleva esa oficina o un admin. Quitar lo que no está no es error |

Auditoría: `agent.office_granted`, `agent.office_accepted`, `agent.office_removed` (`entity_id` = agente; `details.office_id`).
Cambio aditivo: cada agente de `GET /org/chart` (`members[]` y `unassigned[]`) trae `office_id` y `office_name` (oficina base;
un agente sin puesto en el organigrama dice `general`, no "sin oficina").

**Contratar con oficina.** `POST /agents/from-template` acepta además, todos opcionales:
`{office_id, position_id, skills: [skillId], visibility: private|office|people|directory, shares: [{user_id, level: chat|edit}]}`.
Sin ninguno, igual que antes (General). Todo se valida **antes** de crear nada y se aplica como una sola operación: oficina
(el agente pasa a ese departamento y la oficina es su dueña), puesto, habilidades directas (máx. 30) y acceso; si un paso falla
el agente se borra, sin auditoría ni evento, y se devuelve el error. `office_id` es obligatorio si se manda `position_id`
(General no tiene puestos). Errores: `403` quien no lleva esa oficina (ni es admin), `404` oficina inexistente o privada de
la que no es miembro, o puesto/habilidad inexistente, `400` visibilidad o personas inválidas, puesto de otra oficina
(`position_other_office`) o habilidad de otro departamento (`other_department`). Respuesta: `201 {agent, template_id}`.

| Método y ruta | Qué hace |
|---|---|
| `GET /role-templates/{id}/suggested-skills?office_id=&position_id=` | `{template_id, office_id, skills[{id, name, description, office_id, via: position\|role, position_name, servable}], position?{id, name}}`: lo que el puesto (primero) y la plantilla sugieren, solo habilidades que valen en esa oficina y que la persona ve. Sin `office_id` = General (no admite `position_id`: `400`). `404` plantilla o puesto inexistente |

## 56. Errores claros

Un error nunca llega a la persona como texto de código. Contrato:

- **500**: `{"error":"internal","code":"internal","message":"<frase segura>","ref":"<8 hex>"}`. El detalle completo (BD, wrapping, rutas) va solo al log, junto con el mismo `ref` (`internalFail` en `api/router.go`; también lo usan `driveFail` y `meetingsFail`). Nunca se devuelve `err.Error()` en un 500.
- **400 de JSON mal formado**: `{"error":"La solicitud no tiene un formato válido","code":"bad_request","message":...}`, sin el texto del decoder (que queda en el log a nivel debug). Sigue siendo `domain.ErrInvalid` (y `io.EOF` para un cuerpo vacío).
- Los códigos estables existentes no cambian.

## 57. Ayudantes temporales (aditivo; `HELPERS_ENABLED`, apagado por defecto)

Un **ayudante** es una parte de un pedido; su responsable es siempre un empleado (`docs/superpowers/specs/2026-11-23-ayudantes-temporales-design.md`). Con la bandera apagada todo lo de esta sección responde **404** y no cambia ninguna otra respuesta.

| Ruta | Cuerpo | Respuesta |
|---|---|---|
| `POST /requests/{id}/helpers` | `{count, cap_usd}` | `200 {group}`: acepta la propuesta |
| `POST /requests/{id}/helpers/decline` | `{}` (o vacío) | `200 {group}`: el pedido sigue con su plan normal |
| `POST /requests/{id}/helpers/stop` | `{part?}` | `200 {group}`: detiene una parte que no empezó, o todo lo que falta |
| `POST /requests/{id}/helpers/retry` | `{part}` | `200 {group}`: repite una parte fallada o detenida |

- Permiso `conversations:write` (un viewer recibe 403) **y** poder pedirle trabajo al responsable (la regla del chat: `Rights.Use` de la oficina; si no, el error `errAgentNotUsable`). Un pedido de otra empresa, uno cuyo trabajo la persona no ve (oficina privada) y uno sin propuesta son **404**.
- Aceptar es **idempotente**: un grupo ya lanzado devuelve `200` con el mismo grupo y no crea nada. Errores: `409` si la propuesta fue rechazada (y para `stop`/`retry` antes de lanzar); `400` si `count < 2`, `count` supera `max_count` (o las partes), `cap_usd` es menor que la estimación mínima o **mayor que el saldo/tope que ya aplica** (presupuesto de la organización y tope del pedido); el error de límite del plan (`code:"plan_limit"`, `limit_kind:"helper_parts"`) si el plan ya no permite tantas partes. Con menos `count` que partes, partes vecinas se juntan.
- `cap_usd` es un **tope duro** del grupo: al alcanzarlo se detienen las partes que faltan y el responsable entrega lo que haya diciendo qué falta.
- `GET /requests/{id}` suma `helper_group` (ausente sin grupo o con la bandera apagada): `{id, request_id, owner_agent_id, mode: "position"|"free", count, max_count, parallel, parts: [{index, label, task_id, status: pending|running|done|failed|stopped}], estimate: {min_usd, max_usd}, cap_usd, spent_usd, status: proposed|running|joining|done|stopped|failed|declined, accepted_by, union_task_id, stop_reason: user|cap, created_at, finished_at}`. Las tareas llevan `helper: {group_id, index, total, label}` (`index 0` = uniones del responsable).
- `POST /messages` acepta `"helpers": true` (solo `conversation:"office"`, si no `400`; con la bandera apagada `404`): ver `chat-routing.md` sección 15.
- `GET /auth/config` suma `helpers_enabled` (bool, siempre presente) para que el frontend muestre u oculte todo. El `hello` del WebSocket suma `helpers_enabled` y `helper_groups` (`03-eventos-realtime.md` sección 10).
- `GET /needs-you` suma el `kind: "helpers"` (una propuesta abierta de un pedido que la persona hizo y puede aceptar; `Repartir en N ayudantes`, `target: /requests/{id}`, no resoluble en un paso).

Frontend: `lib/errors.ts` (`describeError`, `errorText`, `toastError`) sobre `lib/errorsCore.ts` (clasificación pura: red, timeout, 401/403/404/409/413/415/422/423/429/5xx y el catálogo `CODE_PHRASE` código -> frase `err.c.*` en es/en/pt). Un código desconocido nunca se muestra: cae a la frase de su estado HTTP o a la genérica con "Si se repite, comparte esta referencia: {ref}" (la del backend, o una local registrada en consola). `components/ui/ErrorNote.tsx` pinta el aviso con "Reintentar"; `app/error.tsx`, `app/(app)/error.tsx` y `app/global-error.tsx` son los límites de error de React. `lib/errors.test.mjs` incluye una guarda que falla si reaparece `e.message` / `String(e)` en una pantalla.

## 58. Reorganizaciones: mover un agente y fusionar departamentos (P9)

- `POST /agents/{id}/move` `{to_office, position_id?, responsible_id?, pending?: "cancel"|"finish", dry_run?}`: cambia el agente de departamento. La respuesta (también con `dry_run`) dice qué se va (su configuración), qué se queda (la memoria del departamento viejo y los archivos), el puesto que libera y el que toma (respeta el cupo: `409 position_full`), quién responde antes y después (por defecto el líder del nuevo) y cuántas tareas sin empezar tiene (`pending_tasks`). Con trabajo pendiente y sin `pending:"cancel"` responde `409 pending_work`. Quién puede: la dirección, o quien lidera los dos departamentos. Un agente personal no se mueve (`personal_agent`). Auditado: `agent.moved_office`.
- `POST /offices/{id}/merge` `{into, keep_leaders?, dry_run?}` (solo la dirección): fusiona `{id}` en `into`. La vista previa lista agentes, puestos (con el nombre nuevo si choca), personas y líderes, archivos (carpeta «De {id}»), notas, trabajo ligado al departamento, presupuesto de cada uno (se aplica el de `into`) y si tiene instrucciones (quedan como versión archivada en el historial de `into`). Al aplicar mueve todo, cierra el departamento y lo borra del organigrama. Se puede repetir si se interrumpió. Rechazos: `private_department`, `has_subdepartments`, `same_department`, `too_many`. Auditado: `office.merged`.
- `DELETE /org/departments/{id}?into={destino}`: un departamento con agentes, personas, puestos o trabajo responde `409 destination_required` (con lo que tiene en `details`); con `into` es la misma fusión.
- Renombrar no rompe nada ligado al id: presupuestos (846), puestos, carpetas (por `ref_id`), memoria y notas; la etiqueta de texto de los agentes se reescribe sola.


## 58. Pedir a otro departamento (migración 978; `internal/xreq`, `api/xreq.go`)

Un departamento publica lo que se le puede pedir; otro le hace un pedido con un formulario; llega a su cola; su responsable lo acepta o rechaza; el trabajo lo hacen los agentes, la memoria, los permisos y el presupuesto del departamento que recibe (nunca los de quien pide, y sin persona detrás: actor `xreq:<id>`); solo el resultado vuelve.

- `GET /xrequests/directory`: departamentos con tipos activos (un departamento privado aparece solo si publica). `GET|POST /xrequests/types`, `PUT /xrequests/types/{id}`: los tipos de un departamento (solo su responsable, o la dirección donde ve ese departamento; `404` a quien no puede ver un departamento privado, `403` a quien lo ve y no lo lleva). Un tipo se apaga (`active:false`), no se borra.
- `POST /xrequests {type_id, from_office_id, title, values, attachments:[rutas]}` (`201`): quien pide debe ser miembro de `from_office_id`; los adjuntos se leen como esa persona, deben ser de su departamento (General: fuera de `/Offices`) y su **texto** viaja dentro del pedido (no se comparte ningún archivo). Sin aprobación requerida, el trabajo empieza en el acto.
- `GET /xrequests[?office_id=]`, `GET /xrequests/{id}`: lo que la persona ve como quien pide (ella, los responsables de su departamento, la dirección donde lo ve) o como cola de quien recibe (responsables y, salvo General, miembros). Cualquier otra persona: `404`. `GET /xrequests/{id}/attachments/{n}`: el texto de un adjunto, solo a esos dos lados.
- `POST /xrequests/{id}/decision {decision: approve|reject, reason}` (el responsable que recibe; rechazar pide motivo), `POST /xrequests/{id}/cancel` (quien pidió, mientras esté `sent`).
- Estados: `sent`, `accepted`, `running`, `delivered`, `rejected`, `failed`, `cancelled`. El resultado (`result_text`) vuelve al pedido y, si el departamento tiene carpeta, como archivo en `/Offices/<depto>/Respuestas de otros departamentos/` (`result_path`, solo para quien pide). El avance se sincroniza al leer y cada 20 s.
- `GET /needs-you` suma `kind:"xreq"` (pedidos `sent` que la persona responde). Auditoría: `xreq.type_created|type_updated|sent|accepted|rejected|cancelled|started|delivered|failed` (solo metadatos).
