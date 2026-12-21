# Office como el ChatGPT privado de la empresa — diseño

Fecha: 2026-12-20. Estado: diseño aprobado en su forma corta por el dueño («dale», 2026-12-20); modelos y límites por departamento añadidos por él el mismo día (§6.1).
Investigación de competencia: `docs/auditoria-negocio/2026-12-20-competencia-chatgpt-privado.md`.

## 1. Intención

Office deja de presentarse como «una oficina de empleados de IA» y pasa a ser **el ChatGPT/Claude privado de la
empresa**. Se instala on-premise y cada organización elige su modelo: en la nube con sus claves o local.

Quien lo usa es el **oficinista sin perfil técnico**. El objetivo es quitarle la barrera que hay entre él y la gente
que usa Claude Pro o ChatGPT con soltura. Tiene que entenderlo en cinco segundos («es como ChatGPT, pero de la
empresa») y **ver siempre qué está haciendo la IA**: dónde busca, qué leyó, qué va a hacer y con permiso de quién.

Decisión del dueño (2026-12-20, «dale»): se mantienen carpetas, búsqueda en documentos (RAG), roles, departamentos,
presupuestos, aprobaciones, auditoría y conectores. Cambia la lógica de «empleados» por la de «asistentes». Además
(mismo día): tomar lo mejor de la competencia para ser la mejor opción para corporativos, con entorno configurable y
on-premise.

## 2. Metas, no metas, anti-metas

**Metas**
- Un empleado que nunca usó la app abre el chat, pregunta y obtiene una respuesta con sus fuentes, sin aprender
  ningún concepto nuevo.
- En cada respuesta se ve en lenguaje llano qué pasó: pasos, documentos usados, qué asistente y qué modelo respondió
  (local o externo).
- TI configura el modelo (nube o local) en una sola página, con un botón «Probar».
- La empresa configura su entorno: qué modelos usa cada departamento, qué asistentes existen, qué carpetas ve cada
  quien, reglas y presupuestos que bajan por el árbol.

**No metas**
- Cambiar permisos, auditoría, presupuestos, aprobaciones, conectores o el motor de agentes del servidor. Este trabajo es
  de presentación, con pocas piezas nuevas en el servidor (§6). La excepción es el ruteo de modelos, que gana los
  modelos permitidos por departamento (§6.1).
- La landing, la documentación y los cursos (`mlflow/apps/site`, `mlflow/apps/learn`) también hablan de «empleados
  de IA». Se actualizan en un trabajo aparte, después de este.

**Anti-metas** (sería un fracaso aunque funcione)
- Que el chat se llene de opciones de usuario avanzado (temperatura, nombre técnico del modelo, tokens) delante del
  oficinista.
- Que la IA haga algo fuera del chat (enviar, escribir en un sistema) sin que la persona lo vea y lo apruebe.
- Que se pierda la trazabilidad que ya existe.
- Que aparezcan caras, nombres de persona o puestos para la IA.

## 3. Restricciones

- Las reglas de `CLAUDE.md`: blanco puro, azul #0A66C2, IBM Plex Sans, esquinas de ~10 px. Ningún texto técnico en
  pantalla (`frontend/src/lib/errors.ts`). Todo en español, con inglés y portugués según `check:i18n`.
- On-premise: nada puede depender de nuestros servidores.
- El servidor decide lo que cada uno puede ver; la vista solo lo presenta.
- Tres niveles de vista: empleado, líder y dirección (funciones: negocio, TI, cumplimiento, finanzas).

## 4. Enfoques considerados

1. **Cambiar la presentación sobre el servidor actual** (elegido). Se rehacen el chat, el menú y los textos, y se
   quitan el 3D y la metáfora de empleado. Las pocas piezas nuevas (alcance por carpeta en el chat, modelo usado en
   la respuesta) reutilizan lo que ya existe. Conserva todo el gobierno, que es justo lo que la competencia no tiene.
2. **Rehacer el producto alrededor de un chat nuevo** y llevar el gobierno detrás. Es más limpio, pero son meses y se
   arriesga lo que ya está probado.
3. **Montar una interfaz abierta (Open WebUI o LibreChat) delante de nuestro servidor.** La investigación muestra que
   son técnicas y planas (sin árbol, sin presupuestos ni aprobaciones). Añaden otra licencia y otra pila que
   mantener on-premise, y la interfaz no es para oficinistas.

