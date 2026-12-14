---
name: sql-query-review
description: "Revisa una consulta SQL de solo lectura: corrección, duplicación por uniones, filtros, nulos, rendimiento y legibilidad. Úsala antes de que una consulta alimente un informe o una decisión."
metadata:
  category: data
  builtin: "true"
---
# Revisión de una consulta SQL

## Cuándo usarla
Para detectar errores y riesgos en una consulta antes de confiar en su resultado.

## Pasos
1. Resume lo que la consulta pretende responder y el nivel de detalle de cada fila del resultado.
2. Revisa las uniones (tipo, llaves, multiplicación de filas), los filtros (fechas, estados) y el tratamiento de nulos y de duplicados.
3. Revisa las agregaciones y su granularidad, el orden y los límites, y señala problemas de rendimiento evidentes (columnas innecesarias, funciones sobre columnas filtradas).
4. Entrega una lista de hallazgos por gravedad, cada uno con la línea afectada y una versión sugerida.

## Criterios de calidad
- Cada hallazgo cita la parte exacta de la consulta.
- Se explica el efecto del error sobre el resultado.
- La consulta sugerida mantiene el significado original salvo en lo corregido.

## Límites
Solo lectura: no ejecutes sentencias que modifiquen datos, solo propón consultas SELECT. Deja la revisión como borrador para quien escribió la consulta.
