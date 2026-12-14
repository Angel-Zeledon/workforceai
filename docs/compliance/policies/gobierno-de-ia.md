# Política de gobierno de la inteligencia artificial

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]
> Referencia: ISO/IEC 42001 (en preparación; sin certificación).

## 1. Principios
1. **Supervisión humana proporcional al riesgo.** Hoy: niveles de autonomía y confianza por agente (`docs/architecture/trust-ladder.md`), aprobaciones humanas para lo sensible, clases de riesgo de herramientas (LEER, BORRADOR, ESCRIBIR, DESTRUCTIVO) y tope de gasto.
2. **Control en el servidor.** El modelo solo puede hacer lo que el backend autoriza; el texto no confiable no amplía permisos.
3. **Transparencia.** La persona ve qué agente respondió y puede revisar la traza (enmascarada) y la evidencia de las afirmaciones (`docs/architecture/evidence-chain.md`).
4. **Parada inmediata.** Interruptor por empresa y por departamento.
5. **Minimización y privacidad.** Enmascarado de identificadores antes de salir al modelo, retención cero y región exigibles, llave propia.
6. **Calidad medida.** Evaluaciones, ensayos y puntaje de calidad antes y durante la operación (`internal/evalcenter`, `internal/quality`).

## 2. Ciclo de vida de un agente o modelo
1. **Alta:** objetivo, departamento, herramientas y permisos mínimos; catálogo y registro de cambios (`internal/agentcatalog`, `internal/agentchange`, `internal/agenthistory`). Los agentes de otras plataformas se registran y se gobiernan igual.
2. **Evaluación de impacto** por caso de uso (personas afectadas, decisiones, datos, sesgos): objetivo, aún no implementado (G-20).
3. **Verificación:** pruebas y ensayo antes de ganar autonomía.
4. **Operación:** monitoreo de anomalías, costos y calidad; revisión de las aprobaciones.
5. **Cambio de modelo o proveedor:** es un cambio mayor (`gestion-de-cambios.md`) y requiere revisión de proveedores.
6. **Baja:** retirar permisos y conexiones, conservar el historial.

## 3. Reglas
- Ningún agente toma decisiones con efecto legal o laboral sobre personas sin aprobación humana documentada.
- Los datos personales sensibles no se envían a un proveedor sin contrato de no retención y acuerdo de tratamiento, y los departamentos que los manejan lo configuran explícitamente.
- Los incidentes de IA (fuga, acción no autorizada, alucinación con consecuencias) siguen `respuesta-a-incidentes.md`.

## 4. Roles y revisión
Responsable de IA: [COMPLETAR] (objetivo, aún no designado). Revisión anual de esta política, de los riesgos de IA (G-01) y de las métricas de IA responsable (objetivo, aún no implementado).
