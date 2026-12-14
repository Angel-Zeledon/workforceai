---
name: sanctions-pep-screening
description: "Coteja un cliente o proveedor contra las listas que carga la empresa y no declara «sin coincidencias» si no hay lista. Úsala en altas y renovaciones."
metadata:
  category: compliance
  builtin: "true"
---
# Cribado de sanciones y PEP

## Cuándo usarla
Al dar de alta o renovar a un cliente, proveedor o beneficiario.

## Pasos
1. Verifica qué listas de sanciones y PEP están cargadas y su fecha de actualización.
2. Si no hay listas, di que no se pudo cribar y a quién avisar.
3. Coteja nombre, identificación y país con coincidencias exactas y aproximadas.
4. Entrega las coincidencias con el nivel de confianza para revisión humana.

## Criterios de calidad
- Cita lista y fecha de cada coincidencia.
- Nunca escribe «sin coincidencias» sin una lista vigente.

## Límites
Una coincidencia no es una conclusión: la revisa una persona de cumplimiento.
