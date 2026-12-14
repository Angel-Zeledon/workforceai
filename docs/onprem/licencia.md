# Licencia

Se compra con licencia, no con suscripción. La licencia es **un archivo firmado (Ed25519)** que se verifica **sin conexión**: al
arrancar y cada día. No existe ninguna llamada al proveedor.

## Qué contiene

Cliente, edición (`standard`, `enterprise`, `sovereign`: solo nombres; manda lo que el archivo incluye), personas y/o
departamentos, módulos (`core`, `directory`, `external_agents`, `compliance`, `finance`, `sso_scim`, `api`, `local_models`,
`sandbox`), y **vigencia hasta** + días de gracia, **o perpetua** con «mantenimiento hasta». Opcionalmente ligada a una
instalación (`server ctl license-fingerprint`).

## Estados

| Estado | Qué ocurre |
|---|---|
| Vigente | todo funciona |
| Por vencer (60 días) | aviso en la aplicación |
| En gracia | funciona con normalidad; aviso |
| Vencida / no válida / sin cargar | **solo lectura**: se puede leer, exportar y cargar una licencia; no se crea ni cambia nada. **Nunca se borran datos.** |
| Perpetua | nunca bloquea; si el mantenimiento terminó antes de una versión, esa versión no está cubierta (aviso) |

Límites (personas, departamentos) se aplican con el mismo mecanismo de límites de la plataforma, acotados por la licencia.
La versión alojada (demostración) no necesita licencia.

## Protecciones

* El archivo está firmado: cualquier cambio (fechas, personas, módulos) invalida la firma. Las claves públicas del proveedor
  van compiladas en el producto, sin variable de entorno que las sustituya.
* **Retroceso del reloj**: el tiempo de confianza es el máximo entre el reloj del sistema, la marca más alta guardada en la base
  de datos y los registros de auditoría; no retrocede. Atrasar el reloj no prolonga una licencia.
* Una licencia más antigua no reemplaza a una más reciente; una ligada a otra instalación se rechaza.

## Cliente: cargar y renovar

Administración › Licencia (subir el archivo) o `LICENSE_FILE=/etc/wfai/license.wflic`. `server ctl license-show`,
`server ctl license-verify -file acme.wflic`.

## Proveedor: emitir

```bash
server ctl license-keygen -out /boveda/fuera-del-repo -kid k1          # una vez; imprime la línea PÚBLICA
# añada esa línea a backend/internal/license/keys/vendor_public_keys.txt (o -ldflags) y compile
server ctl license-issue -key /boveda/k1.private -kid k1 -customer "Acme" -edition enterprise \
  -seats 500 -departments 20 -valid-until 2028-01-31 -grace-days 30 -out acme.wflic
server ctl license-issue -key /boveda/k1.private -kid k1 -customer "Acme" -perpetual -maintenance-until 2028-12-31 -out acme.wflic
```

`license-issue` rechaza una clave privada legible por otros. **La clave privada nunca va en el repositorio ni en una máquina de
cliente.** Rotación: añada una clave nueva (`k2`) a la lista pública y emita con ella; las licencias `k1` siguen siendo válidas
mientras `k1` esté en la lista.
