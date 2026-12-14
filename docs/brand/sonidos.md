# Sonidos de la marca

Conjunto propio de sonidos cortos, sintetizados en el navegador con la Web Audio API: sin archivos de audio, sin licencias, sin recursos externos (funciona sin internet y on-premise). Ninguno imita ni deriva de sonidos de otros productos.

Código: `frontend/src/lib/brandSoundLogic.ts` (tabla `SOUNDS`, reglas puras), `brandSound.ts` (síntesis) y `useBrandSounds.ts` (cuándo suena; se monta una vez en `AppShell`).

## El motivo

Una frase de tres notas, cálida y tranquila: tercera mayor ascendente y luego una cuarta (**Do5 - Mi5 - La5**: 523,25 / 659,25 / 880 Hz). Los demás sonidos son porciones o versiones suavizadas de las mismas notas, para que suenen a una sola marca.

| Sonido | Cuándo | Notas (inicio ms / duración ms / onda) | Pico máx. | Eco | Duración |
|---|---|---|---|---|---|
| `welcome` | Al entrar (una vez por sesión) | Do5 0/170 triángulo, Mi5 120/170 triángulo, La5 240/300 seno | 0,11 | 0,28 | ~540 ms |
| `success` | Algo salió bien: encargo terminado, aprobación concedida | Mi5 0/150 triángulo, La5 110/240 seno | 0,10 | 0,25 | ~350 ms |
| `attention` | «Te necesitan» sube (algo espera tu aprobación) | La4 0/190 seno, Do5 150/230 seno (tercera menor ascendente, nunca alarmante) | 0,08 | 0,30 | ~380 ms |
| `sent` | Al enviar un mensaje (apagado por defecto) | Do6 0/150 seno | 0,05 | 0,10 | ~150 ms |

Envolvente de cada nota: ataque de 10 ms y caída exponencial. Cola: retardo de 130 ms, realimentación 0,3 y filtro paso bajo a 2,4 kHz. El nivel de cada nota es una fracción del pico (`level`), y el pico se multiplica por el control de volumen (0 a 1). Nunca supera 0,12.

## Reglas de respeto

- Activos por defecto: `welcome`, `success` y `attention`, a volumen 0,6. `sent` está apagado.
- Máximo un sonido cada 2 s: lo que llega dentro de esa ventana es parte de la misma ráfaga y no suena.
- Solo con la pestaña visible; `attention` puede sonar en segundo plano si la persona lo activa.
- El audio se crea o reanuda solo tras un gesto del usuario (política de autoplay); si el navegador lo bloquea, no hay error ni sonido. El `welcome` espera hasta 15 s al primer gesto.
- Los eventos de los primeros 4 s tras abrir la app no suenan (es la carga inicial).

## Ajustes

Ajustes › Apariencia e idioma › «Sonidos de la marca»: interruptor general, volumen, un interruptor por sonido con botón «Probar» y la opción de avisar «Te necesitan» en segundo plano. Se guarda por persona en este dispositivo (`wf.sounds.v1`).

**Pendiente:** el interruptor para toda la empresa (administración) no existe aún, porque no hay un almacén de preferencias de interfaz de la organización. La lógica ya admite `orgDisabled` (`mayPlay`); falta el campo en el backend.

## Para ajustar el sonido

Cambie las notas, tiempos y niveles en la tabla `SOUNDS` de `brandSoundLogic.ts`. La prueba `brandSoundLogic.test.mjs` exige duración entre 150 y 600 ms y pico máximo de 0,12.
