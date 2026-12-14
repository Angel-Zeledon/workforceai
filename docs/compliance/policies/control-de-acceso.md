# Política de control de acceso

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]

## 1. Alcance
Acceso al producto (por parte de las empresas clientes y su gente) y acceso del equipo operador a la infraestructura, el código y los datos.

## 2. Acceso al producto (hoy)
- **Identidad:** correo y contraseña (Argon2id, 10 a 128 caracteres, bloqueo de 15 min tras 5 fallos), inicio de sesión único con OpenID Connect, aprovisionamiento SCIM 2.0. SAML no está implementado.
- **Verificación en dos pasos (TOTP):** una empresa puede exigirla a todos sus miembros; también puede imponer SSO y desactivar contraseña (los owners conservan contraseña como acceso de emergencia).
- **Roles:** owner, admin, member, viewer, con permisos `recurso:acción` comprobados en el servidor en cada petición. Un admin no se asigna roles superiores ni cambia el suyo; el último owner no se puede quitar.
- **Funciones de dirección** separadas que se asignan a personas sin hacerlas administradoras: dirección de negocio, administración de la plataforma (TI), cumplimiento y finanzas.
- **Alcance por oficina:** cada departamento ve solo lo suyo; los líderes ven su rama del árbol. Las carpetas tienen acceso por persona.
- **Archivos de SharePoint/Drive:** el agente solo lee lo que esa persona puede leer.
- **Revisión de accesos:** campañas de revisión con decisión por revisor, reasignación, cierre y exportación (`/access-reviews`). Frecuencia recomendada: trimestral.
- **Baja:** al desactivar a una persona por SCIM se quita su membresía y se revocan sus sesiones en esa empresa de inmediato.

## 3. Acceso del operador (reglas)
- Cuentas nominales, nunca compartidas, con verificación en dos pasos en el proveedor del VPS, GitHub, el registro de contenedores, DNS y correo (obligatoriedad: objetivo, aún no verificada, ver G-22).
- Acceso a producción (SSH, base de datos, `server ctl`) solo para quien lo necesita y solo para tareas operativas; los comandos `ctl` registran la acción.
- Los datos de clientes no se leen ni se copian fuera de producción salvo con orden del cliente o necesidad de soporte aprobada por escrito.
- Revisión trimestral de quién tiene acceso (objetivo, aún no implementado; procedimiento por definir).
- Secretos: nunca en el repositorio; se rotan según `docs/DEPLOY.md` («Rotar secretos»).

## 4. Principios
Mínimo privilegio, separación de funciones, aprobación por el responsable para accesos elevados, retirada en el mismo día de la baja de una persona del equipo.
