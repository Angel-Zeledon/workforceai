---
name: training-data-leakage-review
description: "Revisa fugas de datos en un conjunto de entrenamiento: variables que contienen el futuro o el objetivo, duplicados entre particiones, particiones sin orden temporal y preprocesamiento antes de dividir."
metadata:
  category: data
  builtin: "true"
---
# Revisión de fugas de datos en el entrenamiento

## Cuándo usarla
Para comprobar que las métricas de un modelo no están infladas por información que no existirá al usarlo.

## Pasos
1. Indica el objetivo que se predice, el momento en que se hará la predicción y la fuente de cada variable.
2. Revisa cada variable: ¿existiría su valor en ese momento? Marca las que contienen el objetivo, lo derivan o se registran después.
3. Revisa las particiones: duplicados o entidades repetidas entre entrenamiento y prueba, orden temporal y si el preprocesamiento (escalado, imputación, selección) se ajustó antes de dividir.
4. Concluye con los riesgos de fuga encontrados, su efecto probable en las métricas y cómo corregirlos.

## Criterios de calidad
- Cada variable sospechosa cita la razón por la que podría filtrar información.
- Se distingue una fuga confirmada de una sospecha.
- Las correcciones propuestas se pueden verificar volviendo a evaluar.

## Límites
Trabaja en solo lectura sobre los datos y el código compartidos. Deja el resultado como informe para la persona responsable del modelo; no reentrenes ni cambies variables.
