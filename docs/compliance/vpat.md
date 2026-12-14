# Informe de conformidad de accesibilidad (VPAT 2.5 / ACR) — BORRADOR

> BORRADOR — pendiente de revisión y aprobación del dueño. No es un informe verificado por un tercero. No debe
> enviarse a un cliente sin completar las pruebas manuales marcadas «Pendiente».

| Campo | Valor |
|---|---|
| Producto | mymlflow Office (aplicación web, `office.mymlflow.com`; páginas públicas `/estado`, sitio `mymlflow.com/es/office`) |
| Versión evaluada | Rama de preparación de cumplimiento, diciembre de 2026 |
| Norma | WCAG 2.2 niveles A y AA (también mapea a EN 301 549 y a la Sección 508) |
| Método | Revisión automática del código con `eslint-plugin-jsx-a11y` (reglas recomendadas) sobre `frontend/src`, cálculo de contraste de los tokens de color, revisión del marcado de las pantallas principales. **No** se ha hecho todavía una prueba manual con lector de pantalla (NVDA, VoiceOver, JAWS) ni una auditoría externa. |
| Contacto | [COMPLETAR: correo de accesibilidad] |

## Qué se corrigió en esta pasada

- El idioma del documento (`<html lang>`) ahora sigue el idioma elegido (es, en, pt-BR): 3.1.1.
- Enlace «Saltar al contenido» y `<main id="main-content">` enfocable en la aplicación: 2.4.1.
- Las etiquetas flotantes de los agentes en la oficina 3D se pueden alcanzar y activar con teclado (rol de botón, `Enter`/`Espacio`) y tienen nombre accesible: 2.1.1, 4.1.2.
- Filas de la línea de tiempo del proyecto y pestañas del escritorio de trabajo se activan con teclado: 2.1.1.
- Elementos del árbol de dirección con las propiedades ARIA requeridas: 4.1.2.
- Color de aviso (`--warn`) oscurecido de #A86208 a #965606 (150 86 6) para que el texto de aviso llegue a 4,5:1 sobre las superficies grises y azules claras: 1.4.3.
- Página pública `/estado` construida con estado en palabras y símbolo (no solo color), región `status` con aviso educado y botones de 44 px.

## Equivalente accesible de la oficina 3D

La oficina 3D se mantiene. Cada cosa que se ve o se hace allí tiene un equivalente sin 3D:
**«Vista lista»** (selector «Vista 3D / Vista lista» en la barra superior; ruta `/dashboard`) con agentes, tareas,
calidad, costos e informes en tablas y listas; el chat (`/asistente`, `/chats`), «Te necesitan» y las aprobaciones son
pantallas de formularios y listas. Brecha conocida: dentro del lienzo 3D no hay descripción textual de la disposición
espacial; el equivalente es la lista, no una narración del lienzo.

## Resultados por criterio (WCAG 2.2)

Estados: **Compatible**, **Parcialmente compatible**, **No compatible**, **No evaluado** (pendiente de prueba manual).

### Nivel A

| Criterio | Estado | Observaciones |
|---|---|---|
| 1.1.1 Contenido no textual | Parcialmente compatible | Iconos decorativos con `aria-hidden`; falta revisar el texto alternativo de imágenes generadas por agentes y de gráficos. |
| 1.2.x Medios temporales | No evaluado | La plataforma no publica vídeo propio salvo el sitio público; pendiente. |
| 1.3.1 Información y relaciones | Parcialmente compatible | Estructura con encabezados, listas y regiones. 18 etiquetas de formulario no detectadas por el analizador (la mayoría envuelven su campo; falta confirmar caso por caso). |
| 1.3.2 Secuencia con sentido | No evaluado | |
| 1.3.3 Características sensoriales | Compatible | El estado nunca depende solo del color en las pantallas nuevas; revisión parcial del resto. |
| 1.4.1 Uso del color | Parcialmente compatible | Estados con texto y símbolo en `/estado`; falta recorrer el resto. |
| 1.4.2 Control del audio | Compatible | Sonido apagado por defecto. |
| 2.1.1 Teclado | Parcialmente compatible | Corregidos los elementos listados arriba. El analizador aún marca ~30 elementos con clic sin teclado (en su mayoría fondos de diálogos que cierran con clic y ya cierran con Escape); falta confirmar cada uno. El lienzo 3D no se maneja con teclado: usar la Vista lista. |
| 2.1.2 Sin trampa de teclado | No evaluado | |
| 2.1.4 Atajos de teclado de un carácter | No evaluado | |
| 2.2.1 Tiempo ajustable | Parcialmente compatible | Las sesiones se renuevan solas; los avisos temporales no se han medido. |
| 2.2.2 Pausar, detener, ocultar | Parcialmente compatible | Respeta `prefers-reduced-motion` y el ajuste «reducir movimiento» de la oficina. |
| 2.3.1 Tres destellos | Compatible | Sin contenido que destelle. |
| 2.4.1 Saltar bloques | Compatible | Enlace «Saltar al contenido» en la aplicación; en el sitio público ya existía. |
| 2.4.2 Título de la página | Compatible | Cada ruta define título. |
| 2.4.3 Orden del foco | No evaluado | |
| 2.4.4 Propósito del enlace | Parcialmente compatible | |
| 2.5.1 Gestos con puntero | No evaluado | La oficina usa gestos táctiles; la vista lista es el alternativo. |
| 2.5.2 Cancelación del puntero | No evaluado | |
| 2.5.3 Etiqueta en el nombre | Parcialmente compatible | |
| 2.5.4 Activación por movimiento | Compatible | No se usa movimiento del dispositivo. |
| 3.1.1 Idioma de la página | Compatible | Sigue el idioma elegido. |
| 3.2.1 Al recibir el foco / 3.2.2 Al introducir datos | No evaluado | |
| 3.3.1 Identificación de errores | Compatible | Los errores dicen qué pasa y qué hacer, sin texto técnico (`frontend/src/lib/errors.ts`, vigilado por `errors.test.mjs`). |
| 3.3.2 Etiquetas o instrucciones | Parcialmente compatible | Ver 1.3.1. |
| 4.1.2 Nombre, función, valor | Parcialmente compatible | Corregidos los casos listados; 9 usos de roles no estándar solo en el laboratorio de la oficina (`officeLab`, herramienta interna). |

