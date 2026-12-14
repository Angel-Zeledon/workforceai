# Requisitos y dimensionamiento

Cifras **orientativas**: dependen del uso (cuántas peticiones de agentes en paralelo, tamaño de los archivos, búsqueda por
significado). Valídelas con una prueba de carga propia antes de producción.

## Tamaños (sin modelos propios)

| | Pequeño | Mediano | Grande |
|---|---|---|---|
| Personas | hasta 500 | 500–2.000 | 2.000+ |
| Departamentos | hasta 20 | hasta 80 | cientos |
| Despliegue | 1 servidor (Compose) o 3 nodos K8s | K8s 3–5 nodos | K8s 6+ nodos, datos gestionados |
| Backend | 2 réplicas (0,25–1 vCPU, 0,4–0,8 GiB) | 3–10 | 6–24 |
| Runtime de agentes | 2 réplicas (0,25–1 vCPU, 0,5–1 GiB) | 3–12 (0,5–2 vCPU, 1–2 GiB) | 6–30 (1–4 vCPU, 2–4 GiB) |
| PostgreSQL 16 | 2 vCPU, 4 GiB, 50 GiB SSD | 4 vCPU, 8–16 GiB, 200 GiB | gestionado, réplica + PITR, 500 GiB+ |
| Redis | 256 MiB | 512 MiB | 1–2 GiB (o gestionado) |
| Almacenamiento S3 | 200 GiB | 1 TiB | por política de retención |
| Perfil Helm | `values.yaml` | `values-medium.yaml` | `values-large.yaml` |

Servidor único (Compose): 8 vCPU, 16 GiB RAM, 200 GiB SSD para el tamaño pequeño.

## Software

Kubernetes ≥ 1.27 con un Ingress controller y StorageClass, **o** Docker ≥ 24 con compose v2. Un certificado TLS de su CA
corporativa (no se necesita Let's Encrypt ni Internet). Reloj sincronizado (NTP): la licencia lo vigila.

## Red

Entrada: 443 al Ingress. Salida: solo hacia sus servidores de modelos, SMTP, IdP, SIEM y, si lo permite, el proveedor externo de
IA elegido (con su proxy). Con `deployment.offline=true` el propio producto rechaza destinos fuera de la red privada.

## GPUs para modelos propios (opcional, orientativo)

Memoria de GPU necesaria para servir (cuantización en paréntesis); más 20–30 % para el contexto largo y varias peticiones.

| Clase de modelo | Ejemplos | GPU recomendada | Notas |
|---|---|---|---|
| Pequeño (3–8 B) | Llama 3.2 3B, Qwen3 8B | 1 × 16–24 GB (L4, A10, RTX 4090) | respuestas rápidas, tareas simples (nivel «small») |
| Mediano (14–32 B) | Qwen3 32B (Q4/FP8) | 1 × 40–48 GB (A100 40GB, L40S) | buen equilibrio para redacción y análisis |
| Grande (70 B) | Llama 3.3 70B (FP8) | 2 × 80 GB (H100/A100) o 4 × 48 GB | nivel «large»; vLLM con tensor-parallel |
| Muy grande (120 B+, MoE) | modelos MoE abiertos | 4–8 × 80 GB | solo con presupuesto de GPU dedicado |
| Embeddings | nomic-embed-text, bge-m3 | CPU o 1 × 8 GB | para búsqueda y memoria locales |

Sin GPU: modelos pequeños en CPU con Ollama sirven para pruebas, no para producción con cientos de personas. La concurrencia real
depende del modelo y del servidor (vLLM sostiene decenas de peticiones simultáneas por GPU grande).
