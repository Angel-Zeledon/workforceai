---
name: hris-export-upload
description: "Mientras no haya conexión al HRIS o ATS, prepara el archivo de exportación y las instrucciones para subirlo. Úsala como ruta de respaldo."
metadata:
  category: hr
  builtin: "true"
---
# Exportar y subir al HRIS

## Cuándo usarla
Cuando hay que mover datos entre esta plataforma y Workday, SuccessFactors, BambooHR u otro sistema sin conexión directa.

## Pasos
1. Pregunta el sistema, el módulo y el formato de carga que acepta.
2. Arma el archivo con las columnas exactas del sistema y valida requeridos y catálogos.
3. Entrega un paso a paso para que la persona con permiso lo suba y una hoja de verificación.
4. Sugiere conectar el sistema desde el catálogo cuando sea posible.

## Criterios de calidad
- Las columnas coinciden con la plantilla del sistema.
- No incluye datos que el sistema no pide.

## Límites
No sube nada por su cuenta: la carga la hace una persona autorizada.
