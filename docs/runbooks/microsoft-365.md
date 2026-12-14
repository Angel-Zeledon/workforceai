# Microsoft 365: Teams y complementos de Office

Qué hace: `@Workforce` en Teams (con aprobación desde el mensaje) y complementos de Word, Excel, PowerPoint y Outlook.
Cada persona actúa con sus propios permisos; las reglas, presupuestos, DLP y auditoría son los de la app.
Nada se envía solo (los borradores de Outlook los envía la persona).

Hay dos partes: lo que registra **quien opera la plataforma una sola vez** (partes 1 y 2) y lo que hace **cada empresa**
(parte 3). Un solo registro multiinquilino sirve a todas las empresas; cada empresa solo enlaza su directorio.

## 1. Bot de Teams (una vez, en Azure)

1. Azure Portal, crear un recurso **Azure Bot**: tipo **Multi Tenant**, con una **app registration nueva** (multi-tenant).
   Anota el *Application (client) ID* (`M365_BOT_APP_ID`) y crea un *client secret* (`M365_BOT_APP_SECRET`).
2. En el bot, **Configuration, Messaging endpoint**: `https://<host-de-la-api>/api/v1/channels/teams/messages`
   (la misma dirección aparece en Ajustes, Microsoft 365).
3. En **Channels**, añade **Microsoft Teams** y acepta los términos.

## 2. Complementos de Office (una vez, en Entra)

1. Entra ID, **App registrations**, nueva (multi-tenant: "Accounts in any organizational directory"). Anota el *client ID* (`M365_ADDIN_CLIENT_ID`).
2. **Expose an API**: Application ID URI `api://<host-del-frontend>/<client-id>` (el host es el que sirve `/office-addin`, sin barra final).
3. Añade el alcance **`access_as_user`** (admins y usuarios pueden dar consentimiento).
4. **Authorized client applications**: preautoriza estos ids de Office con el alcance `access_as_user`:
   `ea5a67f6-b6f3-4338-b240-c655ddc3cc8e` (Office en la web), `d3590ed6-52b3-4102-aeff-aad2292ab01c` (Office de escritorio y móvil),
   `bc59ab01-8403-45c6-8796-ac3ef710b3e3` (Outlook en la web), `93d53678-613d-4013-afc1-62e9e444a0a5` (Office en la web, heredado),
   `08e18876-6177-487e-b8b5-cf950c1e598c` (SharePoint/Office Online).
5. **API permissions**: Microsoft Graph delegados `openid`, `profile`, `email` (sin consentimiento de administrador para datos; el consentimiento
   de administrador evita que cada persona vea la pantalla de permisos: *Grant admin consent*).
6. **Comprobación de propiedad del directorio** (la usa cada empresa en la parte 3): en la misma app, **Authentication**, añade la plataforma
   **Web** con la dirección de redirección `https://<host-de-la-api>/api/v1/m365/verify/callback` y marca **ID tokens** (flujo implícito e híbrido).
   Hace falta `NOTIFY_PUBLIC_URL` y `M365_CARD_KEY` en el servidor. El token trae el rol del administrador en `wids` sin configurar nada más.
7. En el manifiesto de la app: `accessTokenAcceptedVersion: 2`.
8. Variables del servidor (`.env` de producción): `M365_BOT_APP_ID`, `M365_BOT_APP_SECRET`, `M365_ADDIN_CLIENT_ID`, `M365_CARD_KEY`
   (32+ bytes aleatorios; firma las tarjetas de aprobación). `M365=off` apaga todo el módulo.
   Despliega el backend, el frontend y el Caddy (`deploy/vps/caddy/workforceai.caddy`: sin `X-Frame-Options` en `/office-addin/*`).

## 3. Cada empresa (la persona con la función de administración de la plataforma)

1. Ajustes, **Microsoft 365**: pega el **ID de directorio (tenant)** de su Entra, elige los departamentos que pueden usarlo y guarda.
   El ID por sí solo no basta: la conexión queda **pendiente** (Teams y los complementos la rechazan, y no se descargan paquetes) hasta que
   un **administrador de Microsoft Entra de ese directorio** (administrador global, de roles con privilegios, de aplicaciones o de
   aplicaciones en la nube) pulse **Comprobar con un administrador de Microsoft** e inicie sesión: el token debe ser de ese mismo directorio
   (`tid`) y traer el rol de administrador. Un directorio comprobado solo puede pertenecer a una empresa; un intento de reclamar uno ya
   comprobado se rechaza y queda en la auditoría (`m365.claim_refused`, `m365.proof_refused`; la comprobación correcta es `m365.verified`).
2. **Teams**: descarga el paquete y súbelo en el centro de administración de Teams (Aplicaciones de Teams, Administrar aplicaciones,
   Cargar nueva aplicación), o publícalo para toda la empresa. Mientras no se publique, se puede probar con *Cargar una aplicación personalizada*.
3. **Office**: descarga los manifiestos y despliégalos en el centro de administración de Microsoft 365 (Configuración,
   Aplicaciones integradas, Cargar aplicaciones personalizadas) para las personas o grupos que corresponda.
   Para probar uno: Word, Insertar, Complementos, Mis complementos, Cargar mi complemento.
4. Cada persona debe existir en la plataforma con **el mismo correo verificado** que tiene en Microsoft (alta por SSO o SCIM); quien no
   está recibe un mensaje claro y no puede usar nada.
5. Ejecuta `npx office-addin-manifest validate <manifiesto>.xml` con cada manifiesto antes del primer despliegue (no se ha validado con
   la herramienta de Microsoft desde este entorno).

## Qué no hace / límites

- Las aprobaciones de riesgo alto (y `code.run`) se deciden solo en la app; la tarjeta abre la app.
- Respuestas en canales de Teams son visibles para todo el canal (la tarjeta lo avisa); las tarjetas de aprobación solo van a chats privados.
- Un directorio solo puede estar enlazado a una empresa, y solo tras la comprobación de un administrador de ese directorio. Si el ID ya está comprobado por otra empresa, escribe a soporte.
- PowerPoint: las notas del orador no se pueden escribir con la API de Office.
- Pendiente de comprobar con cuentas reales de Microsoft: Teams en móvil, Outlook clásico de escritorio (manifiesto XML) y la política de contenido de cada empresa.