## 5. Cómo se ve por perfil

### 5.1 Empleado (`/asistente`)

```
┌──────────────┬─────────────────────────────────────────────────────┐
│ [logo empresa]│  Asistente general ▾                    Solo local   │
│ + Nuevo chat  │                                                     │
│               │   ¿En qué te ayudo hoy?                             │
│ Proyectos     │   [Resume un contrato] [Redacta un correo] [...]    │
│  Contratos 26 │                                                     │
│  Nómina       │   ── respuesta ──                                   │
│ Chats         │   ✓ Busqué en «Contratos 2026»                      │
│  Hoy …        │   ✓ Leí 3 documentos                                │
│  Ayer …       │   El plazo de preaviso es de 30 días [1] …          │
│               │   [1] Contrato marco ACME.pdf, p. 4                 │
│ Te necesitan 2│   Respondió: Contratos · Modelo local · Ver detalle │
│ Mis archivos  │                                                     │
│               │  [ Escribe tu pregunta…   📎  🎤 ]                  │
└──────────────┴─────────────────────────────────────────────────────┘
```

- **Barra lateral:** «Nuevo chat», **Proyectos**, historial de chats, «Te necesitan» (solo si hay algo) y «Mis
  archivos».
- **Selector de asistente** arriba: «Asistente general» (la entrada única que ya enruta al adecuado) y los asistentes
  que puede usar, en una **galería de tres grupos: De la empresa / De mi departamento / Míos** (Gemini, Copilot). Fijar
  uno sigue existiendo.
- **Asistentes sin cara:** un icono por función (sobre, balanza, calculadora…) con el color del departamento, y su
  nombre es la función («Contratos», «Nómina»). Nada de nombres de persona ni avatares de persona.
- **Inicio vacío:** saludo e **ideas para empezar** propias del asistente o del departamento (Open WebUI,
  TypingMind). Salen de la biblioteca de pedidos (`/biblioteca`), que ya existe, y escribir `/` en el campo abre esa
  biblioteca. Esto sustituye a la oficina 3D del estado vacío (`DeptOffice.tsx`).
- **Mientras responde, pasos en vivo** (modo agente de ChatGPT, Researcher): «Buscando en la carpeta *X*…», «Leí 3
  documentos», «Preparando el borrador». Salen de los eventos que ya llegan por websocket (`agent.state_changed`
  `activity`/`progress`, `task.*`, `plan.created`, `route.decided`, `file.activity`), traducidos a frases fijas. Al
  terminar se pliegan en una línea («3 pasos · ver»).
- **Citas numeradas en el texto** que abren el pasaje original (Open WebUI, Glean). Reutiliza `OutputSources` y
  `AnswerEvidence`.
- **Pie de respuesta** (`AnswerFoot`): «Respondió: Contratos · Modelo local (o: OpenAI, externo) · Ver detalle».
  «Ver detalle» es la traza actual, presentada como un relato legible: qué hizo, con qué documentos y quién lo
  aprobó. También siguen «Hazlo siempre así», copiar y descargar como Word/Excel donde ya exista esa salida.
- **Antes de actuar fuera del chat** (enviar un correo, escribir en un sistema), una tarjeta clara: «Quiero enviar
  este correo a … ¿Lo envío?» con [Enviar] [Cambiar] [No]. Usa las aprobaciones que ya existen.
- **Proyectos** (Claude/ChatGPT Projects): una carpeta del departamento que la persona puede ver, con sus documentos e
  instrucciones. Un chat dentro de un proyecto solo busca en esa carpeta. El servidor ya admite carpeta de trabajo en
  `POST /messages` (`DeptComposer`); el chat principal hoy no la manda.
- **Memoria visible y borrable** (ChatGPT): «Lo que recuerdo de ti», sobre `PersonMemory`, que ya existe.
- **Arriba a la derecha**, una etiqueta discreta para que sepa a dónde van sus datos. Dice «Solo modelo local» únicamente
  cuando el servidor lo garantiza (§6.1). Si no, dice «Puede usar un modelo externo», y el pie de cada respuesta dice
  cuál se usó de verdad.

### 5.2 Líder (`/departamento`)

