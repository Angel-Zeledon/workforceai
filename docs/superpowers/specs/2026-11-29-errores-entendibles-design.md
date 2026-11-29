# Todo error con un equivalente que el cliente entiende (2026-11-29)

Pedido del dueño: "TODO error debería tener un equivalente que manejemos y que el cliente entienda". Caso real: la clave
de OpenAI de la plataforma caducó (401 `expired_secret_key`) y el cliente vio
`agent-runtime no disponible (run-task): runtime /v1/run-task: status 502: {"detail":{"code":"all_providers_failed",...`.

## Raíz
El motivo de un fallo viaja como TEXTO (Python `str(exc)` → cuerpo HTTP → Go `err.Error()` → dato guardado → pantalla).
Las respuestas de la API ya se traducen (`errorsCore.ts`, `internalFail`), pero los datos no. Solo `provider_no_balance`
y `call_budget_exceeded` tienen código de punta a punta.

## Regla
1. Un fallo se describe con un **código estable** y parámetros, nunca con el texto de una excepción.
2. El texto técnico va solo al registro del servidor, con una referencia (`ref`) que soporte puede buscar.
3. Lo que una persona ve sale de un catálogo traducido (es/en/pt) a partir del código: qué pasa y qué hacer.
4. Un código desconocido se muestra como el genérico "No se pudo completar. Referencia X", nunca la clave ni el texto.
5. Lo permanente (clave, saldo, política, modelo) **detiene** la tarea (bloqueada) con un solo aviso por pedido; no se
   reintenta ni crea sugerencias. Lo pasajero se reintenta y, agotado, falla con su frase.

## Contrato de códigos (runtime → backend → pantalla)
`detail` del runtime siempre es `{code, message, key_source, providers_tried, retry_after_s?}`; nunca un string.
`key_source`: `platform` (clave del servidor), `own` (clave propia de la empresa, "Tu propio LLM"), `""` sin saber.

| código | qué es | trato |
|---|---|---|
| `provider_auth` | clave inválida, caducada o revocada (401/403) | detiene; aviso; no reintenta |
| `provider_no_balance` | sin saldo o cuota | detiene (ya existe) |
| `provider_model_not_found` | el modelo configurado no existe o no está permitido | detiene |
| `no_allowed_provider` | la política no permite ningún proveedor configurado | detiene |
| `provider_rate_limited` | límite de uso por minuto | reintenta con `retry_after_s`; agotado: falla |
| `provider_unavailable` | proveedor caído, sobrecargado o red | reintenta; agotado: falla |
| `provider_content_blocked` | el proveedor rechazó el contenido | falla, no reintenta |
| `model_timeout` | se acabó el tiempo de la llamada | reintenta; agotado: falla |
| `model_bad_output` | respuesta vacía o no válida tras reintentar | falla |
| `call_budget_exceeded` | tope de gasto de la llamada | detiene (ya existe) |
| `runtime_unavailable` | el servicio de agentes no responde (lo decide Go) | reintenta; agotado: falla |
| `internal` | cualquier otro | falla con frase genérica y `ref` |

Con `key_source=platform`, un fallo de clave, saldo o modelo es nuestro: el cliente lee "El servicio de IA no está
disponible por un problema de nuestra parte; ya estamos avisados" y el servidor registra `platform_llm_failed` (ERROR)
para el operador. Con `own`: "La clave de tu proveedor de IA dejó de funcionar: revísala en Ajustes → Modelo de IA".

## Dónde se aplica
- Runtime: clasificar las llamadas reales (hoy `classify_error` solo se usa al probar una clave); `main.py` nunca
  devuelve `engine error: <exc>`; una clave propia ilegible no cae a la de la plataforma (fail closed).
- Backend: un catálogo (`application/failure.go`) `Classify(err) Failure{Code, Retryable, Stops, KeySource, Ref}` y
  frases es/en; `failTask`, `failRequest`, `stopTask`, `reportError`, `task.failed`, `TaskFailed` (sugerencias),
  away-summary, chat del pedido, `noteTask`, trazas y planificador guardan código + frase, nunca `err.Error()`.
- Pantalla: un traductor de motivos por código para los campos de datos; los textos antiguos que parecen técnicos se
  sustituyen por la frase genérica; claves `err.c.*`/`reason.*` para todos los códigos.
- Guardas: un test inyecta un fallo del runtime con cuerpo crudo y comprueba que ninguna superficie lo contiene; un test
  del catálogo exige frase para cada código en es/en/pt.

## Fuera de alcance ahora
Textos generados por el modelo (resúmenes, informes): no son errores. Auditoría de administración: guarda el código y
la `ref`; el detalle crudo queda en el log.
