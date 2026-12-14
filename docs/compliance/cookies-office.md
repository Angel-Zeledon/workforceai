# Inventario de cookies y almacenamiento del navegador de mymlflow Office

Fecha del inventario: 2026-12-14. Revisado leyendo el código (`frontend/src`, `frontend/public/sw.js`, `backend/internal/auth/handlers.go`), no de memoria.
Este documento es la fuente para la página `/legal/cookies` de mymlflow.com.

## Conclusión

- **Todo lo que la app guarda en el navegador es técnico o de preferencia de la persona**: mantiene la sesión, recuerda cosas que la persona eligió (idioma, vista, avisos ya vistos) o hace que la app funcione sin conexión.
- **No hay nada no esencial**: no hay analítica, publicidad, seguimiento, píxeles, mapas de calor, ni scripts de terceros (se buscó `gtag`, `googletagmanager`, `plausible`, `posthog`, `mixpanel`, `sentry`, `hotjar`, `segment`, `matomo`, `fbq`, `clarity` y no hay ninguno en `src` ni `public`). Las tipografías (IBM Plex Sans) van empaquetadas: no se pide nada a Google Fonts.
- **No se pone banner de cookies**: no hace falta consentimiento previo para almacenamiento estrictamente necesario ni para preferencias que la persona activa con su propia acción (Directiva 2002/58/CE art. 5.3 y la guía de las autoridades de protección de datos: exento si es imprescindible para el servicio pedido). Basta informar, y eso se hace en `/legal/cookies`.
- La app **no escribe cookies desde JavaScript** (`document.cookie` no se usa). La única cookie la pone el servidor.
- En on-premise nada de esto sale de la infraestructura de la empresa: el cliente es el responsable y publica su propia página con este inventario (`NEXT_PUBLIC_LEGAL_URL`).

## Cookie (una sola)

| Nombre | Quién la pone | Finalidad | Duración | Atributos | Tipo |
|---|---|---|---|---|---|
| `wfai_refresh` (configurable con `AUTH_COOKIE_NAME`) | Servidor (`/auth/login`, `/auth/refresh`) | Mantener la sesión: contiene el token de renovación, que el JavaScript nunca ve | 30 días por defecto (`RefreshTTL`); se borra al cerrar sesión; en cuenta de prueba la sesión no pasa de las 24 h de la prueba | `HttpOnly`, `Secure` (según despliegue), `SameSite=Strict`, `Path=/api/v1/auth` | Estrictamente necesaria |

## localStorage (persiste hasta que la persona o el navegador lo borre)

| Clave | Finalidad | Contenido | Tipo |
|---|---|---|---|
| `wf.auth.login` | Saber que ya hubo un inicio de sesión en este dispositivo para intentar restaurar la sesión sin parpadeos | `"1"` | Necesaria (sesión) |
| `aiwos.preferences.v1` | Preferencias de la persona (idioma, formato, tema) | JSON de preferencias | Preferencia |
| `wf.audience.<org>` | Último nivel de vista conocido de la organización, para no parpadear al cargar | texto corto | Preferencia |
| `wf.viewAll.<usuario>` | La persona eligió ver todos los departamentos | `"0"`/`"1"` | Preferencia |
| `wf.office.current.<usuario>` | Oficina elegida por la persona | id de oficina | Preferencia |
| `wf.office.view`, `wf.office.3dNotice` | Vista de oficina (3D/plana) y aviso de 3D ya visto | texto corto | Preferencia |
| `aiw.office.activity.collapsed` | Panel de actividad plegado | `"0"`/`"1"` | Preferencia |
| `wf.sidebar.more` | Menú lateral «Más» abierto | `"0"`/`"1"` | Preferencia |
| `wf.home.full` | La persona eligió «Ver la app completa» | `"0"`/`"1"` | Preferencia |
| `aiw.entry.pin.<usuario>` | Agente fijado en el chat `/asistente` | id de agente | Preferencia |
| `aiw.attach.dest.<conversación>` | Carpeta de destino elegida para adjuntos | ruta | Preferencia |
| `wf.sounds.v1` | Ajustes de sonidos de marca | JSON | Preferencia |
| `wf.voice.prefs` | Ajustes de voz | JSON | Preferencia |
| `aiw.away.minHours` | Horas mínimas para el aviso de ausencia | número | Preferencia |
| `wf.hint.<id>` | Avisos de primer uso ya descartados | `"1"` | Preferencia |
| `wf.welcome.v1.<usuario>` | La bienvenida ya se vio | `"1"` | Preferencia |
| `aiw.onboarding.dismissed` | La guía de inicio se descartó | `"1"` | Preferencia |
| `wf.act.<usuario>.<paso>` | Progreso de la lista de primeros pasos | `"1"` | Preferencia |
| `desk.seen` | Preguntas del escritorio ya vistas (hasta 200 ids) | lista de ids | Preferencia |
| `wf.learn.progress.v1`, `wf.learn.exam.<id>` | Progreso y borrador de examen de la capacitación en este navegador | ids y respuestas del borrador | Funcional (se borra el borrador al enviar) |
| `aiw.desks.v1` | Mesas de trabajo abiertas (ver también sessionStorage) | JSON | Funcional |
| Solo en modo demo (`NEXT_PUBLIC_MOCK`): `aiw.mock.*`, `wf.learn.mock.v1` | Datos simulados de la demo sin servidor | JSON | Solo demo, no existe en producción |
| `aiwos.refresh` (heredada) | Ya no se escribe: se borra si existe (el token vive solo en la cookie `HttpOnly`) | — | Eliminada |