Las mismas pestañas de hoy, con el vocabulario nuevo: Resumen, Personas, **Asistentes**, Carpetas (= Proyectos),
Reglas y aprobaciones, Presupuesto, Subdepartamentos y Actividad. El 3D del Resumen (`DeptScene`) se sustituye por
cifras y la actividad reciente.

**Crear asistente** (hoy `/crear-agente` y «Contratar»): un solo asistente de pasos. Pide qué hace (nombre de función
e instrucciones ocultas para el usuario, como en TypingMind), ideas para empezar, carpetas, herramientas, autonomía y
quién lo usa. Termina con «Revisar y crear». **Publicar para toda la empresa** pide la aprobación de dirección; es el
catálogo actual con nombre nuevo.

### 5.3 Dirección / TI (`/empresa`)

- **Modelo de IA** (TI), página propia y visible. Dos caminos grandes: «En la nube» (proveedor + clave) o «En
  nuestros servidores» (dirección del servidor: vLLM, Ollama, LM Studio, TGI), y un botón **Probar** con resultado en
  lenguaje llano. Debajo, en «Avanzado», el ruteo que ya existe (`AdminModelRouting`) y **qué modelos puede usar cada
  departamento** y con qué límites (§6.1). Reutiliza
  `ModelProviderSettings`.
- **Asistentes de la empresa:** inventario de todos los asistentes, incluidos los de otras plataformas, y aprobación
  antes de publicarlos (Copilot Studio, Writer).
- **Uso y adopción:** quién usa qué, por departamento, y el gasto frente al presupuesto. Sobre los paneles actuales.
- Cumplimiento y finanzas: igual que hoy, con el vocabulario nuevo.

## 6. Lo que copiamos de la competencia, por fases

| # | Función | De quién | Ya lo tenemos | Fase |
|---|---|---|---|---|
| 1 | Pasos en vivo en el chat | ChatGPT agente, Researcher | eventos sí, en el chat no | 1 |
| 2 | Citas numeradas que abren el pasaje | Open WebUI, Glean | fuentes sí; números en el texto no | 1 |
| 3 | Qué asistente y qué modelo respondió (local/externo) | hueco de todos | asistente sí; modelo no | 1 |
| 4 | Página «Modelo de IA» con Probar | Open WebUI, Msty | sí, escondida | 1 |
| 5 | Confirmar antes de actuar fuera del chat | ChatGPT agente | aprobaciones sí | 1 |
| 6 | Asistentes sin cara, por función | — | no | 1 |
| 7 | Ideas para empezar y `/` para la biblioteca | Open WebUI, TypingMind | biblioteca sí | 1 |
| 8 | Proyectos: chat limitado a una carpeta | Claude/ChatGPT Projects | servidor sí, chat no | 2 |
| 9 | Galería: empresa / departamento / míos | Gemini, Copilot | catálogo sí | 2 |
| 10 | Memoria visible y borrable | ChatGPT | `PersonMemory` | 2 |
| 11 | Modelos permitidos y límites por departamento (§6.1) | Open WebUI, LibreChat, y hueco de todos por el árbol | solo topes de tamaño (1660) y presupuestos | 2 |
| 12 | Detalle de la respuesta como relato legible | hueco de todos | trazas sí | 2 |
| 13 | Datos personales tachados en 3 puntos con opciones predefinidas | h2oGPTe | por revisar | 3 |
| 14 | Marca de la empresa (logo y nombre en el chat) | Open WebUI Ent., Zylon | por revisar | 3 |
| 15 | Informes de adopción periódicos por correo | TypingMind, Claude | paneles sí | 3 |

Lo que ya tenemos y la competencia no (se refuerza, no se toca): árbol de departamentos con «el más estricto gana»,
presupuestos con aprobación del excedente, aprobaciones de acciones concretas que quedan auditadas, gobierno de
agentes de otras plataformas fuera de Microsoft, y on-premise con cualquier modelo y sin internet.

### 6.1 Modelos y límites por departamento (decisión del dueño, 2026-12-20)

«Diferentes departamentos tienen diferentes límites y diferentes modelos a los que pueden acceder.» Ejemplo: Legal
solo usa el modelo local; Marketing usa OpenAI y el local; TI usa todos.

**Las reglas son de la cuenta** (aclaración del dueño, mismo día): a la gente de RR. HH. se le crea una cuenta de RR. HH.
y esa cuenta se rige por las reglas de RR. HH., use el asistente que use. **Solo una cuenta admin** pone o cambia
modelos y límites; las demás son cuentas normales, también las de los líderes.

