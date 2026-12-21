# AI Workforce OS — guía para Claude

> Al empezar una sesión: lee `docs/plans/2026-12-20-traspaso.md` (ramas, estado y pendientes).

## Marca y dominios (decisión del dueño, 2026-12-14)

**Un solo repositorio (decisión del dueño, 2026-12-14):** este repo (GitHub `Angel-Zeledon/workforceai`) contiene las
dos apps: Office en la raíz y todo lo que era el repo mlflow (Labs, portal, landing, learning) en `mlflow/`, con su
historia. El repo `Angel-Zeledon/mlflow` queda solo como histórico: no se sube nada allí. Las reglas de cada parte de
`mlflow/` están en sus propios `CLAUDE.md`/`AGENTS.md`.

Una sola marca, **mymlflow**, con dos productos **independientes** (cuentas e instalaciones separadas, cada uno con su
licencia on-premise):
- **mymlflow Office** (es: «mymlflow Oficinas»): esta app, en **office.mymlflow.com**.
- **mymlflow Labs** (es: «mymlflow Laboratorio»): la plataforma de ML/datos, en la carpeta **`mlflow/`** de este
  repo (`mlflow/apps/web`), en **labs.mymlflow.com**.
- **app.mymlflow.com**: portal de transición para elegir una de las dos apps (`mlflow/apps/portal`).
- Landing y documentación unidas en **mymlflow.com** (`mlflow/apps/site`): Office en `/office` y
  `/docs/office`, Labs en `/labs` y las rutas de `/docs` de siempre. La landing vieja de este repo (`landing/`) se eliminó.
- Aprendizaje unido en **learning.mymlflow.com** (`mlflow/apps/learn`), dividido en Oficinas (`/office`) y
  Laboratorio (`/labs`). Lo que se construye aquí se enseña allí, en cursos `product: office`, por profesión cuando
  aplique (data engineer, data scientist, data analyst) y con «Si vienes de…».
- **Cómo se presentan (decisión del dueño, 2026-12-14):** Office es el producto principal y completo; una oficina cubre
  todo lo que un corporativo necesita para dar IA a sus departamentos. Labs es la ampliación para el equipo que necesite
  ML avanzado (entrenar, desplegar y vigilar modelos propios): allí tiene todo lo que su equipo necesita. En la landing,
  el learning, el portal y la documentación, Office va primero y Labs como complemento, no como producto par.
- La marca «AI Workforce OS» / WorkforceAI desaparece de lo que se ve; el módulo Go `aiworkforce/backend` y los
  nombres internos no cambian.

**Nombres y direcciones (decisión del dueño, 2026-12-14):** esta app es **mymlflow Office** (es: «mymlflow Oficinas», pt: «mymlflow
Escritórios») en https://office.mymlflow.com; Office es el producto principal y completo (una oficina cubre todo lo que un corporativo necesita para dar IA a cada departamento).
**mymlflow Labs** (https://labs.mymlflow.com) es la ampliación para el equipo que necesite ML avanzado (entrenar, desplegar y vigilar
modelos propios): se presenta así, nunca como un producto al mismo nivel. https://app.mymlflow.com es el portal para elegir app. La landing y la documentación de Office viven en mymlflow.com (`/office`, `/docs/office`; es: `/es/...`) y el
aprendizaje en learning.mymlflow.com/office. Las dos apps son independientes (cuentas e instalaciones separadas). La landing vieja de este repo se eliminó. Se mantienen a propósito los identificadores técnicos (módulo Go `aiworkforce/backend`, variables,
tablas, rutas del VPS `/opt/workforceai`, `metadata.app = workforceai` de facturación, `/workforce` de Slack).

## Modelo de negocio (decisión del dueño, 2026-12-13)

