# Instalación

## Opción A. Kubernetes (Helm)

```bash
helm install workforce deploy/helm/workforce -n workforce --create-namespace \
  --set global.host=ia.suempresa.com \
  --set global.imageRegistry=registry.suempresa.local/workforce \
  --set ingress.className=nginx --set ingress.tls.secretName=ia-tls \
  --set deployment.onPremRegion=mx
```

* PostgreSQL, Redis y almacenamiento S3 (RustFS) vienen incluidos (`*.bundled=true`). Para sus propios servicios:
  `postgresql.bundled=false` + `externalDatabase.existingSecret` (clave `database-url`), `objects.bundled=false` +
  `objects.external.*` (MinIO, Ceph RGW, StorageGRID…), `redis.bundled=false` + `externalRedis.existingSecret`.
* **Secretos**: si no indica `secrets.existingSecret`, el chart genera valores aleatorios estables entre actualizaciones. En
  producción use Vault / External Secrets / Sealed Secrets con las claves `jwt-secret`, `runtime-token`, `connections-kek`,
  `postgres-password`, `redis-password`, `s3-access-key`, `s3-secret-key`, `sandbox-token`.
  **Respalde `connections-kek` fuera del clúster**: sin ella las claves guardadas de los proveedores no se pueden leer.
* Seguridad: pods sin privilegios (Pod Security «restricted»: no root, sistema de archivos de solo lectura, sin capacidades),
  NetworkPolicies de «todo denegado» y reglas mínimas (`networkPolicy.*`), HPA y PodDisruptionBudget del backend, frontend y runtime.
* Salida del runtime hacia modelos: `networkPolicy.modelEgressCIDRs=["10.20.0.0/16"]` (su red de GPUs). A Internet solo con
  `networkPolicy.allowInternetEgress=true` y sin modo sin conexión.
* Perfiles: `-f values-medium.yaml`, `-f values-large.yaml`, `-f values-airgap.yaml`.
* Validación sin clúster: `helm lint deploy/helm/workforce --set global.host=x` y `helm template …`.

## Opción B. Un servidor (Docker Compose)

```bash
cd deploy/onprem
cp /ruta/server.crt tls/server.crt && cp /ruta/server.key tls/server.key   # certificado de su CA
cp /ruta/acme.wflic license/license.wflic                                   # opcional: también se sube en la pantalla
./install.sh ia.suempresa.com
```

`install.sh` genera `.env` con secretos aleatorios (guarde `CONNECTIONS_KEK` aparte), valida `docker compose config` y levanta todo.
Compruebe con `docker compose exec backend server ctl doctor`.

## Primer arranque

1. Abra `https://<su dominio>` y cree la cuenta de administración.
2. **Administración › Licencia**: suba el archivo `.wflic` (sin licencia el producto está en solo lectura).
3. **Ajustes › Modelos**: configure su modelo (ver [modelos.md](modelos.md)).
4. Configure el inicio de sesión único (SSO/SCIM) si lo usa ([seguridad.md](seguridad.md)).

## Construir las imágenes para on-premise

El frontend se construye con `--build-arg NEXT_PUBLIC_LANDING_URL=` (vacío) para que el logotipo enlace a su propia aplicación, no a
la web del proveedor. El paquete que entrega el proveedor ya viene así.
Ese mismo valor vacío apaga también los enlaces a la documentación, al aprendizaje y a «Cambiar de app» (mymlflow.com, learning.mymlflow.com y app.mymlflow.com): nada del producto depende de los sitios del proveedor.
En una instalación alojada pueden ajustarse con `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_LEARNING_URL` y `NEXT_PUBLIC_APP_PORTAL_URL`.
