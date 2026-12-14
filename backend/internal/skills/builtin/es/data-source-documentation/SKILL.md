---
name: data-source-documentation
description: "Documenta una tabla o fuente de datos: propósito, dueño, granularidad, columnas, llaves, linaje, frecuencia de carga y usos conocidos. Úsala para que otros entiendan un conjunto sin preguntar a quien lo construyó."
metadata:
  category: data
  builtin: "true"
---
# Documentación de una tabla o fuente de datos

## Cuándo usarla
Para dejar por escrito qué es una tabla o fuente y cómo se usa.

## Pasos
1. Resume el propósito, el dueño, el sistema de origen y la frecuencia de carga.
2. Indica la granularidad (qué representa una fila) y la llave que la identifica.
3. Describe cada columna: nombre exacto, tipo, significado, valores posibles y si admite vacíos.
4. Añade el linaje (de dónde viene y qué la consume), las restricciones conocidas y las preguntas abiertas.

## Criterios de calidad
- Los nombres de tablas y columnas se citan exactamente como están.
- Cada columna tiene un significado entendible por una persona de negocio.
- Lo que no se pudo confirmar aparece como pregunta abierta, no como hecho.

## Límites
Deja la documentación como borrador para validación del dueño del conjunto. No supongas el significado de una columna que no puedas confirmar y no consultes datos fuera de tu alcance.
