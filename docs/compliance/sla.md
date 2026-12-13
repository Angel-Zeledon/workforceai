# Acuerdo de nivel de servicio (SLA) — BORRADOR

> **BORRADOR — pendiente de aprobación del dueño.** Los valores son propuestas; nada de esto es un compromiso contractual hasta que se firme. Hoy el despliegue es un único servidor (VPS) sin alta disponibilidad: un objetivo alto exige primero trabajo de infraestructura (ver `gaps.md`).

Responsable: [COMPLETAR] · Versión: 0.1 · Próxima revisión: [COMPLETAR]

## 1. Disponibilidad

| Concepto | Propuesta |
|---|---|
| Objetivo mensual de la aplicación y la API | 99,5 % (realista con un solo servidor; 99,9 % exige redundancia, objetivo, aún no implementado) |
| Medición | Comprobaciones de salud externas (`/healthz`) con [COMPLETAR herramienta]; la página pública `/estado` (en construcción en esta rama) mostrará el estado en vivo |
| Mantenimiento programado | Fuera del cómputo si se avisa con 48 h y es fuera del horario laboral [COMPLETAR huso] |
| Objetivos de recuperación | RPO objetivo 24 h (hoy: respaldo nocturno de Postgres, 14 días); RTO objetivo 8 h. **Ninguno se ha probado todavía.** |

## 2. Soporte

| Concepto | Propuesta |
|---|---|
| Canal | Correo [COMPLETAR]; para clientes con contrato, [COMPLETAR] |
| Horario estándar | Lunes a viernes, [COMPLETAR horas y huso]; festivos de [COMPLETAR país] excluidos |
| Guardia 24x7 para severidad 1 | Objetivo, aún no implementado (hoy no hay rotación de guardia) |

## 3. Severidades y tiempos

| Severidad | Definición | Primera respuesta | Actualizaciones | Resolución o mitigación |
|---|---|---|---|---|
| P1 Crítica | Servicio caído o riesgo de pérdida o exposición de datos de varias empresas | 1 h | cada 2 h | 8 h |
| P2 Alta | Función principal degradada (aprobaciones, chat, agentes) sin alternativa | 4 h laborales | cada día laboral | 2 días laborales |
| P3 Media | Función secundaria afectada, hay alternativa | 1 día laboral | cada 3 días laborales | siguiente versión |
| P4 Baja | Duda, mejora o defecto cosmético | 3 días laborales | a demanda | planificación |

## 4. Exclusiones

- Caídas de servicios que la empresa conecta o elige (modelos de IA con su propia clave, SharePoint/Google Drive, su proveedor de identidad).
- Fuerza mayor, fallos de red del proveedor del VPS, mal uso o configuración del cliente.
- Funciones en versión preliminar y entornos de prueba o demostración.

## 5. Créditos de servicio

[COMPLETAR: porcentaje por tramo de disponibilidad, tope mensual y procedimiento de solicitud. Decisión del dueño con asesoría legal.]

## 6. Incidentes

Los incidentes con impacto se publican en `/estado` (lista gestionada por administradores; en construcción en esta rama) y se gestionan según `policies/respuesta-a-incidentes.md`. Plazo de aviso a clientes por una brecha de datos personales: [COMPLETAR] (el RGPD fija 72 h para notificar a la autoridad).
