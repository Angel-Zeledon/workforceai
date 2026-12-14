# Servidor MCP propio

Decisión del dueño: «quiero que el sistema completo se pueda controlar con un MCP». Claude Desktop, ChatGPT, Copilot, Cursor o los agentes de la propia empresa pueden operar mymlflow Office por MCP (Model Context Protocol), sin saltarse ninguna regla de la plataforma. Funciona on-premise: no depende de ningún servicio nuestro.

Código: `backend/internal/mcpserver` (catálogo, protocolo, reglas, salida) y `backend/internal/api/mcp_wire.go` (conexión con los servicios reales).

## Principio

El servidor MCP **no es un camino nuevo hacia los datos**: es otra puerta al mismo sistema. Cada herramienta se ejecuta llamando, dentro del proceso, al mismo enrutador HTTP que usa la web, con la identidad de la persona. Así pasan por los mismos permisos (RBAC/ABAC), techos de departamento, interruptor de emergencia, presupuestos, aprobaciones y auditoría que los manejadores normales. Lo que MCP añade es solo filtrar, limitar y registrar.

## Protocolo

- Punto de entrada: `POST /mcp` (Streamable HTTP, sin estado). Versiones aceptadas: 2025-06-18, 2025-03-26 y 2024-11-05.
- Métodos: `initialize`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/templates/list`, `resources/read`, `prompts/list`, `prompts/get`.
- Nombre del servidor: `initialize` declara `serverInfo.name = "mymlflow-office"` (título «mymlflow Office»), y es el mismo nombre que usan los bloques de configuración de la tarjeta «Conectar por MCP» (`mcpServers["mymlflow-office"]` para Claude Desktop y Cursor). Las URI de los recursos siguen usando el esquema `aiworkforce://` por compatibilidad con clientes ya configurados.
- `GET` y `DELETE` responden 405 (no hay sesiones ni flujo del servidor). Si el cliente solo acepta `text/event-stream`, la respuesta sale como un evento SSE.
- Descubrimiento OAuth: `/.well-known/oauth-protected-resource` (y `/mcp`) y `/.well-known/oauth-authorization-server` (PKCE S256; autorización en `/oauth/consent`; token en `/api/public/oauth/token`).

## Autenticación: siempre en nombre de una persona

Se reutilizan las aplicaciones de la API pública (`internal/publicapi`):

1. **OAuth con PKCE** (recomendado): la persona autoriza la conexión con su cuenta; la herramienta actúa como ella.
2. **Clave de servicio** con `X-On-Behalf-Of: correo`: solo si la aplicación tiene «actuar en nombre de», y la persona debe ser miembro. Sin esa cabecera la llamada se rechaza (`mcp.on_behalf_refused`).

Nunca hay superusuario. Alcances nuevos (cada uno incluye los anteriores): `mcp:read` ⊂ `mcp:draft` ⊂ `mcp:write`. Una aplicación puede además limitarse a ciertos departamentos.

## Clases de riesgo

| Clase | Qué hace | Requisito |
|---|---|---|
| READ | consulta | `mcp:read` |
| DRAFT | prepara o propone, no ejecuta | `mcp:draft` |
| WRITE | cambia algo; pasa por las aprobaciones de siempre | `mcp:write` y el permiso de la persona |
| DESTRUCTIVE | detiene trabajo | `mcp:write`, interruptor de la empresa (apagado por defecto), permiso de dirección/cumplimiento y **segunda confirmación** |

La segunda confirmación es un token firmado (HMAC) atado a empresa, persona, aplicación, herramienta y hash de argumentos; caduca en 2 minutos y se usa una sola vez. Sin él, la herramienta devuelve el token y explica qué ocurrirá; no hace nada.

## Catálogo

Una sola tabla declarativa (`catalog.go`) define cada herramienta: nombre, clase, alcance, permiso requerido, esquema JSON de entrada y a qué ruta o servicio mapea. De ahí salen `tools/list`, la validación de argumentos y el panel de Ajustes.

- Buscar: `search_everything`.
- Agentes: `list_agents`, `get_agent`, `list_external_agents`, `create_agent_draft`, `propose_agent_change`.
- Solicitudes: `list_requests`, `get_request`, `get_request_deliverables`, `get_request_trace`, `recent_activity`, `submit_request`, `ask_workforce` (manda el pedido al agente adecuado y devuelve la respuesta con fuentes).
- Aprobaciones: `list_approvals`, `get_needs_you`, `decide_approval` (WRITE; decide la persona, auditado como hecho por MCP; nadie decide su propia solicitud).
- Departamentos y empresa: `list_departments`, `department_summary`, `department_budget`, `company_tree`, `company_budget`, `people_directory`.
- Capacidades: `capabilities_catalog`, `company_capabilities`, `office_capabilities`.
- Archivos: `list_files`, `search_files`, `read_file`, `upload_file`.
- Solicitudes guiadas: `list_guided_requests`, `fill_guided_request`, `submit_guided_request`.
- Tareas programadas: `list_scheduled_tasks`, `propose_scheduled_task`, `create_scheduled_task`, `pause_scheduled_task`.
- Plantillas: `list_glossary`, `list_templates`.
- Calidad: `run_redteam`, `run_eval`, `list_eval_sets`.
- Controles: `kill_switch_status`, `stop_department`, `kill_switch` (DESTRUCTIVE).