## sessionStorage (se borra al cerrar la pestaña)

| Clave | Finalidad | Contenido | Tipo |
|---|---|---|---|
| `wf.trial.account` | Que recargar `/prueba` muestre la misma cuenta de prueba en lugar de crear otra | correo y contraseña **generados** de la cuenta de prueba (no de una persona) y su caducidad | Necesaria |
| `wf.welcome.session` | La bienvenida ya se abrió en esta pestaña | `"1"` | Funcional |
| `wf.dept.landed` | Esta pestaña ya entró en el departamento | `"1"` | Funcional |
| `wf.sound.welcome` | El sonido de bienvenida suena una vez por sesión | `"1"` | Preferencia |
| `aiw.desks.v1` | Mesas abiertas en esta pestaña | JSON | Funcional |

## IndexedDB y caché del navegador

| Nombre | Finalidad | Contenido | Duración | Tipo |
|---|---|---|---|---|
| IndexedDB `aiw-outbox` | Cola de envío sin conexión (aprobar o pedir desde el móvil sin red). Va cifrada con una clave no extraíble del propio navegador | pedidos pendientes de enviar | Hasta que se envían o la persona cierra sesión (si cambia el dueño, se vacía) | Necesaria (funcionalidad pedida) |
| Cache Storage `wfai-shell-v3` (service worker `/sw.js`) | Abrir la app (pantalla de aprobaciones, iconos, manifiesto) sin conexión | solo archivos estáticos propios | Hasta la siguiente versión del service worker | Necesaria |
| Cache Storage `wfai-labels-v1` | Textos de las notificaciones push en el idioma de la persona | etiquetas de texto | Hasta la siguiente versión | Necesaria |
| Suscripción Web Push (en el navegador y en `push_subscriptions` del servidor) | Notificaciones de aprobaciones si la persona las activa | dirección del servicio push y claves | Hasta que la persona las desactive o salga | Solo con permiso del navegador, pedido por la persona |

El service worker **nunca** guarda respuestas de la API ni nada de otro origen.

## Qué falta o conviene revisar

- Versionar este inventario con la app: si se añade una clave nueva, se actualiza este archivo. Pendiente una prueba que lea `localStorage.setItem(` y falle si la clave no está aquí (hoy el inventario es manual).
- `wf.trial.account` guarda la contraseña de la cuenta de prueba en sessionStorage a propósito (es la única copia en claro y se muestra una vez); es una cuenta desechable de empresa de ejemplo, no una credencial de una persona real.
- El otro agente que escribe `/legal/cookies` debe decir: «solo usamos cookies y almacenamiento técnicos y de preferencias; no usamos analítica ni publicidad», con las tablas de arriba.
