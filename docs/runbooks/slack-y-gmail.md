# Slack, Gmail y API propia: lo que tiene que hacer el dueño

Decisión del dueño (2026-12-13): Slack y Gmail entran, con los mismos permisos, reglas, presupuestos, DLP y auditoría
que la aplicación web; además hay una API pública documentada, con SDK y webhooks, para las empresas con su propia
aplicación. WhatsApp sigue fuera.

## 0. Qué viene encendido y qué no

- `VENDOR_INTEGRATIONS` vacío (el valor por defecto) deja **disponibles Slack y Gmail**. `off` apaga todo conector de
  proveedor, también estos dos. Una lista (`github,slack`) enciende solo esos (Gmail es `google_gmail`).
- **Nada está activo hasta que la administración de la plataforma (TI) de cada empresa lo instale** en
  Ajustes › Seguridad (tarjetas «Slack» y «Complemento de Gmail») y marque **los departamentos habilitados**. Sin
  departamentos marcados nadie recibe respuestas. Es una función que se asigna a personas (`platform`), no solo a administradores.
- Las claves y secretos de cada empresa se guardan cifrados (bóveda) y no se vuelven a mostrar. Hace falta `VAULT_KEY` en el servidor.

## 1. Slack

1. En <https://api.slack.com/apps> crea una aplicación (From scratch) en el workspace de la empresa.
2. **OAuth & Permissions › Bot Token Scopes**: `chat:write`, `commands`, `users:read`, `users:read.email`,
   `app_mentions:read`, `im:history`, `files:read`. (La tarjeta del producto muestra la lista vigente.)
3. **Interactivity & Shortcuts**: activa y pega la dirección «Interactivity» de la tarjeta (botones Aprobar y Rechazar).
4. **Slash Commands**: crea `/workforce` con la dirección «Comandos» de la tarjeta.
5. **Event Subscriptions**: activa y pega la dirección «Eventos» de la tarjeta; suscribe los eventos de bot `app_mention` y `message.im`.
   Slack valida la dirección con un desafío (`url_verification`): el servidor lo contesta solo si la firma es correcta.
6. **App Home**: activa la pestaña de mensajes para permitir mensajes directos.
7. **Install App** en el workspace; copia el **Bot User OAuth Token** (`xoxb-…`) y, en Basic Information, el **Signing Secret**.
8. En la tarjeta del producto pega los dos secretos, indica el canal de aprobaciones, marca «Preguntar al asistente
   desde Slack» y **los departamentos habilitados**; guarda y pulsa «Probar». El primer guardado liga el workspace
   (`team_id`) a la empresa: un evento de otro workspace se rechaza.
9. Cada persona vincula su cuenta (código de un solo uso o por correo verificado, según la configuración). Quien no está
   vinculado recibe un mensaje claro y no se pregunta nada.

Lo que garantiza el servidor: firma `v0` y ventana de 5 minutos contra repeticiones, deduplicación por `event_id`,
workspace ligado a la organización, solo archivos de `files.slack.com`, el texto del agente no puede mencionar a
`@channel` ni construir enlaces, y las aprobaciones llaman a la misma API que la web con la persona que pulsa el botón
(separación de funciones y aprobador único incluidos: nadie aprueba lo suyo).

## 2. Gmail (complemento de Google Workspace)

1. En Google Cloud crea un proyecto, activa la **API de Google Workspace Add-ons** y la **Gmail API**.
2. Configura la pantalla de consentimiento (interna del dominio) y crea un **ID de cliente OAuth** (aplicación web).
3. En <https://script.google.com> crea un proyecto de Apps Script y copia `integrations/google-workspace-addon/Code.gs` y
   `appsscript.json`. Cambia `BASE` (el dominio de la plataforma, con `/api/v1`), `ORG` (el identificador de la organización)
   y `urlFetchWhitelist`. Vincula el proyecto al proyecto de Google Cloud del paso 1.
4. Despliega como **complemento de Google Workspace** (despliegue de prueba para unas personas, o instalación para todo el
   dominio desde el Admin Console › Aplicaciones › Complementos de Google Workspace). **El administrador de Workspace
   da el consentimiento** para el dominio.
5. En la tarjeta «Complemento de Gmail» del producto: dominio de Workspace, ID de cliente OAuth, departamentos
   habilitados y, para «reenviar a tu agente», la dirección de entrada de cada departamento. Activa.

Seguridad: el complemento manda el **token de identidad de Google** de la persona; el servidor lo verifica (firma RS256
contra las claves de Google, `aud` = tu ID de cliente, `hd` = tu dominio, correo verificado) y lo liga a un miembro de la
empresa con ese correo. **No hay ninguna ruta de envío ni permiso de envío**: los borradores se crean con
`createDraftReply` y los envía la persona. El texto del correo se trata como dato no confiable en los prompts.

## 3. API propia (para aplicaciones de la empresa)

- Se administra en Ajustes › API › «Aplicaciones propias»: crear (la clave se muestra una vez), permisos, límite de
  departamentos, velocidad por minuto, revocar y consumo de 30 días. Las claves de prueba (`aiwk_test_…`) solo tocan datos de ejemplo.
- Dos formas de actuar por una persona: clave de servicio + `X-On-Behalf-Of: correo` (la aplicación debe tener permitido
  actuar por personas; nunca por administradores; auditado) u **OAuth 2.0 código de autorización + PKCE (S256)**
  (pantalla `/oauth/consent`, punto de intercambio `/api/public/oauth/token`).
- Especificación: `/api/public/openapi.json` (OpenAPI 3.1, con los webhooks). Portal: `/desarrolladores`. SDK: `sdk/ts` y `sdk/python`.
- Webhooks firmados (`X-AIWOS-Signature: t=<ts>,v1=<hmac>`; reintentos con espera creciente; el receptor rechaza más de 5 minutos y
  repetidos por `X-AIWOS-Delivery`). Eventos: `request.done`, `approval.requested`, `approval.decided`, `report.created`, `deliverable.ready`.

## 4. Pruebas antes de abrirlo a todos

Usa una cuenta de prueba (`/auth/trial`), nunca enviando nada real desde la empresa del dueño:
1. Slack: menciona a la aplicación en un canal de prueba y escribe un mensaje directo; revisa «Ver traza»; pulsa Aprobar en un
   pedido propio (debe negarse por separación de funciones).
2. Gmail: abre un correo de factura, crea el pedido, genera un borrador y comprueba que **no se envía**.
3. API: crea una clave de prueba y una de producción acotada a un departamento; confirma el 403 fuera de ese departamento y la revocación inmediata.

## 5. Lo que no está verificado en vivo

Las tarjetas del complemento de Gmail, el flujo real con Slack y la publicación del complemento no se han probado contra
Google ni Slack reales (las pruebas usan servidores simulados). Hazlo en la cuenta de prueba antes de anunciarlo.