**Se vende on-premise**: el corporativo instala la app en su propia infraestructura (centro de datos, nube privada, incluso
sin internet) y la compra con licencia, no con suscripción. No competimos con Claude, ChatGPT o Microsoft Copilot en
suscripciones: competimos en ser **la plataforma on-premise más completa**. El modelo de IA lo elige cada empresa: un
proveedor externo con sus propias claves (OpenAI, Anthropic, Azure OpenAI, etc.) o un modelo local (vLLM, Ollama…).
Nada del producto puede depender de nuestros servidores para funcionar (ni licencias que «llamen a casa», ni telemetría
obligatoria, ni recursos externos); la versión alojada en nuestro VPS queda como demo y prueba.

## Qué es Office en pantalla (decisión del dueño, 2026-12-20)

**El ChatGPT/Claude privado de la empresa**, no una oficina de empleados de IA. Diseño:
`docs/superpowers/specs/2026-12-20-chatgpt-privado-design.md`. Donde otra parte de este archivo lo contradiga, manda esto.
- Es para oficinistas sin perfil técnico: siempre ven qué hace la IA, con qué documentos y con qué modelo.
- La IA son **asistentes** con nombre de función («Contratos», «Nómina»), sin caras, nombres de persona ni puestos. No
  se «contratan»: se crean.
- Se mantienen carpetas, RAG, roles, árbol de departamentos, presupuestos, aprobaciones, auditoría y el gobierno de
  agentes de otras plataformas.
- Cada departamento tiene sus modelos permitidos (en la nube o locales) y su límite por cuenta; bajan por el árbol, el
  más estricto gana y el servidor lo garantiza. Las reglas siguen a la **cuenta**: la de alguien de RR. HH. se rige por
  las de RR. HH., use el asistente que use. Solo una cuenta **admin** pone modelos y límites; los líderes
  y las cuentas pueden pedir más y la solicitud llega al admin. Una carpeta marcada «Solo modelo local» nunca llega a un
  modelo externo, la abra quien la abra.

## Para quién es el producto (decisión del dueño, 2026-12-06)

**Meta (decisión del dueño, 2026-12-07): ser el mayor proveedor de agentes para corporativos grandes.** El cliente
es un corporativo grande, con muchos departamentos y **subdepartamentos** (p. ej. Finanzas › Cuentas por pagar ›
Proveedores nacionales), cientos de personas y de agentes; **todos sus agentes pasan por nosotros**: los que crea aquí
y los que ya tenga en otras plataformas, que se registran, gobiernan, auditan y pagan desde aquí. Nada se diseña para
una sola persona.

**Solo corporativos con varios departamentos.** Cada departamento es una oficina (la General, que es la de toda la
empresa, y RR. HH., Ventas, Contabilidad, Legal…), con sus agentes, archivos, memoria y conversación propios, que no se cruzan con los de otra
oficina. El comprador es la empresa y la administran sus responsables.

**Se abandona el producto para una persona sola sin empresa**: nada de autónomos, freelancers, negocio pequeño ni la
opción «solo yo» al registrarse. No se diseñan planes, plantillas, demos ni textos de venta para ese público.

Dentro del corporativo hay **tres niveles de vista**, de abajo arriba:
1. **Empleado**: un chat tipo ChatGPT o Claude (`/asistente`) con **una sola entrada** que manda cada pedido al agente
   adecuado y dice cuál respondió; puede fijar uno si quiere (decisión 2026-12-07). Sin oficina, sin métricas, sin el
   trabajo de otros.
2. **Líder de departamento** (responsable de una oficina): ve y gestiona su departamento: su gente, sus agentes, sus
   archivos y lo que espera su aprobación.
3. **Dirección** (por encima de los líderes): ve todos los departamentos y la oficina General. Se separa en **funciones
   que se asignan a personas** sin hacerlas administradoras (decisión 2026-12-07): dirección de negocio, administración
   de la plataforma (TI), cumplimiento (conservación legal, exportación, auditoría) y finanzas (contrato, presupuestos).

Los departamentos forman un árbol (departamento › subdepartamento › …): un líder ve y gestiona su rama, y las reglas,
límites y presupuestos bajan por el árbol (el más estricto gana).

Cada persona entra directamente en su nivel; lo que puede ver y usar lo sigue decidiendo el servidor, la vista solo lo
presenta. Ante una duda de alcance, la pregunta es: «¿sirve a un corporativo grande con departamentos y subdepartamentos?».

