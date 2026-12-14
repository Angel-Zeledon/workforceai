---
name: data-contract-draft
description: "Redacta un contrato de datos entre quien produce y quien consume un conjunto: esquema, significado, calidad esperada, frecuencia, manejo de cambios y responsables. Úsala al abrir un conjunto a otros equipos."
metadata:
  category: data
  builtin: "true"
---
# Borrador de contrato de datos

## Cuándo usarla
Para acordar por escrito qué entrega un equipo y qué puede esperar quien lo usa.

## Pasos
1. Identifica al productor, a los consumidores y el conjunto de datos que cubre el contrato.
2. Define el esquema (columnas, tipos, llave, vacíos permitidos) y el significado de cada campo.
3. Fija los compromisos de calidad y servicio: frescura, completitud, unicidad, horario de entrega y qué se hace cuando se incumplen.
4. Describe cómo se avisan y versionan los cambios, la clasificación de datos personales y los responsables de cada parte.

## Criterios de calidad
- Cada compromiso es medible y tiene una forma de comprobarse.
- Los campos con datos personales o sensibles están marcados.
- El contrato dice quién responde cuando algo se incumple.

## Límites
Deja el contrato como borrador para firma de las personas responsables de ambos equipos. No fijes umbrales ni plazos que no se hayan acordado: márcalos como propuesta.
