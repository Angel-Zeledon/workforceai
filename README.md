# AI Workforce OS

Plataforma on-premise de agentes de IA para corporativos, con licencia (no suscripción): cada empresa conecta el modelo que quiera, con sus propias claves o un modelo local. El sitio alojado es una demo. Qué hay hecho y qué tan real es: [docs/estado-del-producto-2026-12.md](docs/estado-del-producto-2026-12.md).

## Para quién es

**Solo corporativos con varios departamentos.** Cada departamento es una oficina (la Central y RR. HH., Ventas, Contabilidad, Legal…), con sus agentes, archivos, memoria y conversación propios, que no se cruzan con los de otra oficina. El comprador es la empresa y la administran sus responsables.

No es un producto para una persona sola sin empresa (autónomos, freelancers, negocios pequeños) y no hay una opción «solo yo» al registrarse. Dentro del corporativo hay tres niveles de vista:

1. **Empleado**: un chat tipo ChatGPT o Claude (`/asistente`) con su agente, o con sus agentes si tiene varios.
2. **Líder de departamento**: ve y gestiona su departamento (gente, agentes, archivos, aprobaciones).
3. **Dirección** (dueño y administradores): ve todos los departamentos y la Central.

Ante una duda de alcance: «¿sirve a un corporativo con departamentos?».

Oficina virtual 3D donde los empleados son agentes de IA persistentes. Le dices a tu empresa qué necesitas ("prepara una propuesta de $50,000") y ves a Ventas, Legal, Contabilidad, Análisis, Operaciones y la Asistente colaborar en tiempo real, pedir tu aprobación en acciones sensibles y entregar un reporte consolidado.

Fase 1 (lo tangible): sin auth, organización fija `demo`. Contrato completo en [docs/SPEC.md](docs/SPEC.md).

## Arquitectura

- **Backend (Go)**: fuente de verdad. Dominio, API REST, WebSocket, orquestador/scheduler, aprobaciones, auditoría y presupuesto.
- **Agent runtime (Python, FastAPI + CrewAI)**: recibe tarea + contexto y devuelve resultado estructurado y `tool_requests`. No llama sistemas externos; Go decide qué ejecutar.
- **Frontend (Next.js + React Three Fiber)**: oficina 3D y modo dashboard; toda animación deriva de eventos reales del WebSocket.
- **Postgres** (datos) y **Redis**.

```mermaid
flowchart LR
  U[Usuario] --> FE[Frontend<br/>Next.js + R3F :3000]
  FE -- REST /api/v1 --> BE[Backend Go :8080]
  BE -- WebSocket /ws eventos --> FE
  BE -- HTTP /v1/plan, run-task, consult, synthesize --> RT[Agent Runtime<br/>FastAPI + CrewAI :8000]
  BE --> PG[(Postgres)]
  BE --> RD[(Redis)]
  RT -. modo live .-> AN[Anthropic API]
```

Documentación adicional de arquitectura: [docs/architecture/](docs/architecture/). Índice de toda la documentación: [docs/README.md](docs/README.md).

## Cómo levantar

Requisitos: Docker con Compose.

```bash
cp .env.example .env      # opcional; sin cambios corre en simulación
docker compose up --build
```

O con Make: `make up` (con cuentas, segundo plano), `make demo` (demo abierta sin login), `make logs`, `make down`.

| Servicio | URL |
|---|---|
| Frontend (oficina / dashboard) | http://localhost:3000 |
| Backend API | http://localhost:8080/api/v1 (health: `/healthz`) |
| Backend WebSocket | ws://localhost:8080/ws |
| Agent runtime | http://localhost:8000 (health: `/healthz`) |

## Modo simulación vs live

- **Simulación** (por defecto): si no hay `ANTHROPIC_API_KEY` o `SIMULATION=true`, el runtime devuelve resultados guionados y realistas con latencias simuladas. El demo completo funciona sin clave y sin costo.
- **Live**: define `ANTHROPIC_API_KEY` en `.env` (y opcionalmente `MODEL`) y deja `SIMULATION` vacío. El backend aplica `BUDGET_USD` (por defecto 25) y profundidad máxima de delegación 5.

`GET http://localhost:8000/healthz` informa el modo (`simulation` o `live`).

## Cuentas y login

- **Con cuentas** (por defecto en docker-compose, `make up`): login y registro propios con correo y contraseña (sin Google ni otro proveedor). La app muestra `/login` y `/register`; cada registro crea una organización propia (rol owner) con su oficina de agentes. Requiere `JWT_SECRET` (32+ bytes) y `DATABASE_URL`; docker-compose trae un `JWT_SECRET` **solo para desarrollo** (el backend avisa al arrancar): en producción pon el tuyo (`openssl rand -base64 48`) y `ALLOWED_ORIGINS`.
- **Demo abierta** (`make demo`, o `AUTH_ENABLED=false`): sin login, organización fija `demo`. Es lo que usan `make smoke` y `make test-e2e`.
- **Invitar**: menú de administración → Cuenta → *Miembros e invitaciones*. Se genera un enlace `/invite?token=…` que se muestra **una sola vez** y caduca en 7 días (el servidor aún no envía correos: compártelo tú). Roles: owner, admin, member, viewer; un admin solo invita a member/viewer.
- Varias organizaciones por persona: el menú permite cambiar de organización.
- Pendiente de decisión: guardar el refresh token en cookie `HttpOnly` (hoy va en el cuerpo JSON y el navegador lo guarda en `localStorage`), y SSO/SCIM con un proveedor externo.

Contrato en [docs/architecture/08-api.md](docs/architecture/08-api.md) (sección 4). E2E de cuentas: `make test-e2e-auth` contra `make up`.

## Pruebas

```bash
make test       # unit tests backend (Go) y runtime (pytest) + build del frontend
make smoke      # con el stack arriba: escenario de $50,000 de punta a punta (scripts/smoke.sh | scripts/smoke.ps1)
make test-e2e   # Playwright, con el stack arriba (ver e2e/README.md)
make reset      # POST /demo/reset
```

En Windows: `.\scripts\smoke.ps1`.

## Estructura del repo

```
backend/          Go (chi): dominio, API, WS, orquestador, aprobaciones, auditoría
agent-runtime/    Python FastAPI + CrewAI (reemplazable; modo simulación)
frontend/         Next.js + React Three Fiber
e2e/              Playwright (UI + contrato WebSocket); convención data-testid en e2e/README.md
scripts/          smoke.sh / smoke.ps1
docs/             índice en README.md, estado del producto, SPEC.md y architecture/
docker-compose.yml, Makefile, .env.example
```

## Desarrollo por servicio

`make dev-infra` (postgres + redis), `make dev-backend`, `make dev-runtime`, `make dev-frontend`.