Nombre en pantalla: la oficina de toda la empresa se llama «General» en la app (en documentos a veces «la Central»).

## Cómo trabajar con el dueño

- Todo lo que el dueño ve, en español (también los encargos a los agentes).
- Estilo visual: blanco puro, azul #0A66C2, IBM Plex Sans, esquinas de ~10 px, nada infantil. Sin oficina 3D en pantalla (decisión
  2026-12-20, reemplaza «la oficina siempre en 3D»).
- Ninguna pantalla muestra texto técnico (códigos, `status 5xx`, JSON, nombres de excepción): todo error dice qué pasa
  y qué hacer (`frontend/src/lib/errors.ts`; la prueba `errors.test.mjs` lo vigila).
- Integraciones (decisión 2026-12-07, reemplaza la regla v1): SharePoint/OneDrive y Google Drive sí, respetando los
  permisos de cada persona (el agente solo lee lo que esa persona puede leer).
  Microsoft 365 sí (decisión 2026-12-13): `@agente` en Teams (con aprobar desde el mensaje) y complementos de Word,
  Excel, PowerPoint y Outlook, con los permisos de cada persona y las mismas reglas, presupuestos y auditoría.
  Slack y Gmail también sí (decisión 2026-12-13, reemplaza «Slack, Gmail y similares fuera»), con las mismas reglas;
  y una API pública documentada (con SDK y webhooks) para las empresas que usan una app propia. WhatsApp queda fuera
  por ahora. El canal de denuncias es el de la empresa: nosotros solo orientamos hacia él, no lo somos.
  Además: API propia, base de datos y el MCP propio de la empresa.
- Presupuestos: al llegar a un tope no se corta el servicio por defecto; cada tope elige avisar, pedir aprobación del
  excedente (por defecto) o detener.
- Auditoría de negocio en `docs/auditoria-negocio/`: antes de diseñar algo, revisa si choca con lo que dice ahí.

## Pruebas

- Backend: `cd backend && go vet ./... && go test ./...`. Los tests de Postgres solo corren con `TEST_DATABASE_URL`
  (sin él se saltan y la suite parece verde).
- Runtime: `agent-runtime/.venv/Scripts/python -m pytest` (no el Python global).
- Frontend: `npm run test:unit`, `npm run check:i18n`, `npx tsc --noEmit -p .` en `frontend/`.
- En el Mac nuevo todo corre en Docker (Go, Python, Node y Postgres; `scripts/dev/dtest.sh`). En la máquina anterior,
  sin Docker en local (consume demasiado). Si la máquina no da para la verificación completa: lo ligero en local,
  luego respaldo, despliegue y prueba en producción.

### Revisar pantallas (pedido del dueño, 2026-12-20)

- Se recorre cada pantalla con **todas** sus configuraciones: cada opción, pestaña y formulario; con datos, vacía y con
  error; cada rol; español e inglés; claro y oscuro; escritorio y móvil. Con varios agentes en paralelo, uno por grupo de
  pantallas.
- Los agentes trabajan en una copia local completa, con cuenta propia cada uno. En producción, como máximo dos pestañas a
  la vez: cinco dejaron Labs sin responder.
- Que no salga un error no basta: se comprueba que lo guardado sigue ahí al recargar y que el resultado es correcto.
- Un fallo se repite dos veces y se busca su causa en el código antes de darlo por cierto; se arregla con una prueba que
  falle primero, y se busca el mismo fallo en el resto de pantallas.

## Producción

- VPS: `/opt/workforceai/src/deploy/vps` (`deploy.sh`, `backup.sh`; respaldo antes de cada despliegue).
- El runtime se instala con `agent-runtime/constraints.txt` (versiones exactas de producción): una versión nueva de
  `crewai` u `openai` entra solo cambiando ese archivo y pasando las pruebas.
- Pruebas en producción con una cuenta de prueba (`/auth/trial`), nunca enviando nada real desde la empresa del dueño.