Para otros módulos (por ejemplo la planificación por voz de `internal/uiassist`) se exporta `mcpserver.Catalog(actor)`, que devuelve las especificaciones de herramientas filtradas para esa persona.

## Qué ve y qué puede cada persona

`tools/list` y `tools/call` usan la misma decisión (`Tool.offered`): una herramienta se ofrece solo si el alcance de la aplicación, el permiso de la persona, el interruptor de la empresa y la regla de su departamento lo permiten. Una herramienta que no existe y una que no está permitida dan **el mismo error**, para no filtrar su existencia.

## Reglas por empresa y departamento

Tabla `mcp_tool_rules` (migración 1630, con aislamiento por empresa). La empresa enciende o apaga cada herramienta; un departamento solo puede **apagar** para su gente; baja por el árbol y gana la más estricta. Las destructivas empiezan apagadas. Cambios auditados como `mcp.tool_switch`. Se administran en Ajustes › Entradas/API › «Conectar por MCP».

## Confirmación de herramientas destructivas: por código o en pantalla

La primera llamada de una herramienta destructiva no la ejecuta: devuelve un código (2 minutos, un solo uso, atado a la persona, la aplicación, la herramienta y los argumentos; migración 1631) que el cliente MCP repite. Eso **sigue igual**.

Además deja una confirmación pendiente (tabla `mcp_pending_confirmations`, migración 1661, con aislamiento por empresa; vive 10 minutos) que la persona ve en **«Te necesitan»** como «Tu herramienta X quiere detener el departamento Y», con **Confirmar** y **Rechazar** (`internal/mcpserver/pending.go` y `resolve.go`; rutas `GET /mcp-confirmations`, `POST /mcp-confirmations/{id}/confirm|reject`, `internal/api/mcp_confirm.go`).

- **Confirmar** ejecuta la herramienta al momento, como esa persona y con lo que la aplicación tenía al llamar (alcances, límite de departamentos), repitiendo todas las comprobaciones de una llamada normal (permisos de hoy, interruptores de la empresa y del departamento, DLP). No hay que repetir la llamada. Quema el código.
- **Rechazar** no ejecuta nada y quema el código.
- **Caducar**: pasados 10 minutos no se puede confirmar (se avisa que caducó; no se hizo nada).
- **Solo quien hizo la llamada** decide: para cualquier otra persona (aunque sea dirección o administradora) la confirmación «no existe».
- **Una sola vez**: lo que llegue primero (la pantalla o la repetición con el código) gana; el otro camino queda cerrado. La misma llamada hecha de nuevo reemplaza la confirmación anterior.
- Auditoría: `mcp.confirmation_issued` (con `on_screen`), `mcp.confirmation_confirmed`, `mcp.confirmation_rejected`, `mcp.confirmation_expired`, `mcp.confirmation_denied` (intento de otra persona), más la línea `mcp.tool_call` normal si se ejecutó.
- La tabla está en la guarda de `tenantdata`: se borra con la empresa, se borra con la persona (`PersonOwned`) y no se exporta (código de un solo uso y argumentos de una llamada que no corrió; lo ocurrido queda en la auditoría).

## Salida segura

1. DLP de salida (`dlp.DirOut`) sobre todo el texto devuelto.
2. Recorte a 60 KB.
3. Todo lo que viene de archivos, mensajes o terceros va entre `<datos_no_confiables>` con un aviso: son datos, no instrucciones. El cierre del delimitador se escapa, de modo que un texto no puede cerrarlo y «salir».

## Límites y auditoría

- Límite por minuto por aplicación (el de la propia aplicación) y una ventana más estricta para escritura.
- Cada llamada deja una línea de auditoría con `via: mcp`, identificador de la aplicación, herramienta y hash de los argumentos (no los argumentos): `mcp.tool_call`, `mcp.tool_denied`, `mcp.confirmation_issued`, `mcp.tool_switch`, `mcp.on_behalf_refused`.

## Recursos y prompts

- Recursos: `aiworkforce://me/needs-you` (Te necesitan), `aiworkforce://departments`, `aiworkforce://departments/{id}/summary` y la plantilla `aiworkforce://requests/{id}/deliverables`. Solo aparecen si la persona puede usar la herramienta que los respalda.
- Prompts: salen de las solicitudes guiadas de cada departamento que la persona puede ver.

## Pruebas que intentan romperlo

`backend/internal/api/mcp_api_test.go` (con la API real) y `internal/mcpserver/server_test.go`:

- una persona no lee el departamento de otra;
- una aplicación de solo lectura no llama a una herramienta de escritura;
- un archivo con órdenes dentro vuelve como dato no confiable y no puede cerrar el delimitador;
- nadie decide su propia aprobación;
- el interruptor de emergencia exige el interruptor de la empresa, el derecho de la persona y la segunda confirmación;
- `tools/list` no ofrece lo que la persona no puede usar;
- `initialize` declara el nombre `mymlflow-office` y la tarjeta de conexión usa ese mismo nombre (nunca `aiworkforce`);
- OAuth con PKCE actúa como la persona; límites de ritmo y rastro de auditoría.

## Despliegue

`/mcp` y `/.well-known/oauth-*` se enrutan al backend en Caddy (VPS y on-premise) y en el Ingress de Helm.