El admin ve en «Modelo de IA» una fila por departamento, en árbol, con tres ajustes:
1. **Modelos permitidos** (nuevo): «Todos los de la empresa», «Solo locales» o una lista elegida de proveedor y modelo.
2. **Tamaño máximo**: el tope que ya existe (`dept_model_tier_caps`).
3. **Límite por cuenta**: cuánto puede gastar al mes cada cuenta de ese departamento. El cupo por persona ya existe
   (`personquota`) con un valor para toda la empresa y excepciones; se le añade el valor por departamento. Orden: la
   excepción de esa cuenta, si no el de su departamento, si no el de la rama de arriba, si no el de la empresa.

El presupuesto total del departamento (`budget_dept.go`) sigue igual y se enlaza desde aquí.

Reglas:
- **Baja por el árbol y el más estricto gana.** Lo permitido en un subdepartamento es la intersección con lo de sus
  superiores: puede quitar modelos, nunca añadirlos. Cada fila dice de dónde viene la regla («Heredado de Legal»).
- **Lo aplica el servidor en toda llamada a un modelo**: chat, tareas, respaldo a otro proveedor cuando uno falla,
  ruteo adaptativo, embeddings, visión y transcripción. Manda el **departamento principal de la cuenta** que pide. Las
  afiliaciones secundarias no cambian la regla. Un trabajo programado usa la cuenta de quien lo creó; si no hay persona
  detrás, el departamento del asistente.
- **Falla cerrado.** Si no queda ningún modelo permitido o el local no responde, no se usa uno externo. La persona lee:
  «El modelo de tu departamento no está disponible ahora. Inténtalo en unos minutos o avisa a TI.»
- «Local» es lo que `is_local_endpoint` del runtime reconoce: el modelo corre dentro de la red de la empresa. Un vLLM u
  Ollama apuntado a una dirección pública **no** cuenta como local.
- **Mi decisión:** cuando el servidor no sabe de qué departamento es un trabajo (p. ej. el índice de documentos de toda
  la empresa), usa solo modelos locales si algún departamento tiene «Solo locales». Sin modelo local de búsqueda, se
  busca por palabras.
- Al guardar, si un departamento se quedaría sin modelo, la pantalla lo avisa y no lo guarda.
- Sin regla, todo sigue como hoy. Cada cambio queda en auditoría.
- Solo lo cambia una cuenta admin con la función de plataforma (y el dueño de la cuenta de la empresa). El líder lo ve,
  pero no lo cambia. **Cambia lo de hoy:** el líder deja de fijar cupos y de aprobar aumentos.
- **Pedir más** (decisión del dueño): cualquier cuenta lo pide para sí y el líder lo pide para todo su departamento, con
  un motivo. Las dos solicitudes llegan solo al admin, en «Te necesitan», y solo él las aprueba o las rechaza.
- Una cuenta sin departamento usa las reglas de la oficina General. Las cuentas admin siguen las de su departamento.

**Carpetas «Solo modelo local»** (decisión del dueño, mismo día: «cerrar todo»). El admin marca una carpeta y nada de lo
que contiene llega a un modelo externo, la abra quien la abra:
- La marca baja a las subcarpetas y viaja con el contenido: un chat o trabajo que leyó un documento marcado queda en
  modelo local hasta el final, también sus tareas, su memoria y los archivos que genere.
- Vale también para lectura de imágenes, voz, índice de búsqueda y caché. Los agentes de otras plataformas y las apps
  conectadas (MCP, API) no reciben ese contenido.
- Se suma a las reglas de la cuenta. Si la cuenta no tiene permitido ningún modelo local, la persona lee: «Este
  documento solo se puede usar con el modelo local y tu cuenta no lo tiene. Pídeselo al administrador.»
- En pantalla: un candado con «Solo modelo local» en la carpeta, y un aviso en el chat cuando pasa a modo local.
- Límites: protege desde que se marca, no lo que un modelo externo ya vio antes. No impide que una persona con acceso
  descargue el archivo y lo suba a otro sitio.

Sigue el camino del tope de tamaño: tabla nueva por oficina (migraciones desde la 1670), cálculo por rama en
`modelrouting.go` y envío al runtime junto a `max_tier` (`agent-runtime/app/gateway.py`).

