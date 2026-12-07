# Vista simple (tipo ChatGPT) y «Enséñale una vez» — diseño

Fecha: 2026-12-06. Pedido del dueño: «siento la interfaz un poco loca para alguien no tech como alguien de recursos
humanos… una interfaz más parecida a ChatGPT o Claude, y para el administrador, el que puede tener más de un agente»;
«imaginemos que las empresas quieren hacer un agente por persona: quien solo tenga poder de un agente no necesita ver
el trabajo de otros varios, mientras que un admin más formado sí podría». Dijo «arranca sin preguntas»: las decisiones
de abajo son mías y van marcadas como tales.

## Intención

Una persona no técnica con un agente abre la app y ve una conversación, no una oficina: escribe, su agente responde,
el trabajo largo aparece como una tarjeta dentro del chat y el detalle se abre a un lado. Nada de 3D, listas de
agentes, KPIs ni menú de 12 secciones. El admin (o quien usa varios agentes) sigue con la Oficina completa.

## Objetivos / no objetivos / anti-objetivos

- Objetivo: pantalla de inicio de una columna para «una persona, un agente», con historial, adjuntos, «conversación
  nueva», pedidos y aprobaciones visibles en el hilo, y «Enséñale una vez» sobre cada trabajo terminado.
- No objetivo: cambiar permisos. La vista simple es solo presentación; el servidor ya filtra lo que cada uno ve y usa.
- No objetivo: hilos múltiples por agente en la base de datos. «Conversación nueva» usa el corte de contexto que ya
  existe (/clear): el modelo olvida lo anterior y el historial queda.
- Anti-objetivo: que la persona simple vea trabajo de otros agentes, cifras de ahorro o jerga (tareas, runtime, tools).
- Anti-objetivo: que el admin pierda la oficina o tenga que pelear con la vista simple.

## Quién ve qué (mi decisión)

- Vista simple: rol que no es owner ni admin **y** que puede usar como mucho un agente aparte de la asistente. Su
  agente es ese (o la asistente si no tiene ninguno). Lo calcula el servidor en `GET /me/welcome` (`home`:
  `{view: "simple"|"full", agent_id}`), con los derechos reales (`Rights.Use`), no el frontend.
- Vista completa: owners, admins y cualquiera con dos o más agentes.
- Un admin puede abrir la vista simple en `/asistente` para ver lo que ve su gente; una persona simple tiene en el
  menú de su cuenta «Ver la app completa» (no se le esconde nada que pueda usar; solo no se le impone).

## Pantalla (mi decisión)

```
┌───────────────┬─────────────────────────────────────────────┐
│ (avatar) Lucía│                                             │
│ RR. HH.       │      Hola, soy Lucía. ¿En qué te ayudo?     │
│ [+ Conv. nueva]│  [Redacta una oferta…] [Resume este CV…]   │
│ Trabajos      │                                             │
│  · Oferta …  ●│   (mensajes; un trabajo largo = tarjeta     │
│  · Nóminas …  │    con estado y «Ver detalle»)              │
│ Mis archivos  │                                             │
│ ───────────── │  ┌───────────────────────────────────────┐  │
│ (tu cuenta)   │  │ Escribe a Lucía…           📎   Enviar │  │
└───────────────┴──┴───────────────────────────────────────┴──┘
```

- Columna izquierda: el agente, «Conversación nueva», los trabajos (pedidos) de ese agente con su estado, «Mis
  archivos» y la cuenta. En móvil se pliega tras un botón.
- Centro: el hilo `agent:<id>` con los componentes de Chats (burbujas, tarjeta de pedido, adjuntos, escribiendo…).
  Vacío: saludo con el nombre y puesto del agente y 3 sugerencias de su rol.
- Detalle: el panel de pedido existente (informe, archivos, aprobaciones) a la derecha.
- Aprobaciones: la tarjeta del pedido dice «Necesita tu aprobación» o «Esperando a un responsable» según el permiso
  `approvals:decide`; quien puede decidir lo hace en el panel del pedido, sin ir a otra pantalla.

## Enséñale una vez (mi decisión)

- En cada trabajo terminado del hilo: botón «Hazlo siempre así». Abre un cuadro corto: nombre (prellenado con el
  título del trabajo) y «¿Algo que deba recordar?» (texto libre de la persona: «usa siempre la plantilla de la
  empresa», «el tono más cercano»).
- Llama al comando existente `learn` con `task` (el trabajo concreto, no «el último») y `notes`. La habilidad nace
  borrador de la oficina del agente, con las notas de la persona como primera sección; un admin la revisa (y puede
  pasarle la Prueba de empleado) antes de que se use. Mensaje a la persona: «Guardado. Un responsable lo revisa antes
  de que Lucía lo use.»
- Sin teléfono ni voz en esta entrega.

## Enfoques considerados

1. **Pantalla nueva que reutiliza las piezas de Chats** (elegido): poco código nuevo, mismo comportamiento probado
   (tiempo real, historial, pedidos), y el admin no nota cambios.
2. Un «modo simple» dentro de ChatsView con flags: menos archivos, pero ChatsView ya tiene 730 líneas y mezclaría
   dos experiencias.
3. Ocultar entradas del menú según rol: no resuelve el problema (la oficina sigue siendo la portada) y el dueño pidió
   algo tipo ChatGPT, no un menú más corto.

## Lo que queda al constructor

Textos exactos (es/en/pt), sugerencias por rol, estilos dentro de la guía (blanco, azul #0A66C2, IBM Plex Sans,
esquinas ~10px), y la prueba en producción con una cuenta de miembro (crear esa cuenta necesita el permiso del dueño).

## Tres niveles

`GET /me/home` decide la portada según quién entra. Solo es presentación: lo que cada quien puede ver y usar lo
siguen decidiendo los permisos de siempre.

| Nivel (`level`) | Quién | Qué ve al entrar por «/» |
|---|---|---|
| `person` | empleado | chat tipo ChatGPT (`/asistente`) con su agente; con varios, los cambia en la columna izquierda, cada uno con su hilo `agent:<id>` y sus trabajos |
| `department` | responsable de una oficina (`IsLead`, no General) | su departamento: `/d/<oficina>` (archivos, lo que espera revisión, agentes, selector de oficina ya puesto en la suya) |
| `direction` | dueño y administradores (también si lideran un departamento) | la oficina completa, todos los departamentos |

Respuesta: `{view, level, agent_id, agent_ids, office_ids}`. Se añade `level` y se conserva `view` (`simple` solo para
`person` con al menos un agente; `full` en el resto), así un frontend anterior sigue funcionando: ve `simple` + `agent_id`
(el primer agente) y a los líderes les muestra la oficina como antes. `agent_ids`: primero los agentes personales, luego los
del departamento que puede usar; la asistente solo si no hay otro. «Ver la app completa» sigue en la columna del empleado.
Se eligió `/d/<oficina>` para el líder porque ya reúne gente, archivos y aprobaciones de su departamento sin pantallas nuevas.
