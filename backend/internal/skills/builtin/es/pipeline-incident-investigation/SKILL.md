---
name: pipeline-incident-investigation
description: "Investiga una incidencia de un pipeline de datos: síntoma, ventana de tiempo, tablas y consumidores afectados, causa probable y siguiente paso. Úsala cuando una carga falla, se retrasa o entrega datos incorrectos."
metadata:
  category: data
  builtin: "true"
---
# Investigación de una incidencia de pipeline

## Cuándo usarla
Para ordenar la investigación de una carga que falló, llegó tarde o entregó datos incorrectos.

## Pasos
1. Describe el síntoma: qué se esperaba, qué ocurrió, desde cuándo y quién lo detectó.
2. Acota la ventana de tiempo y lista las tablas, los tableros y las personas que consumen esos datos.
3. Recorre el pipeline de origen a destino y anota en cada etapa la evidencia (registros, conteos, horas, mensajes) que confirma o descarta una causa.
4. Propone la causa más probable, el siguiente paso de verificación, quién debe enterarse y cómo se corregirían los datos afectados.

## Criterios de calidad
- Cada causa descartada o probable lleva su evidencia.
- Se distingue lo que se sabe de lo que se supone.
- Quedan claros el alcance (qué datos y qué consumidores) y el siguiente responsable.

## Límites
Investiga solo con lectura: no reinicies cargas, no corrijas ni borres datos. Deja las acciones correctivas como propuesta para la persona de guardia o responsable del pipeline.
