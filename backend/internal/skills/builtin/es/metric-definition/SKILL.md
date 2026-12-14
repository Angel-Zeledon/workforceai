---
name: metric-definition
description: "Define una métrica de negocio: nombre, fórmula, numerador, denominador, filtros, granularidad, fuente, dueño y casos límite. Úsala para que todos calculen y lean el mismo número."
metadata:
  category: data
  builtin: "true"
---
# Definición de una métrica

## Cuándo usarla
Para fijar una definición única de una métrica antes de usarla en un informe o tablero.

## Pasos
1. Escribe el nombre, la pregunta de negocio que responde y la decisión que apoya.
2. Declara la fórmula exacta: numerador, denominador, filtros, exclusiones, unidad y granularidad de tiempo.
3. Indica la fuente de datos, la frecuencia de actualización y la persona dueña de la métrica.
4. Documenta los casos límite (devoluciones, duplicados, cambios de zona horaria), un ejemplo calculado a mano y cómo se compara con métricas parecidas.

## Criterios de calidad
- La fórmula no deja ambigüedad en periodo ni en población.
- El ejemplo numérico es reproducible con los datos de la fuente.
- Hay una persona dueña de la definición y de sus cambios.

## Límites
Deja la definición como borrador para aprobación de su dueño. No fijes metas ni umbrales que no estén en los datos de la tarea.
