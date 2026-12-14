# Paquete de preparación para SOC 2 Tipo II, ISO/IEC 27001 e ISO/IEC 42001

**Estado: BORRADOR.** Este paquete prepara la auditoría; **no es una certificación ni una declaración de cumplimiento**.
Ninguna de las tres certificaciones existe hoy. El dueño contrata al auditor; aquí está todo lo demás.

## Contenido

| Documento | Para qué sirve |
|---|---|
| `control-matrix.md` | Cada control de SOC 2 (CC1–CC9, A1, C1, PI1, P), ISO 27001:2022 Anexo A e ISO 42001 Anexo A, con lo que el producto hace hoy, dónde está la evidencia y su estado (Cubierto / Parcial / Brecha). |
| `gaps.md` | Lista priorizada de lo que falta (procesos y evidencia) y qué decisión del dueño necesita cada punto. |
| `sla.md` | Borrador de acuerdo de nivel de servicio. |
| `policies/` | Nueve políticas base en español, en borrador, pendientes de aprobación del dueño. |
| `vpat.md` | Borrador de ACR/VPAT de accesibilidad: resultados por criterio y pendientes. |
| `evidencia-automatica.md` | Qué contiene el paquete de evidencia firmado, cómo exportarlo y verificarlo, y cómo se publican incidentes en `/estado`. |

## Cómo usarlo

1. El dueño revisa `gaps.md` y decide los puntos marcados «Decisión del dueño».
2. El dueño aprueba (o corrige) cada política: fija responsable, versión y fecha de revisión, y la comunica a los empleados. Una política sin aprobar no cuenta como evidencia.
3. Para un SOC 2 Tipo II hace falta operar los controles durante una ventana de observación (normalmente 3 a 12 meses) y conservar evidencia de cada periodo. La evidencia automática de máquina se obtiene con `server ctl evidence-export` (paquete `backend/internal/evidence`, **en construcción en esta rama**). Las páginas públicas `/estado` y `/confianza/estado-de-cumplimiento` también están **en construcción en esta rama**.
4. Antes de afirmar algo en público, comprobar que sigue siendo verdad en el código (las rutas de evidencia de la matriz se verificaron al escribirla; vuelva a comprobarlas en cada revisión).

## Reglas de honestidad

- Se dice «en preparación», nunca «certificado» ni «conforme».
- Lo que es objetivo y no existe se marca «objetivo, aún no implementado».
- El despliegue público actual es un único VPS compartido; el aislamiento entre empresas es lógico (Postgres con seguridad a nivel de fila), no una instancia por cliente.
