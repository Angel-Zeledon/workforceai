---
name: experiment-comparison
description: "Compara experimentos de modelos o de pruebas: configuración, datos, métricas, variación entre corridas y cuál conviene avanzar. Úsala al decidir entre varias versiones de un modelo o de una hipótesis."
metadata:
  category: data
  builtin: "true"
---
# Comparación de experimentos

## Cuándo usarla
Para decidir con evidencia cuál experimento o versión conviene avanzar.

## Pasos
1. Lista los experimentos con su configuración, los datos usados, la fecha y quién los corrió.
2. Comprueba que sean comparables: mismos datos de evaluación, misma métrica y misma línea base.
3. Compara las métricas con su variación entre corridas o su intervalo de confianza, y revisa costo, tiempo y complejidad.
4. Recomienda cuál avanzar, qué dudas quedan y qué experimento siguiente las resolvería.

## Criterios de calidad
- Una diferencia pequeña no se presenta como ganadora si cae dentro de la variación.
- Cada número cita el experimento y el conjunto de evaluación.
- Se declara lo que no es comparable.

## Límites
Deja la comparación como recomendación para la persona responsable del modelo. No corras experimentos nuevos ni cambies configuraciones: propón el siguiente paso.
