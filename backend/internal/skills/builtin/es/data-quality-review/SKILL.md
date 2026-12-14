---
name: data-quality-review
description: "Revisa la calidad de un conjunto de datos: completitud, unicidad, validez, consistencia y frescura, con hallazgos priorizados. Úsala antes de que otros equipos consuman una tabla o una fuente."
metadata:
  category: data
  builtin: "true"
---
# Revisión de calidad de un conjunto de datos

## Cuándo usarla
Para saber si una tabla o fuente es confiable antes de usarla o publicarla.

## Pasos
1. Identifica el conjunto: dueño, granularidad, para qué se usa y qué decisión alimenta.
2. Revisa las dimensiones de calidad: completitud (vacíos), unicidad (duplicados y llave), validez (formato y rangos), consistencia (entre tablas o fuentes), frescura (última carga contra lo esperado) y volumen (cambio contra el histórico).
3. Para cada hallazgo indica la columna, cuántos registros afecta según los datos disponibles, la gravedad y el impacto probable en quien lo consume.
4. Propone controles recurrentes: la regla, el umbral, quién recibe el aviso y qué hacer con los registros dudosos.

## Criterios de calidad
- Cada hallazgo cita columna y evidencia; no hay conclusiones sin dato.
- La gravedad se justifica por el uso del conjunto, no por el número de filas.
- Los controles propuestos se pueden automatizar y tienen una persona responsable.

## Límites
Trabaja en solo lectura: no corrijas, borres ni recargues datos. Deja el informe como borrador para la persona responsable del conjunto. No inventes conteos de registros que no se conozcan.
