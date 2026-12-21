# Labs: revisión pantalla por pantalla (2026-12-20)

Ocho agentes recorrieron Labs en una copia local, cada uno con un grupo de pantallas. Un archivo por grupo, con pasos,
causa en el código (`archivo:línea`), arreglo propuesto, y al final lo cubierto y lo **no cubierto**.

| Archivo | Pantallas | ALTA | MEDIA | BAJA |
|---|---|---|---|---|
| `g1.md` | Datos, preparación, etiquetado | 4 | 16 | 8 |
| `g2.md` | Entrenamiento y asistentes | 9 | 12 | 9 |
| `g3.md` | Resultados, análisis, ciencia | 11 | 13 | 9 |
| `g4.md` | Modelos y despliegue | 2 | 7 | 6 |
| `g5.md` | Explorar, SQL, paneles, catálogo | 17 | 19 | 15 |
| `g6.md` | IA generativa y agentes | 7 | 19 | 20 |
| `g7.md` | Flujos, programaciones, código | 8 | 17 | 15 |
| `g8.md` | Ajustes, cuentas, accesos | 2 | 10 | 15 |

**Son hallazgos de los agentes, no todos comprobados de nuevo.** Los marcados «seen once» hay que repetirlos antes de
arreglarlos. Algunos aparecen en dos grupos (series temporales en g2, g3 y g4). Las capturas no se guardaron aquí.
No está confirmado que sean los mismos errores que el dueño vio en producción: no hubo acceso a sus registros.

## Ya corregido en la rama `fix/labs-prod-bugs`

- Base de datos ocupada que congelaba toda la app, y sesión que se cerraba sola (`deae79929`).
- Mensajes de los límites de la demo, copiar en http y errores en crudo (`592f4d900`).
- Un entrenamiento cancelado o perdido ya no bloquea a los demás; lo corto pasa primero (`e64b24b48`).
- Números, listas y filtros (commit «numbers, lists and filters keep what was typed»). De las ALTA:
  - g1: la coma en «es uno de».
  - g5: filtro ilegible que se ignoraba; «sí» que filtraba por falso; columna inexistente que devolvía datos inventados;
    columnas con acentos; consulta guardada sin columnas; filtro con coma decimal o «entre» a medias; jerarquía de
    columnas; límite de frescura con coma.
  - g6: presupuesto del endpoint, límites de calidad y presupuesto de evaluación, presupuesto del agente.
  - Además (MEDIA): presupuesto mensual negativo, cajas numéricas del agente, disparador que quedaba en 1 segundo.

Estos últimos tienen pruebas automáticas, pero no se han vuelto a probar en el navegador.

## Orden propuesto para lo que falta

1. **Datos personales:** enmascarado de IBAN y guardarraíles de tarjetas (g6); «Público» mal explicado (g4); «Ver como» (g8).
2. **Resultados falsos:** prueba t pareada y de dos muestras, «mejor modelo» al azar o el peor, «Y si» (g3); retención 100
   veces menor, apilados, enlace público, medida que mueve sus filtros (g5); horizonte ignorado (g2).
3. **Pérdida de datos:** exportar etiquetas y «Saltar» (g1); texto de una solicitud guardado en otra (g7); acentos
   destruidos y RAG «recursive» (g6); «Añadir: sin vacíos» (g5).
4. **No funciona:** Flujos y reentrenamiento programado (g7); series temporales (g2, g3, g4); Kaplan-Meier, Cox y Prophet
   (g3); enlaces `/c/` de clientes (g8); «Enviar ahora», Markdown y columnas del catálogo (g5).
5. MEDIA y BAJA, y las partes no cubiertas.

Otros campos con el mismo fallo de la coma, sin revisar: presupuestos de `ragops`, `PipelineDialog`, `servingUi`,
`DriftReports`, `PublicFormCard`, `LlmCandidatesPanel`, `TrialActionDialog`, `FairnessDecisionPanel`, y en agentes
`PublishTab`, `MemoryTab` y `EvalsTab`. Usar `lib/numberText.ts` y `components/ui/DraftInputs.tsx`.

Fallos de pruebas ya presentes en `main`: `i18n.test.tsx` (`errors`, `help`), 5 casos «spanner» de `test_queries_unit.py`
y `test_audit_export.py::test_member_changes_emit_events`.

Pendiente de ver en vivo: cancelar un entrenamiento real. Sin arreglar: los trabajos de GPU esperan para siempre si no
hay un trabajador con GPU.

## Cómo probar

`handoff/testrig/build-py.sh` crea la imagen de Python. Para la web, usar `node:22` con el código copiado dentro del
contenedor: sobre la carpeta compartida del Mac, tsc y algunas pruebas fallan sin motivo real.
