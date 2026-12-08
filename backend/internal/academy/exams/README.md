# Bancos de examen (solo en el servidor)

Un fichero por certificación con examen: `lider.json`, `direccion.json`. La de empleado se retiró (2026-12-07): ahora es
una formación corta con constancia, sin examen. Su banco `empleado.json` ya no se distribuye (queda en el historial de git) y
`Embedded()` no carga bancos de certificaciones retiradas; los certificados ya emitidos siguen siendo válidos y verificables. Se embeben en el binario
(`go:embed`) y nunca viajan al navegador con su respuesta.

```json
{ "cert": "empleado", "questions": [
  { "id": "e-001", "module": "primeros-pasos", "q": "…",
    "options": ["correcta", "…", "…", "…"], "why": "…" } ] }
```

Reglas (las comprueba `go test ./internal/academy`):

- La primera opción es la correcta: el servidor baraja y guarda el orden mostrado.
- `id` único en el banco; `cert` igual al nombre del fichero; al menos 3 opciones distintas y no vacías (4 en las reales).
- `module` es un módulo de esa ruta en `units.json` (se genera desde `frontend/src/content/capacitacion/*.json`
  con `go run ./internal/academy/gen`, desde `backend/`).
- Al menos 60 preguntas y todos los módulos cubiertos; ninguna igual a una pregunta de práctica.

Mientras un banco falte o sea inválido, la certificación se publica como `available: false` en
`GET /api/v1/academy/certifications` y `POST /academy/exams` responde 409; el resto sigue funcionando.
