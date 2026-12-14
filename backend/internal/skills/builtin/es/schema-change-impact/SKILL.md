---
name: schema-change-impact
description: "Prepara un cambio de esquema con su análisis de impacto: qué cambia, quién lo consume, compatibilidad, migración, pruebas y plan de vuelta atrás. Úsala antes de renombrar, borrar o cambiar el tipo de una columna."
metadata:
  category: data
  builtin: "true"
---
# Cambio de esquema con análisis de impacto

## Cuándo usarla
Para presentar un cambio en una tabla con lo que rompe y cómo se hace con seguridad.

## Pasos
1. Describe el cambio exacto: tabla, columnas, tipos y la razón del cambio.
2. Lista quién lo consume (consultas, tableros, modelos, otras tablas, equipos) según la información disponible y marca lo que no se pudo verificar.
3. Clasifica la compatibilidad: no rompe nada, rompe a algunos consumidores o rompe a todos, y propone el plan de migración y las fechas de aviso.
4. Añade las pruebas previas, la ventana propuesta y el plan de vuelta atrás.

## Criterios de calidad
- Todo consumidor conocido aparece con su impacto y su responsable.
- El plan de vuelta atrás es concreto, no una intención.
- Los consumidores no verificados se declaran como riesgo abierto.

## Límites
Deja el cambio como solicitud para revisión del dueño de los datos y del comité de cambios. No ejecutes sentencias que modifiquen el esquema ni inventes consumidores que no aparezcan en la información disponible.
