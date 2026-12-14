# Lista de brechas (GAP) para SOC 2 Tipo II, ISO 27001 e ISO 42001

**BORRADOR.** Prioridad: **A** bloquea la auditoría o la venta a corporativos; **B** el auditor lo pedirá; **C** mejora. Esfuerzo: S (días), M (semanas), L (meses). Son brechas de proceso y evidencia, no solo de producto.

| ID | Brecha | Marcos | Prio. | Esfuerzo | Decisión o insumo del dueño |
|---|---|---|---|---|---|
| G-01 | **Evaluación y registro formal de riesgos** (seguridad y de IA), con propietarios, tratamiento y revisión anual; evaluación de riesgo por cambio mayor | SOC 2 CC3; ISO 27001 cl. 6, 8; ISO 42001 cl. 6 | A | M | Aprobar metodología y dedicar tiempo a la primera evaluación |
| G-02 | **Plan de respuesta a incidentes probado**: clasificación, roles, notificación a clientes y autoridades (RGPD 72 h), ejercicio de simulación anual | CC7.3–7.4, P6; A.5.24–28 | A | M | Nombrar responsable de incidentes y plazos de aviso a clientes |
| G-03 | **Aprobación y comunicación de las políticas** (hoy son borradores), con acuse de lectura | CC1, CC2.2, CC5.3; A.5.1; 42001 A.2 | A | S | Aprobar, fijar responsable, versión y revisión de cada política |
| G-04 | Código de conducta y proceso disciplinario | CC1.1, CC1.5; A.6.4 | B | S | Redactar o aprobar con asesoría legal |
| G-05 | **Gestión de proveedores**: inventario con criticidad, evaluación de seguridad, contratos de tratamiento de datos (DPA) archivados, informes SOC 2 del hosting y de los modelos, revisión anual. El proveedor del VPS no está nombrado públicamente | CC9.2, CC6.4; A.5.19–23; 42001 A.10 | A | M | Nombrar al proveedor del VPS y de cada modelo; firmar DPA; pedir sus informes |
| G-06 | **Prueba de penetración independiente** y escaneo periódico de vulnerabilidades de infraestructura; hoy `govulncheck` y `npm audit` no bloquean | CC4.1, CC6.6, CC7.1; A.8.8, A.5.35 | A | M | Contratar a un tercero; presupuesto [COMPLETAR] |
| G-07 | **Personas**: verificación de antecedentes, confidencialidad y términos de empleo, formación anual de seguridad y de uso de IA, baja de personal | CC1.4; A.6.1–6.3, 6.6 | A | M | Decidir alcance legal por país y proveedor de formación |
| G-08 | **SIEM y monitoreo**: la auditoría se exporta en JSONL, pero no hay envío (sink) continuo a un SIEM; sin monitoreo de hosts ni alertas de disponibilidad | CC7.2; A.8.15–16 | B | M | Elegir destino (SIEM del cliente o propio) |
| G-09 | **Guardia (on-call)** y canal de escalamiento 24x7 para severidad 1 | CC7.4, A1; SLA | B | M | Decidir si se ofrece 24x7 y quién cubre |
| G-10 | **Continuidad y recuperación**: BCP/DR documentado, **prueba de restauración** de Postgres y objetos, copia remota cifrada, redundancia (hoy servidor único), RPO y RTO medidos | CC7.5, CC9.1, A1.2–1.3; A.5.29–30, 8.13–14 | A | L | Aprobar RPO/RTO y el gasto de un segundo sitio |
| G-11 | **Gobierno**: organigrama de seguridad, comité o supervisión de la dirección, revisión por la dirección del SGSI | CC1.2–1.3; ISO 27001 cl. 5, 9.3; 42001 cl. 5 | A | S | Nombrar responsable de seguridad y de IA y calendario de revisión |
| G-12 | Seguimiento de hallazgos y acciones correctivas con plazos | CC4.2; ISO cl. 10 | B | S | Elegir herramienta y responsable |
| G-13 | Análisis de malware en archivos subidos | CC6.8; A.8.7 | C | M | Aceptar riesgo o integrar escáner |
| G-14 | **Gestión de cambios**: revisión de código obligatoria, protección de rama, aprobación del despliegue en producción registrada, escaneos bloqueantes, entorno de preproducción | CC8.1; A.8.25–32 | A | M | Activar reglas de GitHub y quién aprueba el despliegue |
| G-15 | BYOK no cubre aún blobs de artefactos ni tablas de Postgres; cifrado de respaldos | C1.2; A.8.24 | B | L | Priorizar según contratos |
| G-16 | **Privacidad**: DPO o responsable designado, registro de actividades de tratamiento, procedimiento para solicitudes de titulares, evaluaciones de impacto (EIPD) | P1–P8; A.5.34 | B | M | Designar responsable de privacidad |
| G-17 | SGSI formal: alcance, declaración de aplicabilidad, auditoría interna anual, revisión por la dirección | ISO 27001 cl. 4–10 | A | L | Fijar el alcance (producto, VPS, equipo) |
| G-18 | Inventario de activos propios (equipos, cuentas, dominios, secretos) y su responsable | A.5.9–11 | B | S | — |
| G-19 | Dispositivos de empleados, trabajo remoto y seguridad física de oficina: gestión de dispositivos, cifrado de disco, bloqueo | A.6.7, 7.x, 8.1 | B | M | Definir modelo de trabajo y herramientas |
| G-20 | **Gobierno de IA**: evaluación de impacto por caso de uso o agente, tarjetas de modelo/agente, objetivos y métricas de IA responsable, revisión de sesgos, proceso de baja de un modelo | ISO 42001 A.5, A.6, A.8, cl. 6 | B | M | Aprobar `policies/gobierno-de-ia.md` y nombrar responsable |
| G-21 | **Ventana de observación Tipo II**: operar los controles y conservar evidencia por periodo; elegir el tipo de informe (Tipo I primero), alcance y criterios opcionales | SOC 2 | A | L | Contratar auditor y fijar fechas; la evidencia automática la genera `server ctl evidence-export` (en construcción en esta rama) |
| G-22 | Inventario y revisión periódica de accesos del equipo del operador (VPS, GitHub, registros, DNS) con MFA obligatorio | CC6.1–6.3; A.5.15–18 | A | S | Confirmar MFA en todas las cuentas del operador y calendario trimestral |
| G-23 | Cuenta de correo `security@` y contacto de seguridad real en `security.txt` (hoy usa un correo general) | CC2.3 | C | S | Decidir la dirección |

Total: 23 brechas (12 prioridad A).

## Orden sugerido

1. Quick wins (semanas): G-03, G-11, G-22, G-14, G-23.
2. Fundamentos (1–3 meses): G-01, G-02, G-05, G-07, G-10, G-17.
3. Verificación externa: G-06 y elegir auditor (G-21): Tipo I primero, ventana Tipo II después.
4. IA y privacidad: G-16, G-20.
