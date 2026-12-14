# Documentación

Punto de entrada a lo que hay en `docs/`. El sitio público vive ahora en mymlflow.com (repo mlflow, `apps/site`: documentación de Office en `/docs/office`, con el centro de confianza) y la guía de uso en learning.mymlflow.com (`apps/learn`, cursos de Oficinas).

## Empieza por aquí

| Documento | Para qué |
|---|---|
| [estado-del-producto-2026-12.md](estado-del-producto-2026-12.md) | Mapa de módulos: dónde está cada cosa en el código y qué tan real es (hecho, parcial, solo simulado, falta). |
| [../CLAUDE.md](../CLAUDE.md) | Modelo de negocio (on-premise con licencia), para quién es el producto y reglas de trabajo. |
| [SPEC.md](SPEC.md) | Contrato original del producto. |
| [DEPLOY.md](DEPLOY.md) | Despliegue con Docker Compose. |

## Por tema

- **Arquitectura**: [architecture/](architecture/) (identidad, gobierno, memoria, canales, capacidades de los agentes…). Algunas páginas son anteriores a lo último en `main`: revisa la fecha de cada una antes de fiarte.
- **Negocio y departamentos**: [auditoria-negocio/](auditoria-negocio/) (completitud de los 13 departamentos, aprobaciones, datos, adopción).
- **Competencia y estrategia**: `competitive-review-2026-12-*.md` (la más reciente: [on-premise y lo que sigue](competitive-review-2026-12-onprem-y-siguientes.md)).
- **Seguridad y cumplimiento**: [compliance/](compliance/) (borradores de SOC 2, ISO 27001 e ISO 42001; ninguna certificación existe) y [seguridad-datos-y-retencion.md](seguridad-datos-y-retencion.md).
- **Operación**: [runbooks/](runbooks/) (Microsoft 365, Slack y Gmail, API propia) y [qa/](qa/).
- **Planes y diseños**: [plans/](plans/), [superpowers/](superpowers/), [prompts/](prompts/).
- **Para continuar el trabajo**: [NEXT_SESSION.md](NEXT_SESSION.md).
