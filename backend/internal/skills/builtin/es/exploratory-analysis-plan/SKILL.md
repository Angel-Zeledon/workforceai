---
name: exploratory-analysis-plan
description: "Prepara un análisis exploratorio: pregunta, datos, perfilado, hipótesis, visualizaciones, riesgos de sesgo y criterio para seguir o parar. Úsala antes de modelar o de afirmar algo sobre un conjunto de datos."
metadata:
  category: data
  builtin: "true"
---
# Plan de análisis exploratorio

## Cuándo usarla
Para ordenar la exploración de un conjunto de datos antes de sacar conclusiones o entrenar un modelo.

## Pasos
1. Escribe la pregunta de negocio, quién la hace y qué decisión depende de la respuesta.
2. Describe los datos disponibles y el perfilado inicial: filas, periodo, tipos, vacíos, duplicados, distribuciones y valores atípicos.
3. Lista las hipótesis a contrastar, la visualización o prueba que corresponde a cada una y los riesgos de sesgo (selección, supervivencia, periodo corto).
4. Define el criterio para seguir, replantear o parar, y qué datos faltan para responder bien.

## Criterios de calidad
- Cada hipótesis tiene una forma concreta de contrastarse con los datos.
- Se separan los hallazgos descriptivos de las conclusiones causales.
- Quedan visibles las limitaciones de los datos.

## Límites
Deja el plan como borrador para revisión de la persona responsable del análisis. No afirmes causalidad ni cifras que los datos no respalden.
