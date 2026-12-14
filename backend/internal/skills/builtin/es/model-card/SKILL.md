---
name: model-card
description: "Documenta un modelo en una ficha: propósito, datos de entrenamiento, métricas por segmento, límites, riesgos, uso previsto y responsable. Úsala al entregar un modelo o al revisarlo."
metadata:
  category: data
  builtin: "true"
---
# Ficha de modelo

## Cuándo usarla
Para dejar por escrito qué hace un modelo, con qué se entrenó y dónde no debe usarse.

## Pasos
1. Describe el propósito, el uso previsto, los usos no previstos, la versión y la persona responsable.
2. Resume los datos de entrenamiento y de evaluación: origen, periodo, tamaño, particiones y exclusiones.
3. Reporta las métricas generales y por segmento relevante, con el método de evaluación y la comparación contra una línea base.
4. Declara los límites, los sesgos o riesgos conocidos, las condiciones de vigilancia (deriva, reentrenamiento) y el plan si el modelo falla.

## Criterios de calidad
- Las métricas citan el conjunto y el método con que se calcularon.
- Los límites y usos no previstos están escritos con claridad.
- Hay un responsable y una fecha de revisión.

## Límites
Deja la ficha como borrador para revisión de la persona responsable del modelo. No inventes métricas ni declares que el modelo es justo o seguro: reporta solo lo medido.