## 7. Qué desaparece de la pantalla

- **Oficina 3D** en todas partes: `/` (página de oficina), `DeptOffice` (estado vacío del chat), `DeptScene`
  (Resumen del líder), `SideCard` (Empresa), la tienda de muebles `/shop` y la preferencia `office3d`. El código de
  `components/office/*`, `presence/PeopleLayer`, `PersonTag` y `shop/ThumbStudio` se borra (queda en la historia de
  git). `/` lleva al chat.
- **La metáfora de empleado** en los textos: contratar → crear; empleado (cuando se refiere a la IA) → asistente;
  «Prueba de empleado» → «Prueba del asistente»; puesto/especialidad → función; «Respondió Laura» → «Respondió:
  Contratos». Hay unas 230 líneas en es y unas 210 en en, más pt. **Las que hablan de empleados humanos (RR. HH.,
  legal) se quedan como están.**
- **Nombres de persona para la IA:** el servidor deja de elegir un nombre de persona al crear un asistente
  (`backend/internal/application/hire.go` `pickName` y `NamePool` de las plantillas). El nombre por defecto pasa a
  ser la función de la plantilla.
- «Ver la app completa» se queda escondida en Ajustes, como hoy.

## 8. Decisiones del dueño que se actualizan en `CLAUDE.md`

- «La oficina siempre en 3D» → se retira: no hay oficina 3D en pantalla.
- La metáfora de agentes como empleados («contratar», «Prueba de empleado») → asistentes.
- La meta «ser el mayor proveedor de agentes para corporativos» se reformula como «el ChatGPT privado on-premise más
  completo para corporativos, donde además se gobiernan todos sus asistentes, también los de otras plataformas».
- Se añade la regla: «el empleado siempre ve qué hace la IA, con qué documentos y con qué modelo».

## 9. Lo que se deja al constructor

- Las frases exactas de cada paso en vivo y cómo se agrupan los eventos.
- El juego de iconos por función, entre los iconos que ya existen en `components/icons`.
- Cómo se pasa la carpeta del proyecto en el envío del chat (reutilizar el campo `folder` de `POST /messages`).
- Cómo se informa en la respuesta qué modelo respondió. El servidor ya decide el ruteo; falta exponerlo en el
  mensaje o en la traza.
- El orden interno de las tareas dentro de cada fase, y qué pruebas se actualizan (`errors.test.mjs`, `check:i18n`,
  las pruebas de `navLogic`, las e2e de `scripts/dev/e2e`).
- **Mi decisión:** los asistentes que ya existen con nombre de persona se renombran a su función con una migración
  única, registrada en el historial de cada asistente (botón de volver a una versión). Si el nombre lo puso una
  persona a mano, se respeta.
- **Mi decisión (renombre, detalle):** se considera puesto por el servidor un nombre que esté en el `NamePool` de su
  plantilla y que no se haya cambiado nunca en el historial del asistente. Si dos asistentes de la misma oficina
  quedan con la misma función, el segundo se llama «Contratos 2». El pie de respuesta ya muestra también el
  departamento.
- **Mi decisión (tarjeta «¿Lo envío?»):** usa las aprobaciones de hoy sin cambiarlas. Si la regla deja decidir a
  quien pidió, ve [Enviar] [Cambiar] [No]. Si decide su líder, la tarjeta dice «Esperando a *nombre del líder*».
  «Cambiar» rechaza la acción y le pide al asistente que la rehaga con lo que la persona escriba: no se edita una
  acción pendiente.
- **Mi decisión (grupo «Míos» y Proyectos):** el empleado no crea asistentes; «Míos» son los que fijó y los que
  propuso (proponer ya existe). Los Proyectos de la fase 2 son carpetas que la persona ya puede ver, sin
  instrucciones propias: las instrucciones viven en el asistente.
- **Mi decisión (3D y tienda):** la tienda usa monedas cosméticas que no se compran con dinero. Se borra junto con
  la oficina 3D y sus tablas quedan sin uso; no hay nada que devolver.
- **Mi decisión:** «Contratar» (`HireWizard`) y «Crear agente» (`AgentBuilder`) se unen en «Crear asistente», sobre
  `AgentBuilder`. Se quitan los puntos de entrada de `HireWizard`.