### Nivel AA

| Criterio | Estado | Observaciones |
|---|---|---|
| 1.2.4 / 1.2.5 Subtítulos y audiodescripción | No evaluado | |
| 1.3.4 Orientación | Compatible | Sin bloqueo de orientación conocido. |
| 1.3.5 Identificar el propósito de la entrada | No evaluado | Faltan atributos `autocomplete` por revisar en formularios de cuenta. |
| 1.4.3 Contraste mínimo | Compatible (texto de tokens) | Medido: tinta 16,5:1; secundario 10,8:1; apagado 5,8:1; acento 5,7:1; ok 5,2:1; aviso 5,8:1 (tras el ajuste); error 5,5:1 sobre blanco; los tokens de estado también pasan sobre gris claro y azul claro. No se midieron colores escritos a mano en componentes concretos (p. ej. gráficos). |
| 1.4.4 Cambio de tamaño del texto | No evaluado | |
| 1.4.5 Imágenes de texto | Compatible | El texto es texto. |
| 1.4.10 Reflujo | No evaluado | Diseño responsivo; pendiente de prueba a 320 px. |
| 1.4.11 Contraste no textual | Parcialmente compatible | Anillo de foco azul #0A66C2 (5,7:1); bordes de campos y gráficos sin medir. |
| 1.4.12 Espaciado del texto | No evaluado | |
| 1.4.13 Contenido con hover o foco | No evaluado | |
| 2.4.5 Varias vías | Compatible | Menú, barra de comandos, búsqueda y vista lista. |
| 2.4.6 Encabezados y etiquetas | Parcialmente compatible | |
| 2.4.7 Foco visible | Compatible | `:focus-visible` global con contorno de 2 px. |
| 2.4.11 Foco no oculto (mínimo) (2.2) | No evaluado | |
| 2.5.7 Movimientos de arrastre (2.2) | Parcialmente compatible | El editor de la oficina se arrastra; no hay alternativa de un solo puntero verificada. |
| 2.5.8 Tamaño del objetivo (mínimo) (2.2) | Parcialmente compatible | Los controles nuevos miden 44 px; hay controles antiguos de 28-32 px. |
| 3.1.2 Idioma de las partes | No evaluado | |
| 3.2.3 Navegación coherente / 3.2.4 Identificación coherente | Compatible | Un solo armazón de navegación. |
| 3.2.6 Ayuda coherente (2.2) | No evaluado | |
| 3.3.3 Sugerencias ante errores | Compatible | Ver 3.3.1. |
| 3.3.4 Prevención de errores (legales, financieros, datos) | Compatible | Las acciones sensibles piden aprobación o confirmación. |
| 3.3.7 Entrada redundante (2.2) | No evaluado | |
| 3.3.8 Autenticación accesible (mínimo) (2.2) | Parcialmente compatible | Inicio con usuario y contraseña, SSO y TOTP; se permite pegar. Sin prueba cognitiva. |
| 4.1.3 Mensajes de estado | Parcialmente compatible | `/estado` y varios avisos usan `role="status"`/`aria-live`; falta recorrer el resto. |

## Pendiente para poder firmar este informe

1. Prueba manual con NVDA + Firefox/Chrome y VoiceOver + Safari de los flujos: ingreso, chat (`/asistente`), «Te necesitan», aprobaciones, vista lista.
2. Ejecutar axe sobre las pantallas renderizadas (no se hizo aquí: el entorno no tiene navegador; esta pasada fue sobre el código).
3. Revisar uno por uno los ~30 avisos restantes del analizador y las 18 etiquetas.
4. Prueba de reflujo a 320 px, zoom 200 %, espaciado de texto.
5. Decidir si se contrata una auditoría externa de accesibilidad y quién firma el ACR.

Se reproduce el análisis automático con `npx eslint --no-eslintrc` y una configuración que extienda `plugin:jsx-a11y/recommended` sobre `frontend/src`.
