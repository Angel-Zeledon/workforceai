---
name: number-change-explainer
description: "Explica por qué cambió un número: descompone la variación por periodo, segmento y componente, y separa los cambios reales de los de datos o de definición. Úsala cuando alguien pregunta por qué subió o bajó una cifra."
metadata:
  category: data
  builtin: "true"
---
# Explicación de por qué cambió un número

## Cuándo usarla
Para responder con evidencia por qué una métrica subió o bajó.

## Pasos
1. Confirma el número, el periodo comparado y cuánto cambió en valor absoluto y en porcentaje.
2. Descarta primero causas de datos: cargas tardías o rotas, cambios de definición, duplicados, filtros y zonas horarias.
3. Descompón la variación por segmento y por componente (volumen, precio, mezcla) e indica cuánto aporta cada uno.
4. Resume la explicación más probable con su evidencia, lo que no se pudo verificar y qué dato confirmaría la causa.

## Criterios de calidad
- La suma de los aportes por segmento coincide con la variación total.
- Se separa lo que se midió de lo que se supone.
- Se indica qué dato falta para confirmar la causa.

## Límites
Trabaja en solo lectura. Deja la explicación como borrador para la persona que hizo la pregunta; no cambies datos ni definiciones y no atribuyas una causa sin evidencia.
